"""Piece-based storage helper for torrents."""

from __future__ import annotations

from math import ceil
from pathlib import Path
from typing import Set


class PieceStorage:
    def __init__(self, file_path: Path, file_size: int, piece_length: int) -> None:
        self.file_path = file_path
        self.file_size = file_size
        self.piece_length = piece_length
        self.num_pieces = max(1, ceil(file_size / piece_length))
        self.completed: Set[int] = set()
        file_path.parent.mkdir(parents=True, exist_ok=True)
        mode = "r+b" if file_path.exists() else "w+b"
        self._handle = file_path.open(mode)
        self._handle.truncate(file_size)

    def close(self) -> None:
        self._handle.close()

    def piece_offset(self, piece_index: int) -> int:
        return piece_index * self.piece_length

    def read_block(self, piece_index: int, offset: int, length: int) -> bytes:
        start = self.piece_offset(piece_index) + offset
        self._handle.seek(start)
        return self._handle.read(length)

    def write_block(self, piece_index: int, offset: int, data: bytes) -> None:
        start = self.piece_offset(piece_index) + offset
        self._handle.seek(start)
        self._handle.write(data)

    def mark_piece_complete(self, piece_index: int) -> None:
        self.completed.add(piece_index)

    def is_piece_complete(self, piece_index: int) -> bool:
        return piece_index in self.completed

    def bitfield(self) -> bytes:
        return bytes([1 if i in self.completed else 0 for i in range(self.num_pieces)])

    def finalize(self) -> None:
        self._handle.flush()
        self._handle.close()
