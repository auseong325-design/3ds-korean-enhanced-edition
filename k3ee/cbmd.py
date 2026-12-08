"""HOME 메뉴 배너(CBMD)에 한국 칸(0x44)을 더하는 공용 도구.

CBMD 머리 0x08이 공통 모델, 0x0C–0x3C가 유럽·일본·미국 13칸, 0x40 중국·0x44 한국·0x48 대만, 0x84가 소리(CWAV) 위치다
(k3ee/swapdoodle_banner.py, 정발 한국판 어느새 교환 일기 배너로 확인). 한국 칸이 비어 있으면 한국 본체는 공통 모델을 쓴다.
여기서는 본뜰 모델(지역 칸 또는 공통 모델)을 복사해 텍스처만 바꾼 것을 한국 칸으로 CWAV 앞에 넣는다. 공통·다른 칸·소리는 그대로다.
텍스처는 위아래가 뒤집혀 저장된다.
"""
from __future__ import annotations

import struct

from PIL import Image

from .cgfx import textures
from .ctrtex import decode, encode
from .lz import compress
from .swapdoodle_banner import CBMD_REGIONS, CWAV_OFFSET, KOREA_SLOT, _model, read_cbmd

COMMON = 0
JPN_SLOT = 9                   # 0x08 + 9×4 = 0x2C(일본-일본어)


def model(banner: bytes, slot: int) -> bytes:
    offsets, cwav = read_cbmd(banner)
    if not offsets[slot]:
        raise ValueError(f"배너 칸 {slot}이 비어 있다")
    return _model(banner, offsets, cwav, slot)


def texture(cgfx: bytes, name: str) -> Image.Image:
    w, h, fmt, at, size = textures(cgfx)[name]
    return decode(cgfx[at:at + size], w, h, fmt).transpose(Image.FLIP_TOP_BOTTOM).convert("RGBA")


def with_texture(cgfx: bytes, name: str, image: Image.Image) -> bytes:
    w, h, fmt, at, size = textures(cgfx)[name]
    if image.size != (w, h):
        raise ValueError(f"{name} 크기가 다르다: {image.size} / {(w, h)}")
    raw = encode(image.convert("RGBA").transpose(Image.FLIP_TOP_BOTTOM), fmt)
    if len(raw) != size:
        raise ValueError(f"{name} 바이트 수가 다르다")
    out = bytearray(cgfx)
    out[at:at + size] = raw
    return bytes(out)


def add_korean_slot(banner: bytes, cgfx: bytes) -> bytes:
    """cgfx(풀린 CGFX)를 한국 칸으로 넣은 배너. 머리에서 바뀌는 것은 한국 칸 위치와 CWAV 위치뿐이다."""
    offsets, cwav = read_cbmd(banner)
    if offsets[KOREA_SLOT]:
        raise ValueError("이미 한국 칸이 있다")
    out = bytearray(banner[:cwav])
    out += bytes(-len(out) % 4)
    korea = len(out)
    out += compress(cgfx)
    out += bytes(-len(out) % 0x20)
    new_cwav = len(out)
    out += banner[cwav:]
    struct.pack_into("<I", out, CBMD_REGIONS + 4 * KOREA_SLOT, korea)
    struct.pack_into("<I", out, CWAV_OFFSET, new_cwav)
    read_cbmd(bytes(out))
    return bytes(out)
