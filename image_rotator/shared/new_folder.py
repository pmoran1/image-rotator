"""The one way these tools write photos: into a folder that did not exist before."""
from pathlib import Path

from image_rotator.shared.batch import relative_name


class NewFolder:
    """Creates `path`, refusing if it exists or overlaps any of `sources`.

    Raises SystemExit on refusal, so nothing existing can be overwritten.
    """

    def __init__(self, path, *sources):
        self.path = Path(path).resolve()
        for source in (Path(s).resolve() for s in sources):
            if self.path == source or source in self.path.parents or self.path in source.parents:
                raise SystemExit(f'The new folder must be separate from {source}.')
        if self.path.exists():
            raise SystemExit(f'{self.path} already exists. Choose a new folder, so nothing is overwritten.')
        self.path.mkdir(parents=True)

    def write(self, name, data):
        """Write the bytes to `name` inside the folder and read them back to check."""
        target = self.path / relative_name(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as f:
            f.write(data)
        if target.read_bytes() != data:
            raise SystemExit(f'Written file does not match its data: {target}')
