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

## Apps

| App | Toolkit | Field | Took | Notes |
|---|---|---|---|---|
| Text Editor | GTK4 | document | Paste key | |
| Console | GTK4 / VTE | bash prompt | Paste key | On GNOME 50 VTE needed Ctrl+Shift+V |
| Console | GTK4 / VTE | vim, insert mode | Paste key | |
| Console | GTK4 / VTE | vim, normal mode | Paste key | Bracketed paste inserts the text, it doesn't run as commands |
| Console | GTK4 / VTE | nano | Paste key | |
| Console | GTK4 / VTE | `sudo` password prompt | Paste key | Pasted invisibly and not submitted |
| GNOME Shell | St | overview search | Ctrl+V | |
| Kate | Qt 6 | document | Ctrl+V | |
| Konsole | Qt 6 | bash prompt | Ctrl+Shift+V | |
| WezTerm | own | bash prompt | Paste key | |
| Telegram | Qt | search, phone number | Paste key | |
| Firefox | Gecko | input, textarea, contenteditable, paste-intercepting field | Paste key | All four fields |
| Chromium | Blink, Wayland | the same four fields | Paste key | |
| Chromium | Blink, X11 | the same four fields | Paste key | |
| Google Chrome | Blink | textarea, paste-intercepting field | Paste key | |
| VS Code | Electron | editor, integrated terminal | Paste key | |
| Obsidian | Electron | note | Paste key | |
| Discord | Electron | message box | Paste key | |
| LibreOffice Writer | VCL | document | Paste key | |
| LibreOffice Calc | VCL | selected cell, not in edit mode | Paste key | Text goes into the cell |
| ONLYOFFICE | own | document | Paste key | |
| IntelliJ IDEA | Java / Swing | project search | Paste key | |
| **Emacs** | GTK (pgtk) | buffer | **none** | See below |
| Signal | Electron | — | not tested | Only shows the link-a-phone screen without an account |
| Slack | Electron | — | not tested | Needs an account |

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
