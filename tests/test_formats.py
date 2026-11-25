"""LZ11·darc·MSBT 읽기 모듈을 손으로 만든 최소 데이터로 검사한다."""

import struct

import pytest

from k3ee.darc import read_darc
from k3ee.lz import decompress
from k3ee.msbt import read_msbt


def test_lz11_literals_and_backreference():
    # "ABCABCABCABC": 리터럴 3개 + 거리 3, 길이 9 참조(짧은 형식: 길이-1이 상위 니블)
    body = bytes([0b00010000]) + b"ABC" + bytes([(9 - 1) << 4 | 0, 3 - 1])
    data = bytes([0x11]) + (12).to_bytes(3, "little") + body
    assert decompress(data) == b"ABCABCABCABC"


def test_lz10():
    body = bytes([0b00010000]) + b"ABC" + bytes([(9 - 3) << 4 | 0, 3 - 1])
    data = bytes([0x10]) + (12).to_bytes(3, "little") + body
    assert decompress(data) == b"ABCABCABCABC"


def test_lz_rejects_other_headers():
    with pytest.raises(ValueError):
        decompress(b"\x40\x00\x00\x00")


def _darc(files: dict[str, bytes]) -> bytes:
    """루트 아래 폴더 하나(dir)에 파일을 넣은 darc."""
    names = ["", ".", "dir", *files]
    blob = b""
    offsets = []
    for n in names:
        offsets.append(len(blob))
        blob += n.encode("utf-16le") + b"\0\0"
    count = len(names)
    table_len = count * 12 + len(blob)
    data_off = (0x1C + table_len + 3) & ~3
    entries = [
        struct.pack("<III", 0x01000000 | offsets[0], 0, count),
        struct.pack("<III", 0x01000000 | offsets[1], 0, count),
        struct.pack("<III", 0x01000000 | offsets[2], 1, count),
    ]
    payload = b""
    for i, (_name, content) in enumerate(files.items()):
        payload += b"\0" * (-len(payload) % 4)
        entries.append(struct.pack("<III", offsets[3 + i], data_off + len(payload), len(content)))
        payload += content
    header = b"darc" + struct.pack("<HHIIIII", 0xFEFF, 0x1C, 0x01000000, data_off + len(payload), 0x1C, table_len, data_off)
    body = header + b"".join(entries) + blob
    return body + b"\0" * (data_off - len(body)) + payload


def test_darc_paths_and_contents():
    files = read_darc(_darc({"a.msbt": b"hello", "b.bin": b"\x01\x02"}))
    assert files == {"dir/a.msbt": b"hello", "dir/b.bin": b"\x01\x02"}


def _section(magic: bytes, body: bytes) -> bytes:
    return magic + struct.pack("<I", len(body)) + b"\0" * 8 + body + b"\xAB" * (-len(body) % 16)


def _msbt(entries: dict[str, str]) -> bytes:
    lbl = struct.pack("<I", 1) + struct.pack("<II", len(entries), 12)
    for i, name in enumerate(entries):
        lbl += bytes([len(name)]) + name.encode() + struct.pack("<I", i)
    texts = [t.encode("utf-16le") + b"\0\0" for t in entries.values()]
    txt = struct.pack("<I", len(texts))
    pos = 4 + 4 * len(texts)
    for t in texts:
        txt += struct.pack("<I", pos)
        pos += len(t)
    txt += b"".join(texts)
    body = _section(b"LBL1", lbl) + _section(b"TXT2", txt)
    header = bytearray(b"MsgStdBn" + b"\xFF\xFE" + b"\0" * 22)
    struct.pack_into("<I", header, 0x12, 0x20 + len(body))
    return bytes(header) + body


def test_msbt_labels_and_text():
    assert read_msbt(_msbt({"top_nnid": "닌텐도 네트워크 ID", "empty": ""})) == {
        "top_nnid": "닌텐도 네트워크 ID",
        "empty": "",
    }


def test_lz11_compress_roundtrip():
    from k3ee.lz import compress

    samples = [b"", b"A", b"ABC" * 500, bytes(range(256)) * 20, b"\0" * 70000, bytes((i * 7919) % 251 for i in range(5000))]
    for sample in samples:
        assert decompress(compress(sample)) == sample


def test_msbt_patch_changes_only_requested_label():
    from k3ee.msbt import patch_msbt

    original = _msbt({"a": "one", "b": "", "c": "three"})
    assert patch_msbt(original, {}) == original
    patched = patch_msbt(original, {"b": "둘"})
    assert read_msbt(patched) == {"a": "one", "b": "둘", "c": "three"}
    assert len(patched) % 16 == 0
    with pytest.raises(KeyError):
        patch_msbt(original, {"nope": "x"})


def test_msbt_tag_notation_roundtrip():
    from k3ee.msbt import decode_text, encode_text

    raw = "가".encode("utf-16le") + struct.pack("<HHHH", 0x0E, 1, 0, 2) + b"\x64\x00" + "A".encode("utf-16le")
    raw += struct.pack("<HHH", 0x0F, 1, 0) + "<".encode("utf-16le") + b"\0\0"
    text = decode_text(raw)
    assert text == "가<1.0:6400>A</1.0><lt>"
    assert encode_text(text) == raw


def test_darc_replace_keeps_other_files():
    from k3ee.darc import replace_in_darc

    original = _darc({"a.msbt": b"hello", "b.bin": b"\x01\x02"})
    assert replace_in_darc(original, {}) == original
    changed = replace_in_darc(original, {"dir/a.msbt": b"a much longer replacement"})
    assert read_darc(changed) == {"dir/a.msbt": b"a much longer replacement", "dir/b.bin": b"\x01\x02"}
    with pytest.raises(KeyError):
        replace_in_darc(original, {"dir/none": b""})


def test_build_darc_roundtrip():
    from k3ee.darc import build_darc

    files = {"message_a/KR_Hangeul/a.msbt": b"one", "message_a/KR_Hangeul/RI.mstl": b"\x01" * 40, "message_b/KR_Hangeul/b.msbt": b"two!"}
    assert read_darc(build_darc(files)) == files
