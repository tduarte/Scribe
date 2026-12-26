#!/usr/bin/env python3
"""Scribe's end-to-end cases, run inside the GNOME OS test VM.

    e2e.py [--bundle FILE | --flatpark] [--profile NAME] [--case NAME]...

Installs the Scribe under test (a bundle, FlatPark's package, or whatever is
installed already), starts it in the background with debug logging, and
dictates into Text Editor and Console through a virtual microphone. Every check
reads something saved to disk: the file Text Editor saved, the file `cat`
wrote in Console, and Scribe's own log. Evidence lands in ~/scribe-e2e/results.

tests/e2e/run.sh runs this over SSH from the host; README.md there explains the
one-time setup. Exit status: 0 when every check passed, 1 when any failed,
2 when the VM is not set up to run the cases at all.
"""
import argparse
import os
import random
import re
import shutil
import string
import subprocess
import sys
import time
import traceback
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # ~/scribe-e2e
WORK = ROOT / "work"
RESULTS = ROOT / "results"
CLIP = ROOT / "data" / "jfk.wav"
APP = "io.github.tduarte.Scribe"
UNIT = "scribe-e2e"
# Scribe's output. Not the journal: flatpak moves the app into a scope of its
# own, so its lines are not filed under the unit that started it.
SCRIBE_LOG = WORK / "scribe.log"
EDITOR_STATE = Path.home() / ".local/share/org.gnome.TextEditor"
FLATPARK_REF = "https://dl.flatpark.org/io.github.tduarte.Scribe.flatpakref"
# Words of the clip that every transcription so far has got right. The "ask"
# before them is left out: the Base model sometimes hears "asked".
PHRASE = "not what your country can do for you"
# How to transcribe on the machine at hand. A profile changes the model, where
# it runs and how long a dictation may take, never what is checked. "settings"
# are Scribe's own, put back after the run; the default leaves them alone.
MODELS = Path.home() / f".var/app/{APP}/data/models"
PROFILES = {
    "default": {"settings": {}, "patience": 1},
    "slow-gpu": {"settings": {"active-model": "base", "accelerator": "gpu"}, "patience": 2},
    "slow-cpu": {"settings": {"active-model": "base", "accelerator": "cpu"}, "patience": 2},
}
MODEL_FILES = {"base": "ggml-base-q5_1.bin"}
patience = 1  # multiplies the wait for a dictation; set from the profile

# Over SSH there is no session environment; find the user's bus ourselves.
os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS",
                      f"unix:path={os.environ['XDG_RUNTIME_DIR']}/bus")

import gi  # noqa: E402

from gi.repository import Gio, GLib  # noqa: E402


class SetupError(Exception):
    """The VM can't run the cases. Not a test failure."""


def sh(*cmd, check=True, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=check, text=True, capture_output=True, **kw)


def log(msg: str) -> None:
    print(msg, flush=True)


# --- Keyboard ---------------------------------------------------------------
# mutter's own RemoteDesktop interface, not the portal Scribe uses, so the
# driver and the app under test never share a session.

RD = "org.gnome.Mutter.RemoteDesktop"
KEYS = {"ctrl": 0xFFE3, "shift": 0xFFE1, "alt": 0xFFE9, "enter": 0xFF0D,
        "end": 0xFF57, "home": 0xFF50}


class Keyboard:
    def __init__(self) -> None:
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.session = self.bus.call_sync(
            RD, "/org/gnome/Mutter/RemoteDesktop", RD, "CreateSession", None,
            GLib.VariantType("(o)"), 0, -1, None)[0]
        self._call("Start")

    def _call(self, method, args=None) -> None:
        self.bus.call_sync(RD, self.session, RD + ".Session", method, args,
                           GLib.VariantType("()"), 0, -1, None)

    def _sym(self, sym: int, down: bool) -> None:
        self._call("NotifyKeyboardKeysym", GLib.Variant("(ub)", (sym, down)))
        GLib.usleep(20_000)

    def key(self, chord: str) -> None:
        syms = [KEYS.get(k, ord(k) if len(k) == 1 else None) for k in chord.split("+")]
        assert None not in syms, chord
        for s in syms:
            self._sym(s, True)
        for s in reversed(syms):
            self._sym(s, False)
        time.sleep(0.3)

    def type(self, text: str) -> None:
        for ch in text:
            assert ch.isascii() and ch.isprintable(), "type() takes printable ASCII"
            shift = ch.isupper() or ch in '~!@#$%^&*()_+{}|:"<>?'
            if shift:
                self._sym(KEYS["shift"], True)
            self._sym(ord(ch), True)
            self._sym(ord(ch), False)
            if shift:
                self._sym(KEYS["shift"], False)
        time.sleep(0.3)

    def close(self) -> None:
        try:
            self._call("Stop")
        except GLib.Error:
            pass


