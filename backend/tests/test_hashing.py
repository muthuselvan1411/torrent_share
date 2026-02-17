from pathlib import Path

from backend.hashing import compute_piece_hashes, verify_piece


def test_piece_hashes(tmp_path):
    file_path = tmp_path / "data.bin"
    data = b"abcd" * 100
    file_path.write_bytes(data)
    hashes = compute_piece_hashes(file_path, piece_length=64)
    assert len(hashes) == ((len(data) + 63) // 64)
    assert verify_piece(data[:64], hashes[0])
