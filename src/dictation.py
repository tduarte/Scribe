"""The dictation state machine: hotkey in, text into the focused app out.

    IDLE ──press──▶ RECORDING ──release──▶ TRANSCRIBING ──▶ DELIVERING ──▶ IDLE
      ▲                  │                      │               │
      └────── cancel ────┴──────────────────────┴───────────────┘

Everything runs on the GLib main loop. The only concurrency is the whisper
worker, which is a separate process reached over a pipe.
"""

from __future__ import annotations

import logging
from enum import Enum
from typing import Callable

from gi.repository import GLib

import sounds
from postprocess import process as postprocess
from postprocess import vocabulary_prompt

log = logging.getLogger(__name__)

# The recording's loudest meter reading (0..1, mapped from -60..0 dBFS) below
# which the microphone is taken to have heard nothing: about -45 dBFS. A muted
# or unplugged microphone, or the wrong input device, reads at or near zero;
# speech into a working one reads well above this.
SILENT_PEAK_LEVEL = 0.25

NO_SPEECH_HEARD = "No speech heard. Check the microphone in Preferences."
NOTHING_RECOGNIZED = "Nothing recognized"


class State(Enum):
    IDLE = "idle"
    RECORDING = "recording"
    TRANSCRIBING = "transcribing"
    DELIVERING = "delivering"


