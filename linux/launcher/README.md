# Peanuts manager for Linux

Prepares and manages Peanuts Native games on ARM Linux (ArmadaOS on the AYN Thor), so each ready game is a Steam entry you start in Game Mode. It does what the Android
launcher does around a game, without Lepton: finds the games, gets each one a pack, keeps one generic `nxhost` built, and starts a game with the host's environment.

- `peanuts` (the command line, Python standard library only) is the backend. Steam's entries run `peanuts run <title ID>`.
- `peanuts ui` is the manager: fullscreen, driven by the controller (A to choose, B to go back), for Game Mode. It needs PySide6 (ArmadaOS ships it) and reads
  controllers through SDL3 (`gamepad.py`). The keyboard works too.

## Install

From a checkout the manager can keep up to date (`Update Peanuts`, or `peanuts update`, moves it to its upstream branch, builds the host when the commit changed and syncs Steam; the checkout is the manager's own, so commits made in it are replaced, while changed files stop the update):

```
git clone https://github.com/Sparus42/peanuts-native ~/.local/share/peanuts/src
~/.local/share/peanuts/src/linux/launcher/install.sh     # ~/.local/bin/peanuts and a desktop entry
peanuts setup                                            # finds Lepton, copies prod.keys and the firmware fonts
peanuts host build                                       # the generic host, in a fedora:44 podman container (ArmadaOS has no compiler)
peanuts adopt                                            # copies the packs the Android app made under Lepton
peanuts steam sync && peanuts steam restart              # a Steam entry per ready game, and one for the manager
```

## Commands

| Command | Does |
|---|---|
| `peanuts setup [--lepton <prefix>] [--game-dir <dir>]...` | finds the Android app's data under Lepton, copies `prod.keys` and the firmware fonts, sets the game folders (default `~/Games/Switch`) |
| `peanuts list [-v] [--json]` | every game found and its state: Ready, Prepare, Shaders need rebuilding, Prepare (import), No profile |
| `peanuts prepare <title ID> [--source auto\|build\|lepton] [--no-companion] [-j N]` | gets a game its pack and its companion. `auto` builds the pack here (below), or copies Lepton's when the game's shaders need a step on the device (GLSLC capture, Unreal archives: Fire Emblem: Three Houses) |
| `peanuts adopt [<title ID>...]` | copies Lepton's pack of each game (default: every game that has none of its own) |
| `peanuts companion <title ID>` | installs or updates a game's Eden Duo companion |
| `peanuts host [list \| build \| use <commit>]` | the generic host of this checkout's commit, with every game's runtime profile made from the same commit (the last 2 hosts are kept) |
| `peanuts update [-j N]` | what `Update Peanuts` does: the checkout to its upstream branch, a host of the new commit, `steam sync` |
| `peanuts run <title ID>` | starts a game (what a Steam entry runs); one log per start in the data folder's `logs/`, the last 5 kept |
| `peanuts env <title ID>` | prints the environment and command a start would use |
| `peanuts steam [sync \| list \| restart] [--dry-run] [--no-manager]` | Steam entries: one per ready game (unless turned off on its page) and one for the manager |
| `peanuts ui` | the manager |

## What a start gives the host

As the Android launcher's `GameActivity`: `DM_ROMFS` (the game's `.nup` with the package `pack.tsv` names), `DM_AOC_DIR` (a link `<n>.nup` per add-on, to the
file that holds it), `DM_SAVE`, `DM_TEMP`, `DM_ROOT`, `DM_CTL`, `DM_FONT_DIR` (the firmware fonts), and `DM_PROFILE_PATH`, `DM_PROFILE_SEED`, `DM_PROFILE_PAIRS`,
`DM_PROFILE_PROGRAMS` for the generic host. A game's extra lines (`"env": ["KEY=VALUE"]` under its title ID in `settings.json`) come last.

