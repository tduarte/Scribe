# Releasing

Scribe is distributed through [FlatPark](https://flatpark.org/apps/io.github.tduarte.Scribe/).
FlatPark doesn't rebuild it: its package downloads the `/app` tree that each
GitHub release attaches, one tarball per architecture, and unpacks it on
`org.gnome.Platform` when someone installs Scribe.

Pushing a `v*` tag runs [release.yml](../.github/workflows/release.yml). It
builds the tag from the release manifest for x86_64 and aarch64, each on a
GitHub runner of that architecture, and attaches to the GitHub release:

- `scribe-flatpark-x86_64.tar.xz`
- `scribe-flatpark-aarch64.tar.xz`

Then it tells FlatPark, which checks the tag and the tarballs against the
public release and publishes the update within minutes.

## What FlatPark's package expects

The package lives in FlatPark's repository, under
[`registry/io.github.tduarte.Scribe/`](https://github.com/flatpark/flatpark/tree/main/registry/io.github.tduarte.Scribe).
An update goes through on its own as long as:

- **The tarballs keep exactly those names.** The package's `resolve-update.sh`
  looks for both, in the latest release, and fails if either is missing.
- **The release is a full release,** not a draft or a pre-release: FlatPark
  reads only the latest release.
- **The tree has what the package's `apply_extra.sh` and manifest use:** the
  launcher named in the desktop entry's `Exec` line, `share/scribe`, the
  compiled GSettings schemas, the Silero VAD model, and pywhispercpp for the
  runtime's Python under `lib/python3.X`.
  [check-flatpark-tree.sh](../build-aux/check-flatpark-tree.sh) checks this on
  every CI build and again in the release, so a tree FlatPark would refuse fails
  before the tag, not after it. CI keeps each PR's tarballs as artifacts.
- **The GNOME runtime doesn't move without notice.** The tree's compiled Python
  modules only load on the Python of the runtime they were built on, so moving
  the manifest to a new GNOME runtime means FlatPark's package must move in the
  same update. Say so in the release notes.
  [check-flatpark-runtime.sh](../build-aux/check-flatpark-runtime.sh) warns in
  CI and in the release when the two differ.
- **`build-aux/io.github.tduarte.Scribe.yaml` keeps its path.** FlatPark's
  package watches it and reports when its finish-args or modules change.

When the package itself has to change, open an issue on
[flatpark/flatpark](https://github.com/flatpark/flatpark/issues), or send the
change as a pull request. Their
[submitting guide](https://github.com/flatpark/flatpark/blob/main/docs/packagers/submitting.md)
covers building and testing it, and their CI image runs on both
architectures. Say in the PR that you are Scribe's developer.

## Choosing a version number

Versions are `MAJOR.MINOR.PATCH`, and the tag is the same number with a `v` in
front.

- **PATCH** (0.2.1 → 0.2.2) for releases that are mostly fixes, with
  improvements small enough that nobody has to learn anything new.
- **MINOR** (0.2.x → 0.3.0) when the release changes how Scribe feels to use:
  a feature people will notice, a new setting or mode, or a change to existing
  behaviour.
- **MINOR at least** when the manifest moves to a new GNOME runtime. Users
  download the new runtime with the update, and FlatPark's package has to move
  in the same update, so it should never arrive in a patch release.
- **MAJOR** stays at 0 until Scribe is declared stable. Leaving 0 is a
  decision about the project, not about one release.

When a release could go either way, the release notes help decide: if they
open with "What's new" rather than fixes, it is probably a minor release.

## Cutting a release

1. Set the version in `meson.build` and add the `<release>` entry to
   `data/io.github.tduarte.Scribe.metainfo.xml.in`. The workflow refuses a tag
   that does not match `meson.build`.
2. Merge to `main`. The workflow only publishes a tag whose commit CI has
   passed: it waits for a run that is still going and stops if none succeeds.
   The release build reuses the dependency modules CI built, which skips the
   whisper.cpp compile, as long as the module files and the SDK are the same.
3. Tag and push:

   ```bash
   git tag -a v0.1.3 -m "Scribe 0.1.3"
   git push origin v0.1.3
   ```

The manifest pins a tag and its commit. The workflow rewrites both to the tag
being built, so the file does not need updating first.

If the GitHub release for the tag already exists, the tarballs are added to it.
Otherwise one is created with generated notes.

Once the files are on the release, the last job tells FlatPark. If that job
fails, the release still stands: FlatPark's twice-daily check picks it up,
though GitHub sometimes runs that check hours late. To send the notice again by
hand:

```bash
curl -sS --fail-with-body -H 'content-type: application/json' \
  -d '{"app_id":"io.github.tduarte.Scribe","tag":"v0.1.3","repository":"tduarte/Scribe"}' \
  https://hooks.flatpark.org/release
```

A release that already has a tarball is refused, before anything is built.
After a partly failed run, use "Re-run failed jobs" rather than "Re-run all
jobs".

## Publishing a tag again

```bash
gh workflow run release.yml --ref main -f tag=v0.1.3
```

This builds the tag's source with the workflow, manifest and scripts of the
branch it runs from, so a fix to any of them can be tried on a tag that is
already out.

Once the release has its files, add `-f replace_assets=true` to overwrite them.
Two builds of one tag are not byte-identical, and FlatPark's package pins each
tarball's checksum, so installs from FlatPark fail until the package is
re-pinned. Ask FlatPark straight afterwards, or send the notice above again.

`-f skip_ci_check=true` publishes a tag whose commit CI has not passed. It is
for when CI is failing for a reason that is not the code.

## Checking a release

FlatPark's publishing shows up as commits to the package and as runs in its
repository:

```bash
gh api "repos/flatpark/flatpark/commits?path=registry/io.github.tduarte.Scribe&per_page=1" \
  --jq '.[0].commit.message'
gh run list -R flatpark/flatpark --workflow publish --limit 3
```

Then, for each architecture:

```bash
flatpak remote-info --user --arch=x86_64  flatpark io.github.tduarte.Scribe
flatpak remote-info --user --arch=aarch64 flatpark io.github.tduarte.Scribe
flatpak update --user io.github.tduarte.Scribe
```

## The website and the retired repository

The landing page is [`build-aux/pages/`](../build-aux/pages/): one HTML file, the
app's icon, and GNOME's fonts cut down to Latin, which carry their own licence.
It makes no outside requests, and its Content-Security-Policy keeps it that way,
so anything it needs has to live in that folder. To look at it locally:

```bash
python3 -m http.server --directory build-aux/pages
```

[pages.yml](../.github/workflows/pages.yml) deploys
`https://tduarte.github.io/Scribe/` whenever that folder, or the app's icon,
changes on `main`. Releases don't touch it. The site is the landing page, which
installs from FlatPark, and what is left of the Flatpak repository Scribe was
distributed from before FlatPark:

- **The repository is retired, not deleted.** Its builds are marked
  end-of-life, so anyone who still has Scribe installed from it is told on
  their next `flatpak update`, and in GNOME Software, to uninstall and install
  from FlatPark. Their settings, history and models are kept. Every deploy
  copies the live repository as it stands, with its signed summary, and stops
  if it can't, rather than drop it.
- **The old install links install from FlatPark.** `scribe.flatpakref` and
  `scribe.flatpakrepo` are FlatPark's own files, fetched at deploy time.

Marking the builds end-of-life is done once, by hand:

```bash
gh workflow run pages.yml --ref main -f retire_repo=true
```

Clients only accept the notice signed with the key the repository was signed
with, which is why that run needs the `FLATPAK_GPG_PRIVATE_KEY` secret. Keep the
secret, and the offline copy of the key, until the run has gone through. After
that nothing uses them.
