# Scribe Indicator

A GNOME Shell extension that shows what Scribe is doing while you dictate:

- a live level meter while it records, with a button to cancel;
- a spinner while it transcribes and inserts the text;
- a short message afterwards when nothing was recognized or something failed.

Click the pill to stop recording, or drag it to move it. It remembers where you
put it, on whichever monitor you are using. **Reset** in the extension's
preferences puts it back at the bottom centre. To turn the indicator off without
removing the extension, switch off **Show a recording indicator** in Scribe's
preferences.

## Why an extension

Scribe cannot draw this itself. Mutter implements no layer-shell, and in its
default focus mode it focuses every new window, so an overlay window from Scribe
would take the keyboard focus. The transcript would then be pasted into the
overlay instead of the app you were typing in. The shell's own chrome never
takes the focus. [`docs/PORTAL-FINDINGS.md`](../docs/PORTAL-FINDINGS.md) has the
details.

## How it talks to Scribe

Scribe exports `io.github.tduarte.Scribe.Indicator` on its application object,
`/io/github/tduarte/Scribe`, on the session bus (see
[`src/indicator.py`](../src/indicator.py)):

| Member | Kind | |
|---|---|---|
| `State` | property `s` | `idle`, `recording`, `transcribing` or `delivering` |
| `Enabled` | property `b` | Scribe's "Show a recording indicator" preference |
| `Level` | signal `(d)` | microphone level, 0 to 1, about 30 times a second while recording |
| `Notice` | signal `(ss)` | kind (`info` or `error`) and text, to show and fade |

Stopping and cancelling go through the actions every GApplication exports on
`org.gtk.Actions`: `toggle` and `cancel`. The extension never starts Scribe: it
calls without auto-start and shows nothing until Scribe is running.

## Installing

Scribe's Flatpak carries a copy of the extension, and its preferences install
it: **Install** beside **Show a recording indicator** copies it into
`~/.local/share/gnome-shell/extensions/scribe-indicator@tduarte.github.io`.
GNOME Shell only looks for new extensions when you log in, so log out and back
in. The button is then a switch: turning it on asks GNOME Shell to enable the
extension, if it is off. Turning it off only hides the indicator, and leaves
the extension on. Each time Scribe starts, it
brings that copy up to date with its own version, and GNOME Shell runs the new
code from the next login. See [`src/shell_extension.py`](../src/shell_extension.py).

For this, Scribe's sandbox can write to that one folder and nowhere else in
`~/.local/share`, and can talk to `org.gnome.Shell.Extensions`, the service
GNOME's Extensions app uses, to ask whether the extension is on and to turn it
on. Because GNOME Shell runs the extension's code outside any sandbox, the
folder permission means trusting Scribe as much as an app without one.
Scribe already has that much reach once you let it paste through Remote
Desktop, which lets it type into any window.

## Building by hand

```bash
build-aux/pack-extension.sh
gnome-extensions install --force _build-extension/scribe-indicator@tduarte.github.io.shell-extension.zip
```

On Wayland, GNOME Shell loads a newly installed extension at the next login.
Then enable it in the Extensions app, or with:

```bash
gnome-extensions enable scribe-indicator@tduarte.github.io
```

The zip is also the file to upload to
[extensions.gnome.org](https://extensions.gnome.org/upload/).
