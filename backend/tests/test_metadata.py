from pathlib import Path

from backend.metadata import create_metadata, load_metadata, save_metadata


def test_metadata_create_and_load(tmp_path):
    data_file = tmp_path / "sample.bin"
    data_file.write_bytes(b"hello world" * 10)
    metadata = create_metadata(data_file, piece_length=4)
    meta_path = tmp_path / "sample.mtorrent"
    save_metadata(metadata, meta_path)

    loaded = load_metadata(meta_path)
    assert loaded.info_hash == metadata.info_hash
    assert loaded.piece_length == 4
    assert len(loaded.piece_hashes) == len(metadata.piece_hashes)
