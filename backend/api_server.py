"""FastAPI control plane for MiniSwarm peers."""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .config import settings
from .metadata import create_metadata, load_metadata, save_metadata
from .peer import run_peer


@dataclass
class SessionHandle:
    session_id: str
    info_hash: str
    mode: str  # seed or download
    metadata_path: Path
    data_path: Path
    tracker_url: str
    port: int
    task: asyncio.Task

    @property
    def status(self) -> str:
        if self.task.cancelled():
            return "cancelled"
        if self.task.done():
            return "finished"
        return "running"


class TorrentRequest(BaseModel):
    file_path: str
    output_path: Optional[str] = None
    piece_length: Optional[int] = None


class SeedRequest(BaseModel):
    metadata_path: Optional[str] = None
    data_path: str
    port: int = settings.default_listen_port
    tracker_url: str = f"http://127.0.0.1:{settings.tracker_port}"


class DownloadRequest(BaseModel):
    metadata_path: Optional[str] = None
    output_path: Optional[str] = None
    port: int = settings.default_listen_port + 1
    tracker_url: str = f"http://127.0.0.1:{settings.tracker_port}"


app = FastAPI(title="MiniSwarm API")
registry: Dict[str, Path] = {}
sessions: Dict[str, SessionHandle] = {}


@app.post("/torrents")
async def create_torrent_endpoint(req: TorrentRequest) -> dict:
    file_path = Path(req.file_path).resolve()
    piece_length = req.piece_length or settings.piece_length
    metadata = create_metadata(file_path, piece_length)
    output = Path(req.output_path).resolve() if req.output_path else file_path.with_suffix(".mtorrent")
    save_metadata(metadata, output)
    registry[metadata.info_hash] = output
    return {"info_hash": metadata.info_hash, "metadata_path": str(output)}


def _metadata_path_or_404(info_hash: str, override: Optional[str]) -> Path:
    if override:
        path = Path(override).resolve()
        if not path.exists():
            raise HTTPException(status_code=404, detail="Metadata file not found")
        registry[info_hash] = path
        return path
    if info_hash not in registry:
        raise HTTPException(status_code=404, detail="Unknown info hash")
    return registry[info_hash]


def _start_session(info_hash: str, metadata_path: Path, data_path: Path, port: int, tracker_url: str, mode: str) -> dict:
    session_id = secrets.token_hex(4)
    task = asyncio.create_task(
        run_peer(
            metadata_path=metadata_path,
            data_path=data_path,
            listen_port=port,
            is_seed=(mode == "seed"),
            tracker_url=tracker_url,
        )
    )
    handle = SessionHandle(
        session_id=session_id,
        info_hash=info_hash,
        mode=mode,
        metadata_path=metadata_path,
        data_path=data_path,
        tracker_url=tracker_url,
        port=port,
        task=task,
    )
    sessions[session_id] = handle
    return {"session_id": session_id, "status": handle.status}


@app.post("/torrents/{info_hash}/seed")
async def seed_endpoint(info_hash: str, req: SeedRequest) -> dict:
    metadata_path = _metadata_path_or_404(info_hash, req.metadata_path)
    data_path = Path(req.data_path).resolve()
    if not data_path.exists():
        raise HTTPException(status_code=404, detail="Data file missing for seed")
    return _start_session(info_hash, metadata_path, data_path, req.port, req.tracker_url, mode="seed")


@app.post("/torrents/{info_hash}/download")
async def download_endpoint(info_hash: str, req: DownloadRequest) -> dict:
    metadata_path = _metadata_path_or_404(info_hash, req.metadata_path)
    metadata = load_metadata(metadata_path)
    output = Path(req.output_path).resolve() if req.output_path else Path(f"downloads/{metadata.info_hash}.bin")
    output.parent.mkdir(parents=True, exist_ok=True)
    return _start_session(info_hash, metadata_path, output, req.port, req.tracker_url, mode="download")


@app.get("/torrents")
async def list_torrents() -> List[dict]:
    return [{"info_hash": key, "metadata_path": str(path)} for key, path in registry.items()]


@app.get("/torrents/{info_hash}/status")
async def torrent_status(info_hash: str) -> dict:
    handles = [handle for handle in sessions.values() if handle.info_hash == info_hash]
    if not handles:
        raise HTTPException(status_code=404, detail="No sessions for info hash")
    return {
        "sessions": [
            {
                "session_id": handle.session_id,
                "mode": handle.mode,
                "status": handle.status,
                "port": handle.port,
            }
            for handle in handles
        ]
    }


@app.get("/sessions")
async def list_sessions() -> List[dict]:
    return [
        {
            "session_id": handle.session_id,
            "info_hash": handle.info_hash,
            "mode": handle.mode,
            "status": handle.status,
            "port": handle.port,
        }
        for handle in sessions.values()
    ]


@app.on_event("shutdown")
async def shutdown_event() -> None:
    for handle in sessions.values():
        handle.task.cancel()
    await asyncio.gather(*[handle.task for handle in sessions.values()], return_exceptions=True)
