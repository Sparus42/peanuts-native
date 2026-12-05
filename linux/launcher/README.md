# Peanuts manager for Linux

Prepares and manages Peanuts Native games on ARM Linux (ArmadaOS on the AYN Thor), so each ready game is a Steam entry you start in Game Mode. It does what the Android
launcher does around a game, without Lepton: finds the games, gets each one a pack, keeps one generic `nxhost` built, and starts a game with the host's environment.
Lepton is not needed: the game folders, keys and firmware are chosen in Setup. A player who used the Peanuts Android app under Lepton can import from it.

- `peanuts` (the command line, Python standard library only) is the backend. Steam's entries run `peanuts run <title ID>`.
- `peanuts ui` is the manager: fullscreen, driven by the controller (A to choose, B to go back), for Game Mode. It needs PySide6 (ArmadaOS ships it) and reads
  controllers through SDL3 (`gamepad.py`). The keyboard works too.

## Install

A step-by-step guide for players is in [../INSTALL-ARMADA.md](../INSTALL-ARMADA.md).

You need: your games (.nsp, .xci or .nup), the `prod.keys` dumped from your own Switch, and (recommended, for the games' own fonts) its firmware, as a
folder of `.nca` files or a `.zip`. ArmadaOS has Python, PySide6, SDL3 and podman already.

```
curl -fsSL https://github.com/Sparus42/peanuts-native/releases/latest/download/install-peanuts.sh | bash   # the newest release package
peanuts steam restart        # Steam shows the entry after it restarts; then open Peanuts Native (or run peanuts ui)
```

The installer downloads the release package (the host prebuilt, and the source tree without the Android app, docs and git history;
[linux/release](../release/README.md)), checks its sha256 and runs its `install.sh`, which copies it into the data folder's `app/<commit>` (`app/current`
is the one `~/.local/bin/peanuts` runs) and runs this folder's `install.sh`: `~/.local/bin/peanuts`, a desktop entry, and the "Peanuts Native" Steam entry.

For development, run from a git clone instead: it follows `main` (Update pulls and builds the host here) unless the settings name another
channel. Its `install.sh` points `~/.local/bin/peanuts`, and so the Steam entries, at the clone:

```
git clone https://github.com/Sparus42/peanuts-native <folder>
<folder>/linux/launcher/install.sh
```

The manager opens **Setup** on its first start (and whenever a step a game needs is missing; it is also the first button of the library). Each row is a
step, chosen with the D-pad and A; files and folders are chosen with a controller-friendly browser (A opens or chooses, B goes up, Y shows the places: home,
`~/Games`, `~/.switch`, memory cards and USB drives under `/run/media`):

