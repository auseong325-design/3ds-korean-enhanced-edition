"""포켓몬 전국도감 Pro의 시작 화면과 HOME 배너 제목을 한국어로 바꾼다. 배너 로고는 시작 화면 로고를 그대로 줄여 쓴다."""

from __future__ import annotations

import math
import struct
from collections import Counter

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import cbmd, ctrtex, lzh8
from .lz import compress
from .paths import WORKSPACE
from .swapdoodle_banner import CBMD_REGIONS, CWAV_OFFSET, KOREA_SLOT, read_cbmd


_APP_TEXTURE_OFFSET = 0x2F0C
_APP_TITLE_REGIONS = ((25, 0, 285, 64), (6, 66, 349, 144), (0, 219, 187, 249))
_APP_MOTION_REGIONS = ((409, 136, 499, 155), (405, 155, 510, 177), (414, 199, 503, 256))
_TITLE_LEAN = 0.16


def _title_silhouette(text: str, bounds: tuple[int, int], scale: int) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """두 줄의 글자에 같은 기울기와 줄별 기준선을 적용한다."""
    width, height = (size * scale for size in bounds)
    font = ImageFont.truetype(WORKSPACE / "fonts" / "DoHyeon-Regular.ttf", 200)
    gap = 3 * scale
    inset = 11 * scale
    body_height = height - 2 * inset
    letter_width = (width - 2 * inset - gap * (len(text) - 1)) // len(text)
    slant = round(body_height * _TITLE_LEAN)
    mask = Image.new("L", (width, height))
    offsets = (0, 2, 2.33) if text == "포켓몬" else (0, 0, 1.33, 2.67)
    shifts = [round(distance * scale) for distance in offsets]
    x = inset
    for char, shift in zip(text, shifts, strict=True):
        left, top, right, bottom = font.getbbox(char)
        glyph = Image.new("L", (right - left, bottom - top))
        ImageDraw.Draw(glyph).text((-left, -top), char, font=font, fill=255)
        glyph = glyph.crop(glyph.getbbox())
        glyph = glyph.resize((letter_width - slant, body_height), Image.Resampling.LANCZOS)
        glyph = glyph.transform((letter_width, body_height), Image.Transform.AFFINE,
                                (1, slant / body_height, -slant, 0, 1, 0), Image.Resampling.BICUBIC)
        mask.paste(glyph, (x - shift, inset))
        x += letter_width + gap
    silhouette = mask.filter(ImageFilter.MaxFilter(2 * scale + 1))
    left, top, right, bottom = silhouette.getbbox()
    # 글자 간격을 줄인 뒤에도 자폭을 재확대하지 않도록 기존 환산 폭을 유지한다.
    return silhouette, (left, top, right + shifts[-1], bottom)


def _source_profile(stock: Image.Image, *, gold: bool, rim: bool) -> Image.Image:
    """같은 높이의 불투명한 순정 픽셀에서 글자 면과 테두리의 최빈색을 읽는다."""
    samples = {}
    for y in range(stock.height):
        colors = Counter()
        for x in range(stock.width):
            r, g, b, a = stock.getpixel((x, y))
            if a != 255:
                continue
            if rim:
                useful = 29 <= r <= 155 and r > g + 20 and b <= 2 if gold else (
                    16 <= y <= 29 and 9 <= r <= 120 and abs(r - g) <= 5 and abs(g - b) <= 5
                )
            else:
                useful = r >= 205 and g >= 145 if gold else min(r, g, b) >= 210 and max(r, g, b) - min(r, g, b) <= 14
            if useful:
                colors[r, g, b] += 1
        if colors:
            samples[y] = colors.most_common(1)[0][0]
    if not samples:
        raise ValueError("일본판 타이틀에서 글자 면 또는 테두리 색을 읽지 못했습니다.")
    gradient = Image.new("RGB", (1, stock.height))
    for y in range(stock.height):
        if not gold and rim and y not in samples:
            color = (0, 0, 0)
        else:
            color = samples[min(samples, key=lambda row: abs(row - y))]
        gradient.putpixel((0, y), color)
    return gradient.resize(stock.size, Image.Resampling.NEAREST).convert("RGBA")


