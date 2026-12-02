# Linux releases

Testers on ArmadaOS (and other aarch64 Linux) get the host prebuilt from a GitHub release instead of building it on the device for 10 to 20 minutes.

## What a release holds

`peanuts-linux-aarch64.tar.gz`, `install-peanuts.sh` and `SHA256SUMS`, made by [build.sh](build.sh) in the manager's build image
([linux/launcher/Containerfile](../launcher/Containerfile), Fedora 44, so glibc, SDL3 and the FFmpeg headers match ArmadaOS). The archive is the
whole install, one folder `peanuts-linux/` (about 90 MB packed):

| File | What it is |
|---|---|
| `install.sh` | installs this package for the user ([install.sh](install.sh)) |
| `host/nxhost` | the generic host (`-DNX_GENERIC_HOST=ON`), as `peanuts host build` makes it |
| `host/profiles/` | every game's runtime profile, made from the same commit (a host and profiles of different schemas are a hard stop) |
| `host/nximport_cli` | the importer's command, for Setup's firmware fonts |
| `host/licenses/` | the repository's licence and those of the third-party code compiled into `nxhost` |
| `src/` | the source tree at that commit without `android/`, `docs/`, `wiki/` and `.github/`: the manager, and the pack builder and game profiles Prepare uses (`dm/ios` stays: the shader chain's version covers a file of it; build.sh checks the package's chain versions are the checkout's) |
| `commit`, `version`, `release` | the commit it was built from, the version, and `<owner/repo> <tag>` |

`install-peanuts.sh` ([source](install-peanuts.sh)) is the one-line install: it downloads the archive and `SHA256SUMS` of the release it came from
(`releases/latest/download/`, so the newest), checks the sum, unpacks it and runs its `install.sh`.

Not in it: FFmpeg and SDL3 (the device's own, loaded at run time), Lossless Scaling frame generation (GPL, not in the Linux build), and `unoodle`
(`dm/third_party/ooz`, GPL-3.0), which is still built from source on the device when a game needs it. Nothing of a game, keys or firmware.

Packs are still built on the device (Prepare), in the build container: the builder needs Python with Capstone, .NET and SPIRV-Tools, which ArmadaOS has none of.

## Cutting a release

1. Pick the commit on `main` (the manager checks out the tag, so the source and the host always match).
2. Tag it `linux-v<major>.<minor>.<patch>` and push the tag: `git tag linux-v0.1.0 <commit> && git push origin linux-v0.1.0`.
   A `linux-v` tag with a suffix (`linux-v0.2.0-rc1`) makes a prerelease, which the manager offers only on the prerelease channel.
3. [linux-release.yml](../../.github/workflows/linux-release.yml) builds on a GitHub arm64 runner (about 15 minutes) and publishes the release, with notes
   listing the pull requests since the previous `linux-v` tag. Edit the notes on GitHub if you like.

The `linux-` prefix keeps these tags apart from upstream's Android versions.

## Upstream

This port may be merged into upstream Peanuts Native ([igawa6/peanuts-native](https://github.com/igawa6/peanuts-native)), so:

- The manager looks for releases in the checkout's origin **and** upstream (settings `release_repos` changes the list). A release counts when it has a
  `peanuts-linux-*-aarch64.tar.gz` file, whatever its tag is called, so upstream's Android-only releases are skipped; the newest published one wins, and
  the manager names it with its repository when it is not origin's (`igawa6/peanuts-native@v0.2.0`).
- The workflow also runs on the app's own `v<version>` tags: it adds the archive to that tag's release, or makes the release when there is none yet.
  So once merged, upstream's releases carry the Linux archive with no separate tag. Push only `linux-v` tags to this fork (a pushed copy of an upstream
  `v` tag would make a release here too). A pull request that changes the build, or a manual run of the workflow,
makes the same archive as a workflow artifact without publishing anything.
