"""The shared modules and the model loader, tested through their interfaces."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from image_rotator.rotation import orientation
from image_rotator.shared.journal import Journal
from image_rotator.shared.new_folder import NewFolder


class Session:
    """A stand-in model that always returns `output`."""

    def __init__(self, shape, output):
        self.shape, self.output = shape, output

    def get_inputs(self):
        return [type('Input', (), {'name': 'pixels', 'shape': self.shape})]

    def run(self, _, inputs):
        assert list(inputs['pixels'].shape) == self.shape and inputs['pixels'].dtype == np.float32
        return [np.array([self.output])]


class SharedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_latest_row_wins_after_a_torn_line(self):
        journal = Journal(self.root / 'log.jsonl')
        journal.add({'source': 'a', 'value': 1})
        with journal.path.open('a') as f:
            f.write('{"source": "a')
        journal.add({'source': 'a', 'value': 2})
        self.assertEqual(journal.latest()['a']['value'], 2)

    def test_new_folder_never_overwrites(self):
        source = self.root / 'source'
        source.mkdir()
        folder = NewFolder(self.root / 'out', source)
        folder.write('deep/a.jpg', b'one')
        with self.assertRaises(FileExistsError):
            folder.write('deep/a.jpg', b'two')
        for refused in (self.root / 'out', source, source / 'inside', self.root):
            with self.assertRaises(SystemExit):
                NewFolder(refused, source)
        self.assertEqual((self.root / 'out/deep/a.jpg').read_bytes(), b'one')

    def test_each_model_file_says_what_its_outputs_mean(self):
        image = Image.new('RGB', (500, 200))
        first = orientation.load(orientation.read_spec('tinylens'), Session([1, 3, 224, 224], [.01, .97, .01, .01]))
        self.assertEqual(first(image), (90, .97))
        rounded = orientation.load(orientation.read_spec(), Session([1, 3, 224, 224], [0, .996, 0, 0]))
        self.assertEqual(rounded(image), (90, .996))  # not treated as a raw score
        # Raw scores, outputs in the other order.
        second = orientation.load(orientation.read_spec('efficientnet'), Session([1, 3, 384, 384], [0, 9, 0, 0]))
        angle, confidence = second(image)
        self.assertEqual(angle, 270)
        self.assertGreater(confidence, .99)

    def test_your_own_model_file(self):
        path = self.root / 'mine.json'
        path.write_text(json.dumps({'path': 'mine.onnx', 'size': 64, 'turns': [0, 180]}))
        spec = orientation.read_spec(str(path))
        self.assertEqual(spec['path'], str(self.root / 'mine.onnx'))
        self.assertEqual(orientation.load(spec, Session([1, 64, 64, 3], [.2, .8]))(Image.new('RGB', (9, 9))), (180, .8))
        path.write_text(json.dumps({'path': 'mine.onnx', 'size': 64, 'turns': [0, 45]}))
        with self.assertRaises(SystemExit):
            orientation.read_spec(str(path))


if __name__ == '__main__':
    unittest.main()
