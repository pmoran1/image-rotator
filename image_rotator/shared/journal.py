"""Answers and guesses kept as append-only JSON lines, one object per line."""
import json
import os
from pathlib import Path
import threading


class Journal:
    """Rows are keyed by their 'source' field; the latest row for a key wins.

    Safe to call from several threads. A line cut short by a crash is ignored.
    """

    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def latest(self):
        rows = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                try:
                    row = json.loads(line)
                    rows[row['source']] = row
                except (ValueError, KeyError):
                    pass
        return rows

    def add(self, row):
        """Returns only once the row is on disk."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            torn = False
            if self.path.exists() and self.path.stat().st_size:
                with self.path.open('rb') as previous:
                    previous.seek(-1, os.SEEK_END)
                    torn = previous.read(1) != b'\n'
            with self.path.open('a') as f:
                f.write(('\n' if torn else '') + json.dumps(row) + '\n')
                f.flush()
                os.fsync(f.fileno())
