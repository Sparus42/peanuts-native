"""Getting a game a pack: copying the one the Android app made under Lepton (read only there), or building one here."""
import os
import shutil

from . import pack as packmod


class PrepareError(Exception):
    pass


def adopt(tid, dirs, lepton, log=print):
    """Copies Lepton's pack of tid into the data folder's packs/<tid> (a pack there is replaced only once the copy is whole). Returns the Pack"""
    tid = tid.upper()
    if lepton is None:
        raise PrepareError('Lepton\'s Peanuts data was not found')
    src = lepton.pack(tid)
    if packmod.find(src) is None:
        raise PrepareError(f'Lepton has no usable pack for {tid} ({src})')
    dest = dirs.pack(tid)
    tmp = dest.with_name(dest.name + '.partial')
    shutil.rmtree(tmp, ignore_errors=True)
    dirs.packs.mkdir(parents=True, exist_ok=True)
    log(f'copying {src} to {dest}')
    shutil.copytree(src, tmp, symlinks=True)
    if packmod.find(tmp) is None:
        shutil.rmtree(tmp, ignore_errors=True)
        raise PrepareError(f'the copy of {src} is not a whole pack')
    old = dest.with_name(dest.name + '.replaced')
    if dest.exists():
        shutil.rmtree(old, ignore_errors=True)
        os.replace(dest, old)
    os.replace(tmp, dest)
    shutil.rmtree(old, ignore_errors=True)
    return packmod.Pack(dest)