def _metal_text(text: str, stock: Image.Image, *, gold: bool) -> Image.Image:
    scale = 3
    width, height = stock.size
    raw, original_bounds = _title_silhouette(text, stock.size, scale)
    # 원본의 불투명한 면 범위와 외곽 단면에서 잰 UV 안쪽 여유.
    left, top, right, bottom = (9, 8, width - 9, 68) if gold else (10, 7, width - 10, 55)
    face = Image.new("L", raw.size)
    face.paste(raw.crop(original_bounds).resize(((right - left) * scale, (bottom - top) * scale),
                                             Image.Resampling.LANCZOS),
               (left * scale, top * scale))
    if not gold:
        # ㅍ 가운데의 기존 빈칸을 획에서 메워, 볼 아래에 사각 테두리가 남지 않게 한다.
        ImageDraw.Draw(face).rectangle(tuple(value * scale for value in (43, 14, 62, 32)), fill=255)
    radius = (5 if gold else 4) * scale
    rim = face.filter(ImageFilter.MaxFilter(2 * radius + 1))
    depth = Image.new("L", face.size)
    depth.paste(rim, (scale, 2 * scale))
    shade = ImageChops.lighter(rim, depth)
    artwork = Image.new("RGBA", stock.size)
    artwork.paste((0, 0, 0, 255), mask=shade.resize(stock.size, Image.Resampling.LANCZOS))
    artwork.paste(_source_profile(stock, gold=gold, rim=True), mask=rim.resize(stock.size, Image.Resampling.LANCZOS))
    if gold:
        lip = face.filter(ImageFilter.MaxFilter(2 * scale + 1))
        artwork.paste((0, 0, 0, 255), mask=lip.resize(stock.size, Image.Resampling.LANCZOS))
    artwork.paste(_source_profile(stock, gold=gold, rim=False), mask=face.resize(stock.size, Image.Resampling.LANCZOS))
    tile = Image.new("RGBA", stock.size)
    # 다운샘플링으로 생긴 희미한 바깥 픽셀이 인접 UV로 들어가지 않게 한다.
    tile.paste(artwork.crop((2, 2, width - 2, height - 2)), (2, 2))
    return tile


def _motion_frame(source: Image.Image, bounds: tuple[int, int], *, vertical: bool) -> Image.Image:
    width, height = bounds
    distance = 6
    size = (width, height - 2 * distance) if vertical else (width - 2 * distance, height)
    stamp = source.resize(size, Image.Resampling.LANCZOS)
    stamp.putalpha(stamp.getchannel("A").point(lambda value: round(value * 0.22)))
    frame = Image.new("RGBA", bounds)
    for offset in range(2 * distance + 1):
        frame.alpha_composite(stamp, (0, offset) if vertical else (offset, 0))
    return frame


def _pokeball_emblem() -> Image.Image:
    """ㅍ의 기울기를 적용한 원형 장식. 전체 원을 그려 접점 아래의 윤곽도 닫는다."""
    scale = 6
    w, h = 29, 29
    size = (w * scale, h * scale)
    emblem = Image.new("RGBA", size)
    pen = ImageDraw.Draw(emblem)
    pen.ellipse((3 * scale, 3 * scale, 25 * scale, 25 * scale), fill=(0, 0, 0, 255))

    chamber = Image.new("L", size)
    ImageDraw.Draw(chamber).ellipse((5 * scale, 5 * scale, 23 * scale, 23 * scale), fill=255)
    panels = Image.new("RGBA", size, (245, 247, 246, 255))
    pen = ImageDraw.Draw(panels)
    pen.rectangle((0, 0, size[0], 13 * scale), fill=(230, 0, 18, 255))
    pen.rectangle((0, 12 * scale, size[0], 15 * scale), fill=(0, 0, 0, 255))
    pen.rectangle((0, 20 * scale, size[0], size[1]), fill=(212, 220, 216, 255))
    emblem.paste(panels, mask=chamber)
    pen = ImageDraw.Draw(emblem)
    pen.ellipse((10 * scale, 9.5 * scale, 18 * scale, 17.5 * scale), fill=(0, 0, 0, 255))
    pen.ellipse((12 * scale, 11.5 * scale, 16 * scale, 15.5 * scale), fill=(244, 246, 245, 255))

    tilted = emblem.transform(size, Image.Transform.AFFINE,
                              (1, _TITLE_LEAN, -_TITLE_LEAN * 14 * scale, 0, 1, 0),
                              Image.Resampling.BICUBIC)
    return tilted.resize((w, h), Image.Resampling.LANCZOS)


