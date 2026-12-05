// Peanuts Native, the Linux host's second-screen page as a Wayland window (linux/companions/README.md).
//
// The page is a client of a Wayland display of its own, on a thread of its own: on ArmadaOS that is the bottom screen's gamescope ("gamescope-secondary" in
// $XDG_RUNTIME_DIR; Game Mode's armada-bottom-gamescope.service leases the bottom panel from Steam's gamescope and serves it), which makes the window fullscreen,
// rotates it to the panel and passes the bottom touchscreen through as wl_touch. The game's own window stays the front end's (SDL3 on the top screen's display):
// SDL keeps one video connection per process, so this one is plain libwayland-client with xdg-shell and wl_shm.
//
// ArmadaOS's bottom screen is found as its own clients find it (armada-run-bottom): it is up once $XDG_RUNTIME_DIR/armada-bottom-env is readable (written by
// bottom-gamescope-ready just after it links gamescope-secondary, removed when the service stops), and that file's WAYLAND_DISPLAY names the display.
//
// It does what dev.peanuts.CompanionPresentation does on Android: polls nxhost_peanuts_frame at 30 Hz (which also keeps the page "shown" for the runtime), draws
// each new frame, and sends every finger to nxhost_peanuts_touch. The buffer is the frame's size (the package's canvas, 1240 x 1080 unless it says otherwise) and
// the compositor scales it to the panel; the panel's own size (the toplevel's configure, else the frame's) goes to nxhost_peanuts_panel, and touches are mapped
// from the buffer to it (touch_send). When the display goes away (the bottom gamescope restarts, the session changes) the page hides and connects again a second later.
#include "peanuts.h"
#include "xdg-shell-client-protocol.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>

#define POLL_MS 33        // as CompanionPresentation
#define MAX_FINGERS 10

typedef struct { struct wl_shm_pool *pool; struct wl_buffer *wb; uint32_t *px; size_t len; int w, h, busy; } buf_t;
typedef struct { int32_t id; double x, y; int down; } finger_t;

typedef struct {
    struct wl_display *dpy;
    struct wl_registry *reg;
    struct wl_compositor *comp;
    struct wl_shm *shm;
    struct xdg_wm_base *wm;
    struct wl_seat *seat;
    struct wl_touch *touch;
    struct wl_surface *surf;
    struct xdg_surface *xsurf;
    struct xdg_toplevel *top;
    int configured, closed;
    int cfg_w, cfg_h;            // the toplevel's size from the compositor (0: its choice)
    int fw, fh;                  // the frame's (and the buffers') size
    int panel_w, panel_h;        // as told to the host
    buf_t buf[2];
    uint8_t *rgba;               // the frame as nxhost_peanuts_frame gives it (R, G, B, A bytes)
    finger_t fingers[MAX_FINGERS];
} page_t;

static char g_display[256];   // as started: a display, or empty for ArmadaOS's bottom screen (bottom_display)
static char g_name[256];      // the display the window is on, or is trying

// ArmadaOS's bottom screen: 1 and its display in `out` once armada-bottom-env is readable. The file is shell (armada-run-bottom sources it; values are
// printf %q), and a later assignment wins, so the last WAYLAND_DISPLAY counts; a value with shell quoting in it is not a socket name and is skipped
static int bottom_display(char *out, size_t n) {
    const char *rt = getenv("XDG_RUNTIME_DIR"); char path[600], line[512];
    if (!rt || !*rt) return 0;
    snprintf(path, sizeof path, "%s/armada-bottom-env", rt);
    FILE *f = fopen(path, "re");
    if (!f) return 0;
    out[0] = 0;
    while (fgets(line, sizeof line, f)) {
        if (strncmp(line, "WAYLAND_DISPLAY=", 16)) continue;
        char *v = line + 16; v[strcspn(v, "\n")] = 0;
        if (*v && !v[strcspn(v, "'\"\\$` ")]) snprintf(out, n, "%s", v);
    }
    fclose(f);
    return out[0] != 0;
}

