"""BPK1 묶음(일러스트 교환 일기의 편지·편지지·레슨·상품 파일). 파일은 LZ11로 압축돼 있다.

머리 0x40: "BPK1", 항목 수, 판(7), 전체 크기, 자료 시작. 항목 0x14바이트: 위치, 크기, 검사값, 이름(8바이트).
검사값은 앱의 0x26BE50(일본판 v4176): 다항식 0x04C11DB7의 왼쪽 밀기 CRC-32, 시작값도 0x04C11DB7, 마지막 뒤집기 없음.
같은 이름의 항목이 여럿 있을 수 있다(SHEET1·THUMB2가 쪽마다 하나씩).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from .lz import compress, decompress

MAGIC = b"BPK1"
_POLY = 0x04C11DB7
_TABLE = []
for _i in range(256):
    _c = _i << 24
    for _ in range(8):
        _c = ((_c << 1) ^ _POLY) & 0xFFFFFFFF if _c & 0x80000000 else (_c << 1) & 0xFFFFFFFF
    _TABLE.append(_c)


def checksum(data: bytes) -> int:
    crc = _POLY
    for byte in data:
        crc = (_TABLE[byte ^ (crc >> 24)] ^ (crc << 8)) & 0xFFFFFFFF
    return crc


@dataclass
class Block:
    name: str
    data: bytes


def read_bpk(raw: bytes) -> tuple[list[Block], bytes]:
    """(항목들, 머리 0x40바이트). raw는 압축된 파일 그대로여도 되고 푼 것이어도 된다."""
    data = raw if raw[:4] == MAGIC else decompress(raw)
    if data[:4] != MAGIC:
        raise ValueError("BPK1이 아니다")
    count, _version, total, _start = struct.unpack_from("<4I", data, 4)
    if total != len(data):
        raise ValueError(f"BPK1 크기가 다르다: {total} != {len(data)}")
    blocks = []
    for i in range(count):
        offset, size, crc = struct.unpack_from("<3I", data, 0x40 + i * 0x14)
        name = data[0x4C + i * 0x14:0x54 + i * 0x14].rstrip(b"\0").decode("ascii")
        body = data[offset:offset + size]
        if checksum(body) != crc:
            raise ValueError(f"BPK1 항목 {name}의 CRC가 다르다")
        blocks.append(Block(name, body))
    return blocks, data[:0x40]


def build_bpk(blocks: list[Block], head: bytes, pack: bool = True) -> bytes:
    """항목들로 BPK1을 다시 만든다(항목 자료는 4바이트 경계). pack이면 LZ11로 압축한다."""
    table = bytearray()
    body = bytearray()
    start = 0x40 + 0x14 * len(blocks)
    start += -start % 4
    start = max(start, struct.unpack_from("<I", head, 0x10)[0])     # 원본이 항목 자리를 더 잡아 둔 파일이 있다(.itm)
    for block in blocks:
        body += bytes(-len(body) % 4)
        table += struct.pack("<3I8s", start + len(body), len(block.data), checksum(block.data), block.name.encode("ascii"))
        body += block.data
    out = bytearray(head[:0x40])
    struct.pack_into("<4I", out, 4, len(blocks), struct.unpack_from("<I", head, 8)[0], 0, start)
    out += table
    out += bytes(start - len(out)) + body
    struct.pack_into("<I", out, 0xC, len(out))
    return compress(bytes(out)) if pack else bytes(out)
