// The glibc platform layer's checks that need no game (linux/host/CMakeLists.txt: nxhost_plat_check runs them; on the device, or under qemu-aarch64 -L /usr/aarch64-linux-gnu):
//   - the guest thread slot at tpidr_el0 + 0x10, read and written the way rewritten guest code does it (mrs; ldr #0x10; key page entry; ldr / str), on the main thread and on
//     8 more at once across a barrier; each new thread reads NULL until it sets its slot; errno still works
//   - a library linked at start-up (initial-exec TLS) and one loaded with dlopen (TLS aligned to 64) neither move nor overwrite the slot
//   - nxhost_plat_test_bad (another thread-local linked first) is caught: plat_linux_slot_placed() is 0 there (--expect-misplaced)
//   - thread IDs; suspending a thread and reading its registers; the guest block at its fixed address; kernel copies; the atomic folder swap
// Exits 0 when all pass. The slot cases come from the first check of this layout on the Thor (glibc 2.43)
#include "dm.h"
#include "plat/plat_guestmap.h"
#include <dlfcn.h>
#include <stdatomic.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

int plat_linux_slot_placed(void);   // plat_linux.c
int lib_tp_touch(int v);            // t_plat_linux_lib.c, linked at start-up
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
static void guest_store(uint64_t entry, uint64_t v) {
    __asm__ volatile("mrs x9, tpidr_el0\n ldr x9, [x9, #0x10]\n str %0, [x9, %1]" :: "r"(v), "r"(entry) : "x9", "memory");
}
static void **tpw(void) { void **t; __asm__ volatile("mrs %0, tpidr_el0" : "=r"(t)); return t; }
// A new thread: its slot word reads NULL before anything sets it, then its own slots hold through guest loads and stores while the others run theirs
static pthread_barrier_t g_bar;
static void *slot_thread(void *arg) {
    uint64_t tag = (uint64_t)(uintptr_t)arg;
    CHECK(plat_linux_slot_placed() && tpw()[2] == NULL && plat_slots_peek() == NULL, "thread %#llx: slot at tpidr_el0 + 0x10, NULL before it is set", (unsigned long long)tag);
    (void)plat_slots();   // the thread's block, as guest_thread_init makes it before the thread runs guest code
    for (unsigned s = 0; s < PLAT_SLOT_N; s++) guest_store(plat_slot_key_entry(s), tag + s);
    errno = 0; strtol("99999999999999999999999", NULL, 10);
    int eok = errno == ERANGE;
    CHECK(lib_tp_touch((int)tag) == (int)tag, "thread %#llx: the start-up library's TLS works", (unsigned long long)tag);
    pthread_barrier_wait(&g_bar);   // all 8 hold their slots at once
    int ok = eok;
    for (unsigned s = 0; s < PLAT_SLOT_N; s++) ok &= guest_load(plat_slot_key_entry(s)) == tag + s;
    CHECK(ok, "thread %#llx: guest stores and loads of its 4 slots, errno", (unsigned long long)tag);
    return NULL;
}
static _Atomic int g_spin_go = 1; static _Atomic pid_t g_spin_tid;
static void *spinner(void *p) {
    (void)p; slot_round("second thread");
    atomic_store(&g_spin_tid, gettid());
    while (atomic_load(&g_spin_go)) __asm__ volatile("" ::: "memory");
    return NULL;
}
int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "--expect-misplaced")) {   // nxhost_plat_test_bad: another thread-local is first on the link line
        if (plat_linux_slot_placed()) { LOG("FAIL a misplaced slot was not caught"); return 1; }
        LOG("ok   a misplaced slot is caught (the run-time check dies with it in nxhost)"); return 0;
    }
    CHECK(plat_linux_slot_placed() && plat_slots_peek() == NULL, "main thread: slot at tpidr_el0 + 0x10, NULL before it is set");
    plat_slots_init();
    slot_round("main thread");
    plat_slot_check(plat_slot_key_entry(PLAT_SLOT_K18));
    guest_store(plat_slot_key_entry(PLAT_SLOT_KTLS), 0x7175);
    CHECK(plat_slots()->slottls == (void *)0x7175, "main thread: a guest store reaches the block");

    // TLS of a library linked at start-up and of one loaded with dlopen (aligned to 64)
    CHECK(lib_tp_touch(42) == 42, "the start-up library's initial-exec TLS works");
    void *h = dlopen(argc > 1 ? argv[1] : "libt_plat_linux_dl.so", RTLD_NOW);
    int (*touch)(int) = h ? (int (*)(int))dlsym(h, "dl_tp_touch") : NULL;
    CHECK(touch && touch(77) == 77, "the dlopen'd library's 64-aligned TLS works (%s)", h ? "loaded" : dlerror());
    CHECK(plat_linux_slot_placed() && plat_slots()->slottls == (void *)0x7175 && guest_load(plat_slot_key_entry(PLAT_SLOT_KTLS)) == 0x7175, "neither library moved or overwrote the slot");

    pthread_barrier_init(&g_bar, NULL, 8);
    pthread_t th[8];
    for (uintptr_t i = 0; i < 8; i++) pthread_create(&th[i], NULL, slot_thread, (void *)(0x10000 * (i + 1)));
    for (int i = 0; i < 8; i++) pthread_join(th[i], NULL);
    CHECK(guest_load(plat_slot_key_entry(PLAT_SLOT_KTLS)) == 0x7175, "main thread: its slot held while 8 threads ran");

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
        // process_vm_writev: qemu-user does not implement it (ENOSYS; reads fall back to a pipe), so a write to a plain local fails there too: skipped then (the device runs it)
        uint64_t v = 0x55, w = 0, probe = 1;
        if (plat_mem_write((uint64_t)(uintptr_t)&probe, &v, 8)) LOG("skip kernel copies: process_vm_writev cannot write a local here (errno %d; qemu-user)", errno);
        else CHECK(!plat_mem_write((uint64_t)(uintptr_t)g + 8, &v, 8) && !plat_mem_read((uint64_t)(uintptr_t)g + 8, &w, 8) && w == 0x55, "kernel copies of a mapped page");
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
