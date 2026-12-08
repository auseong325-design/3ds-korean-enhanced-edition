"""일러스트 교환 일기 HOME 메뉴 배너의 한국어 로고. docs/SWAPDOODLE.md 12절

배너(CBMD)는 공통 모델 + 지역 모델로 되어 있다. CBMD 머리 0x08이 공통, 0x0C–0x3C가 유럽·일본·미국 13칸이고 그 뒤
0x40 중국·0x44 한국·0x48 대만 칸이 이어진다(한국판 어느새 교환 일기 배너가 0x44·0x48을 채운 것으로 확인). 지역 모델은
로고 텍스처(COMMON1, 256×128 ETC1A4)만 바꾼 작은 CGFX다. 일본판 일러스트 교환 일기에는 한국 칸이 없어 한국 본체에서는 공통
모델(일본어 로고)이 보인다. 여기서는 미국판 영어 지역 모델을 본떠 한국어 로고 텍스처를 넣은 한국 칸을 더한다(공통·다른 칸·소리 그대로).

로고는 일본어 로고에서 덩굴 밑줄·깃털(연두색)과 ™는 그대로 두고 회색 글자(흰 테두리 포함)만 지운 뒤 한국어 손글씨를 같은 색·테두리로 쓴다.
"""
from __future__ import annotations

import math
import struct

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .cgfx import textures
from .ctrtex import decode, encode
from .lz import compress, decompress

LOGO = "COMMON1"
CBMD_REGIONS = 0x08            # 공통 + 지역 16칸(u32)
KOREA_SLOT = 15                # 0x08 + 15×4 = 0x44
USA_EN_SLOT = 10
CWAV_OFFSET = 0x84
INK = (114, 114, 114)
SCALE = 4

TM_BOX = (186, 102, 202, 112)    # ™ 자리(지우지 않는다)


def read_cbmd(data: bytes) -> tuple[list[int], int]:
    if data[:4] != b"CBMD":
        raise ValueError("CBMD가 아니다")
    offsets = list(struct.unpack_from("<17I", data, CBMD_REGIONS))
    cwav = struct.unpack_from("<I", data, CWAV_OFFSET)[0]
    if data[cwav:cwav + 4] != b"CWAV":
        raise ValueError("CBMD의 CWAV 위치가 맞지 않는다")
    return offsets, cwav


def _model(data: bytes, offsets: list[int], cwav: int, slot: int) -> bytes:
    start = offsets[slot]
    end = min([o for o in offsets if o > start] + [cwav])
    return decompress(data[start:end])


def logo_texture(data: bytes, slot: int = 0) -> Image.Image:
    offsets, cwav = read_cbmd(data)
    cg = _model(data, offsets, cwav, slot)
    w, h, fmt, at, size = textures(cg)[LOGO]
    return decode(cg[at:at + size], w, h, fmt).transpose(Image.FLIP_TOP_BOTTOM).convert("RGBA")


def _strip_text(logo: Image.Image) -> Image.Image:
    """회색 글자와 그 흰 테두리를 지운다(연두색 덩굴·깃털과 ™는 남긴다)."""
    w, h = logo.size
    px = logo.load()
    gray = Image.new("L", (w, h), 0)
    gp = gray.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a > 40 and max(r, g, b) - min(r, g, b) < 18 and max(r, g, b) < 200:
                gp[x, y] = 255
    near = gray.filter(ImageFilter.MaxFilter(7))
    out = logo.copy()
    op = out.load()
    np_ = near.load()
    for y in range(h):
        for x in range(w):
            if TM_BOX[0] <= x < TM_BOX[2] and TM_BOX[1] <= y < TM_BOX[3]:
                continue
            r, g, b, a = px[x, y]
            green = g > r + 12 and g > b + 12
            if np_[x, y] and not green:
                op[x, y] = (255, 255, 255, 0)
    return out


def add_korean_model(data: bytes, logo: Image.Image) -> bytes:
    """미국판 영어 지역 모델을 본떠 로고 텍스처만 바꾼 한국 칸(0x44)을 CWAV 앞에 더한다. 다른 칸·소리는 그대로."""
    offsets, cwav = read_cbmd(data)
    if offsets[KOREA_SLOT]:
        raise ValueError("이미 한국 칸이 있다")
    model = bytearray(_model(data, offsets, cwav, USA_EN_SLOT))
    w, h, fmt, at, size = textures(bytes(model))[LOGO]
    raw = encode(logo.transpose(Image.FLIP_TOP_BOTTOM), fmt)
    if len(raw) != size:
        raise ValueError("로고 텍스처 크기가 다르다")
    model[at:at + size] = raw
    packed = compress(bytes(model))
    out = bytearray(data[:cwav])
    out += bytes(-len(out) % 4)
    korea = len(out)
    out += packed
    out += bytes(-len(out) % 0x20)
    new_cwav = len(out)
    out += data[cwav:]
    struct.pack_into("<I", out, CBMD_REGIONS + 4 * KOREA_SLOT, korea)
    struct.pack_into("<I", out, CWAV_OFFSET, new_cwav)
    read_cbmd(bytes(out))
    return bytes(out)


