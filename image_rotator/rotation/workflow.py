"""Guess, review and save rotations. Photos in originals/ are only read."""
from collections import Counter
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
import csv
import io
import json
from pathlib import Path
import shutil
import subprocess
from time import monotonic

from PIL import Image, ImageOps

from image_rotator.project import SUFFIXES
from image_rotator.rotation import orientation
from image_rotator.shared import WORKERS
from image_rotator.shared.batch import (
    atomic_json, file_hash, read_json, relative_name, require_sample_review,
    review_samples, sample_summary,
)
from image_rotator.shared.journal import Journal
from image_rotator.shared.new_folder import NewFolder
from image_rotator.shared.review_server import review_server

PAGE = Path(__file__).with_name('page.html')


def resolve(prediction, decision, threshold):
    """Return (anticlockwise degrees, status). Your decision beats the model."""
    if decision:
        return decision['angle_ccw'], 'reviewed'
    if not prediction or 'error' in prediction or prediction['confidence'] < threshold:
        return 0, 'needs review'
    return prediction['angle_ccw'], 'model'


def _spec(project, model=None, threshold=None):
    """The project's model: the one asked for, else the one used last time."""
    saved = project.rotation_data / 'model.json'
    if model:
        spec = orientation.read_spec(model)
    elif saved.exists():
        spec = json.loads(saved.read_text())
    else:
        spec = orientation.read_spec()
    if threshold is not None:
        spec['threshold'] = threshold
    return spec


def selection(project, manifest=None):
    path = project.rotation_data / 'selection.json'
    recorded = read_json(path)
    if manifest is not None:
        names = read_json(manifest)
        if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
            raise SystemExit('The members file must contain a nonempty JSON list of relative paths.')
        names = sorted({str(relative_name(n)) for n in names})
        if recorded is not None and recorded != names:
            raise SystemExit('Use a new project for a different batch selection.')
        atomic_json(path, names)
        return names
    return recorded


def _inventory(project):
    names = selection(project)
    if names is None:
        names = sorted(str(path.relative_to(project.originals))
                       for path in project.originals.rglob('*') if path.is_file()
                       and not any(part.startswith('.') for part in path.relative_to(project.originals).parts))
    hashes, skipped = {}, {}
    for name in names:
        path = project.originals / relative_name(name)
        if path.suffix.lower() not in SUFFIXES:
            skipped[name] = 'unsupported format'
            continue
        if not path.resolve().is_relative_to(project.originals):
            skipped[name] = 'outside the source folder'
            continue
        try:
            hashes[name] = file_hash(path)
        except OSError:
            skipped[name] = 'unreadable or missing'
    return hashes, skipped


def scan(project, model=None, threshold=None, guess=None, progress=None):
    """Guess each current photo this model has not seen. Safe to stop and rerun."""
    started = monotonic()
    spec = _spec(project, model, threshold)
    used = orientation.fingerprint(spec)
    journal = Journal(project.rotation_data / 'predictions.jsonl')
    old = journal.latest()
    hashes, skipped = _inventory(project)
    todo = [(name, identity) for name, identity in hashes.items()
            if (r := old.get(name, {})).get('model') != used or r.get('hash') != identity or 'error' in r]
    print(f'{len(hashes) - len(todo)} photos already checked, {len(todo)} to go', flush=True)
    if todo:
        guess = guess or orientation.load(spec)

    def one(item):
        name, identity = item
        row = {'source': name, 'model': used, 'hash': identity}
        try:
            with Image.open(project.originals / name) as raw:
                angle, confidence = guess(ImageOps.exif_transpose(raw))
            if file_hash(project.originals / name) != identity:
                raise OSError('source changed during analysis')
            return {**row, 'angle_ccw': angle, 'confidence': confidence}
        except Exception as exc:
            return {**row, 'error': str(exc)}

    atomic_json(project.rotation_data / 'model.json', spec)
    with ThreadPoolExecutor(WORKERS) as pool:
        for n, row in enumerate(pool.map(one, todo), 1):
            journal.add(row)
            if n % 200 == 0 or n == len(todo):
                print(f'Checking which way up: {n}/{len(todo)}', flush=True)
                if progress:
                    progress(len(hashes) - len(todo) + n, len(hashes) + len(skipped))
    previous = read_json(project.rotation_data / 'scan.json', {})
    elapsed = monotonic() - started if todo or not previous else previous['elapsed_seconds']
    atomic_json(project.rotation_data / 'scan.json', {'elapsed_seconds': elapsed, 'skipped': skipped})
    return RotationReview(project, hashes=hashes).report()


