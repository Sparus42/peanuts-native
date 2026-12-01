# Linux releases

Testers on ArmadaOS (and other aarch64 Linux) get the host prebuilt from a GitHub release instead of building it on the device for 10 to 20 minutes.

## What a release holds

`peanuts-linux-<version>-aarch64.tar.gz` and `SHA256SUMS`, made by [build.sh](build.sh) in the manager's build image
([linux/launcher/Containerfile](../launcher/Containerfile), Fedora 44, so glibc, SDL3 and the FFmpeg headers match ArmadaOS):

| File | What it is |
|---|---|
| `nxhost` | the generic host (`-DNX_GENERIC_HOST=ON`), as `peanuts host build` makes it |
| `profiles/` | every game's runtime profile, made from the same commit (a host and profiles of different schemas are a hard stop) |
| `nximport_cli` | the importer's command, for Setup's firmware fonts |
| `commit`, `version` | the commit it was built from and the release version |
| `licenses/` | the repository's licence and those of the third-party code compiled into `nxhost` |

Not in it: FFmpeg and SDL3 (the device's own, loaded at run time), Lossless Scaling frame generation (GPL, not in the Linux build), and `unoodle`
(`dm/third_party/ooz`, GPL-3.0), which is still built from source on the device when a game needs it. Nothing of a game, keys or firmware.

Packs are still built on the device (Prepare), in the build container: the builder needs Python with Capstone, .NET and SPIRV-Tools, which ArmadaOS has none of.

## Cutting a release

1. Pick the commit on `main` (the manager checks out the tag, so the source and the host always match).
2. Tag it `linux-v<major>.<minor>.<patch>` and push the tag: `git tag linux-v0.1.0 <commit> && git push origin linux-v0.1.0`.
   A tag with a suffix (`linux-v0.2.0-rc1`) makes a prerelease, which the manager offers only on the prerelease channel.
3. [linux-release.yml](../../.github/workflows/linux-release.yml) builds on a GitHub arm64 runner (about 15 minutes) and publishes the release, with notes
   listing the pull requests since the previous `linux-v` tag. Edit the notes on GitHub if you like.

The `linux-` prefix keeps these tags apart from upstream's Android versions. A pull request that changes the build, or a manual run of the workflow,
makes the same archive as a workflow artifact without publishing anything.