The first start of a game copies its save from Lepton when Lepton has one; Lepton's own folder is never written to, and a save the manager already has is never
replaced.

## Folders

Everything the manager writes is under `~/.local/share/peanuts` (`PEANUTS_DATA`); its settings are `~/.config/peanuts/settings.json` (`PEANUTS_CONFIG`).

| Path | Holds |
|---|---|
| `host/<commit>/nxhost`, `host/<commit>/profiles/` | built hosts with their profiles; `host/current` is the one games start with |
| `host/build` | the container build's folder (kept for the next, incremental build) |
| `games/<name>/`, `work/<title ID>-work/` | `.nup` files imported from NSP files, and each built pack's work folder (shader cache) |
| `companions-src/`, `companions-dl/`, `companions-build/` | the companions' checkout, downloaded packages and module builds |
| `packs/<title ID>` | packs |
| `saves/<title ID>`, `temp/<title ID>`, `root`, `aoc/<title ID>` | what `DM_SAVE`, `DM_TEMP`, `DM_ROOT` and `DM_AOC_DIR` point at |
| `keys/prod.keys`, `fonts/` | copied from Lepton |
| `companions/` | Eden Duo packages (the host's default search folder, [companions/README.md](../companions/README.md)) |
| `logs/` | one log per start |

## Building a pack

Prepare runs the PC builder (`peanuts/scripts/peanuts_build.py`, [BUILDER.md](../../peanuts/docs/BUILDER.md)) in the build container
(`Containerfile`: Python 3.14 with Capstone, lz4 and zbic, SPIRV-Tools, the .NET 10 runtime, gcc). The game folders are mounted read only. NSP or XCI files
(base, update, DLC) are imported into a `.nup` in the data folder's `games/<name>/` first; a game that already has a `.nup` is packed from it. The pack is made in
`work/<title ID>-work/android-pack` (the shader cache stays beside it for the next build) and copied to `packs/<title ID>`. The shader translator is the
repository's bundled build (`dm/gfx/tools/dmsh_xlate_bin`), run on the container's .NET runtime.

## Companions

Prepare (or `peanuts companion`, or the game page's button) takes the newest release of the game's Eden Duo companion from
[eden-duo-companions](https://github.com/igawa6/eden-duo-companions) (the catalog the Android app uses), checking its sha256 when the release gives one. A
package with a native module gets that module built for linux-aarch64 from a checkout of the same repository in the build container
([companions/build_modules.sh](../companions/build_modules.sh), its CMake target found by the title ID) and added with
[companions/repack.py](../companions/repack.py); a declarative package is installed as it is. Either goes to `companions/<name>`, where the host looks first.

## Steam

`shortcuts.vdf` is Steam's binary key-value file. A sync changes only the entries whose launch options are `run <title ID>` (and the manager's, `ui`), keeps every
field it does not set and every other shortcut as it was, and copies the file to `shortcuts.vdf.peanuts-<time>` first (the last 5 are kept). A renamed game keeps
its app id, so its artwork and play time stay. Shortcuts made by hand before the manager (named `Peanuts: <game>`, running a `.sh` script) are removed by a sync, which adds its own in their place. Artwork goes to `config/grid/<app id>{p.png,.png,_hero.png,_icon.*}`, made from the game's icon with Qt. Steam reads
shortcuts when it starts, so a change shows after **Restart Steam** (in Game Mode that restarts the session, about 20 s). Steam starts entries with `DISPLAY=:1`
and no Wayland display; the host's SDL window and the manager use X11 there.

## Not yet

- The GLSLC capture and Unreal shader steps on Linux: until then those games (Fire Emblem: Three Houses) take the pack the Android app made under Lepton.
- Android's game settings (resolution, frame rate cap) as rows instead of extra environment lines.
- Saves from Eden.

## Tests

`python3 -m unittest discover -s linux/launcher/tests` (makes small `.nup` files with `dm/tools/nup_pack.py`; no device, Steam or podman).
