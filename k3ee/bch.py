"""BCH(3DS 모델 묶음)의 텍스처 읽기·쓰기.

머리: +0x08부터 본문·문자열·GPU 명령·데이터·확장 데이터·재배치 표의 위치(u32 6개), +0x20부터 그 길이.
텍스처는 GPU 명령 구역에 PICA 레지스터 쓰기로 적혀 있다: 0x82 = 크기(너비<<16 | 높이), 0x85 = 데이터 위치,
0x8E = 형식. 위치는 데이터 구역 또는 확장 데이터 구역 기준이다(어느 쪽인지는 재배치 표에 있고, 여기서는 호출자가 고른다).
그림은 위에서 아래로 저장된다(BFLIM·BCLIM과 반대). 배지 뽑기 센터 자료로 확인(2026-11-28).
"""
from __future__ import annotations

import struct

from PIL import Image

from k3ee import ctrtex

PICA_FORMATS = {0: "RGBA8", 1: "RGB8", 2: "RGBA5551", 3: "RGB565", 4: "RGBA4", 5: "LA8", 6: "HILO8", 7: "L8",
                8: "A8", 9: "LA4", 10: "L4", 11: "A4", 12: "ETC1", 13: "ETC1A4"}


def sections(data: bytes) -> dict:
    if data[:4] != b"BCH\0":
        raise ValueError("BCH가 아님")
    names = ("main", "strings", "gpu", "data", "ext", "reloc")
    offsets = struct.unpack_from("<6I", data, 8)
    lengths = struct.unpack_from("<6I", data, 0x20)
    return {n: (o, l) for n, o, l in zip(names, offsets, lengths)}


def textures(data: bytes) -> list[dict]:
    """GPU 명령에 적힌 텍스처(크기·형식·위치가 같은 것은 한 번만)."""
    gpu, length = sections(data)["gpu"]
    found, seen, cur = [], set(), {}
    for off in range(gpu, gpu + length - 4, 4):
        param, head = struct.unpack_from("<II", data, off)
        if (head >> 16) & 0xF != 0xF or head >> 20:
            continue
        reg = head & 0xFFFF
        if reg == 0x82:
            cur = {"dim": param}
        elif reg == 0x85 and cur:
            cur["addr"] = param
        elif reg == 0x8E and cur.get("dim") and param in PICA_FORMATS:
            key = (cur["dim"], cur.get("addr", 0), param)
            if key not in seen:
                seen.add(key)
                fmt = PICA_FORMATS[param]
                w, h = cur["dim"] >> 16, cur["dim"] & 0xFFFF
                found.append({"width": w, "height": h, "format": fmt, "addr": cur.get("addr", 0),
                              "size": w * h * ctrtex.BPP[fmt] // 8})
    return found


def find(data: bytes, width: int, height: int, fmt: str, addr: int) -> dict:
    for t in textures(data):
        if (t["width"], t["height"], t["format"], t["addr"]) == (width, height, fmt, addr):
            return t
    raise KeyError((width, height, fmt, addr))


def _range(data: bytes, tex: dict, section: str) -> tuple[int, int]:
    base, length = sections(data)[section]
    if tex["addr"] + tex["size"] > length:
        raise ValueError("텍스처가 구역을 넘는다")
    return base + tex["addr"], base + tex["addr"] + tex["size"]


def decode(data: bytes, tex: dict, section: str = "data") -> Image.Image:
    a, b = _range(data, tex, section)
    return ctrtex.decode(data[a:b], tex["width"], tex["height"], tex["format"]).transpose(Image.FLIP_TOP_BOTTOM)


def replace(data: bytes, tex: dict, img: Image.Image, section: str = "data", *, reference: bytes | None = None) -> bytes:
    """같은 크기·형식으로 그림만 바꾼다. ETC1 계열은 바뀐 4×4 블록만 다시 압축한다."""
    a, b = _range(data, tex, section)
    if img.size != (tex["width"], tex["height"]):
        raise ValueError("크기가 다름")
    ref_texels = None
    if reference is not None:
        ref_tex = find(reference, tex["width"], tex["height"], tex["format"], tex["addr"])
        start, end = _range(reference, ref_tex, section)
        ref_texels = reference[start:end]
    raw = ctrtex.encode(img.transpose(Image.FLIP_TOP_BOTTOM), tex["format"], original=data[a:b], reference=ref_texels)
    if len(raw) != b - a:
        raise ValueError("바이트 수가 다름")
    return data[:a] + raw + data[b:]
