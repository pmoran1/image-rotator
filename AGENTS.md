# image-rotator

A local command-line tool for scanned photo collections. It turns photos the right
way up and removes repeat scans, with a person reviewing doubtful cases in the
browser. `README.md` is the user guide; this file is for working on the code.

## Never risk a user's photos

People run this on photos that may have no other copy. These rules are the point
of the project, so keep them in any change:

- Source photos are only read. Never delete, move, rename or edit them.
- Photos are written only through `shared/new_folder.py`, into a folder that did
  not exist before. It refuses overlapping folders.
- A "removed" duplicate is one that is not copied into `unique/`.
- Google Drive access stays read-only, and a download never replaces a file.
- When in doubt, keep the photo and ask the person.

## Setup and tests

```sh
uv venv --python 3.12
uv pip install -e .
.venv/bin/python -m unittest
```

Python 3.10 to 3.14 (`onnxruntime` sets the ceiling). Tests use made-up images and
stand-in models and Drive services, so they need no network or model download.

Run the tool with `.venv/bin/image-rotator --help`.

## Layout

```
image_rotator/
  cli.py                 argument parsing only
  project.py             project folder layout, where photos are read from
  drive.py               optional Google Drive download
  rotation/
    workflow.py          scan, review server, save
    orientation.py       model files (models/*.json) -> guess(image)
    page.html            review page
  duplicates/
    workflow.py          scan, review server, plan(), save
    matching.py          find_matches(folder, names)
    page.html            review page
  shared/
    review_server.py     local web server used by both review pages
    journal.py           append-only JSON lines of guesses and answers
    new_folder.py        never-overwrite writes
tests/
```

## Design

Deep modules: a lot of behaviour behind a small interface, tested through that
interface. Add to an existing module before adding a layer. Pass dependencies in
(`guess`, `session`, `service`, `fetch`) so tests can replace them. Keep new
dependencies and options to a minimum; users should get by with the four commands
in the README.

## Things that are easy to get wrong

- **Angles** are degrees **anticlockwise** (Pillow's direction) everywhere,
  including `turns` in model files. `jpegtran` turns clockwise.
- **Model outputs** differ. Each model file states its own output order and image
  preparation. Compressed models' probabilities add to about 0.996, not 1, so do
  not apply softmax to them again.
- **Saved answers are matched by file name.** Rotation answers are keyed by
  relative path, duplicate answers by the sorted paths of the set joined with `|`.
  Changing either format, or letting a project switch photo folders, would lose
  answers or apply them to the wrong pictures.
- **Re-saving JPEGs** loses visible detail at the scan's own settings. Rotation is
  lossless where `jpegtran` allows, otherwise quality 98 with no subsampling.
- **Matching thresholds** (`matching.py`) were tuned against a person's judgement
  on scanned prints. The tests only cover clear cases, so compare results on a
  real collection before and after changing them.
- **The duplicate search is not exhaustive.** It compares likely partners only.
- **Review pages** are single HTML files with plain JavaScript and no build step.
  They depend on the field names returned by `items()`. Keep the server's `Host`
  and `Content-Type` checks; they stop other websites reaching it.
- **Long jobs** use `shared.WORKERS` (six at most) and print progress.

## Keep out of the repository

Photos, `.env`, tokens, model weights, and anyone's personal names or folder paths.

## Agent skills

### Issue tracker

Track issues in GitHub on `pmoran1/image-rotator` using `gh`. Read [issue tracker conventions](docs/agents/issue-tracker.md) before creating issues, linking dependencies or triaging.

### Triage labels

Use the five canonical labels in [triage labels](docs/agents/triage-labels.md).

### Domain docs

Use the single-context layout in [domain docs](docs/agents/domain.md). Read [the glossary](GLOSSARY.md) and relevant ADRs before changing domain behavior.

### Plans

Use the [build plan](plans/build-plan.md) to find implementation issues and the [design plan](plans/design-plan.md) for utility behavior. Use [the pipeline handoff](docs/image-pipeline.md) when changing review, coverage or published results.

### Branches and merging

Work on a `feature/` or `fix/` branch. Use `scripts/merge-pr` for merges. Read [branches, checks and merging](docs/agents/merging.md) before pushing to `main`, merging, or changing a check.
