"""Setting up the Scribe Indicator extension from inside the sandbox.

The Flatpak carries a copy of the extension in <pkgdatadir>/extension. The
Install button copies it into the one folder of the user's extensions
directory the sandbox may write to, --filesystem=xdg-data/gnome-shell/
extensions/<UUID>:create, and Scribe refreshes that copy when it starts, so
the extension stays in step with the app.

GNOME Shell only looks for extensions when the session starts, and turns on
only extensions it has loaded, so an install finishes at the next login. After
that, the row's switch turns it on and off through org.gnome.Shell.Extensions,
the session service GNOME's own Extensions app uses.
"""

from __future__ import annotations

import enum
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from gi.repository import Gio, GLib, GObject

log = logging.getLogger(__name__)

UUID = "scribe-indicator@tduarte.github.io"

BUS_NAME = "org.gnome.Shell.Extensions"
OBJECT_PATH = "/org/gnome/Shell/Extensions"
INTERFACE = "org.gnome.Shell.Extensions"

# ExtensionState in GNOME Shell's misc/extensionUtils.js.
ACTIVE, INACTIVE, ERROR, OUT_OF_DATE, DOWNLOADING, INITIALIZED = 1, 2, 3, 4, 5, 6
DEACTIVATING, ACTIVATING = 7, 8


class Status(enum.Enum):
    NO_SHELL = "no-shell"            # not GNOME, or the Shell can't be asked
    NOT_INSTALLED = "not-installed"
    NEEDS_LOGIN = "needs-login"      # copied, but the Shell hasn't loaded it yet
    OFF = "off"
    ON = "on"
    EXTENSIONS_OFF = "extensions-off"  # the user turned all extensions off
    OUT_OF_DATE = "out-of-date"
    FAILED = "failed"


def host_data_dir() -> Path:
    """The host's XDG data directory, which the sandbox's own XDG_DATA_HOME
    is not. Flatpak passes it on as HOST_XDG_DATA_HOME when it is set."""
    return Path(os.environ.get("HOST_XDG_DATA_HOME") or Path.home() / ".local" / "share")


def install_dir() -> Path:
    return host_data_dir() / "gnome-shell" / "extensions" / UUID


def bundled_dir(pkgdatadir: str) -> Path:
    return Path(pkgdatadir) / "extension" / UUID


def is_installed(target: Path) -> bool:
    # The :create permission makes Flatpak create the folder on every launch,
    # so the folder alone means nothing; the metadata is what the Shell reads.
    return (target / "metadata.json").is_file()


def copy_extension(source: Path, target: Path) -> bool:
    """Make `target` an exact copy of `source`. Returns whether anything changed.

    Each file is written beside its final name and renamed over it, so the
    Shell never reads half a file. Only the folder itself is writable, which
    is why nothing is staged next to it.
    """
    if not (source / "metadata.json").is_file():
        raise FileNotFoundError(f"no extension at {source}")
    target.mkdir(parents=True, exist_ok=True)

    wanted = {p.relative_to(source) for p in source.rglob("*") if p.is_file()}
    changed = False
    for rel in sorted(wanted):
        data = (source / rel).read_bytes()
        dest = target / rel
        if dest.is_file() and dest.read_bytes() == data:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
        changed = True

    for path in sorted(target.rglob("*"), reverse=True):
        rel = path.relative_to(target)
        if path.is_file() and rel not in wanted:
            path.unlink()
            changed = True
        elif path.is_dir() and not any(path.iterdir()):
            path.rmdir()
            changed = True
    return changed


def status_for(info: dict | None, *, installed: bool, user_extensions: bool = True) -> Status:
    """Turn the Shell's GetExtensionInfo answer into what the user should see.

    `info` is None when the Shell could not be asked, and empty when it does
    not know the extension.
    """
    if info is None:
        return Status.NO_SHELL
    if not info:
        return Status.NEEDS_LOGIN if installed else Status.NOT_INSTALLED
    state = int(info.get("state", 0))
    if state == OUT_OF_DATE:
        return Status.OUT_OF_DATE
    if state == ERROR:
        return Status.FAILED
    enabled = info.get("enabled", state in (ACTIVE, ACTIVATING))
    if not enabled:
        return Status.OFF
    if not user_extensions:
        return Status.EXTENSIONS_OFF
    return Status.ON


def refresh_installed(pkgdatadir: str) -> None:
    """Bring an installed copy up to date with this build, at startup. The
    Shell runs the new code from the next login."""
    source, target = bundled_dir(pkgdatadir), install_dir()
    if not ((source / "metadata.json").is_file() and is_installed(target)):
        return
    try:
        if copy_extension(source, target):
            log.info("updated the indicator extension in %s", target)
    except OSError as exc:
        log.warning("could not update the indicator extension: %s", exc)


@dataclass(frozen=True)
class Row:
    """What the preferences row shows."""

    subtitle: str
    install: bool = False  # the Install button
    switch: bool = False   # the on/off switch
    active: bool = False   # where the switch sits


NEEDS = "Needs the Scribe Indicator extension for GNOME Shell"


