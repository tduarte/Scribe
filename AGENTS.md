# Agent notes

Start with the [README](README.md): building with `org.flatpak.Builder`,
running the unit tests in a distrobox, and the portal spikes. Before a PR that
touches dictation, typing, the worker or the manifest, run the end-to-end cases
in the GNOME OS test VM ([`tests/e2e/README.md`](tests/e2e/README.md)) and say
in the PR whether they passed.
[`docs/PORTAL-FINDINGS.md`](docs/PORTAL-FINDINGS.md) explains why the shortcut
and typing work the way they do, and [`docs/RELEASING.md`](docs/RELEASING.md)
covers releases.

## FlatPark is how Scribe ships

Scribe is distributed through [FlatPark](https://flatpark.org) and nowhere
else. FlatPark's package (`registry/io.github.tduarte.Scribe/` in
[flatpark/flatpark](https://github.com/flatpark/flatpark)) installs the `/app`
tree each release attaches, as `scribe-flatpark-x86_64.tar.xz` and
`scribe-flatpark-aarch64.tar.xz`. The release workflow's last job tells
FlatPark about each release, and FlatPark's own twice-daily check backs that
up. Either way the update goes through on its own, as long as:

- the tarballs keep exactly those names, and both are on every release;
- the release is a full release, not a pre-release or draft;
- the tree keeps what FlatPark's package uses. `build-aux/check-flatpark-tree.sh`
  checks it on every CI build, for both architectures: if it fails, FlatPark
  would hold the update;
- the GNOME runtime doesn't change without notice. The tree's Python modules
  are built for the runtime's Python, so moving to a new GNOME version means
  FlatPark's package must move in the same update. Say so in the release notes.
  `build-aux/check-flatpark-runtime.sh` warns when the two differ;
- `build-aux/io.github.tduarte.Scribe.yaml` keeps its path: FlatPark's package
  watches it.

Changes to the package itself go to FlatPark as an issue or a pull request.
`tduarte.github.io/Scribe` is the landing page plus the retired Flatpak
repository, deployed by `pages.yml`, not by releases.
[`docs/RELEASING.md`](docs/RELEASING.md) has the details.

## Seeing the app without disturbing the desktop

To check how a window looks, take a screenshot for the README or metainfo, or
confirm the app starts, run it in an invisible GNOME session:

```bash
build-aux/headless-screenshot.sh -o /tmp/scribe.png
```

It starts `mutter --headless` with a virtual monitor on a private D-Bus bus,
runs the installed `io.github.tduarte.Scribe` there as a Wayland client, and
saves a frame through mutter's screen-cast interface. Nothing opens on the
user's screen, and the user's session, shortcuts and portals are untouched.
`-s 1440x900` changes the monitor size, `-w 12` waits longer before the shot,
and anything after `--` goes to `flatpak run` (for example
`-- --command=spike-shortcuts`). Run `-h` for the options.

Prefer this to opening windows on the user's desktop. A visible test display,
such as a rootful `Xwayland :99`, opens and closes over whatever the user is
doing. Use one only for something that needs X11 itself, and say so first.

What it can't test, because the private session has no GNOME Shell and no
portal backends behind it:

- **The global shortcut.** The Dictate page says the shortcut could not be
  registered. That is expected here, not a regression.
- **Typing into other apps, and the permission prompts.** These go through the
  RemoteDesktop and GlobalShortcuts portals, which need the user's real
  session and their own clicks.

Things to keep in mind:

- **It is the user's real app data.** The sandbox still uses
  `~/.var/app/io.github.tduarte.Scribe`: their settings, history and
  downloaded models. Don't reset or delete them to get a clean first run.
  Copy the data aside and ask first.
- **The microphone is real.** Audio still reaches the host's PipeWire, so
  pressing Start Dictating records the actual microphone.
- **Never stop the app with `flatpak kill`.** It also closes the Scribe the
  user has open. The script stops the compositor instead, and the app exits
  with its display.
- **Which build runs.** `flatpak run` takes the user installation first, so a
  development build installed with `--user` wins over the FlatPark install.
