"""Async peer engine implementing the MiniSwarm protocol."""

from __future__ import annotations

import asyncio
import logging
import random
import secrets
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import aiohttp

from .config import settings
from .hashing import verify_piece
from .metadata import TorrentMetadata, load_metadata
from .protocol import (
    MSG_IDS,
    Handshake,
    Message,
    build_handshake,
    parse_handshake,
    read_exact,
    read_message,
    send_message,
)
from .storage import PieceStorage

LOGGER = logging.getLogger("miniswarm.peer")


@dataclass
class PieceAssembler:
    size: int
    buffer: bytearray = field(init=False)
    received: int = 0

    def __post_init__(self) -> None:
        self.buffer = bytearray(self.size)

    def add_block(self, offset: int, data: bytes) -> bool:
        self.buffer[offset : offset + len(data)] = data
        self.received += len(data)
        return self.received >= self.size


class TorrentState:
    def __init__(self, metadata: TorrentMetadata, data_path: Path, is_seed: bool) -> None:
        self.metadata = metadata
        self.data_path = data_path
        self.is_seed = is_seed
        self.storage = PieceStorage(data_path, metadata.length, metadata.piece_length)
        self.assemblers: Dict[int, PieceAssembler] = {}
        if is_seed:
            for idx in range(metadata.piece_count()):
                self.storage.mark_piece_complete(idx)
        else:
            self._scan_existing_pieces()

    def _scan_existing_pieces(self) -> None:
        for idx in range(self.metadata.piece_count()):
            piece_size = self.piece_size(idx)
            chunk = self.storage.read_block(idx, 0, piece_size)
            if len(chunk) == piece_size and verify_piece(chunk, self.metadata.piece_hashes[idx]):
                self.storage.mark_piece_complete(idx)

    def piece_size(self, index: int) -> int:
        if index == self.metadata.piece_count() - 1:
            remainder = self.metadata.length % self.metadata.piece_length
            return remainder or self.metadata.piece_length
        return self.metadata.piece_length

    def have_piece(self, index: int) -> bool:
        return self.storage.is_piece_complete(index)

    def missing_pieces(self) -> List[int]:
        return [idx for idx in range(self.metadata.piece_count()) if not self.have_piece(idx)]

    def bitfield(self) -> bytes:
        return self.storage.bitfield()

    def mark_piece(self, index: int, data: bytes) -> bool:
        if verify_piece(data, self.metadata.piece_hashes[index]):
            self.storage.write_block(index, 0, data)
            self.storage.mark_piece_complete(index)
            return True
        return False

    def assembler_for(self, index: int) -> PieceAssembler:
        return self.assemblers.setdefault(index, PieceAssembler(self.piece_size(index)))

    def release_assembler(self, index: int) -> None:
        self.assemblers.pop(index, None)

    def is_complete(self) -> bool:
        return all(self.have_piece(idx) for idx in range(self.metadata.piece_count()))


