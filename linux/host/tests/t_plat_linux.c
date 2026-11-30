// The glibc platform layer's checks that need no game (linux/host/CMakeLists.txt: nxhost_plat_test; run on the device, or under qemu-aarch64 -L /usr/aarch64-linux-gnu):
// the guest thread slot at tpidr_el0 + 0x10 read the way rewritten guest code reads it, on the main thread and on another thread; thread IDs; suspending a thread and reading
// its registers; the guest block at its fixed address; the atomic folder swap. Exits 0 when all pass
#include "dm.h"
#include "plat/plat_guestmap.h"
#include <stdatomic.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static int g_fail;
#define CHECK(c, ...) do { if (c) LOG("ok   " __VA_ARGS__); else { LOG("FAIL " __VA_ARGS__); g_fail = 1; } } while (0)

// What patch_nso.py --target android emits for a slot read: x = [[tpidr_el0 + 0x10] + entry]
static uint64_t guest_load(uint64_t entry) {
    uint64_t v;
    __asm__ volatile("mrs %0, tpidr_el0\n ldr %0, [%0, #0x10]\n ldr %0, [%0, %1]" : "=&r"(v) : "r"(entry) : "memory");
    return v;
}
static void slot_round(const char *who) {
    for (unsigned s = 0; s < PLAT_SLOT_N; s++) {
        uint64_t want = 0x1000u * (s + 1) + (uint64_t)gettid();
        void **p = &((void **)plat_slots())[s]; *p = (void *)want;
        CHECK(guest_load(plat_slot_key_entry(s)) == want, "%s: slot %u read through tpidr_el0 + 0x10", who, s);
    }
    dm_slot_set(18, (void *)0x1818);
    CHECK(dm_slot_get(18) == (void *)0x1818 && guest_load(plat_slot_key_entry(PLAT_SLOT_K18)) == 0x1818, "%s: dm_slot_set / dm_slot_get agree with the guest's load", who);
}
static _Atomic int g_spin_go = 1; static _Atomic pid_t g_spin_tid;
static void *spinner(void *p) {
    (void)p; slot_round("second thread");
    atomic_store(&g_spin_tid, gettid());
    while (atomic_load(&g_spin_go)) __asm__ volatile("" ::: "memory");
    return NULL;
}
int main(void) {
    plat_slots_init();
    slot_round("main thread");
    plat_slot_check(plat_slot_key_entry(PLAT_SLOT_K18));
    CHECK(plat_thread_of(pthread_self()) == (plat_thread_t)gettid() && plat_thread_self() == (plat_thread_t)gettid(), "thread IDs of this thread");

    pthread_t t; pthread_create(&t, NULL, spinner, NULL);
    while (!atomic_load(&g_spin_tid)) usleep(1000);
    plat_thread_t ot = plat_thread_of(t);
    CHECK(ot == (plat_thread_t)atomic_load(&g_spin_tid) || ot == 0, "thread ID of another thread (%lu; 0 = glibc without pthread_gettid_np)", (unsigned long)ot);
    plat_thread_t st = (plat_thread_t)atomic_load(&g_spin_tid);
    if (!plat_thread_suspend(st)) {
        plat_regs_t r; int got = plat_thread_get_regs(st, &r);
        plat_thread_resume(st);
        CHECK(!got && r.pc && r.sp, "suspend and read registers of another thread (pc %#llx sp %#llx)", (unsigned long long)r.pc, (unsigned long long)r.sp);
    } else CHECK(0, "suspend another thread");
    CHECK(plat_thread_run_state(st) > 0, "run state of another thread");
    atomic_store(&g_spin_go, 0); pthread_join(t, NULL);

    uint64_t top, size; plat_thread_stack(&top, &size);
    CHECK(size > 0 && top > (uint64_t)(uintptr_t)&top && (uint64_t)(uintptr_t)&top >= top - size, "this thread's stack range holds a local (%#llx + %#llx)", (unsigned long long)(top - size), (unsigned long long)size);

    size_t gsz = 64ull << 30; void *g = plat_mem_reserve(gsz);
    CHECK(g == (void *)0x4000000000ull, "guest block at 0x4000000000 (got %p)", g);
    if (g) {
        void *m = mmap(g, 0x10000, PROT_READ | PROT_WRITE, PLAT_GUEST_MAP | MAP_FIXED, -1, 0);
        CHECK(m == g, "fixed map inside the guest block");
        // process_vm_readv / writev: qemu-user passes them to the host kernel with guest addresses, so these two fail there and pass on the device
        uint64_t v = 0x55, w = 0; CHECK(!plat_mem_write((uint64_t)(uintptr_t)g + 8, &v, 8) && !plat_mem_read((uint64_t)(uintptr_t)g + 8, &w, 8) && w == 0x55, "kernel copies of a mapped page");
        CHECK(plat_mem_read((uint64_t)(uintptr_t)g + 0x20000, &w, 8) != 0, "kernel copy of an unmapped page fails");
        uint64_t s0, s1; int pr; CHECK(!plat_mem_region((uint64_t)(uintptr_t)g, &s0, &s1, &pr) && s0 == (uint64_t)(uintptr_t)g && (pr & PROT_WRITE), "region of the mapped page");
        munmap(g, gsz);
    }

    char base[] = "/tmp/nxplatXXXXXX"; if (!mkdtemp(base)) { LOG("FAIL mkdtemp"); return 1; }
    char a[256], b[256], fa[300], fb[300];
    snprintf(a, sizeof a, "%s/save.new", base); snprintf(b, sizeof b, "%s/save", base); mkdir(a, 0700); mkdir(b, 0700);
    snprintf(fa, sizeof fa, "%s/x", a); snprintf(fb, sizeof fb, "%s/x", b);
    FILE *f = fopen(fa, "w"); fputs("new", f); fclose(f); f = fopen(fb, "w"); fputs("old", f); fclose(f);
    char got[8] = ""; CHECK(!plat_rename_swap(a, b) && (f = fopen(fb, "r")) && fgets(got, sizeof got, f) && !strcmp(got, "new"), "folder swap"); if (f) fclose(f);

    char model[128] = "?"; plat_device_model(model, sizeof model); LOG("device model: '%s'", model);
    LOG("%s", g_fail ? "SOME CHECKS FAILED" : "all checks passed");
    return g_fail;
}
