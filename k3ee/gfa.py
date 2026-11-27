"""Good-Feel GFAC(0x301) 아카이브 읽기·쓰기. 광장 DLC와 업데이트의 .gfa가 이 형식이다.

구조: 0x2C 헤더(GFAC, 버전 0x301, 색인 위치·크기, 데이터 위치·크기), 색인(개수, 16바이트 항목
[이름 해시, 이름 위치(최상위 비트는 마지막 표시), 크기, 데이터 위치]), 이름 표, 데이터.
데이터는 통째로 GFCP(버전 1, 방식 3 = 헤더 없는 LZ10)로 압축되어 있을 수 있다.
"""
from __future__ import annotations

import struct

from k3ee.lz import decompress as _lz_decompress

MAGIC = b"GFAC\x01\x03\x00\x00"


def _lz10(data: bytes, size: int) -> bytes:
    return _lz_decompress(b"\x10" + size.to_bytes(3, "little") + data) if size < 1 << 24 else \
        _lz_decompress(b"\x10\0\0\0" + size.to_bytes(4, "little") + data)


def lz10_compress(data: bytes) -> bytes:
    """간단한 LZ10 압축(헤더 없음). 해시로 4KB 창에서 3~18바이트 일치를 찾는다."""
    out = bytearray()
    pos, n = 0, len(data)
    table: dict[bytes, list[int]] = {}
    while pos < n:
        flag_at = len(out)
        out.append(0)
        flags = 0
        for bit in range(8):
            if pos >= n:
                break
            best_len = best_disp = 0
            if pos + 3 <= n:
                for cand in reversed(table.get(data[pos:pos + 3], [])[-32:]):
                    disp = pos - cand
                    if disp > 0x1000:
                        break
                    if disp < 2:              # 3DS 일부 해제기는 거리 1을 싫어하지 않지만 보수적으로
                        continue
                    length = 3
                    while length < 18 and pos + length < n and data[cand + length] == data[pos + length]:
                        length += 1
                    if length > best_len:
                        best_len, best_disp = length, disp
                        if length == 18:
                            break
            if best_len >= 3:
                flags |= 0x80 >> bit
                value = ((best_len - 3) << 12) | (best_disp - 1)
                out += bytes((value >> 8, value & 0xFF))
                step = best_len
            else:
                out.append(data[pos])
                step = 1
            for k in range(pos, min(pos + step, n - 2)):
                table.setdefault(data[k:k + 3], []).append(k)
            pos += step
        out[flag_at] = flags
    return bytes(out)


def lz10_literal(data: bytes) -> bytes:
    """일치 없이 리터럴만 쓰는 LZ10(빠름, 원본보다 1/8 커짐)."""
    out = bytearray()
    for start in range(0, len(data), 8):
        out.append(0)
        out += data[start:start + 8]
    return bytes(out)


def read(data: bytes) -> list[tuple[str, int, bytes]]:
    """(이름, 해시, 내용) 목록. 순서는 색인 순서를 따른다."""
    if data[:8] != MAGIC:
        raise ValueError("GFAC 0x301이 아님")
    index, index_size, payload, stored = struct.unpack_from("<4I", data, 0x0C)
    body = data[payload:payload + stored]
    if body[:4] == b"GFCP":
        version, method, size, packed = struct.unpack_from("<4I", body, 4)
        if version != 1 or method != 3:
            raise ValueError(f"지원하지 않는 GFCP: {version} {method}")
        body = _lz10(body[20:20 + packed], size)
    count = struct.unpack_from("<I", data, index)[0]
    entries = []
    for i in range(count):
        name_hash, name_at, size, offset = struct.unpack_from("<4I", data, index + 4 + 16 * i)
        name_at &= 0x7FFFFFFF
        name = data[name_at:data.index(0, name_at)].decode("ascii")
        start = offset - payload
        entries.append((name, name_hash, body[start:start + size]))
    return entries


ALIGN = 0x80   # 항목 데이터 정렬. 원본 GFA는 모든 항목이 0x80 경계에 있다.


def write(template: bytes, entries: list[tuple[str, int, bytes]], *, compress: bool = True) -> bytes:
    """원본(template)의 헤더 값과 이름 표를 유지하고 내용만 바꿔 다시 쓴다.

    항목 이름·순서는 원본과 같아야 한다. 항목은 원본처럼 0x80 경계에 둔다. 게임은 풀어 놓은
    내용을 그대로 GPU 텍스처로 쓰므로(.arc 안 .bclim, .bcres 안 텍스처), 정렬이 어긋나면
    에뮬레이터에서는 보이지만 실기에서는 광장 진입 때 GPU가 멈춘다(2026-11-28 실기 무한 로딩).
    """
    old = read(template)
    if [e[0] for e in old] != [e[0] for e in entries]:
        raise ValueError("항목 이름·순서가 원본과 다름")
    index, index_size, payload, _ = struct.unpack_from("<4I", template, 0x0C)
    head = bytearray(template[:payload])
    body = bytearray()
    for i, (name, name_hash, content) in enumerate(entries):
        body += bytes(-len(body) % ALIGN)
        offset = payload + len(body)
        name_at = struct.unpack_from("<I", head, index + 4 + 16 * i + 4)[0]
        struct.pack_into("<4I", head, index + 4 + 16 * i, name_hash, name_at, len(content), offset)
        body += content
    if compress:
        packed = lz10_literal(bytes(body)) if compress == "literal" else lz10_compress(bytes(body))
        stored = b"GFCP" + struct.pack("<4I", 1, 3, len(body), len(packed)) + packed
    else:
        stored = bytes(body)
    struct.pack_into("<I", head, 0x18, len(stored))
    result = bytes(head) + stored
    check = read(result)
    if [(n, c) for n, _, c in check] != [(n, c) for n, _, c in entries]:
        raise ValueError("GFAC 재독해 실패")
    return result
