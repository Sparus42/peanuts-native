// Front end on glibc Linux (front.h). The guest runs on a thread of its own with an 8 MB stack, as the Android launcher's (so plat_thread_stack reports a real pthread stack,
// not the main thread's RLIMIT_STACK range). With SDL3 (NXHOST_SDL) the main thread owns SDL video: it opens one fullscreen window (Game Mode's gamescope, Plasma, or any
// Wayland / X11 desktop), hands it to the NVN → Vulkan replay as vk_android.h's nxhost_window, and pumps SDL events until the guest ends or the window is closed. Without SDL,
// or when video does not start (DM_HEADLESS=1, no display), the host runs without a window and presents are dropped. No progress screen, input box or pickers yet.
// linux/README.md lists what the Linux host has and what it stubs.
#include "../dm.h"
#include "../front.h"
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <unistd.h>
#if NXHOST_SDL
#define VK_NO_PROTOTYPES 1
#include <vulkan/vulkan_core.h>
#include <SDL3/SDL.h>
#include <SDL3/SDL_vulkan.h>
#include "../linux/sdl_hooks.h"
#if NX_VULKAN
#include "../../gfx/vk_android/vk_android.h"
#endif
__attribute__((weak)) void front_linux_input_start(void) {}
__attribute__((weak)) void front_linux_on_sdl_event(const SDL_Event *e) { (void)e; }
#endif

static _Atomic int g_guest_done;
static _Atomic int g_screen_hz;
// The guest's main thread gets the alternate signal stack every game thread gets (crash.c crash_thread_init, from hle_thread.c thr_entry): glibc gives a thread none
// (Bionic gives every thread one), and the rewritten guest code parks registers below sp, where a signal frame on the thread's own stack lands. Without it, each pause
// signal of a stop of all threads (dm_guest_stop_all: a companion's write) that met the main thread in such a sequence overwrote the parked registers: Super Mario Odyssey
// faulted in its main thread at random (null reads, a write into its code) while the companion hid its HUD, and within seconds when the stops came every frame
static void *guest_thread(void *p) {
    void crash_thread_init(void); crash_thread_init();
    ((void (*)(void))p)(); atomic_store(&g_guest_done, 1); return NULL;
}

#if NXHOST_SDL
static SDL_Window *g_sdl_win;
static _Atomic int g_pix_w, g_pix_h;   // the drawable size, kept by the main thread for the present thread (vka_present.c reads it at every swapchain check)
static void win_size_note(void) { int w = 0, h = 0; if (SDL_GetWindowSizeInPixels(g_sdl_win, &w, &h)) { atomic_store(&g_pix_w, w); atomic_store(&g_pix_h, h); } }
#if NX_VULKAN
static int nxw_surface(nxhost_window *w, void *instance, uint64_t *surface) {
    (void)w; VkSurfaceKHR s = VK_NULL_HANDLE;
    if (!SDL_Vulkan_CreateSurface(g_sdl_win, (VkInstance)instance, NULL, &s)) { LOG("[RED] front end: SDL_Vulkan_CreateSurface: %s", SDL_GetError()); return -1; }
    *surface = (uint64_t)s; return 0;
}
static void nxw_size(nxhost_window *w, int *width, int *height) { (void)w; *width = atomic_load(&g_pix_w); *height = atomic_load(&g_pix_h); }
static nxhost_window g_nxw = {.surface = nxw_surface, .size = nxw_size};
#endif

// SDL video and the window, on the main thread. 0: no window (the host goes on headless)
static int video_start(void) {
    const char *hl = getenv("DM_HEADLESS");
    if (hl && atoi(hl)) { LOG("front end: DM_HEADLESS=1: no window"); return 0; }
    if (!SDL_Init(SDL_INIT_VIDEO)) { LOG("[RED] front end: SDL video: %s: no window, presents are dropped", SDL_GetError()); return 0; }
    // DM_WINDOW_SIZE=<w>x<h>: a window of that size instead of fullscreen (a desktop session)
    int ww = 1280, wh = 720, full = 1; const char *ws = getenv("DM_WINDOW_SIZE");
    if (ws && sscanf(ws, "%dx%d", &ww, &wh) == 2 && ww > 0 && wh > 0) full = 0;
    SDL_WindowFlags fl = SDL_WINDOW_VULKAN | SDL_WINDOW_HIGH_PIXEL_DENSITY | (full ? SDL_WINDOW_FULLSCREEN : SDL_WINDOW_RESIZABLE);
    g_sdl_win = SDL_CreateWindow("Peanuts", ww, wh, fl);
    if (!g_sdl_win) { LOG("[RED] front end: SDL_CreateWindow: %s: no window, presents are dropped", SDL_GetError()); return 0; }
    if (full) SDL_HideCursor();
    win_size_note();
    const SDL_DisplayMode *dm = SDL_GetCurrentDisplayMode(SDL_GetDisplayForWindow(g_sdl_win));
    if (dm && dm->refresh_rate > 0) atomic_store(&g_screen_hz, (int)(dm->refresh_rate + 0.5f));
    LOG("front end: SDL %d.%d.%d, video driver %s, window %dx%d pixels%s, display %d Hz", SDL_VERSIONNUM_MAJOR(SDL_GetVersion()), SDL_VERSIONNUM_MINOR(SDL_GetVersion()),
        SDL_VERSIONNUM_MICRO(SDL_GetVersion()), SDL_GetCurrentVideoDriver(), atomic_load(&g_pix_w), atomic_load(&g_pix_h), full ? " (fullscreen)" : "", atomic_load(&g_screen_hz));
#if NX_VULKAN
    nxhost_set_window(&g_nxw);
#endif
    return 1;
}
#endif