class RotationReview:
    def __init__(self, project, threshold=None, hashes=None):
        self.project = project
        self.work = project.rotation_data
        self.spec = _spec(project, threshold=threshold)
        self.model = orientation.fingerprint(self.spec)
        self.scan = read_json(self.work / 'scan.json', {})
        self.hashes, self.skipped = (_inventory(project) if hashes is None
                                     else (hashes, self.scan.get('skipped', {})))
        self.names = sorted(self.hashes)
        self.predictions = {
            n: p for n, p in Journal(self.work / 'predictions.jsonl').latest().items()
            if self.hashes.get(n) == p.get('hash') and p.get('model') == self.model
        }
        self.decisions = Journal(self.work / 'decisions.jsonl')
        self.keys = {n: json.dumps([n, h], ensure_ascii=False) for n, h in self.hashes.items()}
        self.legacy_bindings = self._bind_legacy()
        cohorts = {'rotated': [], 'unchanged': []}
        for name, p in self.predictions.items():
            if 'error' not in p:
                bucket = 'rotated' if resolve(p, None, self.spec['threshold'])[0] else 'unchanged'
                cohorts[bucket].append(self.keys[name])
        self.samples = review_samples(self.work / 'samples.json', cohorts, [self.model, self.spec['threshold']])
        self.member_of = {key: bucket for bucket, keys in self.samples['samples'].items() for key in keys}

    def _bind_legacy(self):
        bindings_path = self.work / 'legacy-bindings.json'
        bindings = read_json(bindings_path, {})
        rows = self.decisions.latest()
        updated = dict(bindings)
        for name, identity in self.hashes.items():
            if name in rows and name not in bindings:
                source = self.project.originals / name
                updated[name] = (identity if source.stat().st_mtime_ns <= self.decisions.path.stat().st_mtime_ns
                                 else None)
        if updated != bindings:
            atomic_json(bindings_path, updated)
        return updated

    def answers(self):
        rows = self.decisions.latest()
        return {n: rows.get(key) or (rows.get(n) if self.legacy_bindings.get(n) == self.hashes[n] else None)
                for n, key in self.keys.items()}

    def report(self):
        answers = self.answers()
        outcomes = {self.keys[n]: answer['outcome'] for n, answer in answers.items()
                    if answer and answer.get('context') == self.samples['context'] and 'outcome' in answer}
        result = {
            'version': 1, 'producer': 'image-rotator',
            'model': {k: v for k, v in self.spec.items() if k != 'path'},
            'elapsed_seconds': self.scan.get('elapsed_seconds', 0),
            'counts': {'selected': len(self.names) + len(self.skipped),
                       'processed': sum('error' not in p for p in self.predictions.values()),
                       'proposed_rotations': len(self.samples['eligible']['rotated']),
                       'left_as_scanned': len(self.samples['eligible']['unchanged']),
                       'uncertain': sum('error' not in p and p['confidence'] < self.spec['threshold']
                                        for p in self.predictions.values())},
            'skipped': {**self.skipped, **{n: p['error'] for n, p in self.predictions.items() if 'error' in p}},
            'samples': sample_summary(self.samples, outcomes),
        }
        atomic_json(self.work / 'report.json', result)
        return result

    def items(self):
        saved = self.answers()
        out = []
        for i, name in enumerate(self.names):
            p = self.predictions.get(name, {})
            answer = saved[name]
            angle, status = _turn(p, answer, self.spec['threshold'])
            cohort = self.member_of.get(self.keys[name])
            confident = p.get('confidence', 0) >= self.spec['threshold']
            outcome = answer.get('outcome') if answer and answer.get('context') == self.samples['context'] else None
            out.append({'id': i, 'name': name, 'angle': angle, 'status': status,
                        'guess': p.get('angle_ccw'), 'confidence': p.get('confidence'),
                        'held': not confident, 'sample': cohort == 'rotated',
                        'unchanged_sample': cohort == 'unchanged', 'outcome': outcome,
                        'rotated': confident and p['angle_ccw'] != 0})
        return out

    def decide(self, body):
        number, angle = body['id'], body.get('angle')
        outcome = body.get('outcome')
        if type(number) is not int or not 0 <= number < len(self.names):
            raise ValueError
        if outcome not in (None, 'deferred') or (outcome != 'deferred' and angle not in (0, 90, 180, 270)):
            raise ValueError
        name = self.names[number]
        if file_hash(self.project.originals / name) != self.hashes[name]:
            raise ValueError('source changed')
        if outcome is None:
            proposed, _ = resolve(self.predictions.get(name), None, self.spec['threshold'])
            outcome = 'correct' if angle == proposed else ('rejected' if angle == 0 else 'corrected')
        self.decisions.add({'source': self.keys[name], 'angle_ccw': angle, 'outcome': outcome,
                            'context': self.samples['context']})
        self.report()


def _turn(prediction, answer, threshold):
    if answer and answer.get('outcome') == 'deferred':
        return 0, 'needs review'
    return resolve(prediction, answer, threshold)


def make_server(project, port=0, review=None):
    review = review or RotationReview(project)
    return review_server(port, PAGE, [project.originals / n for n in review.names],
                         review.items, review.decide, review.report)


