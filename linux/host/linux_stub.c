// The Linux host's stand-ins (linux/host/CMakeLists.txt) for what the Android host gets from the NVN → Vulkan replay (dm/gfx/vk_android: the mtl_* entry points that hle_nvn.c
// calls, nvn_mtl.h / nvn_obj.h) and from AMediaCodec (AAC, H.264), used only when those parts are built out: -DNX_VULKAN=OFF gives a null GPU that finishes every submission at
// once and draws nothing, with presents paced to the present period and dropped; -DNXHOST_FFMPEG=OFF gives no decoders (movies then skip their video and AAC tracks, as on a
// phone that refuses a stream). Each logs "[RED] linux: <name>" once where something is lost.
#include "../../dm/gfx/nvn/nvn_mtl.h"
#include "../../dm/gfx/nvn/nvn_obj.h"
#include "../../dm/host/dm.h"
#include "../../dm/host/hle_movie_avc.h"
#include "../../dm/host/android/aac_android.h"
#include <stdatomic.h>
#include <string.h>

#define RED(name) do { static _Atomic int once_; if (!atomic_exchange(&once_, 1)) LOG("[RED] linux: %s: built without the GPU or decoder (linux/README.md)", name); } while (0)

#if !NX_VULKAN   // the null GPU: with the Vulkan replay (dm/gfx/vk_android, the default) these are its own
// ---- Submissions and fences: every submission is complete when it is committed ----
static _Atomic uint64_t g_fence;
void mtl_sub_begin(void) {}
uint64_t mtl_sub_commit(void) { RED("GPU submissions are dropped"); return atomic_fetch_add(&g_fence, 1) + 1; }
void mtl_sub_index(const uint64_t *h, int n) { (void)h; (void)n; }
void mtl_exec(const uint8_t *handle) { (void)handle; }
void mtl_exec_rest(const uint64_t *handles, int n) { (void)handles; (void)n; }
uint64_t mtl_last_fence(void) { return atomic_load(&g_fence); }
int mtl_wait(uint64_t fence, uint64_t timeout_ns) { (void)fence; (void)timeout_ns; return 1; }
int mtl_wait_acq(uint64_t fence, uint64_t timeout_ns) { (void)fence; (void)timeout_ns; return 1; }
void mtl_finish(void) {}
void mtl_drain(void) {}
void mtl_prepare(void) {}
void mtl_set_frame(uint64_t f) { (void)f; }
void mtl_queue_activate(uint64_t serial) { (void)serial; }
void mtl_queue_forget(uint64_t serial) { (void)serial; }
void mtl_set_depth_zero(int on) { (void)on; }
void mtl_set_origin_lower_left(int on) { (void)on; }
void mtl_set_queue_origin_lower_left(int on) { (void)on; }
void mtl_set_tex_pool_n(int n) { (void)n; }
void dm_perf_time_constraint(uint64_t period_ns, uint64_t comp_ns) { (void)period_ns; (void)comp_ns; }

