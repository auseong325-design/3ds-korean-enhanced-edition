"""배지 뽑기 센터 3D 모델(region_USA/model/*.bch.szs)에 붙은 글자 텍스처를 한국어로 다시 그린다.

크기·형식은 그대로 두고 그림만 바꾼다(k3ee/bch.py). ETC1 계열은 바뀐 4×4 블록만 다시 압축한다.
대화 그림과 셔터에 같은 문구를 쓰고, 각각의 순정 텍스처에서 바탕을 복원한다.
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from k3ee import bch, sarc
from k3ee.badge_pics import (SCALE, WHITE, _daily_label, _gradient, _grow, _layer,
                             _paste_rotated, _recompress, _text_left, font, styled)

YELLOW = (255, 234, 0)


def _burst(center, r_out, r_in, spikes, turn=0.0):
    """별 모양 딱지의 꼭짓점."""
    points = []
    for i in range(spikes * 2):
        r = r_out if i % 2 == 0 else r_in
        a = turn + math.pi * i / spikes
        points.append((center[0] + r * math.cos(a), center[1] + r * math.sin(a)))
    return points


def _seal(original: Image.Image, color, lines, px, ink, edge, *, stripe=None, hollow=False, angle=10) -> Image.Image:
    """64×64 딱지. 보이는 모양은 따로 있는 알파 텍스처가 정하므로, 여기서는 가운데에 별 모양과 글자만 다시 그린다."""
    img = original.copy()
    big = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    points = _burst((130, 126), 112, 96, 14, 0.2)
    if hollow:
        d.polygon(points, fill=YELLOW + (255,))
        d.line(points + points[:1], fill=color + (255,), width=9, joint="curve")
    else:
        d.polygon(points, fill=color + (255,))
        if stripe:                                   # 원본처럼 오른쪽 위로 올라가는 밝은 빗금
            shape = Image.new("L", big.size, 0)
            ImageDraw.Draw(shape).polygon(points, fill=255)
            lines_mask = Image.new("L", big.size, 0)
            ld = ImageDraw.Draw(lines_mask)
            for i in range(-256, 256, 26):
                ld.line([(i, 256), (i + 256, 0)], fill=255, width=11)
            big.alpha_composite(_layer(big.size, stripe, ImageChops.multiply(shape, lines_mask)))
    img.alpha_composite(big.resize((64, 64), Image.LANCZOS))
    text = styled((64, 56), lines, px, fill=ink, outlines=[(1.5, edge)], spacing=-0.06)
    _paste_rotated(img, text, (32, 31), angle)
    return img


def seal_two_days(original):
    return _seal(original, (228, 24, 12), ["2일", "남음!"], 17, (228, 24, 12), (255, 206, 0), hollow=True)


def seal_final_day(original):
    return _seal(original, (232, 26, 20), ["오늘", "까지!"], 17, YELLOW, (150, 0, 0), stripe=(246, 62, 48))


def seal_new(original):
    return _seal(original, (22, 146, 32), ["신규"], 24, YELLOW, (0, 92, 12), stripe=(44, 168, 52), angle=14)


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


# ── 타이틀 간판 ─────────────────────────────────────────────────────────────
# 원본은 ｢BADGE ARCADE｣ 글자를 따라 빨간 판과 은색 테가 둘러싼 모양이고, 같은 모양의 광택 지도(A8)가 따로 있다.
# 글자가 바뀌면 모양도 바뀌므로 둘을 같은 모양에서 함께 그린다. 위의 ｢Nintendo｣ 꼬리표는 원본을 그대로 둔다.
TITLE_SIZE = (512, 128)
TITLE_TAB_PRINT = (187, 27, 325, 48)   # 원본 Nintendo 글자와 별이 인쇄된 부분


def _shift(mask: Image.Image, dx: float, dy: float) -> Image.Image:
    out = Image.new("L", mask.size, 0)
    out.paste(mask, (round(dx * SCALE), round(dy * SCALE)))
    return out


def _minus(a: Image.Image, b: Image.Image) -> Image.Image:
    return ImageChops.subtract(a, b)


@lru_cache(maxsize=1)
def _title_shapes():
    """로고용 한글 여섯 자와, 색상·광택이 함께 쓰는 간판 외곽."""
    size = tuple(n * SCALE for n in TITLE_SIZE)
    text = Image.new("L", size)
    # 폭, 높이, 아래쪽 기준선, 다음 글자와의 간격, 굵기.
    # '뽑'은 획이 많아 조금 넓히고 굵기를 낮춰 작은 속공간을 살린다.
    glyphs = [
        ("배", 45, 33, 91, 4, 900), ("지", 43, 34, 92, 10, 900),
        ("뽑", 50, 37, 92, 3, 830), ("기", 42, 33, 91, 11, 900),
        ("센", 45, 34, 92, 4, 900), ("터", 42, 35, 92, 0, 900),
    ]
    x = (TITLE_SIZE[0] - sum(w + gap for _, w, _, _, gap, _ in glyphs)) / 2
    for char, w, h, baseline, gap, weight in glyphs:
        shape = Image.new("L", (60 * SCALE, 60 * SCALE))
        ImageDraw.Draw(shape).text((30 * SCALE, 30 * SCALE), char, anchor="mm", font=font(44 * SCALE, weight), fill=255)
        shape = shape.crop(shape.getbbox()).resize((w * SCALE, h * SCALE), Image.LANCZOS)
        text.paste(shape, (round(x * SCALE), (baseline - h) * SCALE))
        x += w + gap

    # 판 자체가 세 단어를 잇는다. 글자 굴곡은 색면의 위아래에만 얕게 남긴다.
    plate = Image.new("L", size)
    d = ImageDraw.Draw(plate)
    d.rounded_rectangle(tuple(n * SCALE for n in (99, 54, 413, 97)), 12 * SCALE, fill=255)
    red = ImageChops.lighter(plate, _grow(text, 7.6))
    red = ImageChops.lighter(red, _shift(red, 0, 1.5))
    tab = Image.new("L", size)
    ImageDraw.Draw(tab).rounded_rectangle(tuple(n * SCALE for n in (174, 20, 337, 68)), 21 * SCALE, fill=255)
    silver = ImageChops.lighter(_grow(red, 5.5), tab)
    # 탭 어깨의 안쪽 모서리를 둥글게 잇는다.
    close = silver.filter(ImageFilter.MaxFilter(5 * SCALE + 1)).filter(ImageFilter.MinFilter(5 * SCALE + 1))
    return text, red, close.filter(ImageFilter.GaussianBlur(SCALE * 0.3))


def title_logo(original: Image.Image) -> Image.Image:
    """타이틀 간판의 색 텍스처 ｢배지 뽑기 센터｣."""
    text, red, silver = _title_shapes()
    big = text.size
    out = Image.new("RGBA", big, (0, 0, 0, 0))
    band = _gradient(big, (236, 237, 236), (151, 154, 159), 24 / 128, 106 / 128).convert("RGBA")
    band.putalpha(silver)
    out.alpha_composite(band)
    out.alpha_composite(_layer(big, (60, 61, 69), _minus(silver, _shift(silver, -1.0, -1.4))))
    out.alpha_composite(_layer(big, (255, 255, 249), _minus(silver, _shift(silver, 1.5, 1.9))))
    out.alpha_composite(_layer(big, (251, 249, 224), _minus(_grow(red, 1.3), red)))
    face = _gradient(big, (247, 44, 46), (215, 11, 23), 50 / 128, 100 / 128).convert("RGBA")
    face.putalpha(red)
    out.alpha_composite(face)
    out.alpha_composite(_layer(big, (250, 71, 64), _minus(red, _shift(red, 1.2, 2.1))))
    out.alpha_composite(_layer(big, (178, 0, 18), _minus(red, _shift(red, 0, -2.5))))           # 판 아래쪽 그늘
    out.alpha_composite(_layer(big, (196, 0, 20), ImageChops.multiply(_shift(text, 1.2, 1.6), red)))   # 글자 그림자
    box = text.getbbox()
    paint = _gradient(big, (255, 238, 0), (246, 192, 20), box[1] / big[1], box[3] / big[1]).convert("RGBA")
    stripes = Image.new("L", big, 0)
    sd = ImageDraw.Draw(stripes)
    for i in range(-big[1], big[0], 7 * SCALE):
        sd.line([(i, big[1]), (i + big[1], 0)], fill=70, width=3 * SCALE)
    fade = _gradient(big, (0, 0, 0), (255, 255, 255), box[1] / big[1], box[3] / big[1]).convert("L")
    paint.alpha_composite(_layer(big, (232, 160, 10), ImageChops.multiply(stripes, fade)))      # 아래로 갈수록 짙은 빗금
    paint.putalpha(text)
    out.alpha_composite(paint)
    out.alpha_composite(_layer(big, (255, 255, 176), _minus(text, _shift(text, 1.0, 1.0)).point(lambda v: v * 3 // 4)))
    out.alpha_composite(_layer(big, (224, 146, 0), _minus(text, _shift(text, -0.9, -0.9)).point(lambda v: v * 2 // 3)))
    img = out.resize(TITLE_SIZE, Image.LANCZOS)
    print_area = original.crop(TITLE_TAB_PRINT)
    # 원본 인쇄의 어두운 글자만 남겨 새 은색 탭 위에 올린다.
    ink = print_area.convert("L").point(lambda value: min(255, max(0, (193 - value) * 2)))
    print_area.putalpha(ink)
    img.alpha_composite(print_area, TITLE_TAB_PRINT[:2])
    return img


def title_gloss(_original: Image.Image) -> Image.Image:
    """타이틀 간판의 광택 지도(A8): 은색 테와 글자는 어두운 회색 바탕에 밝은 모서리, 빨간 판은 0."""
    text, red, silver = _title_shapes()
    big = text.size
    g = Image.new("L", big, 0)
    g.paste(36, mask=silver)
    g.paste(233, mask=_minus(silver, _shift(silver, 1.5, 1.9)))
    g.paste(96, mask=_minus(silver, _shift(silver, -0.9, -1.2)))
    g.paste(0, mask=red)
    g.paste(205, mask=_minus(_grow(red, 1.3), red))
    g.paste(38, mask=text)
    g.paste(211, mask=_minus(text, _shift(text, 1.1, 1.1)))
    img = Image.new("RGBA", TITLE_SIZE, (255, 255, 255, 0))
    img.putalpha(g.resize(TITLE_SIZE, Image.LANCZOS))
    return img


# ── 뽑기 기계 셔터의 딱지 ────────────────────────────────────────────────────
def crane_shutter(reference: Image.Image | None):
    def draw(original: Image.Image) -> Image.Image:
        """셔터 원본에서 글자만 바꿔 가장자리·그림자·별무늬를 보존한다."""
        return _daily_label(original, reference, (142, 14, 225, 76), (145, 21, 217, 73), (184, 45), 17, shutter_ink=True)
    return draw


# 파일 → [(너비, 높이, 형식, 위치, 그리는 함수)]
def recipes(reference: Image.Image | None = None) -> dict:
    return {
        "CrObSeal2Day": [(64, 64, "RGB565", 0, seal_two_days)],
        "CrObSealFinishedFourAM": [(64, 64, "RGB565", 0, seal_final_day)],
        "CrObSealNew": [(64, 64, "RGB565", 0, seal_new)],
        "PrSmObMroSMB": [(64, 64, "RGB565", 0x80, seal_new)],
        "CcObBonusOff": [(128, 64, "ETC1", 0, bonus_tomorrow)],
        "GtObCampaign": [(256, 128, "ETC1A4", 0, campaign_sign)],
        "TitleSt": [(512, 128, "RGBA4", 0x1C300, title_logo), (512, 128, "A8", 0x3C700, title_gloss)],
        "CrSt": [(512, 256, "ETC1A4", 0, crane_shutter(reference))],
    }


def localize_models(region_dir: Path, shutter_reference: Path | None = None) -> list[str]:
    """region_USA/model의 텍스처를 그 자리에서 바꾼다. 바꾼 파일 이름들을 돌려준다."""
    reference = None
    if shutter_reference is not None:
        raw = sarc.yaz0_decompress(shutter_reference.read_bytes())
        reference = bch.decode(raw, bch.find(raw, 512, 256, "ETC1A4", 0))
    done = []
    for name, items in recipes(reference).items():
        path = region_dir / "model" / f"{name}.bch.szs"
        packed = path.read_bytes()
        data = sarc.yaz0_decompress(packed)
        for width, height, fmt, addr, draw in items:
            tex = bch.find(data, width, height, fmt, addr)
            new = draw(bch.decode(data, tex).convert("RGBA"))
            if fmt in ("RGB565", "ETC1"):
                new = Image.alpha_composite(Image.new("RGBA", new.size, (0, 0, 0, 255)), new)
            data = bch.replace(data, tex, new)
        path.write_bytes(_recompress(packed, data))
        done.append(name)
    return done
