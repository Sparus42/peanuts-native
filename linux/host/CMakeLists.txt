# nxhost for glibc Linux arm64 (ArmadaOS on the AYN Thor, other ARM Linux handhelds and boards): the Horizon host (dm/host) and the parts of dm/gfx that are not Metal,
# as an executable. Headless for now: no window, no Vulkan replay, no audio device, no hardware AAC / H.264; linux/README.md says what runs and what is stubbed.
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
# The local wireless module stays out for now (NX_COOP_VENDOR=0: every hook keeps its offline answer)
set(NX_COOP_VENDOR 0)
# The Peanuts parts the Android host links that are not Android-only (the GPU clock floor is KGSL on Android and compiles to nothing here)
foreach(f peanuts peanuts_nup peanuts_services peanuts_graph peanuts_frametime peanuts_audiosync peanuts_audiovoice peanuts_gpufloor)
  list(APPEND HOST_C ${ROOT}/dm/peanuts/${f}.c)
endforeach()
# The RomFS read straight from the player's dumps (DM_ROMFS=nsp:...), as the Android host
set(NSP_C ${ROOT}/dm/peanuts/peanuts_nsp.c ${ROOT}/dm/peanuts/import/nx_nca.c ${ROOT}/dm/peanuts/import/nx_crypto.c ${ROOT}/dm/peanuts/import/nx_lz4.c)
set_source_files_properties(${NSP_C} PROPERTIES COMPILE_OPTIONS -O2)
list(APPEND HOST_C ${NSP_C})
add_subdirectory(${ROOT}/dm/peanuts/rt ${CMAKE_CURRENT_BINARY_DIR}/peanuts_rt)   # the companion runtime (C++)
# dm/gfx without Metal and without the Vulkan replay (dm/gfx/vk_android is Android's window, AHardwareBuffer and driver loading for now): the NVN front, nn::vi, nvdrv, the CPU
# texture code. android_stub.c and linux_stub.c answer for the rest
file(GLOB GFX_C CONFIGURE_DEPENDS ${GFX}/*.c ${GFX}/nvn/*.c ${GFX}/tex/*.c)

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

# nxhost_plat_test: the platform layer's own checks (linux/host/tests/t_plat_linux.c), no game needed. plat_linux.c first, as in nxhost
add_executable(nxhost_plat_test EXCLUDE_FROM_ALL ${HOST}/plat/plat_linux.c ${CMAKE_CURRENT_SOURCE_DIR}/tests/t_plat_linux.c)
get_target_property(NXHOST_INC nxhost INCLUDE_DIRECTORIES)
target_include_directories(nxhost_plat_test PRIVATE ${NXHOST_INC})
target_compile_definitions(nxhost_plat_test PRIVATE _GNU_SOURCE)
target_compile_options(nxhost_plat_test PRIVATE -O1 -g -Wall -Wno-format)
target_link_libraries(nxhost_plat_test PRIVATE Threads::Threads dl)
