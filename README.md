<div align="center">

<img src="docs/scribe-icon.png" width="128" alt="">

# Scribe

**Dictate anywhere on your GNOME desktop.**
Scribe turns what you say into text, in whatever app you're using.

[![CI](https://github.com/tduarte/Scribe/actions/workflows/ci.yml/badge.svg)](https://github.com/tduarte/Scribe/actions/workflows/ci.yml)

[![Get it on FlatPark](https://flatpark.org/badges/get-it-on-flatpark.svg)](https://flatpark.org/apps/io.github.tduarte.Scribe/)

<img src="data/screenshots/main.png" width="720" alt="Scribe's main window, showing the shortcut to hold and the active model">

</div>

Transcription runs entirely on your own machine with
[whisper.cpp](https://github.com/ggml-org/whisper.cpp), GPU-accelerated through
Vulkan. Nothing you say leaves the computer, and once a model is downloaded
Scribe works completely offline.

## Performance

Measured on an AMD Radeon RX 9070 XT (RDNA4, `gfx1201`, RADV) with
`large-v3-turbo-q5_0`, transcribing an 11-second clip:

| Backend | Time | Speed |
|---|---|---|
| Vulkan | **0.22 s** | 50x realtime |
| CPU (Ryzen 9 9900X) | 9.47 s | 1.2x realtime |

Vulkan is worth roughly a **43x speedup** on this model, which is what makes the
larger, more accurate models usable for dictation. Note the reverse holds for
`tiny`: it is so small that dispatch overhead dominates and the CPU is slightly
faster, so the GPU only starts paying off from `small` upwards.

## Requirements

- GNOME 48 or newer (the GlobalShortcuts portal landed in 48; developed against 50, built on the GNOME 51 runtime)
- Wayland
- A GPU with Vulkan for acceleration — otherwise it falls back to the CPU
- A 64-bit CPU: x86_64 with AVX2, meaning roughly 2013 or newer, or aarch64
  with ARMv8.2 dot product, such as any Apple Silicon Mac or Snapdragon X

## Installing

Scribe is published on [FlatPark](https://flatpark.org/apps/io.github.tduarte.Scribe/).
With [Flatpak set up](https://flatpak.org/setup/), add FlatPark and Flathub
(which provides the GNOME runtime), then install:

```bash
flatpak remote-add --user --if-not-exists flatpark https://dl.flatpark.org/flatpark.flatpakrepo
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user flatpark io.github.tduarte.Scribe
```

Or download the
[`.flatpakref`](https://dl.flatpark.org/io.github.tduarte.Scribe.flatpakref) and
open it with your software installer. Updates arrive with `flatpak update` and
through GNOME Software.

The first run explains the two permissions GNOME is about to ask for (the
global shortcut, and the Remote Desktop grant used for pasting) before
requesting each one, then asks which speech model to download. Models are stored
in `~/.var/app/io.github.tduarte.Scribe/data/models/` and verified by sha256.

If you installed Scribe before it was on FlatPark, from
`tduarte.github.io/Scribe`, that copy no longer gets updates: `flatpak update`
says so and tells you to move. Run
`flatpak uninstall --user io.github.tduarte.Scribe` first, then install as
above. Your settings, history and models are kept.

## Building

```bash
flatpak install flathub org.gnome.Platform//51 org.gnome.Sdk//51 org.flatpak.Builder
flatpak run org.flatpak.Builder --user --install --force-clean build build-aux/scribe-dev.yaml
flatpak run io.github.tduarte.Scribe
```

`org.flatpak.Builder` is flatpak-builder packaged as a Flatpak, so the build
needs nothing from the host beyond Flatpak itself and is the same version
everywhere.

## Using it

Hold your shortcut while you speak, and release it when you have finished. A
rising chime means Scribe is listening and a falling one means it is
transcribing; GNOME also shows its own microphone indicator in the top bar while
recording.

Scribe also appears under **Quick Settings → Background Apps** with its current
state, which is where you can quit it.

### Recording indicator

For a floating indicator, turn on the **Scribe Indicator** extension for GNOME
Shell, from [`extension/`](extension/README.md). Scribe sets it up itself: press
**Install** beside **Show a recording indicator** in its preferences, log out
and back in, and the button becomes a switch: turn it on. Scribe keeps the
extension up to date with each release. The extension shows a live level meter
while you speak, then a spinner while Scribe transcribes, and a short message
when nothing was recognized. Click it to stop recording, or drag it to move it.
GNOME gives apps no way to float a window without it taking the keyboard focus,
which would send the paste to the wrong place, so the indicator has to be drawn
by the shell itself. See [docs/PORTAL-FINDINGS.md](docs/PORTAL-FINDINGS.md).
Turning the switch off turns the extension off, without removing it.

## Notable behaviour worth knowing

- **GNOME 50 never sends a key-up for global shortcuts.** It forwards keyboard
  auto-repeat as repeated `Activated` signals and no `Deactivated` at all, so
  "release" is reconstructed from the timing. GNOME 51 does send
  `Deactivated`. Details and measurements in
  [docs/PORTAL-FINDINGS.md](docs/PORTAL-FINDINGS.md).
- **Text is pasted, not typed.** mutter resolves synthetic keysyms against your
  active keyboard layout and silently drops anything not on it, which truncates
  transcriptions at the first accented character. Pasting carries arbitrary
  Unicode intact.
- **Terminals work without a second shortcut.** No one paste shortcut works
  everywhere — terminals use Ctrl+Shift+V, most other applications Ctrl+V — and
  a sandboxed app on GNOME cannot see which application has focus. Scribe sends
  each shortcut in turn and stops as soon as something reads the clipboard.
- **Consent is asked once.** The RemoteDesktop grant is persisted with a restore
  token, so dictation does not prompt every session.

## Known limitations

What matters to Scribe is how an app is built, not which app it is, so it was
tested across toolkits, programming languages and packaging: GTK 4, Qt,
Electron, Rust, Java, the Gecko and Blink browser engines, and apps with a
toolkit of their own; Wayland apps and X11 ones; in Flatpaks and outside them.
Dictation landed in nearly all of them. Where it doesn't land, the text stays on
the clipboard. The full results are in
[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md).

- **Emacs** doesn't paste: none of the shortcuts Scribe sends pastes there by
  default. Press Ctrl+Y, or bind the Paste key to `clipboard-yank`.
- **Non-Latin layouts** such as Russian: apps that only paste with Ctrl+V or
  Ctrl+Shift+V (Kate, Konsole, the Shell search) don't receive the text.
- **Keys still held when the paste is sent** break it. With push-to-talk,
  release the whole shortcut together.
- **Recordings stop at 60 seconds.** In toggle mode, the next press after that
  starts a new recording.

## Development

The unit tests import the app modules, which need PyGObject and the GTK,
libadwaita, GStreamer and libsoup typelibs. Rather than installing those on the
host, run them in a [distrobox](https://distrobox.it/), which works the same on
any distribution:

```bash
distrobox create -n Scribe -i registry.fedoraproject.org/fedora-toolbox:44 --yes
distrobox enter Scribe -- sudo dnf install -y \
    python3-gobject python3-pytest gtk4 libadwaita gstreamer1 libsoup3
distrobox enter Scribe -- python3 -m pytest tests -q
```

Before a PR that touches dictation, typing, the worker or the manifest, and
before a release, run the end-to-end cases. They build the working tree,
install it in a GNOME OS virtual machine and dictate into Text Editor and
Console through a virtual microphone. They run locally, not in CI;
[`tests/e2e/README.md`](tests/e2e/README.md) covers the VM they need.

```bash
E2E_SSH="$HOME/VMs/scribe-gnomeos/ssh.sh" tests/e2e/run.sh
```

The portal spikes in `spikes/` are runnable against a built Flatpak and are how
the findings above were established:

```bash
flatpak run --command=spike-shortcuts io.github.tduarte.Scribe
flatpak run --command=spike-inject    io.github.tduarte.Scribe both
```

## Licence

GPL-3.0-or-later. Whisper models are downloaded from
[ggerganov/whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp) and carry
their own licences.
