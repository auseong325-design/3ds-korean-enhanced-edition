"""Flipnote Studio 3D 타이틀 로고의 한글판 ｢플립노트 스튜디오｣ (docs/FLIPNOTE.md 9절).

원본(직접 분석): `TexturePack/US/USTexturePack.blz`(LZ11 darc)의 `TitleLogo1USEU`(256×128)와 `TitleLogo2USEU`(128×128)가 나란히 놓여
384×128 글자판이 된다(A4 = 알파만, 색은 앱이 흰색으로 칠한다. 위 화면에 1:1). 왼쪽 판에 ｢Flipnote / Studio｣, 오른쪽 판에 ｢e｣의 끝·™과 ｢3D｣.
｢3D｣와 그 그림자(`TitleLogo2ShaUSEU`), 공책 그림(`TitleLogo3*`)은 그대로 두고 글자만 한글로 다시 그린다.

원본 글자는 굵고 모서리가 둥근 획을 종이에서 오려 낸 듯한 꼴이고, 글자마다 크게 기울고 오르내린다. 한글판은 같은 획(굵은 세로획, 그보다 가는
가로획, 둥근 바깥 모서리)으로 글자를 직접 설계하고, 줄은 곧게 두되 둘째 줄을 원본처럼 오른쪽으로 들여 ｢3D｣ 옆에 붙인다. 글자는 아주 조금만 기울이고
오르내리게 해(BOUNCE) 플립노트의 손맛은 남기고 원본처럼 꼬불거리지는 않게 한다(소유자 지시, 2026-12-01).

획: ("bar", x0, y0, x1, y1) 둥근 모서리 네모, ("leg", x0, y0, x1, y1, 굵기) 끝을 반듯하게 자른 비스듬한 획, ("ring", cx, cy, rx, ry, 굵기) 고리,
("cap", cx, 위, 폭) ㅅ의 꼭대기 조각.
좌표는 글자 칸의 왼쪽 위가 (0, 0)인 화소.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFilter

SS = 8                      # 그릴 때의 배율(줄여서 부드러운 가장자리를 얻는다)
RADIUS = 2.8                # 획의 바깥 모서리 둥글기(화소)
# 글자마다의 오르내림(화소)과 기울기(도): 원본의 튀는 느낌을 조금만. 기본은 오르내림만 쓰고 글자는 세워 둔다(TILT = 0)
HOPS = (1.5, -1.5, 1.5, -1.5, 1.5, -1.5, 1.5, -1.5)
TILTS = (-3.0, 2.5, -2.0, 3.0, 2.5, -3.0, 2.0, -2.5)
TILT = 0.0                  # 기울기 배율. 소유자 확정(2026-12-01): 글자를 세워 둔다(0.8이면 ±2.4°로 기운다)


@dataclass(frozen=True)
class Line:
    text: str
    x: float                # 왼쪽(384×128 글자판 좌표)
    y: float                # 위
    w: float                # 글자 칸의 폭
    h: float                # 글자 칸의 높이
    v: float                # 세로획 굵기
    b: float                # 가로획 굵기(획이 적은 글자)
    d: float                # 가로획 굵기(획이 많은 글자)
    gap: float = 3.0        # 글자 사이


# 글자판은 화면보다 6화소 위에서 시작한다(원본 글자의 위 끝이 판의 y 12 = 화면 6). 글자는 판의 y 12~117 안에 둔다
LINES = (Line("플립노트", 20.0, 14.5, 47.0, 45.0, 12.0, 7.0, 5.6), Line("스튜디오", 56.0, 69.5, 47.0, 45.0, 12.0, 7.0, 5.6))


def _rows(top: float, bottom: float, bars: int, thick: float) -> list[tuple[float, float]]:
    """top~bottom에 굵기 thick의 가로획 bars개를 같은 틈으로 놓은 (위, 아래)들."""
    gap = ((bottom - top) - bars * thick) / max(1, bars - 1)
    return [(top + i * (thick + gap), top + i * (thick + gap) + thick) for i in range(bars)]


def _rieul(x0, y0, x1, y1, thick, side):
    """ㄹ: 가로획 셋과 그 사이를 잇는 짧은 세로획 둘(오른쪽 위, 왼쪽 아래)."""
    (a0, a1), (b0, b1), (c0, c1) = _rows(y0, y1, 3, thick)
    return [("bar", x0, a0, x1, a1), ("bar", x0, b0, x1, b1), ("bar", x0, c0, x1, c1), ("bar", x1 - side, a0, x1, b1), ("bar", x0, b0, x0 + side, c1)]


def _tieut(x0, y0, x1, y1, thick, side, tuck=2.0):
    """ㅌ: 가로획 셋(가운데는 조금 짧게)과 왼쪽 세로획."""
    (a0, a1), (b0, b1), (c0, c1) = _rows(y0, y1, 3, thick)
    return [("bar", x0, a0, x1, a1), ("bar", x0, b0, x1 - tuck, b1), ("bar", x0, c0, x1, c1), ("bar", x0, y0, x0 + side, y1)]


def glyph(ch: str, line: Line) -> list[tuple]:
    """글자의 획들(칸 좌표). 칸의 위·아래 끝을 모든 글자가 같이 쓴다(높이가 다른 글자가 튀지 않게)."""
    w, h, v, b, d = line.w, line.h, line.v, line.b, line.d
    m = w * 0.09                             # 자음의 좌우 여백(모음 가로획은 칸을 다 쓴다)
    if ch == "플":                           # 가로획 여섯을 같은 틈으로 쌓는다: ㅍ(위 둘) · ㅡ · ㄹ(아래 셋)
        s = v * 0.76
        rows = _rows(0, h, 6, d)
        return [("bar", m, rows[0][0], w - m, rows[0][1]), ("bar", m, rows[1][0], w - m, rows[1][1]),
                ("bar", w * 0.28 - s / 2, 0, w * 0.28 + s / 2, rows[1][1]), ("bar", w * 0.72 - s / 2, 0, w * 0.72 + s / 2, rows[1][1]),
                ("bar", 0, rows[2][0], w, rows[2][1]),
                *_rieul(m * 0.6, rows[3][0], w - m * 0.6, h, d, s)]
    if ch == "립":
        s = v * 0.76
        split, stem = h * 0.56, w - v
        thin = d * 0.9
        return [*_rieul(0, 0, stem - w * 0.09, split, d, s), ("bar", stem, 0, w, split + h * 0.03),
                ("bar", m, split + h * 0.09, m + s, h), ("bar", w - s, split + h * 0.09, w, h),
                ("bar", m, h - 2 * thin - h * 0.065, w, h - thin - h * 0.065), ("bar", m, h - thin, w, h)]
    if ch == "노":
        return [("bar", m, 0, m + v, h * 0.5), ("bar", m, h * 0.5 - b, w - m, h * 0.5),
                ("bar", (w - v) / 2, h * 0.56, (w + v) / 2, h - b * 0.5), ("bar", 0, h - b, w, h)]
    if ch == "트":
        return [*_tieut(m, 0, w - m, h * 0.66, b * 0.9, v), ("bar", 0, h - b, w, h)]
    if ch == "스":
        foot = h * 0.68
        return [("leg", w / 2, v * 0.42, m * 0.6 + v * 0.3, foot, v), ("leg", w / 2, v * 0.42, w - m * 0.6 - v * 0.3, foot, v),
                ("cap", w / 2, 0, v * 1.02), ("bar", 0, h - b, w, h)]
    if ch == "튜":
        s = v * 0.78
        split = h * 0.5
        bar = (split + h * 0.07, split + h * 0.07 + d + 0.8)
        return [*_tieut(m, 0, w - m, split, d, s), ("bar", 0, bar[0], w, bar[1]),
                ("bar", w * 0.33 - s / 2, bar[0], w * 0.33 + s / 2, h), ("bar", w * 0.67 - s / 2, bar[0], w * 0.67 + s / 2, h)]
    if ch == "디":
        stem = w - v
        return [("bar", 0, h * 0.06, stem - w * 0.12, h * 0.06 + b), ("bar", 0, h * 0.94 - b, stem - w * 0.12, h * 0.94),
                ("bar", 0, h * 0.06, v, h * 0.94), ("bar", stem, 0, w, h)]
    if ch == "오":
        ry = h * 0.31
        return [("ring", w / 2, ry, w * 0.42, ry, v * 0.88), ("bar", (w - v) / 2, h * 0.58, (w + v) / 2, h - b * 0.5), ("bar", 0, h - b, w, h)]
    raise KeyError(ch)


def _soften(mask: Image.Image, radius: float) -> Image.Image:
    """모서리만 둥글린다: 흐린 뒤 절반에서 자르면 곧은 가장자리는 제자리에 있고 볼록·오목한 모서리만 둥글어진다."""
    return mask.filter(ImageFilter.GaussianBlur(radius)).point(lambda value: 255 if value >= 128 else 0)


def glyph_mask(ch: str, line: Line, scale: int = SS, pad: int = 8) -> Image.Image:
    """글자 한 칸의 알파(칸보다 pad 화소씩 넓다 — 기울일 때 잘리지 않게)."""
    mask = Image.new("L", (round((line.w + 2 * pad) * scale), round((line.h + 2 * pad) * scale)), 0)
    draw = ImageDraw.Draw(mask)

    def at(x, y):
        return ((x + pad) * scale, (y + pad) * scale)

    for stroke in glyph(ch, line):
        kind = stroke[0]
        if kind == "bar":
            _, x0, y0, x1, y1 = stroke
            draw.rectangle([*at(x0, y0), *at(x1, y1)], fill=255)
        elif kind == "leg":
            _, x0, y0, x1, y1, width = stroke
            dx, dy = x1 - x0, y1 - y0
            norm = math.hypot(dx, dy)
            nx, ny = -dy / norm * width / 2, dx / norm * width / 2
            draw.polygon([at(x0 + nx, y0 + ny), at(x1 + nx, y1 + ny), at(x1 - nx, y1 - ny), at(x0 - nx, y0 - ny)], fill=255)
        elif kind == "cap":                 # ㅅ 꼭대기를 덮는 조각(윗변이 반듯한 사다리꼴)
            _, cx, top, width = stroke
            draw.polygon([at(cx - width * 0.42, top), at(cx + width * 0.42, top), at(cx + width * 0.72, top + width * 0.62),
                          at(cx - width * 0.72, top + width * 0.62)], fill=255)
        elif kind == "ring":
            _, cx, cy, rx, ry, width = stroke
            draw.ellipse([*at(cx - rx, cy - ry), *at(cx + rx, cy + ry)], fill=255)
            draw.ellipse([*at(cx - rx + width, cy - ry + width * 0.92), *at(cx + rx - width, cy + ry - width * 0.92)], fill=0)
    return _soften(mask, RADIUS * scale / 2.2)


def _canvas(bounce: float, size: tuple[int, int], lines: tuple[Line, ...], tilt: float) -> Image.Image:
    """글자판을 SS배로 그린 것(줄이기 전)."""
    pad = 8
    canvas = Image.new("L", (size[0] * SS, size[1] * SS), 0)
    index = 0
    for line in lines:
        x = line.x
        for ch in line.text:
            lift = HOPS[index % len(HOPS)]
            cell = glyph_mask(ch, line, SS, pad)
            if tilt:
                cell = cell.rotate(TILTS[index % len(TILTS)] * tilt, resample=Image.Resampling.BICUBIC, center=(cell.width / 2, cell.height / 2))
            canvas.paste(255, (round((x - pad) * SS), round((line.y + lift * bounce - pad) * SS)), cell)
            x += line.w + line.gap
            index += 1
    return canvas


def wordmark(bounce: float = 1.0, size: tuple[int, int] = (384, 128), lines: tuple[Line, ...] = LINES, tilt: float = TILT) -> Image.Image:
    """한글 글자판(알파, 384×128). bounce: 글자의 오르내림 배율(0이면 한 줄로 반듯하게), tilt: 글자 기울기 배율."""
    return _canvas(bounce, size, lines, tilt).resize(size, Image.Resampling.BOX)       # 넓이 평균(란초스는 가장자리 밖에 옅은 테가 생긴다)


PACK = "TexturePack/US/USTexturePack.blz"
LEFT, RIGHT = "timg/TitleLogo1USEU.bclim", "timg/TitleLogo2USEU.bclim"
KEEP = (10, 60)             # 오른쪽 판에서 그대로 두는 ｢3D｣의 왼쪽·위 끝(바로 세운 좌표). 그 밖은 원본 글자(e의 끝, ™)라 지운다


def _levels(mask: Image.Image) -> Image.Image:
    """알파를 A4의 16단계로 반올림한다(인코더는 버림이라 미리 맞춘다)."""
    return mask.point(lambda value: (value * 15 + 127) // 255 * 17)


def title_textures(left: Image.Image, right: Image.Image, bounce: float = 1.0, tilt: float | None = None,
                   *, japanese: bool = False) -> tuple[Image.Image, Image.Image]:
    """원본 두 판의 알파(바로 세운 것) → 한글판 두 판의 알파. ｢3D｣의 화소는 원본 그대로다."""
    mark = wordmark(bounce, tilt=TILT if tilt is None else tilt)
    bounds = (*KEEP, right.width, right.height)
    if japanese:
        # 일본판은 공책이 로고에 더 가까우므로 한글 두 줄을 그 윗자리 안에 넣는다.
        ink = mark.crop(mark.getbbox())
        mark = Image.new("L", mark.size)
        mark.paste(ink.resize((ink.width, 80), Image.Resampling.LANCZOS), (20, 16))
        bounds = (38, 28, right.width, 86)
    new_left = _levels(mark.crop((0, 0, left.width, left.height)))
    new_right = _levels(mark.crop((left.width, 0, left.width + right.width, right.height)))
    new_right.paste(right.crop(bounds), bounds[:2])
    return new_left, new_right


def korean_pack(data: bytes, bounce: float = 1.0, tilt: float | None = None, *, japanese: bool = False) -> bytes:
    """`TexturePack/US/USTexturePack.blz` → 타이틀 글자 두 판만 한글로 바꾼 묶음. 나머지 그림·레이아웃은 그대로."""
    from PIL import ImageOps

    from .ctrtex import bclim_decode, bclim_replace
    from .darc import read_darc, replace_in_darc
    from .lz import compress, decompress

    arc = decompress(data)
    files = read_darc(arc)

    def alpha(name):                         # 텍스처는 위아래가 뒤집혀 저장된다
        return ImageOps.flip(bclim_decode(files[name]).getchannel("A"))

    def pack(name, mask):
        image = Image.new("RGBA", mask.size, (255, 255, 255, 0))
        image.putalpha(ImageOps.flip(mask))
        return bclim_replace(files[name], image)

    left_name, right_name = ("timg/TitleLogo1.bclim", "timg/TitleLogo2.bclim") if japanese else (LEFT, RIGHT)
    left, right = title_textures(alpha(left_name), alpha(right_name), bounce, tilt, japanese=japanese)
    changes = {left_name: pack(left_name, left), right_name: pack(right_name, right)}
    if japanese:
        name = "timg/TheaterTitleLogo.bclim"
        changes[name] = _theater_title(files[name])
    return compress(replace_in_darc(arc, changes))


def japanese_reference_pack(target: bytes, reference: bytes) -> bytes:
    """공유 TitleUpper 레이아웃에서 읽는 다섯 그림을 기존 한국어판과 일치시킨다."""
    from .ctrtex import bclim_info
    from .darc import read_darc, replace_in_darc
    from .lz import compress, decompress

    target_arc = decompress(target)
    target_files = read_darc(target_arc)
    reference_files = read_darc(decompress(reference))
    changes = {}
    for layer in ("1", "2", "2Sha", "3", "3Sha"):
        path = f"timg/TitleLogo{layer}.bclim"
        data = reference_files[f"timg/TitleLogo{layer}USEU.bclim"]
        if bclim_info(target_files[path]) != bclim_info(data):
            raise ValueError(f"플립노트 타이틀 텍스처 형식이 다릅니다: {path}")
        changes[path] = data
    theater = "timg/TheaterTitleLogo.bclim"
    changes[theater] = _theater_title(target_files[theater])
    return compress(replace_in_darc(target_arc, changes))


def _theater_title(data: bytes) -> bytes:
    from .easter import KO_FONT, font
    from .manual_pics import load, store
    from .shotedit import TextPainter

    stock, _ = load(data)
    painter = TextPainter(font(KO_FONT))
    canvas = Image.new("RGBA", stock.size)
    for text, y, size in (("월드", 28, 33), ("플립노트 갤러리", 66, 29)):
        canvas = painter.draw(canvas, (129, y + 1), text, size, (155, 155, 155), align="center", weight=2)
        canvas = painter.draw(canvas, (128, y), text, size, (255, 255, 255), align="center", weight=2)
    return store(data, canvas)



# ── HOME 메뉴 배너 ─────────────────────────────────────────────────────────
# 배너(CBMD)의 공통 모델은 그림 세 장을 쓴다: COMMON1(256×128)|COMMON2(128×128) = 글자판 384×128, COMMON3(256×128) = 공책(글자판의 (63, 96) 자리에 겹친다).
# LA4: 밝기 0 = 검은 속, 15 = 흰 테두리, 알파 = 덮임. 속의 범위는 타이틀 글자판을 0.925배로 줄여 (12.6, 11.9)에 놓은 것이고 ｢3D｣만 7화소 오른쪽이다.
# 흰 테두리는 속을 4화소 부풀린 것이다. 일본어 칸은 모델 없이 같은 이름의 그림만 든 묶음이라, 한국 칸도 그림만 바꾼 묶음으로 더한다.
ART = (384, 224)
BOOK_AT = (63, 96)
BANNER_SCALE, BANNER_AT = 0.925, (12.6, 11.9)
OUTLINE = 4.0
KEEP_PARTS = ((262, 60, 384, 124), (100, 120, 300, 224))        # 그대로 두는 속 덩어리의 칸: ｢3D｣, 공책
BS = 4                                                           # 배너 그림을 그릴 때의 배율
JPN_SLOT, KOR_SLOT = 9, 15


def banner_art(textures: dict[str, Image.Image]) -> Image.Image:
    """배너의 그림 세 장(바로 세운 RGBA) → 한 장으로 맞춘 그림(384×224 RGBA)."""
    art = Image.new("RGBA", ART, (0, 0, 0, 0))
    art.paste(textures["COMMON3"], BOOK_AT)
    art.paste(textures["COMMON1"], (0, 0))
    art.paste(textures["COMMON2"], (256, 0))
    return art


def _grow(mask: Image.Image, radius: float) -> Image.Image:
    """0/255 모양을 radius 화소 부풀린다(둥근 붓으로 정확하게: 가장자리 화소마다 원반을 찍는다)."""
    r = int(round(radius))
    disc = Image.new("L", (2 * r + 1, 2 * r + 1), 0)
    ImageDraw.Draw(disc).ellipse([0, 0, 2 * r, 2 * r], fill=255)
    edge = mask.filter(ImageFilter.FIND_EDGES)
    out = mask.copy()
    width = mask.width
    for index, value in enumerate(edge.tobytes()):
        if value:
            out.paste(255, (index % width - r, index // width - r), disc)
    return out


def _components(hard: Image.Image) -> list[tuple[int, int, int, int]]:
    """0/255 모양의 이어진 덩어리마다 (x0, y0, x1, y1)."""
    px, (w, h) = hard.load(), hard.size
    seen, boxes = set(), []
    for y in range(h):
        for x in range(w):
            if px[x, y] and (x, y) not in seen:
                stack, x0, y0, x1, y1 = [(x, y)], x, y, x, y
                seen.add((x, y))
                while stack:
                    cx, cy = stack.pop()
                    x0, y0, x1, y1 = min(x0, cx), min(y0, cy), max(x1, cx), max(y1, cy)
                    for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                        if 0 <= nx < w and 0 <= ny < h and px[nx, ny] and (nx, ny) not in seen:
                            seen.add((nx, ny))
                            stack.append((nx, ny))
                boxes.append((x0, y0, x1 + 1, y1 + 1))
    return boxes


def korean_banner_art(art: Image.Image, bounce: float = 1.0, tilt: float | None = None) -> Image.Image:
    """영문 배너 그림(384×224) → 글자만 한글로 바꾼 그림. ｢3D｣와 공책은 원본 화소 그대로 두고, 새 글자와 닿는 테두리만 다시 그린다."""
    from PIL import ImageChops, ImageOps

    lum, alpha = art.convert("L"), art.getchannel("A")
    fill = ImageChops.multiply(ImageOps.invert(lum), alpha)                     # 검은 속의 덮임
    hard = fill.point(lambda v: 255 if v >= 128 else 0)
    keep = Image.new("L", ART, 0)                                               # 그대로 두는 덩어리(｢3D｣, 공책)의 자리
    for x0, y0, x1, y1 in _components(hard):
        if any(x0 >= k[0] and y0 >= k[1] and x1 <= k[2] and y1 <= k[3] for k in KEEP_PARTS):
            ImageDraw.Draw(keep).rectangle([x0 - 1, y0 - 1, x1, y1], fill=255)
    kept_fill = ImageChops.multiply(fill, keep)
    old_fill = ImageChops.multiply(hard, ImageOps.invert(keep))                 # 지울 영문 글자(™ 포함)

    # 새 글자의 속: 타이틀 글자판을 배너 크기로 줄여 놓는다
    big = _canvas(bounce, (384, 128), LINES, TILT if tilt is None else tilt)
    scaled = big.resize((round(384 * BANNER_SCALE * BS), round(128 * BANNER_SCALE * BS)), Image.Resampling.BOX)
    new_big = Image.new("L", (ART[0] * BS, ART[1] * BS), 0)
    new_big.paste(scaled, (round(BANNER_AT[0] * BS), round(BANNER_AT[1] * BS)))
    new_fill = new_big.resize(ART, Image.Resampling.BOX)

    def up(mask):
        return mask.resize((ART[0] * BS, ART[1] * BS), Image.Resampling.BICUBIC).point(lambda v: 255 if v >= 128 else 0)

    total_fill = ImageChops.lighter(kept_fill, new_fill)
    total_big = ImageChops.lighter(up(kept_fill), new_big.point(lambda v: 255 if v >= 128 else 0))
    cover = ImageChops.lighter(_grow(total_big, OUTLINE * BS).resize(ART, Image.Resampling.BOX), total_fill)      # 테두리까지의 덮임
    drawn = Image.new("RGBA", ART, (0, 0, 0, 0))
    cp, fp, dp = cover.load(), total_fill.load(), drawn.load()
    for y in range(ART[1]):
        for x in range(ART[0]):
            a = cp[x, y]
            if a:
                level = round(255 * (1 - min(fp[x, y], a) / a))
                dp[x, y] = (level, level, level, a)
    # 영문 글자·새 글자의 테두리가 닿지 않는 곳은 원본 화소를 그대로 둔다
    touched = _grow(ImageChops.lighter(up(old_fill), new_big.point(lambda v: 255 if v >= 128 else 0)), (OUTLINE + 2) * BS)
    touched = touched.resize(ART, Image.Resampling.BOX).point(lambda v: 255 if v else 0)
    out = art.copy()
    out.paste(drawn, (0, 0), touched)
    return out


def split_banner_art(art: Image.Image) -> dict[str, Image.Image]:
    return {"COMMON1": art.crop((0, 0, 256, 128)), "COMMON2": art.crop((256, 0, 384, 128)),
            "COMMON3": art.crop((BOOK_AT[0], BOOK_AT[1], BOOK_AT[0] + 256, BOOK_AT[1] + 128))}


def korean_banner(banner: bytes, bounce: float = 1.0, tilt: float | None = None) -> bytes:
    """본편 배너(CBMD) → 한국 칸(0x44)에 한글 로고 그림 묶음을 더한 배너. 공통 모델·일본어 칸·소리는 그대로다.

    한국 칸의 묶음은 일본어 칸의 것(그림 세 장만 든 CGFX)을 본떠 그림 화소만 바꾼다."""
    import struct

    from PIL import ImageOps

    from .cgfx import textures
    from .ctrtex import decode, encode
    from .lz import compress
    from .swapdoodle_banner import CBMD_REGIONS, CWAV_OFFSET, _model, read_cbmd

    offsets, cwav = read_cbmd(banner)
    if offsets[KOR_SLOT]:
        raise ValueError("이미 한국 칸이 있다")
    common = _model(banner, offsets, cwav, 0)
    originals = {}
    for name, (w, h, fmt, at, size) in textures(common).items():
        if name in ("COMMON1", "COMMON2", "COMMON3"):
            originals[name] = ImageOps.flip(decode(common[at:at + size], w, h, fmt)).convert("RGBA")
    korean = split_banner_art(korean_banner_art(banner_art(originals), bounce, tilt))
    pack = bytearray(_model(banner, offsets, cwav, JPN_SLOT))
    table = textures(bytes(pack))
    if sorted(table) != ["COMMON1", "COMMON2", "COMMON3"]:
        raise ValueError(f"일본어 칸이 그림 세 장짜리 묶음이 아니다: {sorted(table)}")
    for name, (w, h, fmt, at, size) in table.items():
        if korean[name].size != (w, h) or fmt != "LA4":
            raise ValueError(f"{name}의 크기·형식이 다르다")
        raw = encode(ImageOps.flip(korean[name]), fmt)
        if len(raw) != size:
            raise ValueError(f"{name} 바이트 수가 다르다")
        pack[at:at + size] = raw
    out = bytearray(banner[:cwav])
    out += bytes(-len(out) % 4)
    korea = len(out)
    out += compress(bytes(pack))
    out += bytes(-len(out) % 0x20)
    new_cwav = len(out)
    out += banner[cwav:]
    struct.pack_into("<I", out, CBMD_REGIONS + 4 * KOR_SLOT, korea)
    struct.pack_into("<I", out, CWAV_OFFSET, new_cwav)
    read_cbmd(bytes(out))
    return bytes(out)
