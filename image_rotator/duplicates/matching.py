"""Find scans of the same picture.

`find_matches` is the whole interface. Behind it:
1. local features for every photo, and an index to pick likely partners;
2. one photo of each pair is laid over the other;
3. how much of the picture still differs (someone moved, a hand turned);
4. how exactly they line up (two camera shots skew; two scans of a print do not).
"""
import collections
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
import math

import cv2
import numpy as np
from PIL import Image, ImageOps

from image_rotator.shared import WORKERS

SAME_DIFFERENCE = .5   # below this, no part of the scene has visibly changed
SAME_ALIGNMENT = 3.0   # pixels; above this the two may be separate camera shots


@dataclass(frozen=True)
class Match:
    """Two photos of the same scene with nothing visibly different between them."""
    a: str
    b: str
    difference: float  # 0 is identical
    alignment: float | None  # line-up error in pixels at 1280px; None if unmeasurable
    turned: bool  # one is rotated against the other
    coverage: float  # smallest share of either photo that is visible in the other

    @property
    def same_scan(self):
        """True for two scans of one picture; False means look for yourself."""
        return self.alignment is not None and self.alignment <= SAME_ALIGNMENT

    @property
    def score(self):
        """0-100, with 50 at the cut-offs. Not a probability. None if unmeasurable."""
        def scale(x, best, middle, worst):
            if x <= best or x >= worst:
                return 100 if x <= best else 0
            return 100 - 50 * (x - best) / (middle - best) if x <= middle else 50 - 50 * (x - middle) / (worst - middle)
        if self.alignment is None:
            return None
        return round(min(scale(self.difference, .05, SAME_DIFFERENCE, 1.0),
                         scale(self.alignment, 1, SAME_ALIGNMENT, 8)))


