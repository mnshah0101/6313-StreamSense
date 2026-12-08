"""Image loading shared by image models: letterbox to a fixed canvas, decode once."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image


def canvas_size(short_side: int, aspect: float) -> tuple[int, int]:
    """(width, height) of the model canvas."""
    return round(short_side * aspect), short_side


def load_letterboxed(path: Path, size: tuple[int, int]) -> np.ndarray:
    """Resize preserving aspect ratio and pad to `size`; returns HxWx3 uint8."""
    width, height = size
    with Image.open(path) as im:
        im.draft("RGB", (width, height))  # fast JPEG downscaled decode
        im = im.convert("RGB")
        scale = min(width / im.width, height / im.height)
        new = (max(1, round(im.width * scale)), max(1, round(im.height * scale)))
        im = im.resize(new, Image.Resampling.BILINEAR)
        canvas = Image.new("RGB", size)
        canvas.paste(im, ((width - new[0]) // 2, (height - new[1]) // 2))
        return np.asarray(canvas)


def load_native(path: Path, max_side: int | None = None) -> np.ndarray:
    """Full-resolution RGB (optionally capped) for resolution-sensitive IQA features."""
    with Image.open(path) as im:
        im = im.convert("RGB")
        if max_side and max(im.size) > max_side:
            scale = max_side / max(im.size)
            im = im.resize((round(im.width * scale), round(im.height * scale)),
                           Image.Resampling.BICUBIC)  # fmt: skip
        return np.asarray(im)


def load_many(paths: Sequence[Path], size: tuple[int, int], workers: int = 2) -> np.ndarray:
    """Decode a list of images into one N x H x W x 3 uint8 array."""
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return np.stack(list(pool.map(lambda p: load_letterboxed(p, size), paths)))