def _korean_app_atlas(compressed: bytes) -> tuple[bytes, Image.Image]:
    """(풀린 원본, 제목 두 줄을 한국어로 바꾸고 읽기 줄을 지운 512×256 아틀라스). Pro·™·움직임 칸은 아직 원본 그대로다."""
    original = lzh8.decompress(compressed)
    if original[:12] != bytes.fromhex("c5 78 00 01 94 2e 00 00 00 00 08 00") or len(original) != 0x82F0C:
        raise ValueError("전국도감 Pro v1040의 일본어 타이틀 아틀라스가 필요합니다.")
    atlas = ctrtex.decode(original[_APP_TEXTURE_OFFSET:], 512, 256, "RGBA8")
    upper, lower, reading = _APP_TITLE_REGIONS
    atlas.paste((215, 224, 228, 0), reading)
    for title, box, gold in (("포켓몬", upper, False), ("전국도감", lower, True)):
        atlas.paste(_metal_text(title, atlas.crop(box), gold=gold), box[:2])
    atlas.alpha_composite(_pokeball_emblem(), (62, 7))
    return original, atlas


def app_logo(compressed: bytes) -> bytes:
    original, atlas = _korean_app_atlas(compressed)
    upper, lower, _ = _APP_TITLE_REGIONS
    combined = (upper[0], upper[1], lower[2], lower[3])
    for index, (source_box, (x0, y0, x1, y1)) in enumerate(
        zip((upper, lower, combined), _APP_MOTION_REGIONS, strict=True)
    ):
        source = atlas.crop(source_box)
        atlas.paste(_motion_frame(source, (x1 - x0, y1 - y0), vertical=index == 2), (x0, y0))
    return lzh8.compress(original[:_APP_TEXTURE_OFFSET] + ctrtex.encode(atlas, "RGBA8"))


# ── HOME 배너 ──────────────────────────────────────────────────────────────
# 일본 칸(0x2C) 모델의 로고 텍스처 COMMON1(256×256 RGBA4)은 시작 화면과 같은 두 줄 로고(ポケモン / 全国図鑑 / 읽기 / Pro / ™)를
# 한 장으로 합친 그림이다. 합성본은 폭 320(왼쪽 띠 64열 + 본 256열)×높이 192다. 본 256열은 텍스처의 위 192행 그대로이고,
# 왼쪽 띠는 텍스처 아래 64행에 돌려 들어 있다: 합성본 (x, y), x < 0 → 텍스처 (255 − y, 256 + x).
# 일본판 텍스처를 이 규칙으로 이어 붙이면 이음매 없이 한 로고가 된다(2026-12-06 확인).
_BANNER_STRIP, _BANNER_HEIGHT = 64, 192
# 시작 화면 아틀라스의 요소를 배너 합성본(왼쪽 띠를 포함한 좌표)에 놓는 (배율, x, y).
# 일본판 시작 화면 아틀라스와 일본판 배너 합성본을 맞대어 잰 값이다(알파 차이 평균: 위 줄 0.010, 아래 줄 0.031(Pro 자리 제외), Pro 0.026(색)).
_BANNER_PLACES = {"upper": (0.8862, 25.09, 0.25), "lower": (0.9002, 6.76, 58.76), "pro": (0.8869, 171.62, 112.98)}
_APP_PRO = (190, 197, 343, 256)
_BANNER_TM = (301, 155, 320, 166)                      # 합성본의 ™(Pro와 겹치지 않음)
# HOME 메뉴는 로고 판의 오른쪽 위 모서리(곡선 바깥)를 그리지 않는다. Azahar에서 합성본 전체를 격자로 채워 잰 보이는 오른쪽 끝:
# 행 0에서 x 209, 행 20에서 265, 행 40에서 299, 행 56부터는 끝(320)까지(프레임마다 같다, 2026-12-06). 일본판 ン은 이 곡선에 닿게 짜여 있다.
# 한국어 "몬"은 오른쪽 위가 꽉 차 있어 같은 자리·배율이면 곡선을 31px 넘어 잘려 보인다. 그래서 로고 전체(두 줄·Pro·™)를
# 왼쪽 아래 모서리(합성본 (8, 166))를 고정한 채 같은 비율로 줄여, 시작 화면과 같은 짜임으로 곡선 안쪽(7px 이상 여유)에 들게 한다.
_BANNER_FIT, _BANNER_ANCHOR = 0.95, (8.0, 166.0)
# 한국 칸의 로고 모델 이름. 일본 칸 모델을 이름(JPN_JP) 그대로 한국 칸에 두면 HOME 메뉴가 로고를 그리지 않는다
# (Azahar, 2026-12-06: 이름만 원래 한국 칸 모델의 KOR_KR로 바꾸면 그린다). 길이가 같아 문자열 자리에서 바꾼다.
_MODEL_NAMES = (b"\x00JPN_JP\x00", b"\x00KOR_KR\x00")


