"""HTTP tracker service."""

from __future__ import annotations

import time
import asyncio
import tempfile
from pathlib import Path
import base64
import secrets
import json
import gzip
import socket
from dataclasses import dataclass
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request, WebSocket, UploadFile, File
from pydantic import BaseModel

from .config import settings
from .metadata import create_metadata as create_meta_obj, save_metadata, load_metadata
from .peer import run_peer


@dataclass
class PeerRecord:
    peer_id: str
    ip: str
    port: int
    last_seen: float


class AnnounceRequest(BaseModel):
    info_hash: str
    peer_id: str
    port: int

class OfferRegisterRequest(BaseModel):
    name: str
    size: int
    info_hash: str
    piece_length: int
    peer_port: int
    metadata_b64: str
    offer_id: Optional[str] = None


peers: Dict[str, Dict[str, PeerRecord]] = {}
offers: Dict[str, dict[str, object]] = {}
# Track temp files created via create-metadata so seed/leech know data locations
metadata_registry: Dict[str, dict[str, object]] = {}


def _local_ip() -> str:
    """Best-effort detection of the tracker host IP to advertise to peers."""
    # If tracker_host is explicitly set to a real IP, use it directly.
    if settings.tracker_host not in {"0.0.0.0", "127.0.0.1"}:
        return settings.tracker_host
    try:
        # Use UDP trick to discover outbound IP without sending traffic.
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _find_free_port(start_port: int) -> int:
    """Pick an available TCP port, scanning upward from start_port."""
    port = start_port
    for _ in range(100):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("0.0.0.0", port))
                return port
            except OSError:
                port += 1
                continue
    return start_port


def cleanup() -> None:
    now = time.time()
    timeout = settings.tracker_cleanup_seconds
    for info_hash in list(peers.keys()):
        peers_for_hash = peers[info_hash]
        for peer_id in list(peers_for_hash.keys()):
            if now - peers_for_hash[peer_id].last_seen > timeout:
                del peers_for_hash[peer_id]
        if not peers_for_hash:
            del peers[info_hash]
    # Trim expired offers (30 minutes)
    offer_timeout = 30 * 60
    for offer_id in list(offers.keys()):
        if now - offers[offer_id]["created_at"] > offer_timeout:
            del offers[offer_id]


