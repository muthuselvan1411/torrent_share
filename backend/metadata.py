"""Metadata helpers for MiniSwarm torrents."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil
from pathlib import Path
from typing import Dict, List

from . import bencode
from .hashing import compute_piece_hashes, sha1
from .config import settings


@dataclass(slots=True)
class TorrentMetadata:
    info_hash: str
    name: str
    length: int
    piece_length: int
    piece_hashes: List[bytes]
    source_path: Path

    def piece_count(self) -> int:
        return len(self.piece_hashes)


def _info_dict(name: str, file_size: int, piece_length: int, piece_hashes: List[bytes]) -> Dict[bytes, object]:
    return {
        b"name": name.encode("utf-8"),
        b"length": file_size,
        b"piece length": piece_length,
        b"pieces": b"".join(piece_hashes),
    }


def _select_piece_length(file_size: int, requested: int | None = None) -> int:
    """Return a piece length that keeps total pieces manageable.

    Defaults to the configured piece length but scales up so the number of
    pieces stays around 300 or less for large files. Align to block_size to
    avoid ragged blocks.
    """

    if requested:
        return requested

    base = settings.piece_length
    block = settings.block_size

    # Cap pieces to roughly 300 by increasing piece size for large files.
    target = max(base, ceil(file_size / 300))

    # Align to block size to keep request sizes friendly to the protocol.
    if block > 0:
        remainder = target % block
        if remainder:
            target += block - remainder

    return target


def create_metadata(
    file_path: Path,
    piece_length: int | None = None,
    original_name: str | None = None,
) -> TorrentMetadata:
    piece_length = _select_piece_length(file_path.stat().st_size, piece_length)
    piece_hashes = compute_piece_hashes(file_path, piece_length)
    name_for_meta = original_name or file_path.name
    info = _info_dict(name_for_meta, file_path.stat().st_size, piece_length, piece_hashes)
    info_hash = sha1(bencode.bencode(info)).hex()
    return TorrentMetadata(
        info_hash=info_hash,
        name=name_for_meta,
        length=file_path.stat().st_size,
        piece_length=piece_length,
        piece_hashes=piece_hashes,
        source_path=file_path,
    )


def save_metadata(metadata: TorrentMetadata, path: Path) -> None:
    info = _info_dict(metadata.name, metadata.length, metadata.piece_length, metadata.piece_hashes)
    root_dict = {
        b"info": info,
        b"created by": b"MiniSwarm",
    }
    path.write_bytes(bencode.bencode(root_dict))


def load_metadata(path: Path) -> TorrentMetadata:
    decoded = bencode.bdecode(path.read_bytes())
    if not isinstance(decoded, dict):
        raise ValueError("Metadata root must be a dict")
    info = decoded.get(b"info")
    if not isinstance(info, dict):
        raise ValueError("Metadata missing info dict")
    name = info[b"name"].decode("utf-8")
    length = int(info[b"length"])
    piece_length = int(info[b"piece length"])
    pieces_blob: bytes = info[b"pieces"]
    piece_hashes = [pieces_blob[i : i + 32] for i in range(0, len(pieces_blob), 32)]
    info_hash = sha1(bencode.bencode(info)).hex()
    return TorrentMetadata(
        info_hash=info_hash,
        name=name,
        length=length,
        piece_length=piece_length,
        piece_hashes=piece_hashes,
        source_path=path,
    )
