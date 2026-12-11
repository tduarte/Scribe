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

## Building and installing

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