// ---- Presents: no window. Each present is held for its period (the game's pace stays as on a screen) and counted as shown ----
static _Atomic uint64_t g_pres_n; static uint64_t g_pres_next_ns; static double g_pres_t[64]; static uint64_t g_pres_id[64];
static pthread_mutex_t g_pres_mu = PTHREAD_MUTEX_INITIALIZER;
__attribute__((weak)) void peanuts_tick(void);   // dm/peanuts: the companion's per-frame tick, as vka_present.c calls it for every shown frame
uint64_t mtl_present(const tex_t *t, double period_s, const int crop[4]) {
    (void)t; (void)crop; RED("presents are dropped (no window)");
    if (peanuts_tick) peanuts_tick();   // a dropped present still counts as shown: the companion runtime starts here and the audio pace follows the game's frames
    pthread_mutex_lock(&g_pres_mu);
    uint64_t now = plat_clock_ns(CLOCK_MONOTONIC), per = period_s > 0 ? (uint64_t)(period_s * 1e9) : 1000000000ull / 60;
    if (g_pres_next_ns > now && g_pres_next_ns - now < 1000000000ull) { plat_wait_until(g_pres_next_ns); now = g_pres_next_ns; }
    g_pres_next_ns = now + per;
    uint64_t n = atomic_fetch_add(&g_pres_n, 1) + 1;
    g_pres_id[n % 64] = n; g_pres_t[n % 64] = now / 1e9;
    pthread_mutex_unlock(&g_pres_mu);
    return n;
}
void mtl_present_wait(uint64_t ticket) { (void)ticket; }
void mtl_present_progress(uint64_t *queued, uint64_t *done) { uint64_t n = atomic_load(&g_pres_n); if (queued) *queued = n; if (done) *done = n; }
double mtl_presented_time(uint64_t n) { pthread_mutex_lock(&g_pres_mu); double t = g_pres_id[n % 64] == n ? g_pres_t[n % 64] : 0; pthread_mutex_unlock(&g_pres_mu); return t; }
uint64_t mtl_drawable_ns_take(void) { return 0; }
int mtl_has_window(void) { return 0; }
int mtl_display_hz(void) { return 0; }
int mtl_fps_target(void) { static int v = -1; if (v < 0) { const char *e = getenv("DM_FPS"); v = e && (atoi(e) == 30 || atoi(e) == 60) ? atoi(e) : 60; } return v; }   // as vka_present.c
int mtl_link_active(void) { return 0; }
int mtl_link_rate(void) { return 0; }
int mtl_link_stalled(void) { return 0; }
int mtl_link_tick(uint64_t n, double *target, double *lead_ms, int *ticks, double *gap_ms) { (void)n; if (target) *target = 0; if (lead_ms) *lead_ms = 0; if (ticks) *ticks = 0; if (gap_ms) *gap_ms = 0; return 0; }
int mtl_link_wait_tick(int vsyncs, uint64_t timeout_ns) { (void)vsyncs; (void)timeout_ns; return 0; }
int mtl_link_wait_ticks(int ticks, uint64_t timeout_ns) { (void)ticks; (void)timeout_ns; return 0; }
int mtl_snap_on(void) { return 0; }
uint64_t mtl_snap_acquire_wait(void) { return 0; }
void dm_gfx_shot_at(long k, const char *path) { (void)k; (void)path; RED(__func__); }
void nvn_cap_present(const tex_t *t, const int crop[4]) { (void)t; (void)crop; }
void nvn_cap_submit(int n, const uint64_t *handles) { (void)n; (void)handles; }

// ---- Memory pools, textures, samplers, programs: nothing on a GPU to keep in step ----
int mtl_addr(uint64_t addr, uint64_t len, void **buf, uint64_t *off) { (void)addr; (void)len; (void)buf; (void)off; return 0; }
void mtl_pool_add(const void *mem, uint64_t size) { (void)mem; (void)size; }
void mtl_pool_del(const void *mem) { (void)mem; }
void mtl_pool_need(const void *addr, uint64_t len, const char *why) { (void)addr; (void)len; (void)why; }
void mtl_pool_place(const void *addr, uint64_t len, const char *why) { (void)addr; (void)len; (void)why; }
void mtl_alias_drop_pool(const void *pool) { (void)pool; }
void mtl_tex_init(const tex_t *t) { (void)t; }
void mtl_tex_release(tex_t *t) { (void)t; }
void mtl_tex_cpu_written(const tex_t *t) { (void)t; }
int mtl_tex_gpu_owned(uint64_t serial) { (void)serial; return 0; }
unsigned mtl_cpu_tex_count(void) { return 0; }
void mtl_xv_window_tex(uint64_t serial) { (void)serial; }
void mtl_reg_tex(int id, const tex_t *t, const view_t *v) { (void)id; (void)t; (void)v; }
void mtl_reg_image(int id, const tex_t *t, const view_t *v) { (void)id; (void)t; (void)v; }
void mtl_reg_samp(int id, const samp_par *p) { (void)id; (void)p; }
void mtl_tex_write_region(const tex_t *t, unsigned level, unsigned layer0, const NVNcopyRegion *r, const uint8_t *src, size_t row, size_t img) {
    (void)t; (void)level; (void)layer0; (void)r; (void)src; (void)row; (void)img;
}
// No GPU copy of the texels: the guest's read gets whatever its buffer held (a phone whose replay has no copy of a texture answers the same way)
void mtl_read_texels(const tex_t *t, unsigned level, unsigned layer0, const NVNcopyRegion *r, uint8_t *dst, size_t row, size_t img) {
    (void)t; (void)level; (void)layer0; (void)r; (void)dst; (void)row; (void)img; RED(__func__);
}
void mtl_prog_prefetch(const prog_t *p) { (void)p; }
void mtl_prog_release(prog_t *p) { (void)p; }

