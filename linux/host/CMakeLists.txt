# nxhost for glibc Linux arm64 (ArmadaOS on the AYN Thor, other ARM Linux handhelds and boards): the Horizon host (dm/host) and the parts of dm/gfx that are not Metal,
# as an executable. The NVN → Vulkan replay draws into an SDL3 window, sound and gamepads go through SDL3, AAC / H.264 through FFmpeg; linux/README.md says what runs and what is stubbed.
# Configure with an aarch64 glibc compiler (native on the device, or a cross compiler) and a game profile, or the generic host (as android/host/CMakeLists.txt):
#   cmake -S linux/host -B <build> -G Ninja -DNX_GENERIC_HOST=ON                       (on the device)
#   cmake -S linux/host -B <build> -G Ninja -DCMAKE_TOOLCHAIN_FILE=linux/host/aarch64-linux-gnu.cmake -DNX_GENERIC_HOST=ON   (cross)
#   cmake --build <build>
# It must stay an executable with plat_linux.c linked first: the guest thread slot is the executable's first thread-local word (dm/host/plat/plat_linux.c, "Guest thread slots")
cmake_minimum_required(VERSION 3.22)
project(nxhost_linux C CXX ASM)

if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux" OR NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(aarch64|arm64)$")
  message(FATAL_ERROR "the Linux host is built for aarch64 Linux only (native on the device, or -DCMAKE_TOOLCHAIN_FILE=linux/host/aarch64-linux-gnu.cmake)")
endif()
option(NX_GENERIC_HOST "One nxhost that loads any title's profile at run time, instead of one host per title (-DGAME=<title ID>)" OFF)
if(NOT NX_GENERIC_HOST AND NOT GAME)
  message(FATAL_ERROR "GAME is not set: -DGAME=<base game title ID> (the profiles are in dm/games) or -DNX_GENERIC_HOST=ON")
endif()
find_package(Python3 REQUIRED COMPONENTS Interpreter)
find_package(Threads REQUIRED)
# SDL3 for the window and event pump (front_linux.c), audio output and gamepads (dm/host/linux/input_sdl.c, hle_audio.c); FFmpeg's headers for AAC and H.264 (dm/host/linux/av_ffmpeg.c opens libavcodec at run time, so the
# device needs it only to play those tracks). Either one OFF, or not found, leaves that part as the headless host has it (silent sink, no input / movies skip those tracks)
option(NXHOST_SDL "SDL3: the window, audio output and gamepads" ON)
option(NXHOST_FFMPEG "AAC and H.264 through FFmpeg's libavcodec, loaded at run time" ON)
if(NXHOST_SDL)
  find_package(SDL3 CONFIG QUIET)
  if(NOT TARGET SDL3::SDL3)   # no CMake package (a cross sysroot): the header and the library
    find_path(SDL3_INCLUDE SDL3/SDL.h)
    find_library(SDL3_LIB SDL3)
    if(SDL3_INCLUDE AND SDL3_LIB)
      add_library(SDL3::SDL3 UNKNOWN IMPORTED)
      set_target_properties(SDL3::SDL3 PROPERTIES IMPORTED_LOCATION ${SDL3_LIB} INTERFACE_INCLUDE_DIRECTORIES ${SDL3_INCLUDE})
    endif()
  endif()
  if(NOT TARGET SDL3::SDL3)
    message(WARNING "SDL3 not found (Fedora: SDL3-devel): no window (presents are dropped), audio output or gamepads (NXHOST_SDL=OFF)")
    set(NXHOST_SDL OFF)
  endif()
endif()
if(NXHOST_FFMPEG)
  find_path(FFMPEG_INCLUDE libavcodec/avcodec.h PATH_SUFFIXES ffmpeg)
  if(NOT FFMPEG_INCLUDE)
    message(WARNING "FFmpeg headers not found (Fedora: ffmpeg-free-devel or libavcodec-free-devel): building without AAC or H.264 (NXHOST_FFMPEG=OFF)")
    set(NXHOST_FFMPEG OFF)
  endif()