def rotated_bytes(path, angle):
    """Return (file bytes, method). Lossless for PNG, and for JPEG where its layout allows."""
    with Image.open(path) as raw:
        kind = raw.format
        if kind == 'JPEG' and raw.getexif().get(274, 1) == 1 and shutil.which('jpegtran'):
            # jpegtran turns clockwise. -perfect refuses rather than cropping or garbling edges.
            result = subprocess.run(['jpegtran', '-copy', 'all', '-perfect', '-rotate', str(360 - angle),
                                     str(path)], capture_output=True)
            if result.returncode == 0:
                return result.stdout, 'lossless'
        image = ImageOps.exif_transpose(raw)
        options = {'exif': image.getexif(), 'icc_profile': raw.info.get('icc_profile')}
        if kind == 'JPEG':
            # High quality and full colour resolution: a scan's own settings lose visible
            # detail when saved a second time. Files come out several times larger.
            options.update(quality=98, subsampling=0)
        elif kind == 'HEIF':
            options['quality'] = 98
        data = io.BytesIO()
        image.rotate(angle, expand=True).save(data, kind, **options)
        return data.getvalue(), 'lossless' if kind == 'PNG' else 're-encoded'


def save(project, threshold=None):
    """Write every photo, the right way up, into a new folder."""
    review = RotationReview(project, threshold)
    threshold = review.spec['threshold']
    journal = Journal(review.work / 'predictions.jsonl')
    predictions = {
        n: row for n, row in journal.latest().items()
        if n in review.hashes and 'hash' not in row and 'error' not in row
        and row.get('model') == review.model
        and (project.originals / n).stat().st_mtime_ns <= journal.path.stat().st_mtime_ns
    }
    predictions.update(review.predictions)
    decisions = {n: row for n, row in review.answers().items() if row}
    if not predictions and not decisions:
        raise SystemExit('Nothing to save yet. Run this command without --save first.')
    names = review.names
    folder = NewFolder(project.rotated, project.originals)

    def write(name):
        angle, status = _turn(predictions.get(name), decisions.get(name), threshold)
        path = project.originals / name
        data, method = rotated_bytes(path, angle) if angle else (path.read_bytes(), 'exact copy')
        folder.write(name, data)
        return {'photo': name, 'turned_anticlockwise': angle, 'decided_by': status, 'method': method}

    with ThreadPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(write, names))
    report = project.rotation_data / 'saved.csv'
    with report.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    methods = Counter(row['method'] for row in rows)
    statuses = Counter(row['decided_by'] for row in rows)
    print(f'Saved {len(rows)} photos to {folder.path}')
    print(f"Your decisions: {statuses['reviewed']}. Model: {statuses['model']}. "
          f"Unsure and not reviewed, left as scanned: {statuses['needs review']}.")
    print(f"Exact copies: {methods['exact copy']}. Lossless rotations: {methods['lossless']}. "
          f"Re-encoded rotations: {methods['re-encoded']}.")
    print(f'Details: {report}')


def publish(project, export=None, include_held=False):
    """Release reviewed coverage once a new export has been written and verified."""
    review = RotationReview(project)
    report = review.report()
    require_sample_review(report['samples'])
    if not report['counts']['processed']:
        raise SystemExit('No analysed Photos are available to release. Run rotation first.')
    previous = read_json(project.rotation_data / 'published.json', {})
    complete = {n for n, p in review.predictions.items() if 'error' not in p}
    if {r['name'] for r in previous.get('coverage', [])} - complete:
        raise SystemExit('Previous coverage is incomplete. Restore the missing inputs or start a new batch.')
    folder = NewFolder(export, project.originals, project.rotation_data) if export is not None else None
    answers = review.answers()
    coverage, exported, ancestry = [], [], []
    for name, identity in review.hashes.items():
        prediction = review.predictions.get(name)
        if not prediction or 'error' in prediction:
            continue
        coverage.append({'name': name, 'sha256': identity})
        angle, state = _turn(prediction, answers.get(name), review.spec['threshold'])
        if folder is None or (state == 'needs review' and not include_held):
            continue
        source = project.originals / name
        if file_hash(source) != identity:
            raise SystemExit(f'Source changed during review: {name}')
        if angle:
            data, method = rotated_bytes(source, angle)
        else:
            data, method = source.read_bytes(), 'exact copy'
        copied = sha256(data).hexdigest()
        if (not angle and copied != identity) or file_hash(source) != identity:
            raise SystemExit(f'Source changed during export: {name}')
        folder.write(name, data)
        exported.append({'name': name, 'sha256': copied, 'source_sha256': identity, 'method': method})
        if copied != identity:
            ancestry.append({'source_sha256': identity, 'corrected_sha256': copied,
                             'name': name, 'angle_ccw': angle, 'method': method})
    if folder and any(file_hash(folder.path / row['name']) != row['sha256'] for row in exported):
        raise SystemExit('Verification failed for the rotation export.')
    path = project.rotation_data / 'published.json'
    result = {'version': 1, 'producer': 'image-rotator', 'source_root': str(project.originals),
              'coverage': coverage, 'ancestry': ancestry, 'skipped': report['skipped']}
    if folder:
        result['export'] = {'path': str(folder.path), 'files': exported, 'omitted': []}
    atomic_json(path, result)
    print(f'Published {len(coverage)} analysed Photos and verified {len(exported)} copies.', flush=True)
    return path
