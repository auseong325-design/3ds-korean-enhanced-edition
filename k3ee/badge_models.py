"""배지 뽑기 센터 3D 모델(region_USA/model/*.bch.szs)에 붙은 글자 텍스처를 한국어로 다시 그린다.

크기·형식은 그대로 두고 그림만 바꾼다(k3ee/bch.py). ETC1 계열은 바뀐 4×4 블록만 다시 압축한다.
대화 그림과 셔터에 같은 문구를 쓰고, 각각의 순정 텍스처에서 바탕을 복원한다.
"""
from __future__ import annotations

import math
from statistics import median
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from k3ee import bch, sarc
from k3ee.badge_title import title_gloss, title_logo
from k3ee.badge_pics import (SCALE, WHITE, _color_mask, _grow, _layer, _mask, _paste_rotated,
                             _recompress, _restore_stripes, _text_left, daily_sticker_master, styled)


def _seal_background(original, reference, silhouette, ink, clean, box, *,
                     slope=0.75, period=5, stripe_color=None):
    """순정의 별 윤곽을 보존하면서 글자가 가린 빗금을 복원한다."""
    bounds = (0, 0, *original.size)
    shape = _color_mask(original, bounds, silhouette, grow=0)
    if reference is not None:
        shape = ImageChops.lighter(shape, _color_mask(reference, bounds, silhouette, grow=0))
    ImageDraw.floodfill(shape, (0, 0), 128)
    inside = shape.point(lambda v: 0 if v == 128 else 255).filter(ImageFilter.MinFilter(3))
    mask = ImageChops.multiply(_color_mask(original, box, ink, grow=1), inside)
    ref_mask = _color_mask(reference, box, ink, grow=1) if reference is not None else None
    return _restore_stripes(original, mask, bounds, slope=slope, period=period, clean=clean,
                            reference=reference, reference_mask=ref_mask, stripe_color=stripe_color)


def seal_two_days(original, _reference=None):
    """기존 한글판의 별과 두 줄 배치. 빨간 글자의 안쪽에 바탕이 보인다."""
    img = original.copy()
    large = Image.new("RGBA", (256, 256))
    d = ImageDraw.Draw(large)
    points = []
    for i in range(28):
        radius = 112 if i % 2 == 0 else 96
        angle = 0.2 + i * math.pi / 14
        points.append((130 + radius * math.cos(angle), 126 + radius * math.sin(angle)))
    d.polygon(points, fill=(255, 234, 0))
    d.line(points + points[:1], fill=(228, 24, 12), width=9, joint="curve")
    img.alpha_composite(large.resize(img.size, Image.Resampling.LANCZOS))
    size = (64, 56)
    glyph = _mask(size, ["2일", "남음!"], 17, spacing=0.075)
    interior = glyph.filter(ImageFilter.MinFilter(2 * round(SCALE * 0.45) + 1))
    outline = ImageChops.subtract(_grow(glyph, 0.75), interior)
    label = _layer(glyph.size, (228, 24, 12), outline).resize(size, Image.Resampling.LANCZOS)
    _paste_rotated(img, label, (32, 31), 10)
    return img


def seal_final_day(original, reference=None):
    period = 4.6

    def red_stripe(phase):
        # 순정 상단 빗금의 간격·위상과 밝은 붉은색을 겹치는 글자 자리까지 잇는다.
        light = max(0, (math.cos((phase - 1.7) * math.tau / period) + 0.21) / 1.21)
        return 255, round(99 * light), round(92 * light)

    img = _seal_background(original, reference, lambda c: c[0] > 90 and c[1] < 105 and c[2] < 120,
                           lambda c: c[1] > 130 or c[0] < 232,
                           lambda c: c[0] >= 244 and c[1] <= 130 and abs(c[1] - c[2]) <= 24,
                           (6, 8, 61, 57), slope=0.70, period=period, stripe_color=red_stripe)
    label = styled((61, 61), ["오늘", "까지!"], 18, fill=(255, 251, 12),
                   outlines=[(2.45, (168, 0, 0)), (0.55, (219, 29, 0))], spacing=0.03)
    _paste_rotated(img, label, (32, 31), 12)
    return img


