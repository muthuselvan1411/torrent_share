"""Wire protocol helpers for MiniSwarm."""

from __future__ import annotations

import asyncio
import struct
from dataclasses import dataclass
from typing import Tuple

PROTOCOL_STRING = b"MINISWARM-PRIVATE-1"
HANDSHAKE_FMT = ">H"
HANDSHAKE_STATIC = len(PROTOCOL_STRING)
INFO_HASH_LEN = 40  # hex string
PEER_ID_LEN = 20


@dataclass(slots=True)
class Handshake:
    info_hash: str
    peer_id: str


@dataclass(slots=True)
class Message:
    msg_id: int
    payload: bytes = b""


class ProtocolError(RuntimeError):
    pass


def build_handshake(info_hash: str, peer_id: str) -> bytes:
    payload = PROTOCOL_STRING + info_hash.encode("ascii") + peer_id.encode("ascii")
    return struct.pack(HANDSHAKE_FMT, len(payload)) + payload


def parse_handshake(data: bytes) -> Handshake:
    (length,) = struct.unpack(HANDSHAKE_FMT, data[:2])
    payload = data[2 : 2 + length]
    if not payload.startswith(PROTOCOL_STRING):
        raise ProtocolError("Invalid protocol string")
    rest = payload[len(PROTOCOL_STRING) :]
    info_hash = rest[:INFO_HASH_LEN].decode("ascii")
    peer_id = rest[INFO_HASH_LEN : INFO_HASH_LEN + PEER_ID_LEN].decode("ascii")
    return Handshake(info_hash=info_hash, peer_id=peer_id)


async def read_exact(reader: asyncio.StreamReader, size: int) -> bytes:
    data = await reader.readexactly(size)
    return data


async def write_all(writer: asyncio.StreamWriter, data: bytes) -> None:
    writer.write(data)
    await writer.drain()


MSG_IDS = {
    "keepalive": 0,
    "bitfield": 1,
    "request": 2,
    "piece": 3,
    "have": 4,
    "pex": 5,
    "ext": 6,
}


async def send_message(writer: asyncio.StreamWriter, msg_id: int, payload: bytes = b"") -> None:
    packet = struct.pack(">I", 1 + len(payload)) + struct.pack("B", msg_id) + payload
    await write_all(writer, packet)


async def read_message(reader: asyncio.StreamReader) -> Message:
    length_raw = await read_exact(reader, 4)
    (length,) = struct.unpack(">I", length_raw)
    if length == 0:
        return Message(msg_id=MSG_IDS["keepalive"], payload=b"")
    msg_id_raw = await read_exact(reader, 1)
    msg_id = msg_id_raw[0]
    payload = await read_exact(reader, length - 1) if length > 1 else b""
    return Message(msg_id=msg_id, payload=payload)
