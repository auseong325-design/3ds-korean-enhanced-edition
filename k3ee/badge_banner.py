"""배지 뽑기 센터 HOME 메뉴 배너의 한국어 로고. docs/SHOP.md ｢HOME 배너｣

미국판 배너(CBMD)는 공통 모델(받침대·토끼·배지)과 지역 칸 13개(유럽 8·일본 1·미국 4)로 되어 있고, 간판 로고는 지역 칸에만 있다
(로고 `EUR_COMMON1` 512×128 ETC1A4, 광택 지도 `EUR_COMMON2` 128×64 A4, 빛줄기 `COMMON1` 64×16 A4). 한국 칸(0x44)이 없어서
한국어 본체의 HOME 메뉴에서는 공통 모델만 보이고 로고가 빠진다. 여기서는 미국 영어 칸 모델을 본떠 로고·광택 지도만
한국어 간판(k3ee/badge_title.py, 게임 안 타이틀과 같은 그림)으로 바꾼 한국 칸을 더한다. 공통·다른 칸·소리는 그대로다.

배너의 영어 로고는 게임 안 간판(331×86)과 같은 그림을 약 1.46배로 키운 것(484×124)이다. 한국어 간판(298×91)은 같은 자리
(가운데 x 255, 위 끝 y 4)에 높이 124가 되도록 같은 비율로 키워 놓는다(가로·세로 같은 배율, 약 1.36배).
"""
from __future__ import annotations

import struct

from PIL import Image

from .cgfx import textures
from .ctrtex import decode, encode
from .lz import compress
from .swapdoodle_banner import CBMD_REGIONS, CWAV_OFFSET, KOREA_SLOT, USA_EN_SLOT, _model, read_cbmd

LOGO, GLOSS = "EUR_COMMON1", "EUR_COMMON2"
LOGO_SIZE, GLOSS_SIZE = (512, 128), (128, 64)
USA_MODEL, KOR_MODEL = b"USA_EN\0", b"KOR_KR\0"        # 지역 칸 모델 이름(길이가 같다)


def english_textures(banner: bytes) -> tuple[Image.Image, Image.Image]:
    """미국 영어 칸의 (로고 RGBA 512×128, 광택 지도 L 128×64). 위가 위인 그림."""
    offsets, cwav = read_cbmd(banner)
    model = _model(banner, offsets, cwav, USA_EN_SLOT)
    tex = textures(model)
    out = []
    for name in (LOGO, GLOSS):
        w, h, fmt, at, size = tex[name]
        out.append(decode(model[at:at + size], w, h, fmt).transpose(Image.FLIP_TOP_BOTTOM).convert("RGBA"))
    return out[0], out[1].getchannel("A")


def placement(english_logo: Image.Image, title: Image.Image) -> tuple[float, tuple[int, int, int, int], tuple[int, int, int, int]]:
    """(배율, 한국어 간판에서 잘라 낼 칸, 배너 텍스처에서 놓을 칸). 영어 로고의 칸 안에 같은 비율로 가장 크게, 가운데·위 끝 맞춤."""
    ex0, ey0, ex1, ey1 = english_logo.getchannel("A").point(lambda v: 255 if v >= 24 else 0).getbbox()
    source = title.getchannel("A").point(lambda v: 255 if v >= 24 else 0).getbbox()
    width, height = source[2] - source[0], source[3] - source[1]
    scale = min((ex1 - ex0) / width, (ey1 - ey0) / height)
    w, h = round(width * scale), round(height * scale)
    left = round((ex0 + ex1) / 2 - w / 2)
    return scale, source, (left, ey0, left + w, ey0 + h)


def korean_textures(banner: bytes, title: Image.Image, gloss: Image.Image) -> tuple[Image.Image, Image.Image]:
    """게임 안 한국어 간판(색 512×128 RGBA, 광택 지도 512×128 알파)을 배너 크기로 옮긴 (로고, 광택 지도 L 128×64)."""
    english_logo, _english_gloss = english_textures(banner)
    _scale, source, target = placement(english_logo, title)
    size = (target[2] - target[0], target[3] - target[1])
    logo = Image.new("RGBA", LOGO_SIZE, (0, 0, 0, 0))
    piece = title.crop(source).resize(size, Image.LANCZOS)
    piece.putalpha(piece.getchannel("A").point(lambda v: 0 if v < 24 else v))
    logo.paste(piece, target[:2])
    full = Image.new("L", LOGO_SIZE, 0)
    full.paste(gloss.getchannel("A").crop(source).resize(size, Image.LANCZOS), target[:2])
    return logo, full.resize(GLOSS_SIZE, Image.BOX)


def add_korean_banner(banner: bytes, title: Image.Image, gloss: Image.Image) -> bytes:
    """미국 영어 칸 모델을 본떠 로고·광택 지도만 한국어로 바꾼 한국 칸(0x44)을 CWAV 앞에 더한다."""
    offsets, cwav = read_cbmd(banner)
    if offsets[KOREA_SLOT]:
        raise ValueError("이미 한국 칸이 있다")
    model = bytearray(_model(banner, offsets, cwav, USA_EN_SLOT))
    # HOME 메뉴는 지역 칸에서 지역·언어 이름의 모델을 찾아 그린다(한국판 HOME code.bin 0x3061A8의 표: JPN_JP, USA_EN, …, KOR_KR).
    # 이 배너는 로고의 판(메시)이 지역 칸 모델에 있으므로 이름이 USA_EN인 채로는 한국 칸에 있어도 그려지지 않는다.
    if model.count(USA_MODEL) < 1:
        raise ValueError("미국 영어 칸에 USA_EN 모델 이름이 없다")
    model = bytearray(bytes(model).replace(USA_MODEL, KOR_MODEL))
    logo, shine = korean_textures(banner, title, gloss)
    alpha = Image.new("RGBA", GLOSS_SIZE, (255, 255, 255, 0))
    alpha.putalpha(shine)
    tex = textures(bytes(model))
    for name, image in ((LOGO, logo), (GLOSS, alpha)):
        w, h, fmt, at, size = tex[name]
        if image.size != (w, h):
            raise ValueError(f"{name} 크기가 다르다")
        raw = encode(image.transpose(Image.FLIP_TOP_BOTTOM), fmt)
        if len(raw) != size:
            raise ValueError(f"{name} 바이트 수가 다르다")
        model[at:at + size] = raw
    packed = compress(bytes(model))
    out = bytearray(banner[:cwav])
    out += bytes(-len(out) % 4)
    korea = len(out)
    out += packed
    out += bytes(-len(out) % 0x20)
    new_cwav = len(out)
    out += banner[cwav:]
    struct.pack_into("<I", out, CBMD_REGIONS + 4 * KOREA_SLOT, korea)
    struct.pack_into("<I", out, CWAV_OFFSET, new_cwav)
    read_cbmd(bytes(out))
    return bytes(out)


def korean_banner(banner: bytes, title_model_szs: bytes) -> bytes:
    """본편 배너 + 영문판 타이틀 모델(TitleSt.bch.szs, 간판의 꼬리표 화소를 얻는 원본) → 한국 칸을 더한 배너."""
    from . import bch, sarc
    from .badge_title import title_gloss, title_logo

    raw = sarc.yaz0_decompress(title_model_szs)
    original = bch.decode(raw, bch.find(raw, 512, 128, "RGBA4", 0x1C300)).convert("RGBA")
    return add_korean_banner(banner, title_logo(original), title_gloss(original))
