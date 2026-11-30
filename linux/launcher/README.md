# Peanuts manager for Linux

Prepares and manages Peanuts Native games on ARM Linux (ArmadaOS on the AYN Thor), so each ready game is a Steam entry you start in Game Mode. It does what the Android
launcher does around a game, without Lepton: finds the games, gets each one a pack, keeps one generic `nxhost` built, and starts a game with the host's environment.

- `peanuts` (the command line, Python standard library only) is the backend. Steam's entries run `peanuts run <title ID>`.
- `peanuts ui` is the manager: fullscreen, driven by the controller (A to choose, B to go back), for Game Mode. It needs PySide6 (ArmadaOS ships it) and reads
  controllers through SDL3 (`gamepad.py`). The keyboard works too.

## Install

From a checkout the manager can keep up to date (`Update Peanuts` runs `git pull` in it):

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
| `peanuts adopt [<title ID>...]` | copies Lepton's pack of each game (default: every game that has none of its own) |
| `peanuts host [list \| build \| use <commit>]` | the generic host of this checkout's commit, with every game's runtime profile made from the same commit |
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
| `packs/<title ID>` | packs |
| `saves/<title ID>`, `temp/<title ID>`, `root`, `aoc/<title ID>` | what `DM_SAVE`, `DM_TEMP`, `DM_ROOT` and `DM_AOC_DIR` point at |
| `keys/prod.keys`, `fonts/` | copied from Lepton |
| `companions/` | Eden Duo packages (the host's default search folder, [companions/README.md](../companions/README.md)) |
| `logs/` | one log per start |

## Steam

`shortcuts.vdf` is Steam's binary key-value file. A sync changes only the entries whose launch options are `run <title ID>` (and the manager's, `ui`), keeps every
field it does not set and every other shortcut as it was, and copies the file to `shortcuts.vdf.peanuts-<time>` first (the last 5 are kept). A renamed game keeps
its app id, so its artwork and play time stay. Shortcuts made by hand before the manager (named `Peanuts: <game>`, running a `.sh` script) are removed by a sync, which adds its own in their place. Artwork goes to `config/grid/<app id>{p.png,.png,_hero.png,_icon.*}`, made from the game's icon with Qt. Steam reads
shortcuts when it starts, so a change shows after **Restart Steam** (in Game Mode that restarts the session, about 20 s). Steam starts entries with `DISPLAY=:1`
and no Wayland display; the host's SDL window and the manager use X11 there.

## Not yet

- Building a pack on the device (NSP files to a `.nup` to a pack, with the PC builder's tools in a container). Today packs come from the Android app under Lepton.
  Fire Emblem: Three Houses can only be prepared there anyway until the GLSLC capture step runs on Linux.
- Companion install from a game's page, and Android's game settings (resolution, frame rate cap) as rows instead of extra environment lines.
- Saves from Eden.

## Tests

`python3 -m unittest discover -s linux/launcher/tests` (makes small `.nup` files with `dm/tools/nup_pack.py`; no device, Steam or podman).
