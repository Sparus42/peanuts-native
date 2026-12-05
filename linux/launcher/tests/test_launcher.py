"""Tests of the Linux game manager's backend: python3 -m unittest discover linux/launcher/tests (no device, no Steam, no podman needed)."""
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
REPO = HERE.parents[2]

from peanuts_linux import host, library, nupinfo, pack, paths, prepare, progress, run, setup, steam, steamlive, eden, lepton as leptonmod  # noqa: E402

TID = '010028600EBDA000'   # a profile the repository has (Super Mario 3D World + Bowser's Fury)


def npdm(program_id):
    b = bytearray(0x200)
    b[0x80:0x84] = b'ACI0'
    struct.pack_into('<Q', b, 0x90, program_id)
    return bytes(b)


def make_nup(folder, name, base_tid=TID, update=262144, addons=(1, 2)):
    """A small .nup from a folder dump (dm/tools/nup_pack.py, raw), with a base, an update and add-ons"""
    dump = Path(folder) / (name + '-dump')
    t = int(base_tid, 16)
    (dump / 'base/exefs').mkdir(parents=True)
    (dump / 'base/exefs/main.npdm').write_bytes(npdm(t))
    (dump / 'base/romfs').mkdir()
    (dump / 'base/romfs/a.txt').write_text('base')
    if update:
        (dump / f'updates/{update}/exefs').mkdir(parents=True)
        (dump / f'updates/{update}/exefs/main.npdm').write_bytes(npdm(t))
        (dump / f'updates/{update}/romfs').mkdir()
        (dump / f'updates/{update}/romfs/a.txt').write_text('update')
    for n in addons:
        d = dump / f'dlc/{t + 0x1000 + n:016x}/0/romfs'
        d.mkdir(parents=True)
        (d / 'x.txt').write_text(str(n))
    out = Path(folder) / f'{name}.nup'
    subprocess.run([sys.executable, str(REPO / 'dm/tools/nup_pack.py'), str(dump), str(out), '--raw'], check=True, capture_output=True)
    return out


def make_pack(folder, nup_name, aoc=(1, 2), shaders='c1eff1d2d8c1'):
    p = Path(folder)
    p.mkdir(parents=True, exist_ok=True)
    rows = ['format\t1', f'title_id\t{TID}', 'name\tSuper Mario 3D World + Bowser\'s Fury', 'version\t262144', 'target\tandroid', 'modules\tmain sdk',
            f'romfs\t{nup_name}:update/262144/romfs']
    t = int(TID, 16)
    rows += [f'aoc\t{n}\t{nup_name}:addon/{t + 0x1000 + n:016x}/romfs' for n in aoc]
    if shaders:
        rows.append(f'shaders\tshaders/v-{shaders}/dmsh_vk.lib')
        (p / f'shaders/v-{shaders}').mkdir(parents=True)
        (p / f'shaders/v-{shaders}/dmsh_vk.lib').write_bytes(b'lib')
    (p / 'pack.tsv').write_text('\n'.join(rows) + '\n')
    for m in ('main', 'sdk'):
        (p / f'{m}.patched.bin').write_bytes(b'x')
    return p


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.games = self.root / 'Games'
        (self.games / 'SM3DW').mkdir(parents=True)
        self.nup = make_nup(self.games / 'SM3DW', 'Super Mario 3D World')
        self.lepton = leptonmod.Lepton(self.root / 'compatdata/123', 'dev.nxnative.android.peanuts')
        make_pack(self.lepton.pack(TID), 'Super Mario 3D World.nup')
        save = self.lepton.external / 'saves' / TID
        save.mkdir(parents=True)
        (save / 'GameData.bin').write_bytes(b'progress')
        (self.lepton.internal / 'keys').mkdir(parents=True)
        (self.lepton.internal / 'keys/prod.keys').write_text('k = 00\n')
        (self.lepton.internal / 'firmware/fonts').mkdir(parents=True)
        (self.lepton.internal / 'firmware/fonts/standard.ttf').write_bytes(b'ttf')
        self.settings = paths.Settings(self.root / 'config/settings.json')
        self.settings['game_dirs'] = [str(self.games)]
        self.settings['eden_dir'] = 'off'   # a real Eden install on this machine stays out of the tests
        self.dirs = paths.Dirs(self.root / 'data')

    def tearDown(self):
        self.tmp.cleanup()


class TestNup(Fixture):
    def test_packages(self):
        info = nupinfo.read(self.nup)
        self.assertEqual(info.source, 'toc')
        self.assertEqual(info.base_title_id, TID)
        self.assertEqual(sorted(info.selectors()), sorted(['base', 'update/262144', 'addon/010028600ebdb002', 'addon/010028600ebdb001']))
        self.assertTrue(info.has_addon(1) and info.has_addon(2) and not info.has_addon(3))

    def test_name_tags(self):
        f = self.games / "Fire Emblem [010055D009F78800][v327680][UPD].nsp"
        f.write_bytes(b'not a real nsp')
        info = nupinfo.read(f)
        self.assertEqual(info.source, 'name')
        self.assertEqual(info.base_title_id, '010055D009F78000')
        self.assertEqual(info.packages[0].kind, 'update')
        self.assertEqual(info.packages[0].version, 327680)
        self.assertEqual(nupinfo.base_of('010055D009F79005'), '010055D009F78000')


class TestPack(Fixture):
    def test_romfs_and_aoc(self):
        p = pack.Pack(self.lepton.pack(TID))
        self.assertEqual(p.romfs_spec(self.nup), f'{self.nup.resolve()}:update/262144/romfs')
        self.assertEqual(p.shader_version, 'c1eff1d2d8c1')
        problems = []
        links = p.aoc_links(self.nup, problems)
        self.assertEqual(links, {'1.nup': str(self.nup.resolve()), '2.nup': str(self.nup.resolve())})
        self.assertEqual(problems, [])
        failed = pack.make_links(self.root / 'aoc', links)
        self.assertEqual(failed, [])
        self.assertEqual(os.readlink(self.root / 'aoc/1.nup'), str(self.nup.resolve()))

    def test_missing_addon(self):
        p = pack.Pack(make_pack(self.root / 'p3', 'Super Mario 3D World.nup', aoc=(1, 3)))
        problems = []
        self.assertEqual(list(p.aoc_links(self.nup, problems)), ['1.nup'])
        self.assertEqual(len(problems), 1)

    def test_not_a_pack(self):
        (self.root / 'bad').mkdir()
        self.assertIsNone(pack.find(self.root / 'bad'))


