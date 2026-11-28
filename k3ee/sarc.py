"""SARC 아카이브와 Yaz0(.szs) 압축 읽기·쓰기. 배지 뽑기 센터의 문구·레이아웃 묶음이 이 형식이다.

SARC: 머리 0x14(SARC, 머리 크기, BOM, 파일 크기, 데이터 위치, 버전), SFAT(노드 수, 해시 승수, 노드
[이름 해시, 이름 위치(0x01000000 | 오프셋/4), 데이터 시작, 데이터 끝]), SFNT(4바이트 정렬 이름), 데이터.
노드는 이름 해시 순으로 정렬되어 있어야 한다.
"""
from __future__ import annotations

import struct


def _hash(name: bytes, multiplier: int) -> int:
    value = 0
    for byte in name:
        value = (value * multiplier + (byte if byte < 0x80 else byte - 0x100)) & 0xFFFFFFFF
    return value


def read(data: bytes) -> dict[str, bytes]:
    if data[:4] != b"SARC":
        raise ValueError("SARC가 아님")
    bom = struct.unpack_from(">H", data, 6)[0]
    e = "<" if bom == 0xFFFE else ">"
    _, _, _, data_at = struct.unpack_from(e + "HHII", data, 4)
    sfat = struct.unpack_from(e + "H", data, 0x14 + 4)[0]
    sfat_header = 0x14
    if data[sfat_header:sfat_header + 4] != b"SFAT":
        raise ValueError("SFAT 없음")
    count = struct.unpack_from(e + "H", data, sfat_header + 6)[0]
    names_at = sfat_header + 0xC + count * 0x10
    if data[names_at:names_at + 4] != b"SFNT":
        raise ValueError("SFNT 없음")
    names_body = names_at + 8
    files = {}
    for i in range(count):
        _, attr, start, end = struct.unpack_from(e + "IIII", data, sfat_header + 0xC + i * 0x10)
        if attr & 0x01000000:
            off = names_body + (attr & 0xFFFF) * 4
            name = data[off:data.index(0, off)].decode("utf-8")
        else:
            name = f"_hash_{i}"
        files[name] = data[data_at + start:data_at + end]
    del sfat
    return files


def layout(data: bytes) -> dict:
    """원본을 같은 바이트로 다시 쓰는 데 필요한 값(해시 승수, 파일 정렬, 데이터 구역 정렬)."""
    bom = struct.unpack_from(">H", data, 6)[0]
    e = "<" if bom == 0xFFFE else ">"
    data_at = struct.unpack_from(e + "I", data, 0x0C)[0]
    count, multiplier = struct.unpack_from(e + "HI", data, 0x14 + 6)
    starts = [struct.unpack_from(e + "I", data, 0x20 + i * 0x10 + 8)[0] for i in range(count)]
    def largest(values):
        return next(a for a in (0x2000, 0x1000, 0x800, 0x400, 0x200, 0x100, 0x80, 0x40, 0x20, 0x10, 8, 4, 1)
                    if all(v % a == 0 for v in values))
    return {"multiplier": multiplier, "align": largest(starts or [0]), "data_align": largest([data_at]),
            "little": e == "<"}


def replace(data: bytes, changes: dict[str, bytes]) -> bytes:
    """SARC 안 파일 내용만 바꾼다. 해시 승수·정렬은 원본에서 읽는다."""
    files = read(data)
    unknown = set(changes) - set(files)
    if unknown:
        raise KeyError(f"SARC에 없는 파일: {sorted(unknown)[:5]}")
    files.update(changes)
    return write(files, **layout(data))


def write(files: dict[str, bytes], *, multiplier: int = 0x65, align: int = 0x80, data_align: int | None = None,
          little: bool = True) -> bytes:
    e = "<" if little else ">"
    data_align = data_align or align
    items = sorted(((_hash(n.encode(), multiplier), n) for n in files), key=lambda t: t[0])
    names = bytearray()
    name_off = {}
    for _, n in items:
        name_off[n] = len(names) // 4
        names += n.encode() + b"\0"
        names += bytes(-len(names) % 4)
    sfat = struct.pack(e + "4sHHI", b"SFAT", 0xC, len(items), multiplier)
    body = bytearray()
    nodes = b""
    for h, n in items:
        body += bytes(-len(body) % align)
        start = len(body)
        body += files[n]
        nodes += struct.pack(e + "IIII", h, 0x01000000 | name_off[n], start, len(body))
    sfnt = struct.pack(e + "4sHH", b"SFNT", 8, 0) + bytes(names)
    head_len = 0x14 + len(sfat) + len(nodes) + len(sfnt)
    data_at = head_len + (-head_len % data_align)
    total = data_at + len(body)
    header = struct.pack(e + "4sHHIIHH", b"SARC", 0x14, 0xFEFF, total, data_at, 0x100, 0)
    out = header + sfat + nodes + sfnt
    return out + bytes(data_at - len(out)) + bytes(body)


def yaz0_decompress(data: bytes) -> bytes:
    if data[:4] != b"Yaz0":
        raise ValueError("Yaz0가 아님")
    size = struct.unpack_from(">I", data, 4)[0]
    out = bytearray()
    pos = 16
    while len(out) < size:
        flags = data[pos]
        pos += 1
        for bit in range(8):
            if len(out) >= size:
                break
            if flags & (0x80 >> bit):
                out.append(data[pos])
                pos += 1
            else:
                b1, b2 = data[pos], data[pos + 1]
                pos += 2
                dist = ((b1 & 0xF) << 8 | b2) + 1
                n = b1 >> 4
                if n == 0:
                    n = data[pos] + 0x12
                    pos += 1
                else:
                    n += 2
                for _ in range(n):
                    out.append(out[-dist])
    return bytes(out)


def yaz0_compress(data: bytes, *, alignment: int = 0) -> bytes:
    """간단한 Yaz0 압축(해시로 4KB 창에서 일치를 찾는다)."""
    out = bytearray(b"Yaz0" + struct.pack(">II", len(data), alignment) + bytes(4))
    pos, n = 0, len(data)
    table: dict[bytes, list[int]] = {}
    while pos < n:
        flag_at = len(out)
        out.append(0)
        flags = 0
        for bit in range(8):
            if pos >= n:
                break
            best_len = best_dist = 0
            if pos + 3 <= n:
                for cand in reversed(table.get(data[pos:pos + 3], [])[-24:]):
                    dist = pos - cand
                    if dist > 0x1000:
                        break
                    length = 3
                    while length < 0x111 and pos + length < n and data[cand + length] == data[pos + length]:
                        length += 1
                    if length > best_len:
                        best_len, best_dist = length, dist
                        if length == 0x111:
                            break
            if best_len >= 3:
                d = best_dist - 1
                if best_len >= 0x12:
                    out += bytes((d >> 8, d & 0xFF, best_len - 0x12))
                else:
                    out += bytes((((best_len - 2) << 4) | (d >> 8), d & 0xFF))
                step = best_len
            else:
                flags |= 0x80 >> bit
                out.append(data[pos])
                step = 1
            for k in range(pos, min(pos + step, n - 2)):
                table.setdefault(data[k:k + 3], []).append(k)
            pos += step
        out[flag_at] = flags
    return bytes(out)
