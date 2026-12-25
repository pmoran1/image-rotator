# image-rotator

A command-line tool for scanned photos. It rotates them upright using an image
classification model and finds pictures that were scanned more than once. You
review uncertain results in a web page served from your own computer.

Photos are processed locally. Source files are not modified.

The [pipeline design plan](plans/design-plan.md) covers the proposed JSON handoff
and migration of duplicate checking to a standalone utility. The commands below
describe the current release.

## Requirements

- [uv](https://docs.astral.sh/uv/), or Python 3.10 to 3.14
- JPEG, PNG, HEIC or HEIF photos
- Optional: `jpegtran` (part of libjpeg), for lossless JPEG rotation
- An internet connection for the first run, to download the model

## Install

From the project's code folder, with uv:

```sh
uv tool install --python 3.12 .
```

If the `image-rotator` command is not found, run `uv tool update-shell` and open
a new terminal. To update after changing the code, add `--reinstall`.

Without uv:

```sh
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install .
```

## Usage

```sh
image-rotator rotate my-project --photos /path/to/photos    # classify, then review
image-rotator rotate my-project --save                      # write my-project/rotated
image-rotator duplicates my-project                         # compare, then review
image-rotator duplicates my-project --save                  # write my-project/unique
```

`my-project` is a folder for results and review answers. It is created if needed.

`--photos` reads a folder where it is, including subfolders: a local disk, USB
drive, memory card or network drive. It must be separate from the project folder,
with neither inside the other. The project stores the path, so it is only needed
once, and a project cannot be switched to a different folder. Instead of using
`--photos`, you can copy photos into `my-project/originals`.

To find duplicates without rotating, run `duplicates` with `--photos` first.

| Option | Commands | Effect |
| --- | --- | --- |
| `--photos FOLDER` | `rotate`, `duplicates` | Read photos from this folder |
| `--save` | `rotate`, `duplicates` | Write the result folder |
| `--model NAME` | `rotate` | Use another model (not with `--save`) |
| `--confidence 0.8` | `rotate` | Change the review threshold |
| `--rescan` | `duplicates` | Compare again, keeping earlier answers |
| `--port 8000` | `rotate`, `duplicates` | Port for the review page (default: any free port) |
| `--no-browser` | `rotate`, `duplicates` | Do not open the browser |

## Reviewing rotations

The page first lists photos below the confidence threshold. The menu at the top
also offers photos the model will rotate, a random sample of up to 100 of those,
and all photos.

| Key | Action |
| --- | --- |
| ← → | Rotate 90° |
| Enter or Space | Save and show the next photo |
| ↑ ↓ | Previous, skip |

Answers are saved immediately. Press Ctrl+C in the terminal to stop the server.
Running the command again continues where you left off.

## Reviewing duplicates

Sets the tool considers duplicates and pairs it is unsure of are listed
separately.

| Key | Action |
| --- | --- |
| Click a photo, or 1–9 | Duplicates: keep this one |
| Enter | Not duplicates: keep all |
| ↑ ↓ | Previous, skip |
| Hold Space | Zoom all photos at the same point |

In sets of three or more, a button under each photo marks it as not belonging to
the set.

The match score (0 to 100) combines how much of the picture differs with how
accurately one photo lines up over the other. It is not a probability.

## What is saved

```
my-project/
  originals/     input, if --photos was not used
  rotated/       from rotate --save
  unique/        from duplicates --save
  review-data/   model guesses, your answers, and CSV reports
```

`--save` refuses to write into an existing folder. Rename or move the earlier
result to save again.

`rotate --save` applies your answer where you gave one, otherwise the model's
guess if it meets the threshold. Other photos are copied unrotated.

| Case | Output |
| --- | --- |
| No rotation | Exact copy |
| PNG | Rotated without loss |
| JPEG, where `jpegtran` can rotate without loss | Rotated without loss |
| Other JPEG | Re-encoded at quality 98, no chroma subsampling; the file is usually larger |
| HEIC or HEIF | The rotated primary image is exported as a new HEIF file at quality 98. The original retains its HDR and auxiliary images. |

`duplicates` reads `rotated` if it exists, otherwise the original photos.
`duplicates --save` copies every photo except the ones you passed over when
choosing which copy to keep. Sets you rejected or did not answer are copied in
full.

## Models

| Name | Hugging Face repository | Download | Licence |
| --- | --- | --- | --- |
| `tinylens` (default) | [tinylens/image-orientation-small](https://huggingface.co/tinylens/image-orientation-small) | 22 MB | Apache-2.0 |
| `efficientnet` | [DuarteBarbosa/deep-image-orientation-detection](https://huggingface.co/DuarteBarbosa/deep-image-orientation-detection) | 81 MB | MIT |

```sh
image-rotator rotate my-project --model efficientnet
```

The project remembers the model. The default threshold is 0.9. Confidence values
are not comparable between models.

Other ONNX classifiers can be described in a JSON file and passed as
`--model my-model.json`:

```json
{
  "repo": "someone/some-orientation-model",
  "file": "model.onnx",
  "size": 224,
  "fit": "pad",
  "turns": [0, 90, 180, 270]
}
```

| Field | Meaning |
| --- | --- |
| `repo`, `file`, `revision` | Hugging Face download; `revision` pins a version |
| `path` | Local `.onnx` file, instead of the above |
| `turns` | For each model output, degrees anticlockwise needed to correct the photo |
| `size` | Side length of the square input image |
| `fit` | `pad` keeps the aspect ratio and fills the rest; `stretch` resizes to `resize`, then centre-crops |
| `mean`, `std` | Per-channel normalisation, if the model requires it |
| `threshold` | Confidence below which a photo is left for review |

Models order their outputs differently, so check `turns` against the model's
documentation.

## Google Drive

Optional. It copies the JPEG and PNG files of one Drive folder into
`my-project/originals`.

1. In the Google Cloud console, enable the Drive API and create an OAuth client
   of type "Desktop app".
2. Copy `.env.example` to `.env` and add the client ID and secret.
3. From the folder containing `.env`, run:

```sh
image-rotator download my-project --drive-folder "Folder name"
```

A browser window opens for the first sign-in. Access is read-only. Downloads are
checked against Drive's checksums, and files with the same name are numbered
rather than overwritten. Run the command again to retry failures or fetch new
photos.

## Limitations

- Rotation is in 90° steps only. Skewed scans are not straightened.
- The models make mistakes, including confident ones. Spot-check the results.
- Each photo is compared with its most likely matches, not with every photo, so
  some duplicates can be missed.
- Two photos of a still scene taken moments apart can be reported as duplicates.
- HEIC and TIFF files are ignored.

## Development

```
image_rotator/
  cli.py          command-line arguments
  project.py      project folder and photo location
  drive.py        Google Drive download
  rotation/       models, review page, saving
  duplicates/     matching, review page, saving
  shared/         review server, answer log, writing to new folders
tests/
```

Run the tests with `python -m unittest` in an environment where the project is
installed. They need no network or model download. See [AGENTS.md](AGENTS.md) for design
notes.

## Reviewed batches and local callers

Use a separate project folder for each selected batch. An optional `--members`
file contains a JSON list of paths relative to `--photos`. Rotation remembers
the selection for the next run.

```sh
image-rotator rotate scan-review --photos /path/to/scans --members sample.json --scan-only
image-rotator rotate scan-review
image-rotator rotate scan-review --publish --export /path/to/fresh-rotated-copies
```

Review or defer each item in **Spot check proposed turns** and **Spot check
Photos left as scanned** before release. Omit `--export` to publish reviewed
coverage alone. Optional `--include-held` copies
unresolved Photos exactly. Originals remain eligible when no corrected copy is
offered. Use a fresh export path when retrying an interrupted copy.

The project keeps `report.json`, `status.json` and `published.json` in the
rotation review-data folder. The status has an attempt ID, state, phase, elapsed
time, progress when available, a stable resume reference, and a loopback review
URL while review is running. A local caller can reopen the project with the same
command or inspect a draft with `--scan-only`. Only a completed release sets
`publication` in status. The version 1 publication records completed coverage,
source and corrected-copy SHA-256 identities, the copy method and the verified
export membership. The existing `--save` command remains available for a
standalone copy and CSV report.
