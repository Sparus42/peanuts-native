// t_linux_tp_bad: a TLS variable linked ahead of plat_linux_tp.c, which pushes the slot word off tpidr_el0 + 0x10 (plat_linux_tp_ok() must say so)
__attribute__((used)) __thread long t_linux_tp_first = 1;
