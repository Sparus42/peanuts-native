# Installing Peanuts Native on ArmadaOS (AYN Thor)

This runs Switch games you own natively on the AYN Thor under ArmadaOS, **without Lepton or the Android app**. Games show up as entries in Steam and
are played from Game Mode, with the Eden Duo companion on the bottom screen.

> [!WARNING]
> This is an early test build. Only three games have been tried (see [What works](#what-works)), and things will break. Keep backups of your saves.

## What you need

- An **AYN Thor running ArmadaOS**, using **Armada's default GPU driver**. Other drivers (for example the DroidDeck one) caused GPU faults on the bottom
  screen; switch back to the default before testing.
- Free storage: a few GB for the build container, plus each game you prepare (about the size of the game again, plus a few GB for its build).
- An internet connection: Peanuts itself is downloaded prebuilt, and the first Prepare downloads Fedora packages into a container.
- **Your own** `prod.keys`, dumped from your own Switch.
- **Your own** Switch firmware dump, as a folder of `.nca` files or a `.zip` (recommended: games take their fonts from it).
- **Your own** game dumps with their updates: `.nsp` (tested) or `.nup`. `.xci`, `.nsz` and `.xcz` files are listed too but have not been tried.
  A game needs the update version in the [Supported games](../README.md#supported-games) table.

ArmadaOS has no compiler: Peanuts comes prebuilt from this fork's releases, and game packs are built inside a `fedora:44` podman container. Python, PySide6, SDL3 and podman come with ArmadaOS, so
there is nothing else to install. This project contains no keys, firmware or games and never downloads any.

## 1. Install

You need a terminal on the Thor once (Desktop Mode, or SSH from another computer). Run:

```
curl -fsSL https://github.com/Sparus42/peanuts-native/releases/latest/download/install-peanuts.sh | bash
peanuts steam restart
```

- The installer downloads the newest release (about 90 MB), checks it, and installs it into `~/.local/share/peanuts`. It adds the `peanuts` command
  (`~/.local/bin/peanuts`), a **Peanuts Native** desktop entry, and a **Peanuts Native** entry in Steam (the manager).
  If Steam has no signed-in user yet, it says so; sign in, then run `peanuts steam sync`.
- While Steam runs, the entries show at once (through Steam's local debug port, which ArmadaOS opens). If `install.sh` says Steam needs a restart instead,
  run `peanuts steam restart` (in Game Mode the session restarts, about 20 seconds).

To install by hand instead: download `peanuts-linux-aarch64.tar.gz` from the [latest release](https://github.com/Sparus42/peanuts-native/releases/latest),
then run `tar xzf peanuts-linux-aarch64.tar.gz && ./peanuts-linux/install.sh`. The unpacked folder can be deleted afterwards.

## 2. Setup (in Game Mode)

Start **Peanuts Native** from your Steam library. On its first start it opens **Setup**. Move with the D-pad, **A** chooses, **B** goes back. Files and
folders are picked with a built-in browser; **Y** jumps to Home, `~/Games`, `~/.switch` and memory cards or USB drives.

Steps 1 and 2 are required. A step that is done for good leaves the list, so the numbers can differ from these.

1. **Game folders.** Where your games are. The default is `~/Games/Switch`; add as many as you like, including a memory card. They are only read.
2. **Your prod.keys.** Copied into Peanuts' data folder.
3. **Firmware fonts** (recommended). Choose your firmware folder or `.zip`; the fonts are read out of it. Without them games use a Latin-only system font.
4. **Get Peanuts.** The program that runs games. `install.sh` has usually downloaded it already, and then this step isn't shown; if not, this
   downloads it (and is required).
5. **Lepton** (optional). Only if you used the Peanuts Android app under Lepton: it imports that app's keys, fonts and game packs, and copies each game's
   save the first time you start it here. Lepton's files are never changed. Set it to off if you don't want this.

Press **Done** (or **B**): the manager adds its Steam entries in the background as Setup closes.

## 3. Prepare a game

Back in the library, open a game and press **Prepare**. This imports NSP files, rewrites the game's code, translates its shaders and installs its
Eden Duo companion. It takes a long time: Super Mario Odyssey took about 30 minutes on the Thor. Keep the Thor awake and plugged in.

Uncompressed `.nsp` and `.xci` files are played where they are: Prepare copies only the game's code (tens of MB), not the whole game, so **leave those
files where they are** afterwards. If one is moved or deleted, the library says which, and the game needs Prepare again. Compressed files (`.nsz`, `.xcz`)
are imported into a `.nup` copy as before. To always import, set `"nsp_direct": false` in `~/.config/peanuts/settings.json`.

When it finishes, the manager adds the game to Steam, and it appears in your library right away. (Without Decky Loader, if the library's last line
says Steam needs a restart, press **Restart Steam** in the top row.) Start it from Steam like any
other game. Steam Input works as usual, so you can rebind controls in Steam.

The game's page also has **In Steam** (on or off), **Mode**, **Mods**, **Companion** (install or update it), **Last log** and **Remove**.

## Companions on the bottom screen

In Game Mode the companion opens on the bottom screen on its own when a game starts, with touch. If another app (such as ArmadaLive) is on that screen, the companion opens over it.
Companions come from the [Eden Duo companions](https://github.com/igawa6/eden-duo-companions) catalog; a game without one there just has no companion.

## Saves

Saves live in `~/.local/share/peanuts/saves/<title ID>`. If Lepton is turned on in Setup, a game's save is copied from the Android app the first time the
game starts here; after that the two are separate, and a save Peanuts already has is never replaced. Saves from Eden are not imported yet.

## Updating

The manager's top line shows your version, and says when a newer one is out. Press **Update** (top row): it downloads the newest release and
updates Steam. If a game then says **Shaders need rebuilding**, open it and press **Prepare** again. The same from a terminal: `peanuts update`.

If a new version is worse, go back to the one before: `peanuts update --list` shows the versions, `peanuts update --to linux-v0.1.0` goes back to one.

An update keeps the version before it, so you can go back (below). Don't edit files in `~/.local/share/peanuts/app`: an update replaces them.

## What works

| Game | State |
|---|---|
| Super Mario 3D World + Bowser's Fury | Plays at 60 fps. Prepare builds it on the Thor. No companion in the catalog. |
| Super Mario Odyssey | Plays. Prepare builds it on the Thor and installs its companion. Rare crashes are being looked into. |
| Fire Emblem: Three Houses | Plays at 60 fps, with its companion. Prepare builds it on the Thor (it boots the game once to capture its shaders). |

Prepare can build every other game in the Supported games table except New Pokémon Snap, but none of them has been tried on Linux yet; Unreal Engine games are the least tested. A game marked **No profile** isn't supported at all.

## Known issues

- **Super Mario Odyssey** crashes now and then. If it happens, send the log (below).
- **Gyro** sensitivity differs from what games expect. This comes from ArmadaOS and will be fixed there, not in Peanuts. If you bind the gyro in Steam
  Input instead (to a stick or the mouse), add the line `DM_DECK_IMU=0` for that game (see below) so it isn't applied twice.
- Game settings like resolution or a frame rate cap are not in the manager yet.

Per-game extra settings go in `~/.config/peanuts/settings.json`, under the game's title ID:

```json
{ "games": { "0100000000010000": { "env": ["DM_DECK_IMU=0"] } } }
```

## Reporting a problem

Each start writes a log to `~/.local/share/peanuts/logs/<title ID>-<date>-<time>.log` (the last 5 per game are kept). The game's **Last log** row shows
the end of the newest one.

Send the person who shared this fork with you:

- the log file,
- the game, its title ID and its update version,
- the Peanuts version (the top line of the manager, or `peanuts update --list`),
- what you did just before the problem.

Please don't report Linux problems to the upstream Peanuts Native project: this port is separate.

## Uninstalling

```
~/.local/share/peanuts/app/current/linux/launcher/uninstall.sh
```

It asks before doing anything: whether to keep your saves (yes by default) and your prepared games (no by default), then to confirm. `--yes` skips the questions. It removes the Peanuts Steam entries and their artwork (your other shortcuts stay), the `peanuts`
command, the desktop entry, the settings, the build container images and everything in `~/.local/share/peanuts` **except your saves**. Saves stay in
`~/.local/share/peanuts/saves`, and a later install picks them up again. Add `--delete-saves` to remove them too, `--keep-images` to keep the container
images, or `--keep-packs` to keep the prepared games (`packs/` and the imported `games/`), so a reinstall needs no Prepare for them. Your game folders and Lepton are never touched. Restart Steam afterwards to see the entries gone.

For the details behind each step, the command line and the folder layout, see [launcher/README.md](launcher/README.md).
