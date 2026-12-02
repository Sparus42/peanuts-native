"""Tests of the release updater (peanuts_linux/release.py) with a made-up release: no network, no git changes, no podman."""
import hashlib
import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from peanuts_linux import host, paths, release  # noqa: E402

COMMIT = 'abcdef012345'


def archive(commit=COMMIT, release_id='Sparus42/peanuts-native linux-v0.1.0'):
    buf = io.BytesIO()
    files = (('host/nxhost', b'\x7fELF host'), ('host/nximport_cli', b'\x7fELF cli'), ('host/profiles/010028600EBDA000.profile.bin', b'p'),
             ('commit', commit.encode() + b'\n'), ('version', b'0.1.0\n'), ('release', release_id.encode() + b'\n'), ('install.sh', b'#!/bin/sh\n'),
             ('src/commit', commit.encode() + b'\n'), ('src/linux/launcher/peanuts', b'#!/usr/bin/env python3\n'))
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        for path, data in files:
            info = tarfile.TarInfo(f'peanuts-linux/{path}')
            info.size, info.mode = len(data), 0o644
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def rel(blob, sums=None, tag='linux-v0.1.0'):
    name = 'peanuts-linux-aarch64.tar.gz'
    sha = hashlib.sha256(blob).hexdigest()
    files = {name: blob, 'SHA256SUMS': f'{sums or sha}  {name}\n'.encode()}
    r = {'repo': 'Sparus42/peanuts-native', 'tag': tag, 'prerelease': False, 'published': '2026-12-01T00:00:00Z',
         'assets': {n: (f'https://example.invalid/{n}', None) for n in files}}
    return r, (lambda url, accept=None: Resp(files[url.rsplit('/', 1)[1]]))


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dirs = paths.Dirs(self.tmp.name)
        self.enterContext(mock.patch.object(host, 'commit', return_value=COMMIT))
        self.enterContext(mock.patch.object(release, 'packaged', return_value=False))

    def tearDown(self):
        self.tmp.cleanup()

    def api(self, by_repo):
        """_get answering the releases API of each repository with the given releases"""
        import json

        def get(url, accept=None):
            repo = url.split('/repos/')[1].split('/releases')[0]
            if repo not in by_repo:
                raise release.ReleaseError('cannot reach GitHub (test)')
            return Resp(json.dumps(by_repo[repo]).encode())
        return get

    @staticmethod
    def gh(tag, published, archive=True, pre=False):
        names = (['peanuts-linux-1-aarch64.tar.gz', 'SHA256SUMS'] if archive else []) + ['app.apk']
        return {'tag_name': tag, 'prerelease': pre, 'draft': False, 'published_at': published,
                'assets': [{'name': n, 'browser_download_url': 'https://example.invalid/' + n} for n in names]}

    def test_sources_and_newest(self):
        self.enterContext(mock.patch.object(release, 'repo_slug', return_value='Sparus42/peanuts-native'))
        self.assertEqual(release.sources({}), ['Sparus42/peanuts-native', 'igawa6/peanuts-native'])
        self.assertEqual(release.sources({'release_repos': ['a/b', 'a/b', 'bad']}), ['a/b'])
        api = {'Sparus42/peanuts-native': [self.gh('linux-v0.1.0', '2026-12-02T00:00:00Z'), self.gh('linux-v0.2.0-rc1', '2026-12-05T00:00:00Z', pre=True)],
               'igawa6/peanuts-native': [self.gh('v0.1.9-1', '2026-11-20T00:00:00Z', archive=False), self.gh('v0.2.0', '2026-12-03T00:00:00Z')]}
        with mock.patch.object(release, '_get', self.api(api)):
            rels = release.releases({})
        # upstream's Android-only release is not one; the newest published wins across repositories
        self.assertEqual([release.label(r) for r in rels], ['linux-v0.2.0-rc1', 'igawa6/peanuts-native@v0.2.0', 'linux-v0.1.0'])
        self.assertEqual(release.label(release.newest('release', rels)), 'igawa6/peanuts-native@v0.2.0')
        self.assertEqual(release.newest('prerelease', rels)['tag'], 'linux-v0.2.0-rc1')
        self.assertEqual(release.find(rels, 'igawa6/peanuts-native@v0.2.0')['repo'], 'igawa6/peanuts-native')
        self.assertEqual(release.find(rels, 'linux-v0.1.0')['repo'], 'Sparus42/peanuts-native')
        self.assertIsNone(release.find(rels, 'v9'))
        self.assertEqual(release.channel({'channel': 'nonsense'}), 'main')   # a git clone
        release.packaged.return_value = True
        self.assertEqual(release.channel({}), 'release')
        release.packaged.return_value = False
        # one repository unreachable: the other's releases still count
        with mock.patch.object(release, '_get', self.api({'igawa6/peanuts-native': api['igawa6/peanuts-native']})):
            rels = release.releases({})
        self.assertEqual(len(rels), 1)
        self.assertEqual(len(rels.errors), 1)
        with mock.patch.object(release, '_get', self.api({})), self.assertRaises(release.ReleaseError):
            release.releases({})

    def test_available(self):
        self.enterContext(mock.patch.object(release, 'repo_slug', return_value='Sparus42/peanuts-native'))
        r, get = rel(archive())
        with mock.patch.object(release, '_get', get):
            release.install_release(self.dirs, r, log=lambda m: None)
        self.assertEqual(release.describe(self.dirs), 'linux-v0.1.0')
        api = {'Sparus42/peanuts-native': [self.gh('linux-v0.1.0', '2026-12-01T00:00:00Z')],
               'igawa6/peanuts-native': [self.gh('v0.2.0', '2026-12-03T00:00:00Z')]}
        with mock.patch.object(release, '_get', self.api(api)):
            self.assertEqual(release.available({'channel': 'release'}, self.dirs), 'igawa6/peanuts-native@v0.2.0')
            self.assertEqual(release.available({'channel': 'main'}, self.dirs), '')
        api['igawa6/peanuts-native'] = []
        with mock.patch.object(release, '_get', self.api(api)):
            self.assertEqual(release.available({'channel': 'release'}, self.dirs), '')

    def test_install(self):
        r, get = rel(archive())
        with mock.patch.object(release, '_get', get):
            c = release.install_release(self.dirs, r, log=lambda m: None)
        d = self.dirs.host / c
        self.assertEqual(host.current(self.dirs), d.resolve())
        self.assertTrue((d / 'nxhost').stat().st_mode & 0o111)
        self.assertTrue((d / 'profiles/010028600EBDA000.profile.bin').is_file())
        self.assertEqual([p.name for p in host.builds(self.dirs)], [COMMIT])
        self.assertFalse((self.dirs.root / 'app').exists())   # a git checkout takes only the host
        self.assertEqual(sorted(p.name for p in self.dirs.root.iterdir()), ['host'])

    def test_package_install_and_update(self):
        release.packaged.return_value = True
        r, get = rel(archive())
        with mock.patch.object(release, '_get', get):
            release.install_release(self.dirs, r, log=lambda m: None)
        app = self.dirs.root / 'app'
        self.assertEqual((app / 'current').resolve(), (app / COMMIT).resolve())
        self.assertTrue((app / 'current/linux/launcher/peanuts').is_file())
        self.assertEqual(release.current_commit(self.dirs), COMMIT)
        self.assertEqual(release.installed(self.dirs), ('Sparus42/peanuts-native', 'linux-v0.1.0'))
        # the same release again: nothing downloaded
        with mock.patch.object(release, 'releases', return_value=release.Releases([r])), mock.patch.object(release, '_get') as g:
            self.assertFalse(release.update({}, self.dirs, log=lambda m: None))
        g.assert_not_called()
        # a newer one: the package and the host are replaced, the old ones kept for going back
        r2, get2 = rel(archive(commit='222222222222', release_id='igawa6/peanuts-native v0.2.0'), tag='v0.2.0')
        r2['repo'] = 'igawa6/peanuts-native'
        with mock.patch.object(release, 'releases', return_value=release.Releases([r2, r])), mock.patch.object(release, '_get', get2):
            self.assertTrue(release.update({}, self.dirs, log=lambda m: None))
        self.assertEqual(release.current_commit(self.dirs), '222222222222')
        self.assertEqual(release.installed(self.dirs), ('igawa6/peanuts-native', 'v0.2.0'))
        self.assertEqual(sorted(p.name for p in app.iterdir()), sorted([COMMIT, '222222222222', 'current']))
        with self.assertRaisesRegex(release.ReleaseError, 'git clone'):
            release.update({'channel': 'main'}, self.dirs, log=lambda m: None)

    def test_install_from_folder(self):
        release.packaged.return_value = True
        unpacked = Path(self.tmp.name) / 'unpacked'
        with tarfile.open(fileobj=io.BytesIO(archive()), mode='r:gz') as t:
            t.extractall(unpacked, filter='data')
        c = release.install_from(self.dirs, unpacked / 'peanuts-linux', log=lambda m: None)
        self.assertEqual(c, COMMIT)
        self.assertTrue((unpacked / 'peanuts-linux/src/linux/launcher/peanuts').is_file())   # copied, not moved
        self.assertEqual(release.installed(self.dirs), ('Sparus42/peanuts-native', 'linux-v0.1.0'))

    def test_checksum_mismatch(self):
        r, get = rel(archive(), sums='0' * 64)
        with mock.patch.object(release, '_get', get), self.assertRaisesRegex(release.ReleaseError, 'checksum mismatch'):
            release.install_release(self.dirs, r, log=lambda m: None)
        self.assertIsNone(host.current(self.dirs))
        self.assertFalse(self.dirs.host.exists())
        self.assertEqual(list(self.dirs.root.iterdir()), [])

    def test_other_commit(self):
        r, get = rel(archive(commit='111111111111'))
        with mock.patch.object(release, '_get', get), self.assertRaisesRegex(release.ReleaseError, 'built from 111111111111, this checkout'):
            release.install_release(self.dirs, r, log=lambda m: None)
        self.assertIsNone(host.current(self.dirs))

    def test_no_release_follows_main(self):
        s = {'channel': 'release'}
        with mock.patch.object(release, 'releases', return_value=release.Releases()), mock.patch.object(release, 'to_main') as tm, \
                mock.patch.object(release, '_build_if_needed') as b:
            release.update(s, self.dirs, log=lambda m: None)
        tm.assert_called_once()
        b.assert_called_once()


if __name__ == '__main__':
    unittest.main()
