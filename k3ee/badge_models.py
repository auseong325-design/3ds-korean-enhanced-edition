"""배지 뽑기 센터 3D 모델(region_USA/model/*.bch.szs)에 붙은 글자 텍스처를 한국어로 다시 그린다.

크기·형식은 그대로 두고 그림만 바꾼다(k3ee/bch.py). ETC1 계열은 바뀐 4×4 블록만 다시 압축한다.
대화 그림과 셔터에 같은 문구를 쓰고, 각각의 순정 텍스처에서 바탕을 복원한다.
"""
from __future__ import annotations

import math
from statistics import median
from pathlib import Path

from PIL import Image, ImageDraw

from k3ee import bch, sarc
from k3ee.badge_title import title_gloss, title_logo
from k3ee.badge_pics import (WHITE, _color_mask, _paste_rotated, _recompress,
                             daily_sticker_master, styled)
from .badge_type import fit_ink, lettering, place


def _seal(size, lines, palette, colors, angle):
    """RGB565 판 전체를 재단한다. 옛 인쇄를 고르지 않고 별과 빗금의 위상을 한 번에 만든다."""
    ground, rim, base, stripe = colors
    canvas = Image.new("RGBA", (256, 256), ground)
    pattern = Image.new("RGBA", canvas.size, base)
    pen = ImageDraw.Draw(pattern)
    for x in range(-192, 256, 19):
        pen.line((x, 0, x+179, 256), fill=stripe, width=6)
    mask = Image.new("L", canvas.size)
    for radius, fill in ((123, rim), (111, None)):
        points = []
        for i in range(28):
            theta = (i + .12) * math.pi / 14
            r = radius if i % 2 == 0 else radius * .866
            points.append((128 + r*math.cos(theta), 128 + r*math.sin(theta)))
        if fill:
            ImageDraw.Draw(canvas).polygon(points, fill=fill)
        else:
            ImageDraw.Draw(mask).polygon(points, fill=255)
    canvas.paste(pattern, (0, 0), mask)
    words = Image.new("RGBA", canvas.size)
    for text, w, h, cy in lines:
        place(words, lettering(text, (w, h), palette), (128, cy))
    canvas.alpha_composite(words.rotate(angle, Image.Resampling.BICUBIC))
    return canvas.resize(size, Image.Resampling.LANCZOS)


def seal_two_days(original):
    return _seal(original.size, [("2일", 136, 77, 88), ("남음!", 163, 75, 166)], "two",
                 ("#fff223", "#ed2514", "#ffe500", "#fffa50"), 10)


def seal_final_day(original):
    return _seal(original.size, [("오늘", 146, 76, 88), ("까지!", 165, 76, 166)], "last",
                 ("#fff223", "#cf0903", "#ff160c", "#ff5d4d"), 11)


def seal_new(original):
    return _seal(original.size, [("신규", 193, 103, 128)], "new",
                 ("#fff223", "#005c08", "#008f08", "#13b82a"), 13)


def bonus_tomorrow(original: Image.Image) -> Image.Image:
    """체크무늬의 주기와 좌우 가장자리 음영을 보존하며 원래 글자를 지운다."""
    img = original.copy()
    pixels = img.load()
    for y in range(16, 51):
        # 무늬 경계는 12, 26, 40, 54행. 반대 위상의 깨끗한 두 행에서
        # 같은 x를 옮겨야 가로로 이동하며 경계가 틀어지지 않는다.
        row = 14 if ((y - 12) // 14) % 2 == 0 else 9
        for x in range(128):
            pixels[x, y] = pixels[x, row]
    place(img, lettering("내일 다시", (83, 18), "notice"), (64, 21))
    place(img, lettering("플레이하세요!", (106, 18), "notice"), (64, 41))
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
    place(img, lettering("지금 특별 행사를", (164, 21), "sign"), (143, 80))
    place(img, lettering("하고 있어요!", (133, 21), "sign"), (143, 104))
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
# (2026-12-07 한글화 누락 점검). 오른쪽 위의 작은 ｢Manual｣·｢Open｣ 띠도 같은 판에 있다.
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

    # 맨 위 사진은 87px 폭이다. 띠에 보이는 높이는 4행뿐이므로 작은 글자를 따로 맞춘다.
    for box, sample_x, word in [((158, 68, 183, 73), 185, "설명서"), ((202, 68, 224, 73), 227, "시작")]:
        _row_fill_rgba(img, box, sample_x)
        label = styled((24, 10), [word], 5, fill=(57, 80, 32), weight=700)
        label = fit_ink(label.crop(label.getbbox()), (len(word)*5, 5))
        place(img, label, ((box[0]+box[2])/2, 70.5))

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
                    *, daily_sticker: Image.Image | None = None,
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
            new = draw(original)
            if fmt in ("RGB565", "ETC1"):
                new = Image.alpha_composite(Image.new("RGBA", new.size, (0, 0, 0, 255)), new)
            data = bch.replace(data, tex, new, reference=shutter_bch if name == "CrSt" else None)
        path.write_bytes(_recompress(packed, data))
        done.append(name)
    return done
