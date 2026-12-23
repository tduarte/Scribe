# Releasing

Pushing a `v*` tag runs [release.yml](../.github/workflows/release.yml). It
builds the tag from the Flathub manifest for x86_64 and aarch64, each on a
GitHub runner of that architecture, signs both, and publishes them in two
places:

- a Flatpak repository on GitHub Pages, at `https://tduarte.github.io/Scribe/`,
  which is what installs update from. It holds both architectures, and each
  machine installs its own: the aarch64 commits are copied into the x86_64
  repository, and signed again, before the site is built;
- on the GitHub release for the tag, a bundle per architecture,
  `scribe.flatpak` (x86_64, the name it has always had) and
  `scribe-aarch64.flatpak`, beside `scribe-flatpark-x86_64.tar.xz` and
  `scribe-flatpark-aarch64.tar.xz`.

The `scribe-flatpark-*.tar.xz` files are not downloads for people. Each is the
`/app` tree of that architecture's build, for
[FlatPark](https://flatpark.org), whose package
fetches it from the release at install time and runs it on
`org.gnome.Platform//51`. The tree's compiled Python modules only load on the
Python of the runtime they were built on, so moving the manifest to a new GNOME
runtime moves FlatPark's package with it: say so in the release notes.

The site is rebuilt whole on every release and holds one commit per ref, so it
does not grow. At 0.1.2 the app and its debug symbols come to about 130 MB of
Pages' 1 GB.

## One-time setup

### Signing key

Clients trust the repository through a GPG key whose public half is embedded in
`scribe.flatpakref`. Use a key made for this and nothing else. It has no
passphrase because CI has nobody to type one. The user id is published with the
key, so it names the project rather than a person.

```bash
export GNUPGHOME="$(mktemp -d)"
gpg --batch --passphrase '' --quick-generate-key \
    "Scribe releases (https://github.com/tduarte/Scribe)" ed25519 sign never
gpg --armor --export-secret-keys > scribe-signing-key.asc
gh secret set FLATPAK_GPG_PRIVATE_KEY < scribe-signing-key.asc
```

Store `scribe-signing-key.asc` somewhere offline, then delete the local copy and
the temporary `GNUPGHOME`. If the key is lost, the next release has to be signed
with a new one, and every existing install must remove and re-add the remote to
keep updating.

### GitHub Pages

Set the Pages source to GitHub Actions, under Settings → Pages, or:

```bash
gh api -X POST repos/tduarte/Scribe/pages -f build_type=workflow
```

The `github-pages` environment that this creates only accepts deployments from
the default branch, and a release deploys from a tag. Under Settings →
Environments → github-pages → Deployment branches and tags, add a tag rule for
`v*`, or:

```bash
gh api -X POST repos/tduarte/Scribe/environments/github-pages/deployment-branch-policies \
    -f name='v*' -f type=tag
```

Without the rule the `pages` job fails with "Tag "v…" is not allowed to deploy
to github-pages due to environment protection rules".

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

The manifest pins a tag and commit for Flathub. The workflow rewrites both to
the tag being built, so the file does not need updating first.

If the GitHub release for the tag already exists, the bundle and the FlatPark
tarball are added to it.
Otherwise one is created with generated notes.

Once the files are on the release, the last job tells FlatPark, which checks
the tag and the tarball against the public release and publishes the update
within minutes. If that job fails, the release still stands: FlatPark's
twice-daily check picks it up, though GitHub sometimes runs that check hours
late. To send the notice again by hand:

```bash
curl -sS --fail-with-body -H 'content-type: application/json' \
  -d '{"app_id":"io.github.tduarte.Scribe","tag":"v0.1.3","repository":"tduarte/Scribe"}' \
  https://hooks.flatpark.org/release
```

A release that already has the bundle or the tarball is refused, before
anything is built. After a partly failed run, use "Re-run failed jobs" rather
than "Re-run all jobs".

## Publishing a tag again

```bash
gh workflow run release.yml --ref main -f tag=v0.1.3
```

This builds the tag's source with the workflow, manifest and scripts of the
branch it runs from, so a fix to any of them can be tried on a tag that is
already out. A run from `main` deploys without the `v*` environment rule.

Once the release has its files, add `-f replace_assets=true` to overwrite them.
Two builds of one tag are not byte-identical, so this changes
the `scribe-flatpark-*.tar.xz` files: if FlatPark's package records their
checksums, update the package straight afterwards, or installs from FlatPark
fail until it is.

`-f skip_ci_check=true` publishes a tag whose commit CI has not passed. It is
for when CI is failing for a reason that is not the code.

## Checking a release

```bash
flatpak remote-ls --user scribe
flatpak update --user io.github.tduarte.Scribe
```

On a machine that has never had it:

```bash
flatpak install --user https://tduarte.github.io/Scribe/scribe.flatpakref
```

## Testing the publishing step locally

[publish-repo.sh](../build-aux/publish-repo.sh) is the part of the workflow that
turns a signed repo into the site, and runs anywhere. With a throwaway key in a
temporary `GNUPGHOME`:

```bash
flatpak-builder --repo=repo --default-branch=stable --gpg-sign=$KEY \
    --force-clean build build-aux/scribe-dev.yaml
build-aux/publish-repo.sh repo site http://localhost:8765 $KEY
python3 -m http.server 8765 --directory site
```

Install from it into a scratch Flatpak directory, leaving the real one alone:

```bash
FLATPAK_USER_DIR=/tmp/fp-test flatpak --user install --no-deps \
    http://localhost:8765/scribe.flatpakref
```
