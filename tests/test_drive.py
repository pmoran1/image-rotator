"""Downloading keeps every photo and never replaces one. No network."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from image_rotator.drive import FOLDER, download


class FakeDrive:
    """Answers the two Drive calls the download makes."""

    def __init__(self, tree):
        self.tree = tree  # folder id -> items

    def files(self):
        return self

    def list(self, q, **_):
        self.query = q
        return self

    def execute(self):
        if 'name=' in self.query:
            return {'files': [{'id': 'root', 'name': 'Scans', 'mimeType': FOLDER}]}
        folder = self.query.split("'")[1]
        return {'files': self.tree.get(folder, [])}


def photo(id, name='same.jpg', kind='image/jpeg'):
    return {'id': id, 'name': name, 'mimeType': kind, 'md5Checksum': hashlib.md5(id.encode()).hexdigest()}


def fetch(service, item, stream):
    stream.write(item['id'].encode())


class DriveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name).resolve() / 'originals'

    def files(self):
        return {str(p.relative_to(self.out)): p.read_bytes() for p in self.out.rglob('*') if p.is_file()}

    def test_every_photo_kept_inside_the_destination(self):
        drive = FakeDrive({'root': [photo('one'), photo('two', 'SAME.jpg'), photo('doc', 'a.txt', 'text/plain'),
                                    {'id': 'sub', 'name': '../album', 'mimeType': FOLDER}],
                           'sub': [photo('three', '../../escape.jpg')]})
        download(self.out, 'Scans', drive, fetch)
        self.assertEqual(sorted(self.files().values()), [b'one', b'three', b'two'])
        self.assertEqual(len({name.lower() for name in self.files()}), 3)
        self.assertEqual(list(self.out.parent.rglob('*escape*'))[0].parents[1], self.out)

    def test_rerun_fetches_only_what_is_missing_and_replaces_nothing(self):
        self.out.mkdir()
        (self.out / 'same.jpg').write_bytes(b'mine')
        drive = FakeDrive({'root': [photo('one')]})
        download(self.out, 'Scans', drive, fetch)
        download(self.out, 'Scans', drive, lambda *a: self.fail('already downloaded'))
        self.assertEqual(self.files(), {'same.jpg': b'mine', 'same (2).jpg': b'one'})

    def test_damaged_download_is_not_kept(self):
        with self.assertRaises(SystemExit):
            download(self.out, 'Scans', FakeDrive({'root': [photo('one')]}), lambda s, i, f: f.write(b'bad'))
        self.assertEqual(self.files(), {})


if __name__ == '__main__':
    unittest.main()