# ── 손글씨 획 로고(둥근 펜) ───────────────────────────────────────────
# 일본판·미국판 로고 글꼴은 굵기가 고른 둥근 펜 손글씨다. 글꼴(Noto)로 쓴 시안은 그 몽글한 손글씨 느낌이 안 나서(소유자 의견,
# 2026-11-29) 안내 편지 손글씨와 같은 자모 획(k3ee/handwriting.py)을 둥근 펜으로 굵게 긋는다. 배치는 일본어 로고의
# ｢イラスト｣(x 60–188, y 24–60)·｢交換日記｣(y 73–102) 자리. 소유자가 고른 것은 첫 줄이 살짝 출렁이는 wave(일본판과 같은 결).

HAND_LINES = {
    "wave": [("일러스트", (60, 24, 188, 59), [2.5, -1.5, 1.5, -1.0], [4, -3, 2, -3]),
             ("교환 일기", (58, 73, 186, 102), [0.6, -0.4, 0, 0.5, -0.5], [1, -1, 0, 1, -1])],
    "flat": [("일러스트", (60, 24, 188, 59), None, None),
             ("교환 일기", (58, 73, 186, 102), None, None)],
}


# 굵은 펜에서 글자가 헷갈리는 것만 따로 짠다. ｢교｣: 기본 자모로는 ㄱ 세로획 끝(0.49)과 ㅛ 오른쪽 획(0.56–)이 붙어
# 한 획처럼 보여 ｢고｣로 읽혔다(소유자 지적, 2026-11-29). ㄱ을 짧게, ㅛ 두 획을 ㄱ 아래로 벌려 놓는다.
GLYPH_FIX = {
    "교": [[(0.14, 0.05), (0.80, 0.05), (0.78, 0.36)],
           [(0.30, 0.56), (0.31, 0.83)], [(0.64, 0.56), (0.63, 0.83)],
           [(0.0, 0.85), (1.0, 0.85)]],
}


def _shape(ch: str):
    from .handwriting import glyph

    shape, rel = glyph(ch, "plain")              # 소유자가 고른 배너(2026-11-29)는 처음 꼴로 그렸다
    return GLYPH_FIX.get(ch, shape), rel


def _hand_line_mask(text: str, box, dy, rot, pen: float, seed: int) -> Image.Image:
    import random

    from .handwriting import GAP, _dense, _round_corners

    rng = random.Random(seed)
    x0, y0, x1, y1 = box
    height = (y1 - y0) * 0.86
    cell = height * 1.0
    total = sum(_shape(ch)[1] for ch in text) * cell + cell * GAP * (len(text) - 1)
    squeeze = min(1.0, (x1 - x0 - pen) / total)
    cell *= squeeze
    total *= squeeze
    mask = Image.new("L", (256 * SCALE, 128 * SCALE), 0)
    draw = ImageDraw.Draw(mask)
    width = pen * SCALE
    cursor = x0 + (x1 - x0 - total) / 2
    k = 0
    for ch in text:
        shape, rel = _shape(ch)
        w = cell * rel
        if not shape:
            cursor += w + cell * GAP
            continue
        off = dy[k] if dy else 0.0
        angle = math.radians(rot[k] if rot else 0.0)
        cx, cy = cursor + w / 2, (y0 + y1) / 2 + off
        for stroke in shape:
            pts = []
            for px, py in stroke:
                gx, gy = (px - rel / 2) * cell, (py - 0.5) * height
                gx += rng.uniform(-0.25, 0.25)
                gy += rng.uniform(-0.25, 0.25)
                rx = gx * math.cos(angle) + gy * math.sin(angle)
                ry = -gx * math.sin(angle) + gy * math.cos(angle)
                pts.append(((cx + rx) * SCALE, (cy + ry) * SCALE))
            pts = _dense(_round_corners(pts, min(w, height) * 0.22 * SCALE), SCALE * 0.5)
            if len(pts) > 1:
                draw.line(pts, fill=255, width=round(width), joint="curve")
            for px, py in (pts[0], pts[-1]):
                draw.ellipse((px - width / 2, py - width / 2, px + width / 2, py + width / 2), fill=255)
        cursor += w + cell * GAP
        k += 1
    return mask


def korean_logo(original: Image.Image, style: str = "wave", pen: float = 3.4, seed: int = 7) -> Image.Image:
    """일본어 로고(RGBA)에서 회색 글자만 한국어 손글씨로 바꾼 로고."""
    base = _strip_text(original)
    w, h = base.size
    fill = Image.new("L", (w * SCALE, h * SCALE), 0)
    for i, (text, box, dy, rot) in enumerate(HAND_LINES[style]):
        fill = ImageChops.lighter(fill, _hand_line_mask(text, box, dy, rot, pen, seed + i))
    outline = fill.filter(ImageFilter.MaxFilter(2 * SCALE + 1))
    big = Image.new("RGBA", fill.size, (255, 255, 255, 0))
    big.paste(Image.new("RGBA", fill.size, (255, 255, 255, 255)), (0, 0), outline)
    big.paste(Image.new("RGBA", fill.size, (*INK, 255)), (0, 0), fill)
    out = base.copy()
    out.alpha_composite(big.resize((w, h), Image.LANCZOS))
    return out