# --- Scribe -----------------------------------------------------------------

def install(bundle: str | None, flatpark: bool) -> None:
    """Replace every user install of Scribe with the one under test. Its app
    data (settings, models, history, granted permissions) is kept."""
    if not bundle and not flatpark:
        return
    sh("flatpak", "kill", APP, check=False)
    refs = sh("flatpak", "list", "--user", "--app", "--columns=ref").stdout.split()
    for ref in refs:
        # Listed as APP/ARCH/BRANCH, without the app/ prefix.
        if ref.removeprefix("app/").split("/")[0] == APP:
            log(f"uninstalling {ref} (keeping its data)")
            sh("flatpak", "uninstall", "--user", "-y", "--noninteractive", ref)
    if bundle:
        log(f"installing {bundle}")
        sh("flatpak", "install", "--user", "-y", "--noninteractive", "--bundle", bundle)
    else:
        log("installing from FlatPark")
        sh("flatpak", "install", "--user", "-y", "--noninteractive", "--from", FLATPARK_REF)


def restore_settings(before: dict[str, str]) -> None:
    for key, value in before.items():
        scribe_setting(key, value)


def describe_install() -> str:
    info = sh("flatpak", "info", APP, check=False)
    if info.returncode:
        raise SetupError(f"{APP} is not installed in the VM")
    fields = dict(re.findall(r"^\s*(\w[\w ]*?):\s*(.+)$", info.stdout, re.M))
    return (f"{APP} {fields.get('Version', '?')} branch {fields.get('Branch', '?')}"
            f" from {fields.get('Origin', '?')}, commit {fields.get('Commit', '?')[:12]}")


def log_mark() -> int:
    return SCRIBE_LOG.stat().st_size if SCRIBE_LOG.exists() else 0


def log_since(mark: int) -> str:
    with open(SCRIBE_LOG, "rb") as f:
        f.seek(mark)
        return f.read().decode("utf-8", "replace")


def scribe_setting(key: str, value: str | None = None) -> str:
    """Read one of Scribe's settings, or write VALUE to it."""
    args = ["get", APP, key] if value is None else ["set", APP, key, value]
    return sh("flatpak", "run", "--command=gsettings", APP, *args).stdout.strip()


def apply_profile(name: str) -> dict[str, str]:
    """Put the profile's settings in place, with Scribe stopped. Returns what
    they were, to put back afterwards."""
    wanted = PROFILES[name]["settings"]
    model = wanted.get("active-model")
    if model and not (MODELS / MODEL_FILES[model]).exists():
        raise SetupError(f"profile {name} needs the {model} model; download it in the VM's "
                         f"Scribe, or put {MODEL_FILES[model]} in {MODELS}")
    before = {key: scribe_setting(key) for key in wanted}
    for key, value in wanted.items():
        scribe_setting(key, value)
    return before


def processor(text: str) -> str:
    """What Whisper ran on, from its own log: the graphics card's name, "CPU",
    or "" if no model was loaded. The silence detector's lines, which always
    say that it found no GPU, don't count."""
    if re.search(r"using Vulkan\d+ backend", text):
        card = re.search(r"ggml_vulkan: 0 = (.+?) \|", text)
        return card[1] if card else "Vulkan"
    return "CPU" if "whisper_model_load:" in text else ""


