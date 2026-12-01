// DM_VK_CRUMBS=1: GPU breadcrumbs, to tell which pass or dispatch a GPU hang stopped in when the driver cannot say (no VK_EXT_device_fault: Turnip on msm DRM, whose kernel
// reports only "hangcheck recover"). Before each render pass begins, after it ends, and before each dispatch, the replay records a small buffer update that writes the
// breadcrumb's sequence number into a host-visible slot (slot = number mod NSLOT, so no two updates in flight share an address and no barrier is needed). The CPU keeps what
// each breadcrumb was: the frame, the pass's targets and the shaders of its draws (the first few distinct vertex / pixel pairs), or the dispatch's compute shader. When a hang
// is declared (vka_dev.c hang_declare) the highest number the GPU wrote is the last point it passed: the next breadcrumbs, recorded but never written, name where it stopped.
// Read at device creation; costs one vkCmdUpdateBuffer per pass and per dispatch (none when off).
#if defined(__linux__)   // Android and glibc Linux (linux/host)
#include "vka.h"
#include <stdio.h>
#include <string.h>

enum { NSLOT = 1024, NRING = 4096, NKEYS = 6 };
typedef struct { uint64_t seq, frame; char kind; uint32_t draws, nk; uint64_t vk[NKEYS], pk[NKEYS]; char desc[96]; } crumb;   // kind: 'b' pass begin, 'e' pass end, 'c' dispatch
static crumb g_ring[NRING];
static uint64_t g_seq, g_pass_seq;   // the last breadcrumb recorded; the open pass's begin
static VkBuffer g_buf; static VkDeviceMemory g_mem; static volatile uint64_t *g_map;
static int g_on = -1;
int vka_crumbs_on;   // read by the draw path before each call (set at device creation: vka_crumb_device)
uint64_t vka_frame(void);