class TestLibrary(Fixture):
    def test_states(self):
        g = library.scan(self.settings, self.dirs, self.lepton)[TID]
        self.assertEqual(g.state, library.NEEDS_PACK)
        self.assertIsNotNone(g.lepton_pack)
        from peanuts_linux import prepare
        prepare.adopt(TID, self.dirs, self.lepton)
        g = library.scan(self.settings, self.dirs, self.lepton)[TID]
        expected = library.READY if library.chain_version() == 'c1eff1d2d8c1' else library.NEEDS_SHADERS
        self.assertEqual(g.state, expected)
        self.assertEqual(g.pack_source, 'own')
        self.assertEqual(g.game_file(), self.nup)

    def test_no_profile(self):
        (self.games / 'other').mkdir()
        make_nup(self.games / 'other', 'Other', base_tid='0100FFFFFFFF0000', update=0, addons=())
        g = library.scan(self.settings, self.dirs, None)['0100FFFFFFFF0000']
        self.assertEqual(g.state, library.NO_PROFILE)


    def test_nsp_icon(self):
        """A game with only NSP files gets its icon from the release host's importer, once, into icons/"""
        (self.games / 'NSP').mkdir()
        (self.games / 'NSP/Some Game [0100AAAA00000000][v0].nsp').write_bytes(b'')
        (self.games / 'NSP/Some Game [0100AAAA00000800][v65536].nsp').write_bytes(b'')
        g = library.scan(self.settings, self.dirs, None)['0100AAAA00000000']
        self.assertIsNone(g.icon)
        self.assertIsNone(library.fetch_icon(g, self.dirs))   # no host, no keys
        hd = self.dirs.host / 'abc'
        hd.mkdir(parents=True)
        (hd / 'nxhost').write_bytes(b'')
        calls = self.root / 'calls'
        (hd / 'nximport_cli').write_text(f'#!/bin/sh\necho "$@" >> {calls}\n[ "$5" = "-" ] && printf PNG > "$6"\nexit 0\n')
        (hd / 'nximport_cli').chmod(0o755)
        (self.dirs.host / 'current').symlink_to('abc')
        self.dirs.keys.mkdir(parents=True)
        self.dirs.prod_keys.write_text('k = 00\n')
        self.assertEqual(library.fetch_icon(g, self.dirs), self.dirs.icons / '0100AAAA00000000.png')
        tried = calls.read_text().splitlines()
        self.assertIn(' 0100AAAA00000000 ', tried[0])
        self.assertIn(' - ', tried[1])   # the base file had no icon: the update's
        self.assertEqual(library.scan(self.settings, self.dirs, None)['0100AAAA00000000'].icon, self.dirs.icons / '0100AAAA00000000.png')


class TestProgress(unittest.TestCase):
    def test_steps(self):
        p = progress.Progress()
        self.assertEqual(p.fraction, 0)
        p.line('probing the inputs')
        self.assertTrue(p.line('  [   3.2s] unpack/abc.nca               512 / 4096 MiB'))
        self.assertEqual((p.label, p.detail), ('Step 1 of 5: Reading the game files', '512 of 4,096 MB'))
        p.line('+ /opt/peanuts-env/bin/python /src/scripts/pack_android.py /data/games/x.nup --out /data/work')
        p.line('stage: part 1 of 3')
        p.line('progress 500 1000 code')
        self.assertEqual((p.label, p.detail), ('Step 2 of 5: Converting the code', 'part 1 of 3'))
        code = p.fraction
        p.line('shaders: building the Vulkan library /data/a b/lib from /pkg with python (J=8; about 10 minutes on DKB)')
        p.line('progress 50 100 vk')
        self.assertEqual((p.label, p.detail), ('Step 4 of 5: Building the shaders', '50 of 100'))
        self.assertGreater(p.fraction, code)
        p.line('pack ready: /data/packs/X')
        self.assertEqual(p.label, 'Step 5 of 5: Finishing')

    def test_capture_does_not_go_back(self):
        """Fire Emblem: Three Houses builds twice around its capture: the second build's import and code lines leave the bar where it is"""
        p = progress.Progress(capture=True)
        p.line('progress 1000 1000 code')
        p.line('booting Fire Emblem: Three Houses hidden to capture its run-time shaders (host log: /x)')
        at = p.fraction
        for s in ('probing the inputs', 'progress 10 1000 code', '+ python /src/scripts/pack_android.py x'):
            p.line(s)
        self.assertEqual((p.label, p.fraction), ('Step 3 of 6: Capturing the shaders the game makes as it runs', at))
        p.line('progress: 3/12')
        self.assertEqual(p.label, 'Step 4 of 6: Finding the shaders')


class TestRun(Fixture):
    def test_environment(self):
        from peanuts_linux import prepare
        prepare.adopt(TID, self.dirs, self.lepton)
        run.setup_files(self.dirs, self.lepton, log=lambda m: None)
        self.assertTrue((self.dirs.keys / 'prod.keys').is_file())
        hd = self.dirs.host / 'abc'
        (hd / 'profiles').mkdir(parents=True)
        (hd / 'nxhost').write_bytes(b'')
        (hd / 'profiles' / f'{TID}.profile.bin').write_bytes(b'p')
        (hd / 'profiles' / f'{TID}.seed').write_bytes(b'')
        self.settings.game(TID)['env'] = ['DM_DECK_IMU=0']
        g = library.scan(self.settings, self.dirs, self.lepton)[TID]
        argv, env, problems = run.environment(g, self.settings, self.dirs, self.lepton, hd, log=lambda m: None)
        self.assertEqual(argv, [str(hd / 'nxhost'), str(self.dirs.pack(TID))])
        self.assertEqual(env['DM_ROMFS'], f'{self.nup.resolve()}:update/262144/romfs')
        self.assertEqual(env['DM_PROFILE_PATH'], str(hd / 'profiles' / f'{TID}.profile.bin'))
        self.assertEqual(env['DM_PROFILE_SEED'], '')
        self.assertEqual(env['DM_DECK_IMU'], '0')
        self.assertEqual(env['DM_FONT_DIR'], str(self.dirs.fonts))
        self.assertEqual((Path(env['DM_SAVE']) / 'GameData.bin').read_bytes(), b'progress')   # Lepton's save, copied
        self.assertTrue((self.lepton.external / 'saves' / TID / 'GameData.bin').is_file())    # and left where it was
        self.assertEqual(sorted(os.listdir(env['DM_AOC_DIR'])), ['1.nup', '2.nup'])
        self.assertEqual(problems, [])
        # a save that is there already is never replaced
        (Path(env['DM_SAVE']) / 'GameData.bin').write_bytes(b'newer')
        run.environment(g, self.settings, self.dirs, self.lepton, hd, log=lambda m: None)
        self.assertEqual((Path(env['DM_SAVE']) / 'GameData.bin').read_bytes(), b'newer')


