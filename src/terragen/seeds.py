"""Deterministic seed derivation (FR-31)."""

from __future__ import annotations

import hashlib

_DIGEST_BYTES = 8


def tile_seed(project_seed: int, layer: str, level: int, tile_id: tuple[int, int]) -> int:
    """Return a stable 64-bit seed = hash(project seed, layer, level, tile id).

    Uses BLAKE2b rather than built-in hash(), which is randomized per process.
    """
    if level < 0:
        raise ValueError("level must be >= 0")
    if not layer or "|" in layer:
        raise ValueError("layer must be non-empty and must not contain '|'")
    x, y = tile_id
    payload = f"{project_seed}|{layer}|{level}|{x}|{y}".encode()
    digest = hashlib.blake2b(payload, digest_size=_DIGEST_BYTES).digest()
    return int.from_bytes(digest, "little")
