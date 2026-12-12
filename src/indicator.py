"""What a recording indicator outside the app needs to know, over D-Bus.

Scribe cannot draw its own overlay on GNOME: mutter has no layer-shell, and a
window of ours would take the focus from the app the transcript is meant for
(docs/PORTAL-FINDINGS.md). The companion GNOME Shell extension in extension/
draws the indicator inside the shell instead, where it can never take the
focus, and this is what it reads.

The interface lives on the object path GApplication already exports, beside
org.gtk.Actions. The extension stops and cancels through those actions
(app.toggle, app.cancel), so nothing here takes a method call.
"""

from __future__ import annotations

import logging

from gi.repository import Gio, GLib

from dictation import NO_SPEECH_HEARD, NOTHING_RECOGNIZED, State

log = logging.getLogger(__name__)

INTERFACE = "io.github.tduarte.Scribe.Indicator"

INTROSPECTION = f"""
<node>
  <interface name="{INTERFACE}">
    <!-- idle, recording, transcribing or delivering -->
    <property name="State" type="s" access="read"/>
    <!-- The user's "Show a recording indicator" preference. -->
    <property name="Enabled" type="b" access="read"/>
    <!-- Microphone level, 0..1, about 30 times a second while recording. -->
    <signal name="Level">
      <arg name="level" type="d"/>
    </signal>
    <!-- A short message to show and fade: kind is "info" or "error". -->
    <signal name="Notice">
      <arg name="kind" type="s"/>
      <arg name="text" type="s"/>
    </signal>
  </interface>
</node>
"""

# What the controller reports on the way back to idle, and what to say about
# it. Anything not listed is a failure message from DictationController._fail.
QUIET = {"", "cancelled", "delivered"}
INFO = {
    "copied": "Copied to the clipboard",
    NOTHING_RECOGNIZED: NOTHING_RECOGNIZED,
    NO_SPEECH_HEARD: NO_SPEECH_HEARD,
}


def notice_for(state: State, detail: str, *, output_mode: str = "paste"):
    """The (kind, text) a dictation ending this way should show, or None."""
    if state is not State.IDLE:
        return None
    if detail == "delivered" and output_mode == "clipboard":
        return ("info", INFO["copied"])
    if detail in QUIET:
        return None
    if detail in INFO:
        return ("info", INFO[detail])
    return ("error", detail)


class IndicatorService:
    """Exports the interface on one connection and keeps it current."""

    def __init__(self, *, enabled: bool = True) -> None:
        self._connection: Gio.DBusConnection | None = None
        self._path = ""
        self._registration = 0
        self._state = State.IDLE
        self._enabled = enabled

    def register(self, connection: Gio.DBusConnection, object_path: str) -> None:
        info = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION).interfaces[0]
        self._registration = connection.register_object(
            object_path, info, None, self._get_property, None
        )
        self._connection = connection
        self._path = object_path

    def unregister(self) -> None:
        if self._connection and self._registration:
            self._connection.unregister_object(self._registration)
        self._connection = None
        self._registration = 0

    def _get_property(self, _conn, _sender, _path, _iface, name):
        if name == "State":
            return GLib.Variant("s", self._state.value)
        if name == "Enabled":
            return GLib.Variant("b", self._enabled)
        return None

    def _emit(self, signal: str, params: GLib.Variant) -> None:
        if self._connection is None:
            return
        try:
            self._connection.emit_signal(None, self._path, INTERFACE, signal, params)
        except GLib.Error as exc:  # pragma: no cover - a closed connection
            log.debug("could not emit %s: %s", signal, exc.message)

    def _changed(self, name: str, value: GLib.Variant) -> None:
        if self._connection is None:
            return
        try:
            self._connection.emit_signal(
                None, self._path, "org.freedesktop.DBus.Properties",
                "PropertiesChanged",
                GLib.Variant("(sa{sv}as)", (INTERFACE, {name: value}, [])),
            )
        except GLib.Error as exc:  # pragma: no cover - a closed connection
            log.debug("could not emit PropertiesChanged: %s", exc.message)

    # -- what the application tells it ---------------------------------

    @property
    def state(self) -> State:
        return self._state

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        if enabled != self._enabled:
            self._enabled = enabled
            self._changed("Enabled", GLib.Variant("b", enabled))

    def set_state(self, state: State, detail: str = "", *, output_mode: str = "paste") -> None:
        if state is not self._state:
            self._state = state
            self._changed("State", GLib.Variant("s", state.value))
        notice = notice_for(state, detail, output_mode=output_mode)
        if notice:
            self._emit("Notice", GLib.Variant("(ss)", notice))

    def level(self, level: float) -> None:
        if self._state is State.RECORDING:
            self._emit("Level", GLib.Variant("(d)", (float(level),)))