def start_scribe() -> None:
    sh("flatpak", "kill", APP, check=False)
    sh("systemctl", "--user", "stop", UNIT, check=False)
    sh("systemctl", "--user", "reset-failed", UNIT, check=False)
    time.sleep(1)
    SCRIBE_LOG.write_text("")
    sh("systemd-run", "--user", f"--unit={UNIT}", "--collect",
       f"-pStandardOutput=append:{SCRIBE_LOG}", f"-pStandardError=append:{SCRIBE_LOG}",
       "flatpak", "run", "--env=SCRIBE_LOG=DEBUG", APP, "--background")
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    for _ in range(60):
        owned = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                              "org.freedesktop.DBus", "NameHasOwner",
                              GLib.Variant("(s)", (APP,)), GLib.VariantType("(b)"),
                              0, -1, None)[0]
        if owned:
            time.sleep(3)  # let it bring up its audio stream and shortcut
            return
        time.sleep(0.5)
    raise SetupError(f"Scribe did not start; see {SCRIBE_LOG}")


def stop_scribe() -> None:
    sh("systemctl", "--user", "stop", UNIT, check=False)


def dictate(audio: Path | None, *, silence: float = 0, timeout: float = 120) -> str:
    """One dictation through Scribe's --toggle, the same path as a press of
    the shortcut. Plays AUDIO into the virtual microphone, or records SILENCE
    seconds of nothing. Returns Scribe's log for this dictation."""
    mark = log_mark()
    sh("flatpak", "run", APP, "--toggle")
    time.sleep(1.5)
    if audio:
        sh("pw-play", "--target", "fakemic", str(audio))
    else:
        time.sleep(silence)
    time.sleep(0.5)
    sh("flatpak", "run", APP, "--toggle")
    deadline = time.time() + timeout * patience
    while time.time() < deadline:
        if "state -> idle" in log_since(mark):
            time.sleep(1.5)  # the clipboard restore runs just after
            return log_since(mark)
        time.sleep(0.5)
    return log_since(mark) + "\n[e2e] timed out waiting for Scribe to go idle\n"


def delivered(text: str) -> bool:
    return "state -> idle delivered" in text and "receipt after" in text


# --- Apps -------------------------------------------------------------------

def close_apps() -> None:
    sh("pkill", "-x", "gnome-text-edit", check=False)  # comm is cut to 15 chars
    sh("pkill", "-x", "kgx", check=False)
    time.sleep(1)


def leave_overview() -> None:
    """GNOME opens the overview at login, and it keeps the keyboard from any
    window started under it."""
    Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
        "org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Set",
        GLib.Variant("(ssv)", ("org.gnome.Shell", "OverviewActive", GLib.Variant("b", False))),
        None, 0, -1, None)
    time.sleep(1)


def open_editor(path: Path) -> None:
    """Text Editor with PATH as its only window. Its session and unsaved
    drafts go first: a restored draft window takes the focus otherwise."""
    close_apps()
    shutil.rmtree(EDITOR_STATE, ignore_errors=True)
    path.write_text("")
    sh("systemd-run", "--user", "--collect", "gnome-text-editor", "--new-window", str(path))
    time.sleep(4)


def screenshot(name: str) -> None:
    shot = Path(__file__).with_name("shot.py")
    sh(sys.executable, str(shot), str(RESULTS / f"{name}.png"), check=False)


def normalize(text: str) -> str:
    return re.sub(r"[^a-z ]+", "", text.lower().replace("\n", " "))


