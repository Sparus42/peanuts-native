# Eden Duo companions on the Linux host

The companion runtime (`dm/peanuts/rt`, Eden Duo's runtime 25) is built into the Linux `nxhost`. Three things differ from Android: the companion runs from a
folder of our own, its native module has to be built for `linux-aarch64`, and there is no second-screen window yet (frames can be saved as PNG instead).

## Where packages are found

The host looks for the running title's package in these folders, in order:

1. `PN_COMPANION_DIR`, else `$XDG_DATA_HOME/peanuts/companions`, else `~/.local/share/peanuts/companions` (Linux only).
2. `<pack>/../peanuts`: the Android app's folder beside the pack (for example Lepton's `files/packs/peanuts`).
3. `<title ID>-work/peanuts` beside a dump named by `DM_ROMFS`.

A package from the Android app has only an `android-arm64-v8a` module, which glibc cannot load (it is linked against Bionic). The runtime still draws the pages
then, but `module=error`. A **declarative** package (no `module` in its manifest, for example Link's Awakening, Chained Echoes, Crash Team Racing) needs nothing
more: copy its folder into the first folder.

## Building a module for linux-aarch64

`build_modules.sh` builds modules from an [eden-duo-companions](https://github.com/igawa6/eden-duo-companions) checkout:

```
git clone --depth 1 https://github.com/igawa6/eden-duo-companions
linux/companions/build_modules.sh eden-duo-companions /tmp/dsmod dsmod-fe3h      # targets: native/README.md's table
```

It fetches a sparse checkout of Eden Duo at `v1.4.0` (the tag `dm/peanuts/rt` was lifted from) and the dependency sources the modules use (fmt 12.1.0,
nlohmann/json 3.12.0, zstd, lz4), so the emulator itself is never configured. From x86_64 it cross-compiles; it needs `gcc-aarch64-linux-gnu`,
`g++-aarch64-linux-gnu`, CMake, Ninja and, on Debian / Ubuntu, `zlib1g-dev:arm64`. libstdc++ and libgcc are linked statically, so the module needs only glibc
(Fire Emblem: Three Houses asks for GLIBC_2.38 at most when built with Ubuntu 24.04's cross gcc; ArmadaOS has 2.43). Stripped modules land in `<work>/out`.

## Repacking a package

The runtime checks a module against the sha256 in the package's manifest, so the module is added to the package, not just copied in:

```
linux/companions/repack.py <package .dsmod.zip or folder> --module linux-aarch64=/tmp/dsmod/out/010055D009F78000.so --root ~/.local/share/peanuts/companions
```

This copies the module to `dualscreen/modules/linux-aarch64/<title ID>.so`, enters it in `manifest.json`'s `module.libraries` and in `package.json`'s `module`
block (which must be the same), and installs the result as `<root>/<name>/` (staged as `<name>.new` and renamed, which the host's search skips). `--zip` writes
an archive instead. The source is not changed. The source can be the app's installed folder (for example Lepton's `packs/peanuts/FireEmblemThreeHouses`), a
release `.dsmod.zip`, or a package folder from the repository (then `--version` gives it a version, since those have no `package.json`).

## Seeing the page

There is no second-screen window yet. With `PN_COMPANION_DUMP=<folder>`, the host polls the page as the Android launcher does (which keeps it "shown" for the
runtime) and writes `<folder>/page.png` on every new frame, plus `page-<n>.png` every `PN_COMPANION_DUMP_EVERY` seconds (default 5) when it changed, up to 500.
Without it, the page counts as hidden, as on a phone with one screen. Touch and the controller's focus mode need the window.

The runtime's own data (persisted flags, `user:` assets, the copy of the module it loads) is in `DM_TEMP/peanuts-rt`, else `$XDG_CACHE_HOME/peanuts-rt`, else
`~/.cache/peanuts-rt`.

## The bottom screen on ArmadaOS (next step)

In Game Mode ArmadaOS gives the bottom panel to a second gamescope (`armada-bottom-gamescope.service`), which leases it from Steam's gamescope and serves its own
Wayland display (`$XDG_RUNTIME_DIR/gamescope-secondary`; the client environment is in `$XDG_RUNTIME_DIR/armada-bottom-env`, and `armada-run-bottom -- <command>`
runs a program with it). It makes windows fullscreen, rotates them and passes the bottom touchscreen through. So the page window is meant to be an ordinary
Wayland client of that display, fed by `nxhost_peanuts_frame` and sending `wl_touch` to `nxhost_peanuts_touch`. On the AYN Thor that panel is 1240x1080, the
size of a companion's canvas.

## Checked

- `dsmod-fe3h` cross-built with this script; `rt_test --module` (`dm/peanuts/rt`, built for aarch64, run under `qemu-aarch64`) loads the repacked Fire Emblem:
  Three Houses package's `linux-aarch64` module and draws its standby page.
- `nxhost_page_check` (`linux/host`): the PNG page against a fake runtime, under `qemu-aarch64`.
- Not yet on the device: a real game with its companion.
