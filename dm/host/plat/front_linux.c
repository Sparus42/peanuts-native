// Front end on glibc Linux (front.h). The guest runs on a thread of its own with an 8 MB stack, as the Android launcher's (so plat_thread_stack reports a real pthread stack,
// not the main thread's RLIMIT_STACK range). With SDL3 (NXHOST_SDL) the main thread owns SDL video: it opens one fullscreen window (Game Mode's gamescope, Plasma, or any
// Wayland / X11 desktop), hands it to the NVN → Vulkan replay as vk_android.h's nxhost_window, and pumps SDL events until the guest ends or the window is closed. Without SDL,
// or when video does not start (DM_HEADLESS=1, no display), the host runs without a window and presents are dropped. The software keyboard is Steam's on-screen keyboard (front_text_input); no pickers yet.
// linux/README.md lists what the Linux host has and what it stubs.
#include "../dm.h"
#include "../front.h"
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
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
static int ti_event(const SDL_Event *e);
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

// The game draws at the size the screen it is given has (Steam's Game resolution in Game Mode: gamescope gives the game an X screen of that size and scales it
// to the panel). A Switch game draws for its operation mode, not for the window: docked 1920x1080, handheld 1280x720, so a screen of another size alone only scaled
// the same work at the end. The operation mode is the player's choice (DM_OPMODE: the launcher's Mode, handheld unless the player picks docked) and never follows
// the screen: docked turns off the touchscreen in games (hle_hid.c touch_read, and many games' own touch controls), so a larger screen must not make a game docked.
// Here, before the game starts, the screen sets the size instead: the game's render targets are scaled (DM_RES_SCALE, vka_resscale.inc) by the step nearest the
// screen's height over the mode's own (handheld at 1080p: x1.5; docked at 540p: x0.5). Without DM_OPMODE the mode is the profile's, which is not loaded yet, so
// nothing is scaled. A DM_RES_SCALE line of the player's keeps its scale; DM_FOLLOW_SCREEN=0 turns this off
static void follow_screen_size(int w, int h) {
    const char *f = getenv("DM_FOLLOW_SCREEN");
    if ((f && *f && !atoi(f)) || w <= 0 || h <= 0) return;
    int s = h < w ? h : w;   // the short side: a screen turned to portrait counts the same
    const char *om = getenv("DM_OPMODE"), *rs = getenv("DM_RES_SCALE");
    if (rs && *rs) { LOG("front end: screen %dx%d, DM_RES_SCALE=%s set: the scale is not changed", w, h, rs); return; }
    if (!om || !*om) { LOG("front end: screen %dx%d, no DM_OPMODE: the profile's operation mode, at its own size", w, h); return; }
    int mode_h = atoi(om) ? 1080 : 720;
    static const char *const names[] = {"0.5", "0.75", "1", "1.25", "1.5", "2"};
    static const int quarters[] = {2, 3, 4, 5, 6, 8};
    int best = 2;
    for (int i = 0; i < 6; i++) if (abs(quarters[i] * mode_h - 4 * s) < abs(quarters[best] * mode_h - 4 * s)) best = i;
    if (quarters[best] != 4) setenv("DM_RES_SCALE", names[best], 1);
    LOG("front end: screen %dx%d (Steam's Game resolution), %s mode (%dp): render targets x%s (DM_FOLLOW_SCREEN=0 keeps the game's own size)", w, h,
        atoi(om) ? "docked" : "handheld", mode_h, names[best]);
}

// SDL video and the window, on the main thread. 0: no window (the host goes on headless)
static int video_start(void) {
    const char *hl = getenv("DM_HEADLESS");
    if (hl && atoi(hl)) { LOG("front end: DM_HEADLESS=1: no window"); return 0; }
    SDL_SetHint(SDL_HINT_FRAMEBUFFER_ACCELERATION, "0");   // the shader progress cover (prep_cover) draws on the window in software: a GPU renderer there would fight the replay's swapchain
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
    if (full && dm) follow_screen_size((int)(dm->w * (dm->pixel_density > 0 ? dm->pixel_density : 1) + 0.5f), (int)(dm->h * (dm->pixel_density > 0 ? dm->pixel_density : 1) + 0.5f));
    LOG("front end: SDL %d.%d.%d, video driver %s, window %dx%d pixels%s, display %d Hz", SDL_VERSIONNUM_MAJOR(SDL_GetVersion()), SDL_VERSIONNUM_MINOR(SDL_GetVersion()),
        SDL_VERSIONNUM_MICRO(SDL_GetVersion()), SDL_GetCurrentVideoDriver(), atomic_load(&g_pix_w), atomic_load(&g_pix_h), full ? " (fullscreen)" : "", atomic_load(&g_screen_hz));
#if NX_VULKAN
    nxhost_set_window(&g_nxw);
#endif
    return 1;
}
#endif

