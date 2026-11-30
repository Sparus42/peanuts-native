#!/usr/bin/env python3
"""Build-time check of the Linux host's guest thread slot (dm/host/plat/plat_linux.c, "Guest thread slots"): in the linked executable, g_tls_app must be at offset 0 of
the TLS segment and PT_TLS aligned to 16 or less, so glibc places it at tpidr_el0 + 0x10. Reads the ELF itself (no readelf needed). Usage: check_tls.py <executable>"""
import struct, sys


def check(path, sym='g_tls_app'):
    d = open(path, 'rb').read()
    if d[:4] != b'\x7fELF' or d[4] != 2 or d[5] != 1: return f'{path}: not a 64-bit little-endian ELF'
    e_phoff, e_shoff = struct.unpack_from('<QQ', d, 0x20)
    e_phentsize, e_phnum, e_shentsize, e_shnum = struct.unpack_from('<HHHH', d, 0x36)
    tls = [struct.unpack_from('<IIQQQQQQ', d, e_phoff + i * e_phentsize) for i in range(e_phnum)]
    tls = [p for p in tls if p[0] == 7]   # PT_TLS
    if len(tls) != 1: return f'{path}: {len(tls)} PT_TLS segments, expected 1'
    if tls[0][7] > 16: return f'{path}: PT_TLS is aligned to {tls[0][7]}: glibc then puts the executable\'s TLS block past tpidr_el0 + 0x10 (keep every thread-local aligned to 16 or less)'
    secs = [struct.unpack_from('<IIQQQQIIQQ', d, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    for s in secs:
        if s[1] != 2: continue   # SHT_SYMTAB
        strtab = secs[s[6]]; off, size, ent = s[4], s[5], s[9]
        for o in range(off, off + size, ent):
            st_name, st_info, _, _, st_value, _ = struct.unpack_from('<IBBHQQ', d, o)
            n = d[strtab[4] + st_name:d.index(b'\0', strtab[4] + st_name)].decode()
            if n == sym and st_info & 0xf == 6:   # STT_TLS
                return None if st_value == 0 else f'{path}: {sym} is at TLS offset {st_value:#x}, not 0: another thread-local was linked first (plat_linux.c must be the first source)'
        return f'{path}: no thread-local {sym} in the symbol table'
    return f'{path}: no symbol table (do not strip before this check)'


if __name__ == '__main__':
    err = check(sys.argv[1])
    if err: sys.exit('check_tls.py: ' + err)
    print(f'check_tls.py: {sys.argv[1]}: g_tls_app at tpidr_el0 + 0x10')
