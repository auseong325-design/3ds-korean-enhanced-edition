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


def file_aligns(data: bytes) -> dict[str, int]:
    """파일마다 원본에서 놓인 자리(전체 기준)의 정렬. 레이아웃 묶음은 텍스처만 0x80, 나머지는 4처럼 파일마다 다르다."""
    bom = struct.unpack_from(">H", data, 6)[0]
    e = "<" if bom == 0xFFFE else ">"
    data_at = struct.unpack_from(e + "I", data, 0x0C)[0]
    count = struct.unpack_from(e + "H", data, 0x14 + 6)[0]
    names_at = 0x20 + count * 0x10 + 8
    result = {}
    for i in range(count):
        _, name_off, start, _ = struct.unpack_from(e + "IIII", data, 0x20 + i * 0x10)
        at = names_at + (name_off & 0xFFFFFF) * 4
        name = data[at:data.index(b"\0", at)].decode()
        where = data_at + start
        result[name] = next(a for a in (0x2000, 0x1000, 0x800, 0x400, 0x200, 0x100, 0x80, 0x40, 0x20, 0x10, 8, 4, 1)
                            if where % a == 0)
    return result


def file_starts(data: bytes) -> dict[str, int]:
    """파일 이름 → 전체 기준 시작 위치."""
    bom = struct.unpack_from(">H", data, 6)[0]
    e = "<" if bom == 0xFFFE else ">"
    data_at = struct.unpack_from(e + "I", data, 0x0C)[0]
    count = struct.unpack_from(e + "H", data, 0x14 + 6)[0]
    names_at = 0x20 + count * 0x10 + 8
    result = {}
    for i in range(count):
        _, name_off, start, _ = struct.unpack_from(e + "IIII", data, 0x20 + i * 0x10)
        at = names_at + (name_off & 0xFFFFFF) * 4
        result[data[at:data.index(bytes(1), at)].decode()] = data_at + start
    return result


def replace(data: bytes, changes: dict[str, bytes]) -> bytes:
    """SARC 안 파일 내용만 바꾼다. 해시 승수·정렬은 원본에서 읽고, 파일마다 원본에서 놓였던 정렬을 지킨다
    (크기가 바뀐 텍스처가 어긋난 자리에 놓이면 실기에서 GPU가 멈춘다)."""
    files = read(data)
    unknown = set(changes) - set(files)
    if unknown:
        raise KeyError(f"SARC에 없는 파일: {sorted(unknown)[:5]}")
    files.update(changes)
    return write(files, **layout(data), aligns=file_aligns(data))


def write(files: dict[str, bytes], *, multiplier: int = 0x65, align: int = 0x80, data_align: int | None = None,
          little: bool = True, aligns: dict[str, int] | None = None) -> bytes:
    """aligns를 주면 그 파일은 전체 기준으로 그 정렬에 놓는다(없는 파일은 데이터 구역 기준 align)."""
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
    sfnt = struct.pack(e + "4sHH", b"SFNT", 8, 0) + bytes(names)
    head_len = 0x14 + len(sfat) + 0x10 * len(items) + len(sfnt)
    data_at = head_len + (-head_len % data_align)
    body = bytearray()
    nodes = b""
    for h, n in items:
        body += bytes(-len(body) % align)
        if aligns and n in aligns:
            body += bytes(-(data_at + len(body)) % aligns[n])
        start = len(body)
        body += files[n]
        nodes += struct.pack(e + "IIII", h, 0x01000000 | name_off[n], start, len(body))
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


def _yaz0_tokens(data: bytes) -> list[tuple[int, int, int]]:
    """(위치, 길이, 거리) 목록. 거리 0은 글자 그대로 한 바이트. 해시로 4KB 창에서 일치를 찾는다."""
    tokens = []
    pos, n = 0, len(data)
    table: dict[bytes, list[int]] = {}
    while pos < n:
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
            tokens.append((pos, best_len, best_dist))
            step = best_len
        else:
            tokens.append((pos, 1, 0))
            step = 1
        for k in range(pos, min(pos + step, n - 2)):
            table.setdefault(data[k:k + 3], []).append(k)
        pos += step
    return tokens


