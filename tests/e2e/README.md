# End-to-end tests

The unit tests run Scribe against fakes. These cases run the real thing: a
built Scribe, installed in a GNOME OS virtual machine, dictating into real apps
through the real portals. They exist because the bugs that hurt users most so
far, the clipboard not coming back and transcripts running words together,
passed every unit test.

They run locally, not in GitHub CI: they need the VM, a GPU and permissions a
person granted once. Run them before opening a PR that touches dictation,
typing, the worker or the manifest, and before every release. A run takes about
four minutes when the build is cached. Slow machines have their own
[profiles](#slow-machines).

```bash
E2E_SSH="$HOME/VMs/scribe-gnomeos/ssh.sh" tests/e2e/run.sh
```

## What a run does

1. Builds the working tree with `build-aux/scribe-dev.yaml` into a bundle. It
   is not installed on the host.
2. Copies the suite and `tests/data/jfk.wav` into the VM, installs the bundle
   there in place of any Scribe the VM had (its settings, models and granted
   permissions stay), and starts it in the background with debug logging.
3. Runs the cases below. Each dictation goes through `scribe --toggle`, the
   same path as the shortcut, with the clip played into a virtual microphone.
4. Copies the evidence back to `tests/e2e/results/<time>/`: a screenshot and
   Scribe's log for each case, and `summary.txt`.

The summary also says what Whisper ran on, the graphics card or the CPU.

It exits 0 when every check passed, 1 when one failed, and 2 when the VM is not
ready to run the cases.

Other sources of the Scribe under test:

```bash
tests/e2e/run.sh --bundle scribe.flatpak   # a bundle you built yourself
tests/e2e/run.sh --flatpark                # FlatPark's package
tests/e2e/run.sh --installed               # whatever the VM has now
tests/e2e/run.sh --case console            # one case (repeatable)
```

## Slow machines

Scribe's default model, Large v3 Turbo, needs a real graphics card. On a small
machine choose a profile, for one run or for every run with `E2E_PROFILE`:

```bash
tests/e2e/run.sh --profile slow-gpu
```

| Profile | Model | Runs on | Waits for a dictation |
|---|---|---|---|
| `default` | the VM's own setting | the VM's own setting | up to 2 minutes, 3 for the long recording |
| `slow-gpu` | Base | graphics card; stops if the VM has none | twice as long |
| `slow-cpu` | Base | CPU | twice as long |

The cases and their checks are the same in all three. The slow profiles need
the Base model downloaded in the VM, and put Scribe's settings back after the
run. They test Scribe with less accurate transcripts, so run `default` on a
faster machine before a release.

On an Intel N100 (4 cores, integrated graphics), transcribing the 11-second
clip inside the VM took:

| Model | CPU | Graphics card |
|---|---|---|
| Base | 5.7 s | 2.8 s |
| Small | 15.4 s | 8.6 s |
| Large v3 Turbo | not measured | 37.5 s |

## The cases

| Case | What it does | What it checks |
|---|---|---|
| `text-editor` | Copies a random marker in Text Editor, dictates three times, presses Ctrl+V | Each dictation lands and its paste is received; Ctrl+V gives back the marker |
| `long-recording` | Dictates about 46 seconds, which comes back in several segments | The text lands with a space after every sentence |
| `silence` | Records three seconds of nothing | Scribe says it heard nothing, sends no keys, and leaves the clipboard alone |
| `console` | Dictates into GNOME Console, where `cat` writes what arrives to a file | The text reaches the program in the terminal |

Every check reads something saved to disk: the file Text Editor saved, the file
`cat` wrote, and Scribe's own log. None of them reads the clipboard from
outside, which would race with Scribe's own clipboard handling.

Only apps that GNOME OS ships are used, and nothing else is installed.
[`docs/COMPATIBILITY.md`](../../docs/COMPATIBILITY.md) covers other apps and
keyboard layouts, which these cases don't.

## Setting up the VM

The VM is GNOME OS 51 with an SSH login. `E2E_SSH` is the command that logs in
to it; the default is `ssh -p 2222 -o BatchMode=yes claude@127.0.0.1`.

Once per VM, by hand:

1. Install Scribe from a bundle or FlatPark and download a model.
2. Dictate once into any text field, and allow the request to type into other
   apps. GNOME remembers it per app id, so reinstalls keep it. Without it a run
   stops with a setup error.

For Whisper to use the graphics card, the VM needs Vulkan, not only OpenGL.
With QEMU, that is Venus:

```
-machine q35,accel=kvm,memory-backend=mem
-object memory-backend-memfd,id=mem,size=6G,share=on
-device virtio-vga-gl,blob=on,venus=on,hostmem=4G
-display egl-headless,rendernode=/dev/dri/renderD128
```

Without it Scribe falls back to the CPU and says nothing. The summary shows
which one it was.

The suite sets up the rest itself, each run:

- a virtual microphone: a null sink called `fakemic` that clips are played
  into, and the default source `vmic` over its monitor. PipeWire forgets both
  on reboot;
- Text Editor's session and unsaved drafts are deleted before each Text Editor
  case, so that no restored window takes the focus. The VM's Text Editor
  belongs to the suite;
- the overview, which GNOME opens at login, is closed;
- keys are pressed through mutter's own remote-desktop interface, a session of
  its own beside Scribe's.

## Files

- `run.sh`: the host side. Builds, copies, runs, collects.
- `vm/e2e.py`: runs inside the VM. Installs, starts Scribe, runs the cases.
- `vm/shot.py`: screenshots through mutter's screen cast.