endif()
message(STATUS "nxhost: SDL3 window, audio and gamepads ${NXHOST_SDL}, FFmpeg AAC and H.264 ${NXHOST_FFMPEG}")

get_filename_component(ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../.." ABSOLUTE)
set(HOST ${ROOT}/dm/host)
set(GFX ${ROOT}/dm/gfx)
set(TP ${ROOT}/dm/third_party)
set(GEN ${CMAKE_CURRENT_BINARY_DIR}/gen)
set(ANDROID_HOST ${ROOT}/android/host)

# Mach-O assembly → ELF assembly, as the Android host does it (android/host/macho_asm_to_elf.py)
set(ASM_IN ${HOST}/entry.S ${GFX}/nvn/nvn_entry.S ${GFX}/nvn/nvn_thunks.S)
set(ASM_OUT)
foreach(s ${ASM_IN})
  get_filename_component(n ${s} NAME_WE)
  set(o ${GEN}/asm/${n}.S)
  add_custom_command(OUTPUT ${o}
    COMMAND ${Python3_EXECUTABLE} ${ANDROID_HOST}/macho_asm_to_elf.py ${s} ${o}
    DEPENDS ${s} ${ANDROID_HOST}/macho_asm_to_elf.py)
  list(APPEND ASM_OUT ${o})
endforeach()

# plat_linux.c first: its thread-local is the guest thread slot and must be the first in the executable's TLS block
set(HOST_C ${HOST}/plat/plat_linux.c)
file(GLOB HOST_ALL_C CONFIGURE_DEPENDS ${HOST}/*.c)
list(REMOVE_ITEM HOST_ALL_C ${HOST}/hle_movie_avc.c)   # VideoToolbox: linux/host/linux_stub.c answers its entry points
list(APPEND HOST_C ${HOST_ALL_C} ${HOST}/plat/front_linux.c ${CMAKE_CURRENT_SOURCE_DIR}/linux_stub.c)
if(NXHOST_SDL)   # input_android.c is the Android launcher's input path, which input_sdl.c drives (its phone-sensor and AMediaCodec parts are Android only)
  list(APPEND HOST_C ${HOST}/linux/input_sdl.c ${HOST}/android/input_android.c ${HOST}/android/input_map.c)
endif()
if(NXHOST_FFMPEG)
  list(APPEND HOST_C ${HOST}/linux/av_ffmpeg.c)
endif()
# The local wireless module stays out for now (NX_COOP_VENDOR=0: every hook keeps its offline answer)
set(NX_COOP_VENDOR 0)
# The Peanuts parts the Android host links that are not Android-only (the GPU clock floor is KGSL on Android and compiles to nothing here)
foreach(f peanuts peanuts_nup peanuts_services peanuts_graph peanuts_frametime peanuts_audiosync peanuts_audiovoice peanuts_gpufloor peanuts_page_linux)
  list(APPEND HOST_C ${ROOT}/dm/peanuts/${f}.c)
endforeach()
# The RomFS read straight from the player's dumps (DM_ROMFS=nsp:...), as the Android host
set(NSP_C ${ROOT}/dm/peanuts/peanuts_nsp.c ${ROOT}/dm/peanuts/import/nx_nca.c ${ROOT}/dm/peanuts/import/nx_crypto.c ${ROOT}/dm/peanuts/import/nx_lz4.c)
set_source_files_properties(${NSP_C} PROPERTIES COMPILE_OPTIONS -O2)
list(APPEND HOST_C ${NSP_C})
add_subdirectory(${ROOT}/dm/peanuts/rt ${CMAKE_CURRENT_BINARY_DIR}/peanuts_rt)   # the companion runtime (C++)
# dm/gfx without Metal: the NVN front, nn::vi, nvdrv, the CPU texture code, and the NVN → Vulkan replay (dm/gfx/vk_android: libvulkan is opened at run time, the window comes
# from the front end through vk_android.h's nxhost_window). android_stub.c answers for the rest. -DNX_VULKAN=OFF keeps the headless GPU of linux_stub.c instead
option(NX_VULKAN "The NVN → Vulkan replay (dm/gfx/vk_android); OFF: a null GPU that draws nothing" ON)
file(GLOB GFX_C CONFIGURE_DEPENDS ${GFX}/*.c ${GFX}/nvn/*.c ${GFX}/tex/*.c)
if(NX_VULKAN)
  file(GLOB VKA_C CONFIGURE_DEPENDS ${GFX}/vk_android/*.c)
  list(REMOVE_ITEM VKA_C ${GFX}/vk_android/vka_gl.c)   # EGL / GL ES over AHardwareBuffers (Android): hle_nvn.c's weak nvn_gl_* answer instead
  set_source_files_properties(${VKA_C} PROPERTIES COMPILE_OPTIONS -O2)   # the replay's draw path runs per draw, as on Android
  list(APPEND GFX_C ${VKA_C})   # Lossless Scaling frame generation (vk_android/lsfg, GPL) stays out for now: vka_framegen.c reports "not in this build"
endif()
# The companion's second-screen window (dm/peanuts/peanuts_page_wayland.c): a plain Wayland client (libwayland-client, xdg-shell, wl_shm) on a display of its own,
# ArmadaOS's bottom-screen gamescope. Needs wayland-devel and wayland-protocols-devel (Debian / Ubuntu: libwayland-dev, wayland-protocols); OFF or not found: the page
# can still be saved as PNG (PN_COMPANION_DUMP)
option(NXHOST_COMPANION_WINDOW "The companion's Wayland window on the second screen" ON)
if(NXHOST_COMPANION_WINDOW)
  find_program(WAYLAND_SCANNER wayland-scanner)
  find_path(WAYLAND_CLIENT_INCLUDE wayland-client.h)
  find_library(WAYLAND_CLIENT_LIB wayland-client)
  find_file(XDG_SHELL_XML xdg-shell.xml PATHS /usr/share/wayland-protocols/stable/xdg-shell /usr/local/share/wayland-protocols/stable/xdg-shell NO_CMAKE_FIND_ROOT_PATH)
  if(WAYLAND_SCANNER AND WAYLAND_CLIENT_INCLUDE AND WAYLAND_CLIENT_LIB AND XDG_SHELL_XML)
    set(XDG_GEN ${GEN}/wayland)
    file(MAKE_DIRECTORY ${XDG_GEN})
    add_custom_command(OUTPUT ${XDG_GEN}/xdg-shell-client-protocol.h ${XDG_GEN}/xdg-shell-protocol.c
      COMMAND ${WAYLAND_SCANNER} client-header ${XDG_SHELL_XML} ${XDG_GEN}/xdg-shell-client-protocol.h
      COMMAND ${WAYLAND_SCANNER} private-code ${XDG_SHELL_XML} ${XDG_GEN}/xdg-shell-protocol.c
      DEPENDS ${XDG_SHELL_XML} COMMENT "xdg-shell client protocol")
    set(COMPANION_WINDOW_C ${ROOT}/dm/peanuts/peanuts_page_wayland.c ${XDG_GEN}/xdg-shell-protocol.c ${XDG_GEN}/xdg-shell-client-protocol.h)
    set_source_files_properties(${ROOT}/dm/peanuts/peanuts_page_wayland.c PROPERTIES INCLUDE_DIRECTORIES "${XDG_GEN};${WAYLAND_CLIENT_INCLUDE}")
    list(APPEND HOST_C ${COMPANION_WINDOW_C})
  else()
    message(WARNING "wayland-client, wayland-scanner or xdg-shell.xml not found (dnf install wayland-devel wayland-protocols-devel): no companion window")
    set(NXHOST_COMPANION_WINDOW OFF)
  endif()
endif()

# libvpx, zstd's decompressor and dav1d, as the Android host builds them
file(GLOB_RECURSE VPX_C CONFIGURE_DEPENDS ${TP}/libvpx/*.c)
add_library(vpx STATIC ${VPX_C})
target_include_directories(vpx PRIVATE ${TP}/libvpx ${TP}/libvpx/config)
target_compile_options(vpx PRIVATE -O2 -w)
add_library(zstddec STATIC ${TP}/zstd/zstddeclib.c)
target_compile_options(zstddec PRIVATE -O2 -w -fvisibility=hidden)
file(GLOB DAV1D_C CONFIGURE_DEPENDS ${TP}/dav1d/src/*.c ${TP}/dav1d/config/tmpl/*.c)
list(FILTER DAV1D_C EXCLUDE REGEX "_tmpl\\.c$")
list(APPEND DAV1D_C ${TP}/dav1d/src/arm/cpu.c)
file(GLOB DAV1D_S CONFIGURE_DEPENDS ${TP}/dav1d/src/arm/64/*.S)
list(FILTER DAV1D_S EXCLUDE REGEX "(_tmpl|/util)\\.S$")
add_library(dav1d STATIC ${DAV1D_C} ${DAV1D_S})
target_include_directories(dav1d PRIVATE ${ANDROID_HOST}/dav1d_config ${TP}/dav1d ${TP}/dav1d/include ${TP}/dav1d/config)
target_compile_options(dav1d PRIVATE -O2 -w -fvisibility=hidden)
target_compile_definitions(dav1d PRIVATE _GNU_SOURCE)

function(nxhost_linux_common tgt)
  target_link_libraries(${tgt} PRIVATE peanuts_rt)
  set_target_properties(${tgt} PROPERTIES LINKER_LANGUAGE CXX)   # the companion runtime needs the C++ library
  target_include_directories(${tgt} PRIVATE ${GFX}/nvn/include ${TP}/vulkan-headers/include ${TP}/libvpx ${TP}/libvpx/config ${TP}/dav1d/include ${TP}/stb_vorbis ${HOST})
  target_compile_definitions(${tgt} PRIVATE _GNU_SOURCE DM_NUP_ZSTD DM_NSP_DIRECT NX_COOP_VENDOR=${NX_COOP_VENDOR})
  # As the Android host (-O1 -g -Wall -Wno-unused-function -Wno-format); hidden visibility, so the assembly's adrp references bind inside the executable
  target_compile_options(${tgt} PRIVATE -O1 -g -Wall -Wno-unused-function -Wno-format -fvisibility=hidden)
  # -rdynamic: crash.c and the thread dumps name host functions through dladdr, which sees only exported symbols in an executable
  target_link_options(${tgt} PRIVATE -rdynamic)
  target_link_libraries(${tgt} PRIVATE vpx dav1d zstddec Threads::Threads m dl z)
  target_compile_definitions(${tgt} PRIVATE NX_VULKAN=$<BOOL:${NX_VULKAN}> NXHOST_SDL=$<BOOL:${NXHOST_SDL}> NXHOST_FFMPEG=$<BOOL:${NXHOST_FFMPEG}>)
  if(NXHOST_SDL)
    target_link_libraries(${tgt} PRIVATE SDL3::SDL3)
  endif()
  if(NXHOST_COMPANION_WINDOW)
    target_link_libraries(${tgt} PRIVATE ${WAYLAND_CLIENT_LIB})
  endif()
  if(NXHOST_FFMPEG)
    target_include_directories(${tgt} PRIVATE ${FFMPEG_INCLUDE})
  endif()
endfunction()

if(NX_GENERIC_HOST)
  set(PROFILE_DIR ${ROOT}/dm/peanuts/profile)
  set(GEN_INC ${GEN}/generic)
  configure_file(${PROFILE_DIR}/game_profile_generic.h ${GEN_INC}/game_profile.h COPYONLY)
  configure_file(${PROFILE_DIR}/vk_prewarm_seed_generic.h ${GEN_INC}/vk_prewarm_seed.h COPYONLY)
  set(SCHEMA_H ${GEN}/schema_stamp.h)
  add_custom_command(OUTPUT ${SCHEMA_H}
    COMMAND ${Python3_EXECUTABLE} ${PROFILE_DIR}/gen_runtime_profile.py schema-stamp ${SCHEMA_H}
    DEPENDS ${PROFILE_DIR}/gen_runtime_profile.py ${ROOT}/dm/games/game.py
    COMMENT "generic host schema stamp")
  add_executable(nxhost ${HOST_C} ${GFX_C} ${ASM_OUT} ${PROFILE_DIR}/profile_rt.c ${SCHEMA_H})
  target_include_directories(nxhost PRIVATE ${GEN_INC} ${GEN} ${PROFILE_DIR})
else()
  set(GAME_H ${GEN}/${GAME}/game_profile.h)
  add_custom_command(OUTPUT ${GAME_H}
    COMMAND ${Python3_EXECUTABLE} ${ROOT}/dm/games/game.py header ${GAME} ${GAME_H}
    DEPENDS ${ROOT}/dm/games/${GAME}/game.tsv ${ROOT}/dm/games/game.py
    COMMENT "game profile ${GAME}")
  set(SEED_H ${GEN}/${GAME}/vk_prewarm_seed.h)
  add_custom_target(nxhost_seed COMMAND ${Python3_EXECUTABLE} ${ROOT}/dm/games/game.py seed ${GAME} ${SEED_H} BYPRODUCTS ${SEED_H} COMMENT "prewarm seed ${GAME}")
  add_executable(nxhost ${HOST_C} ${GFX_C} ${ASM_OUT} ${GAME_H} ${SEED_H})
  add_dependencies(nxhost nxhost_seed)
  target_include_directories(nxhost PRIVATE ${GEN}/${GAME})
endif()
nxhost_linux_common(nxhost)
# A link that moved the guest thread slot fails here, not at the first start
add_custom_command(TARGET nxhost POST_BUILD COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/check_tls.py $<TARGET_FILE:nxhost> VERBATIM)

# nxhost_plat_test: the platform layer's own checks (linux/host/tests/t_plat_linux.c), no game needed. plat_linux.c first, as in nxhost. It links a library with
# initial-exec TLS at start-up and dlopens one with 64-aligned TLS; nxhost_plat_test_bad links another thread-local first, which the run-time check must catch.
# nxhost_plat_check builds and runs them all (under qemu-aarch64 when cross-compiling: -DNX_TEST_RUNNER="qemu-aarch64;-L;/usr/aarch64-linux-gnu")
get_target_property(NXHOST_INC nxhost INCLUDE_DIRECTORIES)
add_library(t_plat_linux_lib SHARED EXCLUDE_FROM_ALL ${CMAKE_CURRENT_SOURCE_DIR}/tests/t_plat_linux_lib.c)
add_library(t_plat_linux_dl MODULE EXCLUDE_FROM_ALL ${CMAKE_CURRENT_SOURCE_DIR}/tests/t_plat_linux_lib.c)
target_compile_definitions(t_plat_linux_dl PRIVATE DL_TP)
set_target_properties(t_plat_linux_dl PROPERTIES PREFIX "lib")
foreach(t nxhost_plat_test nxhost_plat_test_bad)
  if(t STREQUAL "nxhost_plat_test_bad")
    add_executable(${t} EXCLUDE_FROM_ALL ${CMAKE_CURRENT_SOURCE_DIR}/tests/t_plat_linux_first.c ${HOST}/plat/plat_linux.c ${CMAKE_CURRENT_SOURCE_DIR}/tests/t_plat_linux.c)
  else()
    add_executable(${t} EXCLUDE_FROM_ALL ${HOST}/plat/plat_linux.c ${CMAKE_CURRENT_SOURCE_DIR}/tests/t_plat_linux.c)
  endif()
  target_include_directories(${t} PRIVATE ${NXHOST_INC})
  target_compile_definitions(${t} PRIVATE _GNU_SOURCE)
  target_compile_options(${t} PRIVATE -O1 -g -Wall -Wno-format)
  target_link_libraries(${t} PRIVATE t_plat_linux_lib Threads::Threads dl)
endforeach()
add_dependencies(nxhost_plat_test t_plat_linux_dl)
set(NX_TEST_RUNNER "" CACHE STRING "What runs the tests' aarch64 executables (empty on the device; qemu-aarch64;-L;<sysroot> when cross-compiling)")
add_custom_target(nxhost_plat_check
  COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/check_tls.py $<TARGET_FILE:nxhost_plat_test>
  COMMAND ${CMAKE_COMMAND} -E env LD_LIBRARY_PATH=$<TARGET_FILE_DIR:t_plat_linux_lib> ${NX_TEST_RUNNER} $<TARGET_FILE:nxhost_plat_test> $<TARGET_FILE:t_plat_linux_dl>
  COMMAND ${CMAKE_COMMAND} -E env LD_LIBRARY_PATH=$<TARGET_FILE_DIR:t_plat_linux_lib> ${NX_TEST_RUNNER} $<TARGET_FILE:nxhost_plat_test_bad> --expect-misplaced
  DEPENDS nxhost_plat_test nxhost_plat_test_bad t_plat_linux_dl
  COMMAND_EXPAND_LISTS VERBATIM)

# nxhost_page_check: the headless companion page (dm/peanuts/peanuts_page_linux.c) against a fake runtime; stb's PNG writer comes from peanuts_rt
add_executable(nxhost_page_test EXCLUDE_FROM_ALL ${ROOT}/dm/peanuts/peanuts_page_linux.c ${CMAKE_CURRENT_SOURCE_DIR}/tests/t_page_linux.c)
target_include_directories(nxhost_page_test PRIVATE ${ROOT}/dm/peanuts)
target_link_libraries(nxhost_page_test PRIVATE peanuts_rt)
add_custom_target(nxhost_page_check COMMAND ${NX_TEST_RUNNER} $<TARGET_FILE:nxhost_page_test> DEPENDS nxhost_page_test)
# nxhost_av_test: dm/host/linux/av_ffmpeg.c against files the device's own ffmpeg makes (linux/host/tests/t_av_ffmpeg.c has the commands)
if(NXHOST_FFMPEG)
  add_executable(nxhost_av_test EXCLUDE_FROM_ALL ${CMAKE_CURRENT_SOURCE_DIR}/tests/t_av_ffmpeg.c ${HOST}/linux/av_ffmpeg.c)
  target_include_directories(nxhost_av_test PRIVATE ${NXHOST_INC} ${FFMPEG_INCLUDE})
  add_dependencies(nxhost_av_test nxhost)   # the generated profile headers dm.h includes
  target_compile_definitions(nxhost_av_test PRIVATE _GNU_SOURCE)
  target_compile_options(nxhost_av_test PRIVATE -O1 -g -Wall -Wno-format -Wno-misleading-indentation)
  target_link_libraries(nxhost_av_test PRIVATE Threads::Threads dl m)
endif()
# nxhost_input_test: what SDL3 shows of the device's controllers, set up as input_sdl.c does (linux/host/tests/t_input_sdl.c)
if(NXHOST_SDL)
  add_executable(nxhost_input_test EXCLUDE_FROM_ALL ${CMAKE_CURRENT_SOURCE_DIR}/tests/t_input_sdl.c)
  target_link_libraries(nxhost_input_test PRIVATE SDL3::SDL3)
endif()
