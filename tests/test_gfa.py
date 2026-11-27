import struct

from k3ee import gfa


def make_gfa(entries):
    """GFAC 0x301(압축 없음): 머리 0x2C, 색인, 이름 표, 데이터(0x80 정렬)."""
    names = b"".join(name.encode() + b"\0" for name, _ in entries)
    index = 0x2C
    index_size = 4 + 16 * len(entries)
    names_at = index + index_size
    payload = (names_at + len(names) + 0x7F) & ~0x7F
    body = bytearray()
    table = struct.pack("<I", len(entries))
    name_at = names_at
    for name, data in entries:
        body += bytes(-len(body) % 0x80)
        table += struct.pack("<4I", 0, name_at, len(data), payload + len(body))
        name_at += len(name) + 1
        body += data
    head = bytearray(payload)
    head[:8] = gfa.MAGIC
    struct.pack_into("<4I", head, 0x0C, index, index_size, payload, len(body))
    head[index:index + index_size] = table
    head[names_at:names_at + len(names)] = names
    return bytes(head) + bytes(body)


def test_write_keeps_0x80_alignment():
    template = make_gfa([("a.bclin", b"x" * 0x8E), ("b.arc", b"y" * 0x100), ("c.bclin", b"z" * 5)])
    entries = gfa.read(template)
    changed = [(n, h, d + b"!" if n == "a.bclin" else d) for n, h, d in entries]
    for compress in (False, True):
        out = gfa.write(template, changed, compress=compress)
        assert [(n, d) for n, _, d in gfa.read(out)] == [(n, d) for n, _, d in changed]
        index, _, payload, _ = struct.unpack_from("<4I", out, 0x0C)
        for i in range(3):
            offset = struct.unpack_from("<I", out, index + 4 + 16 * i + 12)[0]
            assert (offset - payload) % 0x80 == 0