1. **Game folders**: where your games are (default `~/Games/Switch`; any number, also on a memory card). Only read.
2. **prod.keys**: copied into the data folder.
3. **Firmware fonts**: the shared fonts are read from your firmware by the importer (the release's `nximport_cli`, else in the build container); a folder that has them as `.ttf` files
   (`standard.ttf`, ...) is copied as it is. Without them, games draw text with a Latin-only font.
4. **Get Peanuts**: the generic host, downloaded from the newest release ([linux/release](../release/README.md)); on the `main` channel, or when there is
   no release yet, built in a fedora:44 podman container (the first build downloads Fedora's packages). Shown only while there is no host, or, as
   **Rebuild the host**, when a git checkout's host was built from another commit (a branch switch): that builds it from the checkout.
5. **Lepton** (optional): found under Steam's compatdata when the Peanuts Android app is there; imports its keys, fonts and packs, and each game's save at
   its first start. Turn it off, or choose its prefix, there.
The steps are numbered as they show. **Done** (or B) syncs Steam in the background as Setup closes: an entry per ready game, and one for the manager (see
[Steam](#steam)). There is no Sync Steam button: Prepare, a game's In Steam toggle, Update and Setup's Done each sync; `peanuts steam sync` does it by hand.

The same from the command line:

```
peanuts setup --add-game-dir /run/media/armada/SD/switch --keys ~/prod.keys --firmware ~/Firmware.zip   # without options: what is set and what is missing
peanuts update --no-steam                                # the newest release's host (install.sh already did this)
peanuts prepare <title ID>                               # each game (peanuts list shows them)
peanuts steam sync                                       # then peanuts steam restart, if it says so
```

Updating: **Update** (or `peanuts update`) follows the channel in the settings (`channel`), then syncs Steam:

- `release` (the default of a release package): the newest release is downloaded (sha256 checked). A release package install gets the whole new package (`app/<commit>`, the
  host in `host/<commit>`; the one before stays, for going back; the manager uses it from its next start). A git clone moves to the release's tag and
  takes only its host. Nothing is built on the device. Releases are looked for in origin and in upstream Peanuts Native (`release_repos`;
  [linux/release](../release/README.md#upstream)); one without the Linux archive doesn't count. No release at all yet falls back to `main`.
- `prerelease`: the same, with prereleases.
- `main` (a git clone only, and its default): the checkout follows its own branch's upstream, whatever branch that is (after a release's tag, the
  branch it was on before), and the host is built here when the commit changed.

`peanuts update --channel main` (or `release`) switches and is kept in the settings. Going back to an earlier release: `peanuts update --to linux-v0.1.0` (or `--to igawa6/peanuts-native@v0.2.0`), which moves the checkout and
the host together (they must match: shader chain and profiles); `peanuts update --list` lists the releases. The manager's top line shows the version
and when a newer release is out. The checkout is the manager's own, so commits made in it are replaced, while changed files stop the update. Prepare
still builds packs in the podman container either way.

## Uninstall

```
~/.local/share/peanuts/app/current/linux/launcher/uninstall.sh   # (a git clone: its own linux/launcher/uninstall.sh) asks whether to keep saves and packs, then to go ahead; --yes skips the questions
peanuts steam restart                                    # (or restart Steam) to see the entries gone
```

It removes the Steam entries the manager made (each game's and Peanuts Native's, with their artwork; `shortcuts.vdf` is backed up and other shortcuts stay),
`~/.local/bin/peanuts`, the desktop entry, the settings, the data folder (the checkout, hosts, packs, imported games, fonts, the copied keys, companions, logs)
and the build container images. **Your saves stay** in `~/.local/share/peanuts/saves`, where a new install finds them; `--delete-saves` removes them too,
`--keep-packs` keeps the packs, the games' mods and the `.nup` files imported from NSP files (so a reinstall needs no Prepare for those games), `--keep-images` keeps the
container images. Game folders and Lepton are never touched.

## Commands

| Command | Does |
|---|---|
| `peanuts setup [--game-dir <dir>]... [--add-game-dir <dir>]... [--keys <prod.keys>] [--firmware <folder or .zip>] [--lepton auto\|off\|<prefix>] [--import-lepton]` | sets the game folders (default `~/Games/Switch`), copies your keys, reads the fonts from your firmware; Lepton is optional (found under Steam's compatdata unless `off`; `--import-lepton` copies its keys, fonts and packs). Then shows what is set and what is still missing |
| `peanuts list [-v] [--json]` | every game found and its state: Ready, Prepare, Shaders need rebuilding, Prepare (import), No profile |
| `peanuts prepare <title ID> [--source auto\|build\|lepton] [--updates ask\|skip\|try] [--no-companion] [-j N]` | gets a game its pack and its companion. `auto` builds the pack here (below), or copies Lepton's (`lepton`) |
| `peanuts adopt [<title ID>...]` | copies Lepton's pack of each game (default: every game that has none of its own), when Lepton is there |
| `peanuts mods <title ID> [list \| add <folder, .zip or .pchtxt> \| on \| off \| up \| down \| remove <mod> \| build]` | a game's mods ([Mods](#mods)): `build` makes the build with the code mods that are on and translates the shaders the mods bring |
| `peanuts companion <title ID>` | installs or updates a game's Eden Duo companion |
| `peanuts host [list \| build \| use <commit>]` | the generic host of this checkout's commit, with every game's runtime profile made from the same commit (the last 2 hosts are kept); `build` always builds here |
| `peanuts update [--channel release\|prerelease\|main] [--to <tag>] [--list] [--no-steam] [-j N]` | what `Update` does: the newest release and its prebuilt host (or main, built here), then `steam sync`; `--to` goes to a given release |
| `peanuts run <title ID>` | starts a game (what a Steam entry runs); one log per start in the data folder's `logs/`, the last 5 kept |
| `peanuts env <title ID>` | prints the environment and command a start would use |
| `peanuts steam [sync \| list \| restart \| remove] [--dry-run] [--no-manager]` | Steam entries: one per ready game (unless turned off on its page) and one for the manager; `remove` takes every Peanuts entry out (uninstall.sh) |
| `peanuts ui` | the manager |

## What a start gives the host

As the Android launcher's `GameActivity`: `DM_ROMFS` (the game's `.nup` with the package `pack.tsv` names; for a game played from its NSP / XCI files,
`nsp:<base>|<update>` with `DM_NX_KEYS`, peanuts/docs/NSP-DIRECT.md), `DM_AOC_DIR` (a link `<n>.nup`, or `<n>.nsp`, per add-on, to the file that holds it), `DM_SAVE`, `DM_TEMP`, `DM_ROOT`, `DM_CTL`, `DM_FONT_DIR` (the firmware fonts), and `DM_PROFILE_PATH`, `DM_PROFILE_SEED`, `DM_PROFILE_PAIRS`,
`DM_PROFILE_PROGRAMS` for the generic host, and `DM_NICK`, the user name games see: `nickname` in `settings.json`, else the Steam user's name (from
Steam's `config/loginusers.vdf`), at most 32 bytes. `DM_LANG`, the game's language: `language` in `settings.json` (a console code such as `fr` or `en-GB`, for every game or under a
game's title ID), else the system's (`LC_ALL`, `LC_MESSAGES`, `LANG`), fitted to the languages the game has (its NACP) as the console does; nothing when neither
is a console language and the game's languages are not known (the host's default, English (US)). `DM_OPMODE`, the operation mode: `mode` in
`settings.json` (`handheld`, the default, or `docked`; for every game or under a game's title ID; a game's page in the manager toggles its own), never the screen's size
(the host scales to the screen instead: [linux/README.md](../README.md)). A game's extra lines (`"env": ["KEY=VALUE"]` under its title ID in `settings.json`) come last.

When Lepton is used (Setup), the first start of a game copies its save from Lepton when Lepton has one; Lepton's own folder is never written to, and a save the
manager already has is never replaced. `PN_COMPANION_DIR` is the data folder's `companions/`.

## Folders

Everything the manager writes is under `~/.local/share/peanuts` (`PEANUTS_DATA`); its settings are `~/.config/peanuts/settings.json` (`PEANUTS_CONFIG`).

| Path | Holds |
|---|---|
| `host/<commit>/nxhost`, `host/<commit>/profiles/` | built hosts with their profiles; `host/current` is the one games start with |
| `host/build` | the container build's folder (kept for the next, incremental build) |
| `games/<name>/`, `work/<title ID>-work/` | `.nup` files imported from compressed NSP files, `direct [<title ID>]/` (the code and `nsp-direct.tsv` of a game played from its uncompressed NSP / XCI files where they are; setting `nsp_direct`, on by default), and each built pack's work folder (shader cache) |
| `companions-src/`, `companions-dl/`, `companions-build/` | the companions' checkout, downloaded packages and module builds |
| `packs/<title ID>` | packs |
| `saves/<title ID>`, `temp/<title ID>`, `root`, `aoc/<title ID>` | what `DM_SAVE`, `DM_TEMP`, `DM_ROOT` and `DM_AOC_DIR` point at |
| `keys/prod.keys` | your keys (Setup copies them) |
| `firmware/fonts/` | the firmware's shared fonts (`DM_FONT_DIR`), with the system data the importer takes beside them in `firmware/` (an older install's `fonts/` is used while it is the only one) |
| `importer-build/` | the importer (`nximport_cli`), built in the container to read a firmware |
| `companions/` | Eden Duo packages (the host's default search folder, [companions/README.md](../companions/README.md)) |
| `mods/<title ID>/<mod>/` | each game's mods ([Mods](#mods)); `packs/<title ID>-mod-<hash>` are their builds with code mods |
| `sdcard/<title ID>/` | each game's SD card: what it writes there (mods' SD card files are read before it) |
| `logs/` | one log per start |
| `icons/<title ID>.png` | icons of games that have only NSP or XCI files so far, read with your keys by the release host's importer (a `.nup` keeps its own) |

## Building a pack

Prepare runs the PC builder (`peanuts/scripts/peanuts_build.py`, [BUILDER.md](../../peanuts/docs/BUILDER.md)) in the build container
(`Containerfile`: Python 3.14 with Capstone, lz4 and zbic, SPIRV-Tools, the .NET 10 runtime, gcc). The game folders are mounted read only. NSP or XCI files
(base, update, DLC) are imported into a `.nup` in the data folder's `games/<name>/` first; a game that already has a `.nup` is packed from it. The pack is made in
`work/<title ID>-work/android-pack` (the shader cache stays beside it for the next build) and copied to `packs/<title ID>`. The shader translator is the
repository's bundled build (`dm/gfx/tools/dmsh_xlate_bin`), run on the container's .NET runtime.

An update newer than the profile knows (no `build v<N>` row in its `game.tsv`) is the player's choice. The game page then shows two buttons, and
`peanuts prepare` asks on a terminal (`--updates skip|try` answers ahead). **Leave it out** builds the newest update the profile knows, or the base game.
**Try it** builds with that update, passing `--any-version` to the builder. The code patches and shader lists are then the profile's for an older
build, so this is untested, and `pack_android.py` still stops if the update's shaders are not the profile's.

## Shaders a game compiles at run time

A few games compile some shaders while they boot, with their own GLSLC (Fire Emblem: Three Houses, Hyrule Warriors: Definitive Edition, Portal, Portal 2,
Catherine: Full Body, Crash Team Racing Nitro-Fueled), so no game file holds them. Prepare does what the Android app does: it builds a pack without shaders
(`work/<title ID>-work/capture-pack`), boots it in the current host, hidden and silent, with its own save and temporary folders and `DM_GLSLC_CAPTURE`
(`dm/host/hle_glslc.c`) until every output the profile's shader map names is in `work/<title ID>-work/glslc_capture` (at most 150 s; the host's log is
`glslc_capture.log` beside it), then builds the pack with them. The capture is kept for the next build. It needs a built host (Prepare builds one first).

## Companions

Prepare (or `peanuts companion`, or the game page's button) takes the newest release of the game's Eden Duo companion from
[eden-duo-companions](https://github.com/igawa6/eden-duo-companions) (the catalog the Android app uses), checking its sha256 when the release gives one. A
package with a native module gets that module built for linux-aarch64 from a checkout of the same repository in the build container
([companions/build_modules.sh](../companions/build_modules.sh), its CMake target found by the title ID) and added with
[companions/repack.py](../companions/repack.py); a declarative package is installed as it is. Either goes to `companions/<name>`, where the host looks first.

## Steam

`shortcuts.vdf` is Steam's binary key-value file. A sync changes only the entries whose launch options are `run <title ID>` (and the manager's, `ui`), keeps every
field it does not set and every other shortcut as it was, removes only the entries of games turned off in Steam on their page (a game the library does not
have ready, say on a memory card that is out, keeps its entry), and copies the file to `shortcuts.vdf.peanuts-<time>` first (the last 5 are kept). A renamed game keeps
its app id, so its artwork and play time stay. Artwork goes to `config/grid/<app id>{p.png,.png,_hero.png,_icon.*}`, made from the game's icon with Qt.
The manager's own entry gets a plain hero and its name as `_logo.png`, which Steam lays over the hero, centred (`<app id>.json`).
While Steam runs with its local debug port open (127.0.0.1:8080; ArmadaOS's Steam launcher and Decky Loader both turn it on), a sync makes the same changes through
Steam's own shortcut calls (`SteamClient.Apps`, as Decky plugins such as SteamGridDB do; [steamlive.py](peanuts_linux/steamlive.py)): they show at once, Steam
writes `shortcuts.vdf` itself, and a new entry gets the app id Steam picks. Otherwise, or when a call fails (the calls are not documented and can change with a
Steam update), the sync writes the file, which Steam reads only when it starts: then **Restart Steam** (in Game Mode that restarts the session, about 20 s). The library's top row
leaves that button out when Decky Loader is installed (`~/homebrew/services/PluginLoader`), since Decky keeps the port open.
After **Update** installs a new version, the manager restarts itself after a 5 second countdown (A: now, any other button: stay).
Steam starts entries with `DISPLAY=:1`
and no Wayland display; the host's SDL window and the manager use X11 there.

## Mods

A game's page has **Mods**, where mods are added (a mod's folder, its `.zip`, or a single `.pchtxt` patch, chosen with the file browser), turned on and
off (A), moved up or down and removed (X). The mods work as in the Android app (`android/app/.../dev/peanuts/mods`), and are kept in the same shape: a folder
per mod in `mods/<title ID>/` with `romfs/`, `exefs/`, `exefs_patches/<set>/`, `cheats/`, `aoc/<add-on index>/romfs/` and `sdcard/` and the same `mod.json`. A folder put there by hand counts too (on,
after the others). [mods.py](peanuts_linux/mods.py) has the details.

- **Installing** recognises the Atmosphère layout (`atmosphere/contents/<title ID>/romfs`, `atmosphere/exefs_patches/<set>/<build id>.ips`), yuzu / Eden's
  (`load/<title ID>/<mod>/romfs`, `exefs/*.pchtxt`), Ryujinx's (`mods/contents/<title ID>/<mod>/`), a bare mod folder, and those inside the folders a zip
  wraps them in. A folder named after one of the game's add-ons holds files for that add-on, and the folders beside `atmosphere/` (or an SD card's root
  alone) are the mod's SD card files, such as Cobalt's `engage/mods/`. A mod for another game (its title
  ID folder or `main.npdm`) is refused, and so is one whose patches are all for another build of the game; a download that holds several mods asks for the
  one to install. `.7z` and `.rar` files have to be unpacked first.
- **Files mods** (romfs) apply from the game's next start: the host reads their `romfs/` folders over the game's own (`DM_ROMFS_OVERLAY`), and the mod
  higher in the list wins a file two mods change. Files for an add-on go over that add-on's own (`DM_AOC_OVERLAY_<index>`), and SD card files are read
  before the game's own SD card folder, `sdcard/<title ID>/`, which takes what the game writes (`DM_SDCARD_OVERLAY`, `DM_SDCARD`).
- **Shaders a mod brings**: a mod with models of its own can have shaders the game's library lacks, whose draws the host leaves out. Leaving the Mods page
  (or `peanuts mods <title ID> build`, or Prepare) translates them once per mod and shader version, as the Android app does
  (`dm/peanuts/mods/mod_shaders.py` in the build container, a minute or two for a large mod), into the mod's `shaders/`; the host searches them after the
  game's (`DM_VK_SHLIB_MODS`). Until then the game's page says which mods wait for it; the game still starts.
- **Code mods** (an `exefs/` module such as `main` or `subsdk1`, IPS / IPS32 patches, `.pchtxt` patches, which are made into IPS32 at the build, read as
  yuzu reads them, or `.nro` plugins among the SD card files or in `romfs/skyline/plugins`) need a build of the game with them:
  `pack_android.py --modules / --mod-exefs / --mod-patches / --mod-nro` in the build container, into a pack of its
  own (`packs/<title ID>-mod-<hash>`), so the game's own pack stays and turning the mods off needs no build. It starts from the game's rewritten modules and
  its shader cache, so only the code a mod changes is rewritten (a few minutes). It starts by itself when the Mods page is left with code mods on and no build
  for them (or with **Build with mods now**, or `peanuts mods <title ID> build`), and Prepare makes it after the game's own pack. While code mods are on, the
  game starts only with their build (the state **Build with mods** until it is made): played without its code, a code mod's save can be written over
  before the first picture, as the Android app found. A code mod's own romfs applies only with that build, for the same reason. Modules a mod's hook
  framework patches at run time (exlaunch) do not work, as on Android.
- **Cheats** in a mod's `cheats/` are kept but not used yet: the Linux host has no in-game cheats menu, and code cheats need the Android path
  (`dm/peanuts/peanuts_cheats.h`). Mod kits (the Android app's ports of a mod to another version, such as CTGP's for Mario Kart 8 Deluxe) are not on Linux yet.

## Removing a game

A game's page has **Remove…**. For a game Prepare made something for, it asks whether to remove only the prepared files (the first choice: the pack,
builds with mods, the shader cache and work folder, a direct game's folder, the companion; the game files stay, so Prepare can make them again) or
everything, which asks again and also deletes the game's `.nsp` / `.xci` / `.nup` files, its mods, logs, icon and settings. A game not prepared is
deleted entirely after one confirmation. Either way its Steam entry goes, and its saves (`saves/<title ID>`) stay. A file that also holds another
game's content is kept, a game folder itself is never removed (only subfolders the delete left empty), and nothing under Lepton is touched.

## Unreal games

The builder decodes the Unreal archives of the games in its `PC_DECODE` list by itself. For every other Unreal game (Pikmin 4, TRIANGLE STRATEGY, the
DRAGON QUEST remakes, ...) Prepare gives it the open-source Oodle worker it uses for those (`dm/third_party/ooz`, built once in the container into
`peanuts/.build/ooz/unoodle`) as `DM_OODLE_OOZ`, so it decodes them the same way instead of with the game's own decoder as the Android app does.
`pack_android.py` takes the result only when every shader key is the profile's, so a game the worker cannot decode stops with that message instead of
getting a wrong pack. New Pokémon Snap, whose shaders are in Oodle-compressed DRPF archives the builder refuses without a decoder (`PC_REFUSE`), gets
the worker the same way. These games are not tested on a device yet.

## Not yet

- Android's game settings (resolution, frame rate cap) as rows instead of extra environment lines.
- Saves from Eden.

## Tests

`python3 -m unittest discover -s linux/launcher/tests` (makes small `.nup` files with `dm/tools/nup_pack.py`; no device, Steam or podman).