static int crumb_init(void) {
    const char *e = getenv("DM_VK_CRUMBS"); g_on = e && atoi(e) > 0;
    if (!g_on) return 0;
    VkBufferCreateInfo bi = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = NSLOT * 8, .usage = VK_BUFFER_USAGE_TRANSFER_DST_BIT};
    if (vk.vkCreateBuffer(V.dev, &bi, NULL, &g_buf)) { g_on = 0; VRED("DM_VK_CRUMBS: no buffer"); return 0; }
    VkMemoryRequirements mr; vk.vkGetBufferMemoryRequirements(V.dev, g_buf, &mr);
    uint32_t t = vka_mem_type(mr.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, 0);
    VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .allocationSize = mr.size, .memoryTypeIndex = t};
    void *m = NULL;
    if (t == UINT32_MAX || vk.vkAllocateMemory(V.dev, &ai, NULL, &g_mem) || vk.vkBindBufferMemory(V.dev, g_buf, g_mem, 0) || vk.vkMapMemory(V.dev, g_mem, 0, VK_WHOLE_SIZE, 0, &m)) {
        VRED("DM_VK_CRUMBS: no host-visible memory for the breadcrumbs"); g_on = 0; return 0;
    }
    g_map = m; memset((void *)g_map, 0, NSLOT * 8);
    VLOG("DM_VK_CRUMBS: GPU breadcrumbs at every pass begin / end and dispatch: a GPU hang names the pass or dispatch it stopped in");
    return 1;
}
void vka_crumb_device(void) { if (g_on < 0) vka_crumbs_on = crumb_init(); }   // vka_dev.c, once the device is made
static crumb *put(VkCommandBuffer cb, char kind) {
    if (g_on <= 0 || !cb) return NULL;
    uint64_t s = ++g_seq; crumb *c = &g_ring[s % NRING];
    memset(c, 0, sizeof *c); c->seq = s; c->frame = vka_frame(); c->kind = kind;
    vk.vkCmdUpdateBuffer(cb, g_buf, (s % NSLOT) * 8, 8, &s);
    return c;
}
void vka_crumb_pass_begin(VkCommandBuffer cb, const char *desc) {
    crumb *c = put(cb, 'b'); if (!c) return;
    snprintf(c->desc, sizeof c->desc, "%s", desc); g_pass_seq = c->seq;
}
void vka_crumb_pass_end(VkCommandBuffer cb) { if (g_on > 0) { put(cb, 'e'); g_pass_seq = 0; } }
void vka_crumb_draw(uint64_t vkey, uint64_t pkey) {
    if (g_on <= 0 || !g_pass_seq) return;
    crumb *c = &g_ring[g_pass_seq % NRING]; if (c->seq != g_pass_seq) return;
    c->draws++;
    for (uint32_t i = 0; i < c->nk; i++) if (c->vk[i] == vkey && c->pk[i] == pkey) return;
    if (c->nk < NKEYS) { c->vk[c->nk] = vkey; c->pk[c->nk] = pkey; c->nk++; }
}
void vka_crumb_dispatch(VkCommandBuffer cb, uint64_t key, int x, int y, int z, int ind) {
    crumb *c = put(cb, 'c'); if (!c) return;
    c->vk[0] = key; c->nk = 1;
    if (ind) snprintf(c->desc, sizeof c->desc, "indirect"); else snprintf(c->desc, sizeof c->desc, "groups %d,%d,%d", x, y, z);
}
static void line(const crumb *c, const char *tag) {
    char k[NKEYS * 40] = ""; size_t n = 0;
    for (uint32_t i = 0; i < c->nk && n < sizeof k; i++)
        n += (size_t)snprintf(k + n, sizeof k - n, c->kind == 'c' ? " %016llx" : " %016llx/%016llx", (unsigned long long)c->vk[i], (unsigned long long)c->pk[i]);
    const char *what = c->kind == 'b' ? "pass begin" : c->kind == 'e' ? "pass end" : "dispatch";
    if (c->kind == 'b') VRED("GPU hang: %s breadcrumb %llu (frame %llu): %s %s, %u draws; vertex/pixel shaders%s%s", tag, (unsigned long long)c->seq, (unsigned long long)c->frame, what,
                             c->desc, c->draws, k, c->draws && c->nk == NKEYS ? " …" : "");
    else if (c->kind == 'c') VRED("GPU hang: %s breadcrumb %llu (frame %llu): %s %s, compute shader%s", tag, (unsigned long long)c->seq, (unsigned long long)c->frame, what, c->desc, k);
    else VRED("GPU hang: %s breadcrumb %llu (frame %llu): %s", tag, (unsigned long long)c->seq, (unsigned long long)c->frame, what);
}
// After a hang: the last breadcrumb the GPU wrote and what came after it (where it stopped), and the pass that was open
void vka_crumb_hang_report(void) {
    if (g_on <= 0 || !g_map) return;
    uint64_t top = 0; for (int i = 0; i < NSLOT; i++) if (g_map[i] > top) top = g_map[i];
    uint64_t rec = g_seq;
    VRED("GPU hang: breadcrumbs: the GPU wrote up to %llu of %llu recorded", (unsigned long long)top, (unsigned long long)rec);
    if (!top || rec - top >= NRING) return;
    // the pass the GPU was in: the last begin at or before top, unless an end came after it
    for (uint64_t s = top, n = 0; s && n < 512 && rec - s < NRING; s--, n++) {
        const crumb *c = &g_ring[s % NRING]; if (c->seq != s) break;
        if (c->kind == 'e') break;
        if (c->kind == 'b') { line(c, "inside pass:"); break; }
    }
    line(&g_ring[top % NRING], "last written:");
    for (uint64_t s = top + 1; s <= rec && s <= top + 4; s++) { const crumb *c = &g_ring[s % NRING]; if (c->seq == s) line(c, s == top + 1 ? "next (not reached):" : "then:"); }
}
#endif
