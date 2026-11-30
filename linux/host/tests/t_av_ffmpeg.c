// nxhost_av_test: dm/host/linux/av_ffmpeg.c on the device, no game needed. Decodes an Annex B H.264 file through mavc_* and an ADTS AAC file through maac_* (the ADTS headers
// are taken off and their profile, rate and channels made into the AudioSpecificConfig a movie's track carries), and checks what comes out:
//   t_av_ffmpeg <video.h264> <w> <h> <frames expected> <audio.aac> <seconds expected>
// The files can be made with the device's own ffmpeg, for example:
//   ffmpeg -f lavfi -i testsrc=size=320x240:rate=30 -t 2 -c:v libopenh264 -bsf:v h264_mp4toannexb t.h264
//   ffmpeg -f lavfi -i sine=frequency=440:sample_rate=48000 -ac 2 -t 2 -c:a aac t.aac
// The video check: the frame count, sizes, and that testsrc's picture is not flat (its luma spreads over many values). The audio check: the sample count (within 5 %) and that
// the tone is loud (RMS over 1000). Exit 0 when all pass.
#include "../../../dm/host/dm.h"
#include "../../../dm/host/hle_movie_avc.h"
#include "../../../dm/host/android/aac_android.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint8_t *slurp(const char *path, size_t *n) {
    FILE *f = fopen(path, "rb"); if (!f) { perror(path); exit(2); }
    fseek(f, 0, SEEK_END); long len = ftell(f); fseek(f, 0, SEEK_SET);
    uint8_t *b = malloc((size_t)len); if (!b || fread(b, 1, (size_t)len, f) != (size_t)len) { perror(path); exit(2); }
    fclose(f); *n = (size_t)len; return b;
}
static size_t next_sc(const uint8_t *p, size_t n, size_t i) { for (; i + 3 <= n; i++) if (!p[i] && !p[i + 1] && p[i + 2] == 1) return i; return n; }

static int g_used = -1;   // the luma values the first picture uses
static void first_picture(const uint8_t *pic, int w, int h) {
    if (g_used >= 0) return;
    int hist[256] = {0}; g_used = 0;
    for (int i = 0; i < w * h; i++) hist[pic[i]]++;
    for (int i = 0; i < 256; i++) g_used += hist[i] > 0;
    printf("video: the first picture's luma uses %d values\n", g_used);
}
static int video(const char *path, int w, int h, int want) {
    size_t n; uint8_t *p = slurp(path, &n);
    mavc *a = mavc_new();
    uint8_t *pic = malloc((size_t)w * h * 3 / 2); int got = 0; int64_t last_pts = -1, order_bad = 0;
    // Access units: the non-picture NAL units before a picture and the picture itself (one slice a picture, as the encoders above write)
    size_t au0 = next_sc(p, n, 0), s = au0; int64_t pts = 0;
    while (s < n) {
        size_t b = s + 3, e = next_sc(p, n, b); while (e > b && e < n && !p[e - 1]) e--;   // a 4-byte start code: its leading zero belongs to the next unit
        int t = p[b] & 31;
        if (t == 1 || t == 5) {
            if (mavc_decode(a, p + au0, (int)(e - au0), pts) < 0) { printf("FAIL: mavc_decode refused access unit at %zu\n", au0); return 1; }
            pts += 33333; au0 = e;
            int64_t q; while (mavc_take(a, 0, pic, w, h, &q) == 1) { got++; if (q < last_pts) order_bad++; last_pts = q; first_picture(pic, w, h); }
        }
        s = next_sc(p, n, e);
    }
    int64_t q;
    while (mavc_take(a, 1, pic, w, h, &q) == 1) { got++; if (q < last_pts) order_bad++; last_pts = q; first_picture(pic, w, h); }
    mavc_free(a); free(pic); free(p);
    printf("video: %d pictures (want %d), presentation order %s\n", got, want, order_bad ? "BROKEN" : "kept");
    return got != want || g_used < 16 || order_bad;
}

static int audio(const char *path, double want_s) {
    size_t n; uint8_t *p = slurp(path, &n);
    maac *m = NULL; int rate = 0, ch = 0; long vals = 0; double sq = 0;
    int16_t out[8192];
    for (size_t i = 0; i + 7 <= n;) {
        if (p[i] != 0xff || (p[i + 1] & 0xf6) != 0xf0) { printf("FAIL: no ADTS sync at %zu\n", i); return 1; }
        int prot_absent = p[i + 1] & 1, profile = p[i + 2] >> 6, fi = p[i + 2] >> 2 & 15, cc = (p[i + 2] & 1) << 2 | p[i + 3] >> 6;
        size_t len = (size_t)(p[i + 3] & 3) << 11 | (size_t)p[i + 4] << 3 | p[i + 5] >> 5, hdr = prot_absent ? 7 : 9;
        if (len < hdr || i + len > n) break;
        if (!m) {
            uint8_t asc[2] = {(uint8_t)((profile + 1) << 3 | fi >> 1), (uint8_t)((fi & 1) << 7 | cc << 3)};
            m = maac_new(&rate, &ch, asc, 2);
            if (!m) { printf("FAIL: maac_new\n"); return 1; }
            printf("audio: %d Hz, %d channels\n", rate, ch);
        }
        int v;
        v = maac_decode(m, p + i + hdr, (int)(len - hdr), 0, out, (int)(sizeof out / sizeof *out));
        for (; v > 0; v = maac_decode(m, NULL, 0, 0, out, (int)(sizeof out / sizeof *out))) { vals += v; for (int k = 0; k < v; k++) sq += (double)out[k] * out[k]; }
        i += len;
    }
    maac_free(m); free(p);
    double secs = ch && rate ? (double)vals / ch / rate : 0, rms = vals ? sqrt(sq / vals) : 0;
    printf("audio: %.3f s decoded (want %.3f), RMS %.0f\n", secs, want_s, rms);
    return fabs(secs - want_s) > want_s * 0.05 || rms < 1000;
}

int main(int argc, char **argv) {
    if (argc != 7) { fprintf(stderr, "usage: %s <video.h264> <w> <h> <frames> <audio.aac> <seconds>\n", argv[0]); return 2; }
    int bad = video(argv[1], atoi(argv[2]), atoi(argv[3]), atoi(argv[4]));
    bad |= audio(argv[5], atof(argv[6])) << 1;
    printf("%s\n", bad ? "FAIL" : "PASS");
    return bad;
}
