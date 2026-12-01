// System sleep on the Linux host: the game is paused before the machine suspends and goes on after it wakes, as the Android host does when the app leaves the screen.
// systemd-logind announces a suspend with the PrepareForSleep(true) signal and waits for the "delay" inhibitor locks of the programs that asked for one (up to its
// InhibitDelayMaxSec, 5 s by default). This thread holds such a lock; on the signal it runs the Android launcher's onPause / onStop (input_android.c nxhost_lifecycle: the
// guest clock frozen, the GPU drained and gated, the guest threads stopped, audio suspended) and then lets the lock go; on PrepareForSleep(false) it runs onStart / onResume
// and takes a new lock. Before this, a Super Mario Odyssey session on the AYN Thor slept for 8 minutes with the replay's work in flight, and the GPU hung 75 s after it woke.
// libsystemd is opened at run time (no build dependency); without it, or without a system bus, the host runs as before and logs why. DM_SLEEP_PAUSE=0 turns this off.
#include "../dm.h"
#include <dlfcn.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

void nxhost_lifecycle(int ev);   // input_android.c: 0 onPause, 1 onStop, 2 onStart, 3 onResume

typedef struct sd_bus sd_bus;
typedef struct sd_bus_message sd_bus_message;
typedef struct sd_bus_slot sd_bus_slot;
typedef struct { const char *name, *message; int need_free; } sd_bus_error;   // sd-bus.h's layout
typedef int (*sd_bus_message_handler_t)(sd_bus_message *m, void *userdata, sd_bus_error *ret_error);
static struct {
    int (*open_system)(sd_bus **);
    int (*call_method)(sd_bus *, const char *, const char *, const char *, const char *, sd_bus_error *, sd_bus_message **, const char *, ...);
    int (*message_read)(sd_bus_message *, const char *, ...);
    sd_bus_message *(*message_unref)(sd_bus_message *);
    void (*error_free)(sd_bus_error *);
    int (*add_match)(sd_bus *, sd_bus_slot **, const char *, sd_bus_message_handler_t, void *);
    int (*process)(sd_bus *, sd_bus_message **);
    int (*wait)(sd_bus *, uint64_t);
} B;
static sd_bus *g_bus;
static int g_lock = -1;   // the delay lock's descriptor (closing it lets the suspend go on)

static void lock_take(void) {
    if (g_lock >= 0) return;
    sd_bus_error err = {0}; sd_bus_message *rep = NULL; int fd = -1;
    int r = B.call_method(g_bus, "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "Inhibit", &err, &rep, "ssss",
                          "sleep", "Peanuts", "Pausing the game and draining the GPU", "delay");
    if (r >= 0) r = B.message_read(rep, "h", &fd);
    if (r >= 0 && fd >= 0) g_lock = dup(fd);   // the message owns fd
    if (g_lock < 0) LOG("[RED] sleep: no delay lock from logind (%s): a suspend may come while the GPU is busy", err.message ? err.message : strerror(r < 0 ? -r : 0));
    if (rep) B.message_unref(rep);
    B.error_free(&err);
}
static int on_prepare(sd_bus_message *m, void *ud, sd_bus_error *e) {
    (void)ud; (void)e; int going = 0;
    if (B.message_read(m, "b", &going) < 0) return 0;
    if (going) {
        LOG("[lifecycle] the system is going to sleep: pausing the game");
        nxhost_lifecycle(0); nxhost_lifecycle(1);
        if (g_lock >= 0) { close(g_lock); g_lock = -1; }
    } else {
        LOG("[lifecycle] the system woke up: the game goes on");
        lock_take();
        nxhost_lifecycle(2); nxhost_lifecycle(3);
    }
    return 0;
}
static void *sleep_main(void *arg) {
    (void)arg; pthread_setname_np(pthread_self(), "sleep-watch");
    for (;;) { int r = B.process(g_bus, NULL); if (r < 0) { LOG("[RED] sleep: the system bus failed (%d): suspends are no longer watched", r); break; } if (!r) B.wait(g_bus, UINT64_MAX); }
    return NULL;
}
void linux_sleep_watch_start(void) {
    const char *e = getenv("DM_SLEEP_PAUSE"); if (e && !atoi(e)) { LOG("sleep: DM_SLEEP_PAUSE=0: the game is not paused for a system suspend"); return; }
    void *h = dlopen("libsystemd.so.0", RTLD_NOW | RTLD_LOCAL);
    if (!h) { LOG("[RED] sleep: no libsystemd.so.0: the game is not paused for a system suspend"); return; }
#define S(f, n) if (!(*(void **)&B.f = dlsym(h, n))) { LOG("[RED] sleep: libsystemd has no %s", n); return; }
    S(open_system, "sd_bus_open_system") S(call_method, "sd_bus_call_method") S(message_read, "sd_bus_message_read") S(message_unref, "sd_bus_message_unref")
    S(error_free, "sd_bus_error_free") S(add_match, "sd_bus_add_match") S(process, "sd_bus_process") S(wait, "sd_bus_wait")
#undef S
    int r = B.open_system(&g_bus);
    if (r < 0) { LOG("[RED] sleep: no system bus (%d): the game is not paused for a system suspend", r); return; }
    r = B.add_match(g_bus, NULL, "type='signal',sender='org.freedesktop.login1',interface='org.freedesktop.login1.Manager',member='PrepareForSleep',path='/org/freedesktop/login1'", on_prepare, NULL);
    if (r < 0) { LOG("[RED] sleep: cannot watch logind's PrepareForSleep (%d)", r); return; }
    lock_take();
    pthread_t t; if (pthread_create(&t, NULL, sleep_main, NULL)) { LOG("[RED] sleep: no watch thread"); return; }
    pthread_detach(t);
    LOG("sleep: the game pauses before a system suspend (logind delay lock %s; DM_SLEEP_PAUSE=0: off)", g_lock >= 0 ? "held" : "refused");
}