class PeerSession:
    def __init__(
        self,
        engine: "MiniPeerEngine",
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        peer_id: str,
    ) -> None:
        self.engine = engine
        self.reader = reader
        self.writer = writer
        self.remote_peer_id = peer_id
        self.remote_have: List[bool] = []
        self.request_queue: asyncio.Queue[Optional[int]] = asyncio.Queue()
        self.active_piece: Optional[int] = None
        self.closed = False
        self._request_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        try:
            await send_message(self.writer, MSG_IDS["bitfield"], self.engine.state.bitfield())
            self._request_task = asyncio.create_task(self._request_worker())
            while True:
                msg = await read_message(self.reader)
                await self.handle_message(msg)
        except (asyncio.IncompleteReadError, ConnectionError):
            LOGGER.info("Connection closed: %s", self.remote_peer_id)
        finally:
            self.closed = True
            if self._request_task:
                await self.request_queue.put(None)
            self.writer.close()
            await self.writer.wait_closed()
            if self._request_task:
                await self._request_task
            self.engine.remove_connection(self)

    async def handle_message(self, msg: Message) -> None:
        if msg.msg_id == MSG_IDS["bitfield"]:
            self.remote_have = [bool(byte) for byte in msg.payload]
            await self.engine.on_remote_bitfield(self)
        elif msg.msg_id == MSG_IDS["have"]:
            (piece_idx,) = struct.unpack(">I", msg.payload)
            self._ensure_have_length(piece_idx)
            self.remote_have[piece_idx] = True
            await self.engine.on_remote_bitfield(self)
        elif msg.msg_id == MSG_IDS["request"]:
            await self._handle_request(msg.payload)
        elif msg.msg_id == MSG_IDS["piece"]:
            piece_idx, offset = struct.unpack(">II", msg.payload[:8])
            data = msg.payload[8:]
            await self.engine.on_piece_block(self, piece_idx, offset, data)
        elif msg.msg_id == MSG_IDS["keepalive"]:
            return
        else:
            LOGGER.debug("Unhandled msg %s", msg.msg_id)

    async def _handle_request(self, payload: bytes) -> None:
        piece_idx, offset, length = struct.unpack(">III", payload)
        if not self.engine.state.have_piece(piece_idx):
            return
        data = self.engine.state.storage.read_block(piece_idx, offset, length)
        await send_message(
            self.writer,
            MSG_IDS["piece"],
            struct.pack(">II", piece_idx, offset) + data,
        )

    def _ensure_have_length(self, index: int) -> None:
        if len(self.remote_have) <= index:
            self.remote_have.extend([False] * (index + 1 - len(self.remote_have)))

    async def enqueue_piece(self, piece_idx: int) -> None:
        await self.request_queue.put(piece_idx)

    async def _request_worker(self) -> None:
        while True:
            piece_idx = await self.request_queue.get()
            if piece_idx is None:
                break
            await self._download_piece(piece_idx)

    async def _download_piece(self, piece_idx: int) -> None:
        piece_size = self.engine.state.piece_size(piece_idx)
        block_size = settings.block_size
        offset = 0
        while offset < piece_size:
            length = min(block_size, piece_size - offset)
            payload = struct.pack(">III", piece_idx, offset, length)
            await send_message(self.writer, MSG_IDS["request"], payload)
            offset += length

    async def send_have(self, piece_idx: int) -> None:
        await send_message(self.writer, MSG_IDS["have"], struct.pack(">I", piece_idx))


