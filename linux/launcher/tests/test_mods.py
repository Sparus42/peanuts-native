"""Tests of a game's mods on Linux (peanuts_linux/mods.py): installing, the order, the romfs overlay, .pchtxt patches and the build with code mods.
python3 -m unittest discover linux/launcher/tests (no device, no podman)."""
import os
import struct
import sys
import unittest
import zipfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_launcher import TID, Fixture, make_pack  # noqa: E402
from peanuts_linux import library, mods, pack, prepare, run  # noqa: E402

BID = '0123456789ABCDEF0123456789ABCDEF'


def npdm(program_id):
    b = bytearray(0x200)
    b[0:4] = b'META'
    struct.pack_into('<I', b, 0x70, 0x80)
    b[0x80:0x84] = b'ACI0'
    struct.pack_into('<Q', b, 0x90, program_id)
    return bytes(b)


def tree(base, files):
    for rel, data in files.items():
        f = Path(base) / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data if isinstance(data, bytes) else data.encode())
    return Path(base)


def zipped(path, files):
    with zipfile.ZipFile(path, 'w') as z:
        for rel, data in files.items():
            z.writestr(rel, data)
    return Path(path)


PCHTXT = '''@nsobid-0123456789ABCDEF0123456789ABCDEF00000000

@flag offset_shift 0x100
# 60 fps
@enabled
00001000 1F2003D5
00002000 "ab\\n"
@disabled
00003000 FFFFFFFF

@little-endian
@enabled
00004000 01020304
@stop
@enabled
00005000 AAAA
'''


class TestPchtxt(unittest.TestCase):
    def test_ips32(self):
        bid, ips = mods.pchtxt_to_ips(PCHTXT)
        self.assertEqual(bid, '0123456789ABCDEF0123456789ABCDEF00000000')
        self.assertEqual(ips[:5], b'IPS32')
        self.assertEqual(ips[-4:], b'EEOF')
        recs, i = [], 5
        while ips[i:i + 4] != b'EEOF':
            off, n = struct.unpack_from('>IH', ips, i)
            recs.append((off, ips[i + 6:i + 6 + n]))
            i += 6 + n
        # the shift added, the disabled patch and what follows @stop left out, little-endian values reversed
        self.assertEqual(recs, [(0x1100, bytes.fromhex('1F2003D5')), (0x2100, b'ab\n'), (0x4100, bytes.fromhex('04030201'))])

    def test_needs_build(self):
        with self.assertRaises(mods.ModError):
            mods.pchtxt_to_ips('@enabled\n00001000 00\n')

    def test_patch_tool_reads_it(self):
        sys.path.insert(0, str(HERE.parents[2] / 'dm/tools'))
        import ips
        _, data = mods.pchtxt_to_ips(PCHTXT)
        self.assertEqual(len(ips.parse(data)), 3)   # the patch tool the build applies it with reads it


class ModFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.packdir = make_pack(self.dirs.pack(TID), 'Super Mario 3D World.nup', shaders=library.chain_version())
        with open(self.packdir / 'pack.tsv', 'a') as f:
            f.write(f'build\tmain={BID}\nbuild\tsdk=FEDCBA9876543210\n')
        for m in ('main', 'sdk'):
            (self.packdir / f'{m}.android.key').write_text('k')
        self.src = self.root / 'src'
        self.log = lambda m: None

    def game(self):
        return library.scan(self.settings, self.dirs, None)[TID]

    def install(self, src):
        return mods.install(self.dirs, TID, src, pack.find(self.packdir), log=self.log)


