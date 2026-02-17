"""Centralised configuration for MiniSwarm backend."""

from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(slots=True)
class Settings:
    """Holds tunable knobs for the backend."""

    tracker_host: str = "0.0.0.0"
    tracker_port: int = 8080

    api_host: str = "0.0.0.0"
    api_port: int = 9000

    default_listen_port: int = 6001
    default_dht_port: int = 7001

    piece_length: int = 256 * 1024
    block_size: int = 1024 * 1024  # 1MB blocks for max throughput

    tracker_cleanup_seconds: int = 300
    peer_announce_interval: int = 30

    storage_dir: str = os.path.join(os.getcwd(), "data")


settings = Settings()
