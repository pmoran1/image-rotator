"""Finding, reviewing and leaving out duplicates, on made-up pictures."""
import csv
import json
import random
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageEnhance

from image_rotator.duplicates.workflow import answer_key, make_server, plan, read_groups, save, scan
from image_rotator.project import Project


def picture(seed):
    """A busy scene with plenty of corners."""
    r = random.Random(seed)
    image = Image.new('RGB', (900, 700), (120, 110, 100))
    draw = ImageDraw.Draw(image)
    for _ in range(500):
        x, y, size = r.randrange(900), r.randrange(700), r.randrange(8, 70)
        colour = tuple(r.randrange(256) for _ in range(3))
        shape = r.choice((draw.rectangle, draw.ellipse))
        shape((x, y, x + size, y + r.randrange(8, 70)), fill=colour)
    return image


class DuplicateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Project(temp.name)
        self.source = self.project.originals
        self.source.mkdir()
        first = picture(1)
        first.save(self.source / 'first.jpg', quality=95)
        rescan = ImageEnhance.Brightness(first.crop((15, 10, 890, 690)).resize((700, 544))).enhance(1.08)
        rescan.save(self.source / 'rescan.jpg', quality=85)
        picture(2).save(self.source / 'other.jpg', quality=95)
        changed = first.copy()
        ImageDraw.Draw(changed).ellipse((330, 250, 500, 420), fill=(250, 250, 250))
        changed.save(self.source / 'someone-moved.jpg', quality=95)
        self.before = {p.name: p.read_bytes() for p in self.source.iterdir()}

    def test_scan_review_save(self):
        with self.assertRaises(SystemExit):
            save(self.project)  # no list yet
        scan(self.project)
        groups = read_groups(self.project.duplicates_data)
        self.assertEqual([g['files'] for g in groups], [['first.jpg', 'rescan.jpg']])
        server = make_server(self.project)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_address[1]}'

        def post(body):
            try:
                return urlopen(Request(url + '/decide', json.dumps(body).encode(),
                                       {'Content-Type': 'application/json'})).status
            except HTTPError as error:
                return error.code

        self.assertIn(b'<title>', urlopen(url + '/').read())
        shown = json.load(urlopen(url + '/items'))[0]
        self.assertGreaterEqual(shown['score'], 50)
        keep = shown['files'][0]['id']
        for bad in ({'id': 0, 'duplicate': True, 'excluded': []},
                    {'id': 0, 'duplicate': True, 'keep': -1, 'excluded': []},
                    {'id': 0, 'duplicate': True, 'keep': keep, 'excluded': [keep]},
                    {'id': 7, 'duplicate': False}):
            self.assertEqual(post(bad), 400, bad)
        self.assertEqual(post({'id': 0, 'duplicate': True, 'keep': keep, 'excluded': []}), 200)

        scan(self.project, again=True)  # answers survive a new search
        self.assertTrue(json.load(urlopen(url + '/items'))[0]['answer']['duplicate'])
        save(self.project)
        self.assertEqual(sorted(p.name for p in self.project.unique.iterdir()),
                         ['first.jpg', 'other.jpg', 'someone-moved.jpg'])
        with (self.project.duplicates_data / 'saved.csv').open() as f:
            self.assertEqual(list(csv.reader(f))[1:], [['rescan.jpg', 'first.jpg']])
        self.assertEqual({p.name: p.read_bytes() for p in self.source.iterdir()}, self.before)

    def test_overlapping_sets_follow_your_choices(self):
        def run(*choices):
            groups = [{'files': list(files)} for files, _ in choices]
            answers = {answer_key(list(files)): {'duplicate': True, 'keep': keep, 'excluded': []}
                       for files, keep in choices}
            return plan(groups, answers)

        self.assertEqual(run(('ab', 'a'), ('ac', 'c')), {'a': 'c', 'b': 'c'})  # c beat a, which beat b
        self.assertEqual(run(('ab', 'b'), ('ac', 'c')), {'a': 'b'})           # b and c never compared
        self.assertEqual(run(('ab', 'a'), ('bc', 'b'), ('ca', 'c')), {})      # a circle: keep all


if __name__ == '__main__':
    unittest.main()
