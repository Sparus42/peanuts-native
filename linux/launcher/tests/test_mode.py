"""The operation mode a game starts in (DM_OPMODE): the player's choice, handheld by default, never the screen's size (front_linux.c follow_screen_size)"""
import unittest

from test_launcher import TID, Fixture, library, prepare, run


class TestMode(Fixture):
    def test_mode(self):
        prepare.adopt(TID, self.dirs, self.lepton)
        hd = self.dirs.host / 'abc'
        (hd / 'profiles').mkdir(parents=True)
        (hd / 'nxhost').write_bytes(b'')
        (hd / 'profiles' / f'{TID}.profile.bin').write_bytes(b'p')
        g = library.scan(self.settings, self.dirs, self.lepton)[TID]

        def opmode():
            return run.environment(g, self.settings, self.dirs, self.lepton, hd, log=lambda m: None, prepare=False)[1]['DM_OPMODE']
        self.assertEqual(opmode(), '0')                  # handheld when nothing is chosen
        self.settings['mode'] = 'docked'
        self.assertEqual(opmode(), '1')                  # every game's choice
        self.settings.game(TID)['mode'] = 'handheld'
        self.assertEqual(opmode(), '0')                  # the game's own choice wins
        self.settings.game(TID)['env'] = ['DM_OPMODE=1']
        self.assertEqual(opmode(), '1')                  # and a game's extra line wins over both


if __name__ == '__main__':
    unittest.main()
