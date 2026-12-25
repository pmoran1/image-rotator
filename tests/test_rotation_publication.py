"""Exercise both review cohorts, durable results and the rotation caller contract."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from image_rotator.cli import main
from image_rotator.project import Project
from image_rotator.rotation.workflow import RotationReview, publish, scan
from image_rotator.shared.batch import file_hash


class RotationPublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.sources = self.root / 'source'
        self.sources.mkdir()
        self.project = Project(self.root / 'review', self.sources)
        self.project.remember()
        Image.new('RGB', (50, 30), 'red').save(self.sources / 'sideways.png')
        Image.new('RGB', (30, 50), 'blue').save(self.sources / 'upright.jpg')
        (self.sources / 'bad.jpg').write_bytes(b'invalid')
        (self.sources / 'note.txt').write_text('not a photo')

    def prepare(self):
        scan(self.project, guess=lambda image: (90 if image.width > image.height else 0, .99))
        return RotationReview(self.project)

    def approve_samples(self, review):
        for item in review.items():
            if item['sample'] or item['unchanged_sample']:
                review.decide({'id': item['id'], 'angle': item['angle']})

    def test_review_resume_publish_and_retry_after_failure(self):
        review = self.prepare()
        before = {name: file_hash(self.sources / name) for name in review.names}
        self.assertEqual({k: x['sampled'] for k, x in review.report()['samples'].items()},
                         {'rotated': 1, 'unchanged': 1})
        with self.assertRaisesRegex(SystemExit, 'sampled'):
            publish(self.project, self.root / 'premature')
        self.approve_samples(review)
        reopened = RotationReview(self.project)
        self.assertEqual(reopened.samples, review.samples)
        self.assertEqual([p['outcome'] for p in reopened.items()], [None, 'correct', 'correct'])
        result = publish(self.project, self.root / 'copies')
        first = result.read_bytes()
        publication = json.loads(first)
        self.assertEqual(publication['ancestry'][0]['source_sha256'], before['sideways.png'])
        self.assertEqual(publication['ancestry'][0]['corrected_sha256'], file_hash(self.root / 'copies/sideways.png'))
        with Image.open(self.root / 'copies/sideways.png') as turned:
            self.assertEqual(turned.size, (30, 50))
        self.assertEqual(file_hash(self.root / 'copies/upright.jpg'), before['upright.jpg'])
        self.assertEqual(set(publication['skipped']), {'bad.jpg', 'note.txt'})
        with patch('image_rotator.rotation.workflow.NewFolder.write', side_effect=OSError('interrupted')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                publish(self.project, self.root / 'interrupted')
        self.assertEqual(result.read_bytes(), first)
        publish(self.project, self.root / 'retry')
        self.assertEqual({name: file_hash(self.sources / name) for name in before}, before)

    def test_caller_status_after_restart_and_changed_content_needs_review(self):
        review = self.prepare()
        self.approve_samples(review)
        main(['rotate', str(self.project.root), '--scan-only', '--no-browser'])
        status = json.loads((self.project.rotation_data / 'status.json').read_text())
        self.assertEqual(status['state'], 'waiting_for_review')
        self.assertEqual(status['resume'], str(self.project.root))
        main(['rotate', str(self.project.root), '--publish', '--export', str(self.root / 'copies')])
        published = json.loads((self.project.rotation_data / 'status.json').read_text())
        self.assertEqual(published['attempt_id'], status['attempt_id'])
        self.assertEqual(published['state'], 'complete')
        self.assertTrue(Path(published['publication']).is_file())
        Image.new('RGB', (50, 30), 'green').save(self.sources / 'sideways.png')
        newer = self.prepare()
        turned = next(p for p in newer.items() if p['name'] == 'sideways.png')
        self.assertIsNone(turned['outcome'])
        with self.assertRaisesRegex(SystemExit, 'sampled'):
            publish(self.project, self.root / 'changed')

    def test_heif_sources_and_corrected_copy_keep_their_format(self):
        sideways = self.sources / 'sideways.HEIC'
        upright = self.sources / 'upright.heif'
        Image.new('RGB', (50, 30), 'red').save(sideways, format='HEIF')
        Image.new('RGB', (30, 50), 'blue').save(upright, format='HEIF')
        originals = {path: file_hash(path) for path in (sideways, upright)}

        review = self.prepare()
        self.approve_samples(review)
        export = self.root / 'copies'
        result = json.loads(publish(self.project, export).read_text())

        coverage = {row['name']: row['sha256'] for row in result['coverage']}
        self.assertEqual(coverage[sideways.name], originals[sideways])
        self.assertEqual(coverage[upright.name], originals[upright])
        corrected = export / sideways.name
        with Image.open(corrected) as image:
            image.load()
            self.assertEqual((image.format, image.size), ('HEIF', (30, 50)))
        corrected_row = next(row for row in result['ancestry'] if row['name'] == sideways.name)
        self.assertEqual(corrected_row['corrected_sha256'], file_hash(corrected))
        self.assertEqual(file_hash(export / upright.name), originals[upright])
        self.assertEqual({path: file_hash(path) for path in originals}, originals)