def row_for(status: Status | None, *, show: bool, bundled: bool) -> Row:
    """Install while GNOME Shell doesn't know the extension, a switch once it
    does. `status` is None until the Shell has answered, `show` is the
    show-indicator setting, and the switch is on only when both the setting
    and the extension are. When the Shell can't be asked, the switch is the
    setting alone."""
    if status is None:
        return Row(NEEDS)
    if status is Status.NOT_INSTALLED:
        return Row(NEEDS, install=bundled)
    if status is Status.NEEDS_LOGIN:
        return Row("Log out and back in to finish installing the extension")
    if status is Status.NO_SHELL:
        # Not GNOME, or a sandbox without --talk-name=org.gnome.Shell.Extensions
        # (FlatPark's package, until it adds it). An extension installed by
        # hand still works, so keep the plain switch for the setting.
        return Row(NEEDS, switch=True, active=show)
    if status is Status.OUT_OF_DATE:
        return Row("The extension does not support this version of GNOME")
    if status is Status.FAILED:
        return Row("The extension ran into a problem")
    if status is Status.EXTENSIONS_OFF:
        return Row("Extensions are turned off in GNOME", switch=True, active=show)
    return Row("Shows what Scribe is doing while you dictate",
               switch=True, active=show and status is Status.ON)


class ShellExtension(GObject.Object):
    """The extension's state as GNOME Shell sees it, kept current.

    `changed` fires whenever `status` may have changed. Nothing here blocks:
    the Shell is asked asynchronously, and `ready` is False until it has
    answered or failed to. Made while the preferences are open, and destroyed
    with them.
    """

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, pkgdatadir: str) -> None:
        super().__init__()
        self.source = bundled_dir(pkgdatadir)
        self.target = install_dir()
        self._info: dict | None = None
        self.ready = False
        self._proxy: Gio.DBusProxy | None = None
        self._cancellable = Gio.Cancellable()
        Gio.DBusProxy.new_for_bus(
            Gio.BusType.SESSION, Gio.DBusProxyFlags.NONE, None,
            BUS_NAME, OBJECT_PATH, INTERFACE, self._cancellable, self._on_proxy,
        )

    @property
    def bundled(self) -> bool:
        """Whether this build carries the extension (a Flatpak build does)."""
        return (self.source / "metadata.json").is_file()

    @property
    def status(self) -> Status:
        user = True
        if self._proxy is not None:
            value = self._proxy.get_cached_property("UserExtensionsEnabled")
            user = value.unpack() if value is not None else True
        return status_for(self._info, installed=is_installed(self.target),
                          user_extensions=user)

    def install(self) -> None:
        """Copy the bundled extension into place. Raises OSError on failure."""
        copy_extension(self.source, self.target)
        self.emit("changed")

    def set_enabled(self, on: bool, on_done=None) -> None:
        """Ask the Shell to turn the extension on or off. on_done(error or None)."""
        if self._proxy is None:
            if on_done:
                on_done("GNOME Shell is not available")
            return

        def done(proxy, result):
            error = None
            try:
                (ok,) = proxy.call_finish(result).unpack()
                if not ok:
                    error = f"GNOME Shell could not turn it {'on' if on else 'off'}"
            except GLib.Error as exc:
                error = exc.message
            # The Shell applies it from an idle callback, after replying, and
            # its service quits two seconds after the last call, so its
            # ExtensionStateChanged may never reach us: ask again shortly.
            self._ask()
            GLib.timeout_add(1000, lambda: self._ask() or GLib.SOURCE_REMOVE)
            if on_done:
                on_done(error)

        method = "EnableExtension" if on else "DisableExtension"
        self._proxy.call(method, GLib.Variant("(s)", (UUID,)),
                         Gio.DBusCallFlags.NONE, -1, self._cancellable, done)

    def destroy(self) -> None:
        self._cancellable.cancel()
        self._proxy = None

    # -- private -----------------------------------------------------------

    def _on_proxy(self, _source, result) -> None:
        try:
            proxy = Gio.DBusProxy.new_for_bus_finish(result)
        except GLib.Error as exc:
            if not exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                log.info("GNOME Shell's extension service is unavailable: %s", exc.message)
                self.ready = True
                self.emit("changed")
            return
        self._proxy = proxy
        proxy.connect("g-signal", self._on_signal)
        proxy.connect("g-properties-changed", lambda *_: self.emit("changed"))
        # The service quits when idle and comes back on the next call, so
        # only ask when it appears: asking when it leaves would restart it.
        proxy.connect("notify::g-name-owner",
                      lambda p, _: p.get_name_owner() and self._ask())
        self._ask()

    def _on_signal(self, _proxy, _sender, name, params) -> None:
        if name != "ExtensionStateChanged":
            return
        uuid, info = params.unpack()
        if uuid == UUID:
            self._info = info
            self.emit("changed")

    def _ask(self) -> None:
        if self._proxy is None:
            return

        def done(proxy, result):
            try:
                (info,) = proxy.call_finish(result).unpack()
            except GLib.Error as exc:
                if exc.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                    return
                log.info("could not ask GNOME Shell about the extension: %s", exc.message)
                info = None
            self._info = info
            self.ready = True
            self.emit("changed")

        self._proxy.call("GetExtensionInfo", GLib.Variant("(s)", (UUID,)),
                         Gio.DBusCallFlags.NONE, -1, self._cancellable, done)
