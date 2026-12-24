"""Content identity, recorded review samples and atomic batch records."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import random
from tempfile import NamedTemporaryFile


def file_hash(path):
    digest = sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()

def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as temp:
        temporary = Path(temp.name)
        try:
            json.dump(data, temp, indent=2, ensure_ascii=False)
            temp.write('\n')
            temp.flush()
            os.fsync(temp.fileno())
            temp.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def project_lock(work):
    """One process may scan, review or release a project at a time."""
    work.mkdir(parents=True, exist_ok=True)
    with (work / '.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('This project is in use. Stop its review process before trying again.') from None
        yield


def review_samples(path, cohorts, context=None, limit=12):
    """Retain a sample while the model and eligible identities remain the same."""
    eligible = {name: sorted(keys) for name, keys in cohorts.items()}
    saved = read_json(path, {})
    if saved.get('eligible') != eligible or saved.get('context') != context:
        saved = {
            'context': context,
            'eligible': eligible,
            'samples': {name: random.SystemRandom().sample(keys, min(limit, len(keys)))
                        for name, keys in eligible.items()},
        }
        atomic_json(path, saved)
    return saved


def sample_summary(samples, outcomes):
    return {
        name: {
            'available': len(samples['eligible'][name]),
            'sampled': len(keys),
            'reviewed': sum(key in outcomes for key in keys),
            'outcomes': {outcome: sum(outcomes.get(key) == outcome for key in keys)
                         for outcome in ('correct', 'corrected', 'rejected', 'deferred')},
        }
        for name, keys in samples['samples'].items()
    }


def require_sample_review(summary):
    if any(item['reviewed'] < item['sampled'] for item in summary.values()):
        raise SystemExit('Review or defer each sampled item before releasing the batch.')


def relative_name(name):
    path = Path(name)
    if not path.parts or path.is_absolute() or '..' in path.parts:
        raise ValueError(f'Expected a relative photo path: {name}')
    return path
