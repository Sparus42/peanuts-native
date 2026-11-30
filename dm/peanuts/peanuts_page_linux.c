// Peanuts Native, the Linux host's second-screen page (linux/companions/README.md).
//
// On Android the page is dev.peanuts.CompanionPresentation: it polls nxhost_peanuts_frame while it shows, draws the frame and sends touches back. The Linux host has
// no window for it yet (the bottom screen's Wayland client is the next step), so this file is the headless stand-in: with PN_COMPANION_DUMP=<folder> a thread polls
// the frame at the page's own rate, which also keeps the page "shown" for the runtime (peanuts.c rt_thread: a page that asked within 1.5 s), and writes it as PNG:
//     <folder>/page.png          the newest frame, replaced in place (written beside and renamed)
//     <folder>/page-<n>.png      every PN_COMPANION_DUMP_EVERY seconds (default 5) when the frame changed since the last one, up to 500 files
// Without PN_COMPANION_DUMP nothing polls, and the runtime keeps the page hidden (only a module that asked to tick while hidden runs), as on a phone with one screen.
#include "peanuts.h"
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

// stb_image_write is compiled once, in the runtime (rt/shim/stb_impl.cpp)
int stbi_write_png(char const *filename, int w, int h, int comp, const void *data, int stride_in_bytes);

#define PAGE_POLL_MS 33   // as CompanionPresentation
#define DUMP_MAX 500

static char g_dir[512];

static int64_t mono_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000; }

static int write_png(const char *path, const uint8_t *rgba, int w, int h) {
    char tmp[600]; snprintf(tmp, sizeof tmp, "%s.part", path);
    if (!stbi_write_png(tmp, w, h, 4, rgba, w * 4)) { remove(tmp); return 0; }
    if (rename(tmp, path)) { remove(tmp); return 0; }
    return 1;
}

static void *page_thread(void *arg) {
    (void)arg;
    pthread_setname_np(pthread_self(), "peanuts-page");
    const char *e = getenv("PN_COMPANION_DUMP_EVERY");
    int64_t every_ms = (e && atof(e) > 0 ? (int64_t)(atof(e) * 1000) : 5000);
    uint8_t *buf = NULL; int bw = 0, bh = 0, changed = 0;
    int64_t last_dump = 0; unsigned n = 0;
    nxhost_peanuts_present(1);
    for (;;) {
        int w = 0, h = 0;
        nxhost_peanuts_frame_size(&w, &h);   // also tells the runtime the page is asked for
        if (w > 0 && h > 0) {
            if (w != bw || h != bh) {
                free(buf); buf = malloc((size_t)w * h * 4); bw = buf ? w : 0; bh = buf ? h : 0;
                if (buf) nxhost_peanuts_frame_again();
            }
            if (buf && nxhost_peanuts_frame(buf, w, h)) {
                char p[600]; snprintf(p, sizeof p, "%s/page.png", g_dir);
                if (!write_png(p, buf, w, h)) fprintf(stderr, "peanuts: companion page: cannot write %s (errno %d)\n", p, errno);
                changed = 1;
            }
            int64_t now = mono_ms();
            if (buf && changed && n < DUMP_MAX && now - last_dump >= every_ms) {
                char p[600]; snprintf(p, sizeof p, "%s/page-%04u.png", g_dir, n++);
                write_png(p, buf, w, h);
                last_dump = now; changed = 0;
            }
        }
        struct timespec ts = {0, PAGE_POLL_MS * 1000000L}; nanosleep(&ts, NULL);
    }
    return NULL;
}

// Called once by peanuts.c when the runtime was created (weak there: absent in the Android build)
void pn_page_linux_start(void) {
    const char *d = getenv("PN_COMPANION_DUMP");
    if (!d || !*d) {
        fprintf(stderr, "peanuts: companion page: no second-screen window on this host yet; set PN_COMPANION_DUMP=<folder> to save its frames as PNG\n");
        return;
    }
    snprintf(g_dir, sizeof g_dir, "%s", d);
    mkdir(g_dir, 0755);
    pthread_t th; pthread_attr_t at; pthread_attr_init(&at); pthread_attr_setdetachstate(&at, PTHREAD_CREATE_DETACHED);
    if (pthread_create(&th, &at, page_thread, NULL)) fprintf(stderr, "peanuts: companion page: thread failed\n");
    else fprintf(stderr, "peanuts: companion page: frames go to %s/page.png\n", g_dir);
    pthread_attr_destroy(&at);
}
