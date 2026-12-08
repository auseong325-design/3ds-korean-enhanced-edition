"""BFLIM(3DS 레이아웃 텍스처) 읽기·쓰기.

그림 데이터가 앞에, 머리(FLIM 0x14 + imag 0x10 + 크기 4 = 0x28바이트)가 끝에 있다. 데이터는 2의 거듭제곱(최소 8)으로
채운 크기이고, 방향 값(swizzle)이 4·8이면 가로세로가 바뀌어 저장된다(배지 뽑기 센터 자료로 확인, 2026-11-28).
형식 번호는 k3ee.ctrtex.FORMATS와 같다. 쓸 때 형식을 바꿀 수 있다.
"""
from __future__ import annotations

import struct

from PIL import Image

from k3ee import ctrtex

FOOTER = 0x28


def _pad(n: int) -> int:
    return max(8, 1 << (n - 1).bit_length())


def info(data: bytes) -> dict:
    f = data[-FOOTER:]
    if f[:4] != b"FLIM" or f[0x14:0x18] != b"imag":
        raise ValueError("BFLIM이 아님")
    width, height, align, fmt, swizzle = struct.unpack_from("<HHHBB", f, 0x1C)
    size = struct.unpack_from("<I", f, 0x24)[0]
    return {"width": width, "height": height, "format": ctrtex.FORMATS[fmt], "swizzle": swizzle, "size": size}


def decode(data: bytes) -> Image.Image:
    """채운 크기 전체를 바로 선 방향으로 돌려준다. 실제 그림은 왼쪽 위 (width, height)다."""
    i = info(data)
    pw, ph = _pad(i["width"]), _pad(i["height"])
    if i["swizzle"] in (4, 8):
        img = ctrtex.decode(data[:i["size"]], ph, pw, i["format"])
        turn = Image.ROTATE_90 if i["swizzle"] == 4 else Image.TRANSPOSE
        return img.transpose(turn).transpose(Image.FLIP_LEFT_RIGHT)
    return ctrtex.decode(data[:i["size"]], pw, ph, i["format"])


def encode(data: bytes, canvas: Image.Image, fmt: str | None = None) -> bytes:
    """decode()가 준 것과 같은 크기의 그림으로 바꾼 BFLIM. fmt를 주면 그 형식으로 쓴다."""
    i = info(data)
    pw, ph = _pad(i["width"]), _pad(i["height"])
    if canvas.size != (pw, ph):
        raise ValueError(f"크기가 다름: {canvas.size} != {(pw, ph)}")
    fmt = fmt or i["format"]
    img = canvas.convert("RGBA")
    if i["swizzle"] in (4, 8):
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
        img = img.transpose(Image.ROTATE_270 if i["swizzle"] == 4 else Image.TRANSPOSE)
    original = data[:i["size"]] if fmt == i["format"] else None
    raw = ctrtex.encode(img, fmt, original=original)
    footer = bytearray(data[-FOOTER:])
    number = {v: k for k, v in ctrtex.FORMATS.items()}[fmt]
    struct.pack_into("<B", footer, 0x22, number)
    struct.pack_into("<I", footer, 0x24, len(raw))
    struct.pack_into("<I", footer, 0x0C, len(raw) + FOOTER)
    return raw + bytes(footer)
