"""Tests of removing a game (peanuts_linux/remove.py): its prepared files only, or everything; saves, Lepton, other games and the game folders stay.
python3 -m unittest discover linux/launcher/tests (no device, no podman)."""
import json
import shutil
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_launcher import TID, Fixture, make_nup, make_pack  # noqa: E402
from peanuts_linux import library, nupinfo, remove  # noqa: E402

OTHER = '0100FFFFFFFF0000'


class TestRemove(Fixture):
    def setUp(self):
        super().setUp()
        d = self.dirs
        make_pack(d.pack(TID), 'Super Mario 3D World.nup')
        make_pack(d.packs / f'{TID}-mod-abc', 'Super Mario 3D World.nup')
        make_pack(d.pack(OTHER), 'Other.nup')
        (d.work / f'{TID}-work/android-pack').mkdir(parents=True)
        (d.work / f'{OTHER}-work').mkdir(parents=True)
        for name, tid in (('SM3DW', TID), ('Other', OTHER)):
            (d.companions / name / 'dualscreen').mkdir(parents=True)
            (d.companions / name / 'dualscreen/manifest.json').write_text(json.dumps({'title_id': tid}))
        (d.aoc / TID).mkdir(parents=True)
        (d.aoc / TID / '1').symlink_to(self.nup)   # links to the game file: removed, never followed
        d.save(TID).mkdir(parents=True)
        (d.save(TID) / 'GameData.bin').write_bytes(b'progress')
        (d.root / 'mods' / TID / 'Some mod').mkdir(parents=True)
        d.logs.mkdir(parents=True)
        (d.logs / f'{TID}-20261205-010000.log').write_text('log')
        (d.logs / f'{OTHER}-20261205-010000.log').write_text('log')
        (self.games / 'Other').mkdir()
        self.other = make_nup(self.games / 'Other', 'Other', base_tid=OTHER, update=0, addons=())
        for dump in self.games.glob('*/*-dump'):   # make_nup's sources: the game folders hold only the .nup files
            shutil.rmtree(dump)
        self.settings.game(TID)['mode'] = 'docked'
        self.settings.save()

    def game(self):
        return library.scan(self.settings, self.dirs, self.lepton)[TID]

    def test_prepared_only(self):
        g = self.game()
        s = remove.summary(g, self.dirs)
        self.assertTrue(s['prepared'])
        self.assertEqual(s['files'], [str(self.nup)])
        self.assertGreater(s['all_size'], s['prepared_size'])
        remove.remove(g, self.settings, self.dirs, False, log=lambda m: None)
        d = self.dirs
        for gone in (d.pack(TID), d.packs / f'{TID}-mod-abc', d.work / f'{TID}-work', d.companions / 'SM3DW', d.aoc / TID):
            self.assertFalse(gone.exists(), gone)
        for kept in (self.nup, d.save(TID) / 'GameData.bin', d.root / 'mods' / TID, d.pack(OTHER), d.work / f'{OTHER}-work', d.companions / 'Other',
                     d.logs / f'{TID}-20261205-010000.log', self.lepton.pack(TID) / 'pack.tsv'):
            self.assertTrue(kept.exists(), kept)
        self.assertEqual(self.settings.game(TID).get('mode'), 'docked')
        g = self.game()
        self.assertIsNone(g.pack)
        self.assertFalse(remove.prepared(g, d))

    def test_everything(self):
        remove.remove(self.game(), self.settings, self.dirs, True, log=lambda m: None)
        d = self.dirs
        for gone in (self.nup, self.nup.parent, d.pack(TID), d.root / 'mods' / TID, d.logs / f'{TID}-20261205-010000.log'):
            self.assertFalse(gone.exists(), gone)
        for kept in (self.games, self.other, d.save(TID) / 'GameData.bin', d.pack(OTHER), d.companions / 'Other',
                     d.logs / f'{OTHER}-20261205-010000.log', self.lepton.pack(TID) / 'pack.tsv'):
            self.assertTrue(kept.exists(), kept)
        self.assertNotIn(TID, self.settings['games'])

    def test_not_prepared(self):
        """A game Prepare never made anything for: only its files go, and a game folder itself stays even when it is emptied"""
        self.settings['game_dirs'] = [str(self.games / 'Other')]
        g = library.scan(self.settings, self.dirs, None)[OTHER]
        for p in remove.prepared(g, self.dirs):
            remove._delete(p, lambda m: None)
        self.assertFalse(remove.summary(g, self.dirs)['prepared'])
        remove.remove(g, self.settings, self.dirs, True, log=lambda m: None)
        self.assertFalse(self.other.exists())
        self.assertTrue((self.games / 'Other').is_dir())

    def test_shared_file_kept(self):
        """A file that also holds another title's content stays"""
        g = self.game()
        both = self.games / 'SM3DW' / 'both.xci'
        both.write_bytes(b'x')
        g.files.append(nupinfo.Info(both, [nupinfo.Pkg('base', TID, 0, True), nupinfo.Pkg('base', OTHER, 0, True)], 'name'))
        files, shared = remove.game_files(g)
        self.assertEqual(shared, [both])
        remove.remove(g, self.settings, self.dirs, True, log=lambda m: None)
        self.assertTrue(both.exists())
        self.assertFalse(self.nup.exists())


if __name__ == '__main__':
    unittest.main()
