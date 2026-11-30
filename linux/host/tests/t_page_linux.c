// The Linux host's headless companion page (dm/peanuts/peanuts_page_linux.c) against a fake runtime: with PN_COMPANION_DUMP set it polls the frame, keeps the page
// shown and writes page.png at the frame's size. nxhost_page_check runs it (under qemu-aarch64 when cross-compiling).
#include "peanuts.h"
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

void pn_page_linux_start(void);
static _Atomic int g_polls, g_shown, g_again;
enum { W = 124, H = 108 };
void nxhost_peanuts_frame_size(int *w, int *h) { atomic_fetch_add(&g_polls, 1); *w = W; *h = H; }
int nxhost_peanuts_frame(void *out, int w, int h) {
    if (w != W || h != H) return 0;
    uint8_t *p = out; for (int i = 0; i < W * H; i++) { p[4 * i] = (uint8_t)i; p[4 * i + 1] = 0x40; p[4 * i + 2] = 0x80; p[4 * i + 3] = 0xff; }
    return 1;
}
void nxhost_peanuts_frame_again(void) { atomic_store(&g_again, 1); }
void nxhost_peanuts_present(int shown) { atomic_store(&g_shown, shown); }

static uint32_t be32(const uint8_t *b) { return (uint32_t)b[0] << 24 | (uint32_t)b[1] << 16 | (uint32_t)b[2] << 8 | b[3]; }

int main(void) {
    char dir[] = "/tmp/t_page_linux.XXXXXX";
    if (!mkdtemp(dir)) { perror("mkdtemp"); return 1; }
    setenv("PN_COMPANION_DUMP", dir, 1);
    setenv("PN_COMPANION_DUMP_EVERY", "0.1", 1);
    pn_page_linux_start();
    struct timespec ts = {0, 600000000}; nanosleep(&ts, NULL);
    char p[256]; snprintf(p, sizeof p, "%s/page.png", dir);
    FILE *f = fopen(p, "rb"); uint8_t b[24] = {0};
    int ok = f && fread(b, 1, sizeof b, f) == sizeof b && !memcmp(b, "\x89PNG\r\n\x1a\n", 8) && !memcmp(b + 12, "IHDR", 4) && be32(b + 16) == W && be32(b + 20) == H;
    if (f) fclose(f);
    snprintf(p, sizeof p, "%s/page-0000.png", dir);
    int numbered = access(p, F_OK) == 0;
    int polls = atomic_load(&g_polls);
    printf("page.png %s, page-0000.png %s, %d polls, shown %d, frame_again %d\n", ok ? "ok" : "MISSING OR WRONG", numbered ? "ok" : "MISSING", polls, atomic_load(&g_shown), atomic_load(&g_again));
    char cmd[300]; snprintf(cmd, sizeof cmd, "rm -rf '%s'", dir); if (system(cmd)) {}
    int pass = ok && numbered && polls >= 5 && atomic_load(&g_shown) == 1 && atomic_load(&g_again) == 1;
    puts(pass ? "t_page_linux: OK" : "t_page_linux: FAILED");
    return pass ? 0 : 1;
}
