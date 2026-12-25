"""A project is one folder for results and answers. Photos are read from its
originals/ folder, or from any other folder, where they stay."""
from pathlib import Path

SUFFIXES = {'.jpg', '.jpeg', '.png', '.heic', '.heif'}


class Project:
    """`photos` names a folder to read instead of originals/. `remember()` keeps
    that choice, and a project never switches to other photos afterwards, since
    saved answers are matched to photos by file name.

    Raises SystemExit for a switch, or if that folder and the project overlap.
    """

    def __init__(self, root, photos=None):
        self.root = Path(root).expanduser().resolve()
        self.rotated = self.root / 'rotated'      # written by `rotate --save`
        self.unique = self.root / 'unique'        # written by `duplicates --save`
        data = self.root / 'review-data'
        self.rotation_data = data / 'rotation'
        self.duplicates_data = data / 'duplicates'
        self._record = data / 'photos.txt'

        own = self.root / 'originals'
        recorded = Path(self._record.read_text(encoding='utf-8').strip()) if self._record.exists() else None
        self.originals = recorded or own          # only ever read
        if photos:
            wanted = Path(photos).expanduser().resolve()
            if wanted != self.originals:
                if recorded or data.exists() or (own.is_dir() and photos_in(own)):
                    raise SystemExit(f'This project already uses the photos in {self.originals}. '
                                     'Use a new project folder for other photos.')
                self.originals = wanted
        self.external = self.originals != own
        if self.external and (self.originals == self.root or self.originals in self.root.parents
                              or self.root in self.originals.parents):
            raise SystemExit('Keep the project folder and the photos folder separate, '
                             'with neither inside the other.')

    def remember(self):
        if self.external:
            self._record.parent.mkdir(parents=True, exist_ok=True)
            self._record.write_text(str(self.originals), encoding='utf-8')


def photos_in(folder):
    """Names of the photos under `folder`, relative to it, skipping hidden files."""
    names = []
    for path in folder.rglob('*'):
        name = path.relative_to(folder)
        if (path.suffix.lower() in SUFFIXES and path.is_file()
                and not any(part.startswith('.') for part in name.parts)):
            names.append(str(name))
    return sorted(names)