static void logf_(const char *fmt, const char *a) { fprintf(stderr, "peanuts: companion window: "); fprintf(stderr, fmt, a); fputc('\n', stderr); }

// ---- buffers ----
static void buf_release(void *data, struct wl_buffer *wb) { (void)wb; ((buf_t *)data)->busy = 0; }
static const struct wl_buffer_listener buf_listener = {.release = buf_release};

static void buf_free(buf_t *b) {
    if (b->wb) wl_buffer_destroy(b->wb);
    if (b->pool) wl_shm_pool_destroy(b->pool);
    if (b->px) munmap(b->px, b->len);
    memset(b, 0, sizeof *b);
}
static int buf_make(page_t *p, buf_t *b, int w, int h) {
    buf_free(b);
    size_t len = (size_t)w * h * 4;
    int fd = memfd_create("peanuts-companion", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, (off_t)len)) { if (fd >= 0) close(fd); return 0; }
    void *px = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (px == MAP_FAILED) { close(fd); return 0; }
    b->pool = wl_shm_create_pool(p->shm, fd, (int32_t)len);
    close(fd);
    b->px = px; b->len = len; b->w = w; b->h = h; b->busy = 0;
    return 1;
}
// A new wl_buffer over the buffer's memory for each commit, the last one destroyed: gamescope keeps the texture it made from a wl_shm buffer for as long as
// that wl_buffer lives, so a reused one showed its first contents again on every commit (with two buffers, the page's first frame, a blank, every other frame)
static void buf_renew(buf_t *b) {
    if (b->wb) wl_buffer_destroy(b->wb);
    b->wb = wl_shm_pool_create_buffer(b->pool, 0, b->w, b->h, b->w * 4, WL_SHM_FORMAT_XRGB8888);   // XRGB8888 is the format every compositor must take
    wl_buffer_add_listener(b->wb, &buf_listener, b);
}

// ---- the panel's size and touches ----
static void panel_note(page_t *p) {
    int w = p->cfg_w > 0 ? p->cfg_w : p->fw, h = p->cfg_h > 0 ? p->cfg_h : p->fh;
    if (w > 0 && h > 0 && (w != p->panel_w || h != p->panel_h)) { p->panel_w = w; p->panel_h = h; nxhost_peanuts_panel(w, h); }
}
// Surface pixels are buffer pixels (no scale, no viewport), so a finger is at frame pixel (f->x, f->y) however the compositor shows the buffer. The runtime
// takes panel pixels and maps them to the frame as a view of the panel's size would show it: the frame fitted and centred, with bars where the shapes differ
// (FitCompanion; dev.peanuts.CompanionPage draws it that way on Android). So the point goes back through that fit: on a panel of the frame's own shape (the
// AYN Thor's 1240 x 1080) that is a plain scale, on another (the Retroid Pocket Duo's 4:3 bottom screen) the bars are added
static void touch_send(page_t *p, finger_t *f) {
    if (p->fw <= 0 || p->fh <= 0 || p->panel_w <= 0) return;
    double sx = (double)p->panel_w / p->fw, sy = (double)p->panel_h / p->fh, s = sx < sy ? sx : sy;
    double dw = (double)(long)(p->fw * s + 0.5), dh = (double)(long)(p->fh * s + 0.5);   // as CompanionPage: Math.round
    double x = (long)((p->panel_w - dw) / 2) + f->x * dw / p->fw, y = (long)((p->panel_h - dh) / 2) + f->y * dh / p->fh;
    x = x < 0 ? 0 : x > p->panel_w - 1 ? p->panel_w - 1 : x;
    y = y < 0 ? 0 : y > p->panel_h - 1 ? p->panel_h - 1 : y;
    nxhost_peanuts_touch(f->id, (float)x, (float)y, f->down);
}
static finger_t *finger(page_t *p, int32_t id, int make) {
    for (int i = 0; i < MAX_FINGERS; i++) if (p->fingers[i].down && p->fingers[i].id == id) return &p->fingers[i];
    if (!make) return NULL;
    for (int i = 0; i < MAX_FINGERS; i++) if (!p->fingers[i].down) { p->fingers[i] = (finger_t){.id = id}; return &p->fingers[i]; }
    return NULL;
}
static void lift_all(page_t *p) {
    for (int i = 0; i < MAX_FINGERS; i++) if (p->fingers[i].down) { p->fingers[i].down = 0; touch_send(p, &p->fingers[i]); }
}
static void t_down(void *d, struct wl_touch *t, uint32_t serial, uint32_t time, struct wl_surface *s, int32_t id, wl_fixed_t x, wl_fixed_t y) {
    (void)t; (void)serial; (void)time; page_t *p = d;
    if (s != p->surf) return;
    finger_t *f = finger(p, id, 1); if (!f) return;
    f->x = wl_fixed_to_double(x); f->y = wl_fixed_to_double(y); f->down = 1; touch_send(p, f);
}
static void t_up(void *d, struct wl_touch *t, uint32_t serial, uint32_t time, int32_t id) {
    (void)t; (void)serial; (void)time; page_t *p = d;
    finger_t *f = finger(p, id, 0); if (!f) return;
    f->down = 0; touch_send(p, f);
}
static void t_motion(void *d, struct wl_touch *t, uint32_t time, int32_t id, wl_fixed_t x, wl_fixed_t y) {
    (void)t; (void)time; page_t *p = d;
    finger_t *f = finger(p, id, 0); if (!f) return;
    f->x = wl_fixed_to_double(x); f->y = wl_fixed_to_double(y); touch_send(p, f);
}
static void t_frame(void *d, struct wl_touch *t) { (void)d; (void)t; }
static void t_cancel(void *d, struct wl_touch *t) { (void)t; lift_all(d); }
static void t_shape(void *d, struct wl_touch *t, int32_t id, wl_fixed_t a, wl_fixed_t b) { (void)d; (void)t; (void)id; (void)a; (void)b; }
static void t_orient(void *d, struct wl_touch *t, int32_t id, wl_fixed_t o) { (void)d; (void)t; (void)id; (void)o; }
static const struct wl_touch_listener touch_listener = {.down = t_down, .up = t_up, .motion = t_motion, .frame = t_frame, .cancel = t_cancel,
                                                        .shape = t_shape, .orientation = t_orient};

