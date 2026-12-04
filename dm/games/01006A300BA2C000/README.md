# Umineko no Naku Koro ni Saku ~Nekobako to Musou no Koukyoukyoku~ (`01006A300BA2C000`)

Japanese release, base game v0 (no update), SDK 9.3.1. Its own engine (no known engine was recognised), rendering with **NVN** (`main` imports only `nvnBootstrapLoader` from it). Modules `main`, `subsdk0` and `subsdk1` (both NintendoSDK_movie, 8.3.1 and 9.3.1) and `sdk`.

Status: a provisional profile of this fork, written on Linux from a survey of the game files and the shader split. **The game has not been packed or booted with it yet**, on any device or driver. The memory keys are the survey's guess.

## What was found

- **Modules.** `main` `d350c2bb…`, `subsdk0` `5a7ada8d…`, `subsdk1` `a4b620d9…`, `sdk` `ad3fdfbd…`. `main` is small (1.1 MB of code).
- **NPDM.** 64-bit, 256 MB of system resource (virtual address memory). `main` sets a heap.
- **Imports.** `main` imports 267 symbols: C++ helpers (`nv::InitializeGraphics`, `nv::SetGraphicsAllocator`, `movie::SetCoreMask`), `nn::os`, libc, `nn::fs`, `nn::hid`, `nn::oe`, `nn::audio`, `nn::codec` (Opus), `nn::mem`, `nn::vi`, `nn::account`, `nn::time`, `nn::diag`. No `glslc*` import: the game does not compile shaders at run time.
- **Shaders.** 60 GLSLC outputs embedded in `main` (49 pixel, 11 vertex). The survey counts 80 GLSLC output magics (`0x19866891`) in `main`; the split took 60 of them as whole outputs. Every vertex shader is paired with one pixel shader (`6614f0af738ffaa7`) as a cover in `shader_pairs.tsv`; the real pairs exist only at run time.
- **RomFS.** Two files at the root, 10.33 GB: `copyright.bmp` and `data.rom`. `data.rom` is one archive whose first bytes are `ROM2` and a small header; no tool here reads it, so the split could not look inside it. Whether it holds shaders is not known: if the game draws with shaders the library lacks, a capture run (`DM_NVN_SHDUMP`, [NEW-GAME.md](../../../peanuts/docs/NEW-GAME.md#games-the-pc-split-cannot-read)) finds them.

Times on the AYN Thor in the build container: import 22 s, survey 26 s, provisional profile 28 s, shader split 13 s (reading the `.nup` in place).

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

- Pack and boot on a device: the title, a new game, text and movies (the two movie modules).
- Whether `data.rom` holds shaders the split missed.
- The memory keys, once the heap the game asks for is seen.
