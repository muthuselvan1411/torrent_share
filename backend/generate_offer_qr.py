"""
Fetch an offer's QR payload from the tracker and save a PNG QR code.
Usage:
  python generate_offer_qr.py --offer-id <id> [--base-url http://192.168.1.45:8080] [--out offer_qr.png]
If offer-id is omitted, the first available offer is used.
"""
import argparse
import sys
import base64
import gzip
import json
from pathlib import Path

import requests
import qrcode


def fetch_offer_id(base_url: str) -> str:
    resp = requests.get(f"{base_url}/offers", timeout=5)
    resp.raise_for_status()
    offers = resp.json().get("offers", [])
    if not offers:
        raise SystemExit("No offers available on tracker")
    return offers[0]["offer_id"]


def fetch_payload(base_url: str, offer_id: str) -> dict:
    resp = requests.get(f"{base_url}/offers/{offer_id}/qr-payload", timeout=5)
    resp.raise_for_status()
    return resp.json()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offer-id", help="Offer ID to fetch (defaults to first offer)")
    parser.add_argument("--base-url", default="http://192.168.1.45:8080", help="Tracker base URL")
    parser.add_argument("--out", default="offer_qr.png", help="Output PNG path")
    args = parser.parse_args()

    offer_id = args.offer_id or fetch_offer_id(args.base_url)
    payload = fetch_payload(args.base_url, offer_id)

    # Prefer compressed payload; if absent, compress locally to stay within QR limits
    if isinstance(payload, dict) and "payload_b64" in payload:
        compressed_bytes = base64.b64decode(payload["payload_b64"])
    else:
        raw_json = json.dumps(payload)
        compressed_bytes = gzip.compress(raw_json.encode("utf-8"))

    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=8, border=2)
    qr.add_data(compressed_bytes)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    out_path = Path(args.out)
    img.save(out_path)
    print(f"Saved QR for offer {offer_id} -> {out_path}")
    print("Payload preview:")
    print(payload)


if __name__ == "__main__":
    try:
        main()
    except requests.RequestException as exc:
        print(f"Request failed: {exc}")
        sys.exit(1)