def _banner_strip(atlas: Image.Image) -> Image.Image:
    """텍스처 아래 띠를 합성본의 왼쪽 띠 방향(64×256)으로 돌린 것."""
    return atlas.crop((0, 256 - _BANNER_STRIP, 256, 256)).transpose(Image.Transpose.ROTATE_90)


def _banner_composite(atlas: Image.Image) -> Image.Image:
    canvas = Image.new("RGBA", (_BANNER_STRIP + 256, _BANNER_HEIGHT))
    canvas.paste(atlas.crop((0, 0, 256, _BANNER_HEIGHT)), (_BANNER_STRIP, 0))
    canvas.paste(_banner_strip(atlas).crop((0, 0, _BANNER_STRIP, _BANNER_HEIGHT)), (0, 0))
    return canvas


def _banner_atlas(atlas: Image.Image, composite: Image.Image) -> Image.Image:
    """_banner_composite의 역: 합성본을 텍스처 자리로 되돌린다. 합성본 밖(띠의 y ≥ 192)은 원본 그대로다."""
    out = atlas.copy()
    out.paste(composite.crop((_BANNER_STRIP, 0, _BANNER_STRIP + 256, _BANNER_HEIGHT)), (0, 0))
    strip = _banner_strip(atlas)
    strip.paste(composite.crop((0, 0, _BANNER_STRIP, _BANNER_HEIGHT)), (0, 0))
    out.paste(strip.transpose(Image.Transpose.ROTATE_270), (0, 256 - _BANNER_STRIP))
    return out


def _placed(source: Image.Image, place: tuple[float, float, float], size: tuple[int, int]) -> Image.Image:
    """source를 배율만큼 줄여 왼쪽 위 모서리가 (x, y)에 오게 놓은 size 크기의 층. 부분 픽셀 자리는 resize의 box로 맞춘다."""
    scale, x, y = place
    pad, margin = 8, 6                                   # 바깥 투명 여백(원본 픽셀). 놓는 범위는 그 안쪽 margin까지(box가 그림 밖으로 나가지 않게)
    padded = Image.new("RGBA", (source.width + 2 * pad, source.height + 2 * pad))
    padded.paste(source, (pad, pad))
    x0, y0 = math.floor(x - margin * scale), math.floor(y - margin * scale)
    x1 = math.ceil(x + (source.width + margin) * scale)
    y1 = math.ceil(y + (source.height + margin) * scale)
    box = ((x0 - x) / scale + pad, (y0 - y) / scale + pad, (x1 - x) / scale + pad, (y1 - y) / scale + pad)
    layer = Image.new("RGBA", size)
    layer.paste(padded.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS, box=box), (x0, y0))
    return layer