def find_matches(folder, names, progress=print):
    """Compare the photos `names` (relative to `folder`), which are only read.

    Quick rather than exhaustive: each photo is compared with its likeliest
    partners, so a badly degraded second scan can be missed.
    """
    cv2.setNumThreads(1)  # the thread pool below is the only parallelism

    def load(name, size):
        with Image.open(folder / name) as raw:
            if size <= 640:
                raw.draft('RGB', (1280, 1280))  # decode at reduced size: much faster
            image = ImageOps.contain(ImageOps.exif_transpose(raw).convert('RGB'), (size, size))
        return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)

    def describe(name):
        try:
            small = load(name, 640)
        except OSError as error:
            progress(f'Skipping a photo that cannot be read: {name} ({error})')
            small = np.zeros((32, 32), np.uint8)
        points, descriptors = cv2.SIFT_create(nfeatures=600).detectAndCompute(small, None)
        thumb = cv2.resize(small, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
        if descriptors is None:
            return np.empty((0, 2), np.float32), np.empty((0, 128), np.float32), thumb, small.shape
        return np.float32([p.pt for p in points]), descriptors, thumb, small.shape

    def gather(pool, work, items, label, every):
        out = []
        for n, result in enumerate(pool.map(work, items), 1):
            out.append(result)
            if n % every == 0 or n == len(items):
                progress(f'{label}: {n}/{len(items)}')
        return out

    gray = lru_cache(maxsize=64)(load)
    with ThreadPoolExecutor(WORKERS) as pool:
        features = gather(pool, describe, names, 'Reading photos', 500)
        pairs = _candidates(features)

        def compare(pair):
            i, j, look_alike = pair
            if look_alike or _same_scene(features[i], features[j]):
                return _compare(names[i], names[j], features[i], features[j], gray)

        return [m for m in gather(pool, compare, pairs, 'Comparing likely pairs', 250) if m]


def _candidates(features):
    """(i, j, look_alike): pairs sharing several features, or alike at thumbnail size."""
    strongest = [f[1][:200] for f in features]
    usable = [len(d) >= 20 for d in strongest]
    pairs = set()
    if any(usable):
        data = np.concatenate([d for d, ok in zip(strongest, usable) if ok])
        owner = np.concatenate([np.full(len(d), i) for i, (d, ok) in enumerate(zip(strongest, usable)) if ok])
        index = cv2.flann.Index(data, {'algorithm': 1, 'trees': 4})
        for i, (descriptors, ok) in enumerate(zip(strongest, usable)):
            if not ok:
                continue
            found, distance = index.knnSearch(descriptors, min(6, len(data)), params={'checks': 64})
            votes = collections.Counter()
            for neighbours, distances in zip(owner[found], distance):
                votes.update({int(o) for o, d in zip(neighbours, distances) if o != i and d < 90000})
            pairs.update(tuple(sorted((i, j))) for j, count in votes.most_common(15) if count >= 6)
    thumbs = np.stack([f[2] for f in features])
    thumbs = thumbs - thumbs.mean(1, keepdims=True)
    thumbs /= np.linalg.norm(thumbs, axis=1, keepdims=True) + 1e-9
    alike = set()
    for start in range(0, len(thumbs), 1000):  # in blocks, to limit memory on big collections
        for i, j in zip(*np.where(thumbs[start:start + 1000] @ thumbs.T > .92)):
            if start + i < j:
                alike.add((int(start + i), int(j)))
    return [(i, j, (i, j) in alike) for i, j in sorted(pairs | alike)]


def _matched(a_des, b_des, ratio):
    """Features of b that have one clearly best partner in a."""
    found = cv2.BFMatcher().knnMatch(b_des, a_des, k=2)
    return [p[0] for p in found if len(p) == 2 and p[0].distance < ratio * p[1].distance]


def _same_scene(a, b):
    """A strict first test: many features agreeing on one geometry, spread over both photos."""
    (a_points, a_des, _, a_shape), (b_points, b_des, _, b_shape) = a, b
    if len(a_des) < 20 or len(b_des) < 20:
        return False
    good = _matched(a_des, b_des, .65)
    if len(good) < 15:
        return False
    x = np.float32([b_points[m.queryIdx] for m in good])
    y = np.float32([a_points[m.trainIdx] for m in good])
    _, mask = cv2.findHomography(x, y, cv2.RANSAC, 3)
    if mask is None:
        return False
    keep = mask.ravel().astype(bool)
    if keep.mean() < .5 or keep.sum() < 12:
        return False
    return min(cv2.contourArea(cv2.convexHull(p[keep])) / (s[0] * s[1])
               for p, s in ((x, b_shape), (y, a_shape))) > .15


def _compare(a_name, b_name, a_features, b_features, gray):
    (a_points, a_des, *_), (b_points, b_des, *_) = a_features, b_features
    if len(a_des) < 12 or len(b_des) < 12:
        return None
    good = _matched(a_des, b_des, .75)
    if len(good) < 12:
        return None
    H, mask = cv2.findHomography(np.float32([b_points[m.queryIdx] for m in good]),
                                 np.float32([a_points[m.trainIdx] for m in good]), cv2.RANSAC, 3)
    if H is None or mask.sum() < 10:
        return None
    a, b = gray(a_name, 640), gray(b_name, 640)
    h, w = a.shape
    seen_in_a = float(cv2.warpPerspective(np.ones(b.shape, np.float32), H, (w, h)).mean())
    seen_in_b = float(cv2.warpPerspective(np.ones(a.shape, np.float32), np.linalg.inv(H), b.shape[::-1]).mean())
    if seen_in_a < .2:
        return None
    difference = _difference(a.astype(np.float32), b.astype(np.float32), H)
    if difference is None or difference >= SAME_DIFFERENCE:
        return None
    turned = round(math.degrees(math.atan2(H[1, 0], H[0, 0])) / 90) % 4 != 0
    return Match(a_name, b_name, round(difference, 3), _alignment(gray(a_name, 1280), gray(b_name, 1280), H),
                 turned, round(min(seen_in_a, seen_in_b), 3))


def _picture_area(gray):
    """1 inside the picture, 0 on the pale scanner background or print border."""
    h, w = gray.shape
    pale = gray > 190

    def span(share, n):
        low, high = 0, n
        while low < n * .15 and share[low] > .6:
            low += 1
        while high > n * .85 and share[high - 1] > .6:
            high -= 1
        return low, high

    y0, y1 = span(pale.mean(1), h)
    x0, x1 = span(pale.mean(0), w)
    area = np.zeros_like(gray)
    area[y0 + 8:y1 - 8, x0 + 8:x1 - 8] = 1
    return area


def _difference(a, b, H):
    """99th percentile local difference once exposure and colour casts are removed."""
    h, w = a.shape
    warped = cv2.warpPerspective(b, H, (w, h))
    valid = (cv2.erode(cv2.warpPerspective(_picture_area(b), H, (w, h)), np.ones((5, 5))) > .99) & (_picture_area(a) > 0)
    try:  # sub-pixel fit, so that edges do not count as differences
        fit = np.eye(2, 3, dtype=np.float32)
        _, fit = cv2.findTransformECC(a, warped, fit, cv2.MOTION_AFFINE,
                                      (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 50, 1e-5),
                                      valid.astype(np.uint8), 5)
        warped = cv2.warpAffine(warped, fit, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    except cv2.error:
        pass
    inside = valid.astype(np.float32)

    def flatten(x):
        x = cv2.GaussianBlur(x, (0, 0), 2.5)
        weight = np.maximum(cv2.GaussianBlur(inside, (0, 0), 16), 1e-3)
        mean = cv2.GaussianBlur(x * inside, (0, 0), 16) / weight
        spread = np.sqrt(cv2.GaussianBlur((x - mean) ** 2 * inside, (0, 0), 16) / weight)
        return (x - mean) / (spread + 8)

    d = np.abs(flatten(a) - flatten(warped)) * inside
    weight = cv2.boxFilter(inside, -1, (25, 25))
    local = (cv2.boxFilter(d, -1, (25, 25)) / np.maximum(weight, 1e-3))[weight > .9]
    return float(np.percentile(local, 99)) if local.size > 2000 else None


def _alignment(a, b, H):
    """Error left after the best shift, turn, scale and stretch, tracking corners at 1280px."""
    H = np.diag([max(a.shape) / 640] * 2 + [1]) @ H @ np.diag([640 / max(b.shape)] * 2 + [1])
    size = a.shape[::-1]
    warped = cv2.warpPerspective(b, H, size, borderMode=cv2.BORDER_REPLICATE)
    inside = cv2.erode(cv2.warpPerspective(np.full_like(b, 255), H, size), np.ones((31, 31)))
    corners = cv2.goodFeaturesToTrack(a, 600, .01, 9, mask=inside)
    if corners is None:
        return None
    args = dict(winSize=(21, 21), maxLevel=2)
    there, found, _ = cv2.calcOpticalFlowPyrLK(a, warped, corners, None, **args)
    back, returned, _ = cv2.calcOpticalFlowPyrLK(warped, a, there, None, **args)
    ok = (found[:, 0] == 1) & (returned[:, 0] == 1) & (np.linalg.norm(back - corners, axis=2)[:, 0] < .4)
    if ok.sum() < 40:
        return None
    target = corners[ok][:, 0]
    source = cv2.perspectiveTransform(there[ok], np.linalg.inv(H))[:, 0]
    x, y = ((source - source.mean(0)) / 640).T
    model = np.stack([x, y, np.ones_like(x)], 1)
    weight = np.ones(len(target))
    for _ in range(15):  # least squares that plays down mistracked corners
        coef = np.linalg.lstsq(model * weight[:, None], target * weight[:, None], rcond=None)[0]
        error = np.linalg.norm(model @ coef - target, axis=1)
        weight = 1 / np.maximum(error, .3) ** .5
    return round(float(np.percentile(error, 85)), 2)