static void seat_caps(void *d, struct wl_seat *s, uint32_t caps) {
    page_t *p = d;
    if ((caps & WL_SEAT_CAPABILITY_TOUCH) && !p->touch) { p->touch = wl_seat_get_touch(s); wl_touch_add_listener(p->touch, &touch_listener, p); }
    else if (!(caps & WL_SEAT_CAPABILITY_TOUCH) && p->touch) { lift_all(p); wl_touch_release(p->touch); p->touch = NULL; }
}
static void seat_name(void *d, struct wl_seat *s, const char *n) { (void)d; (void)s; (void)n; }
static const struct wl_seat_listener seat_listener = {.capabilities = seat_caps, .name = seat_name};

// ---- xdg-shell ----
static void wm_ping(void *d, struct xdg_wm_base *wm, uint32_t serial) { (void)d; xdg_wm_base_pong(wm, serial); }
static const struct xdg_wm_base_listener wm_listener = {.ping = wm_ping};
static void xs_configure(void *d, struct xdg_surface *xs, uint32_t serial) { page_t *p = d; xdg_surface_ack_configure(xs, serial); p->configured = 1; }
static const struct xdg_surface_listener xs_listener = {.configure = xs_configure};
static void top_configure(void *d, struct xdg_toplevel *t, int32_t w, int32_t h, struct wl_array *states) {
    (void)t; (void)states; page_t *p = d; p->cfg_w = w; p->cfg_h = h;
}
static void top_close(void *d, struct xdg_toplevel *t) { (void)t; ((page_t *)d)->closed = 1; }
static void top_bounds(void *d, struct xdg_toplevel *t, int32_t w, int32_t h) { (void)d; (void)t; (void)w; (void)h; }
static void top_caps(void *d, struct xdg_toplevel *t, struct wl_array *c) { (void)d; (void)t; (void)c; }
static const struct xdg_toplevel_listener top_listener = {.configure = top_configure, .close = top_close, .configure_bounds = top_bounds,
                                                          .wm_capabilities = top_caps};