#if NXHOST_SDL && NX_VULKAN
// The shader progress cover: while the replay prepares the game's pipelines before the game starts (vka_pso.c's startup prewarm and preparing step,
// nxhost_prewarm_progress: total << 32 | done; 0 when there is none or it ended), the main thread draws "Preparing shaders" with a bar on the window's own software
// framebuffer (the Android launcher's PrepareCover). Start or A skips the rest (nxhost_prewarm_skip: what is ready is kept, the rest is prepared at the next start).
// When it ends the framebuffer goes, before the game's first present. DM_PREP_COVER=0 turns it off
static int g_cover;   // 1 while it is drawn
static uint64_t g_cover_ms;
static void prep_cover_draw(int done, int total) {
    SDL_Surface *ws = SDL_GetWindowSurface(g_sdl_win);
    if (!ws) { static int once; if (!once++) LOG("[RED] front end: shader progress: no window surface (%s)", SDL_GetError()); return; }
    SDL_Renderer *r = SDL_CreateSoftwareRenderer(ws);
    if (!r) return;
    int w = ws->w, h = ws->h; float sc = h >= 1000 ? 4.f : h >= 700 ? 3.f : 2.f;   // SDL's debug font is 8x8 pixels
    SDL_SetRenderDrawColor(r, 18, 18, 22, 255); SDL_RenderClear(r);
    char line[96];
    const char *title = "Preparing shaders";
    SDL_SetRenderScale(r, sc, sc); SDL_SetRenderDrawColor(r, 235, 235, 240, 255);
    SDL_RenderDebugText(r, (w / sc - 8.f * (float)strlen(title)) / 2.f, h * 0.38f / sc, title);
    SDL_SetRenderScale(r, 1.f, 1.f);
    SDL_FRect back = {w * 0.2f, h * 0.48f, w * 0.6f, h * 0.035f}, fill = back;
    fill.w = total > 0 ? back.w * (float)done / (float)total : 0.f;
    SDL_SetRenderDrawColor(r, 60, 60, 70, 255); SDL_RenderFillRect(r, &back);
    SDL_SetRenderDrawColor(r, 222, 170, 70, 255); SDL_RenderFillRect(r, &fill);
    float s2 = sc > 2.f ? sc - 1.f : sc;
    snprintf(line, sizeof line, "%d of %d", done, total);
    SDL_SetRenderScale(r, s2, s2); SDL_SetRenderDrawColor(r, 200, 200, 210, 255);
    SDL_RenderDebugText(r, (w / s2 - 8.f * (float)strlen(line)) / 2.f, h * 0.56f / s2, line);
    const char *hint = "Only the first start, and after updates. Start: play now";
    SDL_SetRenderDrawColor(r, 140, 140, 150, 255);
    SDL_RenderDebugText(r, (w / s2 - 8.f * (float)strlen(hint)) / 2.f, h * 0.64f / s2, hint);
    SDL_RenderPresent(r); SDL_DestroyRenderer(r);
    SDL_UpdateWindowSurface(g_sdl_win);
}
// The main loop's tick (at most every 100 ms)
static void prep_cover_tick(void) {
    static int off = -1; if (off < 0) { const char *e = getenv("DM_PREP_COVER"); off = e && *e && !atoi(e); }
    if (off || !g_sdl_win) return;
    int64_t p = nxhost_prewarm_progress();
    if (p <= 0) {
        if (g_cover) { g_cover = 0; SDL_DestroyWindowSurface(g_sdl_win); LOG("front end: shader progress cover gone"); }
        return;
    }
    uint64_t now = SDL_GetTicks();
    if (g_cover && now - g_cover_ms < 250) return;
    if (!g_cover) LOG("front end: shader progress cover: %d pipelines to prepare before the game starts", (int)(p >> 32));
    g_cover = 1; g_cover_ms = now;
    prep_cover_draw((int)(uint32_t)p, (int)(p >> 32));
}
// A button on the cover: Start or A (by its letter) plays now. 1 when the cover took the event
static int prep_cover_event(const SDL_Event *e) {
    if (!g_cover) return 0;
    int go = 0;
    if (e->type == SDL_EVENT_GAMEPAD_BUTTON_DOWN) {
        SDL_Gamepad *gp = SDL_GetGamepadFromID(e->gbutton.which);
        go = e->gbutton.button == SDL_GAMEPAD_BUTTON_START || (gp && SDL_GetGamepadButtonLabel(gp, (SDL_GamepadButton)e->gbutton.button) == SDL_GAMEPAD_BUTTON_LABEL_A);
    } else if (e->type == SDL_EVENT_KEY_DOWN) go = e->key.key == SDLK_RETURN || e->key.key == SDLK_SPACE;
    if (go) { LOG("front end: shader progress: play now (the rest is prepared at the next start)"); nxhost_prewarm_skip(); }
    return go;
}
#else
static void prep_cover_tick(void) {}
#if NXHOST_SDL
static int prep_cover_event(const SDL_Event *e) { (void)e; return 0; }
#endif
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
        prep_cover_tick();
        if (!SDL_WaitEventTimeout(&e, 100)) continue;
        do {
            if (e.type == SDL_EVENT_WINDOW_PIXEL_SIZE_CHANGED && g_sdl_win) win_size_note();
            if (!ti_event(&e) && !prep_cover_event(&e)) front_linux_on_sdl_event(&e);   // the software keyboard's box takes text, keys and buttons while it is up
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
// The software keyboard (front.h): Steam's on-screen keyboard over the game. The main thread starts SDL text input on the window and opens Steam's keyboard
// (steam://open/keyboard, as SDL itself does on a Steam Deck); the text Steam types arrives as SDL text and key events, which go here instead of to the game while
// the box is up. Enter (Steam keyboard's Enter key) or the gamepad's Start confirms; Escape or the gamepad's B cancels; the gamepad's Y opens the keyboard again
// when it was closed. Nothing typed and confirmed gives the game its initial text. The guest thread waits. No window: -1 (the caller cancels). The user
// picker and the controller applet keep the host's weak defaults (-2: the host takes the preselected user and the controllers already connected)
#if NXHOST_SDL
static pthread_mutex_t g_ti_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_ti_cv = PTHREAD_COND_INITIALIZER;
static struct { int active, done, result, typed, max_chars, own_kbd; char buf[1024]; } g_ti;   // under g_ti_mu; the main thread fills buf
static int utf8_count(const char *s) { int n = 0; for (; *s; s++) n += ((unsigned char)*s & 0xC0) != 0x80; return n; }
static void ti_keyboard(int open) {   // main thread
    if (!g_sdl_win) return;
    if (open) {
        SDL_StartTextInput(g_sdl_win);
        if (!SDL_ScreenKeyboardShown(g_sdl_win)) {   // SDL opens Steam's keyboard itself only where it knows it is on a Steam Deck (SteamDeck=1)
            int w = atomic_load(&g_pix_w), h = atomic_load(&g_pix_h); char url[160];
            snprintf(url, sizeof url, "steam://open/keyboard?XPosition=0&YPosition=%d&Width=%d&Height=%d&Mode=0", h / 2, w, h / 2);
            g_ti.own_kbd = SDL_OpenURL(url);
            if (!g_ti.own_kbd) LOG("[RED] front end: text input: Steam's keyboard did not open (%s); a USB or Bluetooth keyboard types too", SDL_GetError());
        }
    } else {
        if (g_ti.own_kbd) { SDL_OpenURL("steam://close/keyboard"); g_ti.own_kbd = 0; }
        SDL_StopTextInput(g_sdl_win);
    }
}
static void SDLCALL ti_open_main(void *p) { (void)p; ti_keyboard(1); }
static void ti_finish(int result) {   // main thread, under g_ti_mu
    g_ti.result = result; g_ti.done = 1; g_ti.active = 0;
    pthread_cond_broadcast(&g_ti_cv);
}
// An event while the box is up (main thread): 1 when it was the box's, so it does not reach the game
static int ti_event(const SDL_Event *e) {
    pthread_mutex_lock(&g_ti_mu);
    int mine = g_ti.active;
    if (mine) {
        switch (e->type) {
        case SDL_EVENT_TEXT_INPUT: {
            size_t n = strlen(g_ti.buf), add = strlen(e->text.text);
            if (n + add < sizeof g_ti.buf && (g_ti.max_chars <= 0 || utf8_count(g_ti.buf) + utf8_count(e->text.text) <= g_ti.max_chars)) { memcpy(g_ti.buf + n, e->text.text, add + 1); g_ti.typed = 1; }
            break;
        }
        case SDL_EVENT_KEY_DOWN:
            if (e->key.key == SDLK_RETURN || e->key.key == SDLK_KP_ENTER) { ti_keyboard(0); ti_finish(1); }
            else if (e->key.key == SDLK_ESCAPE) { ti_keyboard(0); ti_finish(0); }
            else if (e->key.key == SDLK_BACKSPACE) { size_t n = strlen(g_ti.buf); while (n && ((unsigned char)g_ti.buf[n - 1] & 0xC0) == 0x80) n--; if (n) n--; g_ti.buf[n] = 0; g_ti.typed = 1; }
            break;
        case SDL_EVENT_KEY_UP: case SDL_EVENT_GAMEPAD_BUTTON_UP: case SDL_EVENT_GAMEPAD_AXIS_MOTION: break;
        case SDL_EVENT_GAMEPAD_BUTTON_DOWN:
        {
            SDL_Gamepad *gp = SDL_GetGamepadFromID(e->gbutton.which);   // B and Y by their printed letters, as the game's buttons (input_sdl.c)
            SDL_GamepadButtonLabel lb = gp ? SDL_GetGamepadButtonLabel(gp, (SDL_GamepadButton)e->gbutton.button) : SDL_GAMEPAD_BUTTON_LABEL_UNKNOWN;
            if (e->gbutton.button == SDL_GAMEPAD_BUTTON_START) { ti_keyboard(0); ti_finish(1); }
            else if (lb == SDL_GAMEPAD_BUTTON_LABEL_B || lb == SDL_GAMEPAD_BUTTON_LABEL_CIRCLE) { ti_keyboard(0); ti_finish(0); }
            else if (lb == SDL_GAMEPAD_BUTTON_LABEL_Y || lb == SDL_GAMEPAD_BUTTON_LABEL_TRIANGLE) { if (g_ti.own_kbd) SDL_OpenURL("steam://close/keyboard"), g_ti.own_kbd = 0; SDL_StopTextInput(g_sdl_win); ti_keyboard(1); }
            break;
        }
        default: mine = 0; break;   // devices coming and going, the window's own events: as always
        }
    }
    pthread_mutex_unlock(&g_ti_mu);
    return mine;
}
#endif
int front_text_input(const char *title, const char *sub, const char *guide, const char *initial, int max_chars, char *out, int out_cap) {
#if NXHOST_SDL
    if (!g_sdl_win || !out || out_cap <= 0) return -1;
    pthread_mutex_lock(&g_ti_mu);
    memset(&g_ti, 0, sizeof g_ti); g_ti.active = 1; g_ti.max_chars = max_chars;
    pthread_mutex_unlock(&g_ti_mu);
    LOG("front end: text input \"%s\"%s%s%s%s (initial \"%s\", at most %d characters): Steam's keyboard; Enter or Start confirms, Escape or B cancels, Y opens it again",
        title ? title : "", sub && *sub ? " / " : "", sub ? sub : "", guide && *guide ? " / " : "", guide ? guide : "", initial ? initial : "", max_chars);
    SDL_RunOnMainThread(ti_open_main, NULL, false);
    pthread_mutex_lock(&g_ti_mu);
    while (!g_ti.done) pthread_cond_wait(&g_ti_cv, &g_ti_mu);
    int r = g_ti.result;
    const char *t = g_ti.typed ? g_ti.buf : initial ? initial : "";
    if (r == 1) snprintf(out, (size_t)out_cap, "%s", t);
    pthread_mutex_unlock(&g_ti_mu);
    LOG("front end: text input %s%s%s", r == 1 ? "confirmed: \"" : "cancelled", r == 1 ? out : "", r == 1 ? "\"" : "");
    return r;
#else
    (void)title; (void)sub; (void)guide; (void)initial; (void)max_chars; (void)out; (void)out_cap; return -1;
#endif
}