class TestInstall(ModFixture):
    def test_layouts(self):
        # a mod folder in a zip with its own folder: named after it
        m = self.install(zipped(self.root / 'a.zip', {'Big Heads/romfs/Data/x.bin': 'x', '__MACOSX/._x': ''}))
        self.assertEqual((m.name, m.kind), ('Big Heads', mods.KIND_FILES))
        self.assertTrue((m.romfs / 'Data/x.bin').is_file())
        # Atmosphère, with patches beside: a code mod, named after the zip
        m = self.install(zipped(self.root / 'Fast.zip', {f'atmosphere/contents/{TID}/romfs/y.bin': 'y',
                                                          f'atmosphere/exefs_patches/fast/{BID}.ips': b'PATCHEOF'}))
        self.assertEqual((m.name, m.kind), ('Fast', mods.KIND_CODE))
        self.assertTrue((m.exefs_patches / 'fast' / f'{BID}.ips').is_file())
        # yuzu's load/<title ID>/<mod>/
        m = self.install(tree(self.src / 'yuzu', {f'load/{TID}/Cheaty/cheats/{BID[:16]}.txt': '[x]'}))
        self.assertEqual(m.name, 'Cheaty')
        self.assertTrue(m.has_cheats())
        # a .pchtxt alone
        f = self.root / '60fps.pchtxt'
        f.write_text(PCHTXT.replace('0123456789ABCDEF0123456789ABCDEF00000000', BID))
        m = self.install(f)
        self.assertEqual((m.name, m.kind), ('60fps', mods.KIND_CODE))
        self.assertEqual([x.folder for x in mods.listing(self.dirs, TID)], ['Big Heads', 'Fast', 'Cheaty', '60fps'])
        # the same name again
        m = self.install(zipped(self.root / 'b.zip', {'Big Heads/romfs/z.bin': 'z'}))
        self.assertEqual(m.folder, 'Big Heads (2)')

    def test_refused(self):
        other = '0100000000010000'
        for files, says in (({f'atmosphere/contents/{other}/romfs/a': 'a'}, other),
                            ({f'{other}/Mod/romfs/a': 'a'}, other),
                            ({'Mod/exefs/main.npdm': npdm(int(other, 16)), 'Mod/exefs/main': 'm'}, other),
                            ({'Mod/exefs_patches/p/AAAAAAAAAAAAAAAA.ips': b'PATCHEOF'}, 'another version'),
                            ({'A/romfs/a': 'a', 'B/romfs/b': 'b'}, 'several mods'),
                            ({'readme.txt': 'hi'}, 'No romfs')):
            with self.subTest(says):
                with self.assertRaises(mods.ModError) as e:
                    self.install(zipped(self.root / 'x.zip', files))
                self.assertIn(says, str(e.exception))
        self.assertEqual(mods.listing(self.dirs, TID), [])
        self.assertEqual([p.name for p in mods.root(self.dirs, TID).iterdir()], [])   # nothing left behind

    def test_unsafe_zip(self):
        with self.assertRaises(mods.ModError):
            self.install(zipped(self.root / 'evil.zip', {'../escape/romfs/a': 'a'}))
        self.assertFalse((self.root / 'data/mods/escape').exists())


ADDON2 = f'{int(TID, 16) + 0x1002:016X}'   # the game's add-on 2


class TestAddOnsAndCard(ModFixture):
    def test_layouts(self):
        self.assertEqual((mods.add_on_index(ADDON2, TID), mods.add_on_index(TID, TID), mods.add_on_index('0100000000011002', TID)), (2, 0, 0))
        # Atmosphère: the game's files, an add-on's, and the SD card folders beside atmosphere/ (with a plugin: a code mod)
        m = self.install(zipped(self.root / 'Cobalt.zip', {f'atmosphere/contents/{TID}/romfs/a': 'a', f'atmosphere/contents/{ADDON2}/romfs/b': 'b',
                                                            'engage/mods/x/plugin.nro': 'NRO', 'switch/app.nro': 'hb', '__MACOSX/._x': ''}))
        self.assertEqual(m.add_ons(), [2])
        self.assertTrue((m.add_on_romfs(2) / 'b').is_file())
        self.assertTrue((m.sdcard / 'engage/mods/x/plugin.nro').is_file())
        self.assertEqual([f.name for f in m.nros()], ['plugin.nro'])    # not the homebrew app in switch/
        self.assertEqual(m.kind, mods.KIND_CODE)
        # files for an add-on alone, Ryujinx layout: named after the mod folder
        m = self.install(zipped(self.root / 'x.zip', {f'mods/contents/{ADDON2}/Hats/romfs/c': 'c'}))
        self.assertEqual((m.name, m.add_ons(), m.kind), ('Hats', [2], mods.KIND_FILES))
        # an SD card's root alone (a mod for a mod with code)
        m = self.install(zipped(self.root / 'Lyn.zip', {'engage/mods/lyn/data.bin': 'd'}))
        self.assertEqual((m.name, m.has_sdcard(), m.kind), ('Lyn', True, mods.KIND_FILES))
        # Skyline's plugins in romfs: code
        m = self.install(tree(self.src / 'Sky', {'romfs/skyline/plugins/libx.nro': 'n'}))
        self.assertEqual(m.kind, mods.KIND_CODE)

    def test_overlays(self):
        a = self.install(tree(self.src / 'A', {f'{ADDON2}/romfs/x': 'x', 'romfs/f': 'f'}))
        b = self.install(tree(self.src / 'B', {'aoc/2/romfs/y': 'y', 'aoc/3/romfs/z': 'z'}))   # a folder put there by Peanuts' own layout
        c = self.install(zipped(self.root / 'C.zip', {'card/z': 'z'}))
        ms = mods.listing(self.dirs, TID)
        self.assertEqual(mods.add_on_overlays(ms), {2: f'{a.add_on_romfs(2)}:{b.add_on_romfs(2)}', 3: str(b.add_on_romfs(3))})
        self.assertEqual(mods.sdcard_overlay(ms), str(c.sdcard))
        hd = self.dirs.host / 'abc'
        (hd / 'profiles').mkdir(parents=True)
        (hd / 'profiles' / f'{TID}.profile.bin').write_bytes(b'p')
        argv, env, _ = run.environment(self.game(), self.settings, self.dirs, None, hd, log=self.log, prepare=False)
        self.assertEqual((env['DM_AOC_OVERLAY_2'], env['DM_AOC_OVERLAY_3'], env['DM_SDCARD_OVERLAY']),
                         (mods.add_on_overlays(ms)[2], mods.add_on_overlays(ms)[3], str(c.sdcard)))
        self.assertEqual(env['DM_SDCARD'], str(self.dirs.root / 'sdcard' / TID))
        self.assertNotIn('DM_VK_SHLIB_MODS', env)

    def test_nro_build_args(self):
        self.install(zipped(self.root / 'Cobalt.zip', {'engage/mods/x/plugin.nro': 'NRO', f'atmosphere/contents/{TID}/romfs/a': 'a'}))
        seen = {}

        def fake_build(game, settings, dirs, log, jobs, out, pack_args=(), env=None, try_updates=False):
            seen['args'] = list(pack_args)
            return pack.Pack(out)
        with mock.patch.object(prepare, '_container_build', fake_build):
            mods.build_variant(self.game(), self.settings, self.dirs, log=self.log)
        self.assertEqual(seen['args'][-2:], ['--mod-nro', f'/data/mods/{TID}/Cobalt/sdcard/engage/mods/x/plugin.nro'])


