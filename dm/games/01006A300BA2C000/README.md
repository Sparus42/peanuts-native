# Umineko no Naku Koro ni Saku ~Nekobako to Musou no Koukyoukyoku~ (`01006A300BA2C000`)

Japanese release, update v196608 over the base game, SDK 9.3.1. Its own engine (no known engine was recognised), rendering with **NVN** (`main` imports only `nvnBootstrapLoader` from it). Modules `main`, `subsdk0` (NintendoSDK_movie) and `sdk`; the base game also has a second movie module, `subsdk1`, which the update's ExeFS leaves out.

Status: a profile of this fork, written on Linux from a survey of the game files and the shader split. Prepared and played on an AYN Thor (ArmadaOS, Adreno 740, Turnip from Mesa 26.2.6, the Linux host) on 2026-12-03: the opening movie with its sound, the title and the game at 60 fps (the host's 5-second frame lines), no crash. That took three host fixes found with this game: the targeted split that reads no RomFS file (`shader_split.py` `profile_files`), the Linux sound feeder ring (`hle_audio.c`; before it half of the stream was silence) and H.264 on slice threads (`av_ffmpeg.c`; before it the opening movie stood on its first frames). The system driver was not tried, and the heap region is sized from the game's request, not measured beyond it.

## What was found

- **Modules.** Update v196608: `main` `7616f896…`, `subsdk0` `5a7ada8d…`, `sdk` `ad3fdfbd…` (the base game's `subsdk0` and `sdk`). The base game: `main` `d350c2bb…`, plus `subsdk1` `a4b620d9…`. `main` is small (1.1 MB of code). Only the update has a build row: the base game alone is not supported by this profile.
- **NPDM.** 64-bit, 256 MB of system resource (virtual address memory). `main` sets a heap.
- **Imports.** `main` imports 267 symbols: C++ helpers (`nv::InitializeGraphics`, `nv::SetGraphicsAllocator`, `movie::SetCoreMask`), `nn::os`, libc, `nn::fs`, `nn::hid`, `nn::oe`, `nn::audio`, `nn::codec` (Opus), `nn::mem`, `nn::vi`, `nn::account`, `nn::time`, `nn::diag`. No `glslc*` import: the game does not compile shaders at run time.
- **Shaders.** 60 GLSLC outputs embedded in `main` (49 pixel, 11 vertex), the same 60 keys in the base game's `main` and the update's (at other offsets). The survey counts 80 GLSLC output magics (`0x19866891`) in `main`; the split took 60 of them as whole outputs. Every vertex shader is paired with one pixel shader (`6614f0af738ffaa7`) as a cover in `shader_pairs.tsv`; the real pairs exist only at run time.
- **RomFS.** `copyright.bmp` and `data.rom` (10.33 GB), and the update adds `patch.rom` (25 MB), also `ROM2`. `shader_files.tsv` is the full split's empty list, so the targeted split (Prepare) reads none of them: the full scan of `data.rom` read through the NSP files (Prepare's direct path) ran the Thor out of memory once, beside Steam (a worker killed, `BrokenProcessPool`), while the same scan from a `.nup` peaked at 2.6 GB. `data.rom` is one archive whose first bytes are `ROM2` and a small header; no tool here reads it, so the split could not look inside it. Whether it holds shaders is not known: if the game draws with shaders the library lacks, a capture run (`DM_NVN_SHDUMP`, [NEW-GAME.md](../../../peanuts/docs/NEW-GAME.md#games-the-pc-split-cannot-read)) finds them.

Times on the AYN Thor in the build container: import 22 s, survey 26 s, provisional profile 28 s, full shader split 13 s (reading the `.nup` in place; base game, then update with J=2, 2.6 GB container peak).

## What is guessed

| Setting | Why it is a guess |
|---|---|
| 5 GB block: `mem_reserve 0x140000000`, `mem_alias 0x50000000`, `mem_stack 0x10000000`, `app_pool 0xCD500000`, `sys_resource 0x10000000` | `profile_guess.py`'s rule for a game with a system resource that sets a heap. The survey's 128 MB heap region failed on the Thor (`SetHeapSize OOM: req 0x18000000 > cap 0x8000000` on the base game, `req 0xc9400000` with update v196608, then a crash in `sdk` at `nninitStartup`); the heap region is now 3.25 GB by `heap_signals`' rule. The 1.25 GB alias region beside it is not measured |
| `modules main subsdk0 subsdk1 sdk` | the rule (every module `main` imports from) |
| `zip_store`, `romfs_marker` | the rule (`data.rom` is the only large file) |
| no `pad_layout` | a visual novel; the iPhone's default layout is enough |
| `build` row's display version `?` | the import keeps no control data |

`shader_facts.tsv` has no rows (no PC shader pairing, no compute shader). `bf_want.tsv` and `pso_manifest.tsv` are empty. No `patches.py`.

## Open

- Long play: later chapters, saves, other movies.
- Whether `data.rom` holds shaders the split missed (none was missing in the opening).
- The alias region beside the 3.25 GB heap region (1.25 GB) is not measured.
