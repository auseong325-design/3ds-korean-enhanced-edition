"""AngelCode BMFont 이진 형식(버전 3) 읽기·쓰기와 Mobiclip ｢Reed｣ 엔진의 텍스처(.3dst).

- .fnt: `BMF\\x03` 뒤에 구획(종류 1바이트 + 길이 4바이트) 1 info, 2 common, 3 pages(이름들), 4 chars(20바이트씩), 5 kerning(10바이트씩).
- .3dst: 0x80바이트 머리(`texture` + 0x10에 너비·높이·형식 u16) + 3DS GPU 타일 텍스처. 형식 0은 RGBA8, 위아래를 뒤집지 않는다
  (애니메이션 채널의 nintendo_14_0.3dst가 같은 이름의 PNG와 화소가 같다 — 확인함).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from PIL import Image

from .ctrtex import decode, encode

CHAR = struct.Struct("<IHHHHhhhBB")
KERN = struct.Struct("<IIh")


@dataclass
class Glyph:
    id: int
    x: int
    y: int
    width: int
    height: int
    xoffset: int
    yoffset: int
    xadvance: int
    page: int = 0
    chnl: int = 15


@dataclass
class BMFont:
    info: bytes                     # 구획 1 그대로(글꼴 이름·크기 등)
    common: bytearray               # 구획 2(줄 높이, 기준선, 텍스처 너비·높이, 쪽 수 …)
    pages: list[str]
    chars: dict[int, Glyph] = field(default_factory=dict)
    kerning: bytes = b""

    line_height = property(lambda self: struct.unpack_from("<H", self.common, 0)[0])
    base = property(lambda self: struct.unpack_from("<H", self.common, 2)[0])

    @property
    def scale(self) -> tuple[int, int]:
        return struct.unpack_from("<HH", self.common, 4)

    @scale.setter
    def scale(self, value: tuple[int, int]) -> None:
        struct.pack_into("<HH", self.common, 4, *value)

    @property
    def size(self) -> int:
        return abs(struct.unpack_from("<h", self.info, 0)[0])

    @property
    def face(self) -> str:
        return self.info[14:].split(b"\0")[0].decode("utf-8")


def parse(data: bytes) -> BMFont:
    if data[:4] != b"BMF\x03":
        raise ValueError("BMFont 이진 형식(버전 3)이 아니다")
    pos = 4
    blocks: dict[int, bytes] = {}
    while pos < len(data):
        kind, length = struct.unpack_from("<BI", data, pos)
        blocks[kind] = data[pos + 5:pos + 5 + length]
        pos += 5 + length
    pages = [p.decode("utf-8") for p in blocks[3].split(b"\0") if p]
    font = BMFont(blocks[1], bytearray(blocks[2]), pages, kerning=blocks.get(5, b""))
    raw = blocks[4]
    for i in range(0, len(raw), CHAR.size):
        g = Glyph(*CHAR.unpack_from(raw, i))
        font.chars[g.id] = g
    return font


def write(font: BMFont) -> bytes:
    def block(kind: int, body: bytes) -> bytes:
        return struct.pack("<BI", kind, len(body)) + body

    chars = b"".join(CHAR.pack(g.id, g.x, g.y, g.width, g.height, g.xoffset, g.yoffset, g.xadvance, g.page, g.chnl)
                     for g in sorted(font.chars.values(), key=lambda g: g.id))
    pages = b"".join(p.encode("utf-8") + b"\0" for p in font.pages)
    out = b"BMF\x03" + block(1, font.info) + block(2, bytes(font.common)) + block(3, pages) + block(4, chars)
    if font.kerning:
        out += block(5, font.kerning)
    return out


# .3dst ------------------------------------------------------------------------------------------------------------
TEX_FORMATS = {0: "RGBA8"}


def read_tex(data: bytes) -> Image.Image:
    if data[:8] != b"texture\0":
        raise ValueError(".3dst 머리가 아니다")
    width, height, fmt = struct.unpack_from("<HHH", data, 0x10)
    if fmt not in TEX_FORMATS:
        raise ValueError(f"모르는 .3dst 형식 {fmt}")
    return decode(data[0x80:], width, height, TEX_FORMATS[fmt])


def write_tex(image: Image.Image, header_from: bytes) -> bytes:
    """원래 .3dst 머리를 본떠(너비·높이만 바꿔) RGBA8로 쓴다."""
    head = bytearray(header_from[:0x80])
    if struct.unpack_from("<H", head, 0x14)[0] != 0:
        raise ValueError("RGBA8(형식 0) 텍스처만 쓴다")
    struct.pack_into("<HH", head, 0x10, *image.size)
    return bytes(head) + encode(image.convert("RGBA"), "RGBA8")