def _fitted(x: float, y: float) -> tuple[float, float]:
    """일본판 배너 합성본의 점을 _BANNER_FIT만큼 줄인 로고에서의 자리로."""
    ax, ay = _BANNER_ANCHOR
    return ax + _BANNER_FIT * (x - ax), ay + _BANNER_FIT * (y - ay)


def _fitted_place(name: str) -> tuple[float, float, float]:
    scale, x, y = _BANNER_PLACES[name]
    return (scale * _BANNER_FIT, *_fitted(x, y))


def _banner_logo(stock_atlas: Image.Image, app_atlas: Image.Image) -> Image.Image:
    """배너 합성본: 시작 화면의 한국어 두 줄을 일본판 배너와 같은 짜임(자리·배율)으로 놓되 전체를 _BANNER_FIT만큼 줄이고,
    읽기 줄은 시작 화면처럼 뺀다. Pro는 몸(불투명한 곳)을 배너 원본 픽셀(같은 비율로 줄인 것)로 두고 가장자리만 시작 화면 Pro를
    줄여 쓴다. ™는 원본을 같은 비율로 줄인 것이다. 요소마다 한 번만 다시 표본한다."""
    stock = _banner_composite(stock_atlas)
    upper, lower, _ = _APP_TITLE_REGIONS
    shrunk = _placed(stock, (_BANNER_FIT, *_fitted(0, 0)), stock.size)
    logo = Image.new("RGBA", stock.size)
    for name, box in (("lower", lower), ("upper", upper)):
        logo.alpha_composite(_placed(app_atlas.crop(box), _fitted_place(name), stock.size))
    pro = _placed(app_atlas.crop(_APP_PRO), _fitted_place("pro"), stock.size)
    pro.paste(shrunk, mask=pro.getchannel("A").point(lambda value: 255 if value >= 250 else 0))
    logo.alpha_composite(pro)
    (x0, y0), (x1, y1) = _fitted(*_BANNER_TM[:2]), _fitted(*_BANNER_TM[2:])
    tm = (math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1))
    logo.alpha_composite(shrunk.crop(tm), tm[:2])
    return logo


def home_banner(data: bytes, title: bytes) -> bytes:
    """일본 칸 모델을 본떠 로고 텍스처만 시작 화면과 같은 한국어 로고로 바꾼 것을 한국 칸에 넣는다. 공통·다른 칸·소리는 그대로다.
    title: 같은 타이틀 romfs의 gui/jp/gui_title.z5(시작 화면 아틀라스)."""
    offsets, wav = read_cbmd(data)
    at = offsets[KOREA_SLOT]
    if not at:
        raise ValueError("포켓몬 배너에 한국 지역 모델이 없습니다.")
    japan, korea = _MODEL_NAMES
    if cbmd.model(data, KOREA_SLOT).count(korea) != 1:
        raise ValueError("포켓몬 배너 한국 칸의 모델 이름이 KOR_KR이 아닙니다.")
    model = bytearray(cbmd.model(data, cbmd.JPN_SLOT))
    if model.count(japan) != 1:
        raise ValueError("포켓몬 배너 일본 칸의 모델 이름 JPN_JP가 하나가 아닙니다.")
    named = model.index(japan)
    model[named:named + len(japan)] = korea
    stock = cbmd.texture(bytes(model), "COMMON1")
    _, app_atlas = _korean_app_atlas(title)
    model = cbmd.with_texture(bytes(model), "COMMON1", _banner_atlas(stock, _banner_logo(stock, app_atlas)))
    end = min((offset for offset in offsets if offset > at), default=wav)
    packed = compress(model)
    packed += bytes((end - at - len(packed)) % 32)
    shift = len(packed) - (end - at)
    out = bytearray(data[:at] + packed + data[end:])
    for slot, offset in enumerate(offsets):
        if offset > at:
            struct.pack_into("<I", out, CBMD_REGIONS + 4 * slot, offset + shift)
    struct.pack_into("<I", out, CWAV_OFFSET, wav + shift)
    return bytes(out)
