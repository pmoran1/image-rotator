"""Guess, review and save rotations. Photos in originals/ are only read."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import io
import json
from pathlib import Path
import random
import shutil
import subprocess

from PIL import Image, ImageOps

from image_rotator.project import photos_in
from image_rotator.rotation import orientation
from image_rotator.shared import WORKERS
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


def scan(project, model=None, threshold=None, guess=None):
    """Guess every photo this model has not yet seen. Safe to stop and rerun."""
    spec = _spec(project, model, threshold)
    used = orientation.fingerprint(spec)
    report = Journal(project.rotation_data / 'predictions.jsonl')
    done = {name for name, row in report.latest().items() if 'error' not in row and row.get('model') == used}
    todo = [name for name in photos_in(project.originals) if name not in done]
    print(f'{len(done)} photos already checked, {len(todo)} to go', flush=True)
    if todo:
        guess = guess or orientation.load(spec)

    def one(name):
        try:
            with Image.open(project.originals / name) as raw:
                angle, confidence = guess(ImageOps.exif_transpose(raw))
            return {'source': name, 'model': used, 'angle_ccw': angle, 'confidence': confidence}
        except Exception as exc:
            return {'source': name, 'model': used, 'error': str(exc)}

    errors = []
    with ThreadPoolExecutor(WORKERS) as pool:
        for n, row in enumerate(pool.map(one, todo), 1):
            report.add(row)
            if 'error' in row:
                errors.append(f"{row['source']}: {row['error']}")
            if n % 200 == 0 or n == len(todo):
                print(f'Checking which way up: {n}/{len(todo)}', flush=True)
    if errors:
        print(f'{len(errors)} photos could not be checked. First: {errors[0]}', flush=True)
    project.rotation_data.mkdir(parents=True, exist_ok=True)
    (project.rotation_data / 'model.json').write_text(json.dumps(spec, indent=2))


def make_server(project, port=0):
    source = project.originals
    threshold = _spec(project)['threshold']
    names = photos_in(source)
    predictions = Journal(project.rotation_data / 'predictions.jsonl').latest()
    decisions = Journal(project.rotation_data / 'decisions.jsonl')
    # A fixed random sample of the rotations the model makes on its own, for spot checks.
    rotated = [n for n in names if resolve(predictions.get(n), None, threshold)[0]]
    sample = set(random.Random(1).sample(rotated, min(100, len(rotated))))

    def items():
        saved = decisions.latest()
        out = []
        for i, name in enumerate(names):
            p = predictions.get(name, {})
            angle, status = resolve(p, saved.get(name), threshold)
            confident = p.get('confidence', 0) >= threshold
            out.append({'id': i, 'name': name, 'angle': angle, 'status': status,
                        'guess': p.get('angle_ccw'), 'confidence': p.get('confidence'),
                        'held': not confident, 'sample': name in sample,
                        'rotated': confident and p['angle_ccw'] != 0})
        return out

    def decide(body):
        number, angle = body['id'], body['angle']
        if not 0 <= number < len(names) or angle not in (0, 90, 180, 270):
            raise ValueError
        decisions.add({'source': names[number], 'angle_ccw': angle})

    return review_server(port, PAGE, [source / n for n in names], items, decide)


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
        data = io.BytesIO()
        image.rotate(angle, expand=True).save(data, kind, **options)
        return data.getvalue(), 'lossless' if kind == 'PNG' else 're-encoded'


def save(project, threshold=None):
    """Write every photo, the right way up, into a new folder."""
    threshold = _spec(project, threshold=threshold)['threshold']
    predictions = Journal(project.rotation_data / 'predictions.jsonl').latest()
    decisions = Journal(project.rotation_data / 'decisions.jsonl').latest()
    if not predictions and not decisions:
        raise SystemExit('Nothing to save yet. Run this command without --save first.')
    names = photos_in(project.originals)
    folder = NewFolder(project.rotated, project.originals)

    def write(name):
        angle, status = resolve(predictions.get(name), decisions.get(name), threshold)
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
