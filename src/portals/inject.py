"""Deliver transcribed text into whatever application currently has focus.

On GNOME/Wayland this is the only route that works from a sandbox: mutter
implements no virtual-keyboard protocol, and /dev/uinput (ydotool) is off limits
to a Flatpak. So we hold one long-lived RemoteDesktop keyboard session, take
ownership of the clipboard through the Clipboard portal, and synthesize a paste
chord.

Two things learned the hard way (docs/PORTAL-FINDINGS.md):

* Per-character typing via NotifyKeyboardKeysym is NOT usable. mutter resolves
  keysyms against the active keyboard layout and silently discards anything not
  on it, so accented characters vanish mid-word with no error. Pasting carries
  arbitrary Unicode intact, so pasting is what we do.
* The compositor may ask for the clipboard payload more than once per paste, and
  it asks on the main loop. Nothing in this path may block.

No single chord pastes everywhere -- terminals want Ctrl+Shift+V, GTK text
widgets do not bind it, and Ctrl+V is quoted-insert in a terminal. So we send
chords in turn and stop as soon as the Clipboard portal reports that something
read the selection, which is the receipt `LADDER` below is built around.
"""

from __future__ import annotations

import logging
import os
from enum import Enum
from typing import Callable

from gi.repository import Gio, GLib

from .base import PORTAL_BUS, PORTAL_PATH, Portal, PortalError, new_token

log = logging.getLogger(__name__)

RD = "org.freedesktop.portal.RemoteDesktop"
CB = "org.freedesktop.portal.Clipboard"

DEVICE_KEYBOARD = 1
PERSIST_UNTIL_REVOKED = 2
PRESSED, RELEASED = 1, 0

KEY_CONTROL_L = 0xFFE3
KEY_SHIFT_L = 0xFFE1
KEY_V = 0x0076
KEY_INSERT = 0xFF63
KEY_XF86_PASTE = 0x1008FF6D

TEXT_MIME = "text/plain;charset=utf-8"
MIME_TYPES = [TEXT_MIME, "text/plain", "UTF8_STRING"]

CHORDS: dict[str, tuple[int, ...]] = {
    "ctrl-v": (KEY_CONTROL_L, KEY_V),
    "ctrl-shift-v": (KEY_CONTROL_L, KEY_SHIFT_L, KEY_V),
    "shift-insert": (KEY_SHIFT_L, KEY_INSERT),
    "paste-key": (KEY_XF86_PASTE,),
}

# Tried in order until something reads the clipboard. Ordered by how each chord
# fails when it is not the right one, because every rung that misses still lands
# on the focused application:
#
#   paste-key     unbound almost everywhere -> silent no-op. GTK4 and ghostty.
#   ctrl-shift-v  unbound in GTK text widgets -> silent no-op. VTE terminals.
#   ctrl-v        quoted-insert in terminals -> leaves visible ^V junk.
#
# Ctrl+V is last because it is the only rung whose failure the user can see.
LADDER = ("paste-key", "ctrl-shift-v", "ctrl-v")

# How long to give an application to read the clipboard before trying the next
# rung. Measured receipts arrive within a couple of milliseconds of the chord;
# this is slack for a busy target, not a typical wait.
SETTLE_MS = 200

# mutter pulls the payload once, on its own, a millisecond or two after
# SetSelection and with nothing pasting (measured; docs/PORTAL-FINDINGS.md).
# That one transfer is normal and is already counted before the first chord
# goes out. More than one means something else is reading every selection.
EAGER_PULLS = 1


class InjectorState(Enum):
    IDLE = "idle"
    CONNECTING = "connecting"
    READY = "ready"
    UNAVAILABLE = "unavailable"


