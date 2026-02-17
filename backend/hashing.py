"""Hash helpers for MiniSwarm pieces."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Iterable, List


def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def sha1(data: bytes) -> bytes:
    return hashlib.sha1(data).digest()


def compute_piece_hashes(path: Path, piece_length: int) -> List[bytes]:
    hashes: List[bytes] = []
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(piece_length)
            if not chunk:
                break
            hashes.append(sha256(chunk))
    if not hashes:
        hashes.append(sha256(b""))
    return hashes


def verify_piece(piece_data: bytes, expected_hash: bytes) -> bool:
    return sha256(piece_data) == expected_hash
