import random

import pytest

from k3ee.lzh8 import compress, decompress, store


LITERALS = bytes.fromhex("40 05 00 00 01 00 c0 10 48 40 00 00 00 c0 02 00 00 00 00 58")


def test_lzh8_reads_payload_as_little_endian_words():
    assert decompress(LITERALS) == b"ABABB"


def test_lzh8_copies_an_overlapping_backreference():
    backref = bytes.fromhex("40 04 00 00 01 00 c0 10 60 00 00 00 00 c0 02 00 00 00 00 40")
    assert decompress(backref) == b"AAAA"


def test_lzh8_rejects_partial_payload_word():
    with pytest.raises(ValueError, match="32비트"):
        decompress(LITERALS[:-1])


def test_lzh8_compress_round_trips_and_shrinks():
    """전국도감은 LZH8만 읽는다(LZ11 GUI 묶음은 아래 화면이 검게 나왔다). 풀린 크기로 담으면 읽기 버퍼가 몇 배로
    커지므로 원본처럼 압축해 넣는다. 어떤 자료든 다시 풀면 같고, 되풀이가 많은 자료는 줄어든다."""
    rng = random.Random(7)
    noise = bytes(rng.getrandbits(8) for _ in range(5000))
    samples = {
        "한 바이트": b"a",
        "같은 바이트": bytes(70000),                       # 창(32 KiB)보다 길다
        "글": "가나다라 ABC ".encode() * 3000,
        "섞임": noise[:1000] + b"Pokedex " * 500 + noise,
        "무작위": noise,
    }
    for name, data in samples.items():
        packed = compress(data)
        assert decompress(packed) == data, name
        assert len(packed) <= len(store(data)), name
    assert len(compress(samples["글"])) < len(samples["글"]) // 50
    assert len(compress(samples["같은 바이트"])) < 200