static void reg_global(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t ver) {
    page_t *p = d;
    if (!strcmp(iface, wl_compositor_interface.name)) p->comp = wl_registry_bind(r, name, &wl_compositor_interface, ver < 4 ? ver : 4);
    else if (!strcmp(iface, wl_shm_interface.name)) p->shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
    else if (!strcmp(iface, xdg_wm_base_interface.name)) { p->wm = wl_registry_bind(r, name, &xdg_wm_base_interface, 1); xdg_wm_base_add_listener(p->wm, &wm_listener, p); }
    else if (!strcmp(iface, wl_seat_interface.name) && !p->seat) { p->seat = wl_registry_bind(r, name, &wl_seat_interface, ver < 5 ? ver : 5); wl_seat_add_listener(p->seat, &seat_listener, p); }
}
static void reg_remove(void *d, struct wl_registry *r, uint32_t name) { (void)d; (void)r; (void)name; }
static const struct wl_registry_listener reg_listener = {.global = reg_global, .global_remove = reg_remove};

static void page_close(page_t *p) {
    lift_all(p);
    for (int i = 0; i < 2; i++) buf_free(&p->buf[i]);
    if (p->top) xdg_toplevel_destroy(p->top);
    if (p->xsurf) xdg_surface_destroy(p->xsurf);
    if (p->surf) wl_surface_destroy(p->surf);
    if (p->touch) wl_touch_release(p->touch);
    if (p->seat) wl_seat_destroy(p->seat);
    if (p->wm) xdg_wm_base_destroy(p->wm);
    if (p->shm) wl_shm_destroy(p->shm);
    if (p->comp) wl_compositor_destroy(p->comp);
    if (p->reg) wl_registry_destroy(p->reg);
    if (p->dpy) wl_display_disconnect(p->dpy);
    free(p->rgba);
    memset(p, 0, sizeof *p);
}

static int page_open(page_t *p) {
    memset(p, 0, sizeof *p);
    if (!(p->dpy = wl_display_connect(g_name))) return 0;
    p->reg = wl_display_get_registry(p->dpy);
    wl_registry_add_listener(p->reg, &reg_listener, p);
    wl_display_roundtrip(p->dpy);
    if (!p->comp || !p->shm || !p->wm) { logf_("%s has no wl_compositor, wl_shm or xdg_wm_base", g_name); return 0; }
    wl_display_roundtrip(p->dpy);   // the seat's capabilities
    p->surf = wl_compositor_create_surface(p->comp);
    p->xsurf = xdg_wm_base_get_xdg_surface(p->wm, p->surf);
    xdg_surface_add_listener(p->xsurf, &xs_listener, p);
    p->top = xdg_surface_get_toplevel(p->xsurf);
    xdg_toplevel_add_listener(p->top, &top_listener, p);
    xdg_toplevel_set_title(p->top, "Peanuts companion");
    xdg_toplevel_set_app_id(p->top, "dev.peanuts.companion");
    xdg_toplevel_set_fullscreen(p->top, NULL);
    wl_surface_commit(p->surf);
    while (!p->configured) if (wl_display_dispatch(p->dpy) < 0) return 0;
    fprintf(stderr, "peanuts: companion window: on %s (%s), %dx%d from the compositor\n", g_name, p->touch ? "touch" : "no touch", p->cfg_w, p->cfg_h);
    return 1;
}