// ---- Statistics: nothing to report ----
double mtl_gpu_ms(uint64_t f) { (void)f; return 0; }
int mtl_gpu_span(uint64_t f, uint64_t *t0, uint64_t *t1) { (void)f; if (t0) *t0 = 0; if (t1) *t1 = 0; return 0; }
void mtl_stats(uint64_t *passes, uint64_t *draws) { if (passes) *passes = 0; if (draws) *draws = 0; }
void mtl_create_stats(uint64_t *lib, uint64_t *pso) { if (lib) *lib = 0; if (pso) *pso = 0; }
void mtl_create_ns(uint64_t *lib_ns, uint64_t *pso_ns) { if (lib_ns) *lib_ns = 0; if (pso_ns) *pso_ns = 0; }
void mtl_hybrid_stats(uint64_t *draws, uint64_t *made, uint64_t *none) { if (draws) *draws = 0; if (made) *made = 0; if (none) *none = 0; }
void mtl_pkg_stats(uint64_t *uploads, uint64_t *reuploads) { if (uploads) *uploads = 0; if (reuploads) *reuploads = 0; }
uint64_t mtl_upload_bytes(void) { return 0; }
uint64_t mtl_upload_ns_take(void) { return 0; }
void mtl_pso_line(char *out, size_t n) { if (n) snprintf(out, n, "none (headless Linux host)"); }

#endif

// ---- Decoders: none without FFmpeg (NXHOST_FFMPEG=OFF; dm/host/linux/av_ffmpeg.c has them otherwise). NULL / -1 are the answers of a phone whose AMediaCodec refuses the
// stream: the movie player skips the track ----
#if !NXHOST_FFMPEG
maac *maac_new(int *rate, int *ch, const uint8_t *asc, int asc_n) { (void)rate; (void)ch; (void)asc; (void)asc_n; RED("AAC decoding"); return NULL; }
void maac_free(maac *m) { (void)m; }
int maac_decode(maac *m, const uint8_t *p, int n, int64_t pts_us, int16_t *out, int max_vals) { (void)m; (void)p; (void)n; (void)pts_us; (void)out; (void)max_vals; return 0; }
mavc *mavc_new(void) { RED("H.264 decoding"); return NULL; }
void mavc_free(mavc *a) { (void)a; }
void mavc_avcc(mavc *a, const uint8_t *p, size_t n) { (void)a; (void)p; (void)n; }
void mavc_param_sets(mavc *a, const uint8_t *p, size_t n) { (void)a; (void)p; (void)n; }
void mavc_set_rgba(mavc *a) { (void)a; }
int mavc_colour(const mavc *a, int *bt709, int *full) { (void)a; (void)bt709; (void)full; return 0; }
int mavc_decode(mavc *a, const uint8_t *p, int n, int64_t pts_us) { (void)a; (void)p; (void)n; (void)pts_us; return -1; }
int mavc_take(mavc *a, int flush, uint8_t *nv12, int w, int h, int64_t *pts_us) { (void)a; (void)flush; (void)nv12; (void)w; (void)h; (void)pts_us; return 0; }
void mavc_drop(mavc *a) { (void)a; }
#endif

// ---- Guest Vulkan (dm/gfx/vk_android/vka_guest.c, a game that draws with its own Vulkan, such as Hades II): Android only for now, so every game draws through the replay ----
int vka_guest_enabled(void) { return 0; }
void *vka_guest_import(const char *name) { (void)name; return NULL; }
