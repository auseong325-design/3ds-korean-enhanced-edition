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


def _records(patch: bytes) -> list[tuple[int, int]]:
    out, pos = [], 5
    while patch[pos:pos + 3] != b"EOF":
        offset, size = int.from_bytes(patch[pos:pos + 3], "big"), int.from_bytes(patch[pos + 3:pos + 5], "big")
        out.append((offset, size))
        pos += 5 + size
    return out


def test_records_are_the_merged_runs_of_changed_bytes():
    """레코드 = 바뀐 바이트의 최대 구간(8바이트 이하 틈은 합침). 같은 구간을 조각째 건너뛰는 빠른 비교가 이 경계를 바꾸지 않는다."""
    import random

    rng = random.Random(9)
    for _ in range(200):
        size = rng.choice([1, 16, 17, 100, 4096, 70000])
        original = rng.randbytes(size)
        modified = bytearray(original)
        for _ in range(rng.randint(0, 12)):
            at = rng.randrange(size)
            chunk = rng.randbytes(min(rng.choice([1, 2, 9, 40, 500]), size - at))
            modified[at:at + len(chunk)] = chunk
        modified = bytes(modified) + rng.randbytes(rng.choice([0, 0, 3]))
        changed = [i for i in range(len(modified)) if i >= size or original[i] != modified[i]]
        runs: list[list[int]] = []
        for i in changed:
            if runs and i - runs[-1][1] <= 8:
                runs[-1][1] = i + 1
            else:
                runs.append([i, i + 1])
        assert _records(make_ips(original, modified)) == [(a, b - a) for a, b in runs]
        assert apply_ips(original, make_ips(original, modified)) == modified
