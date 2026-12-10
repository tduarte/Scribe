"""The escalating paste: send a chord, and try the next one only if nothing
read the clipboard.

These drive the state machine directly rather than through a portal, because
the interesting behaviour is the sequencing and the eager-reader guard. The
injector is built with __new__ so no D-Bus session is needed; only the fields
the ladder touches are filled in.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from gi.repository import GLib

from portals.inject import (
    EAGER_PULLS, LADDER, SETTLE_MS, InjectorState, TextInjector,
)


class Ladder:
    """A TextInjector reduced to its paste ladder, with chords recorded."""

    def __init__(self, receipt_on=None, baseline=0):
        # receipt_on: the chord that "pastes", i.e. bumps the transfer count.
        self.receipt_on = receipt_on
        self.sent = []
        self.done = []
        self.restored = []

        inj = TextInjector.__new__(TextInjector)
        inj.transfers = baseline
        inj._selection_mark = 0
        inj._saved = b"previous clipboard"
        inj._restore_timer = None
        inj._ladder_id = 0
        inj._pressed = []
        inj._waiters = []
        inj.state = InjectorState.READY
        inj.send_chord = self._send
        inj._restore = lambda saved: self.restored.append(saved)
        self.inj = inj

    def _send(self, chord):
        self.sent.append(chord)
        if chord == self.receipt_on:
            self.inj.transfers += 1

    def take_selection(self):
        """What _own_selection does to the bookkeeping, minus the portal."""
        self.inj._selection_mark = self.inj.transfers
        self.inj.transfers += EAGER_PULLS   # the compositor's own pull

    def run(self, chord="ctrl-v", escalate=True, delay_ms=60):
        loop = GLib.MainLoop()
        self.inj._start_ladder(
            chord, escalate, delay_ms,
            lambda ok, why: self.done.append((ok, why)),
        )
        # Long enough for every rung plus the restore that follows the last one.
        GLib.timeout_add(
            SETTLE_MS * (len(LADDER) + 1) + 400, lambda: (loop.quit(), False)[1]
        )
        loop.run()


def test_stops_at_the_first_chord_that_pastes():
    lad = Ladder(receipt_on=LADDER[0], baseline=EAGER_PULLS)
    lad.run()
    assert lad.sent == [LADDER[0]]
    assert lad.done == [(True, "")]


def test_the_compositors_own_eager_pull_does_not_look_like_a_paste():
    # mutter reads the selection once by itself. Counting that as a receipt
    # would stop the ladder at the first rung, everywhere.
    lad = Ladder(receipt_on=None, baseline=EAGER_PULLS)
    lad.run()
    assert lad.sent == list(LADDER)


def test_escalates_past_a_chord_nothing_read():
    lad = Ladder(receipt_on=LADDER[1])
    lad.run()
    assert lad.sent == list(LADDER[:2])
    assert lad.done == [(True, "")]


def test_runs_the_whole_ladder_when_nothing_ever_pastes():
    lad = Ladder(receipt_on=None)
    lad.run()
    assert lad.sent == list(LADDER)
    ok, why = lad.done[0]
    assert not ok and why


def test_ctrl_v_is_the_last_rung():
    # The only rung whose failure is visible: in a terminal it is quoted-insert
    # and leaves ^V on the prompt. Anything else must be tried first.
    assert LADDER[-1] == "ctrl-v"


def test_pinned_chord_sends_only_that_chord():
    lad = Ladder(receipt_on=None)
    lad.run(chord="shift-insert", escalate=False)
    assert lad.sent == ["shift-insert"]
    # A single rung cannot tell a missing receipt from an app that never
    # pastes, so it keeps reporting success as it did before the ladder.
    assert lad.done == [(True, "")]


def test_a_read_before_the_first_chord_disables_escalation():
    # A clipboard manager reads every new selection, so a receipt would no
    # longer mean an application pasted -- and escalating on it would paste
    # three times.
    lad = Ladder(receipt_on=None, baseline=EAGER_PULLS + 1)
    lad.run(chord="ctrl-shift-v")
    assert lad.sent == ["ctrl-shift-v"]
    assert lad.done == [(True, "")]


def test_clipboard_is_restored_once_after_the_ladder_ends():
    lad = Ladder(receipt_on=LADDER[1])
    lad.run()
    assert lad.restored == [b"previous clipboard"]


def test_a_failing_chord_stops_the_ladder_and_reports_why():
    lad = Ladder(receipt_on=None)

    def boom(chord):
        lad.sent.append(chord)
        raise GLib.Error.new_literal(GLib.quark_from_string("test"), "no session", 0)

    lad.inj.send_chord = boom
    lad.run()
    assert lad.sent == [LADDER[0]]
    ok, why = lad.done[0]
    assert not ok and "no session" in why


def test_escalation_survives_more_than_one_paste():
    # The transfer counter runs for the life of the process. Judging "did
    # someone read before the first chord" against its absolute value shut the
    # ladder off from the second dictation on, and a single rung reports
    # success whether or not anything pasted.
    lad = Ladder(receipt_on=LADDER[1])
    for _ in range(3):
        lad.take_selection()
        lad.sent.clear()
        lad.run()
        assert lad.sent == list(LADDER[:2]), "the ladder stopped escalating"
        assert lad.done[-1] == (True, "")


def test_abort_stops_the_ladder_and_restores_the_clipboard_at_once():
    lad = Ladder(receipt_on=None)
    loop = GLib.MainLoop()
    lad.inj._start_ladder("ctrl-v", True, 60, lambda ok, why: lad.done.append((ok, why)))
    # Abort while the first rung is settling; no later rung may be sent.
    GLib.timeout_add(SETTLE_MS // 2, lambda: (lad.inj.abort(), False)[1])
    GLib.timeout_add(SETTLE_MS * (len(LADDER) + 1) + 400, lambda: (loop.quit(), False)[1])
    loop.run()
    assert lad.sent == [LADDER[0]]
    assert lad.restored == [b"previous clipboard"]
    assert lad.done == [], "an aborted ladder must not report a result later"


def test_abort_cancels_a_pending_restore_and_restores_now():
    lad = Ladder(receipt_on=LADDER[0])
    loop = GLib.MainLoop()
    lad.inj._start_ladder("ctrl-v", True, 60, lambda ok, why: lad.done.append((ok, why)))
    # The receipt lands on the first rung; the restore is then scheduled.
    def abort_then_check():
        assert lad.inj._restore_timer is not None
        lad.inj.abort()
        assert lad.inj._restore_timer is None
        assert lad.restored == [b"previous clipboard"]
        return False
    GLib.timeout_add(SETTLE_MS + 50, abort_then_check)
    GLib.timeout_add(SETTLE_MS * 3 + 400, lambda: (loop.quit(), False)[1])
    loop.run()
    assert lad.restored == [b"previous clipboard"], "restored twice or not at all"


def test_abort_while_connecting_settles_the_waiters_and_goes_idle():
    lad = Ladder()
    lad.inj.state = InjectorState.CONNECTING
    lad.inj._saved = None
    answers = []
    lad.inj._waiters = [answers.append]
    lad.inj._on_state_change = None
    lad.inj.abort()
    assert answers == [False]
    assert lad.inj.state is InjectorState.IDLE


class Keyboard:
    """A TextInjector reduced to its key synthesis, with portal calls recorded."""

    def __init__(self, fail_on=None):
        self.fail_on = fail_on          # keysym whose press raises
        self.events = []
        inj = TextInjector.__new__(TextInjector)
        inj._pressed = []
        inj._key = self._key
        self.inj = inj

    def _key(self, keysym, state):
        if state == 1 and keysym == self.fail_on:
            raise GLib.Error("session closed")
        self.events.append((keysym, state))


def test_a_chord_that_dies_half_way_releases_what_it_pressed():
    from portals.inject import CHORDS, PRESSED, RELEASED
    *mods, final = CHORDS["ctrl-shift-v"]
    kb = Keyboard(fail_on=final)
    try:
        kb.inj.send_chord("ctrl-shift-v")
    except GLib.Error:
        pass
    else:
        assert False, "the failure was swallowed"
    presses = [k for k, s in kb.events if s == PRESSED]
    releases = [k for k, s in kb.events if s == RELEASED]
    assert presses == mods
    for m in mods:
        assert m in releases, "a modifier was left held down"
    # Most recent first, and the key whose press failed is released too: a
    # call that timed out after the portal acted would otherwise stick.
    assert releases == [final] + list(reversed(mods))
    assert kb.inj._pressed == []


def test_a_healthy_chord_releases_everything_exactly_once():
    from portals.inject import CHORDS, PRESSED, RELEASED
    kb = Keyboard()
    kb.inj.send_chord("ctrl-v")
    *mods, final = CHORDS["ctrl-v"]
    assert kb.events == (
        [(m, PRESSED) for m in mods] + [(final, PRESSED), (final, RELEASED)]
        + [(m, RELEASED) for m in reversed(mods)]
    )
    assert kb.inj._pressed == []


def test_the_portal_dying_forgets_the_session_without_a_closed_signal():
    inj = TextInjector.__new__(TextInjector)
    inj.state = InjectorState.READY
    inj.session = "/s/1"
    inj.clipboard_enabled = True
    inj._pressed = [65507]
    inj._saved = b"x"
    inj._waiters = []
    inj._closed_sub = 5
    inj._on_state_change = None
    calls = []

    class P:
        def unsubscribe(self, sub): calls.append(("unsubscribe", sub))
        def close_session(self, h): calls.append(("close", h))
    inj.portal = P()
    inj._key = lambda *a: calls.append(("key", a))

    inj._on_portal_vanished()
    assert inj.session is None
    assert inj.state is InjectorState.IDLE
    assert not inj.clipboard_enabled
    assert ("unsubscribe", 5) in calls
    assert not any(c[0] == "close" for c in calls), "a dead handle must not be closed"
    assert not any(c[0] == "key" for c in calls), "no key release on a dead session"
    assert inj._pressed == []


def test_the_portal_dying_while_idle_is_a_no_op():
    inj = TextInjector.__new__(TextInjector)
    inj.state = InjectorState.IDLE
    inj.session = None
    inj._on_portal_vanished()   # must not touch anything else
    assert inj.session is None



class _ReadingBus:
    """SelectionRead stand-in: counts calls and fails like mutter would."""

    def __init__(self):
        self.reads = 0

    def call_with_unix_fd_list_sync(self, *args):
        self.reads += 1
        raise GLib.Error("Internal error")


def _injector_with_bus():
    inj = TextInjector.__new__(TextInjector)
    inj.session = "/session"
    inj._payload = b"what we are serving"
    inj._owns_selection = False
    bus = _ReadingBus()
    inj.portal = type("Portal", (), {"bus": bus})()
    return inj, bus


def test_our_own_selection_is_saved_from_what_we_serve():
    # The second dictation in a row: our restore still owns the clipboard,
    # and mutter refuses to let a session read its own selection. Saving
    # nothing would leave the dictation on the clipboard instead of the
    # user's text.
    inj, bus = _injector_with_bus()
    inj._on_owner_changed("/session", {"session_is_owner": True})
    got = []
    inj._read_selection(got.append)
    assert got == [b"what we are serving"]
    assert bus.reads == 0


def test_once_another_app_copies_the_clipboard_is_read_again():
    inj, bus = _injector_with_bus()
    inj._on_owner_changed("/session", {"session_is_owner": True})
    inj._on_owner_changed("/session", {"session_is_owner": False})
    got = []
    inj._read_selection(got.append)
    assert bus.reads == 1
    assert got == [None]   # the stand-in read fails


def test_owner_changes_for_other_sessions_are_ignored():
    inj, _ = _injector_with_bus()
    inj._on_owner_changed("/someone-else", {"session_is_owner": True})
    assert inj._owns_selection is False
