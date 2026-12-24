# Where dictation lands, and where it doesn't

Scribe puts the transcript on the clipboard and sends a paste shortcut through
the RemoteDesktop portal. It tries three shortcuts in order and stops as soon
as the focused app reads the clipboard:

1. the dedicated **Paste** key (`XF86Paste`)
2. **Ctrl+Shift+V**
3. **Ctrl+V**

This page records which one each app took, and the situations where none of
them land. Every run below was made with Scribe's window closed, running only
in the background.

Measured on GNOME OS 51 (GNOME Shell 51.2, Wayland, 1920×1080), Scribe 0.2.1
built from `main` at 120a43f, model `turbo`, language `auto`. The audio was
played into a virtual microphone, and the shortcut and clicks were sent through
mutter's remote-desktop API. GTK3 apps were left out on purpose.

## Kinds of apps

Whether a paste lands depends on how an app is built: its toolkit decides which
shortcuts it takes and how it reads the clipboard. The apps below were picked to
cover different toolkits, programming languages, browser engines and packaging,
in Flatpaks and outside them. Each stands in for others built the same way, so
read this as a list of kinds of apps, not of supported ones.

| Toolkit | App | Field | Took | Notes |
|---|---|---|---|---|
| GTK4 | Text Editor | document | Paste key | |
| GTK4 / VTE | Console | bash prompt | Paste key | On GNOME 50 VTE needed Ctrl+Shift+V |
| GTK4 / VTE | Console | vim, insert mode | Paste key | |
| GTK4 / VTE | Console | vim, normal mode | Paste key | Bracketed paste inserts the text, it doesn't run as commands |
| GTK4 / VTE | Console | nano | Paste key | |
| GTK4 / VTE | Console | `sudo` password prompt | Paste key | Pasted invisibly and not submitted |
| St | GNOME Shell | overview search | Ctrl+V | |
| Qt 6 | Kate | document | Ctrl+V | |
| Qt 6 | Konsole | bash prompt | Ctrl+Shift+V | |
| own, in Rust | WezTerm | bash prompt | Paste key | |
| Qt | Telegram | search, phone number | Paste key | |
| Gecko | Firefox | input, textarea, contenteditable, paste-intercepting field | Paste key | All four fields |
| Blink, Wayland | Chromium | the same four fields | Paste key | |
| Blink, X11 | Chromium | the same four fields | Paste key | |
| Blink | Google Chrome | textarea, paste-intercepting field | Paste key | |
| Electron | VS Code | editor, integrated terminal | Paste key | |
| Electron | Obsidian | note | Paste key | |
| Electron | Discord | message box | Paste key | |
| VCL | LibreOffice Writer | document | Paste key | |
| VCL | LibreOffice Calc | selected cell, not in edit mode | Paste key | Text goes into the cell |
| own | ONLYOFFICE | document | Paste key | |
| Java / Swing | IntelliJ IDEA | project search | Paste key | |
| GTK (pgtk) | **Emacs** | buffer | **none** | See below |
| Electron | Signal | — | not tested | Only shows the link-a-phone screen without an account |
| Electron | Slack | — | not tested | Needs an account |

The paste-intercepting field calls `preventDefault()` and inserts the text
itself, as many web apps do. It still received the paste event with the full
text.

### Emacs

Emacs has no default binding for the Paste key. **Ctrl+V** is `scroll-up` there,
so the last fallback scrolls the buffer, and Scribe reports that nothing read
the clipboard. The text is still on the clipboard, and **Ctrl+Y** yanks it.
Binding the Paste key fixes it; this was tested:

```elisp
(global-set-key (kbd "<XF86Paste>") #'clipboard-yank)
```

## Situations