class TestEden(Fixture):
    """Eden's data as an import source (eden.py): saves at a game's first start, keys, game folders and mods"""
    def make_eden(self):
        e = self.root / 'xdg/eden'
        user = 'A1B2C3D4E5F60708090A0B0C0D0E0F10'
        (e / f'nand/user/save/0000000000000000/{user}/{TID}').mkdir(parents=True)
        (e / f'nand/user/save/0000000000000000/{user}/{TID}/GameData.bin').write_bytes(b'eden')
        (e / f'nand/user/save/0000000000000000/{eden.DEVICE_USER}/{TID}').mkdir(parents=True)
        (e / f'nand/user/save/0000000000000000/{eden.DEVICE_USER}/{TID}/Common.bin').write_bytes(b'device')
        (e / 'keys').mkdir()
        (e / 'keys/prod.keys').write_text('header_key = 00\n')
        (e / f'load/{TID}/Big Heads/romfs').mkdir(parents=True)
        (e / f'load/{TID}/Big Heads/romfs/a.txt').write_text('mod')
        (e / f'load/{TID}/Off One/romfs').mkdir(parents=True)
        (e / f'load/{TID}/Off One/romfs/b.txt').write_text('mod')
        more = self.root / 'MoreGames'
        more.mkdir()
        cfg = e / 'config'
        cfg.mkdir()
        (cfg / 'qt-config.ini').write_text('[UI]\nPaths\\gamedirs\\1\\path=SDMC\nPaths\\gamedirs\\4\\path=' + str(more) + '\nPaths\\gamedirs\\size=4\n'
                                           '[DisabledAddOns]\ndisabled\\1\\title_id=' + str(int(TID, 16)) + '\ndisabled\\1\\disabled\\1\\d=Off One\n'
                                           'disabled\\1\\disabled\\size=1\ndisabled\\size=1\n')
        self.settings['eden_dir'] = str(e)
        return eden.find(str(e)), more

    def test_saves(self):
        ed, _ = self.make_eden()
        self.assertEqual(sorted(ed.save_folders(TID)), [TID, TID + '_device'])
        os.utime(self.lepton.external / 'saves' / TID / 'GameData.bin', (1, 1))   # Lepton's save is older: Eden's wins
        d = run.first_save(self.dirs, [self.lepton, ed], TID, log=lambda m: None)
        self.assertEqual((d / 'GameData.bin').read_bytes(), b'eden')
        self.assertEqual((self.dirs.saves / (TID + '_device') / 'Common.bin').read_bytes(), b'device')
        (d / 'GameData.bin').write_bytes(b'newer')
        run.first_save(self.dirs, [self.lepton, ed], TID, log=lambda m: None)   # never replaced
        self.assertEqual((d / 'GameData.bin').read_bytes(), b'newer')

    def test_device_save_only(self):
        ed, _ = self.make_eden()
        import shutil
        shutil.rmtree(ed.nand / 'user/save/0000000000000000/A1B2C3D4E5F60708090A0B0C0D0E0F10')
        self.assertEqual(list(ed.save_folders(TID)), [TID])
        self.assertEqual(ed.save_folders(TID)[TID].name, TID)

    def test_import(self):
        from peanuts_linux import mods
        ed, more = self.make_eden()
        msg = setup.import_eden(self.settings, self.dirs, ed, log=lambda m: None)
        self.assertIn('keys', msg)
        self.assertTrue(self.dirs.prod_keys.is_file())
        self.assertIn(str(more.resolve()), self.settings['game_dirs'])
        got = {m.name: m.enabled for m in mods.listing(self.dirs, TID)}
        self.assertEqual(got, {'Big Heads': True, 'Off One': False})
        self.assertTrue((ed.root / f'load/{TID}/Big Heads/romfs/a.txt').is_file())   # Eden's own stay
        msg = setup.import_eden(self.settings, self.dirs, ed, log=lambda m: None)   # a second import brings nothing twice
        self.assertTrue(msg.startswith('Nothing new'))
        self.assertEqual(len(mods.listing(self.dirs, TID)), 2)


class TestDirect(Fixture):
    """A game played from its NSP files where they are: Prepare's games/<name>/direct [<title ID>] folder (nsp-direct.tsv) and a pack that names it"""

    def make_direct(self, aoc=(1, 2)):
        t = int(TID, 16)
        nsps = self.root / 'nsps'
        nsps.mkdir()
        files = {'base': nsps / f'SM3DW [{TID}][v0].nsp', 'update': nsps / f'SM3DW [{t + 0x800:016X}][v262144].nsp'}
        for f in files.values():
            f.write_bytes(b'')
        d = self.dirs.games / 'SM3DW' / prepare.DIRECT_DIR.format(tid=TID)
        d.mkdir(parents=True)
        rows = ['format\t1', f'title_id\t{TID}', 'version\t262144', f'base\t{files["base"]}', f'update\t{files["update"]}']
        for n in aoc:
            f = nsps / f'DLC{n} [{t + 0x1000 + n:016X}][v0].nsp'
            f.write_bytes(b'')
            files[n] = f
            rows.append(f'aoc\t{n}\t{t + 0x1000 + n:016X}\t{f}')
        (d / pack.DIRECT).write_text('\n'.join(rows) + '\n')
        p = make_pack(self.dirs.pack(TID), 'x.nup')
        tsv = (p / 'pack.tsv').read_text().replace('x.nup:update/262144/romfs', 'nsp-direct.tsv:romfs')
        tsv = tsv.replace('x.nup:addon/', 'nsp-direct.tsv:aoc/').replace(f'{t + 0x1001:016x}/romfs', '1').replace(f'{t + 0x1002:016x}/romfs', '2')
        (p / 'pack.tsv').write_text(tsv)
        self.nup.unlink()
        return d, files

    def test_environment(self):
        d, files = self.make_direct()
        run.setup_files(self.dirs, self.lepton, log=lambda m: None)
        hd = self.dirs.host / 'abc'
        (hd / 'profiles').mkdir(parents=True)
        (hd / 'nxhost').write_bytes(b'')
        (hd / 'profiles' / f'{TID}.profile.bin').write_bytes(b'p')
        (hd / 'profiles' / f'{TID}.seed').write_bytes(b'')
        g = library.scan(self.settings, self.dirs, self.lepton)[TID]
        self.assertEqual(g.game_file(), d)
        argv, env, problems = run.environment(g, self.settings, self.dirs, self.lepton, hd, log=lambda m: None)
        self.assertEqual(env['DM_ROMFS'], f'nsp:{files["base"]}|{files["update"]}')
        self.assertEqual(env['DM_NX_KEYS'], str(self.dirs.prod_keys))
        self.assertEqual({n: os.readlink(Path(env['DM_AOC_DIR']) / n) for n in os.listdir(env['DM_AOC_DIR'])}, {'1.nsp': str(files[1]), '2.nsp': str(files[2])})
        self.assertEqual(problems, [])

    def test_file_gone(self):
        d, files = self.make_direct()
        files['update'].unlink()
        g = library.scan(self.settings, self.dirs, self.lepton)[TID]
        self.assertEqual(g.state, library.NO_FILE)
        self.assertIn(files['update'].name, g.note)
        with self.assertRaises(pack.PackError):
            pack.Pack(self.dirs.pack(TID)).romfs_spec(d)

    def test_wanted(self):
        g = library.Game(TID)
        nsp = self.root / f'SM3DW [{TID}][v0].nsp'
        nsp.write_bytes(b'')
        g.files = [nupinfo.from_name(nsp)]
        self.assertTrue(prepare.direct_wanted(g, self.settings))
        self.settings['nsp_direct'] = False
        self.assertFalse(prepare.direct_wanted(g, self.settings))
        self.settings['nsp_direct'] = True
        nsz = self.root / f'SM3DW [{TID}][v0].nsz'
        nsz.write_bytes(b'')
        g.files = [nupinfo.from_name(nsz)]
        self.assertFalse(prepare.direct_wanted(g, self.settings))   # compressed: the .nup import


