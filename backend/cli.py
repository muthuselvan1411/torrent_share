"""Command line entry points for MiniSwarm."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from .config import settings
from .metadata import create_metadata, load_metadata, save_metadata
from .peer import run_peer


def cmd_create(args: argparse.Namespace) -> None:
    file_path = Path(args.file).resolve()
    piece_length = args.piece_length or settings.piece_length
    metadata = create_metadata(file_path, piece_length)
    output = Path(args.output).resolve() if args.output else file_path.with_suffix(".mtorrent")
    save_metadata(metadata, output)
    print(f"Created metadata at {output} (info_hash={metadata.info_hash})")


def _load_metadata(metadata_path: Path):
    return load_metadata(metadata_path)


def cmd_seed(args: argparse.Namespace) -> None:
    metadata_path = Path(args.metadata).resolve()
    data_path = Path(args.data).resolve()
    tracker_url = args.tracker
    asyncio.run(
        run_peer(
            metadata_path=metadata_path,
            data_path=data_path,
            listen_port=args.port,
            is_seed=True,
            tracker_url=tracker_url,
        )
    )


def cmd_leech(args: argparse.Namespace) -> None:
    metadata_path = Path(args.metadata).resolve()
    metadata = _load_metadata(metadata_path)
    output = Path(args.output).resolve() if args.output else Path(f"downloads/{metadata.info_hash}.bin")
    output.parent.mkdir(parents=True, exist_ok=True)
    tracker_url = args.tracker
    asyncio.run(
        run_peer(
            metadata_path=metadata_path,
            data_path=output,
            listen_port=args.port,
            is_seed=False,
            tracker_url=tracker_url,
        )
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="miniswarm", description="MiniSwarm CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    create_p = sub.add_parser("create-torrent", help="Create .mtorrent metadata file")
    create_p.add_argument("file", help="Path to data file")
    create_p.add_argument("--output", help="Output metadata path")
    create_p.add_argument("--piece-length", type=int, default=settings.piece_length)
    create_p.set_defaults(func=cmd_create)

    seed_p = sub.add_parser("seed", help="Seed an existing torrent")
    seed_p.add_argument("metadata", help="Path to .mtorrent file")
    seed_p.add_argument("--data", required=True, help="Path to actual data file")
    seed_p.add_argument("--port", type=int, default=settings.default_listen_port)
    seed_p.add_argument("--tracker", default=f"http://127.0.0.1:{settings.tracker_port}")
    seed_p.set_defaults(func=cmd_seed)

    leech_p = sub.add_parser("leech", help="Download a torrent")
    leech_p.add_argument("metadata", help="Path to .mtorrent file")
    leech_p.add_argument("--output", help="Target output file path")
    leech_p.add_argument("--port", type=int, default=settings.default_listen_port + 1)
    leech_p.add_argument("--tracker", default=f"http://127.0.0.1:{settings.tracker_port}")
    leech_p.set_defaults(func=cmd_leech)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
