import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from gi.repository import GLib

from dictation import NO_SPEECH_HEARD, NOTHING_RECOGNIZED, State
from indicator import INTERFACE, IndicatorService, notice_for


class FakeConnection:
    def __init__(self):
        self.signals = []
        self.registered = []

    def register_object(self, path, info, method_call, get_property, set_property):
        self.registered.append((path, info.name, get_property))
        return 7

    def unregister_object(self, registration):
        self.registered = [r for r in self.registered if registration != 7]

    def emit_signal(self, dest, path, iface, name, params):
        self.signals.append((iface, name, params.unpack()))


def service(**kw):
    conn = FakeConnection()
    svc = IndicatorService(**kw)
    svc.register(conn, "/io/github/tduarte/Scribe")
    return svc, conn


class TestNotices:
    def test_busy_states_say_nothing(self):
        for state in (State.RECORDING, State.TRANSCRIBING, State.DELIVERING):
            assert notice_for(state, "") is None

    def test_a_normal_ending_says_nothing(self):
        # The text landing in the app is the confirmation.
        assert notice_for(State.IDLE, "delivered") is None
        assert notice_for(State.IDLE, "cancelled") is None
        assert notice_for(State.IDLE, "") is None

    def test_clipboard_mode_says_where_the_text_went(self):
        assert notice_for(State.IDLE, "delivered", output_mode="clipboard") == (
            "info", "Copied to the clipboard")
        assert notice_for(State.IDLE, "copied") == ("info", "Copied to the clipboard")

    def test_empty_results_are_information(self):
        assert notice_for(State.IDLE, NOTHING_RECOGNIZED) == ("info", NOTHING_RECOGNIZED)
        assert notice_for(State.IDLE, NO_SPEECH_HEARD) == ("info", NO_SPEECH_HEARD)

    def test_anything_else_is_a_failure(self):
        assert notice_for(State.IDLE, "Transcription took too long.") == (
            "error", "Transcription took too long.")


class TestService:
    def test_exports_on_the_application_path(self):
        _, conn = service()
        path, name, _ = conn.registered[0]
        assert path == "/io/github/tduarte/Scribe"
        assert name == INTERFACE

    def test_properties_answer_current_values(self):
        svc, conn = service(enabled=False)
        get = conn.registered[0][2]
        svc.set_state(State.RECORDING)
        assert get(None, "", "", INTERFACE, "State").unpack() == "recording"
        assert get(None, "", "", INTERFACE, "Enabled").unpack() is False

    def test_state_change_is_announced_once(self):
        svc, conn = service()
        svc.set_state(State.RECORDING)
        svc.set_state(State.RECORDING)
        changes = [s for s in conn.signals if s[1] == "PropertiesChanged"]
        assert changes == [("org.freedesktop.DBus.Properties", "PropertiesChanged",
                            (INTERFACE, {"State": "recording"}, []))]

    def test_failure_emits_an_error_notice(self):
        svc, conn = service()
        svc.set_state(State.TRANSCRIBING)
        svc.set_state(State.IDLE, "Could not open the microphone.")
        notices = [s[2] for s in conn.signals if s[1] == "Notice"]
        assert notices == [("error", "Could not open the microphone.")]

    def test_level_only_flows_while_recording(self):
        # A warm microphone keeps metering after the recording ends; the
        # indicator has nothing to draw it on, so it stays off the bus.
        svc, conn = service()
        svc.level(0.5)
        svc.set_state(State.RECORDING)
        svc.level(0.25)
        svc.set_state(State.TRANSCRIBING)
        svc.level(0.75)
        levels = [s[2] for s in conn.signals if s[1] == "Level"]
        assert levels == [(0.25,)]

    def test_enabled_change_is_announced(self):
        svc, conn = service()
        svc.set_enabled(True)
        svc.set_enabled(False)
        changes = [s[2][1] for s in conn.signals if s[1] == "PropertiesChanged"]
        assert changes == [{"Enabled": False}]

    def test_nothing_is_emitted_once_unregistered(self):
        svc, conn = service()
        svc.unregister()
        svc.set_state(State.RECORDING)
        svc.level(0.5)
        assert conn.signals == []
