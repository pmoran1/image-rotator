"""Find repeat scans, review them, and save one copy of each picture. Photos are only read."""
import collections
import csv
import io
from pathlib import Path

from PIL import Image

from image_rotator.duplicates.matching import find_matches
from image_rotator.project import photos_in
from image_rotator.shared.journal import Journal
from image_rotator.shared.new_folder import NewFolder
from image_rotator.shared.review_server import review_server

PAGE = Path(__file__).with_name('page.html')


def _joined(links):
    """Sets of names connected by the (a, b) links."""
    parent = {}

    def find(name):
        parent.setdefault(name, name)
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    for a, b in links:
        parent[find(a)] = find(b)
    sets = collections.defaultdict(set)
    for name in list(parent):
        sets[find(name)].add(name)
    return list(sets.values())


def _csv(rows):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode()


def _source(project):
    """The folder the list was made from."""
    record = project.duplicates_data / 'source.txt'
    if not record.exists():
        raise SystemExit('No list of duplicates yet. Run this command without --save first.')
    source = project.rotated if record.read_text().strip() == 'rotated' else project.originals
    if not source.is_dir():
        raise SystemExit(f'The list was made from {source}, which is not there. Run again with --rescan.')
    if source == project.originals and project.rotated.is_dir():
        print('Note: this list uses the unrotated photos. Add --rescan to use the rotated ones.', flush=True)
    return source


def scan(project, again=False):
    """Write duplicates.csv (sets to review) and scores.csv. Kept if already there, unless `again`.

    Compares the rotated photos if they have been saved, otherwise the originals.
    """
    work = project.duplicates_data
    if (work / 'source.txt').exists() and not again:
        print(f'Using the existing list for {_source(project)} (--rescan to search again)', flush=True)
        return
    source = project.rotated if project.rotated.is_dir() else project.originals
    print(f'Looking for duplicates in {source}', flush=True)
    matches = find_matches(source, photos_in(source))
    sure = [m for m in matches if m.same_scan]
    sets = sorted(sorted(s) for s in _joined((m.a, m.b) for m in sure))
    home = {name: i for i, names in enumerate(sets) for name in names}
    unsure = {}  # one pair to look at for each two pictures still in doubt
    for m in matches:
        a, b = home.get(m.a, m.a), home.get(m.b, m.b)
        if not m.same_scan and a != b:
            unsure.setdefault(frozenset((a, b)), [m.a, m.b])

    rows = [['status', 'group', 'file', 'note']]
    for i, names in enumerate(sets):
        inside = [m for m in sure if m.a in names]
        notes = []
        if any(m.coverage < .85 for m in inside):
            notes.append('cropped or framed differently: one copy shows more than another')
        if any(m.turned for m in inside):
            notes.append('turned differently from each other: check rotation')
        rows += [['duplicate', i + 1, name, '; '.join(notes)] for name in names]
    for i, names in enumerate(sorted(unsure.values())):
        rows += [['check', i + 1, name, 'may be separate shots'] for name in names]

    work.mkdir(parents=True, exist_ok=True)
    (work / 'duplicates.csv').write_bytes(_csv(rows))
    (work / 'scores.csv').write_bytes(_csv([['file_a', 'file_b', 'difference', 'alignment_px', 'score']] + [
        [m.a, m.b, m.difference, m.alignment, m.score] for m in matches]))
    (work / 'source.txt').write_text('rotated' if source == project.rotated else 'originals')
    print(f'{len(sets)} pictures scanned more than once; {len(unsure)} pairs to check.', flush=True)