class TestSetup(Fixture):
    """What a player without Lepton chooses, and Lepton as an optional source"""

    def test_keys(self):
        bad = self.root / 'title.keys'
        bad.write_text('0100 = 00\n')
        with self.assertRaises(setup.SetupError):
            setup.import_keys(self.settings, self.dirs, bad)
        good = self.root / 'mine.keys'
        good.write_text('header_key = 00\nkey_area_key_application_00 = 11\n')
        setup.import_keys(self.settings, self.dirs, good)
        self.assertEqual(self.dirs.prod_keys.read_text(), good.read_text())
        self.assertEqual(oct(self.dirs.prod_keys.stat().st_mode & 0o777), '0o600')
        self.assertEqual(paths.Settings(self.settings.path)['keys_source'], str(good.resolve()))

    def test_game_dirs(self):
        other = self.root / 'SD/switch'
        other.mkdir(parents=True)
        setup.add_game_dir(self.settings, other)
        setup.add_game_dir(self.settings, other)   # once only
        self.assertEqual(self.settings['game_dirs'], [str(self.games), str(other.resolve())])
        with self.assertRaises(setup.SetupError):
            setup.add_game_dir(self.settings, self.root / 'nope')
        setup.remove_game_dir(self.settings, self.games)
        self.assertEqual(paths.Settings(self.settings.path)['game_dirs'], [str(other.resolve())])

    def test_font_folder(self):
        fonts = self.root / 'myfonts'
        fonts.mkdir()
        (fonts / 'standard.ttf').write_bytes(b'std')
        (fonts / 'nintendo_ext.ttf').write_bytes(b'ext')
        (fonts / 'readme.txt').write_text('x')
        setup.import_firmware(self.settings, self.dirs, fonts)
        self.assertEqual(self.dirs.fonts, self.dirs.root / 'firmware/fonts')
        self.assertEqual(sorted(p.name for p in self.dirs.fonts.iterdir()), ['nintendo_ext.ttf', 'standard.ttf'])

    def test_firmware_needs_keys(self):
        fw = self.root / 'firmware'
        fw.mkdir()
        with self.assertRaisesRegex(setup.SetupError, 'prod.keys'):
            setup.import_firmware(self.settings, self.dirs, fw)

    def test_old_fonts_folder(self):
        (self.dirs.root / 'fonts').mkdir(parents=True)
        (self.dirs.root / 'fonts/standard.ttf').write_bytes(b'old')
        self.assertEqual(self.dirs.fonts, self.dirs.root / 'fonts')

    def test_without_lepton(self):
        self.settings['lepton_prefix'] = 'off'
        self.assertIsNone(leptonmod.find('off'))
        st = setup.status(self.settings, self.dirs, None)
        self.assertEqual(st['missing'], ['keys', 'host'])
        self.assertEqual(st['games'], 1)
        g = library.scan(self.settings, self.dirs, None)[TID]
        self.assertEqual(g.state, library.NEEDS_PACK)
        with self.assertRaises(prepare.PrepareError):
            prepare.adopt(TID, self.dirs, None)

    def test_import_lepton(self):
        n = setup.import_lepton(self.settings, self.dirs, self.lepton, log=lambda m: None)
        self.assertEqual(n, 1)
        self.assertTrue(self.dirs.prod_keys.is_file() and (self.dirs.fonts / 'standard.ttf').is_file())
        self.assertEqual(setup.status(self.settings, self.dirs, self.lepton)['missing'], ['host'])


class FakeSteam:
    """Stands in for the running Steam's SteamClient.Apps: keeps its shortcuts and writes them to shortcuts.vdf after each change, as Steam does
    (it quotes the exe itself, names a new shortcut after its exe and drops the launch options it is given)"""

    def __init__(self, path, fail=None):
        self.path, self.fail, self.calls, self.added = path, fail, [], []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def call(self, fn, *args):
        self.calls.append((fn,) + args)
        if fn == self.fail:
            raise steamlive.LiveError(f'{fn} failed')
        top = steam.load(self.path)
        sc = top[0][2]
        by = {steam.get(e, 'appid') & 0xFFFFFFFF: e for _, _, e in sc}
        out = None
        if fn == 'AddShortcut':
            out = 0x90000000 + len(self.added)
            self.added.append(out)
            sc.append((steam.T_MAP, str(len(sc)).encode(), steam.new_entry(out, Path(args[1]).name, f'"{args[1]}"', f'"{args[2]}"', '', '')))
        elif fn == 'RemoveShortcut':
            top[0] = (top[0][0], top[0][1], [(t, str(i).encode(), e) for i, (t, _, e) in
                                              enumerate(x for x in sc if steam.get(x[2], 'appid') & 0xFFFFFFFF != args[0])])
        elif fn not in ('SetCustomArtworkForApp', 'SetCustomLogoPositionForApp'):
            key = {'SetShortcutName': 'AppName', 'SetShortcutExe': 'Exe', 'SetShortcutStartDir': 'StartDir', 'SetShortcutIcon': 'icon',
                   'SetShortcutLaunchOptions': 'LaunchOptions'}[fn]
            steam.put(by[args[0]], key, args[1])
        steam.write(self.path, top)
        return out


