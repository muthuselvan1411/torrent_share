"""Minimal bencode encoder/decoder used for .mtorrent metadata."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple, Union


Bencodable = Union[int, bytes, str, List["Bencodable"], Dict[bytes, "Bencodable"]]


class BencodeError(RuntimeError):
    """Raised when decoding fails."""


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.index = 0

    def read(self, size: int) -> bytes:
        if self.index + size > len(self.data):
            raise BencodeError("Unexpected end of data")
        chunk = self.data[self.index : self.index + size]
        self.index += size
        return chunk

    def peek(self) -> int:
        if self.index >= len(self.data):
            raise BencodeError("Unexpected end of data")
        return self.data[self.index]


@dataclass(frozen=True)
class Decoded:
    value: Any
    next_index: int


def bencode(value: Bencodable) -> bytes:
    if isinstance(value, int):
        return f"i{value}e".encode("ascii")
    if isinstance(value, bytes):
        return str(len(value)).encode("ascii") + b":" + value
    if isinstance(value, str):
        data = value.encode("utf-8")
        return str(len(data)).encode("ascii") + b":" + data
    if isinstance(value, list):
        return b"l" + b"".join(bencode(item) for item in value) + b"e"
    if isinstance(value, dict):
        encoded_items = []
        for key in sorted(value):
            key_bytes = key if isinstance(key, bytes) else str(key).encode("utf-8")
            encoded_items.append(bencode(key_bytes))
            encoded_items.append(bencode(value[key]))
        return b"d" + b"".join(encoded_items) + b"e"
    raise TypeError(f"Unsupported type for bencode: {type(value)!r}")


def bdecode(data: bytes) -> Any:
    reader = _Reader(data)
    value = _decode_next(reader)
    if reader.index != len(data):
        raise BencodeError("Trailing data present")
    return value


def _decode_next(reader: _Reader) -> Any:
    token = chr(reader.peek())
    if token == "i":
        reader.read(1)  # consume 'i'
        number_bytes = []
        while True:
            byte = reader.read(1)
            if byte == b"e":
                break
            number_bytes.append(byte)
        try:
            return int(b"".join(number_bytes))
        except ValueError as exc:
            raise BencodeError("Invalid integer encoding") from exc
    if token == "l":
        reader.read(1)
        result = []
        while chr(reader.peek()) != "e":
            result.append(_decode_next(reader))
        reader.read(1)
        return result
    if token == "d":
        reader.read(1)
        result: Dict[bytes, Any] = {}
        while chr(reader.peek()) != "e":
            key = _decode_next(reader)
            if not isinstance(key, (bytes, bytearray)):
                raise BencodeError("Dictionary keys must be bytes")
            result[bytes(key)] = _decode_next(reader)
        reader.read(1)
        return result
    if token.isdigit():
        length_bytes = []
        while chr(reader.peek()).isdigit():
            length_bytes.append(reader.read(1))
        if reader.read(1) != b":":
            raise BencodeError("Missing colon in byte string")
        length = int(b"".join(length_bytes))
        return reader.read(length)
    raise BencodeError(f"Unexpected token: {token}")