void front_run(void (*guest)(void)) {
#if NXHOST_SDL
    int win = video_start();
    if (!win) SDL_Init(SDL_INIT_EVENTS);   // the pump still runs: gamepads over SSH
    front_linux_input_start();
#else
    LOG("front end: Linux host without SDL: no window, presents are dropped");
#endif
    pthread_attr_t a; pthread_attr_init(&a); pthread_attr_setstacksize(&a, 8 << 20);
    pthread_t t; if (pthread_create(&t, &a, guest_thread, (void *)guest)) die("front end: cannot start the guest thread");
    pthread_attr_destroy(&a);
    // SIGALRM (DM_WATCH's dump) goes to another thread: crash.c's stack scan of this one, woken inside the event wait, faulted
    { sigset_t al; sigemptyset(&al); sigaddset(&al, SIGALRM); pthread_sigmask(SIG_BLOCK, &al, NULL); }
#if NXHOST_SDL
    while (!atomic_load(&g_guest_done)) {
        SDL_Event e;
        if (!SDL_WaitEventTimeout(&e, 100)) continue;
        do {
            if (e.type == SDL_EVENT_WINDOW_PIXEL_SIZE_CHANGED && g_sdl_win) win_size_note();
            front_linux_on_sdl_event(&e);
            if (e.type == SDL_EVENT_QUIT || e.type == SDL_EVENT_WINDOW_CLOSE_REQUESTED) {
                LOG("front end: the window was closed: exiting");
#if NX_VULKAN
                if (win) nxhost_set_window(NULL);   // the swapchain goes before the window
#endif
                _exit(0);
            }
        } while (SDL_PollEvent(&e));
    }
#endif
    pthread_join(t, NULL);
}
// nxhost --vk-selftest [frames] (main.c): the replay's own check (vka_selftest.c: placed memory, a clear, a draw, a dispatch, readbacks) presented in the window for frames
// frames, then the exit status. Needs no pack
static int g_st_frames, g_st_result = 1;
#if NX_VULKAN
static void st_guest(void) { g_st_result = nxhost_vk_selftest(NULL, g_st_frames); }
#endif
int front_linux_vk_selftest(int frames) {
#if NX_VULKAN
    g_st_frames = frames > 0 ? frames : 600;
    front_run(st_guest);
    LOG("vk selftest: %s", g_st_result ? "FAILED" : "passed");
    return g_st_result;
#else
    (void)frames; (void)g_st_frames; LOG("vk selftest: this nxhost was built without the Vulkan replay (-DNX_VULKAN=OFF)"); return g_st_result;
#endif
}
void *front_metal_layer(void) { return NULL; }
int front_screen_max_fps(void) { return atomic_load(&g_screen_hz); }   // 0: not known
int front_screen_variable_refresh(void) { return 0; }
void front_screen_match(int fps) { (void)fps; }
void front_progress(const char *title, long done, long total) { (void)done; (void)total; if (title) { static _Atomic int once; if (!atomic_exchange(&once, 1)) LOG("[RED] front end: no progress screen on Linux yet (%s)", title); } }
// No window: -1 is the no-window answer front.h defines (the caller cancels). The user picker and the controller applet keep the host's weak defaults (-2: the host takes
// the preselected user and the controllers already connected)
int front_text_input(const char *title, const char *sub, const char *guide, const char *initial, int max_chars, char *out, int out_cap) {
    (void)title; (void)sub; (void)guide; (void)initial; (void)max_chars; (void)out; (void)out_cap; return -1;
}
