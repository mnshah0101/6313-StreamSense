"""Content-addressed on-disk cache: one .npy per (image SHA-256, transform) pair."""

import os
import tempfile
from collections.abc import Callable
from pathlib import Path

import numpy as np


class ArrayCache:
    """Arrays stored under <root>/<namespace>/<sha256>.npy; a changed file gets a new key."""

    def __init__(self, root: Path, namespace: str) -> None:
        self.dir = root / namespace
        self.dir.mkdir(parents=True, exist_ok=True)

    def path(self, sha256: str) -> Path:
        return self.dir / f"{sha256}.npy"

    def get(self, sha256: str) -> np.ndarray | None:
        p = self.path(sha256)
        return np.load(p) if p.exists() else None

    def put(self, sha256: str, value: np.ndarray) -> None:
        # Atomic write so a killed job never leaves a truncated array behind.
        fd, tmp = tempfile.mkstemp(dir=self.dir, suffix=".tmp")
        with os.fdopen(fd, "wb") as fh:
            np.save(fh, value)
        os.replace(tmp, self.path(sha256))

    def get_or_compute(self, sha256: str | None, compute: Callable[[], np.ndarray]) -> np.ndarray:
        if sha256 is None:
            return compute()
        value = self.get(sha256)
        if value is None:
            value = compute()
            self.put(sha256, value)
        return value
