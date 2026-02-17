"""Quick seed the final.mp4 file for testing"""
import asyncio
import base64
from pathlib import Path

import aiohttp

from backend.metadata import load_metadata
from backend.peer import run_peer


async def register_offer(metadata_path: Path, tracker_url: str, listen_port: int) -> None:
    """Send offer registration to tracker so clients can discover without a .mtorrent file."""
    metadata_bytes = metadata_path.read_bytes()
    metadata_b64 = base64.b64encode(metadata_bytes).decode()
    meta = load_metadata(metadata_path)
    payload = {
    "name": meta.name,
    "size": meta.length,
    "info_hash": meta.info_hash,
    "piece_length": meta.piece_length,
    "peer_port": listen_port,
    "metadata_b64": metadata_b64,
    }
    async with aiohttp.ClientSession() as session:
        async with session.post(f"{tracker_url}/offers/register", json=payload) as resp:
            if resp.status != 200:
                text = await resp.text()
                print(f"⚠️ Offer registration failed ({resp.status}): {text}")
            else:
                data = await resp.json()
                print(f"📢 Offer registered with id {data.get('offer_id')}")

async def main():
    print("🌱 Starting to seed final.mp4...")
    print("Make sure tracker is running at http://192.168.1.45:8080")
    print("Press Ctrl+C to stop seeding\n")
    metadata_path = Path("final.mtorrent")
    tracker = "http://192.168.1.45:8080"
    listen_port = 6881

    # Advertise offer for discovery
    try:
        await register_offer(metadata_path, tracker, listen_port)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠️ Offer registration skipped: {exc}")

    await run_peer(
        metadata_path=metadata_path,
        data_path=Path(r"C:\Users\mu2ce\Videos\final.mp4"),
        listen_port=listen_port,
        is_seed=True,
        tracker_url=tracker,
    )

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n✅ Stopped seeding")
