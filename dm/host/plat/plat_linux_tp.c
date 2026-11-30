// The guest thread slot word for an arm64 glibc host (ArmadaOS and other GNU/Linux systems). Link this object first in the host executable.
// Modules rewritten with patch_nso.py --target android read their slot block at [tpidr_el0 + 0x10] (android/PORTING.md "Thread slots"). On Bionic that word is TLS_SLOT_APP.
// On glibc (TLS variant I) tpidr_el0 points at a 16-byte TCB (dtv, private), and the executable's own TLS block starts right after it, at tp + 16 rounded up to the
// block's alignment: the static linker computes every local-exec offset in the executable that way, so the C library cannot place anything else there. This variable is
// the first word of that block when this object is the first with TLS on the link line (.tdata comes before .tbss, and input sections keep link order), the block is
// aligned to at most 16, and the host is the executable itself, not a library it loads. Then [tpidr_el0 + 0x10] is this thread's own word, NULL on every new thread, and
// the android modules run unchanged. plat_linux_tp_ok() checks this at start-up; dm/host/tests/t_linux_tp.c checks the layout, threads and dlopen'd TLS.
#if defined(__linux__) && defined(__aarch64__) && !defined(__ANDROID__)
#include <stdint.h>
__attribute__((section(".tdata"), tls_model("local-exec"), used)) __thread void *plat_linux_tp_slot = 0;
static inline void **plat_linux_tp(void) { void **tp; __asm__ volatile("mrs %0, tpidr_el0" : "=r"(tp)); return tp; }
// 1 when the slot word is at tpidr_el0 + 0x10 on the calling thread, as the rewritten code reads it
int plat_linux_tp_ok(void) { return (uintptr_t)&plat_linux_tp_slot == (uintptr_t)plat_linux_tp() + 0x10; }
#else
#error "plat_linux_tp.c is the arm64 glibc host's"
#endif
