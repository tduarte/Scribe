#!/usr/bin/env python3
"""Does a window mapped without an activation token take the focus?

This is option 3 of issue #17: could Scribe show its own overlay window while
recording, without taking the focus from the app the transcript is for? Run it
with a delay, then click into another application before the window appears:

    sleep 3; python3 spikes/spike_focus.py

It maps a plain GTK4 window without presenting it through an xdg_activation
token, waits, and reports whether the window ended up focused. "active: True"
means the overlay would have taken the focus, and the paste would land in it.
"""

import os

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

# Launched from a terminal or a launcher, these hand the new window a token.
for name in ("XDG_ACTIVATION_TOKEN", "DESKTOP_STARTUP_ID"):
    os.environ.pop(name, None)

app = Gtk.Application(application_id="io.github.tduarte.Scribe.SpikeFocus")


def report(window: Gtk.Window) -> bool:
    print(f"active: {window.is_active()}", flush=True)
    app.quit()
    return GLib.SOURCE_REMOVE


def on_activate(application: Gtk.Application) -> None:
    window = Gtk.Window(application=application, title="spike-focus",
                        default_width=240, default_height=60)
    window.set_child(Gtk.Label(label="Did this take the focus?"))
    # set_visible, not present(): present() would ask for activation.
    window.set_visible(True)
    GLib.timeout_add(1500, report, window)


app.connect("activate", on_activate)
app.run([])
