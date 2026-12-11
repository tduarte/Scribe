#!/usr/bin/env python3
# Screenshot of the real GNOME session through mutter ScreenCast: shot.py out.png
# QMP screendump does not work with the VM's GL display, so frames come from here.
import sys

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst

Gst.init(None)
out = sys.argv[1]
bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def call(path, iface, method, args, reply):
    return bus.call_sync("org.gnome.Mutter.ScreenCast", path, iface, method,
                         args, GLib.VariantType(reply), 0, -1, None)


session = call("/org/gnome/Mutter/ScreenCast", "org.gnome.Mutter.ScreenCast",
               "CreateSession", GLib.Variant("(a{sv})", ({},)), "(o)")[0]
# Empty connector: the only monitor there is, the virtual one. Cursor hidden.
stream = call(session, "org.gnome.Mutter.ScreenCast.Session", "RecordMonitor",
              GLib.Variant("(sa{sv})", ("", {"cursor-mode": GLib.Variant("u", 0)})),
              "(o)")[0]
loop = GLib.MainLoop()
saved = False


def on_stream(_conn, _sender, _path, _iface, _signal, params):
    global saved
    pipeline = Gst.parse_launch(
        f"pipewiresrc path={params[0]} num-buffers=10 ! videoconvert ! "
        f"pngenc snapshot=true ! filesink location=\"{out}\"")
    pipeline.set_state(Gst.State.PLAYING)
    msg = pipeline.get_bus().timed_pop_filtered(
        10 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    saved = msg is not None and msg.type == Gst.MessageType.EOS
    pipeline.set_state(Gst.State.NULL)
    loop.quit()


bus.signal_subscribe("org.gnome.Mutter.ScreenCast",
                     "org.gnome.Mutter.ScreenCast.Stream", "PipeWireStreamAdded",
                     stream, None, 0, on_stream)
call(session, "org.gnome.Mutter.ScreenCast.Session", "Start", None, "()")
GLib.timeout_add_seconds(15, loop.quit)
loop.run()
call(session, "org.gnome.Mutter.ScreenCast.Session", "Stop", None, "()")
if not saved:
    sys.exit("no frame captured from the virtual monitor")
print(out)
