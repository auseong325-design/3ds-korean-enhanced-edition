import hashlib
import struct

import pytest

from k3ee.plaza_cia import (build_exefs, content_info_archive, keep_contents, retitle, set_content,
                            tmd_chunks, write_cia)


def make_tmd(chunks):
    """서명 0x10004 TMD(머리 0xB04 + 콘텐츠 레코드). chunks: (id, index, type, size)."""
    tmd = bytearray(0xB04)
    struct.pack_into(">I", tmd, 0, 0x10004)
    struct.pack_into(">Q", tmd, 0x18C, 0x0004000E00020800)
    struct.pack_into(">H", tmd, 0x1DE, len(chunks))
    struct.pack_into(">HH", tmd, 0x204, 0, len(chunks))
    for cid, index, ctype, size in chunks:
        tmd += struct.pack(">IHHQ", cid, index, ctype, size) + bytes(0x20)
    return tmd


def make_ticket():
    ticket = bytearray(0x350)
    struct.pack_into(">I", ticket, 0, 0x10004)
    return ticket


def test_retitle_keep_and_set_content(tmp_path):
    tmd = make_tmd([(0, 0, 0x0001, 1), (1, 1, 0x4001, 1)])
    ticket = make_ticket()
    retitle(tmd, ticket, 0x0004000E00027800, 14464)
    assert struct.unpack_from(">Q", tmd, 0x18C)[0] == 0x0004000E00027800
    assert struct.unpack_from(">Q", ticket, 0x1DC)[0] == 0x0004000E00027800
    assert struct.unpack_from(">H", tmd, 0x1DC)[0] == 14464 == struct.unpack_from(">H", ticket, 0x1E6)[0]
    assert [c["type"] for c in tmd_chunks(tmd)] == [0x0000, 0x4000]     # 암호화 표시 제거
    tmd = keep_contents(tmd, {0})
    assert [c["index"] for c in tmd_chunks(tmd)] == [0]
    content = tmp_path / "c0"
    content.write_bytes(b"NCCH" * 100)
    set_content(tmd, 0, content)
    chunk = tmd_chunks(tmd)[0]
    assert chunk["size"] == 400
    assert tmd[chunk["at"] + 0x10:chunk["at"] + 0x30] == hashlib.sha256(b"NCCH" * 100).digest()
    assert tmd[0x208:0x228] == hashlib.sha256(bytes(tmd[0xB04:0xB34])).digest()
    assert tmd[0x1E4:0x204] == hashlib.sha256(bytes(tmd[0x204:0xB04])).digest()
    with pytest.raises(KeyError):
        set_content(tmd, 5, content)


def test_write_cia_layout(tmp_path):
    tmd = make_tmd([(6, 0, 0, 0), (7, 2, 0, 0)])
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"A" * 100)
    b.write_bytes(b"B" * 30)
    set_content(tmd, 0, a)
    set_content(tmd, 2, b)
    out = tmp_path / "x.cia"
    report = write_cia(out, b"C" * 0xA00, bytes(make_ticket()), bytes(tmd), {0: a, 2: b})
    data = out.read_bytes()
    size, _, _, certs, tik, tmd_size, meta, content = struct.unpack_from("<IHHIIIIQ", data, 0)
    assert (size, certs, tik, tmd_size, meta, content) == (0x2020, 0xA00, 0x350, len(tmd), 0, 130)
    assert data[0x20] == 0b10100000                                    # 콘텐츠 0·2
    start = 0x2040 + 0xA00 + 0x380 + ((len(tmd) + 63) & ~63)
    assert data[start:] == b"A" * 100 + b"B" * 30
    assert report["contents"] == 2
    with pytest.raises(ValueError):
        write_cia(out, b"", bytes(make_ticket()), bytes(tmd), {0: a})


def test_build_exefs_header_and_hashes():
    exefs = build_exefs([(".code", b"x" * 0x201), ("icon", b"y" * 10)])
    name, offset, size = struct.unpack_from("<8sII", exefs, 0)
    assert (name.rstrip(b"\0"), offset, size) == (b".code", 0, 0x201)
    name, offset, size = struct.unpack_from("<8sII", exefs, 0x10)
    assert (name.rstrip(b"\0"), offset, size) == (b"icon", 0x400, 10)
    assert exefs[0x1E0:0x200] == hashlib.sha256(b"x" * 0x201).digest()
    assert exefs[0x1C0:0x1E0] == hashlib.sha256(b"y" * 10).digest()
    assert len(exefs) % 0x200 == 0


def test_content_info_archive_clears_descriptions():
    source = bytearray(8 + 0xC8 * 3)
    struct.pack_into("<II", source, 0, 1, 2)
    source[0xC8 + 8:0xC8 + 11] = b"BTL"
    source[0xC8 + 0x48:0xC8 + 0x50] = "설명".encode()[:8].ljust(8, b"\0")
    out = content_info_archive(bytes(source))
    assert out[0xC8 + 8:0xC8 + 11] == b"BTL"
    assert out[0xC8 + 0x48:0xC8 + 0xC8] == bytes(0x80)
    assert len(out) == len(source)