def make_long_clip(times: int) -> Path:
    """The clip several times over, with half a second between: long enough
    that the transcription comes back in several segments."""
    out = WORK / f"jfk-x{times}.wav"
    with wave.open(str(CLIP)) as src:
        params, frames = src.getparams(), src.readframes(src.getnframes())
    gap = b"\0" * (params.sampwidth * params.nchannels * params.framerate // 2)
    with wave.open(str(out), "wb") as dst:
        dst.setparams(params)
        dst.writeframes(gap.join([frames] * times))
    return out


# --- Cases ------------------------------------------------------------------

class Case:
    def __init__(self, name: str) -> None:
        self.name, self.checks, self.logs = name, [], []

    def check(self, label: str, ok: bool, detail: str = "") -> None:
        self.checks.append((label, bool(ok), detail))
        log(f"  {'PASS' if ok else 'FAIL'}  {label}" + (f": {detail}" if detail and not ok else ""))

    @property
    def passed(self) -> bool:
        return all(ok for _, ok, _ in self.checks)


def sentinel() -> str:
    return "E2E-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))


def copy_sentinel(kb: Keyboard, mark: str) -> None:
    """Type MARK as the first line, copy it, and leave the cursor on a new
    line below it."""
    kb.type(mark)
    kb.key("ctrl+a")
    kb.key("ctrl+c")
    kb.key("ctrl+end")
    kb.key("enter")


def case_text_editor(kb: Keyboard, c: Case) -> None:
    """Three dictations in a row into Text Editor, then Ctrl+V: the text lands
    each time, and what was copied before is still on the clipboard."""
    path = WORK / "text-editor.txt"
    open_editor(path)
    mark = sentinel()
    copy_sentinel(kb, mark)
    for i in range(3):
        out = dictate(CLIP)
        c.logs.append(out)
        c.check(f"dictation {i + 1} pasted and received", delivered(out),
                "no receipt in Scribe's log")
        kb.key("enter")
    kb.key("ctrl+v")
    kb.key("ctrl+s")
    time.sleep(1)
    screenshot(c.name)
    lines = [ln for ln in path.read_text().splitlines() if ln.strip()]
    c.check("the copied text was untouched before dictating",
            lines[:1] == [mark], repr(lines[:1]))
    spoken = lines[1:-1]
    c.check("each dictation landed in the document",
            len(spoken) == 3 and all(PHRASE in normalize(s) for s in spoken),
            repr(spoken))
    c.check("Ctrl+V after three dictations pastes what was copied before",
            lines[-1:] == [mark], repr(lines[-1:]))


def case_long_recording(kb: Keyboard, c: Case) -> None:
    """About 46 s of speech, which comes back in several segments: they are
    joined with spaces. Whisper drops some of the repeats, so the count of the
    phrase says nothing; that the text is there and spaced does."""
    path = WORK / "long-recording.txt"
    open_editor(path)
    out = dictate(make_long_clip(4), timeout=180)
    c.logs.append(out)
    c.check("the long dictation was pasted and received", delivered(out),
            "no receipt in Scribe's log")
    kb.key("ctrl+s")
    time.sleep(1)
    screenshot(c.name)
    text = path.read_text()
    c.check("the recording was transcribed into the document",
            PHRASE in normalize(text), repr(text[:200]))
    glued = re.findall(r"\w[.,!?;:][A-Za-z]\w*", text)
    c.check("segments are separated by spaces", not glued, f"glued: {glued[:3]}")


def case_silence(kb: Keyboard, c: Case) -> None:
    """A dictation with nothing said types nothing and leaves the clipboard
    alone."""
    path = WORK / "silence.txt"
    open_editor(path)
    mark = sentinel()
    copy_sentinel(kb, mark)
    out = dictate(None, silence=3)
    c.logs.append(out)
    c.check("Scribe reports that it heard nothing",
            "No speech heard" in out or "Nothing recognized" in out,
            "no 'No speech heard' or 'Nothing recognized' in the log")
    c.check("nothing was sent to the app", "rung " not in out, "Scribe tried to paste")
    kb.key("ctrl+v")
    kb.key("ctrl+s")
    time.sleep(1)
    screenshot(c.name)
    lines = [ln for ln in path.read_text().splitlines() if ln.strip()]
    c.check("the document holds only the copied text, pasted back",
            lines == [mark, mark], repr(lines))


def case_console(kb: Keyboard, c: Case) -> None:
    """A dictation into GNOME Console, where `cat` writes what arrives to a
    file."""
    out_file = WORK / "console.txt"
    out_file.unlink(missing_ok=True)
    close_apps()
    sh("systemd-run", "--user", "--collect", "kgx", "--", "sh", "-c", f"cat > '{out_file}'")
    time.sleep(4)
    out = dictate(CLIP)
    c.logs.append(out)
    c.check("the dictation was pasted and received", delivered(out),
            "no receipt in Scribe's log")
    screenshot(c.name)
    kb.key("enter")
    kb.key("ctrl+d")
    time.sleep(1)
    text = out_file.read_text() if out_file.exists() else ""
    c.check("the text reached the program in the terminal",
            PHRASE in normalize(text), repr(text[:200]))


CASES = {
    "text-editor": case_text_editor,
    "long-recording": case_long_recording,
    "silence": case_silence,
    "console": case_console,
}


# --- Setup ------------------------------------------------------------------

def ensure_virtual_mic() -> None:
    """A null sink to play clips into, and a source over its monitor that is
    the default microphone. PipeWire forgets both on reboot, so this runs every
    time, before Scribe opens its stream."""
    sinks = sh("pactl", "list", "short", "sinks").stdout
    if "fakemic" not in sinks:
        sh("pactl", "load-module", "module-null-sink", "sink_name=fakemic",
           "sink_properties=device.description=FakeMic")
    sources = sh("pactl", "list", "short", "sources").stdout
    if not re.search(r"\svmic\s", sources):
        sh("pactl", "load-module", "module-remap-source", "source_name=vmic",
           "master=fakemic.monitor", "source_properties=device.description=VirtualMic")
    sh("pactl", "set-default-source", "vmic")


def preflight() -> None:
    for tool in ("gnome-text-editor", "kgx", "pw-play", "pactl"):
        if not shutil.which(tool):
            raise SetupError(f"{tool} is missing from the VM")
    if not CLIP.exists():
        raise SetupError(f"{CLIP} is missing")
    perms = sh("flatpak", "permissions", "remote-desktop", check=False).stdout
    if APP not in perms:
        raise SetupError(
            "Scribe has no remote-desktop permission yet. In the VM, start Scribe, "
            "dictate once into any text field and allow the request; "
            "see tests/e2e/README.md")
    ensure_virtual_mic()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--bundle", help="install this .flatpak bundle first")
    source.add_argument("--flatpark", action="store_true", help="install FlatPark's package first")
    parser.add_argument("--case", action="append", choices=CASES,
                        help="run only this case (repeatable)")
    parser.add_argument("--profile", choices=PROFILES, default="default",
                        help="model, processor and time limits to test with")
    args = parser.parse_args()
    global patience
    patience = PROFILES[args.profile]["patience"]
    started = time.time()

    shutil.rmtree(RESULTS, ignore_errors=True)
    RESULTS.mkdir(parents=True)
    WORK.mkdir(parents=True, exist_ok=True)
    before = {}
    try:
        install(args.bundle, args.flatpark)
        under_test = describe_install()
        preflight()
        log(f"testing {under_test}, profile {args.profile}")
        stop_scribe()
        sh("flatpak", "kill", APP, check=False)
        before = apply_profile(args.profile)
        start_scribe()
        leave_overview()
    except (SetupError, subprocess.CalledProcessError, GLib.Error) as exc:
        restore_settings(before)
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) else ""
        log(f"SETUP FAILED: {exc} {detail}".strip())
        return 2

    kb = Keyboard()
    results = []
    try:
        for name in args.case or CASES:
            log(f"\n{name}")
            c = Case(name)
            try:
                CASES[name](kb, c)
            except Exception:
                c.check("the case ran to the end", False, traceback.format_exc(limit=3))
                screenshot(name)
            (RESULTS / f"{name}.log").write_text("\n".join(c.logs))
            results.append(c)
    finally:
        kb.close()
        close_apps()
        stop_scribe()
        restore_settings(before)

    ran_on = processor(log_since(0))
    if args.profile == "slow-gpu" and ran_on == "CPU":
        log("\nSETUP FAILED: Scribe found no graphics card in the VM and used the CPU; "
            "use --profile slow-cpu, or see tests/e2e/README.md")
        return 2

    failed = [c for c in results if not c.passed]
    summary = [f"Scribe end-to-end: {under_test}",
               f"profile {args.profile}, transcribed on: {ran_on or 'nothing'}, "
               f"{time.time() - started:.0f} s", ""]
    for c in results:
        summary.append(f"{'PASS' if c.passed else 'FAIL'}  {c.name}")
        summary += [f"        {'ok  ' if ok else 'FAIL'}  {label}"
                    + (f"\n              {detail}" if detail and not ok else "")
                    for label, ok, detail in c.checks]
    summary += ["", f"{len(results) - len(failed)} of {len(results)} cases passed"]
    (RESULTS / "summary.txt").write_text("\n".join(summary) + "\n")
    log("\n" + "\n".join(summary))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
