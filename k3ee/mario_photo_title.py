"""마리오와 함께 사진(미국판 v0): 시작 화면 제목 그림과 HOME 메뉴 배너의 한국어 표시. docs/MARIO_PHOTO.md 8절

- 시작 화면: `LayoutData/TitleLogo.szs`(Yaz0 NARC)의 `timg/Im_Title.bclim`(512×144 RGBA8) 하나만 바꾼다. 레이아웃·애니메이션·다른 그림은 그대로라
  자원 교체(LayeredFS)만으로 된다. 첫 줄 ｢[마리오]와 함께｣, 둘째 줄 ｢[사진기] 사진｣. ｢마리오｣는 Wii 마리오 파티 8 한국판 로고의 한글 글자
  윤곽을 옮겨 그 로고처럼 흰 속테를 두르고(색은 원본 MARIO의 빨강·초록·노랑), 나머지는 Black Han Sans(OFL) 흰 글자다. 줄은 곧게 쓰고
  글자를 돌리지 않는다. 테두리·그림자는 원본 처리, 사진기는 원본 치수대로 한 덩어리로 다시 그렸다. 원본의 마리오 모자는
  원본에서 ｢P｣에 얹힌 그대로 ｢마｣의 왼쪽 위 모서리에 얹는다(글자가 모자를 원본보다 더 가리지 않는다).
- HOME 배너: CBMD에는 공통 모델과 지역 칸이 있다(0x0C–0x3C 유럽·일본·미국 13칸, 0x40 중국·0x44 한국·0x48 대만 — k3ee/swapdoodle_banner.py).
  이 배너는 공통(영어 로고)과 일본 칸(일본어 로고)뿐이라 한국 본체에서는 영어 로고가 보인다. 일본 칸 모델(로고 텍스처 2장: L4 윤곽 + ETC1 색)을 본떠
  같은 그림의 한국어판을 넣은 **한국 칸만 더한다**. 공통·일본 칸·소리(CWAV)는 바이트 그대로. 지역 모델의 텍스처 이름은 정발 한국판 어느새 교환 일기
  배너처럼 공통 모델과 같은 이름(COMMON1·COMMON2)으로 둔다.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .cgfx import textures
from .ctrtex import decode, encode
from .lz import compress
from .paths import WORKSPACE
from .swapdoodle_banner import CBMD_REGIONS, CWAV_OFFSET, KOREA_SLOT, _model, read_cbmd

JPN_SLOT = 9                                              # 0x08 + 9×4 = 0x2C(일본-일본어)
# 원본 시작 화면 제목(512×144)에서의 자리
TITLE_BOX = (95, 3, 416, 142)
HAT_BOX = (95, 0, 170, 40)
HAT_LIFT = 8                                              # 한글 제목에서 모자를 글자 위로 올려 두는 양(whole_hat)
HAT_ANCHOR = (112, 29)                                    # 모자가 얹힌 ｢P｣ 테두리의 왼쪽 위 모서리. 그 오른쪽 아래는 글자에 가려 있다

# 흰 글자 글꼴: Black Han Sans(SIL OFL 1.1, Google Fonts ofl/blackhansans). workspace/fonts에 둔다(Git 밖).
TITLE_FONT = WORKSPACE / "fonts" / "BlackHanSans-Regular.ttf"
TITLE_FONT_SHA256 = "31960809284026681774a8e52dc19ebcad26cf69b0ad9d560f288296fbb52739"

# ｢마리오｣: Wii 마리오 파티 8 한국판 로고의 한글 글자 채움 윤곽(그 로고의 화소 단위, 글자마다 [윤곽…]과 구멍 번호).
# 색 차이로 부화소 추적한 윤곽의 긴 변을 이어 꼭짓점을 정했다(docs/MARIO_PHOTO.md 8절). 글자마다 조금씩 비뚠 것은 그 로고의 모양이다.
MARIO_GLYPHS = {
    "마": ([[(13.4, 19.8), (44.1, 18.2), (41.7, 44.6), (16.1, 44.5)],
            [(23.7, 26.4), (33.8, 26.3), (34.1, 37.6), (23.8, 38.0)],
            [(50.1, 14.6), (59.3, 14.6), (59.8, 24.4), (68.3, 24.2), (68.7, 32.5), (59.7, 32.6), (60.9, 50.4), (49.5, 50.2)]], (1,)),
    "리": ([[(80.6, 17.2), (110.3, 18.0), (112.0, 29.4), (92.8, 37.5), (96.8, 39.4), (112.0, 39.5), (111.9, 46.2), (82.3, 46.1),
             (82.0, 33.8), (98.4, 25.6), (96.8, 24.4), (79.4, 24.3)],
            [(118.6, 15.6), (127.9, 15.2), (129.1, 50.7), (118.0, 50.8)]], ()),
    "오": ([[(163.6, 12.6), (181.9, 20.5), (182.6, 29.6), (170.3, 34.6), (170.4, 42.4), (188.9, 42.6), (188.9, 49.6), (142.6, 50.2),
             (141.4, 42.4), (159.6, 42.2), (159.7, 36.0), (145.4, 31.2), (146.9, 17.0)],
            [(156.3, 25.2), (158.6, 20.4), (163.0, 20.1), (173.2, 27.5), (164.6, 30.9), (157.8, 29.3)]], (1,)),
}
MARIO_LEFT, MARIO_TOP, MARIO_HEIGHT, MARIO_BASE = 13.4, 12.6, 38.2, 50.6     # 윤곽의 왼쪽·위 끝, 높이, 글자 아래 끝
MARIO_BOX_TOP = 19.0                                       # ｢ㅁ｣ 위 끝(모자를 얹는 곳)
# 색은 원본 ｢MARIO｣의 M(빨강)·A(초록)·R(노랑) — 마리오 파티 로고의 마(빨강)·리(초록)·오(주황)와 같은 차례다
MARIO_COLORS = {"마": (245, 0, 20), "리": (90, 205, 45), "오": (250, 190, 10)}
MARIO_SHIFT = {"마": 0.0, "리": -3.5, "오": -7.0}           # 글자 사이를 좁힌다(파란 틀이 빠진 만큼)
BLACK, GRAY, WHITE = (4, 2, 12), (187, 189, 191), (255, 255, 255)   # 원본 윤곽·사진기 몸통 색
LINE1_TEXT, LINE2_TEXT = "와 함께", "사진"
# 제목 좌표(512×144). x·m_top·m_h: ｢마리오｣ 자리와 높이, inline: 흰 속테(마리오 파티 로고의 것), outline1·2: 검은 테두리(마리오/흰 글자),
# px1·px2: 흰 글자 크기, gap: ｢오｣와 ｢와｣ 사이, base2: 둘째 줄 아래 끝, cam_h·cam_gap: 사진기 높이와 ｢사진｣까지 거리
LAYOUT = dict(x=99, m_top=34.5, m_h=48, inline=2.6, outline1=3.0, outline2=3.6, shadow=(1.2, 3.0), gap=8.0, px1=41, spacing1=0.5,
              px2=54, spacing2=1.0, base2=132, cam_h=43, cam_gap=8.0, cam_drop=1.0)
OVERSAMPLE = 6


def title_font(px: int) -> ImageFont.FreeTypeFont:
    for path in (os.environ.get("K3EE_TITLE_FONT", ""), str(TITLE_FONT)):
        if path and Path(path).exists():
            return ImageFont.truetype(path, px)
    raise FileNotFoundError(f"제목 글꼴이 없다: {TITLE_FONT} (Black Han Sans, K3EE_TITLE_FONT로 경로를 줄 수 있다)")


def _is_hat(r, g, b, a) -> bool:
    """빨간 모자(그림자 포함)와 모자 앞의 흰 M 엠블럼."""
    return a > 30 and ((r > g + 45 and r > b + 45) or (r > 200 and g > 200 and b > 200))


def hat_layer(original: Image.Image, box=HAT_BOX, emblem=None) -> Image.Image:
    """원본 제목에서 모자만 남긴 그림(같은 크기). 흰색은 엠블럼 둘레(빨강에 둘러싸인 곳)만 남긴다."""
    src = original.convert("RGBA")
    out = Image.new("RGBA", src.size, (0, 0, 0, 0))
    red = Image.new("L", src.size, 0)
    px, rp = src.load(), red.load()
    x0, y0, x1, y1 = box
    for y in range(y0, y1):
        for x in range(x0, x1):
            r, g, b, a = px[x, y]
            if a > 30 and r > g + 45 and r > b + 45:
                rp[x, y] = 255
    near = red.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.MinFilter(5))   # 빨강 사이의 엠블럼 흰색까지
    np_ = near.load()
    op = out.load()
    for y in range(y0, y1):
        for x in range(x0, x1):
            if rp[x, y] or (np_[x, y] and _is_hat(*px[x, y])):
                op[x, y] = px[x, y]
    return out


def whole_hat(original: Image.Image, box=HAT_BOX, lift: int = 0) -> Image.Image:
    """모자 그림에서 글자(｢P｣)에 가려 잘린 곳을 아래로 lift화소만큼 이어 그린다.

    원본 모자는 ｢P｣의 검은 테두리에서 끊긴다. 한글 ｢마｣는 위가 넓고 평평해 같은 자리에 두면 모자 오른쪽 아래 끝을 더 가리므로,
    글자를 lift만큼 내려 모자를 원본만큼 드러내고, 그러면 비는 띠(모자 안쪽 그늘과 뒤쪽 아랫단)는 끊긴 자리 바로 위의 색을 내려 채운다.
    """
    src = original.convert("RGBA")
    hat = hat_layer(src, box)
    if not lift:
        return hat
    sp, hp = src.load(), hat.load()
    x0, y0, x1, y1 = box
    cut: dict[int, tuple[int, tuple[int, int, int]]] = {}
    for x in range(x0, x1):
        ys = [y for y in range(y0, y1) if hp[x, y][3] > 200]
        if len(ys) < 6:
            continue
        last = max(ys)
        below = [sp[x, y] for y in (last + 1, last + 2) if y < src.height]
        if not any(a > 200 and max(r, g, b) < 70 for r, g, b, a in below):
            continue                                       # 모자 자체의 끝(글자에 잘린 곳이 아니다)
        cut[x] = (last, hp[x, last - 3][:3])               # 끊긴 자리의 섞인 화소를 피해 조금 위의 색
    for x, (last, _color) in cut.items():
        near = [cut[n][1] for n in range(x - 4, x + 5) if n in cut]
        color = []
        for i in range(3):                                 # 이웃 열에서 양 끝값을 버린 평균(한 줄만 튀는 색·세로 줄무늬를 막는다)
            values = sorted(c[i] for c in near)
            values = values[1:-1] if len(values) > 4 else values
            color.append(round(sum(values) / len(values)))
        for y in range(last - 2, min(src.height, last + lift + 5)):
            hp[x, y] = tuple(color) + (255,)
    if cut:                                                # 글자의 세로 테두리가 지나던 한두 열(비었거나 검게 섞인 화소)을 옆 색으로 메운다
        top = min(last for last, _c in cut.values()) - 3
        bottom = min(src.height, max(last for last, _c in cut.values()) + lift + 5)

        def solid(p):
            return p[3] > 200 and max(p[:3]) >= 70

        for y in range(top, bottom):
            for x in range(min(cut) - 4, max(cut) + 1):
                if solid(hp[x, y]):
                    continue
                left = any(solid(hp[n, y]) for n in range(x - 3, x))
                right = [hp[n, y] for n in range(x + 1, x + 4) if solid(hp[n, y])]
                if left and right:
                    hp[x, y] = right[0]
    return hat


def _level(mask: Image.Image, radius: float, level: int) -> Image.Image:
    return mask.filter(ImageFilter.GaussianBlur(radius)).point(lambda v: 255 if v >= level else 0)


def _grow(mask: Image.Image, r: float) -> Image.Image:
    """둥글게 r화소 넓힌다(곧은 변에서 흐림 값 5%인 곳이 1.645σ)."""
    return _level(mask, r / 1.645, 13)


def _round(mask: Image.Image, r: float) -> Image.Image:
    """크기는 그대로 두고 모서리만 둥글린다."""
    return _level(mask, r, 128)


def mario_glyph(size, ch: str, scale: float, origin) -> Image.Image:
    """｢마리오｣ 한 글자의 채움 모양(L). origin은 윤곽의 왼쪽·위 끝(MARIO_LEFT, MARIO_TOP)이 놓일 자리. 모양은 돌리거나 둥글리지 않는다."""
    polygons, holes = MARIO_GLYPHS[ch]
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    for i, poly in enumerate(polygons):
        draw.polygon([((x - MARIO_LEFT + MARIO_SHIFT[ch]) * scale + origin[0], (y - MARIO_TOP) * scale + origin[1]) for x, y in poly],
                     fill=0 if i in holes else 255)
    return mask


def camera(size, x: float, bottom: float, height: float) -> tuple[Image.Image, Image.Image, float]:
    """원본 사진기를 한 덩어리로 다시 그린 (몸통, 렌즈, 폭). 원본에서는 양옆이 ｢S｣·｢W｣의 윤곽에 먹혀 있다.

    원본 치수(제목 화소): 몸통 위 53·아래 54×37.5, 위의 혹 위 14·아래 28×8, 렌즈 반지름 12(몸통 가운데에서 조금 위).
    """
    u = height / 45.5
    body = Image.new("L", size, 0)
    draw = ImageDraw.Draw(body)
    top = bottom - 37.5 * u
    draw.polygon([(x, top), (x + 53 * u, top), (x + 55 * u, bottom), (x + 1 * u, bottom)], fill=255)
    draw.polygon([(x + 13 * u, top + 1), (x + 20 * u, top - 8 * u), (x + 34 * u, top - 8 * u), (x + 41 * u, top + 1)], fill=255)
    body = _round(body, 1.2 * u)
    lens = Image.new("L", size, 0)
    cx, cy, r = x + 28 * u, bottom - 18.6 * u, 12 * u
    ImageDraw.Draw(lens).ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    return body, lens, 55 * u


def _text(size, text: str, font, left: float, bottom: float, spacing: float) -> Image.Image:
    """한 줄을 곧게 쓴다. 왼쪽 끝 left, 잉크 아래 끝 bottom. 글자 사이는 잉크 폭 + spacing."""
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    x = left
    for ch in text:
        if ch == " ":
            x += font.size * 0.24
            continue
        box = font.getbbox(ch, anchor="ls")
        draw.text((x - box[0], bottom), ch, font=font, fill=255, anchor="ls")
        x += box[2] - box[0] + spacing
    out = Image.new("L", size, 0)
    out.paste(mask, (0, round(bottom - mask.getbbox()[3])))
    return out


def korean_title(original: Image.Image, scale: float = 1.0, offset=(0, 0), hat: Image.Image | None = None,
                 size=None, oversample: int = OVERSAMPLE, layout: dict | None = None, hat_anchor=HAT_ANCHOR,
                 hat_lift: int = HAT_LIFT) -> Image.Image:
    """원본 제목 자리(제목 좌표 × scale + offset)에 한국어 제목을 그린 RGBA. hat이 없으면 original에서 뽑는다.

    첫 줄 ｢[마리오]와 함께｣(마리오는 색 글자 + 흰 속테, 조사는 흰 글자로 같은 줄), 둘째 줄 ｢[사진기] 사진｣. 줄은 곧고 글자를 돌리지 않는다.
    원본처럼 모든 채움 둘레를 검게 두르고 오른쪽 아래로 그림자를 낸다. 모자는 원본에서 ｢P｣ 테두리 모서리에 얹힌 그대로
    ｢마｣ 테두리의 왼쪽 위 모서리에 얹되 hat_lift만큼 올려 둔다(whole_hat — ｢ㅁ｣의 넓은 윗변이 모자를 더 가리지 않게).
    hat_anchor는 hat 그림 안에서 그 모서리가 있던 자리다.
    """
    L = dict(LAYOUT, **(layout or {}))
    size = size or original.size
    big = (size[0] * oversample, size[1] * oversample)
    k = scale * oversample

    def at(x, y):
        return (offset[0] * oversample + x * k, offset[1] * oversample + y * k)

    fills: list[tuple[Image.Image, tuple[int, int, int]]] = []
    edge = Image.new("L", big, 0)
    inline = Image.new("L", big, 0)
    unit = L["m_h"] * k / MARIO_HEIGHT
    left, top = at(L["x"], L["m_top"])
    right = left
    for ch in MARIO_GLYPHS:
        mask = mario_glyph(big, ch, unit, (left, top))
        fills.append((mask, MARIO_COLORS[ch]))
        rim = _grow(mask, L["inline"] * k)
        inline = ImageChops.lighter(inline, rim)
        edge = ImageChops.lighter(edge, _grow(rim, L["outline1"] * k))
        right = max(right, rim.getbbox()[2])
    base1 = top + (MARIO_BASE - MARIO_TOP) * unit
    line1 = _text(big, LINE1_TEXT, title_font(round(L["px1"] * k)), right + L["gap"] * k, base1, L["spacing1"] * k)
    font2 = title_font(round(L["px2"] * k))
    cam_h = L["cam_h"] * k
    cam_w = 55 * cam_h / 45.5
    word = _text(big, LINE2_TEXT, font2, 0, big[1] // 2, L["spacing2"] * k).getbbox()
    width2 = cam_w + L["cam_gap"] * k + word[2]
    start = (left + line1.getbbox()[2]) / 2 - width2 / 2          # 첫 줄 가운데에 맞춘다
    base2 = at(0, L["base2"])[1]
    body, lens, _w = camera(big, start, base2 + L["cam_drop"] * k, cam_h)
    line2 = _text(big, LINE2_TEXT, font2, start + cam_w + L["cam_gap"] * k, base2, L["spacing2"] * k)
    white = ImageChops.lighter(line1, line2)
    fills += [(white, WHITE), (body, GRAY)]
    for mask in (white, body):
        edge = ImageChops.lighter(edge, _grow(mask, L["outline2"] * k))
    shadow = Image.new("L", big, 0)
    shadow.paste(edge, (round(L["shadow"][0] * k), round(L["shadow"][1] * k)))
    canvas = Image.new("RGBA", big, (0, 0, 0, 0))
    canvas.paste(BLACK + (255,), (0, 0), ImageChops.lighter(edge, shadow))
    canvas.paste(WHITE + (255,), (0, 0), inline)
    for mask, color in fills:
        canvas.paste(color + (255,), (0, 0), mask)
    canvas.paste(BLACK + (255,), (0, 0), lens)
    out = canvas.resize(size, Image.LANCZOS)
    hat = hat if hat is not None else whole_hat(original, lift=hat_lift)
    rim = L["inline"] + L["outline1"]
    corner = ((left / oversample) - rim * scale, (top + (MARIO_BOX_TOP - MARIO_TOP) * unit) / oversample - rim * scale)
    result = Image.new("RGBA", size, (0, 0, 0, 0))
    moved = Image.new("RGBA", size, (0, 0, 0, 0))
    moved.paste(hat, (round(corner[0] - hat_anchor[0]), round(corner[1] - hat_anchor[1]) - hat_lift))
    result.alpha_composite(moved)                         # 모자가 글자 뒤(원본과 같은 겹침)
    result.alpha_composite(out)
    return result


# ── 시작 화면 ──────────────────────────────────────────────────────────────

def title_logo_szs(original_szs: bytes) -> bytes:
    """LayoutData/TitleLogo.szs → Im_Title만 한국어 제목으로 바꾼 묶음(나머지 파일은 바이트 그대로)."""
    from . import narc
    from .manual_pics import load, store
    from .sarc import yaz0_compress, yaz0_decompress
    files = narc.read(yaz0_decompress(original_szs))
    path = "timg/Im_Title.bclim"
    image, _ = load(files[path])
    files[path] = store(files[path], korean_title(image))
    return yaz0_compress(narc.write(files))


# ── HOME 배너 ──────────────────────────────────────────────────────────────
# 배너 로고 = COMMON2(ETC1 색, 바탕 검정) × 알파 COMMON1(L4). 마스크 안의 검정이 글자 윤곽, 오른쪽 아래로 더 나온 부분이 그림자다.
BANNER_SCALE, BANNER_OFFSET = 1.2, (-51, 68)
BANNER_HAT_BOX = (20, 30, 135, 112)
BANNER_HAT_ANCHOR = (55.3, 92.2)                          # 배너 로고에서 ｢P｣ 테두리의 왼쪽 위 모서리(모자 자리로 잰 값, 배너의 모자는 제목의 약 1.43배)
BANNER_HAT_LIFT = 11
SHADOW = (5, 7)


def _banner_logo(model: bytes, names=("COMMON1", "COMMON2")) -> Image.Image:
    tex = textures(model)
    mw, mh, mfmt, mat, msize = tex[names[0]]
    cw, ch, cfmt, cat, csize = tex[names[1]]
    mask = decode(model[mat:mat + msize], mw, mh, mfmt).transpose(Image.FLIP_TOP_BOTTOM).convert("L")
    color = decode(model[cat:cat + csize], cw, ch, cfmt).transpose(Image.FLIP_TOP_BOTTOM).convert("RGB")
    logo = color.convert("RGBA")
    logo.putalpha(mask)
    return logo


def korean_banner_textures(banner: bytes) -> tuple[Image.Image, Image.Image]:
    """(L4 마스크, ETC1 색) 한국어 로고 한 쌍(512×256). 모자는 공통 모델 로고에서 옮긴다."""
    offsets, cwav = read_cbmd(banner)
    common = _banner_logo(_model(banner, offsets, cwav, 0))
    hat = whole_hat(common, BANNER_HAT_BOX, BANNER_HAT_LIFT)
    logo = korean_title(common, scale=BANNER_SCALE, offset=BANNER_OFFSET, hat=hat, size=common.size,
                        hat_anchor=BANNER_HAT_ANCHOR, hat_lift=BANNER_HAT_LIFT, layout={"shadow": (0, 0)})   # 그림자는 아래 SHADOW로 낸다(원본 배너와 같은 양)
    alpha = logo.split()[3]
    shadow = Image.new("L", alpha.size, 0)
    shadow.paste(alpha, SHADOW)
    mask = ImageChops.lighter(alpha, shadow)
    color = Image.new("RGB", logo.size, (0, 0, 0))
    color.paste(logo.convert("RGB"), (0, 0), alpha)
    return mask, color


def add_korean_banner(banner: bytes) -> bytes:
    """일본 칸 모델을 본떠 로고 텍스처 2장만 한국어판으로 바꾼 한국 칸(0x44)을 CWAV 앞에 더한다. 공통·다른 칸·소리는 그대로."""
    offsets, cwav = read_cbmd(banner)
    if offsets[KOREA_SLOT]:
        raise ValueError("이미 한국 칸이 있다")
    model = bytearray(_model(banner, offsets, cwav, JPN_SLOT))
    for old, new in ((b"JPN_JP1\0", b"COMMON1\0"), (b"JPN_JP2\0", b"COMMON2\0")):   # 공통 모델과 같은 텍스처 이름(같은 길이)
        if model.count(old) != 1:
            raise ValueError(f"일본 칸 모델의 텍스처 이름 {old!r}가 하나가 아니다")
        at = model.index(old)
        model[at:at + len(old)] = new
    mask, color = korean_banner_textures(banner)
    tex = textures(bytes(model))
    for name, image in (("COMMON1", mask), ("COMMON2", color)):
        w, h, fmt, at, size = tex[name]
        if image.size != (w, h):
            raise ValueError(f"{name} 크기가 다르다")
        raw = encode(image.transpose(Image.FLIP_TOP_BOTTOM).convert("RGBA"), fmt)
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
