// What the Linux host's front end (dm/host/plat/front_linux.c, which owns SDL video, the window and the event pump on the main thread) calls in the rest of the host.
// Each has a weak no-op default in front_linux.c; the audio / input code (dm/host/linux) defines the real ones.
#pragma once
#include <SDL3/SDL_events.h>

// Main thread, right after SDL_Init(SDL_INIT_VIDEO) (or after video failed and the host went on without a window), before the pump: start the gamepad subsystem and the like
void front_linux_input_start(void);
// Main thread, every event the pump takes (the window's quit and size events too, after the front end handled them)
void front_linux_on_sdl_event(const SDL_Event *e);