class MiniPeerEngine:
    def __init__(
        self,
        metadata_path: Path,
        data_path: Path,
        listen_port: int,
        is_seed: bool,
        tracker_url: str,
    ) -> None:
        self.metadata = load_metadata(metadata_path)
        self.state = TorrentState(self.metadata, data_path, is_seed)
        self.listen_port = listen_port
        self.tracker_url = tracker_url
        self.is_seed = is_seed
        self.peer_id = self._generate_peer_id()
        self.connections: Set[PeerSession] = set()
        self.known_peers: Set[Tuple[str, int]] = set()
        self.session: Optional[aiohttp.ClientSession] = None
        self.running = True
        self.inflight: Set[int] = set()

    async def run(self) -> None:
        self.session = aiohttp.ClientSession()
        server = await asyncio.start_server(self._handle_incoming, host="0.0.0.0", port=self.listen_port)
        LOGGER.info("Listening on %s", self.listen_port)
        announcer: Optional[asyncio.Task] = None
        connector: Optional[asyncio.Task] = None
        progress: Optional[asyncio.Task] = None
        tasks: List[asyncio.Task] = []
        try:
            announcer = asyncio.create_task(self._announce_loop())
            connector = asyncio.create_task(self._connect_loop())
            progress = asyncio.create_task(self._progress_printer())
            tasks = [announcer, connector, progress]
            await self._completion_waiter()
        except asyncio.CancelledError:
            raise
        finally:
            self.running = False
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            server.close()
            await server.wait_closed()
            if self.session:
                await self.session.close()

    async def _completion_waiter(self) -> None:
        if self.is_seed:
            while self.running:
                await asyncio.sleep(5)
        else:
            while not self.state.is_complete():
                await asyncio.sleep(1)

    def remove_connection(self, session: PeerSession) -> None:
        self.connections.discard(session)

    async def _handle_incoming(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            handshake = await self._receive_handshake(reader)
            if handshake.info_hash != self.metadata.info_hash:
                LOGGER.warning(
                    "Incoming handshake info_hash mismatch: remote=%s local=%s", handshake.info_hash, self.metadata.info_hash
                )
            await self._send_handshake(writer)
            session = PeerSession(self, reader, writer, handshake.peer_id)
            self.connections.add(session)
            await session.start()
        except Exception as exc:
            LOGGER.error("Incoming connection failed: %s", exc)

    async def _receive_handshake(self, reader: asyncio.StreamReader) -> Handshake:
        header = await read_exact(reader, 2)
        length = struct.unpack(">H", header)[0]
        payload = await read_exact(reader, length)
        return parse_handshake(header + payload)

    async def _dial_peer(self, ip: str, port: int) -> None:
        try:
            reader, writer = await asyncio.open_connection(ip, port)
            await self._send_handshake(writer)
            handshake = await self._receive_handshake(reader)
            if handshake.info_hash != self.metadata.info_hash:
                LOGGER.warning(
                    "Dialed peer info_hash mismatch: remote=%s local=%s", handshake.info_hash, self.metadata.info_hash
                )
            session = PeerSession(self, reader, writer, handshake.peer_id)
            self.connections.add(session)
            asyncio.create_task(session.start())
        except Exception as exc:
            LOGGER.debug("Dial %s:%s failed: %s", ip, port, exc)

    async def _send_handshake(self, writer: asyncio.StreamWriter) -> None:
        payload = build_handshake(self.metadata.info_hash, self.peer_id)
        writer.write(payload)
        await writer.drain()

    async def _announce_loop(self) -> None:
        if not self.session:
            return
        while self.running:
            try:
                await self.session.post(
                    f"{self.tracker_url}/announce",
                    json={
                        "info_hash": self.metadata.info_hash,
                        "peer_id": self.peer_id,
                        "port": self.listen_port,
                    },
                )
            except Exception as exc:
                LOGGER.warning("Tracker announce failed: %s", exc)
            await asyncio.sleep(settings.peer_announce_interval)

    async def _connect_loop(self) -> None:
        if not self.session:
            return
        while self.running:
            await self._refresh_peers()
            tasks = []
            for ip, port in list(self.known_peers):
                if len(self.connections) >= 8:
                    break
                tasks.append(asyncio.create_task(self._dial_peer(ip, port)))
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.sleep(10)

    async def _refresh_peers(self) -> None:
        if not self.session:
            return
        try:
            resp = await self.session.get(f"{self.tracker_url}/peers", params={"info_hash": self.metadata.info_hash})
            if resp.status == 200:
                payload = await resp.json()
                for peer in payload.get("peers", []):
                    if peer.get("peer_id") == self.peer_id:
                        continue
                    self.known_peers.add((peer["ip"], int(peer["port"])))
        except Exception:
            pass

    async def _progress_printer(self) -> None:
        total = self.metadata.piece_count()
        while self.running:
            have = total - len(self.state.missing_pieces())
            LOGGER.info("Progress: %s/%s pieces", have, total)
            await asyncio.sleep(5)

    async def on_remote_bitfield(self, session: PeerSession) -> None:
        if self.is_seed:
            return
        needed = self.state.missing_pieces()
        available = [
            idx
            for idx in needed
            if idx < len(session.remote_have) and session.remote_have[idx] and idx not in self.inflight
        ]
        if not available:
            return
        piece_idx = random.choice(available)
        self.inflight.add(piece_idx)
        await session.enqueue_piece(piece_idx)

    async def on_piece_block(self, session: PeerSession, piece_idx: int, offset: int, data: bytes) -> None:
        assembler = self.state.assembler_for(piece_idx)
        done = assembler.add_block(offset, data)
        if done:
            if self.state.mark_piece(piece_idx, bytes(assembler.buffer)):
                self.state.release_assembler(piece_idx)
                self.inflight.discard(piece_idx)
                await self.broadcast_have(piece_idx)
                await self.on_remote_bitfield(session)
            else:
                LOGGER.warning("Piece hash mismatch idx=%s", piece_idx)

    async def broadcast_have(self, piece_idx: int) -> None:
        for session in list(self.connections):
            if not session.closed:
                asyncio.create_task(session.send_have(piece_idx))

    def _generate_peer_id(self) -> str:
        return "MS" + secrets.token_hex(9)[:18]


async def run_peer(
    metadata_path: Path,
    data_path: Path,
    listen_port: int,
    is_seed: bool,
    tracker_url: str,
) -> None:
    engine = MiniPeerEngine(metadata_path, data_path, listen_port, is_seed, tracker_url)
    await engine.run()
