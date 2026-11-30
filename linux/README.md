# Linux host (glibc arm64)

`nxhost` for ARM Linux with glibc, aimed at ArmadaOS on the AYN Thor (Fedora based, glibc 2.43, Turnip on the Adreno 740), so a pack runs without going through an Android container. It runs the same packs as the Android host: modules rewritten with `dm/tools/patch_nso.py --target android`.

**Status: headless bring-up.** The host builds and links; the platform layer passes its checks. There is no window, Vulkan replay, audio device or hardware decoder yet.

## Build

On the device (needs gcc or clang, CMake, Ninja, Python 3, zlib headers):

```
cmake -S linux/host -B build-linux -G Ninja -DNX_GENERIC_HOST=ON      # or -DGAME=<title ID>
cmake --build build-linux                                               # nxhost
cmake --build build-linux --target nxhost_plat_check                    # platform checks, no game
```

From an x86_64 Debian / Ubuntu machine: install `gcc-aarch64-linux-gnu g++-aarch64-linux-gnu zlib1g-dev:arm64` (arm64 multiarch) and add `-DCMAKE_TOOLCHAIN_FILE=linux/host/aarch64-linux-gnu.cmake`, plus `-DNX_TEST_RUNNER="qemu-aarch64;-L;/usr/aarch64-linux-gnu"` for the checks. The checks run under `qemu-aarch64 -L /usr/aarch64-linux-gnu` too, except the kernel write copy (`process_vm_writev`), which qemu-user does not implement: the test skips it there.

## Run

As the Android host's `nxhost_main`: `nxhost <pack dir> [mod...] [-- game arguments]`, with the same `DM_*` environment (`DM_ROMFS`, `DM_SAVE`, `DM_PROFILE_PATH` for the generic host, and so on; [android/TESTING.md](../android/TESTING.md)). The guest runs on a thread with an 8 MB stack, and the main thread waits for it.

Give it the firmware's shared fonts with `DM_SHARED_FONT=<folder>/standard.ttf`. The host picks up `cjk_*.ttf` and `nintendo_ext.ttf` from the same folder. The Android app's importer writes them to its `files/firmware/fonts/`; under Lepton on the Thor, that is the prefix's `internal/dev.nxnative.android.peanuts/files/firmware/fonts/`. Without that variable, the host falls back to the distribution's Noto Sans, DejaVu Sans or Liberation Sans (Latin only). A game that finds no font at all can wait at startup for ever: Super Mario 3D World did.

The packs the Android app built under Lepton run as they are: `nxhost <Lepton prefix>/external/Android/data/dev.nxnative.android.peanuts/files/packs/<title ID>`, with `DM_ROMFS` set from the pack's `pack.tsv` `romfs` row (for example `DM_ROMFS="<game>.nup:update/262144/romfs"`). Add-on content goes in `DM_AOC_DIR`, as links named `<n>.nup`.

## On the Thor so far

Headless runs from the packs built under Lepton (ArmadaOS, glibc 2.43, built in a `fedora:44` container, run on the host OS):

- **Fire Emblem: Three Houses:** 60 s of the game loop at 60 fps (16.8 ms median frame), all 6 add-ons mounted, saves written and committed, the VP9 intro movie decoding on libvpx.
- **Super Mario 3D World + Bowser's Fury:** with the firmware fonts, 60 s at 60 fps (16.67 ms median, none dropped), and the save mounted. Without a font, it waited at startup.

## How it differs from the Android host