class TestModShaders(ModFixture):
    def test_translate(self):
        chain = library.chain_version()
        files = self.install(tree(self.src / 'Files', {'romfs/f': 'f'}))
        self.install(tree(self.src / 'Card', {'cheats/x.txt': 'c'}))   # no files: nothing to translate
        g = self.game()
        self.assertEqual((g.state, g.mod_shaders_todo), (library.READY, ['Files']))
        scripts = []

        def fake_run(dirs, script, log, jobs=None):
            scripts.append(script)
            d = mods.shaders_dir(files, chain)
            d.mkdir(parents=True)
            (d / mods.SHADER_LIB).write_bytes(b'lib')
        with mock.patch.object(prepare, 'container_run', fake_run):
            said = mods.bring_up_to_date(g, self.settings, self.dirs, log=self.log)
        self.assertEqual(said, 'shaders of 1 mod translated')
        self.assertIn(f'mod_shaders.py /data/mods/{TID}/Files/romfs /data/packs/{TID}/', scripts[0])
        self.assertIn(f'/data/mods/{TID}/Files/shaders', scripts[0])
        g = self.game()
        self.assertEqual(g.mod_shaders_todo, [])
        hd = self.dirs.host / 'abc'
        (hd / 'profiles').mkdir(parents=True)
        (hd / 'profiles' / f'{TID}.profile.bin').write_bytes(b'p')
        _, env, _ = run.environment(g, self.settings, self.dirs, None, hd, log=self.log, prepare=False)
        self.assertEqual(env['DM_VK_SHLIB_MODS'], str(mods.shader_lib(files, chain)))
        # a mod the tool fails on is marked and not asked again at this version
        other = self.install(tree(self.src / 'Other', {'romfs/g': 'g'}))

        def failing(dirs, script, log, jobs=None):
            raise RuntimeError('boom')
        with mock.patch.object(prepare, 'container_run', failing):
            said = mods.bring_up_to_date(self.game(), self.settings, self.dirs, log=self.log)
        self.assertIn('Other could not be translated', said)
        self.assertTrue((mods.shaders_dir(other, chain) / mods.SHADERS_FAILED).is_file())
        self.assertEqual(self.game().mod_shaders_todo, [])


class TestOrder(ModFixture):
    def test_order_switches_remove(self):
        for n in ('A', 'B', 'C'):
            self.install(tree(self.src / n, {'romfs/f': n}))
        tree(mods.root(self.dirs, TID) / 'Loose', {'romfs/f': 'L'})   # put there by hand: on, last
        names = lambda: [m.folder for m in mods.listing(self.dirs, TID)]
        self.assertEqual(names(), ['A', 'B', 'C', 'Loose'])
        mods.move(self.dirs, TID, 'C', -1)
        mods.move(self.dirs, TID, 'Loose', -10)
        self.assertEqual(names(), ['Loose', 'A', 'C', 'B'])
        mods.set_enabled(self.dirs, TID, 'A', False)
        ms = mods.listing(self.dirs, TID)
        self.assertEqual(mods.romfs_overlay(ms), ':'.join(str(mods.root(self.dirs, TID) / n / 'romfs') for n in ('Loose', 'C', 'B')))
        mods.remove(self.dirs, TID, 'C', log=self.log)
        self.assertEqual(names(), ['Loose', 'A', 'B'])