| Situation | Result |
|---|---|
| Accents and other scripts (German, Portuguese, Russian, Chinese) | Pasted intact |
| A 55-second dictation | Pasted |
| Holding the real shortcut (push-to-talk) | Works end to end. GNOME 51 sends `Deactivated` on release, unlike GNOME 50 |
| Dvorak layout | Works |
| **Russian layout** | **Fails in apps that need Ctrl+V or Ctrl+Shift+V** |
| **A modifier still held when the paste is sent** | **Fails** |
| Several dictations in a row | Pasted, and your clipboard is restored after each one |
| **Recording past the 60-second limit, in toggle mode** | **Cut off, and the next press starts a new recording** |
| No text field focused | "Dictation failed — nothing read the clipboard". The text stays on the clipboard; better wording is [#38](https://github.com/tduarte/Scribe/issues/38) |
| RemoteDesktop permission denied | "Dictation failed — clipboard access was not granted". Asked again on the next dictation; granting it then delivers the waiting text |

### Non-Latin layouts

Tracked in [#35](https://github.com/tduarte/Scribe/issues/35).

Scribe sends the paste shortcuts as keysyms. When the active layout has no `v`,
as with Russian, mutter has nothing to press and **Ctrl+V and Ctrl+Shift+V do
nothing**. This holds even with a US layout configured second. Apps that take
the Paste key (most of the table) are unaffected; Kate, Konsole and the Shell
search are not.

Sending the physical key instead works. With Russian active, a keycode
Ctrl+V (evdev 29 + 47) pasted in Kate where the keysym did not. On Dvorak the
physical V key types `k`, so the keycode has to come from the active keymap:
the key that produces `v` in any of its groups, falling back to the physical V
key only when no group has one.

### Held modifiers

Tracked in [#36](https://github.com/tduarte/Scribe/issues/36).

Keys the user is still holding combine with the keys Scribe sends. With Shift,
Alt or Super held, none of the three shortcuts pasted in Text Editor or Kate.
Ctrl held still worked in Kate, because Ctrl+V stays Ctrl+V. With Alt held in
Kate, the combined shortcut also toggled Kate's vi input mode.

This matters for push-to-talk. Recording stops when the last key of the
shortcut comes up, and a short clip transcribes in about 0.25 s on a GPU. The
three shortcuts take about 0.7 s in total:

- releasing Space and then Ctrl+Alt **0.3 s later**: the first two shortcuts
  failed, and Ctrl+V landed once the keys were up;
- releasing Ctrl+Alt **0.8 s later**: all three failed and the dictation was
  not pasted.

In both cases the text is left on the clipboard.

### Fixed while testing

Two bugs turned up during these runs and are fixed in the same change as this
page:

- **Clipboard restore stopped after the first dictation.** From the second
  dictation in a row, the clipboard to save was Scribe's own previous
  selection, which mutter won't let a session read, so nothing was restored.
  Scribe now tracks whether it owns the clipboard (`SelectionOwnerChanged`)
  and saves what it is serving in that case.
- **Sentences ran together in longer dictations** (`country.Ask`), because
  Whisper's segments were joined without a separator. They are now joined
  with a space, except between CJK characters and before closing punctuation.

### The 60-second limit in toggle mode

Tracked in [#37](https://github.com/tduarte/Scribe/issues/37).

`max-recording-seconds` stops a recording at 60 seconds and pastes what was
heard so far. Anything said after that is dropped. In toggle mode the user
still believes they are recording, so their next press, meant as *stop*,
starts a new recording instead.

## Not tested

- a clipboard manager running alongside Scribe
- changing focus while a dictation is being transcribed (the paste goes to
  whatever has focus when transcription finishes)
- logging out and back in, and rebooting
- several monitors, an X11 session, and GTK3 apps

## Reproducing

The tooling lives outside the repository: a GNOME OS VM driven over SSH, a
small daemon that clicks and types through `org.gnome.Mutter.RemoteDesktop`,
and a page with the four web fields. Each run reads Scribe's debug log
(`SCRIBE_LOG=DEBUG`), where the lines `rung N: sending …` and
`receipt after …` say which shortcut landed.
