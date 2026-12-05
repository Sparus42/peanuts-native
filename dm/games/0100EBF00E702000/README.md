# STAR OCEAN First Departure R (`0100EBF00E702000`)

US release, base game v0 (the game has no update), SDK 8.2.1. Its own engine (no known engine was recognised) with CRIWARE, rendering with **NVN** (`main` imports only `nvnBootstrapLoader` from it). Modules `main`, `subsdk0` (GLSLC), `subsdk1` (NintendoSDK_movie) and `sdk`.

Status: a profile of this fork, written on Linux from a survey of the game files and the full shader split. Prepared and started on an AYN Thor (ArmadaOS, Adreno 740, Armada's default Turnip from Mesa 26.2.6, driver ID 18, the Linux host at `9d313e8`, handheld mode) on 2026-12-04: the opening movie (H.264 through FFmpeg, with sound), the title screen and, after New Game, the portrait and voice screen. 60.0 fps in every 5-second frame line after the first (GPU busy p50 2.1 ms, p90 4.3 ms), no crash in a 186-second run, no `SetHeapSize` failure with the survey's memory keys. The owner then started it from its Steam shortcut (the Peanuts install at the profile's commit) and played a few minutes with no problem seen. Not tried: longer play (battles, saves, other movies), the system driver.

## What was found

- **Modules.** `main` `5ec132f4…` (3.5 MB of code, 127 MB of bss), `subsdk0` `c8a3cc0b…` (GLSLC), `subsdk1` `60c6edbb…` (NintendoSDK_movie), `sdk` `5fd4f531…`.
- **NPDM.** 64-bit, no system resource. `main` sets a heap.
- **Imports.** `main` imports 265 symbols, one of them from NVN (`nvnBootstrapLoader`). No `glslcCompile` import, and the boot showed no GLSLC activity: `subsdk0` is linked but the shaders are precompiled.
- **Shaders.** 38 (25 pixel, 13 vertex), all in one BNSH container embedded in `main`, with 29 vertex / pixel pairs from its variations. In the boot the game set 57 shader parts, none outside the profile's lists, and built 11 graphics pipelines with none failing.
- **RomFS.** 146 files, 4.08 GB: one CRI CPK, `so1_en_data0.cpk` (4.08 GB), and 145 small `.dat` files under `Debug/ScenarioData`. The split decoded all 192 entries of the CPK and found no shader in them, so `shader_files.tsv` is empty and the targeted split (Prepare) reads no RomFS file.

Times on the AYN Thor in the build container: import 9 s, survey 35 s, provisional profile 38 s, full shader split 1 min 28 s (reading the `.nup` in place), pack 17.5 s (37.3 MiB; the shader library is 0.1 MB).

## What is guessed

| Setting | Why it is a guess |
|---|---|
| `mem_reserve 0x100000000`, `mem_alias 0x10000000`, `mem_stack 0x10000000`, `app_pool 0xCD500000`, `sys_resource 0x0` | `profile_guess.py`'s rule for a game with no system resource that sets a heap: a 3.25 GB heap region (the pool less 64 MB and the 126 MB bss). The heap check does not run on Linux; on the Thor the game set a 3.02 GB heap, which fits. The 256 MB alias region is not measured beyond the opening |
| `modules main subsdk0 subsdk1 sdk` | the rule (every module `main` imports from) |
| `zip_store`, `romfs_marker` | the rule (the CPK is the only large file) |
| `shader_groups /Debug/=debug` | the rule (RomFS top-level folders); no shader comes from the RomFS, so it groups nothing |
| `build` row's display version `?` | the import keeps no control data |

`shader_facts.tsv` has no rows (no PC shader pairing, no compute shader). `bf_want.tsv`, `pso_manifest.tsv` and `pso_pairs.tsv` are empty. No `patches.py`.

## Open

- Gameplay: the field, battles, saves, the other movies.
- The system driver.
- The alias region beside the heap is not measured past the opening.
