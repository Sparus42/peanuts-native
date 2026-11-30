// nxhost_plat_test_bad: a thread-local linked ahead of plat_linux.c, which pushes the guest thread slot off tpidr_el0 + 0x10 (to + 0x18). plat_linux_slot_placed() must say so
__attribute__((used)) __thread long t_plat_linux_first = 1;
