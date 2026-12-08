"""NARC(Nitro 아카이브) 읽기·쓰기 — 마리오와 함께 사진의 `*.szs`(Yaz0로 압축한 NARC)가 이 형식이다.

머리 0x10: `NARC`, BOM FE FF, 판 0x0100, 전체 크기 u32, 머리 크기 u16(0x10), 절 수 u16(3).
BTAF: [`BTAF`, 절 크기, 파일 수 u16, 0 u16] + 파일마다 (GMIF 자료 안의 시작, 끝) u32 쌍.
BTNF: 이름 표. 디렉터리마다 8바이트 머리(하위 표 위치 u32, 첫 파일 번호 u16, 디렉터리 수/부모 u16) 뒤에 항목들
      (길이 바이트, 비트 7 = 디렉터리, 이름, 디렉터리면 번호 u16), 0으로 끝난다.
GMIF: [`GMIF`, 절 크기] + 파일 자료(4바이트 정렬).
"""
from __future__ import annotations

import struct


def _section(data: bytes, pos: int, magic: bytes) -> tuple[int, int]:
    if data[pos:pos + 4] != magic:
        raise ValueError(f"{magic!r} 절이 아니다: {data[pos:pos + 4]!r}")
    return pos, struct.unpack_from("<I", data, pos + 4)[0]


def read(data: bytes) -> dict[str, bytes]:
    """경로(디렉터리/이름) → 자료. 차례는 파일 번호 순."""
    if data[:4] != b"NARC":
        raise ValueError("NARC가 아니다")
    head = struct.unpack_from("<H", data, 0xC)[0]
    fat, fat_size = _section(data, head, b"BTAF")
    count = struct.unpack_from("<H", data, fat + 8)[0]
    spans = [struct.unpack_from("<II", data, fat + 12 + 8 * i) for i in range(count)]
    fnt, fnt_size = _section(data, fat + fat_size, b"BTNF")
    img, _ = _section(data, fnt + fnt_size, b"GMIF")
    names = _names(data[fnt + 8:fnt + fnt_size], count)
    return {names[i]: data[img + 8 + a:img + 8 + b] for i, (a, b) in enumerate(spans)}


def _names(table: bytes, count: int) -> list[str]:
    names = [f"{i}" for i in range(count)]

    def walk(dir_id: int, prefix: str):
        sub, first, _ = struct.unpack_from("<IHH", table, (dir_id & 0xFFF) * 8)
        pos, file_id = sub, first
        while True:
            length = table[pos]
            pos += 1
            if length == 0:
                break
            name = table[pos:pos + (length & 0x7F)].decode("ascii")
            pos += length & 0x7F
            if length & 0x80:
                child = struct.unpack_from("<H", table, pos)[0]
                pos += 2
                walk(child, prefix + name + "/")
            else:
                names[file_id] = prefix + name
                file_id += 1

    walk(0xF000, "")
    return names


ALIGN = 0x80          # 이 앱의 묶음: 파일 자료·GMIF 자료 시작·전체 크기를 0x80에 맞추고 빈자리는 0xFF


def write(files: dict[str, bytes], align: int = ALIGN) -> bytes:
    """read()가 돌려준 차례(파일 번호 순)대로 다시 묶는다. 디렉터리는 처음 나온 차례로 번호를 매긴다(한 단계까지)."""
    names = list(files)
    dirs: list[str] = []
    for name in names:
        d = name.rsplit("/", 1)[0] if "/" in name else ""
        if d and d not in dirs:
            dirs.append(d)
    if any("/" in d for d in dirs):
        raise ValueError("두 단계 이상의 디렉터리는 지원하지 않는다")
    first_id = {d: next(i for i, n in enumerate(names) if (n.rsplit("/", 1)[0] if "/" in n else "") == d) for d in [""] + dirs}
    subs: list[bytes] = []
    entries = [(d, True, i) for i, d in enumerate(dirs)] + [(n, False, 0) for n in names if "/" not in n]
    root = bytearray()
    for name, is_dir, i in sorted(entries, key=lambda e: e[0].lower()):   # 루트 표는 대소문자를 가리지 않는 이름 차례(원본과 같음)
        raw = name.encode("ascii")
        root += (bytes([0x80 | len(raw)]) + raw + struct.pack("<H", 0xF001 + i)) if is_dir else (bytes([len(raw)]) + raw)
    subs.append(bytes(root) + b"\0")
    for d in dirs:
        sub = bytearray()
        for name in names:
            if name.startswith(d + "/"):
                raw = name[len(d) + 1:].encode("ascii")
                sub += bytes([len(raw)]) + raw
        subs.append(bytes(sub) + b"\0")
    head = bytearray()
    pos = 8 * (1 + len(dirs))
    for i, d in enumerate([""] + dirs):
        head += struct.pack("<IHH", pos, first_id[d], 1 + len(dirs) if i == 0 else 0xF000)
        pos += len(subs[i])
    table = bytearray(head + b"".join(subs))
    fat_size = 12 + 8 * len(names)
    while (16 + fat_size + 8 + len(table) + 8) % align:
        table += b"\xff"
    blob, spans = bytearray(), []
    for name in names:
        while len(blob) % align:
            blob += b"\xff"
        spans.append((len(blob), len(blob) + len(files[name])))
        blob += files[name]
    while (16 + fat_size + 8 + len(table) + 8 + len(blob)) % align:
        blob += b"\xff"
    fat = b"BTAF" + struct.pack("<IHH", fat_size, len(names), 0) + b"".join(struct.pack("<II", a, b) for a, b in spans)
    fnt = b"BTNF" + struct.pack("<I", 8 + len(table)) + bytes(table)
    img = b"GMIF" + struct.pack("<I", 8 + len(blob)) + bytes(blob)
    body = fat + fnt + img
    return b"NARC" + struct.pack("<HHIHH", 0xFFFE, 0x0100, 16 + len(body), 16, 3) + body
