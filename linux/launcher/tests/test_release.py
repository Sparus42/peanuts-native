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


def archive(commit=COMMIT, name='peanuts-linux-0.1.0-aarch64'):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        for path, data in (('nxhost', b'\x7fELF host'), ('nximport_cli', b'\x7fELF cli'), ('commit', commit.encode() + b'\n'),
                           ('version', b'0.1.0\n'), ('profiles/010028600EBDA000.profile.bin', b'p')):
            info = tarfile.TarInfo(f'{name}/{path}')
            info.size, info.mode = len(data), 0o644
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def rel(blob, sums=None, tag='linux-v0.1.0'):
    name = 'peanuts-linux-0.1.0-aarch64.tar.gz'
    sha = hashlib.sha256(blob).hexdigest()
    files = {name: blob, 'SHA256SUMS': f'{sums or sha}  {name}\n'.encode()}
    r = {'tag': tag, 'prerelease': False, 'assets': {n: (f'https://example.invalid/{n}', None) for n in files}}
    return r, (lambda url, accept=None: Resp(files[url.rsplit('/', 1)[1]]))


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dirs = paths.Dirs(self.tmp.name)
        self.enterContext(mock.patch.object(host, 'commit', return_value=COMMIT))

    def tearDown(self):
        self.tmp.cleanup()

    def test_order_and_channels(self):
        tags = ['linux-v0.2.0-rc1', 'linux-v0.10.0', 'linux-v0.2.0', 'linux-v0.9.1']
        self.assertEqual(sorted(tags, key=release.key), ['linux-v0.2.0-rc1', 'linux-v0.2.0', 'linux-v0.9.1', 'linux-v0.10.0'])
        rels = [{'tag': 'linux-v0.3.0-rc1', 'prerelease': True}, {'tag': 'linux-v0.2.0', 'prerelease': False}]
        self.assertEqual(release.newest('release', rels)['tag'], 'linux-v0.2.0')
        self.assertEqual(release.newest('prerelease', rels)['tag'], 'linux-v0.3.0-rc1')
        self.assertEqual(release.channel({'channel': 'nonsense'}), 'release')

    def test_install(self):
        r, get = rel(archive())
        with mock.patch.object(release, '_get', get):
            d = release.install_host(self.dirs, r, log=lambda m: None)
        self.assertEqual(d, self.dirs.host / COMMIT)
        self.assertEqual(host.current(self.dirs), d.resolve())
        self.assertTrue((d / 'nxhost').stat().st_mode & 0o111)
        self.assertTrue((d / 'profiles/010028600EBDA000.profile.bin').is_file())
        self.assertEqual([p.name for p in host.builds(self.dirs)], [COMMIT])

    def test_checksum_mismatch(self):
        r, get = rel(archive(), sums='0' * 64)
        with mock.patch.object(release, '_get', get), self.assertRaisesRegex(release.ReleaseError, 'checksum mismatch'):
            release.install_host(self.dirs, r, log=lambda m: None)
        self.assertIsNone(host.current(self.dirs))
        self.assertEqual(list(self.dirs.host.iterdir()), [])

    def test_other_commit(self):
        r, get = rel(archive(commit='111111111111'))
        with mock.patch.object(release, '_get', get), self.assertRaisesRegex(release.ReleaseError, 'built from 111111111111'):
            release.install_host(self.dirs, r, log=lambda m: None)
        self.assertIsNone(host.current(self.dirs))

    def test_no_release_follows_main(self):
        s = {'channel': 'release'}
        with mock.patch.object(release, 'releases', return_value=[]), mock.patch.object(release, 'to_main') as tm, \
                mock.patch.object(release, '_build_if_needed') as b:
            release.update(s, self.dirs, log=lambda m: None)
        tm.assert_called_once()
        b.assert_called_once()


if __name__ == '__main__':
    unittest.main()