def seal_new(original, reference=None):
    img = _seal_background(original, reference, lambda c: c[1] > max(c[0], c[2]) + 27,
                           lambda c: c[0] > 120 or c[1] < 102,
                           lambda c: c[0] < 69 and 102 <= c[1] < 218 and c[2] < 76,
                           (7, 18, 60, 47))
    label = styled((62, 48), ["신규"], 23, fill=(255, 246, 18), outlines=[(2.15, (0, 89, 0))])
    _paste_rotated(img, label, (32, 32), 15)
    return img


def bonus_tomorrow(original: Image.Image) -> Image.Image:
    """체크무늬의 주기와 좌우 가장자리 음영을 보존하며 원래 글자를 지운다."""
    img = original.copy()
    pixels = img.load()
    for y in range(16, 51):
        # 무늬 경계는 12, 26, 40, 54행. 반대 위상의 깨끗한 두 행에서
        # 같은 x를 옮겨야 가로로 이동하며 경계가 틀어지지 않는다.
        row = 14 if ((y - 12) // 14) % 2 == 0 else 9
        for x in range(1, 126):
            pixels[x, y] = pixels[x, row]
    red = dict(fill=(221, 51, 59), outlines=[(1.45, WHITE)], weight=850)
    img.alpha_composite(styled((128, 26), ["내일 다시"], 16, **red), (0, 7))
    img.alpha_composite(styled((128, 26), ["플레이할 수 있어요."], 14, **red), (0, 27))
    return img


def campaign_sign(original: Image.Image) -> Image.Image:
    """토끼 그림과 테두리를 둔 채 글자 자리의 색을 양쪽에서 이어 복원한다."""
    img = original.copy()
    pixels = img.load()
    for y in range(67, 117):
        left = original.getpixel((39, y))
        right = original.getpixel((246, y))
        # 반투명 판의 가운데가 밝고 위아래가 짙다. 문자가 있던 줄의
        # 알파를 표본으로 쓰면 새 글자 뒤로 가로 띠가 나타난다.
        center_alpha = round(19 + 68 * (abs(y - 92) / 25) ** 1.35)
        for x in range(41, 245):
            t = (x - 39) / 207
            rgb = tuple(round(a + (b - a) * t) for a, b in zip(left[:3], right[:3]))
            edge = left[3] if x < 140 else right[3]
            blend = min(1.0, (x - 39) / 22, (246 - x) / 22)
            pixels[x, y] = (*rgb, round(edge + (center_alpha - edge) * blend))
    for i, line in enumerate(("지금 특별 행사를", "하고 있어요!")):
        _text_left(img, (44, 81 + i * 25), line, 22, (250, 246, 240), weight=725)
    return img


# 타이틀 간판 ｢배지 뽑기 센터｣(색 텍스처와 광택 지도)는 k3ee/badge_title.py가 그린다.


# ── 뽑기 기계 셔터의 딱지 ────────────────────────────────────────────────────
def crane_shutter(sticker: Image.Image | None):
    def draw(original: Image.Image) -> Image.Image:
        """셔터에 인쇄된 글자를 지우고, 대화 그림용 스티커를 같은 비율로 줄여 얹는다."""
        if sticker is None:
            raise ValueError("하루 한 번 스티커 원본이 없습니다")
        out = original.copy()
        pixels, source = out.load(), original.load()
        for y in range(8, 80):
            edge = []
            for x in range(132, 228):
                r, g, b, _ = source[x, y]
                if (b - g >= 61 and b - r >= 58) or (r >= 120 and g >= 142 and g >= b + 8):
                    edge.append(x)
            if not edge:
                continue
            left, right = edge[0] - 2, edge[-1] + 2
            # 같은 높이의 셔터 양쪽에서 색을 가져와 남아 있던 스티커 외곽만 메운다.
            before = [source[x, y][:3] for x in range(left - 3, left)]
            after = [source[x, y][:3] for x in range(right + 1, right + 4)]
            left_rgb = [median(band) for band in zip(*before)]
            right_rgb = [median(band) for band in zip(*after)]
            for x in range(left, right + 1):
                t = (x - left) / (right - left)
                matte = min(1, (x - left + 1) / 2, (right - x + 1) / 2)
                old = source[x, y]
                rgb = tuple(round(o * (1 - matte) + matte * (a * (1 - t) + b * t))
                            for o, a, b in zip(old, left_rgb, right_rgb))
                pixels[x, y] = (*rgb, old[3])

        width = 92  # 순정 셔터의 스티커 폭
        scaled = sticker.resize((width, round(sticker.height * width / sticker.width)), Image.Resampling.LANCZOS)
        out.alpha_composite(scaled, (180 - width // 2, 45 - scaled.height // 2))
        out.putalpha(original.getchannel("A"))
        return out
    return draw


# ── 홀 포스터(region_common/model/PtOb, 미국판·일본판이 함께 쓴다) ────────────────
# 256×256 판에 Mii 사진, HOME 메뉴 화면 사진 넷, 포스터 한 장이 있다. 포스터는 일본어 ｢HOMEメニュー 作品ぼしゅう中!｣
# (크림색 딱지 위 빨간 글자, 13° 기울어짐)와 초록 단추 ｢Miiverseに投稿しよう!｣, 화면 사진 둘의 아래 띠에 ｢はじめる｣가 있다
# (2026-12-07 한글화 누락 점검). 다른 화면 사진의 영어 띠(｢Manual｣·｢Open｣)는 장식 영어처럼 둔다(docs/SHOP.md).
POSTER_TEXT = (46, 54, 98, 82)            # 빨간 두 줄(딱지 안). 오른쪽 아래(x ≥ 73, y ≥ 76)의 빨강은 토끼 귀다
POSTER_EAR = (73, 76)
POSTER_PILL = (55, 149, 128, 158)         # 초록 단추 안 흰 글자(58–123, 151–156)
HOME_START_BARS = [((183, 150, 209, 157), 180), ((185, 230, 211, 237), 180)]   # (｢はじめる｣ 자리, 바탕 색을 읽을 열)


def hall_poster(original: Image.Image) -> Image.Image:
    img = original.copy()
    src = original.load()

    def red(c):
        return c[0] > 180 and c[1] < 150 and c[2] < 170

    def cream(c):
        return c[0] > 230 and c[1] > 225 and c[2] > 150

    x0, y0, x1, y1 = POSTER_TEXT
    ink = _color_mask(original, POSTER_TEXT, red, grow=1)
    hole = ink.load()
    out = img.load()
    for y in range(y0 - 1, y1 + 1):
        for x in range(x0 - 1, x1 + 1):
            if not hole[x, y] or (x >= POSTER_EAR[0] and y >= POSTER_EAR[1]):
                continue
            near = [src[u, v] for v in range(y - 3, y + 4) for u in range(x - 3, x + 4)
                    if not hole[u, v] and cream(src[u, v])]
            if near:                           # 글자 획을 둘레의 딱지 색으로 덮는다(딱지 모양은 그대로)
                out[x, y] = (*(round(median(c[i] for c in near)) for i in range(3)), src[x, y][3])
    style = dict(fill=(235, 52, 56), weight=900)
    for text, center in (("HOME 메뉴", (70.5, 61.5)), ("작품 모집 중!", (72.5, 71.5))):
        _paste_rotated(img, styled((70, 16), [text], 7.5, **style), center, 13)

    _row_fill_rgba(img, POSTER_PILL, POSTER_PILL[0] - 2)
    pill = POSTER_PILL
    label = styled((pill[2] - pill[0] + 20, 16), ["Miiverse에 올려 보세요!"], 6.5, fill=WHITE, weight=800)
    img.alpha_composite(label, (round((pill[0] + pill[2]) / 2 - label.width / 2), round(153.5 - label.height / 2)))

    for box, sample_x in HOME_START_BARS:
        ink_color = min(original.crop(box).convert("RGB").getdata(), key=sum)
        ink_color = tuple(round(v * 0.85) for v in ink_color)
        _row_fill_rgba(img, box, sample_x)
        word = styled((40, 14), ["시작"], 5.5, fill=ink_color, weight=600)
        img.alpha_composite(word, (round((box[0] + box[2]) / 2 - 20), round((box[1] + box[3]) / 2 - 6)))
    return img


def _row_fill_rgba(img: Image.Image, box, sample_x: int):
    px = img.load()
    for y in range(box[1], box[3]):
        color = px[sample_x, y]
        for x in range(box[0], box[2]):
            px[x, y] = color


def localize_poster(common_dir: Path) -> list[str]:
    """region_common/model/PtOb.bch.szs의 포스터 판을 그 자리에서 바꾼다(미국판·일본판 빌드가 함께 부른다)."""
    path = common_dir / "model" / "PtOb.bch.szs"
    packed = path.read_bytes()
    data = sarc.yaz0_decompress(packed)
    tex = bch.find(data, 256, 256, "ETC1", 0x1480)
    new = hall_poster(bch.decode(data, tex).convert("RGBA"))
    new = Image.alpha_composite(Image.new("RGBA", new.size, (0, 0, 0, 255)), new)
    path.write_bytes(_recompress(packed, bch.replace(data, tex, new)))
    return ["PtOb"]


# 파일 → [(너비, 높이, 형식, 위치, 그리는 함수)]
def recipes(daily_sticker: Image.Image | None = None) -> dict:
    return {
        "CrObSeal2Day": [(64, 64, "RGB565", 0, seal_two_days)],
        "CrObSealFinishedFourAM": [(64, 64, "RGB565", 0, seal_final_day)],
        "CrObSealNew": [(64, 64, "RGB565", 0, seal_new)],
        "PrSmObMroSMB": [(64, 64, "RGB565", 0x80, seal_new)],
        "CcObBonusOff": [(128, 64, "ETC1", 0, bonus_tomorrow)],
        "GtObCampaign": [(256, 128, "ETC1A4", 0, campaign_sign)],
        "TitleSt": [(512, 128, "RGBA4", 0x1C300, title_logo), (512, 128, "A8", 0x3C700, title_gloss)],
        "CrSt": [(512, 256, "ETC1A4", 0, crane_shutter(daily_sticker))],
    }


def localize_models(region_dir: Path, shutter_reference: Path | None = None,
                    seal_references: Path | None = None, *, daily_sticker: Image.Image | None = None,
                    names: set[str] | None = None) -> list[str]:
    """region_USA/model의 텍스처를 그 자리에서 바꾼다. 바꾼 파일 이름들을 돌려준다."""
    if daily_sticker is None:
        daily_sticker = daily_sticker_master(region_dir)
    shutter_bch = None
    if shutter_reference is not None:
        shutter_bch = sarc.yaz0_decompress(shutter_reference.read_bytes())
    done = []
    for name, items in recipes(daily_sticker).items():
        if names is not None and name not in names:
            continue
        path = region_dir / "model" / f"{name}.bch.szs"
        packed = path.read_bytes()
        data = sarc.yaz0_decompress(packed)
        for width, height, fmt, addr, draw in items:
            tex = bch.find(data, width, height, fmt, addr)
            original = bch.decode(data, tex).convert("RGBA")
            if name.startswith("CrObSeal") and seal_references is not None:
                regional = seal_references / path.name
                if regional.is_file():
                    blob = sarc.yaz0_decompress(regional.read_bytes())
                    donor = bch.decode(blob, bch.find(blob, width, height, fmt, addr)).convert("RGBA")
                    new = draw(original, donor)
                else:
                    new = draw(original)
            else:
                new = draw(original)
            if fmt in ("RGB565", "ETC1"):
                new = Image.alpha_composite(Image.new("RGBA", new.size, (0, 0, 0, 255)), new)
            data = bch.replace(data, tex, new, reference=shutter_bch if name == "CrSt" else None)
        path.write_bytes(_recompress(packed, data))
        done.append(name)
    return done