class TextInjector:
    """Owns the RemoteDesktop + Clipboard session used to paste text."""

    def __init__(
        self,
        *,
        get_token: Callable[[], str],
        set_token: Callable[[str], None],
        on_state_change: Callable[[InjectorState, str], None] | None = None,
    ) -> None:
        self.portal = Portal()
        self._get_token = get_token
        self._set_token = set_token
        self._on_state_change = on_state_change

        self.state = InjectorState.IDLE
        self.session: str | None = None
        self.clipboard_enabled = False
        self._closed_sub: int | None = None
        self._owner_watch: int | None = None
        # Keysyms currently held down through the portal. Whatever happens,
        # these are released before the session goes away, or the user is
        # left with a stuck Ctrl for the whole desktop.
        self._pressed: list[int] = []

        # Bumped on every SelectionTransfer. A transfer means something read the
        # clipboard, which is the only paste receipt available to us. It counts
        # for the life of the process; anything that reasons about "reads since
        # we took the selection" must subtract _selection_mark.
        self.transfers = 0
        self._selection_mark = 0

        # Served to the compositor on demand; kept until the selection changes,
        # because a single paste can trigger several SelectionTransfer calls.
        self._payload: bytes = b""
        # Whether our session owns the clipboard, from SelectionOwnerChanged.
        # mutter refuses to let a session read its own selection, so while we
        # own it, _payload is the only copy of what is on the clipboard.
        self._owns_selection = False
        self._saved: bytes | None = None
        self._restore_timer: int | None = None
        # Bumped by abort(); a ladder whose id no longer matches stops.
        self._ladder_id = 0
        self._waiters: list[Callable[[bool], None]] = []

        self.portal.bus.signal_subscribe(
            PORTAL_BUS, CB, "SelectionTransfer", PORTAL_PATH, None,
            Gio.DBusSignalFlags.NONE,
            lambda _c, _s, _p, _i, _sg, params: self._on_transfer(*params.unpack()),
        )
        self.portal.bus.signal_subscribe(
            PORTAL_BUS, CB, "SelectionOwnerChanged", PORTAL_PATH, None,
            Gio.DBusSignalFlags.NONE,
            lambda _c, _s, _p, _i, _sg, params: self._on_owner_changed(*params.unpack()),
        )
        # A portal that dies sends no Closed; its name vanishing is the only
        # sign that the session went with it.
        self._owner_watch = self.portal.watch_owner(
            self._on_portal_vanished, lambda: None
        )

    # -- session ---------------------------------------------------------

    def _set_state(self, state: InjectorState, detail: str = "") -> None:
        self.state = state
        log.info("injector state: %s %s", state.value, detail)
        if self._on_state_change:
            self._on_state_change(state, detail)

    def ensure_session(self, callback: Callable[[bool], None] | None = None) -> None:
        """Create the session if needed; callback(ok) when ready or failed."""
        if self.state is InjectorState.READY:
            if callback:
                callback(True)
            return
        if callback:
            self._waiters.append(callback)
        if self.state is InjectorState.CONNECTING:
            return

        self._set_state(InjectorState.CONNECTING)
        self.portal.request_call(
            RD, "CreateSession",
            lambda token: GLib.Variant("(a{sv})", ({
                "handle_token": GLib.Variant("s", token),
                "session_handle_token": GLib.Variant("s", new_token("scribe_rd")),
            },)),
            self._on_created,
        )

    def _settle(self, ok: bool) -> None:
        waiters, self._waiters = self._waiters, []
        for cb in waiters:
            cb(ok)

    def _fail(self, why: str) -> None:
        self._drop_session(why, InjectorState.UNAVAILABLE)

    def _drop_session(self, why: str, state=InjectorState.IDLE) -> None:
        """Forget the session and settle anyone waiting on it with failure.

        IDLE means the next paste quietly creates a fresh session with the
        stored restore token; UNAVAILABLE means the user has to act first.
        """
        self._release_all()
        self._unwatch_closed()
        if self.session is not None:
            log.info("dropping the remote desktop session: %s", why)
            self.portal.close_session(self.session)
            self.session = None
        self.clipboard_enabled = False
        self._owns_selection = False
        self._saved = None
        self._set_state(state, why)
        self._settle(False)

    def _on_closed(self) -> None:
        # The portal restarted or the user revoked us. The handle is dead, so
        # skip the Close call and just forget it; the next paste recreates the
        # session from the stored restore token, without a new consent dialog.
        log.warning("the remote desktop session was closed by the portal")
        self._forget_dead_session("session closed by the portal")

    def _on_portal_vanished(self) -> None:
        if self.session is None and self.state is not InjectorState.CONNECTING:
            return
        log.warning("the portal service went away; the remote desktop session is lost")
        self._forget_dead_session("the portal service went away")

    def _forget_dead_session(self, why: str) -> None:
        self._pressed.clear()      # nothing to release on a dead session
        self.session = None
        self._drop_session(why)

    def _unwatch_closed(self) -> None:
        if self._closed_sub is not None:
            self.portal.unsubscribe(self._closed_sub)
            self._closed_sub = None

    def _on_created(self, results, error) -> None:
        if error:
            self._fail(str(error))
            return
        self.session = results["session_handle"]
        self._unwatch_closed()
        self._closed_sub = self.portal.watch_session_closed(self.session, self._on_closed)

        opts = {
            "types": GLib.Variant("u", DEVICE_KEYBOARD),
            "persist_mode": GLib.Variant("u", PERSIST_UNTIL_REVOKED),
        }
        token = self._get_token()
        if token:
            opts["restore_token"] = GLib.Variant("s", token)

        def build(handle):
            o = dict(opts)
            o["handle_token"] = GLib.Variant("s", handle)
            return GLib.Variant("(oa{sv})", (self.session, o))

        self.portal.request_call(RD, "SelectDevices", build, self._on_devices)

    def _on_devices(self, results, error) -> None:
        if error:
            self._fail(str(error))
            return
        # Clipboard integration has no session of its own; it must be requested
        # on this session BEFORE Start().
        try:
            self.portal.call_noreply(
                CB, "RequestClipboard",
                GLib.Variant("(oa{sv})", (self.session, {})),
            )
        except GLib.Error as exc:
            log.warning("RequestClipboard failed: %s", exc.message)

        self.portal.request_call(
            RD, "Start",
            lambda token: GLib.Variant(
                "(osa{sv})",
                (self.session, "", {"handle_token": GLib.Variant("s", token)}),
            ),
            self._on_started,
        )

    def _on_started(self, results, error) -> None:
        if error:
            self._fail(str(error))
            return
        devices = results.get("devices", 0)
        self.clipboard_enabled = bool(results.get("clipboard_enabled", False))
        # The token is reissued on every Start; always overwrite the stored one.
        if results.get("restore_token"):
            self._set_token(results["restore_token"])
        if not devices & DEVICE_KEYBOARD:
            self._fail("no keyboard device was granted")
            return
        log.debug("session %s started: devices %d, clipboard %s",
                  self.session, devices, self.clipboard_enabled)
        self._set_state(InjectorState.READY)
        self._settle(True)

    def forget_grant(self) -> None:
        """Drop the session and its restore token, so the next one asks again.

        Restoring from the token reuses whatever was granted last time, so
        without this a user who refused clipboard access could never be asked
        for it again.
        """
        self._set_token("")
        self._drop_session("asking for consent again")

    def close(self) -> None:
        self._release_all()
        self._unwatch_closed()
        if self._owner_watch is not None:
            self.portal.unwatch_owner(self._owner_watch)
            self._owner_watch = None
        if self.session:
            self.portal.close_session(self.session)
            self.session = None
        self._set_state(InjectorState.IDLE)

    # -- key synthesis ---------------------------------------------------

    def _key(self, keysym: int, state: int) -> None:
        self.portal.bus.call_sync(
            PORTAL_BUS, PORTAL_PATH, RD, "NotifyKeyboardKeysym",
            GLib.Variant("(oa{sv}iu)", (self.session, {}, keysym, state)),
            None, Gio.DBusCallFlags.NONE, -1, None,
        )

    def _press(self, keysym: int) -> None:
        self._pressed.append(keysym)
        self._key(keysym, PRESSED)

    def _release(self, keysym: int) -> None:
        if keysym in self._pressed:
            self._pressed.remove(keysym)
        self._key(keysym, RELEASED)

    def _release_all(self) -> None:
        """Let go of anything still held, most recent first, as best we can."""
        while self._pressed:
            keysym = self._pressed.pop()
            try:
                self._key(keysym, RELEASED)
            except GLib.Error as exc:
                log.debug("releasing key %#x: %s", keysym, exc.message)

    def send_chord(self, chord: str) -> None:
        """Press modifiers, tap the final key, release in reverse order.

        If any step fails, whatever was already pressed is released before
        the error propagates: a chord that dies half way must not leave the
        desktop with a modifier held down.
        """
        keys = CHORDS.get(chord, CHORDS["ctrl-v"])
        *mods, final = keys
        try:
            for m in mods:
                self._press(m)
            self._press(final)
            self._release(final)
            for m in reversed(mods):
                self._release(m)
        finally:
            self._release_all()

    # -- clipboard -------------------------------------------------------

    def _on_transfer(self, session, mime_type, serial) -> None:
        if session != self.session:
            log.debug("SelectionTransfer for a session that is not ours: %s", session)
            return
        self.transfers += 1
        log.debug("SelectionTransfer %s serial %s (transfers now %d)", mime_type, serial, self.transfers)
        try:
            reply, fds = self.portal.bus.call_with_unix_fd_list_sync(
                PORTAL_BUS, PORTAL_PATH, CB, "SelectionWrite",
                GLib.Variant("(ou)", (self.session, serial)),
                GLib.VariantType.new("(h)"), Gio.DBusCallFlags.NONE, -1, None, None,
            )
            fd = fds.get(reply.unpack()[0])
            with os.fdopen(fd, "wb") as fh:
                fh.write(self._payload)
            ok = True
        except (GLib.Error, OSError) as exc:
            log.warning("serving clipboard: %s", exc)
            ok = False
        try:
            self.portal.call_noreply(
                CB, "SelectionWriteDone",
                GLib.Variant("(oub)", (self.session, serial, ok)),
            )
        except GLib.Error as exc:
            log.debug("SelectionWriteDone: %s", exc.message)

    def _on_owner_changed(self, session, options) -> None:
        if session != self.session:
            return
        self._owns_selection = bool(options.get("session_is_owner", False))
        log.debug("clipboard owner changed (ours: %s)", self._owns_selection)

    def _own_selection(self, data: bytes) -> None:
        self._payload = data
        self._selection_mark = self.transfers
        self.portal.call_noreply(
            CB, "SetSelection",
            GLib.Variant("(oa{sv})", (self.session, {
                "mime_types": GLib.Variant("as", MIME_TYPES),
            })),
        )

    def _read_selection(self, done: Callable[[bytes | None], None]) -> None:
        """Read the current clipboard so it can be put back after pasting."""
        if self._owns_selection:
            # Still ours from the last restore or dictation: mutter would
            # refuse the read, and what is on it is exactly what we serve.
            done(self._payload)
            return
        try:
            reply, fds = self.portal.bus.call_with_unix_fd_list_sync(
                PORTAL_BUS, PORTAL_PATH, CB, "SelectionRead",
                GLib.Variant("(os)", (self.session, TEXT_MIME)),
                GLib.VariantType.new("(h)"), Gio.DBusCallFlags.NONE, -1, None, None,
            )
            fd = fds.get(reply.unpack()[0])
        except GLib.Error as exc:
            log.debug("SelectionRead unavailable: %s", exc.message)
            done(None)
            return

        stream = Gio.UnixInputStream.new(fd, True)
        chunks: list[bytes] = []

        def pump(src: Gio.InputStream, res: Gio.AsyncResult) -> None:
            try:
                data = src.read_bytes_finish(res).get_data()
            except GLib.Error as exc:
                log.debug("reading clipboard: %s", exc.message)
                src.close(None)
                done(None)
                return
            if data:
                chunks.append(data)
                src.read_bytes_async(65536, GLib.PRIORITY_DEFAULT, None, pump)
            else:
                src.close(None)
                done(b"".join(chunks))

        stream.read_bytes_async(65536, GLib.PRIORITY_DEFAULT, None, pump)

    # -- public API ------------------------------------------------------

    def paste(
        self,
        text: str,
        *,
        chord: str = "ctrl-v",
        escalate: bool = True,
        restore_clipboard: bool = True,
        delay_ms: int = 60,
        on_done: Callable[[bool, str], None] | None = None,
    ) -> None:
        """Put `text` on the clipboard and paste it into the focused window."""
        if not text:
            if on_done:
                on_done(True, "")
            return

        def proceed(ok: bool) -> None:
            if not ok or not self.clipboard_enabled:
                if on_done:
                    on_done(False, "clipboard access was not granted")
                return
            payload = text.encode("utf-8")

            def after_save(saved: bytes | None) -> None:
                self._saved = saved if restore_clipboard else None
                try:
                    self._own_selection(payload)
                except GLib.Error as exc:
                    # The session is gone: the portal restarted, or the user
                    # revoked us. Report it instead of leaving the caller
                    # waiting for a chord that will never be sent.
                    self._saved = None
                    self._drop_session(exc.message)
                    if on_done:
                        on_done(False, f"could not take the clipboard: {exc.message}")
                    return
                # Let the compositor register the new owner before the chord.
                GLib.timeout_add(
                    max(delay_ms, 50),
                    lambda: self._start_ladder(chord, escalate, delay_ms, on_done),
                )

            if restore_clipboard:
                self._read_selection(after_save)
            else:
                after_save(None)

        self.ensure_session(proceed)

    def abort(self) -> None:
        """Give up on whatever paste is in flight and put the clipboard back.

        The caller has stopped waiting: a consent dialog was left open, or
        the portal never answered. Pending rungs are dropped, a session still
        being set up is forgotten, and the saved clipboard goes back now.
        """
        self._ladder_id += 1
        self._release_all()
        if self.state is InjectorState.CONNECTING:
            self._set_state(InjectorState.IDLE, "aborted")
        self._settle(False)
        if self._restore_timer is not None:
            GLib.source_remove(self._restore_timer)
            self._restore_timer = None
        saved, self._saved = self._saved, None
        if saved is not None:
            self._restore(saved)

    def _start_ladder(
        self, chord: str, escalate: bool, delay_ms: int, on_done
    ) -> bool:
        baseline = self.transfers
        ladder = list(LADDER) if escalate else [chord]
        if escalate and baseline - self._selection_mark > EAGER_PULLS:
            # More reads since SetSelection than the compositor's own, before
            # any chord was sent, so a clipboard manager is taking every
            # selection. A receipt no longer means an application pasted, and
            # escalating on a meaningless one would paste up to three times.
            log.info("clipboard read before pasting; sending %s alone", chord)
            ladder = [chord]
        return self._step(ladder, 0, baseline, delay_ms, on_done, self._ladder_id)

    def _step(
        self, ladder: list[str], i: int, baseline: int, delay_ms: int, on_done,
        ladder_id: int,
    ) -> bool:
        if ladder_id != self._ladder_id:
            return GLib.SOURCE_REMOVE  # aborted while waiting for this rung
        if i and self.transfers > baseline:
            log.debug("receipt after %s (transfers %d > baseline %d)",
                      ladder[i - 1], self.transfers, baseline)
            return self._finish(True, "", delay_ms, on_done)
        if i >= len(ladder):
            # Every rung ran and nothing read the clipboard. With a single rung
            # we cannot tell a missing receipt from a target that never pastes,
            # so keep the old, optimistic report there.
            ok = len(ladder) == 1
            return self._finish(
                ok, "" if ok else "nothing read the clipboard", delay_ms, on_done
            )
        log.debug("rung %d: sending %s (transfers %d, baseline %d, mark %d)",
                  i, ladder[i], self.transfers, baseline, self._selection_mark)
        try:
            self.send_chord(ladder[i])
        except GLib.Error as exc:
            return self._finish(False, exc.message, delay_ms, on_done)
        GLib.timeout_add(
            SETTLE_MS,
            lambda: self._step(ladder, i + 1, baseline, delay_ms, on_done, ladder_id),
        )
        return GLib.SOURCE_REMOVE

    def _finish(self, ok: bool, why: str, delay_ms: int, on_done) -> bool:
        if self._saved is not None:
            # Only once the ladder has stopped. Restoring mid-escalation would
            # leave later rungs pasting the previous clipboard contents. The
            # saved bytes stay on the instance until then, so abort() can
            # put them back early.
            if self._restore_timer is not None:
                GLib.source_remove(self._restore_timer)
            self._restore_timer = GLib.timeout_add(
                max(delay_ms * 4, 250), self._on_restore_timer
            )
        if on_done:
            on_done(ok, why)
        return GLib.SOURCE_REMOVE

    def _on_restore_timer(self) -> bool:
        self._restore_timer = None
        saved, self._saved = self._saved, None
        if saved is not None:
            self._restore(saved)
        return GLib.SOURCE_REMOVE

    def _restore(self, saved: bytes) -> None:
        try:
            self._own_selection(saved)
        except GLib.Error as exc:
            log.debug("restoring clipboard: %s", exc.message)

    def copy_only(
        self, text: str, on_done: Callable[[bool, str], None] | None = None
    ) -> None:
        """Take the clipboard without pasting, for clipboard-only output mode."""
        def proceed(ok: bool) -> None:
            if not ok or not self.clipboard_enabled:
                if on_done:
                    on_done(False, "clipboard access was not granted")
                return
            try:
                self._own_selection(text.encode("utf-8"))
            except GLib.Error as exc:
                self._drop_session(exc.message)
                if on_done:
                    on_done(False, f"could not take the clipboard: {exc.message}")
                return
            if on_done:
                on_done(True, "")

        self.ensure_session(proceed)
