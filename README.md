# MiniSwarm Backend

Minimal BitTorrent-like backend powering the MiniSwarm demo: FastAPI tracker and control-plane APIs plus an asyncio peer engine that handles metadata, piece storage, and peer-to-peer transfers.

## What it does
- Tracker (`backend/tracker.py`): HTTP announce/peer list, offer registry (with QR payload support), convenience endpoints to create metadata and auto-start seeding.
- Control API (`backend/api_server.py`): Create `.mtorrent` files, start seed/download sessions, and inspect active sessions.
- Peer engine (`backend/peer.py`): Custom MiniSwarm wire protocol (handshake, bitfield, request/piece/have), piece integrity via SHA-256, concurrent uploads/downloads.
- Metadata + storage: Bencode helpers, info-hash creation, piece hashing, and piece-aligned file IO.
- CLI (`backend/cli.py`): Local commands to create torrents, seed, and leech.

## Setup
```bash
pip install -r requirements.txt
```

## Run tracker (HTTP control + offers)
```bash
uvicorn backend.tracker:get_app --host 0.0.0.0 --port 8080
```

## Run control-plane API
```bash
uvicorn backend.api_server:app --host 0.0.0.0 --port 9000
```

## Common flows
- Create metadata (REST): POST `/torrents` with `file_path` to get `.mtorrent` and `info_hash`.
- Seed via API: POST `/torrents/{info_hash}/seed` with `data_path` to start a seeding session.
- Download via API: POST `/torrents/{info_hash}/download` to pull data into `downloads/<info_hash>.bin`.
- Tracker offer path: POST `/create-metadata` or `/offers/register`, then peers query `/offers` or `/offers/{id}/metadata`.
- CLI examples:
  - `python -m backend.cli create-torrent path/to/file.bin`
  - `python -m backend.cli seed path/to/file.bin.mtorrent --data path/to/file.bin`
  - `python -m backend.cli leech path/to/file.bin.mtorrent`

## Tests
```bash
pytest backend/tests
```

## Repo
Origin: https://github.com/muthuselvan1411/torrent_share
