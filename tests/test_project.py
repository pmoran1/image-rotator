"""Reading photos where they are, without copying them into the project."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from image_rotator.cli import main
from image_rotator.project import Project
from image_rotator.rotation import workflow


class LocalFolderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.photos, self.work = self.root / 'my photos', self.root / 'project'
        self.photos.mkdir()
        Image.new('RGB', (40, 20), 'red').save(self.photos / 'a.jpg')
        self.before = (self.photos / 'a.jpg').read_bytes()

    def test_photos_are_read_where_they_are_and_remembered(self):
        first = Project(self.work, self.photos)
        first.remember()
        later = Project(self.work)
        self.assertEqual(later.originals, self.photos)
        with contextlib.redirect_stdout(io.StringIO()):
            workflow.scan(later, guess=lambda image: (90, .99))
            workflow.save(later)
        with Image.open(self.work / 'rotated/a.jpg') as image:
            self.assertEqual(image.size, (20, 40))
        self.assertEqual([p.name for p in self.photos.iterdir()], ['a.jpg'])
        self.assertEqual((self.photos / 'a.jpg').read_bytes(), self.before)

    def test_refuses_overlapping_folders_and_switching_photos(self):
        for project in (self.photos, self.photos / 'work', self.root):
            with self.assertRaises(SystemExit):
                Project(project, self.photos)
        Project(self.work, self.photos).remember()
        with self.assertRaises(SystemExit):
            Project(self.work, self.root / 'other')
        with self.assertRaises(SystemExit):
            main(['download', str(self.work), '--drive-folder', 'x'])  # would write among your photos

    def test_a_folder_with_no_photos_is_not_remembered(self):
        with self.assertRaises(SystemExit):
            main(['rotate', str(self.work), '--photos', str(self.root / 'missing')])
        self.assertFalse(self.work.exists())


if __name__ == '__main__':
    unittest.main()
