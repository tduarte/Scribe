#!/usr/bin/env bash
# Run the installed Scribe in an invisible GNOME session and save a screenshot.
#
# Nothing appears on the desktop: mutter runs headless with a virtual monitor,
# on a private D-Bus session bus, so it cannot take over the real session's
# names, shortcuts or portals. The app is a real Wayland client of that
# compositor, with GNOME's own window decorations, and the image comes from
# mutter's screen-cast interface over PipeWire.
#
# Usage: build-aux/headless-screenshot.sh [-o out.png] [-s WxH] [-w seconds]
#                                         [-- extra flatpak run arguments]
#
# Needs on the host: mutter, dbus-run-session, and Python with PyGObject and
# GStreamer's pipewiresrc and pngenc (all present on Fedora, Silverblue and
# Bluefin). See AGENTS.md for what this can and cannot test.
set -euo pipefail

out="$PWD/scribe-headless.png"
size="1280x860"
wait_s=8
while getopts "o:s:w:h" opt; do
  case "$opt" in
    o) out="$(realpath -m "$OPTARG")" ;;
    s) size="$OPTARG" ;;
    w) wait_s="$OPTARG" ;;
    *) sed -n '2,16p' "$0"; exit 2 ;;
  esac
done
shift $((OPTIND - 1))

# Re-run inside a private session bus: everything below, the compositor and the
# app included, sees only that bus, and it is torn down when the script ends.
if [ -z "${SCRIBE_HEADLESS_BUS:-}" ]; then
  exec env SCRIBE_HEADLESS_BUS=1 dbus-run-session -- "$0" -o "$out" -s "$size" -w "$wait_s" -- "$@"
fi

display="wl-scribe-headless-$$"
log="$(mktemp -t scribe-headless-XXXXXX.log)"

mutter --headless --wayland --no-x11 --wayland-display="$display" \
       --virtual-monitor "$size" >"$log" 2>&1 &
mutter_pid=$!
# Ending the compositor closes the app's only display, and GTK exits with it.
# The app is not stopped with `flatpak kill`, which would also close a Scribe
# the user has open in their real session.
trap 'kill "$mutter_pid" 2>/dev/null; wait "$mutter_pid" 2>/dev/null; rm -f "$log"' EXIT

for _ in $(seq 1 40); do
  [ -S "$XDG_RUNTIME_DIR/$display" ] && break
  sleep 0.25
done
[ -S "$XDG_RUNTIME_DIR/$display" ] || { echo "mutter did not start:" >&2; cat "$log" >&2; exit 1; }

env -u DISPLAY WAYLAND_DISPLAY="$display" \
  flatpak run "$@" io.github.tduarte.Scribe >/dev/null 2>&1 &
sleep "$wait_s"

python3 -I - "$out" <<'EOF'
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
EOF
