"""Stand-ins for the collaborators DictationController orchestrates."""
import struct


class FakeSettings:
    DEFAULTS = {
        "activation-mode": "push-to-talk",
        "max-recording-seconds": 60,
        "extra-buffer-ms": 0,
        "input-device": "",
        "keep-stream-open-seconds": 30,
        "active-model": "turbo",
        "model-unload-seconds": 0,
        "accelerator": "auto",
        "thread-count": 0,
        "language": "auto",
        "translate-to-english": False,
        "vad-enabled": True,
        "vad-threshold": 0.5,
        "vad-min-silence-ms": 100,
        "vad-speech-pad-ms": 30,
        "output-mode": "paste",
        "paste-chord": "ctrl-v",
        "paste-escalate": True,
        "restore-clipboard": True,
        "append-trailing-space": False,
        "paste-delay-ms": 60,
        "custom-words": [],
        "word-correction-threshold": 0.18,
        "remove-filler-words": True,
        "custom-filler-words": [],
        "capitalize-first": True,
        "history-enabled": True,
        "history-limit": 5,
        "history-retention-days": 0,
    }

    def __init__(self, **overrides):
        self._v = dict(self.DEFAULTS)
        self._v.update(overrides)

    def set(self, key, value):
        self._v[key] = value

    def get_string(self, k):  return self._v[k]
    def get_int(self, k):     return self._v[k]
    def get_boolean(self, k): return self._v[k]
    def get_double(self, k):  return self._v[k]
    def get_strv(self, k):    return list(self._v[k])


class FakeRecorder:
    def __init__(self, *, fail=False, seconds=1.0, error_after_start=""):
        self.fail = fail
        self.seconds = seconds
        # The pipeline dies once running: nothing is captured and the real
        # recorder leaves the reason in last_error.
        self.error_after_start = error_after_start
        self.keep_warm_seconds = 30
        self.started = False
        self.cancelled = 0
        self.last_error = None
        self.on_ready = None
        # A working microphone with someone speaking into it.
        self.peak_level = 0.6

    def deliver_first_buffer(self):
        """Simulate PipeWire finally handing over audio."""
        if self.on_ready:
            self.on_ready()

    def start(self, device=""):
        self.last_error = None
        if self.fail:
            self.last_error = "no microphone"
            return False
        self.started = True
        return True

    def stop(self):
        self.started = False
        if self.error_after_start:
            self.last_error = self.error_after_start
            return b""
        frames = int(16000 * self.seconds)
        return b"".join(struct.pack("<f", 0.2) for _ in range(frames))

    def cancel(self):
        self.started = False
        self.cancelled += 1


class FakeTranscriber:
    def __init__(self):
        self.requests = []
        self.preloads = []
        self.accept = True
        self.unloaded = 0
        self.cancelled = 0
        # Stands in for the worker failing to start, which the real Transcriber
        # reports synchronously through the controller's on_error.
        self.on_preload = None

    def preload(self, model_path, *, use_gpu=True, threads=0):
        self.preloads.append({"model_path": model_path, "use_gpu": use_gpu,
                              "threads": threads})
        if self.on_preload:
            self.on_preload()

    def transcribe(self, audio, *, model_path, **options):
        if not self.accept:
            return False
        self.requests.append({"audio": audio, "model_path": model_path, **options})
        return True

    def unload(self):
        self.unloaded += 1

    def cancel(self):
        self.cancelled += 1


class FakeInjector:
    def __init__(self, *, ok=True, error="", hang=False):
        self.ok, self.error = ok, error
        self.hang = hang            # never call on_done, like a stuck portal
        self.pasted, self.copied = [], []
        self.aborted = 0
        self.pending = None

    def paste(self, text, *, chord="ctrl-v", escalate=True,
              restore_clipboard=True, delay_ms=60, on_done=None):
        self.pasted.append({"text": text, "chord": chord,
                            "escalate": escalate,
                            "restore": restore_clipboard})
        self._answer(on_done)

    def copy_only(self, text, on_done=None):
        self.copied.append(text)
        self._answer(on_done)

    def _answer(self, on_done):
        if self.hang:
            self.pending = on_done
        elif on_done:
            on_done(self.ok, self.error)

    def abort(self):
        self.aborted += 1


class FakeModel:
    def __init__(self, id="turbo", filename="ggml-large-v3-turbo-q5_0.bin"):
        self.id, self.filename = id, filename


class FakeModels:
    def __init__(self, downloaded=True):
        self._downloaded = downloaded
        self.model = FakeModel()
        self.models = {"turbo": self.model, "small": FakeModel("small", "ggml-small.bin")}

    def get(self, mid):
        return self.models.get(mid)

    def is_downloaded(self, m):
        return self._downloaded

    def path_for(self, m):
        return f"/models/{m.filename}"

    def vad_path(self):
        return "/app/share/scribe/models/ggml-silero-v6.2.0.bin"


class FakeHistory:
    def __init__(self):
        self.entries = []
        self.limits_applied = []
        self.pruned = []

    def prune(self, retention_days):
        self.pruned.append(retention_days)
        return 0

    def add(self, text, *, duration_ms=0, model="", language=""):
        self.entries.append((text, duration_ms, model, language))
        return len(self.entries)

    def enforce_limit(self, limit):
        self.limits_applied.append(limit)
        if limit <= 0:
            removed, self.entries = len(self.entries), []
            return removed
        removed = max(0, len(self.entries) - limit)
        if removed:
            self.entries = self.entries[-limit:]
        return removed


class FakePlayer:
    def __init__(self):
        self.played = []

    def play(self, name):
        self.played.append(name)


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def notify(self, nid, title, body="", priority="normal", icon=None):
        self.sent.append((nid, title, body))

    def withdraw(self, nid):
        pass