class DictationController:
    def __init__(
        self,
        *,
        settings,
        recorder,
        transcriber,
        injector,
        model_store,
        history,
        player,
        notifier=None,
        on_state: Callable[[State, str], None] | None = None,
        on_partial: Callable[[str], None] | None = None,
        on_level: Callable[[float], None] | None = None,
        focus_is_own_window: Callable[[], bool] | None = None,
    ) -> None:
        self.settings = settings
        self.recorder = recorder
        self.transcriber = transcriber
        self.injector = injector
        self.models = model_store
        self.history = history
        self.player = player
        self.notifier = notifier

        self._on_state = on_state
        self._on_partial = on_partial
        self.on_level = on_level
        # Answers "is Scribe's own window focused right now?". Pasting into
        # ourselves has nowhere to land, so the text is copied instead.
        self._focus_is_own_window = focus_is_own_window

        self.state = State.IDLE
        self.last_text: str = ""
        self.last_error: str = ""
        self._partial: list[str] = []
        self._watchdog: int | None = None
        self._guarding: State | None = None
        self._unload_timer: int | None = None
        self._audio_ms = 0
        self._peak_level = 1.0
        # The model a dictation started with. Resolved once, so switching or
        # removing models mid-utterance cannot change what transcribes it.
        self._model = None

    # -- state -----------------------------------------------------------

    def _set_state(self, state: State, detail: str = "") -> None:
        if state is self.state and not detail:
            return
        self.state = state
        log.debug("state -> %s %s", state.value, detail)
        if state is State.IDLE:
            self._disarm_watchdog()
            # Every way back to idle, including failures and stray presses,
            # starts the clock on releasing the model.
            self._schedule_unload()
        else:
            # Every busy state gets a deadline. A hung worker, a consent
            # dialog left open or a portal that never answers must not leave
            # the shortcut ignored until the app is restarted.
            self._arm_watchdog(state)
        if self._on_state:
            self._on_state(state, detail)

    @property
    def active_model(self):
        return self.models.get(self.settings.get_string("active-model"))

    def _engine_options(self) -> dict:
        """The parameters a model is loaded with.

        Preloading and transcribing must agree on these: the worker keys its
        resident model on them, so a mismatch would throw away the model that
        was loaded during the utterance and load it again afterwards.
        """
        return {
            "use_gpu": self.settings.get_string("accelerator") != "cpu",
            "threads": self.settings.get_int("thread-count"),
        }

    # -- recording -------------------------------------------------------

    def toggle(self) -> None:
        """Entry point for toggle mode and for the CLI/D-Bus toggle action."""
        if self.state is State.RECORDING:
            self.stop_recording()
        elif self.state is State.IDLE:
            self.start_recording()

    def on_shortcut_press(self) -> None:
        if self.settings.get_string("activation-mode") == "toggle":
            self.toggle()
        else:
            self.start_recording()

    def on_shortcut_release(self) -> None:
        # In toggle mode the release half of the hold is meaningless.
        if self.settings.get_string("activation-mode") == "toggle":
            return
        if self.state is State.RECORDING:
            self.stop_recording()

    def start_recording(self) -> None:
        if self.state is not State.IDLE:
            return
        model = self.active_model
        if model is None or not self.models.is_downloaded(model):
            self._fail("No speech model is installed yet.")
            return

        self._cancel_unload_timer()
        # The start cue fires from the audio callback, not from here, so it
        # means "speak now" rather than "the request was made".
        self.recorder.on_ready = self._on_audio_ready
        device = self.settings.get_string("input-device")
        self.recorder.keep_warm_seconds = self.settings.get_int("keep-stream-open-seconds")
        if not self.recorder.start(device):
            self._fail(self.recorder.last_error or "Could not open the microphone.")
            return

        self._partial.clear()
        self._model = model
        self._set_state(State.RECORDING)

        # Load the model while the user is still speaking. It is the same work
        # either way, but done here it happens during the utterance rather than
        # after the release, which is the only moment the user is waiting.
        # Last, because a worker that cannot start reports the failure straight
        # back through on_error, and that has to land on a state machine that
        # is already recording rather than one still on its way there.
        self.transcriber.preload(
            self.models.path_for(model), **self._engine_options()
        )

    def _on_audio_ready(self) -> None:
        """The microphone is genuinely capturing now."""
        if self.state is State.RECORDING:
            self.player.play(sounds.START)

    def stop_recording(self) -> None:
        if self.state is not State.RECORDING:
            return
        self._disarm_watchdog()
        extra = self.settings.get_int("extra-buffer-ms")
        if extra > 0:
            GLib.timeout_add(extra, self._finish_recording)
        else:
            self._finish_recording()

    def _finish_recording(self) -> bool:
        if self.state is not State.RECORDING:
            return GLib.SOURCE_REMOVE
        audio = self.recorder.stop()
        self._audio_ms = int(len(audio) / 4 * 1000 / 16000)
        self._peak_level = getattr(self.recorder, "peak_level", 1.0)
        self.player.play(sounds.STOP)

        if len(audio) < 4 * 1600:  # under ~100 ms is a stray keypress, not speech
            if self.recorder.last_error:
                # Not a stray keypress: the microphone died under us.
                self._fail(self.recorder.last_error)
            else:
                self._set_state(State.IDLE)
            return GLib.SOURCE_REMOVE

        model = self._model
        if model is None:
            self._fail("No speech model is installed yet.")
            return GLib.SOURCE_REMOVE

        self._set_state(State.TRANSCRIBING)
        options = {
            "language": self.settings.get_string("language"),
            "translate": self.settings.get_boolean("translate-to-english"),
            **self._engine_options(),
            "vad": self.settings.get_boolean("vad-enabled"),
            "vad_model": self.models.vad_path() or "",
            "vad_threshold": self.settings.get_double("vad-threshold"),
            "vad_min_silence_ms": self.settings.get_int("vad-min-silence-ms"),
            "vad_speech_pad_ms": self.settings.get_int("vad-speech-pad-ms"),
        }
        # Custom words steer decoding as well as correcting it afterwards:
        # the fuzzy pass can only repair near misses.
        prompt = vocabulary_prompt(self.settings.get_strv("custom-words"))
        if prompt:
            options["initial_prompt"] = prompt
        if not self.transcriber.transcribe(
            audio, model_path=self.models.path_for(model), **options
        ):
            self._fail("Could not start transcription.")
        return GLib.SOURCE_REMOVE

    def cancel(self) -> None:
        self._disarm_watchdog()
        if self.state is State.RECORDING:
            self.recorder.cancel()
        elif self.state is State.TRANSCRIBING:
            self.transcriber.cancel()
        self._partial.clear()
        self._set_state(State.IDLE, "cancelled")

    # -- watchdog --------------------------------------------------------

    def _watchdog_seconds(self, state: State) -> int:
        limit = max(5, self.settings.get_int("max-recording-seconds"))
        if state is State.RECORDING:
            return limit
        if state is State.TRANSCRIBING:
            # A CPU decode of a full-length recording can run slower than
            # realtime, so scale with the longest recording allowed.
            return max(30, 3 * limit)
        return 20  # DELIVERING: a consent dialog or a portal that hangs

    def _arm_watchdog(self, state: State) -> None:
        self._disarm_watchdog()
        self._guarding = state
        self._watchdog = GLib.timeout_add_seconds(
            self._watchdog_seconds(state), self._on_watchdog
        )

    def _disarm_watchdog(self) -> None:
        self._guarding = None
        if self._watchdog is not None:
            GLib.source_remove(self._watchdog)
            self._watchdog = None

    def _on_watchdog(self) -> bool:
        self._watchdog = None
        self._guarding = None
        if self.state is State.RECORDING:
            # GNOME never sends a key-up, so a dropped repeat could otherwise
            # leave the microphone open indefinitely. Treat this as a release.
            log.warning("recording hit the safety limit; stopping")
            self.stop_recording()
        elif self.state is State.TRANSCRIBING:
            log.warning("transcription hit the safety limit; giving up")
            self.transcriber.cancel()
            self._fail("Transcription took too long.")
        elif self.state is State.DELIVERING:
            log.warning("delivery hit the safety limit; giving up")
            self.injector.abort()
            self._fail("Inserting the text took too long.")
        return GLib.SOURCE_REMOVE

    # -- transcription callbacks ----------------------------------------

    def on_segment(self, text: str) -> None:
        if self.state is not State.TRANSCRIBING:
            return
        self._partial.append(text)
        if self._on_partial:
            self._on_partial("".join(self._partial))

    def on_result(self, text: str, language: str, duration_ms: int) -> None:
        if self.state is not State.TRANSCRIBING:
            # Nothing is waiting for this: the dictation was cancelled, or it
            # already failed. Pasting it now would land it in whatever window
            # the user has moved on to.
            log.debug("dropping a result that arrived while %s", self.state.value)
            return
        try:
            self._handle_result(text, language, duration_ms)
        except Exception:
            # A bug here must not strand the state machine in TRANSCRIBING,
            # where every shortcut press would be ignored until a restart.
            log.exception("handling the transcription failed")
            self._fail("Could not process the transcription.")

    def _handle_result(self, text: str, language: str, duration_ms: int) -> None:
        # What the text is in, for the filler list: translation makes it
        # English; otherwise trust what Whisper heard, then the setting.
        configured = self.settings.get_string("language")
        if self.settings.get_boolean("translate-to-english"):
            spoken = "en"
        else:
            spoken = language or ("" if configured == "auto" else configured)
        cleaned = postprocess(
            text,
            language=spoken,
            custom_words=list(self.settings.get_strv("custom-words")),
            word_threshold=self.settings.get_double("word-correction-threshold"),
            remove_filler_words=self.settings.get_boolean("remove-filler-words"),
            custom_fillers=list(self.settings.get_strv("custom-filler-words")),
            capitalize=self.settings.get_boolean("capitalize-first"),
            trailing_space=self.settings.get_boolean("append-trailing-space"),
        )
        self._partial.clear()

        if not cleaned:
            if self._peak_level < SILENT_PEAK_LEVEL:
                # Not a mumble: the microphone delivered (near) silence.
                # Worth telling the user even with the window closed.
                if self.notifier:
                    self.notifier.notify(
                        "scribe-error", "No speech heard",
                        "Check the microphone in Preferences.", priority="normal",
                    )
                self._set_state(State.IDLE, NO_SPEECH_HEARD)
            else:
                self._set_state(State.IDLE, NOTHING_RECOGNIZED)
            return

        self.last_text = cleaned
        if self.settings.get_boolean("history-enabled"):
            model = self._model
            self.history.add(
                cleaned,
                duration_ms=self._audio_ms,
                model=model.id if model else "",
                language=language,
            )
            # Enforce on every write, so the database never holds more than
            # the user asked for even momentarily. Age-based retention runs
            # here too: a session can outlive the retention window.
            self.history.prune(self.settings.get_int("history-retention-days"))
            self.history.enforce_limit(self.settings.get_int("history-limit"))

        self._set_state(State.DELIVERING)
        self._deliver(cleaned)

    def on_error(self, message: str) -> None:
        if self.state in (State.IDLE, State.DELIVERING):
            # A late complaint from a job that was cancelled or has already
            # been delivered. There is nothing left to fail.
            log.debug("ignoring a worker error while %s: %s", self.state.value, message)
            return
        self._fail(message)

    # -- delivery --------------------------------------------------------

    def _deliver(self, text: str) -> None:
        mode = self.settings.get_string("output-mode")

        def done(ok: bool, error: str) -> None:
            if self.state is not State.DELIVERING:
                return  # the watchdog already gave up on this delivery
            if ok:
                self.player.play(sounds.DONE)
                self._set_state(State.IDLE, "delivered")
                if mode == "clipboard" and self.notifier:
                    # Only now: the copy can still fail after copy_only
                    # returns, for example when the clipboard grant is refused.
                    preview = text if len(text) <= 80 else text[:77] + "..."
                    self.notifier.notify(
                        "scribe-transcript", "Copied to clipboard", preview
                    )
            else:
                self._fail(error or "Could not insert the text.")

        if mode == "clipboard":
            self.injector.copy_only(text, on_done=done)
            return

        if self._focus_is_own_window and self._focus_is_own_window():
            # Started from our own window (the record button, or the shortcut
            # while it is focused). The transcript is already on screen and in
            # history; a paste ladder aimed at ourselves would only report a
            # failure. Copy it so the user can paste where they meant to.
            def copied(ok: bool, error: str) -> None:
                if self.state is not State.DELIVERING:
                    return
                if ok:
                    self.player.play(sounds.DONE)
                    self._set_state(State.IDLE, "copied")
                else:
                    self._fail(error or "Could not copy the text.")

            self.injector.copy_only(text, on_done=copied)
            return

        self.injector.paste(
            text,
            chord=self.settings.get_string("paste-chord"),
            escalate=self.settings.get_boolean("paste-escalate"),
            restore_clipboard=self.settings.get_boolean("restore-clipboard"),
            delay_ms=self.settings.get_int("paste-delay-ms"),
            on_done=done,
        )

    # -- model lifetime --------------------------------------------------

    def _cancel_unload_timer(self) -> None:
        if self._unload_timer is not None:
            GLib.source_remove(self._unload_timer)
            self._unload_timer = None

    def _schedule_unload(self) -> None:
        self._cancel_unload_timer()
        seconds = self.settings.get_int("model-unload-seconds")
        if seconds > 0:
            self._unload_timer = GLib.timeout_add_seconds(seconds, self._do_unload)

    def _do_unload(self) -> bool:
        self._unload_timer = None
        if self.state is State.IDLE:
            self.transcriber.unload()
        return GLib.SOURCE_REMOVE

    # -- errors ----------------------------------------------------------

    def _fail(self, message: str) -> None:
        self.last_error = message
        log.error("%s", message)
        self.player.play(sounds.ERROR)
        self.recorder.cancel()
        self._set_state(State.IDLE, message)
        if self.notifier:
            self.notifier.notify(
                "scribe-error", "Dictation failed", message, priority="normal"
            )
