import asyncio
import logging
import socket
from contextlib import suppress
from pathlib import Path

import pytest
import uvicorn

from backend.metadata import create_metadata, save_metadata
from backend.peer import run_peer
from backend import tracker

logging.basicConfig(level=logging.INFO)


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


async def _start_tracker(port: int):
    app = tracker.get_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    return server, task


@pytest.mark.asyncio
async def test_local_seed_and_leech(tmp_path):
    tracker_port = _free_port()
    server, server_task = await _start_tracker(tracker_port)
    tracker_url = f"http://127.0.0.1:{tracker_port}"

    data_file = tmp_path / "payload.bin"
    payload = b"sample-data" * 1024
    data_file.write_bytes(payload)
    metadata = create_metadata(data_file)
    metadata_path = tmp_path / "payload.mtorrent"
    save_metadata(metadata, metadata_path)

    download_target = tmp_path / "download.bin"

    seed_task = asyncio.create_task(
        run_peer(
            metadata_path=metadata_path,
            data_path=data_file,
            listen_port=6501,
            is_seed=True,
            tracker_url=tracker_url,
        )
    )

    await asyncio.sleep(1.0)

    download_task = asyncio.create_task(
        run_peer(
            metadata_path=metadata_path,
            data_path=download_target,
            listen_port=6502,
            is_seed=False,
            tracker_url=tracker_url,
        )
    )

    await asyncio.wait_for(download_task, timeout=60)

    assert download_target.read_bytes() == payload

    seed_task.cancel()
    with suppress(asyncio.CancelledError):
        await seed_task
    server.should_exit = True
    await server_task
