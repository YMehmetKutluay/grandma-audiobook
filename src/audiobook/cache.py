"""On-disk cache of synthesized chunks, keyed by provider, voice, rate and text."""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

from .errors import TTSError


def chunk_key(provider: str, voice: str, rate: float, text: str) -> str:
    payload = "\x1f".join([provider, voice, f"{rate:.3f}", text])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ChunkCache:
    def __init__(self, root: Path):
        self.root = root

    def path_for(self, provider: str, voice: str, rate: float, text: str, ext: str) -> Path:
        return self.root / provider / f"{chunk_key(provider, voice, rate, text)}.{ext}"

    def get_or_create(
        self,
        provider: str,
        voice: str,
        rate: float,
        text: str,
        ext: str,
        create: Callable[[], bytes],
    ) -> tuple[Path, bool]:
        """Return (path, was_cached). Calls create() only on a miss. Writes are atomic."""
        path = self.path_for(provider, voice, rate, text, ext)
        if path.exists() and path.stat().st_size > 0:
            return path, True
        data = create()
        if not data:
            raise TTSError("The voice service returned empty audio.")
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp_name, path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        return path, False