def read_groups(work):
    """The sets listed in duplicates.csv."""
    groups = {}
    with (work / 'duplicates.csv').open(newline='', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            group = groups.setdefault((row['status'], int(row['group'])),
                                      {'status': row['status'], 'note': row['note'], 'files': []})
            group['files'].append(row['file'])
    return list(groups.values())


def answer_key(files):
    """Names a set by its photos, so answers survive the list being regenerated."""
    return '|'.join(sorted(files))


def _scores(work):
    path = work / 'scores.csv'
    if not path.exists():
        return {}
    with path.open(newline='', encoding='utf-8') as f:
        return {frozenset((r['file_a'], r['file_b'])): int(r['score']) for r in csv.DictReader(f) if r['score']}


def make_server(project, port=0):
    source, work = _source(project), project.duplicates_data
    groups, scores = read_groups(work), _scores(work)
    answers = Journal(work / 'decisions.jsonl')
    names = sorted({name for group in groups for name in group['files']})
    number = {name: i for i, name in enumerate(names)}
    if not all((source / name).is_file() for name in names):
        raise SystemExit('Some listed photos are gone. Run again with --rescan.')

    def describe(name):
        with Image.open(source / name) as image:
            width, height = image.size
        return {'id': number[name], 'name': name, 'width': width, 'height': height,
                'kb': (source / name).stat().st_size // 1024}

    described = {name: describe(name) for name in names}

    def items():
        saved = answers.latest()
        out = []
        for i, group in enumerate(groups):
            files = group['files']
            # Each photo's closest match in its set, and the weakest of those for the set.
            best = {a: max((scores[p] for b in files if (p := frozenset((a, b))) in scores), default=None)
                    for a in files}
            answer = saved.get(answer_key(files))
            out.append({'id': i, 'status': group['status'], 'note': group['note'],
                        'score': None if None in best.values() else min(best.values()),
                        'files': [{**described[n], 'score': best[n]} for n in files],
                        'answer': answer and {'duplicate': answer['duplicate'],
                                              'keep': number.get(answer.get('keep')),
                                              'excluded': [number[n] for n in answer['excluded']]}})
        return out

    def decide(body):
        if body['id'] < 0 or not isinstance(body['duplicate'], bool):
            raise ValueError
        files = groups[body['id']]['files']
        keep, excluded = None, []
        if body['duplicate']:
            excluded = [names[i] for i in body['excluded']]
            keep = names[body['keep']]
            if (body['keep'] < 0 or keep not in files or keep in excluded
                    or not set(excluded) <= set(files) or len(files) - len(set(excluded)) < 2):
                raise ValueError
        answers.add({'source': answer_key(files), 'duplicate': body['duplicate'],
                     'keep': keep, 'excluded': excluded})

    return review_server(port, PAGE, [source / n for n in names], items, decide)


def plan(groups, answers):
    """Map each photo to leave out onto a photo kept in its place.

    Answered sets that share a photo are joined. Choosing one photo over another counts
    against the other, so the photo kept is one you never passed over. If two such photos
    were never compared with each other, both are kept.
    """
    links, passed_over, chosen = [], collections.defaultdict(set), set()
    for group in groups:
        answer = answers.get(answer_key(group['files']))
        if answer and answer['duplicate']:
            inside = [n for n in group['files'] if n not in answer['excluded']]
            links += [(inside[0], n) for n in inside]
            chosen.add(answer['keep'])
            for name in inside:
                if name != answer['keep']:
                    passed_over[name].add(answer['keep'])
    left_out = {}
    for names in _joined(links):
        # Choices that go round in a circle leave no clear winner: keep every chosen photo.
        kept = {n for n in names if not passed_over.get(n)} or names & chosen
        for name in names - kept:
            left_out[name] = sorted(passed_over[name] & kept or kept)[0]
    return left_out


def save(project):
    """Copy all but the unwanted copies. Denied and unanswered sets are kept whole."""
    source, work = _source(project), project.duplicates_data
    left_out = plan(read_groups(work), Journal(work / 'decisions.jsonl').latest())
    names = photos_in(source)
    folder = NewFolder(project.unique, source)
    for name in names:
        if name not in left_out:
            folder.write(name, (source / name).read_bytes())
    report = work / 'saved.csv'
    with report.open('w', newline='', encoding='utf-8') as f:
        csv.writer(f).writerows([['left_out', 'kept_instead'], *sorted(left_out.items())])
    print(f'Saved {len(names) - len(left_out)} of {len(names)} photos to {folder.path}; left out {len(left_out)}.')
    print(f'What was left out: {report}')
