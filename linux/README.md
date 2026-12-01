# Linux host (glibc arm64)

`nxhost` for ARM Linux with glibc, aimed at ArmadaOS on the AYN Thor (Fedora based, glibc 2.43, Turnip on the Adreno 740), so a pack runs without going through an Android container. It runs the same packs as the Android host: modules rewritten with `dm/tools/patch_nso.py --target android`.

**Status: graphics bring-up.** The NVN → Vulkan replay (`dm/gfx/vk_android`) draws into an SDL3 window; sound and gamepads go through SDL3, AAC and H.264 through FFmpeg.

To install and play, see [INSTALL-ARMADA.md](INSTALL-ARMADA.md). Games are prepared, kept in Steam and started by the manager in [launcher/README.md](launcher/README.md).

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

## Graphics

The replay is the Android one, built for glibc (`-DNX_VULKAN=OFF` keeps the old null GPU). It needs SDL3 (`SDL3-devel` to build; ArmadaOS ships the library) and the system Vulkan loader (`libvulkan.so.1`).

- **Window.** `front_linux.c` opens one fullscreen SDL3 window on the main thread and pumps its events there; the replay makes its surface through the callbacks in `vk_android.h` (`nxhost_window`). `DM_WINDOW_SIZE=<w>x<h>` opens a resizable window instead, `DM_HEADLESS=1` none (presents are dropped). SDL picks Wayland or X11 (`SDL_VIDEO_DRIVER` to choose).
- **No game needed:** `nxhost --vk-selftest [frames]` runs the replay's selftest (placed memory, a clear, a draw, a dispatch, readbacks) presented in the window, and exits 0 when it passed.
- **Screenshots** without looking at the screen: `DM_CTL=<file>`, then append `screenshot <path>.png` (and key presses such as `A`) to the file.
- **What Android has and Linux leaves out:** custom drivers through libadrenotools (`DM_VK_DRIVER`; set the loader's `VK_DRIVER_FILES` instead), the window frame rate (`ANativeWindow_setFrameRate`), the ADPF performance hint, and frame generation (`vk_android/lsfg`, not built yet). The KGSL clock floor is probed and finds nothing on Turnip over msm DRM.
- **Game Mode.** Gamescope shows only the window Steam has focused, so a window started over SSH stays behind Steam: start `nxhost` from a Steam shortcut (a non-Steam game) to see it. Over SSH, `WAYLAND_DISPLAY=gamescope-0` is the Thor's top screen and `gamescope-1` its bottom one.

On the Thor (Turnip, Adreno 740): the selftest passes on both screens (121 fps at 120 Hz on top, 60 on the bottom). Super Mario 3D World draws its game select screen, the 3D title scene and character select correctly at 1920x1080, at 60 fps (GPU 2-10 ms a frame, up to 19 ms at the title scene's p90).

## How it differs from the Android host

- **Guest thread slot.** Rewritten code loads its slot block from `[tpidr_el0 + 0x10]`, which is Bionic's `TLS_SLOT_APP`. On glibc arm64 that word is where the executable's static TLS block starts: the 16-byte TCB comes first, then the block, when its alignment is 16 or less. `plat_linux.c` defines the first thread-local of the executable (`g_tls_app`, in `.tdata`, in the first object linked), so the same packs work on both hosts. `linux/host/check_tls.py` fails the build if the link moved it, and `plat_slots_init` dies at start-up if it is moved anyway. [android/PORTING.md](../android/PORTING.md) has the details and the test results. Because of this, `nxhost` must be an executable, not a shared library.
- **Thread IDs of other threads.** These use `pthread_gettid_np` (glibc 2.42+), looked up at run time. Older glibc gives 0, and every current caller only asks about itself.
- **Stack range.** glibc already leaves out the guard page.
- **Device model.** This is read from the device tree, then from DMI.
- **Platform macros.** `PLAT_LINUX` is set for glibc arm64. `PLAT_LINUX_KERNEL` is set for both Linux kernels.

## Audio, input and movies

Built with SDL3 (`NXHOST_SDL`, default on; Fedora `SDL3-devel`) and FFmpeg's headers (`NXHOST_FFMPEG`, default on; `ffmpeg-devel` from RPM Fusion, whose libavcodec major must match the device's: 62 on ArmadaOS 44). Either one missing turns that part off at configure time.

- **Audio:** each AudioOut opens an SDL3 stream on the default playback device, 48 kHz PCM16, with a 5 ms period asked (`DM_DBG_AU_FRAMES=N` to change it). `DM_AUDIO=0` plays every output on the silent sink.
- **Controllers:** SDL3 gamepads go through `input_android.c`, so players, the join screen, `DM_PAD_MAP` and `DM_PAD_DEADZONE` work as on Android. Face buttons go by their printed letters (the Thor's A is the Switch's A); a pad without letters (PlayStation) goes by position, and `DM_PAD_BY_POSITION=1` maps every pad by position. On ArmadaOS the Thor's controls are InputPlumber's virtual Steam gamepad (28de:11ff), which SDL hides by default; the host allows it. Buttons and sticks come through Steam Input, so Steam's rebinding applies. Steam's virtual pad carries no motion, so the host reads the Thor's gyro itself from InputPlumber's Steam Deck–format device as the game's motion sensor. For a game where you bind the gyro in Steam instead (to a stick or the mouse), set `DM_DECK_IMU=0` so it does not apply twice. An external controller with sensors (DualSense, Switch Pro) gives motion through SDL. Rumble goes to `SDL_RumbleGamepad`.
- **Keyboard:** arrows, X / Z / S / A for A / B / X / Y, Q / W for L / R, 1 / 2 for ZL / ZR, Enter for Plus, Backspace for Minus. `DM_KEYBOARD=0` turns it off.
- **Touchscreen:** SDL's touches on the game window (gamescope hands the Thor's top screen to the focused game), and a held left mouse button as one touch (gamescope's touch-as-mouse modes, a desktop mouse). `DM_TOUCH=0` turns it off.
- **Software keyboard:** a game that asks for text gets Steam's on-screen keyboard (`steam://open/keyboard`); Enter or the pad's Start confirms, Escape or B cancels, Y opens the keyboard again. Confirming with nothing typed gives the game its initial text.
- **Steam's Game resolution:** a Switch game draws for its operation mode (docked 1920x1080, handheld 1280x720), not for its window, so a smaller window only shrank the finished picture. When the fullscreen window's screen is 720 pixels high or less, the host starts the game in handheld mode; at 540 or less it also scales render targets by 0.75 (`DM_RES_SCALE`). A `DM_OPMODE` or `DM_RES_SCALE` line of the game's wins; `DM_FOLLOW_SCREEN=0` turns this off.
- **Shader progress:** while the replay prepares pipelines before the game starts, the window shows "Preparing shaders" with a bar; Start or A plays at once (the rest is prepared at the next start). `DM_PREP_COVER=0` turns it off.
- **Movies:** AAC on FFmpeg's `aac`, H.264 on `h264` with 4 threads (`DM_AVC_DECODER`, `DM_AVC_THREADS`, `DM_AAC_DECODER` to change them). `nxhost_av_test` and `nxhost_input_test` check both on the device without a game (see the top of each file in `linux/host/tests`).

## Stubbed for now

| Part | Linux host today | Android host | Next step |
|---|---|---|---|
| Audio output | SDL3 stream per output (PipeWire on ArmadaOS), silent sink when the device is lost or `DM_AUDIO=0` (`hle_audio.c`) | AAudio | done |
| AAC, H.264 | FFmpeg's libavcodec, opened at run time (`dm/host/linux/av_ffmpeg.c`); `DM_AVC_DECODER=h264_v4l2m2m` tries the Iris hardware decoder | AMediaCodec | done |
| Input | SDL3 gamepads, keyboard, controller gyroscope and rumble, touchscreen, through the Android launcher's input path (`dm/host/linux/input_sdl.c`) | Android key events | done |
| Companion second screen | a Wayland window on ArmadaOS's bottom-screen gamescope, with touch; or PNG files ([companions/README.md](companions/README.md)) | `dev.peanuts.CompanionPresentation` | haptics, controller focus mode |
| Local wireless (co-op) | off (`NX_COOP_VENDOR=0`) | vendored module | build the module in |
