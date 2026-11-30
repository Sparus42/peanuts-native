// Front end on glibc Linux (front.h), headless for now: no window, no progress screen, no input box or pickers. The guest runs on a thread of its own with an 8 MB stack,
// as the Android launcher's (so plat_thread_stack reports a real pthread stack, not the main thread's RLIMIT_STACK range), and the main thread waits for it.
// linux/README.md lists what the Linux host has and what it stubs.
#include "../dm.h"
#include "../front.h"
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#if NXHOST_SDL
// With SDL3 (NXHOST_SDL) the main thread pumps SDL's events while the guest runs: gamepads, the keyboard and audio device changes (dm/host/linux/input_sdl.c). Still no window
#include <SDL3/SDL.h>
void front_linux_input_start(void);
void front_linux_on_sdl_event(const SDL_Event *e);
#endif
static _Atomic int g_guest_done;
static void *guest_thread(void *p) { ((void (*)(void))p)(); atomic_store(&g_guest_done, 1); return NULL; }
void front_run(void (*guest)(void)) {
    LOG("front end: headless Linux host, the guest runs on a thread of its own (no window: presents are dropped)");
#if NXHOST_SDL
    front_linux_input_start();
#endif
    pthread_attr_t a; pthread_attr_init(&a); pthread_attr_setstacksize(&a, 8 << 20);
    pthread_t t; if (pthread_create(&t, &a, guest_thread, (void *)guest)) die("front end: cannot start the guest thread");
    pthread_attr_destroy(&a);
#if NXHOST_SDL
    // The time limit's SIGALRM (DM_WATCH, crash.c) goes to some other thread, as it did while this thread sat in pthread_join: this one now wakes every 100 ms to pump, and
    // the crash report's stack scan of the main thread faulted (a 30 s run on the Thor ended in SIGSEGV after the SIGALRM line instead of the thread dump). Threads started
    // from here on inherit the mask; the guest's, started above, do not
    { sigset_t m; sigemptyset(&m); sigaddset(&m, SIGALRM); pthread_sigmask(SIG_BLOCK, &m, NULL); }
    while (SDL_WasInit(SDL_INIT_EVENTS) && !atomic_load(&g_guest_done)) {   // without SDL (its gamepads would not start) the main thread only waits
        SDL_Event e;
        if (SDL_WaitEventTimeout(&e, 100)) do front_linux_on_sdl_event(&e); while (SDL_PollEvent(&e));
    }
#endif
    pthread_join(t, NULL);
}
void *front_metal_layer(void) { return NULL; }
int front_screen_max_fps(void) { return 0; }
int front_screen_variable_refresh(void) { return 0; }
void front_screen_match(int fps) { (void)fps; }
void front_progress(const char *title, long done, long total) { (void)done; (void)total; if (title) { static _Atomic int once; if (!atomic_exchange(&once, 1)) LOG("[RED] front end: no progress screen on Linux yet (%s)", title); } }
// No window: -1 is the no-window answer front.h defines (the caller cancels). The user picker and the controller applet keep the host's weak defaults (-2: the host takes
// the preselected user and the controllers already connected)
int front_text_input(const char *title, const char *sub, const char *guide, const char *initial, int max_chars, char *out, int out_cap) {
    (void)title; (void)sub; (void)guide; (void)initial; (void)max_chars; (void)out; (void)out_cap; return -1;
}
