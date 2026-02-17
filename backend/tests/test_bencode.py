import pytest

from backend import bencode


def test_round_trip_dict():
    payload = {b"key": 123, b"list": [b"abc", 42]}
    encoded = bencode.bencode(payload)
    decoded = bencode.bdecode(encoded)
    assert decoded == payload


def test_string_and_int_encoding():
    data = [bencode.bencode(5), bencode.bencode("hi"), bencode.bencode(["one", "two"])]
    assert data[0] == b"i5e"
    assert bencode.bdecode(data[1]) == b"hi"
    assert bencode.bdecode(data[2]) == [b"one", b"two"]