// One poll of the page: a new frame goes into a free buffer and is committed. 0 when the display failed
static int page_frame(page_t *p) {
    int w = 0, h = 0;
    nxhost_peanuts_frame_size(&w, &h);
    if (w <= 0 || h <= 0) return 1;
    if (w != p->fw || h != p->fh) {
        lift_all(p);
        free(p->rgba); p->rgba = malloc((size_t)w * h * 4);
        if (!p->rgba || !buf_make(p, &p->buf[0], w, h) || !buf_make(p, &p->buf[1], w, h)) return 0;
        p->fw = w; p->fh = h;
        panel_note(p);
        nxhost_peanuts_frame_again();
    }
    panel_note(p);   // a later configure
    buf_t *b = !p->buf[0].busy ? &p->buf[0] : !p->buf[1].busy ? &p->buf[1] : NULL;
    if (!b) return 1;   // both still held by the compositor: the frame waits for the next poll
    if (!nxhost_peanuts_frame(p->rgba, w, h)) return 1;
    const uint8_t *s = p->rgba; uint32_t *d = b->px;
    for (size_t i = 0, n = (size_t)w * h; i < n; i++, s += 4) d[i] = 0xff000000u | (uint32_t)s[0] << 16 | (uint32_t)s[1] << 8 | s[2];
    buf_renew(b);
    wl_surface_attach(p->surf, b->wb, 0, 0);
    wl_surface_damage_buffer(p->surf, 0, 0, w, h);
    wl_surface_commit(p->surf);
    b->busy = 1;
    return wl_display_flush(p->dpy) >= 0 || errno == EAGAIN;
}

static void *page_thread(void *arg) {
    (void)arg;
    pthread_setname_np(pthread_self(), "peanuts-window");
    int said_missing = 0, said_waiting = 0;
    for (;;) {
        page_t p;
        if (!g_display[0]) {   // ArmadaOS's bottom screen: wait for it to be up, and take its display afresh each time (the service may restart)
            if (!bottom_display(g_name, sizeof g_name)) {
                if (!said_waiting++) logf_("%s", "waiting for ArmadaOS's bottom screen ($XDG_RUNTIME_DIR/armada-bottom-env)");
                nxhost_peanuts_present(0);
                sleep(1); continue;
            }
            said_waiting = 0;
        }
        if (!page_open(&p)) {
            if (!said_missing++) logf_("cannot open a window on Wayland display %s: trying again every second", g_name);
            page_close(&p); nxhost_peanuts_present(0);
            sleep(1); continue;
        }
        said_missing = 0;
        nxhost_peanuts_present(1);
        int fd = wl_display_get_fd(p.dpy);
        while (!p.closed) {
            while (wl_display_prepare_read(p.dpy) != 0) if (wl_display_dispatch_pending(p.dpy) < 0) goto gone;
            if (wl_display_flush(p.dpy) < 0 && errno != EAGAIN) { wl_display_cancel_read(p.dpy); goto gone; }
            struct pollfd pf = {.fd = fd, .events = POLLIN};
            int r = poll(&pf, 1, POLL_MS);
            if (r > 0 && (pf.revents & POLLIN)) { if (wl_display_read_events(p.dpy) < 0) goto gone; }
            else wl_display_cancel_read(p.dpy);
            if (r > 0 && (pf.revents & (POLLERR | POLLHUP))) goto gone;
            if (wl_display_dispatch_pending(p.dpy) < 0) goto gone;
            if (!page_frame(&p)) goto gone;
        }
        logf_("the compositor closed the window on %s: hidden until it reconnects", g_name);
    gone:
        nxhost_peanuts_present(0);
        if (!p.closed) logf_("lost Wayland display %s: connecting again", g_name);
        page_close(&p);
        sleep(1);
    }
    return NULL;
}

// Starts the window on Wayland display `display` (a name in $XDG_RUNTIME_DIR, or a path; empty: ArmadaOS's bottom screen, whenever it is up). 1 when its
// thread runs (it connects, and connects again, by itself)
int pn_page_wayland_start(const char *display) {
    snprintf(g_display, sizeof g_display, "%s", display);
    snprintf(g_name, sizeof g_name, "%s", display);
    pthread_t th; pthread_attr_t at; pthread_attr_init(&at); pthread_attr_setdetachstate(&at, PTHREAD_CREATE_DETACHED);
    int ok = !pthread_create(&th, &at, page_thread, NULL);
    pthread_attr_destroy(&at);
    if (ok) logf_("the page goes to %s", *display ? display : "ArmadaOS's bottom screen");
    return ok;
}
