"""CGFX(.bcres) 이미지 텍스처(TXOB) 찾기와 같은 규격 텍스처 데이터 교체."""
from __future__ import annotations

import re
import struct

PICA = {0: "RGBA8", 1: "RGB8", 2: "RGBA5551", 3: "RGB565", 4: "RGBA4", 5: "LA8", 6: "HILO8", 7: "L8",
        8: "A8", 9: "LA4", 10: "L4", 11: "A4", 12: "ETC1", 13: "ETC1A4"}
_IMAGE_TXOB = re.compile(re.escape(b"\x11\x00\x00\x20TXOB"))


def textures(data: bytes) -> dict[str, tuple[int, int, str, int, int]]:
    """이름 → (너비, 높이, 형식, 데이터 위치, 데이터 크기). 이미지 텍스처만 다룬다."""
    out = {}
    for m in _IMAGE_TXOB.finditer(data):
        o = m.start()
        name_at = struct.unpack_from("<i", data, o + 0x0C)[0] + o + 0x0C
        name = data[name_at:data.index(0, name_at)].decode("ascii")
        height, width = struct.unpack_from("<II", data, o + 0x18)
        fmt = PICA[struct.unpack_from("<I", data, o + 0x34)[0]]
        image = struct.unpack_from("<i", data, o + 0x38)[0] + o + 0x38
        size = struct.unpack_from("<I", data, image + 8)[0]
        offset = struct.unpack_from("<i", data, image + 0x0C)[0] + image + 0x0C
        if offset + size > len(data):
            raise ValueError(f"텍스처 범위 오류: {name}")
        out[name] = (width, height, fmt, offset, size)
    return out


def replace_textures(target: bytes, source: bytes) -> tuple[bytes, list[str]]:
    """source의 텍스처 가운데 target에 같은 이름·크기·형식으로 있는 것을 target에 덮어쓴다."""
    want, have = textures(target), textures(source)
    out = bytearray(target)
    changed = []
    for name, (w, h, fmt, offset, size) in want.items():
        if name not in have:
            continue
        sw, sh, sfmt, soffset, ssize = have[name]
        if (sw, sh, sfmt, ssize) != (w, h, fmt, size):
            continue
        pixels = source[soffset:soffset + ssize]
        if out[offset:offset + size] != pixels:
            out[offset:offset + size] = pixels
            changed.append(name)
    return bytes(out), changed