class TestCodeMods(ModFixture):
    def test_plan(self):
        a = mods.Mod(tree(self.src / 'a', {'exefs/subsdk1': 'x', 'exefs/main.npdm': 'n', f'exefs/{BID}.ips': b'PATCHEOF'}))
        b = mods.Mod(tree(self.src / 'b', {'exefs/subsdk1': 'y', 'exefs/main': 'm', 'exefs_patches/s/1.ips': b'PATCHEOF'}))
        modules, source, patches, pch, nros = mods.plan(['main', 'subsdk0', 'sdk'], [a, b])
        self.assertEqual(modules, ['main', 'subsdk0', 'subsdk1', 'sdk'])
        self.assertEqual({k: v.folder for k, v in source.items()}, {'subsdk1': 'a', 'main': 'b'})
        self.assertEqual(patches, [a.exefs, b.exefs_patches / 's'])
        many = mods.Mod(tree(self.src / 'c', {f'exefs/subsdk{i}': 'x' for i in range(9)}))
        with self.assertRaises(mods.ModError):
            mods.plan(['main', 'sdk'], [many])

    def test_variant(self):
        files = self.install(tree(self.src / 'Files', {'romfs/f': 'f'}))
        code = self.install(tree(self.src / 'Code', {'romfs/g': 'g', f'exefs_patches/p/{BID}.ips': b'PATCHEOF'}))
        g = self.game()
        self.assertEqual(g.state, library.NEEDS_MOD_BUILD)
        self.assertIn(g.state, library.IN_STEAM)
        self.assertIsNone(g.play_pack)
        with self.assertRaises(run.RunError):
            run.environment(g, self.settings, self.dirs, None, self.dirs.host / 'none', log=self.log, prepare=False)
        seen = {}

        def fake_build(game, settings, dirs, log, jobs, out, pack_args=(), env=None, try_updates=False):
            seen['args'], seen['out'] = list(pack_args), out
            self.assertTrue((out / 'main.patched.bin').is_file())       # the game's own modules, so only changed ones are rewritten
            self.assertFalse((out / 'shaders').exists())                # the library comes from the build cache
            (out / 'profile.bin').write_bytes(b'own')
            return pack.Pack(out)
        with mock.patch.object(prepare, '_container_build', fake_build):
            v = mods.build_variant(g, self.settings, self.dirs, log=self.log)
        self.assertEqual(seen['args'][:2], ['--modules', 'main,sdk'])
        self.assertIn(f'main=/data/mods/{TID}/Code/exefs_patches/p', seen['args'])
        self.assertEqual(v.dir, self.dirs.packs / g.variant_id)
        g = self.game()
        self.assertEqual(g.state, library.READY)
        self.assertEqual(g.play_pack.dir, v.dir)
        hd = self.dirs.host / 'abc'
        (hd / 'profiles').mkdir(parents=True)
        (hd / 'profiles' / f'{TID}.profile.bin').write_bytes(b'p')
        argv, env, _ = run.environment(g, self.settings, self.dirs, None, hd, log=self.log, prepare=False)
        self.assertEqual(argv[-1], str(v.dir))
        self.assertEqual(env['DM_PROFILE_PATH'], str(v.dir / 'profile.bin'))
        self.assertEqual(env['DM_ROMFS_OVERLAY'], f'{files.romfs}:{code.romfs}')
        # the game's own pack built again: the build with mods is out of date
        with open(self.packdir / 'pack.tsv', 'a') as f:
            f.write('packer\tnew\n')
        self.assertEqual(self.game().state, library.NEEDS_MOD_BUILD)
        # the code mod off: the game's own pack, with the files mod only
        mods.set_enabled(self.dirs, TID, 'Code', False)
        g = self.game()
        self.assertEqual((g.state, g.play_pack.dir), (library.READY, self.packdir))
        argv, env, _ = run.environment(g, self.settings, self.dirs, None, hd, log=self.log, prepare=False)
        self.assertEqual(env['DM_ROMFS_OVERLAY'], str(files.romfs))
        self.assertEqual(env['DM_PROFILE_PATH'], str(hd / 'profiles' / f'{TID}.profile.bin'))
        # a removed code mod's builds go at the next build
        mods.remove(self.dirs, TID, 'Code', log=self.log)
        mods.build_variant(self.game(), self.settings, self.dirs, log=self.log)
        self.assertFalse(v.dir.exists())


if __name__ == '__main__':
    unittest.main()