def get_app() -> FastAPI:
    app = FastAPI(title="MiniSwarm Tracker")

    @app.post("/announce")
    async def announce(payload: AnnounceRequest, request: Request) -> dict[str, str]:
        cleanup()
        client_ip = request.client.host if request.client else "127.0.0.1"
        info_hash_peers = peers.setdefault(payload.info_hash, {})
        info_hash_peers[payload.peer_id] = PeerRecord(
            peer_id=payload.peer_id,
            ip=client_ip,
            port=payload.port,
            last_seen=time.time(),
        )
        return {"status": "ok"}

    @app.get("/peers")
    async def get_peers(info_hash: str) -> dict[str, List[dict[str, object]]]:
        cleanup()
        peer_list = [
            {"peer_id": record.peer_id, "ip": record.ip, "port": record.port}
            for record in peers.get(info_hash, {}).values()
        ]
        return {"peers": peer_list}

    class OfferRegisterRequest(BaseModel):
        name: str
        size: int
        info_hash: str
        piece_length: int
        peer_port: int
        metadata_b64: str
        offer_id: Optional[str] = None

    @app.post("/offers/register")
    async def register_offer(payload: OfferRegisterRequest, request: Request) -> dict[str, str]:
        cleanup()
        client_ip = request.client.host if request.client else "127.0.0.1"
        try:
            # Validate base64
            base64.b64decode(payload.metadata_b64)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=f"Invalid metadata_b64: {exc}")

        offer_id = payload.offer_id or secrets.token_hex(8)
        offers[offer_id] = {
            "offer_id": offer_id,
            "name": payload.name,
            "size": payload.size,
            "info_hash": payload.info_hash,
            "piece_length": payload.piece_length,
            "peer_ip": client_ip,
            "peer_port": payload.peer_port,
            "metadata_b64": payload.metadata_b64,
            "created_at": time.time(),
        }
        return {"offer_id": offer_id}

    @app.get("/offers")
    async def list_offers() -> dict[str, List[dict[str, object]]]:
        cleanup()
        # Expose summary without metadata blob
        return {
            "offers": [
                {
                    "offer_id": o["offer_id"],
                    "name": o["name"],
                    "size": o["size"],
                    "info_hash": o["info_hash"],
                    "piece_length": o["piece_length"],
                    "peer_ip": o["peer_ip"],
                    "peer_port": o["peer_port"],
                    "created_at": o["created_at"],
                }
                for o in offers.values()
            ]
        }

    @app.get("/offers/{offer_id}/metadata")
    async def offer_metadata(offer_id: str) -> dict[str, str]:
        cleanup()
        if offer_id not in offers:
            raise HTTPException(status_code=404, detail="Offer not found")
        return {"metadata_b64": offers[offer_id]["metadata_b64"]}

    @app.get("/offers/{offer_id}/qr-payload")
    async def offer_qr_payload(offer_id: str) -> dict[str, object]:
        """Return a compressed payload (gzip+base64) suitable for QR encoding."""
        cleanup()
        if offer_id not in offers:
            raise HTTPException(status_code=404, detail="Offer not found")
        offer = offers[offer_id]
        metadata_bytes = base64.b64decode(offer["metadata_b64"])
        # Decode pieces from metadata (SHA-256, 32 bytes each) for QR payload
        try:
            from . import bencode  # lazy import to avoid overhead
            meta_dict = bencode.bdecode(metadata_bytes)
            info = meta_dict[b"info"]
            pieces_blob: bytes = info[b"pieces"]
            pieces_b64 = base64.b64encode(pieces_blob).decode("ascii")
        except Exception:
            pieces_b64 = ""

        payload = {
            "name": offer["name"],
            "size": offer["size"],
            "piece_len": offer["piece_length"],
            "pieces_b64": pieces_b64,
            "info_hash": offer["info_hash"],
            "peer_ip": offer["peer_ip"],
            "peer_port": offer["peer_port"],
        }

        payload_bytes = json.dumps(payload).encode("utf-8")
        compressed = gzip.compress(payload_bytes)
        payload_b64 = base64.b64encode(compressed).decode("ascii")

        return {
            "payload_b64": payload_b64,
            "encoding": "gzip+base64",
        }

    # -------- Control-plane convenience endpoints on 8080 --------
    @app.post("/create-metadata-local")
    async def create_metadata_local(payload: dict[str, object]) -> dict[str, object]:
        path_raw = payload.get("file_path")
        if not isinstance(path_raw, str) or not path_raw.strip():
            raise HTTPException(status_code=400, detail="file_path is required")

        file_path = Path(path_raw).expanduser().resolve()
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="File not found")

        piece_length = None
        try:
            piece_length_val = payload.get("piece_length")
            if isinstance(piece_length_val, (int, float)):
                piece_length = int(piece_length_val)
        except Exception:
            piece_length = None

        meta_obj = create_meta_obj(file_path, piece_length=piece_length)
        meta_path = file_path.with_suffix(file_path.suffix + ".mtorrent")
        save_metadata(meta_obj, meta_path)

        meta_bytes = meta_path.read_bytes()
        metadata_registry[meta_obj.info_hash] = {
            "metadata_path": meta_path,
            "data_path": file_path,
        }
        return {
            "metadata_path": str(meta_path),
            "metadata_b64": base64.b64encode(meta_bytes).decode("ascii"),
            "info_hash": meta_obj.info_hash,
            "name": meta_obj.name,
            "size": meta_obj.length,
            "piece_length": meta_obj.piece_length,
        }

    @app.post("/create-metadata")
    async def create_metadata_endpoint(file: UploadFile = File(...)) -> dict[str, object]:
        # Persist uploaded file to temp while preserving the provided filename so the
        # receiver sees the right extension.
        original_name = file.filename or "file.bin"
        safe_name = original_name.replace("/", "_").replace("\\", "_")
        temp_dir = Path(tempfile.gettempdir())
        data_path = temp_dir / f"miniswarm_{secrets.token_hex(4)}_{safe_name}"
        data_path.write_bytes(await file.read())

        meta_obj = create_meta_obj(data_path, original_name=safe_name)
        # Keep the metadata path aligned with the source filename for easier debugging.
        meta_path = data_path.with_suffix(data_path.suffix + ".mtorrent")
        save_metadata(meta_obj, meta_path)

        meta_bytes = meta_path.read_bytes()
        metadata_registry[meta_obj.info_hash] = {
            "metadata_path": meta_path,
            "data_path": data_path,
        }
        return {
            "metadata_path": str(meta_path),
            "metadata_b64": base64.b64encode(meta_bytes).decode("ascii"),
            "info_hash": meta_obj.info_hash,
            "name": meta_obj.name,
            "size": meta_obj.length,
            "piece_length": meta_obj.piece_length,
        }

    @app.post("/seed")
    async def seed_endpoint(payload: dict[str, str], request: Request) -> dict[str, str]:
        meta_path = Path(payload.get("metadata_path", ""))
        # Find data path from registry if possible
        entry = None
        for rec in metadata_registry.values():
            if Path(rec["metadata_path"]) == meta_path:
                entry = rec
                break
        if entry is None:
            raise HTTPException(status_code=404, detail="Metadata not registered")
        data_path = Path(entry["data_path"])
        # Pick a free port so repeated /seed calls don't collide
        listen_port = _find_free_port(settings.default_listen_port)

        # Read metadata so we can auto-register an offer for discovery
        try:
            meta_obj = load_metadata(meta_path)
            meta_b64 = base64.b64encode(meta_path.read_bytes()).decode("ascii")
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=f"Invalid metadata: {exc}")

        tracker_ip = _local_ip()

        # Register an offer so receivers can discover it via /offers
        offer_id = secrets.token_hex(8)
        offers[offer_id] = {
            "offer_id": offer_id,
            "name": meta_obj.name,
            "size": meta_obj.length,
            "info_hash": meta_obj.info_hash,
            "piece_length": meta_obj.piece_length,
            # Peer engine runs on the tracker host; advertise that address, not the caller's.
            "peer_ip": tracker_ip,
            "peer_port": listen_port,
            "metadata_b64": meta_b64,
            "created_at": time.time(),
        }

        # Start peer as seed
        asyncio.create_task(
            run_peer(
                metadata_path=meta_path,
                data_path=data_path,
                listen_port=listen_port,
                is_seed=True,
                # Advertise the tracker using its reachable LAN IP, not 0.0.0.0.
                tracker_url=f"http://{tracker_ip}:{settings.tracker_port}",
            )
        )
        return {"info_hash": meta_obj.info_hash, "offer_id": offer_id, "listen_port": listen_port}

    @app.post("/leech")
    async def leech_endpoint(payload: dict[str, str]) -> dict[str, str]:
        meta_path = Path(payload.get("metadata_path", ""))
        if not meta_path.exists():
            raise HTTPException(status_code=404, detail="Metadata file not found")
        output = Path(f"downloads/{meta_path.stem}.bin")
        output.parent.mkdir(parents=True, exist_ok=True)
        asyncio.create_task(
            run_peer(
                metadata_path=meta_path,
                data_path=output,
                listen_port=settings.default_listen_port + 1,
                is_seed=False,
                tracker_url=f"http://{settings.tracker_host}:{settings.tracker_port}",
            )
        )
        return {"info_hash": meta_path.stem}

    # Lightweight websocket endpoint to satisfy the app's status stream connection.
    @app.websocket("/status")
    async def status_ws(websocket: WebSocket) -> None:
        await websocket.accept()
        # Send a minimal handshake/status event so the client doesn't error.
        await websocket.send_json({"mode": "seed", "progress": 0.0})
        # Keep alive briefly, then close.
        await asyncio.sleep(1)
        await websocket.close()

    return app
