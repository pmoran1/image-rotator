"""Which way up is a photo? Any small ONNX classifier can answer, described by a JSON file.

A model file holds:
  repo, revision, file   a Hugging Face download (or "path": a local .onnx file)
  turns                  for each model output, the degrees anticlockwise that fix the photo
  size                   width and height of the square the model looks at
  fit                    "pad" keeps the shape; "stretch" resizes to `resize`, then centre-crops
  mean, std              per-channel normalisation of 0-1 pixel values (default: none)
  threshold              guesses less confident than this wait for your review
"""
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

MODELS = Path(__file__).with_name('models')
DEFAULT = 'tinylens'


def read_spec(model=DEFAULT):
    """Return the settings for a built-in model name or a model .json file."""
    path = MODELS / f'{model}.json'
    if not path.is_file():
        path = Path(model).expanduser()
    if not path.is_file():
        names = ', '.join(sorted(p.stem for p in MODELS.glob('*.json')))
        raise SystemExit(f'No model "{model}". Use one of: {names}; or the path of a model .json file.')
    spec = json.loads(path.read_text())
    if 'path' in spec:
        spec['path'] = str((path.parent / Path(spec['path']).expanduser()).resolve())
    missing = [key for key in ('turns', 'size') if key not in spec]
    if 'path' not in spec:
        missing += [key for key in ('repo', 'file') if key not in spec]
    if missing or any(turn not in (0, 90, 180, 270) for turn in spec['turns']):
        raise SystemExit(f'{path} needs {", ".join(missing) or "turns of 0, 90, 180 or 270"}.')
    return {'threshold': .9, **spec}


def fingerprint(spec):
    """Changes whenever the model or the way photos are fed to it changes."""
    answers = {key: value for key, value in spec.items() if key != 'threshold'}
    return hashlib.sha256(json.dumps(answers, sort_keys=True).encode()).hexdigest()[:12]


def load(spec, session=None):
    """Return guess(image) -> (degrees anticlockwise to turn it, confidence 0-1).

    Downloads the model on first use. Confidence is the model's own figure, not a
    measured chance of being right. Pass `session` to use an already loaded model.
    """
    session = session or _session(spec)
    size, turns = spec['size'], spec['turns']
    mean = np.array(spec.get('mean', (0, 0, 0)), np.float32)
    std = np.array(spec.get('std', (1, 1, 1)), np.float32)
    wanted = session.get_inputs()[0]

    def guess(image):
        image = image.convert('RGB')
        if spec.get('fit', 'pad') == 'pad':
            small = ImageOps.contain(image, (size, size), Image.Resampling.BICUBIC)
            square = Image.new('RGB', (size, size), (128, 128, 128))
            square.paste(small, ((size - small.width) // 2, (size - small.height) // 2))
        else:
            side = spec.get('resize', size)
            edge = (side - size) // 2
            square = image.resize((side, side), Image.Resampling.BILINEAR).crop((edge, edge, edge + size, edge + size))
        x = (np.asarray(square, dtype=np.float32) / 255 - mean) / std
        if wanted.shape[-1] != 3:  # most models want channels first
            x = x.transpose(2, 0, 1)
        p = np.asarray(session.run(None, {wanted.name: x[None]})[0], dtype=np.float64).reshape(-1)
        if p.size != len(turns) or not np.isfinite(p).all():
            raise ValueError(f'The model gave {p.size} outputs; its file lists {len(turns)} turns')
        # Raw scores become probabilities. Compressed models' probabilities only roughly add to 1.
        if p.min() < 0 or abs(p.sum() - 1) > .05:
            p = np.exp(p - p.max())
            p /= p.sum()
        best = int(np.argmax(p))
        return turns[best], float(p[best])

    return guess


def _session(spec):
    import onnxruntime as ort
    path = spec.get('path')
    if not path:
        from huggingface_hub import hf_hub_download
        args = {'repo_id': spec['repo'], 'filename': spec['file'], 'revision': spec.get('revision')}
        try:
            path = hf_hub_download(**args, local_files_only=True)
        except OSError:
            print(f"Downloading the model {spec['repo']} (first time only)...", flush=True)
            path = hf_hub_download(**args)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1  # photos are already processed in parallel
    return ort.InferenceSession(path, options, providers=['CPUExecutionProvider'])
