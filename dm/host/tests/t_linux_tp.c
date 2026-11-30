// The guest thread slot word on an arm64 glibc host (dm/host/plat/plat_linux_tp.c): built and run by `make -C dm/host/tests linux-tp` (an aarch64-linux-gnu compiler; on an
// x86 machine qemu-aarch64 runs it). Checks, as the rewritten code (patch_nso.py --target android) reaches its slots:
//   - plat_linux_tp_slot is at tpidr_el0 + 0x10 on the main thread and on every new thread, and reads NULL on a new thread until the thread sets it
//   - the rewritten sequence mrs xT, tpidr_el0; ldr xT, [xT, #0x10]; adrp/ldr key page entry; add; ldr reaches each of the four slots
//   - a library loaded at start-up and one loaded with dlopen, each with TLS of its own (one aligned to 64), move nothing: the slot keeps its place and value,
//     and their TLS and errno still work
//   - built with another TLS object linked first (t_linux_tp_bad), plat_linux_tp_ok() reports the misplacement instead of the host running with the wrong word
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern __thread void *plat_linux_tp_slot;
int plat_linux_tp_ok(void);
int lib_tp_touch(int v);   // t_linux_tp_lib.c, linked at start-up

typedef struct { void *slot18, *slottls, *slottlr, *slotgate; } plat_slots_t;   // = plat.h
static uint64_t key_page[4] = {0, 8, 0x10, 0x18};                               // plat_slot_key_entry on android: the slot's offset in plat_slots_t
static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void **tp(void) { void **t; __asm__ volatile("mrs %0, tpidr_el0" : "=r"(t)); return t; }
// What patch_nso.py emits (emit_tp, then the key page tail) to read slot idx
static void *guest_read(unsigned idx) {
    void *v;
    __asm__ volatile("mrs x9, tpidr_el0\n\tldr x9, [x9, #0x10]\n\tldr x10, [%1, %2, lsl #3]\n\tadd x9, x9, x10\n\tldr %0, [x9]"
                     : "=r"(v) : "r"(key_page), "r"((uint64_t)idx) : "x9", "x10", "memory");
    return v;
}
static void guest_write(unsigned idx, void *v) {
    __asm__ volatile("mrs x9, tpidr_el0\n\tldr x9, [x9, #0x10]\n\tldr x10, [%1, %2, lsl #3]\n\tadd x9, x9, x10\n\tstr %0, [x9]"
                     :: "r"(v), "r"(key_page), "r"((uint64_t)idx) : "x9", "x10", "memory");
}

static void check_thread(const char *who, uintptr_t tag) {
    CHECK(plat_linux_tp_ok(), "%s: slot at %p, tpidr_el0 + 0x10 = %p", who, (void *)&plat_linux_tp_slot, (void *)(tp() + 2));
    CHECK(tp()[2] == NULL, "%s: a fresh thread's slot word reads %p", who, tp()[2]);
    plat_slots_t *s = calloc(1, sizeof *s);
    plat_linux_tp_slot = s;
    CHECK(tp()[2] == s, "%s: the word at tpidr_el0 + 0x10 is not the slot", who);
    for (unsigned i = 0; i < 4; i++) ((void **)s)[i] = (void *)(tag + i);
    for (unsigned i = 0; i < 4; i++) CHECK(guest_read(i) == (void *)(tag + i), "%s: slot %u reads %p", who, i, guest_read(i));
    guest_write(1, (void *)(tag + 0x100));
    CHECK(s->slottls == (void *)(tag + 0x100), "%s: a guest write to KTLS did not reach the block", who);
    errno = 0; strtol("99999999999999999999999", NULL, 10);
    CHECK(errno == ERANGE, "%s: errno does not work", who);
    CHECK(lib_tp_touch((int)tag) == (int)tag, "%s: the start-up library's TLS does not work", who);
    CHECK(plat_linux_tp_slot == s, "%s: the slot changed under the library's TLS", who);
}

static pthread_barrier_t g_bar;
static void *thread_main(void *arg) {
    check_thread("thread", (uintptr_t)arg);
    pthread_barrier_wait(&g_bar);   // all threads hold their slots at once
    CHECK(guest_read(0) == arg, "thread %#lx: slot K18 changed while the others ran", (unsigned long)(uintptr_t)arg);
    free(plat_linux_tp_slot); plat_linux_tp_slot = NULL;
    return NULL;
}

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "--expect-misplaced")) {   // t_linux_tp_bad: another TLS object is first on the link line
        if (plat_linux_tp_ok()) { printf("FAIL: plat_linux_tp_ok() missed a slot at tpidr_el0 + %#lx\n", (unsigned long)((uintptr_t)&plat_linux_tp_slot - (uintptr_t)tp())); return 1; }
        printf("t_linux_tp_bad: misplaced slot (tpidr_el0 + %#lx) detected\n", (unsigned long)((uintptr_t)&plat_linux_tp_slot - (uintptr_t)tp()));
        return 0;
    }
    check_thread("main", 0x5000);
    // a library loaded now, with TLS aligned to 64: dynamic TLS or the static surplus, never the executable's block
    void *h = dlopen(argc > 1 ? argv[1] : "./t_linux_tp_dl.so", RTLD_NOW);
    CHECK(h != NULL, "dlopen: %s", dlerror());
    if (h) {
        int (*touch)(int) = (int (*)(int))dlsym(h, "dl_tp_touch");
        CHECK(touch && touch(77) == 77, "the dlopen'd library's TLS does not work");
        CHECK(plat_linux_tp_ok() && guest_read(0) == (void *)0x5000, "the dlopen'd library moved or overwrote the slot");
    }
    pthread_barrier_init(&g_bar, NULL, 8);
    pthread_t t[8];
    for (uintptr_t i = 0; i < 8; i++) pthread_create(&t[i], NULL, thread_main, (void *)(0x10000 * (i + 1)));
    for (int i = 0; i < 8; i++) pthread_join(t[i], NULL);
    CHECK(guest_read(0) == (void *)0x5000, "the main thread's slot changed while the threads ran");
    printf(fails ? "t_linux_tp: %d failures\n" : "t_linux_tp: ok (slot at tpidr_el0 + 0x10, 9 threads, start-up and dlopen'd TLS)\n", fails);
    return fails != 0;
}
