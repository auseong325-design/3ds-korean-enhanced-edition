import os

import pytest

from k3ee.ips import apply_ips, make_ips


def test_roundtrip_small():
    original = bytes(range(256)) * 4
    modified = bytearray(original)
    modified[10:14] = b"\xde\xad\xbe\xef"
    modified[500] ^= 0xFF
    patch = make_ips(original, bytes(modified))
    assert patch.startswith(b"PATCH") and patch.endswith(b"EOF")
    assert apply_ips(original, patch) == bytes(modified)


def test_roundtrip_grown_file():
    original = os.urandom(1000)
    modified = original + b"\x01\x02\x03" * 50
    assert apply_ips(original, make_ips(original, modified)) == modified


def test_identical_is_empty_patch():
    data = os.urandom(64)
    assert make_ips(data, data) == b"PATCHEOF"


def test_long_run_is_split():
    original = bytes(0x12000)
    modified = bytes([0xAA]) * 0x12000
    assert apply_ips(original, make_ips(original, modified)) == modified


def test_eof_offset_is_avoided():
    size = 0x454F46 + 16
    original = bytes(size)
    modified = bytearray(original)
    modified[0x454F46] = 0x7F
    patch = make_ips(original, bytes(modified))
    # 레코드 오프셋으로 "EOF"가 나오면 안 된다 (맨 끝 종료 표식만 허용)
    assert patch.count(b"EOF") == 1
    assert apply_ips(original, patch) == bytes(modified)


def test_shrink_rejected():
    with pytest.raises(ValueError):
        make_ips(b"abcd", b"ab")


def test_merge_ips_combines_and_rejects_overlap():
    import pytest

    from k3ee.ips import apply_ips, ips_ranges, make_ips, merge_ips

    original = bytes(64)
    a = bytearray(original); a[4:8] = b"AAAA"
    b = bytearray(original); b[40:44] = b"BBBB"
    c = bytearray(original); c[6:10] = b"CCCC"
    pa, pb, pc = (make_ips(original, bytes(x)) for x in (a, b, c))
    merged = apply_ips(original, merge_ips(original, pa, pb))
    assert merged[4:8] == b"AAAA" and merged[40:44] == b"BBBB"
    assert ips_ranges(pa) == [(4, 8)]
    with pytest.raises(ValueError):
        merge_ips(original, pa, pc)


def test_merge_ips_allows_identical_overlap():
    from k3ee.ips import apply_ips, make_ips, merge_ips

    original = bytes(32)
    a = bytearray(original); a[4:8] = b"SAME"
    b = bytearray(original); b[4:8] = b"SAME"; b[20:22] = b"XY"
    merged = apply_ips(original, merge_ips(original, make_ips(original, bytes(a)), make_ips(original, bytes(b))))
    assert merged[4:8] == b"SAME" and merged[20:22] == b"XY"