def _yaz0_pack(data: bytes, tokens) -> bytes:
    """토큰을 8개씩 묶어 흐름으로 쓴다(머리 제외)."""
    out = bytearray()
    for i in range(0, len(tokens), 8):
        flags = 0
        body = bytearray()
        for bit, (pos, n, dist) in enumerate(tokens[i:i + 8]):
            if dist == 0:
                flags |= 0x80 >> bit
                body.append(data[pos])
            elif n >= 0x12:
                body += bytes(((dist - 1) >> 8, (dist - 1) & 0xFF, n - 0x12))
            else:
                body += bytes((((n - 2) << 4) | ((dist - 1) >> 8), (dist - 1) & 0xFF))
        out.append(flags)
        out += body
    return bytes(out)


def yaz0_compress(data: bytes, *, alignment: int = 0) -> bytes:
    """간단한 Yaz0 압축."""
    return b"Yaz0" + struct.pack(">II", len(data), alignment) + bytes(4) + _yaz0_pack(data, _yaz0_tokens(data))


def _yaz0_pad(tokens: list) -> list:
    """토큰 수를 8의 배수로 맞춘다(뒤쪽 일치를 줄이고 그만큼 글자 토큰으로 푼다). 흐름 중간에 다른 흐름을 잇기 위한 것."""
    tokens = list(tokens)
    extra = -len(tokens) % 8
    i = len(tokens) - 1
    while extra and i >= 0:
        pos, n, dist = tokens[i]
        if dist:
            take = min(extra, n - 1)
            if take < n - 1 and n - take < 3:          # 남는 일치는 3바이트 이상이어야 한다
                take = n - 3
            if take > 0:
                keep = [] if take == n - 1 else [(pos, n - take, dist)]
                first = pos if take == n - 1 else pos + n - take
                count = n if take == n - 1 else take
                tokens[i:i + 1] = keep + [(first + k, 1, 0) for k in range(count)]
                extra -= take
        i -= 1
    if extra:
        raise ValueError("토큰 수를 맞출 수 없다")
    return tokens


def yaz0_patch_head(packed: bytes, changed_end: int, edit) -> bytes:
    """풀린 자료의 앞 changed_end 바이트 안만 고칠 때: 전체를 풀지 않고 앞부분만 풀어 edit(bytearray)로 고친 뒤
    그 부분만 다시 압축하고, 뒤는 원래 흐름을 그대로 붙인다. 뒤쪽 토큰은 0x1000바이트 안쪽만 가리키므로
    changed_end + 0x1000 뒤의 묶음 경계에서 자르면 안전하다. 길이는 바뀌지 않아야 한다."""
    if packed[:4] != b"Yaz0":
        raise ValueError("Yaz0가 아님")
    size = struct.unpack_from(">I", packed, 4)[0]
    need = min(size, changed_end + 0x1000)
    out = bytearray()
    pos = 16
    while len(out) < size and len(out) < need:
        flags = packed[pos]
        pos += 1
        for bit in range(8):
            if len(out) >= size:
                break
            if flags & (0x80 >> bit):
                out.append(packed[pos])
                pos += 1
            else:
                b1, b2 = packed[pos], packed[pos + 1]
                pos += 2
                dist = ((b1 & 0xF) << 8 | b2) + 1
                n = b1 >> 4
                if n == 0:
                    n = packed[pos] + 0x12
                    pos += 1
                else:
                    n += 2
                for _ in range(n):
                    out.append(out[-dist])
    whole = len(out) >= size
    before = bytes(out)
    edit(out)
    if len(out) != len(before) or out[changed_end:] != before[changed_end:]:
        raise ValueError("고친 범위가 약속과 다르다")
    head = bytes(out)
    tokens = _yaz0_tokens(head)
    if whole:
        return packed[:16] + _yaz0_pack(head, tokens)
    return packed[:16] + _yaz0_pack(head, _yaz0_pad(tokens)) + packed[pos:]
