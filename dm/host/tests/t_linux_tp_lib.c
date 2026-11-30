// t_linux_tp: TLS in libraries the host loads. Built twice: t_linux_tp_lib.so (linked at start-up, initial-exec TLS in the static block after the executable's) and
// t_linux_tp_dl.so (DL_TP: dlopen'd, general-dynamic TLS aligned to 64)
#ifdef DL_TP
static _Alignas(64) __thread int dl_v[16] = {1};
int dl_tp_touch(int v) { dl_v[3] = v; return dl_v[3] + dl_v[0] - 1; }
#else
__attribute__((tls_model("initial-exec"))) static __thread int lib_v[4] = {1};
int lib_tp_touch(int v) { lib_v[2] = v; return lib_v[2] + lib_v[0] - 1; }
#endif