- **Guest thread slot.** Rewritten code loads its slot block from `[tpidr_el0 + 0x10]`, which is Bionic's `TLS_SLOT_APP`. On glibc arm64 that word is where the executable's static TLS block starts: the 16-byte TCB comes first, then the block, when its alignment is 16 or less. `plat_linux.c` defines the first thread-local of the executable (`g_tls_app`, in `.tdata`, in the first object linked), so the same packs work on both hosts. `linux/host/check_tls.py` fails the build if the link moved it, and `plat_slots_init` dies at start-up if it is moved anyway. [android/PORTING.md](../android/PORTING.md) has the details and the test results. Because of this, `nxhost` must be an executable, not a shared library.
- **Thread IDs of other threads.** These use `pthread_gettid_np` (glibc 2.42+), looked up at run time. Older glibc gives 0, and every current caller only asks about itself.
- **Stack range.** glibc already leaves out the guard page.
- **Device model.** This is read from the device tree, then from DMI.
- **Platform macros.** `PLAT_LINUX` is set for glibc arm64. `PLAT_LINUX_KERNEL` is set for both Linux kernels.

## Audio, input and movies

Built with SDL3 (`NXHOST_SDL`, default on; Fedora `SDL3-devel`) and FFmpeg's headers (`NXHOST_FFMPEG`, default on; `ffmpeg-devel` from RPM Fusion, whose libavcodec major must match the device's: 62 on ArmadaOS 44). Either one missing turns that part off at configure time.

- **Audio:** each AudioOut opens an SDL3 stream on the default playback device, 48 kHz PCM16, with a 5 ms period asked (`DM_DBG_AU_FRAMES=N` to change it). `DM_AUDIO=0` plays every output on the silent sink.
- **Controllers:** SDL3 gamepads go through `input_android.c`, so players, the join screen, `DM_PAD_MAP` and `DM_PAD_DEADZONE` work as on Android. Buttons map by position: the right face button is the Switch's A. On ArmadaOS the Thor's controls are InputPlumber's virtual Steam gamepad (28de:11ff), which SDL hides by default; the host allows it. Buttons and sticks come through Steam Input, so Steam's rebinding applies. Steam's virtual pad carries no motion: Steam's own gyro bindings (to a stick or the mouse) work as usual, and `DM_DECK_IMU=1` makes the host read the Thor's gyro itself from InputPlumber's Steam Deck–format device as the game's motion sensor (for motion aiming; leave Steam's gyro binding off then). An external controller with sensors (DualSense, Switch Pro) gives motion through SDL. Rumble goes to `SDL_RumbleGamepad`.
- **Keyboard:** arrows, X / Z / S / A for A / B / X / Y, Q / W for L / R, 1 / 2 for ZL / ZR, Enter for Plus, Backspace for Minus. `DM_KEYBOARD=0` turns it off.
- **Movies:** AAC on FFmpeg's `aac`, H.264 on `h264` with 4 threads (`DM_AVC_DECODER`, `DM_AVC_THREADS`, `DM_AAC_DECODER` to change them). `nxhost_av_test` and `nxhost_input_test` check both on the device without a game (see the top of each file in `linux/host/tests`).

## Stubbed for now

| Part | Linux host today | Android host | Next step |
|---|---|---|---|
| Window and presents | none: presents are held for their period and dropped (`linux/host/linux_stub.c`) | `ANativeWindow`, `vka_present.c` | Wayland / gamescope surface or `VK_KHR_display` |
| GPU (NVN → Vulkan) | none: every submission completes at once, nothing is drawn | `dm/gfx/vk_android` | port `vk_android` (dlopen'd Vulkan: Turnip has `VK_EXT_map_memory_placed`), dropping KGSL and adrenotools |
| Audio output | SDL3 stream per output (PipeWire on ArmadaOS), silent sink when the device is lost or `DM_AUDIO=0` (`hle_audio.c`) | AAudio | done |
| AAC, H.264 | FFmpeg's libavcodec, opened at run time (`dm/host/linux/av_ffmpeg.c`); `DM_AVC_DECODER=h264_v4l2m2m` tries the Iris hardware decoder | AMediaCodec | done |
| Input | SDL3 gamepads, keyboard, controller gyroscope and rumble, through the Android launcher's input path (`dm/host/linux/input_sdl.c`) | Android key events | touchscreens |
| Local wireless (co-op) | off (`NX_COOP_VENDOR=0`) | vendored module | build the module in |
