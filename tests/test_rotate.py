"""Rotation: check, review and save, without touching the originals."""
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from image_rotator.project import Project, photos_in
from image_rotator.rotation.workflow import make_server, resolve, save, scan
from image_rotator.shared.journal import Journal


class RotateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Project(temp.name)
        self.source = self.project.originals
        (self.source / 'album').mkdir(parents=True)
        self.decisions = Journal(self.project.rotation_data / 'decisions.jsonl')
        Image.new('RGB', (40, 20), 'red').save(self.source / 'a.jpg')
        Image.new('RGB', (40, 20), 'red').save(self.source / 'album/b.png')
        (self.source / '._a.jpg').write_bytes(b'hidden system file')
        self.before = self.hashes()

    def hashes(self):
        return {str(p.relative_to(self.source)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.source.rglob('*') if p.is_file()}

    def test_your_decision_beats_the_model(self):
        sure = {'angle_ccw': 90, 'confidence': .95}
        self.assertEqual(resolve(sure, None, .9), (90, 'model'))
        self.assertEqual(resolve(sure, {'angle_ccw': 0}, .9), (0, 'reviewed'))
        self.assertEqual(resolve({'angle_ccw': 90, 'confidence': .5}, None, .9), (0, 'needs review'))

    def test_each_photo_is_checked_once_per_model(self):
        calls = []

        def guess(image):
            calls.append(image.size)
            return 180, .99

        self.assertEqual(photos_in(self.source), ['a.jpg', 'album/b.png'])
        scan(self.project, guess=guess)
        scan(self.project, guess=guess)
        self.assertEqual(len(calls), 2)
        scan(self.project, model='efficientnet', guess=guess)
        scan(self.project, guess=guess)  # remembers the model chosen last
        self.assertEqual(len(calls), 4)

    def test_server_saves_decision_and_refuses_other_hosts(self):
        server = make_server(self.project)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_address[1]}'
        json_type = {'Content-Type': 'application/json'}
        self.assertIn(b'<title>', urlopen(url + '/').read())
        urlopen(Request(url + '/decide', json.dumps({'id': 1, 'angle': 270}).encode(), json_type))
        self.assertEqual(json.load(urlopen(url + '/items'))[1]['angle'], 270)
        self.assertEqual(urlopen(url + '/image/0').headers['Content-Type'], 'image/jpeg')
        for request in (Request(url + '/items', headers={'Host': 'example.com'}),
                        Request(url + '/image/9'),
                        Request(url + '/decide', b'{"id": -1, "angle": 90}', json_type),
                        Request(url + '/decide', b'{"id": 0, "angle": 90}')):
            with self.assertRaises(HTTPError):
                urlopen(request)
        self.assertEqual(self.hashes(), self.before)

    def test_save_rotates_copies_and_never_saves_over_a_folder(self):
        with self.assertRaises(SystemExit):
            save(self.project)  # nothing checked yet
        self.decisions.add({'source': 'album/b.png', 'angle_ccw': 90})
        save(self.project)
        with Image.open(self.project.rotated / 'album/b.png') as image:
            self.assertEqual((image.size, image.format), ((20, 40), 'PNG'))
        self.assertEqual((self.project.rotated / 'a.jpg').read_bytes(), (self.source / 'a.jpg').read_bytes())
        with self.assertRaises(SystemExit):
            save(self.project)
        self.assertEqual(self.hashes(), self.before)


if __name__ == '__main__':
    unittest.main()