class TestSteam(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def other_entry(self):
        e = steam.new_entry(steam.appid_for('"/usr/bin/foo"', 'Foo'), 'Foo', '"/usr/bin/foo"', '"/usr/bin/"', '', '')
        steam.put(e, 'LastPlayTime', 12345)
        top = [(steam.T_MAP, b'shortcuts', [(steam.T_MAP, b'0', e)])]
        (self.cfg / 'shortcuts.vdf').write_bytes(steam.serialize(top))

    def test_appid(self):
        # Steam's id for a shortcut: the CRC-32 of its quoted exe and name, high bit set (matched against a hand-made shortcut on the Thor)
        a = steam.appid_for('"/opt/peanuts/launch-smb.sh"', 'Peanuts: Super Mario 3D World')
        self.assertEqual(steam.rungameid(a), 14085923006266212352)

    def test_sync(self):
        self.other_entry()
        before = (self.cfg / 'shortcuts.vdf').read_bytes()
        ch = steam.sync(self.cfg, '/opt/x/.local/bin/peanuts', [steam.Wanted(TID, 'Mario'), steam.Wanted('010055D009F78000', 'FE')])
        self.assertEqual(ch, ['added Mario', 'added FE', 'added Peanuts Native'])
        self.assertEqual(len(list(self.cfg.glob('shortcuts.vdf.peanuts-*'))), 1)
        # a new game counts as just played, so Steam's home screen shows it first
        self.assertGreater(steam.get(steam.load(self.cfg / 'shortcuts.vdf')[0][2][1][2], 'LastPlayTime'), 1700000000)
        ents = steam.entries(self.cfg)
        self.assertEqual([(n, t) for _, n, t in ents], [('Foo', None), ('Mario', TID), ('FE', '010055D009F78000'), ('Peanuts Native', 'ui')])
        # again: nothing to do
        self.assertEqual(steam.sync(self.cfg, '/opt/x/.local/bin/peanuts', [steam.Wanted(TID, 'Mario'), steam.Wanted('010055D009F78000', 'FE')]), [])
        # one game gone, the other renamed: its app id (and so its artwork and play time) is kept
        old_id = ents[1][0]
        ch = steam.sync(self.cfg, '/opt/x/.local/bin/peanuts', [steam.Wanted(TID, 'Super Mario')])
        self.assertEqual(sorted(ch), ['removed FE', 'updated Super Mario'])
        ents = steam.entries(self.cfg)
        self.assertEqual([(a, n) for a, n, t in ents if t == TID], [(old_id, 'Super Mario')])
        # the other shortcut is byte for byte what it was
        top = steam.load(self.cfg / 'shortcuts.vdf')
        top0 = steam.parse(before)[0]
        self.assertEqual(steam.serialize(top[0][2][0][2]), steam.serialize(top0[0][2][0][2]))

    def test_persona_name(self):
        root = self.cfg / 'Steam'
        (root / 'config').mkdir(parents=True)
        (root / 'userdata/202284429/config').mkdir(parents=True)
        (root / 'config/loginusers.vdf').write_text('"users"\n{\n\t"76561198162550157"\n\t{\n\t\t"AccountName"\t\t"login"\n'
                                                     '\t\t"PersonaName"\t\t"Kévin the Peanut Lover 2026!!"\n\t\t"MostRecent"\t\t"1"\n\t}\n}\n')
        from unittest import mock
        with mock.patch.object(leptonmod, 'steam_root', return_value=root):
            self.assertEqual(steam.persona_name(root / 'userdata/202284429/config'), 'Kévin the Peanut Lover 2026!!')
            self.assertEqual(steam.persona_name(root / 'userdata/5/config'), '')
            s = {'nickname': '', 'steam_user': '202284429'}
            self.assertEqual(run.nickname(s), 'Kévin the Peanut Lover 2026!!'[:31])   # 32 bytes: é is two
            self.assertEqual(run.nickname({'nickname': 'Kev', 'steam_user': ''}), 'Kev')
        self.assertEqual(steam.persona_name(None), '')

    def test_remove_all(self):
        self.other_entry()
        steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario')], art_maker=lambda a, w: ((self.cfg / 'grid').mkdir(exist_ok=True),
                   (self.cfg / f'grid/{a}p.png').write_bytes(b'x'), {})[2])
        other = steam.appid_for('"/usr/bin/foo"', 'Foo') & 0xFFFFFFFF
        (self.cfg / f'grid/{other}p.png').write_bytes(b'other')
        self.assertEqual(sorted(steam.remove_all(self.cfg)), ['removed Mario', 'removed Peanuts Native'])
        self.assertEqual([t for _, _, t in steam.entries(self.cfg)], [None])
        self.assertEqual([p.name for p in (self.cfg / 'grid').iterdir()], [f'{other}p.png'])

    def test_unknown_games_stay(self):
        """A sync from a library that lacks a game (a memory card out, a new data folder) keeps its entry; a game turned off goes"""
        steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario'), steam.Wanted('010055D009F78000', 'FE')], manager=False)
        self.assertEqual(steam.sync(self.cfg, '/p/peanuts', [], manager=False, remove=set()), [])
        self.assertEqual(steam.sync(self.cfg, '/p/peanuts', [], manager=False, remove={'010055D009F78000'}), ['removed FE'])
        self.assertEqual([n for _, n, _ in steam.entries(self.cfg)], ['Mario'])

    def test_hand_made_replaced(self):
        legacy = steam.new_entry(steam.appid_for('"/opt/x/launch-smb.sh"', 'Peanuts: Super Mario 3D World'), 'Peanuts: Super Mario 3D World',
                                 '"/opt/x/launch-smb.sh"', '"/opt/x/"', '', '')
        (self.cfg / 'shortcuts.vdf').write_bytes(steam.serialize([(steam.T_MAP, b'shortcuts', [(steam.T_MAP, b'0', legacy)])]))
        # by default another tool's shortcut stays as it is
        ch = steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario')], manager=False, dry_run=True)
        self.assertEqual(ch, ['added Mario'])
        ch = steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario')], manager=False, replace_legacy=True)
        self.assertEqual(ch, ['removed the hand-made Peanuts: Super Mario 3D World', 'added Mario'])
        self.assertEqual([n for _, n, _ in steam.entries(self.cfg)], ['Mario'])

    def test_armada_launch_prefix(self):
        steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario')])
        top = steam.load(self.cfg / 'shortcuts.vdf')
        for t, k, e in top[0][2]:   # what ArmadaOS makes of them after Steam starts, with lower-case keys
            opts = steam.get(e, 'LaunchOptions')
            e[:] = [(et, ek.lower(), ev) for et, ek, ev in e]
            steam.put(e, 'launchoptions', '/usr/libexec/armada/armada-game-launch %command% ' + opts)
        steam.write(self.cfg / 'shortcuts.vdf', top)
        self.assertEqual(steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario')]), [])
        self.assertEqual([t for _, _, t in steam.entries(self.cfg)], [TID, 'ui'])
        self.assertTrue(steam.get(steam.load(self.cfg / 'shortcuts.vdf')[0][2][0][2], 'LaunchOptions').startswith('/usr/libexec/armada/'))

    def test_live(self):
        """While Steam runs, sync goes through Steam's own calls (here a stand-in that keeps shortcuts.vdf the way Steam does) and writes no file itself"""
        self.other_entry()
        fake = FakeSteam(self.cfg / 'shortcuts.vdf')
        art = lambda a, w: {'icon': self.cfg / f'{a}_icon.png', 'portrait': self.write_png(f'{a}p.png')}
        ch = steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario')], art_maker=art, live=fake)
        self.assertEqual(ch, ['added Mario', 'added Peanuts Native'])
        mario = fake.added[0]
        self.assertIn(('AddShortcut', 'Mario', '/p/peanuts', '/p/', f'run {TID}'), fake.calls)
        self.assertIn(('SetShortcutStartDir', mario, '"/p/"'), fake.calls)
        self.assertIn(('SetShortcutIcon', mario, str(self.cfg / f'{mario}_icon.png')), fake.calls)
        self.assertEqual([c[0] for c in fake.calls if c[0] == 'SetCustomArtworkForApp'], ['SetCustomArtworkForApp'])
        self.assertEqual([(a, n, t) for a, n, t in steam.entries(self.cfg)], [(steam.appid_for('"/usr/bin/foo"', 'Foo'), 'Foo', None),
                                                                              (mario, 'Mario', TID), (fake.added[1], 'Peanuts Native', 'ui')])
        # what Steam wrote is up to date; a rename and a removal go through Steam too, and the removed game's artwork goes
        fake.calls.clear()
        self.assertEqual(steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario')], live=fake), [])
        self.assertEqual(steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Super Mario')], live=fake), ['updated Super Mario'])
        self.assertEqual(fake.calls, [('SetShortcutName', mario, 'Super Mario')])
        self.assertEqual(steam.sync(self.cfg, '/p/peanuts', [], live=fake, remove=None), ['removed Super Mario'])
        self.assertEqual(fake.calls[-1], ('RemoveShortcut', mario))
        self.assertFalse((self.cfg / f'grid/{mario}p.png').exists())

    def test_live_fallback(self):
        """When Steam's debug port is closed, or a live call fails, sync_steam writes the file and says Steam needs a restart"""
        from unittest import mock
        with mock.patch.object(steamlive.Steam, 'connect', return_value=None):
            self.assertEqual(steam.sync_steam(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario')], manager=False), (['added Mario'], True))
        broken = FakeSteam(self.cfg / 'shortcuts.vdf', fail='AddShortcut')
        logs = []
        with mock.patch.object(steamlive.Steam, 'connect', return_value=broken), mock.patch.object(steam.time, 'sleep'):
            ch, restart = steam.sync_steam(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario'), steam.Wanted('010055D009F78000', 'FE')],
                                           manager=False, log=logs.append)
        self.assertEqual((ch, restart), (['added FE'], True))
        self.assertIn('writing shortcuts.vdf instead', logs[0])
        self.assertEqual([t for _, _, t in steam.entries(self.cfg)], [TID, '010055D009F78000'])

    def write_png(self, name):
        (self.cfg / 'grid').mkdir(exist_ok=True)
        (self.cfg / 'grid' / name).write_bytes(b'\x89PNG fake')
        return self.cfg / 'grid' / name

    def test_players_art_stays(self):
        """Artwork and an icon the player set in Steam (same file names, maybe .jpg) are never replaced"""
        from peanuts_linux import art
        grid = self.cfg / 'grid'
        grid.mkdir()
        mine = {'p.jpg': b'my portrait', '.png': b'my wide', '_hero.png': b'my hero', '_icon.jpg': b'my icon'}
        for suffix, data in mine.items():
            (grid / f'7{suffix}').write_bytes(data)
        out = art.make(grid, 7, 'Mario', b'\x89PNG new icon')
        self.assertEqual(out, {'icon': grid / '7_icon.jpg'})
        self.assertEqual(sorted(p.name for p in grid.iterdir()), sorted(f'7{s}' for s in mine))
        self.assertEqual([(grid / f'7{s}').read_bytes() for s in mine], list(mine.values()))
        self.assertIsNone(art.existing(grid, 8, '.png'))
        # the entry's icon field: a sync fills it only when empty
        steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario', {'icon': '/a/icon.png'})], manager=False)
        top = steam.load(self.cfg / 'shortcuts.vdf')
        steam.put(top[0][2][0][2], 'icon', '/opt/me/custom.png')
        steam.write(self.cfg / 'shortcuts.vdf', top)
        self.assertEqual(steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario', {'icon': '/a/icon.png'})], manager=False), [])
        self.assertEqual(steam.get(steam.load(self.cfg / 'shortcuts.vdf')[0][2][0][2], 'icon'), '/opt/me/custom.png')

    def test_manager_art(self):
        """The manager's hero is only its colour, with the name as a clear logo Steam lays over it; an earlier hero with the name drawn in is
        replaced, the player's is not"""
        from peanuts_linux import art
        if art._qt() is None:
            self.skipTest('no PySide6')
        from PySide6 import QtGui
        grid = self.cfg / 'grid'
        out = art.make_manager(grid, 5)
        self.assertEqual(sorted(out), ['grid', 'hero', 'icon', 'logo', 'logo_position', 'portrait'])
        self.assertEqual(json.loads(out['logo_position'].read_text())['logoPosition']['pinnedPosition'], 'CenterCenter')
        hero, logo = QtGui.QImage(str(out['hero'])), QtGui.QImage(str(out['logo']))
        self.assertEqual({hero.pixelColor(x, y).name() for x in range(0, 1920, 97) for y in range(0, 620, 31)}, {art.ACCENT})
        self.assertTrue(logo.hasAlphaChannel())
        self.assertEqual(logo.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(art.make_manager(grid, 5), {'icon': grid / '5_icon.png'})
        # the hero an earlier manager drew (the name on it) goes; Steam is told while it runs
        art._manager_image(*art._qt(), 'hero', 1920, 620, old_hero=True).save(str(grid / '5_hero.png'))
        self.assertEqual(sorted(art.make_manager(grid, 5)), ['hero', 'icon'])
        (grid / '5_hero.png').write_bytes(b'\x89PNG the player\'s')
        self.assertEqual(sorted(art.make_manager(grid, 5)), ['icon'])
        self.assertEqual((grid / '5_hero.png').read_bytes(), b'\x89PNG the player\'s')

    def test_live_new_art_for_entry_steam_has(self):
        """Artwork drawn for an entry Steam already has (the manager's new logo) goes to the running Steam, which shows grid files only from its start"""
        self.other_entry()
        fake = FakeSteam(self.cfg / 'shortcuts.vdf')
        steam.sync(self.cfg, '/p/peanuts', [], live=fake)
        ui = fake.added[0]
        fake.calls.clear()
        pos = self.cfg / 'pos.json'
        pos.write_text('{"nVersion": 1}')
        ch = steam.sync(self.cfg, '/p/peanuts', [], live=fake, manager_art=lambda a: {'logo': self.write_png(f'{a}_logo.png'), 'logo_position': pos})
        self.assertEqual(ch, ['updated Peanuts Native'])
        self.assertEqual([c[:2] for c in fake.calls], [('SetCustomArtworkForApp', ui), ('SetCustomLogoPositionForApp', ui)])
        self.assertEqual(fake.calls[0][4], 2)
        self.assertEqual(fake.calls[1][2], '{"nVersion": 1}')

    def test_empty_file(self):
        ch = steam.sync(self.cfg, '/p/peanuts', [steam.Wanted(TID, 'Mario')], manager=False)
        self.assertEqual(ch, ['added Mario'])
        self.assertEqual(steam.entries(self.cfg)[0][2], TID)

    def test_sgdb_enabled(self):
        """Change Artwork shows only when Decky has the SteamGridDB plugin and it is not turned off"""
        with tempfile.TemporaryDirectory() as d:
            hb = Path(d) / 'homebrew'
            self.assertFalse(steamlive.sgdb_enabled(d))
            (hb / 'plugins/other').mkdir(parents=True)
            (hb / 'plugins/other/plugin.json').write_text('{"name": "CSS Loader"}')
            self.assertFalse(steamlive.sgdb_enabled(d))
            (hb / 'plugins/decky-steamgriddb').mkdir()
            (hb / 'plugins/decky-steamgriddb/plugin.json').write_text('{"name": "SteamGridDB"}')
            self.assertTrue(steamlive.sgdb_enabled(d))   # no loader.json yet
            (hb / 'settings').mkdir()
            (hb / 'settings/loader.json').write_text('{"disabled_plugins": ["SteamGridDB"]}')
            self.assertFalse(steamlive.sgdb_enabled(d))
            (hb / 'settings/loader.json').write_text('{"disabled_plugins": ["HLTB for Deck"]}')
            self.assertTrue(steamlive.sgdb_enabled(d))


class TestPrepare(unittest.TestCase):
    def test_inputs_leave_out_unknown_updates(self):
        tid = '01006AE02236C000'   # Double Dragon Revive: the profile has v0 and v65536
        self.assertEqual(library.profile_versions(tid), {0, 65536})
        with tempfile.TemporaryDirectory() as d:
            names = [f'DDR [{tid}][v0][Base].nsp', 'DDR [01006AE02236C800][v65536][Update].nsp', 'DDR [01006AE02236C800][v196608][Update].nsp']
            for n in names:
                (Path(d) / n).write_bytes(b'')
            g = library.Game(tid)
            g.files = [nupinfo.from_name(Path(d) / n) for n in names]
            got = [p.name for p in prepare._inputs(g, {}, log=lambda m: None)]
            self.assertEqual(got, names[:2])
            self.assertEqual(prepare.unknown_updates(g), [196608])
            got = [p.name for p in prepare._inputs(g, {}, log=lambda m: None, try_updates=True)]   # the player chose to try it
            self.assertEqual(got, names)

    def test_pc_buildable(self):
        from peanuts_linux import prepare
        self.assertTrue(prepare.pc_buildable('0100000000010000'))    # Super Mario Odyssey
        self.assertTrue(prepare.pc_buildable('010055D009F78000'))    # Fire Emblem: Three Houses: its run-time shaders are captured here
        self.assertTrue(prepare.pc_buildable('01003E601E324000'))    # DRAGON QUEST III HD-2D Remake: Unreal archives the builder reads on Linux
        self.assertTrue(prepare.pc_buildable('0100B7C00933A000'))    # Pikmin 4: Unreal archives, decoded here with the Oodle worker
        self.assertTrue(prepare.ue_own_decoder('0100B7C00933A000'))
        self.assertFalse(prepare.ue_own_decoder('01003E601E324000'))  # DQ III: the builder decodes it by itself
        self.assertFalse(prepare.ue_own_decoder('010055D009F78000'))  # not an Unreal game
        self.assertTrue(prepare.pc_buildable('0100F4300BF2C000'))    # New Pokémon Snap: DRPF archives, decoded here with the Oodle worker
        self.assertTrue(prepare.ue_own_decoder('0100F4300BF2C000'))
        self.assertFalse(prepare.pc_buildable('0100FFFFFFFF0000'))   # no profile

    def test_glslc(self):
        import struct
        from peanuts_linux import prepare
        want = prepare.glslc_wanted('010055D009F78000')
        self.assertEqual(len(want), 9)
        self.assertEqual(prepare.glslc_wanted('0100000000010000'), set())
        with tempfile.TemporaryDirectory() as d:
            whole = bytearray(0x50)
            struct.pack_into('<I', whole, 0, 0x19866891)
            struct.pack_into('<I', whole, 0x44, 0x50)
            (Path(d) / 'a.glslc').write_bytes(whole)
            (Path(d) / 'b.glslc').write_bytes(whole[:0x48])   # cut short
            self.assertEqual(prepare.glslc_done(d), {'a.glslc'})

    def test_module_target(self):
        from peanuts_linux import companion
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / 'native/modules/CMakeLists.txt'
            f.parent.mkdir(parents=True)
            f.write_text('dsmod_add_module(dsmod-fe3h EXCLUDE_FROM_ALL\n    TITLE 010055D009F78000\n    SOURCES a.cpp\n    EXPORTS x)\n'
                         'dsmod_add_module(dsmod-smo EXCLUDE_FROM_ALL\n    TITLE 0100000000010000\n    SOURCES ${X}/b.cpp\n    EXPORTS y)\n')
            self.assertEqual(companion.module_target(t, '0100000000010000'), 'dsmod-smo')
            self.assertEqual(companion.module_target(t, '010055d009f78000'), 'dsmod-fe3h')
            self.assertIsNone(companion.module_target(t, '0100000000020000'))

    def test_second_screen(self):
        from peanuts_linux import companion
        with tempfile.TemporaryDirectory() as t:
            drm, run_dir = Path(t) / 'drm', Path(t) / 'run'
            run_dir.mkdir()

            def conn(name, status):
                (drm / name).mkdir(parents=True)
                (drm / name / 'status').write_text(status + '\n')
            conn('card1-DSI-1', 'connected')
            conn('card1-DP-1', 'connected')   # an external display is not a second screen
            conn('card1-Writeback-1', 'unknown')
            self.assertFalse(companion.second_screen(drm, str(run_dir)))
            (run_dir / 'armada-bottom-env').write_text('WAYLAND_DISPLAY=gamescope-secondary\n')   # ArmadaOS's bottom screen is up
            self.assertTrue(companion.second_screen(drm, str(run_dir)))
            (run_dir / 'armada-bottom-env').unlink()
            conn('card1-DSI-2', 'connected')   # the AYN Thor's two panels
            self.assertTrue(companion.second_screen(drm, str(run_dir)))
            self.assertFalse(companion.second_screen(Path(t) / 'none', ''))


class TestHost(unittest.TestCase):
    def test_pairs_and_profiles(self):
        b = host.pairs(REPO / 'dm/games' / TID)
        self.assertEqual(len(b) % 16, 0)
        self.assertGreater(len(b), 0)
        with tempfile.TemporaryDirectory() as t:
            made = host.make_profiles(Path(t), only={TID}, log=lambda m: None)
            self.assertEqual(made, [TID])
            self.assertTrue((Path(t) / f'{TID}.profile.bin').stat().st_size > 0)
            self.assertTrue((Path(t) / f'{TID}.pairs').stat().st_size == len(b))



class TestHostPrune(unittest.TestCase):
    def test_build_folder_is_not_a_host(self):
        with tempfile.TemporaryDirectory() as t:
            d = paths.Dirs(Path(t))
            for i, n in enumerate(['aaaaaaaaaaaa', 'bbbbbbbbbbbb', 'build']):
                (d.host / n).mkdir(parents=True)
                (d.host / n / 'nxhost').write_text('')
                os.utime(d.host / n / 'nxhost', (i, i))
                os.utime(d.host / n, (1000 + i, 1000 + i))
            (d.host / 'current').symlink_to('bbbbbbbbbbbb')
            self.assertEqual([p.name for p in host.builds(d)], ['aaaaaaaaaaaa', 'bbbbbbbbbbbb'])
            host.prune(d, keep=2)
            self.assertTrue((d.host / 'aaaaaaaaaaaa').is_dir())
            self.assertTrue((d.host / 'build').is_dir())

class TestLang(unittest.TestCase):
    def test_codes(self):
        from peanuts_linux import lang
        self.assertEqual(lang.code('fr_FR.UTF-8'), 'fr')
        self.assertEqual(lang.code('fr_CA.UTF-8'), 'fr-CA')
        self.assertEqual(lang.code('en_GB.UTF-8'), 'en-GB')
        self.assertEqual(lang.code('es_MX'), 'es-419')
        self.assertEqual(lang.code('zh_TW.UTF-8'), 'zh-Hant')
        self.assertEqual(lang.code('de_DE@euro'), 'de')
        self.assertIsNone(lang.code('C.UTF-8'))
        self.assertIsNone(lang.code('id_ID.UTF-8'))
        self.assertEqual(lang.system_tag({'LANG': 'de_DE.UTF-8', 'LC_MESSAGES': 'fr_FR.UTF-8'}), 'fr_FR.UTF-8')

    def test_fit_to_game(self):
        from peanuts_linux import lang
        gb_fr = 1 << 1 | 1 << 3   # BritishEnglish, French
        self.assertEqual(lang.choose(None, 'en_US.UTF-8', gb_fr), 'en-GB')
        self.assertEqual(lang.choose(None, 'fr_CA.UTF-8', gb_fr), 'fr')
        self.assertEqual(lang.choose(None, 'ja_JP.UTF-8', gb_fr), 'en-GB')     # not there: the game's first
        self.assertEqual(lang.choose(None, 'C.UTF-8', gb_fr), 'en-GB')         # no console language: en-US, fitted
        self.assertIsNone(lang.choose(None, 'C.UTF-8', 0))                     # nothing known: the host's default
        self.assertEqual(lang.choose('ja', 'fr_FR.UTF-8', 0), 'ja')            # a choice wins over the system

    def test_nacp_record(self):
        import struct
        from peanuts_linux import nupinfo
        nacp = bytearray(0x4000); struct.pack_into('<I', nacp, 0x302C, 0x0A)
        rec = lambda t, d: struct.pack('<HHI', t, 0, len(d)) + bytes(d)
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(rec(2, nacp) + rec(5, b'Game'))
        try:
            m = nupinfo._meta(f.name, 0 or 0, 0)
            self.assertEqual(m, {})
            size = os.path.getsize(f.name)
            with open(f.name, 'r+b') as g:
                data = g.read()
            with open(f.name, 'wb') as g:
                g.write(b'\0' * 16 + data)
            m = nupinfo._meta(f.name, 16, size)
            self.assertEqual(m['languages'], 0x0A)
            self.assertEqual(m['title'], 'Game')
        finally:
            os.unlink(f.name)



if __name__ == '__main__':
    unittest.main()
