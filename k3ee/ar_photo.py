"""동물의 숲·피크민 AR 사진 앱의 글꼴, 문구, 제목 그림."""

from __future__ import annotations

import bisect
import hashlib
import struct
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import bcfnt, mario_photo
from .build import find_extracted
from .cgfx import textures
from .ctrtex import encode
from .lz import compress
from .manual_pics import load, store
from .mario_photo_title import _banner_logo, title_font
from .msbt import read_msbt
from .paths import WORKSPACE
from .swapdoodle_banner import CBMD_REGIONS, CWAV_OFFSET, KOREA_SLOT, _model, read_cbmd
from .titles import lookup


ANIMAL_TITLE = "동물의 숲"
ANIMAL_SOURCE = WORKSPACE / "private/ar-photo-inputs/animal-crossing-ko.png"
ANIMAL_SOURCE_SHA = "7b5ffc62878ad8ef88c05c4dfb96db790de6da2f4d087c4adad374acd1bb7868"
TITLE_ARCHIVE = "LayoutData/TitleLogo.szs"
ANIMAL_TITLE_TEXTURE = "timg/MyTitle.bclim"
PIKMIN_TITLE = "피크민"
PIKMIN_TITLE_TEXTURE = "timg/TmTitle.bclim"
PIKMIN_SOURCE = WORKSPACE / "private/ar-photo-inputs/pikmin-wii-ko.png"
PIKMIN_SOURCE_SHA = "886554cef4be2fb05a985a6c7d05f716c713a81226bbfbb69e26ef1cc84454f3"


# ── 동물의 숲 제목 ──────────────────────────────────────────────────────────────
# 짜임은 일본판 HOME 배너 로고(COMMON 512×256, 화소 단위)를 재서 그대로 따른다. 시작 화면 제목(512×128)은 같은 짜임을 줄여 그린다.
# 윗줄: 흰 글자·사진기를 갈색 등거리 테가 한 덩어리로 두르고(테끼리 닿으면 붙는다), 열매 나무가 첫 낱말 위에 줄기로 서 있다.
# 아랫줄: 둥근 네모 타일(면 + 아래로 비친 짙은 두께), 글자는 흰색이고 그 위쪽으로 두께 색 그림자가 비친다. 타일에 무늬는 없다.
ANIMAL_SUPERSAMPLE = 4
ANIMAL_BROWN = (118, 77, 61)
ANIMAL_OUTLINE = 6.75                     # 흰 부분에서 갈색 테 바깥까지
ANIMAL_CENTER = 256.0                     # 일본판 로고의 가로 가운데(18~494)
ANIMAL_TEXT_BOTTOM = 152.0                # 윗줄 흰 글자 아래 끝(일본판 가나 105~152, 사진기 몸체 아래 151.5)
ANIMAL_TEXT_HEIGHT = 46.0                 # 한글 흰 글자 높이(｢함｣ 기준)
ANIMAL_LETTER_GAP = 5.0                   # 낱말 안 글자 흰 부분 사이
ANIMAL_WORD_GAP = 10.5                    # 낱말과 사진기 흰 부분 사이(일본판 ｢に｣·｢フ｣와 사진기 사이)
# 사진기 흰 몸체(가운데 x = 0): 몸체 ±44.5, 위 90.3·아래 151.5, 네 모서리 45°로 5.25 깎음.
# 위 돌출부: 78.2에서 반폭 11.45, 한 줄에 0.7씩 벌어져 88.0에서 18.3, 몸체 윗변(90.3)에서 22로 번진다(일본판 79·82·86·89행 폭 25·29·35·41).
ANIMAL_CAMERA = {"half": 44.5, "top": 90.3, "bottom": 151.5, "chamfer": 5.25,
                 "bump_top": 78.2, "bump_half_top": 11.45, "bump_mid": 88.0, "bump_half_mid": 18.3, "bump_half_bottom": 22.0,
                 "lens_y": 121.0, "lens_r": 19.0}
# 나무: 일본판 배너에서 화소째 옮긴다. 줄기는 98행부터 곧은 부분만(옆 글자의 테가 들어오는 곳을 뺀다).
ANIMAL_TREE_BOX = (60, 40, 128, 101)      # 관과 곧은 줄기(94~100행)까지
ANIMAL_TREE_TRUNK = (83.4, 101.0)         # 곧은 줄기의 좌우 끝
ANIMAL_TREE_CROWN_ONLY_BELOW = 98         # 이 행부터는 줄기 폭만 옮긴다(옆 글자의 테가 들어오는 곳을 뺀다)
ANIMAL_TREE_TRUNK_KEEP = (81, 104)
ANIMAL_TREE_FOOT = 110.5                  # 일본판에서 줄기가 ｢っ｣의 테에 닿는 높이(관 아래 93에서 17.5)
ANIMAL_TREE_FILLET = 9.0                  # 줄기 밑동이 테로 번지는 둥근 홈의 반지름(일본판 103~111행, 옆으로 10)
ANIMAL_TM_BOX = (478, 155, 498, 167)      # 일본판 ™(｢森｣ 타일 오른쪽 위)
ANIMAL_TM_TILE = (494.3, 168.0)           # 그 타일의 오른쪽 끝·위 끝
ANIMAL_TM_LINE_ROWS = (150, 159)          # ™ 옆 윗줄 테의 오른쪽 끝을 재는 행(일본판 468)
ANIMAL_TM_GAP = 10                        # 윗줄 테 오른쪽 끝에서 ™ 칸 왼쪽까지(일본판 478 - 468)
# 타일: 큰 것 74.3×80(면 아래 끝 242.2, 아래 두께 5.8, 모서리 반지름 7.5), 작은 것(｢の｣) 51×57. 아래 끝을 맞춘다. 사이 11.
ANIMAL_TILE_BIG = {"width": 74.3, "top": 168.0, "bottom": 248.0, "lip": 5.8, "radius": 7.5}
ANIMAL_TILE_SMALL = {"width": 51.0, "top": 192.0, "bottom": 248.9, "lip": 6.3, "radius": 7.5}
ANIMAL_TILE_GAP = 11.0
ANIMAL_GLYPH_SHADOW = 5.5                 # 타일 글자 그림자: 흰 글자를 위로 민 모양, 두께 색
ANIMAL_WHITE = 160                        # 한국어 로고 원본에서 흰 글자로 보는 가장 어두운 채널 값
ANIMAL_GLYPH_SMOOTH = 0.8                 # 원본 그림의 압축 잡티로 울퉁불퉁한 글자 윤곽을 고르는 폭(원본 화소)
# (원본에서 글자를 떼는 범위, 일본판 타일 크기, 면 색, 두께 색, 글자 배율). 색은 일본판 시작 화면 텍스처(RGBA8)의 2·4·5·6번째 타일이다.
ANIMAL_TILES = (
    ((103, 121, 205, 229), ANIMAL_TILE_BIG, (228, 44, 111), (165, 0, 66), 0.75),
    ((216, 122, 317, 229), ANIMAL_TILE_BIG, (44, 104, 178), (0, 68, 135), 0.75),
    ((328, 150, 399, 229), ANIMAL_TILE_SMALL, (246, 164, 0), (196, 115, 0), 0.75),
    ((410, 101, 537, 242), ANIMAL_TILE_BIG, (23, 165, 86), (0, 121, 65), 0.69),
)
ANIMAL_TITLE_SCALE = 0.607                # 일본판 시작 화면 제목 ÷ 배너 로고(291/476, 125/207)
ANIMAL_TITLE_CENTER = (255.5, 63.5)       # 일본판 시작 화면 제목의 가운데
ANIMAL_TITLE_HEIGHT = 126                 # 시작 화면 텍스처(128) 안에 들어갈 높이


def animal_glyphs() -> list[Image.Image]:
    """한국어 로고 원본의 네 글자 흰 부분(가장 어두운 채널 값, 원본 화소). 타일 무늬·그림자는 버린다."""
    if hashlib.sha256(ANIMAL_SOURCE.read_bytes()).hexdigest() != ANIMAL_SOURCE_SHA:
        raise ValueError("동물의 숲 한국어 로고 원본이 다릅니다.")
    with Image.open(ANIMAL_SOURCE) as source:
        source = source.convert("RGBA")
    glyphs = []
    for box, *_ in ANIMAL_TILES:
        crop = source.crop(box)
        level = Image.new("L", crop.size)
        level.putdata([min(r, g, b) if a > 128 else 0 for r, g, b, a in crop.get_flattened_data()])
        x0, y0, x1, y1 = level.point(lambda v: 255 if v > ANIMAL_WHITE else 0).getbbox()
        glyphs.append(level.crop((x0 - 2, y0 - 2, x1 + 2, y1 + 2)))
    return glyphs


def _paint(canvas: Image.Image, mask: Image.Image, color: tuple[int, int, int], at: tuple[int, int] = (0, 0)) -> None:
    layer = Image.new("RGBA", mask.size, color)
    layer.putalpha(mask)
    canvas.alpha_composite(layer, at)


def _disc_offsets(radius: int) -> list[tuple[int, int]]:
    return [(dx, dy) for dy in range(-radius, radius + 1) for dx in range(-radius, radius + 1) if dx * dx + dy * dy <= radius * radius]


def _close(mask: Image.Image, radius: int) -> Image.Image:
    """원판 닫기(팽창 후 침식). 오목한 모서리만 반지름 radius로 메운다."""
    offsets = _disc_offsets(radius)
    pad = 2 * radius + 2
    big = Image.new("L", (mask.width + 2 * pad, mask.height + 2 * pad))
    big.paste(mask, (pad, pad))
    grown = big.copy()
    for dx, dy in offsets:
        grown = ImageChops.lighter(grown, ImageChops.offset(big, dx, dy))
    closed = grown.copy()
    for dx, dy in offsets:
        closed = ImageChops.darker(closed, ImageChops.offset(grown, dx, dy))
    return closed.crop((pad, pad, pad + mask.width, pad + mask.height))


def _ink_box(font: ImageFont.FreeTypeFont, ch: str) -> tuple[int, int, int, int]:
    """글자를 기준선 왼쪽 끝(anchor ls)에 그렸을 때 실제로 칠해지는 범위. getbbox는 진행 폭까지 넣는다."""
    size = font.size
    image = Image.new("L", (3 * size, 3 * size))
    ImageDraw.Draw(image).text((size, 2 * size), ch, font=font, anchor="ls", fill=255)
    x0, y0, x1, y1 = image.point(lambda v: 255 if v >= 128 else 0).getbbox()
    return x0 - size, y0 - 2 * size, x1 - size, y1 - 2 * size


class _PhotoCanvas:
    """배너 화소 단위의 짜임을 unit배로 줄이고 origin만큼 옮겨, ANIMAL_SUPERSAMPLE배로 그린 뒤 줄인다."""

    def __init__(self, size: tuple[int, int], unit: float, origin: tuple[float, float]):
        self.size, self.unit, self.origin = size, unit, origin
        self.ss = ANIMAL_SUPERSAMPLE
        self.image = Image.new("RGBA", (size[0] * self.ss, size[1] * self.ss))

    def x(self, value: float) -> float:
        return (value * self.unit + self.origin[0]) * self.ss

    def y(self, value: float) -> float:
        return (value * self.unit + self.origin[1]) * self.ss

    def length(self, value: float) -> float:
        return value * self.unit * self.ss

    def mask(self) -> Image.Image:
        return Image.new("L", self.image.size)

    def raster(self, piece: Image.Image, left: float, top: float, scale: float = 1.0, into: Image.Image | None = None) -> None:
        """그림 조각을 배너 화소 scale배 크기로 옮긴다. 배너 화소 그대로(배율 1)면 화소째 옮긴다."""
        width, height = round(self.length(piece.width * scale)), round(self.length(piece.height * scale))
        if self.unit * scale == 1:
            scaled = piece.resize((width, height), Image.Resampling.NEAREST)
        else:
            scaled = piece.convert("RGBa").resize((width, height), Image.Resampling.LANCZOS).convert("RGBA")
        (self.image if into is None else into).alpha_composite(scaled, (round(self.x(left)), round(self.y(top))))

    def result(self) -> Image.Image:
        return self.image.convert("RGBa").resize(self.size, Image.Resampling.BOX).convert("RGBA")


def _camera_polygon(canvas: _PhotoCanvas, center: float, dy: float = 0.0) -> list[tuple[float, float]]:
    c = ANIMAL_CAMERA
    half, top, bottom, cut = c["half"], c["top"], c["bottom"], c["chamfer"]
    points = [(-half, top + cut), (-half + cut, top), (-c["bump_half_bottom"], top), (-c["bump_half_mid"], c["bump_mid"]),
              (-c["bump_half_top"], c["bump_top"]), (c["bump_half_top"], c["bump_top"]), (c["bump_half_mid"], c["bump_mid"]),
              (c["bump_half_bottom"], top), (half - cut, top), (half, top + cut),
              (half, bottom - cut), (half - cut, bottom), (-half + cut, bottom), (-half, bottom - cut)]
    return [(canvas.x(center + px), canvas.y(py + dy)) for px, py in points]


def _offset_polygon(draw: ImageDraw.ImageDraw, points: list[tuple[float, float]], radius: float) -> None:
    """다각형을 반지름 radius의 원으로 부풀린 모양(등거리 테)을 그린다."""
    draw.polygon(points, fill=255)
    draw.line(points + [points[0]], fill=255, width=round(2 * radius))
    for px, py in points:
        draw.ellipse((px - radius, py - radius, px + radius, py + radius), fill=255)


def _top_line(canvas: _PhotoCanvas, dy: float = 0.0) -> tuple[Image.Image, Image.Image, list[tuple[str, float]], float]:
    """윗줄 ｢함께 [사진기] 사진｣의 테·흰 부분 마스크, 글자별 흰 부분 왼쪽 끝, 사진기 가운데.
    두 사진 앱의 일본판 윗줄은 같은 그림이고 피크민은 dy(5)만큼 아래에 있다."""
    unit, ss = canvas.unit, canvas.ss
    # 윗줄 글자: ｢함｣의 흰 높이를 맞춘 Black Han Sans. 흰 부분 사이를 정해 둔 간격으로 늘어놓는다.
    probe = _ink_box(title_font(400), "함")
    font_px = ANIMAL_TEXT_HEIGHT / ((probe[3] - probe[1]) / 400)
    font = title_font(round(canvas.length(font_px)))
    words = ("함께", "사진")
    boxes = {ch: _ink_box(font, ch) for ch in "".join(words)}
    widths = {ch: (box[2] - box[0]) / (unit * ss) for ch, box in boxes.items()}
    word_width = [sum(widths[ch] for ch in word) + ANIMAL_LETTER_GAP * (len(word) - 1) for word in words]
    camera_width = 2 * ANIMAL_CAMERA["half"]
    line = word_width[0] + ANIMAL_WORD_GAP + camera_width + ANIMAL_WORD_GAP + word_width[1]
    left = ANIMAL_CENTER - line / 2
    letters = []
    cursor = left
    for index, word in enumerate(words):
        for ch in word:
            letters.append((ch, cursor))
            cursor += widths[ch] + ANIMAL_LETTER_GAP
        cursor += ANIMAL_WORD_GAP - ANIMAL_LETTER_GAP
        if index == 0:
            camera_center = cursor + ANIMAL_CAMERA["half"]
            cursor += camera_width + ANIMAL_WORD_GAP
    baseline = canvas.y(ANIMAL_TEXT_BOTTOM + dy) - max(box[3] for box in boxes.values())

    outline = canvas.mask()
    fill = canvas.mask()
    draw_outline, draw_fill = ImageDraw.Draw(outline), ImageDraw.Draw(fill)
    stroke = round(canvas.length(ANIMAL_OUTLINE))
    for ch, x in letters:
        origin_x = canvas.x(x) - boxes[ch][0]
        draw_outline.text((origin_x, baseline), ch, font=font, anchor="ls", fill=255, stroke_width=stroke, stroke_fill=255)
        draw_fill.text((origin_x, baseline), ch, font=font, anchor="ls", fill=255)
    camera = _camera_polygon(canvas, camera_center, dy)
    _offset_polygon(draw_outline, camera, canvas.length(ANIMAL_OUTLINE))
    draw_fill.polygon(camera, fill=255)
    # 글자 속 구멍(｢ㅎ｣의 ｢ㅇ｣ 등)은 테 색으로 메운다(글꼴의 테는 바깥쪽에만 그려진다).
    outside = outline.point(lambda v: 255 if v >= 128 else 0)
    ImageDraw.floodfill(outside, (0, 0), 128)
    outline = ImageChops.lighter(outline, outside.point(lambda v: 255 if v == 0 else 0))
    return outline, fill, letters, camera_center


def _lens(canvas: _PhotoCanvas, camera_center: float, dy: float, color: tuple[int, int, int]) -> None:
    lens = canvas.mask()
    lx, ly, lr = canvas.x(camera_center), canvas.y(ANIMAL_CAMERA["lens_y"] + dy), canvas.length(ANIMAL_CAMERA["lens_r"])
    ImageDraw.Draw(lens).ellipse((lx - lr, ly - lr, lx + lr, ly + lr), fill=255)
    _paint(canvas.image, lens, color)


def animal_logo(banner_logo: Image.Image, size: tuple[int, int], unit: float = 1.0,
                origin: tuple[float, float] = (0.0, 0.0), trademark: bool = True) -> Image.Image:
    """한국어 ｢함께 [사진기] 사진 / 동물의 숲｣ 로고. banner_logo는 일본판 HOME 배너 로고(나무·™을 옮긴다)."""
    canvas = _PhotoCanvas(size, unit, origin)
    ss = canvas.ss
    outline, fill, letters, camera_center = _top_line(canvas)
    draw_outline = ImageDraw.Draw(outline)

    # 나무: ｢함｣의 ｢ㅎ｣ 꼭지 한가운데에 일본판과 같은 줄기 길이로 세운다(위치는 배너 화소 단위로 맞춰 화소째 옮긴다).
    first_left = round(canvas.x(letters[0][1]))
    first = fill.crop((first_left, 0, round(canvas.x(letters[1][1])), fill.height)).point(lambda v: 255 if v >= 128 else 0)
    top_row = first.getbbox()[1]
    band = first.crop((0, top_row, first.width, top_row + 2 * ss))
    filled = [band.crop((col, 0, col + 1, band.height)).getbbox() is not None for col in range(band.width)]
    start = filled.index(True)
    end = filled.index(False, start) if False in filled[start:] else band.width
    # 맨 윗줄에서 왼쪽 첫 덩어리가 ｢ㅎ｣ 꼭지다(｢ㅏ｣ 윗끝도 같은 높이일 수 있다).
    cap_center = (first_left + (start + end) / 2) / ss
    trunk_center = sum(ANIMAL_TREE_TRUNK) / 2
    dx = round((cap_center / unit - origin[0] / unit) - trunk_center)
    column = round(canvas.x(trunk_center + dx))
    foot = outline.crop((column, 0, column + 1, outline.height)).getbbox()[1] / ss
    foot = (foot - origin[1]) / unit
    dy = round(foot - ANIMAL_TREE_FOOT)

    tree = banner_logo.crop(ANIMAL_TREE_BOX)
    alpha = tree.getchannel("A")
    keep_left, keep_right = (v - ANIMAL_TREE_BOX[0] for v in ANIMAL_TREE_TRUNK_KEEP)
    cut = ANIMAL_TREE_CROWN_ONLY_BELOW - ANIMAL_TREE_BOX[1]
    ImageDraw.Draw(alpha).rectangle((0, cut, keep_left - 1, tree.height), fill=0)
    ImageDraw.Draw(alpha).rectangle((keep_right + 1, cut, tree.width, tree.height), fill=0)
    tree.putalpha(alpha)

    # 줄기를 테까지 잇고, 밑동은 둥근 홈으로 테에 번지게 한다.
    trunk_left, trunk_right = (canvas.x(v + dx) for v in ANIMAL_TREE_TRUNK)
    trunk_top = canvas.y(ANIMAL_TREE_BOX[3] - 1 + dy)
    draw_outline.rectangle((round(trunk_left), round(trunk_top), round(trunk_right) - 1,
                            round(canvas.y(foot + ANIMAL_OUTLINE / 2))), fill=255)
    radius = round(canvas.length(ANIMAL_TREE_FILLET))
    box = (round(trunk_left) - 2 * radius, round(canvas.y(foot)) - 2 * radius,
           round(trunk_right) + 2 * radius, round(canvas.y(foot)) + radius)
    local = outline.crop(box).point(lambda v: 255 if v >= 128 else 0)
    added = ImageChops.subtract(_close(local, radius), local)
    window = Image.new("L", added.size)
    # 둥근 홈은 줄기 양옆 반지름 폭, 테 윗면 위쪽에만 둔다(글자 테 사이의 다른 홈은 메우지 않는다).
    ImageDraw.Draw(window).rectangle((radius - 1, radius - 2, added.width - radius, added.height), fill=255)
    added = ImageChops.multiply(added, window)
    outline.paste(ImageChops.lighter(outline.crop(box), added), box[:2])

    _paint(canvas.image, outline, ANIMAL_BROWN)
    canvas.raster(tree, ANIMAL_TREE_BOX[0] + dx, ANIMAL_TREE_BOX[1] + dy)
    _paint(canvas.image, fill, (255, 255, 255))
    _lens(canvas, camera_center, 0.0, ANIMAL_BROWN)

    # 아랫줄 타일
    glyphs = animal_glyphs()
    total = sum(spec["width"] for _, spec, *_ in ANIMAL_TILES) + ANIMAL_TILE_GAP * (len(ANIMAL_TILES) - 1)
    x = round(ANIMAL_CENTER - total / 2)
    for (_, spec, face, lip, scale), glyph in zip(ANIMAL_TILES, glyphs, strict=True):
        x0, x1 = x, x + spec["width"]
        radius = canvas.length(spec["radius"])
        face_bottom = spec["bottom"] - spec["lip"]
        lip_mask, face_mask = canvas.mask(), canvas.mask()
        ImageDraw.Draw(lip_mask).rounded_rectangle(
            tuple(round(v) for v in (canvas.x(x0), canvas.y(spec["top"] + spec["lip"]), canvas.x(x1), canvas.y(spec["bottom"]))),
            radius=round(radius), fill=255)
        ImageDraw.Draw(face_mask).rounded_rectangle(
            tuple(round(v) for v in (canvas.x(x0), canvas.y(spec["top"]), canvas.x(x1), canvas.y(face_bottom))),
            radius=round(radius), fill=255)
        _paint(canvas.image, lip_mask, lip)
        _paint(canvas.image, face_mask, face)

        factor = canvas.length(scale)
        big = glyph.resize((round(glyph.width * factor), round(glyph.height * factor)), Image.Resampling.BICUBIC)
        big = big.filter(ImageFilter.GaussianBlur(ANIMAL_GLYPH_SMOOTH * factor))
        white = big.point(lambda v: 255 if v > ANIMAL_WHITE else 0)
        gx0, gy0, gx1, gy1 = white.getbbox()
        white = white.crop((gx0, gy0, gx1, gy1))
        shadow = canvas.length(ANIMAL_GLYPH_SHADOW)
        left_px = round(canvas.x((x0 + x1) / 2) - white.width / 2)
        top_px = round(canvas.y((spec["top"] + face_bottom) / 2) - (white.height + shadow) / 2 + shadow)
        glyph_layer = canvas.mask()
        glyph_layer.paste(white, (left_px, top_px))
        shadow_layer = canvas.mask()
        shadow_layer.paste(white, (left_px, round(top_px - shadow)))
        shadow_layer = ImageChops.multiply(ImageChops.subtract(shadow_layer, glyph_layer), face_mask)
        _paint(canvas.image, shadow_layer, lip)
        _paint(canvas.image, ImageChops.multiply(glyph_layer, face_mask), (255, 255, 255))
        last = (x1, spec["top"])
        x = x1 + ANIMAL_TILE_GAP

    # ™: 일본판처럼 마지막 타일 오른쪽 위에 두되, 윗줄이 타일보다 오른쪽으로 더 나가면 윗줄 테에서 일본판만큼 띄운다.
    if trademark:
        rows = [round(canvas.y(v)) for v in ANIMAL_TM_LINE_ROWS]
        line_right = outline.crop((0, rows[0], outline.width, rows[1])).point(lambda v: 255 if v >= 128 else 0).getbbox()[2]
        line_right = (line_right / ss - origin[0]) / unit
        left = max(ANIMAL_TM_BOX[0] + last[0] - ANIMAL_TM_TILE[0], line_right + ANIMAL_TM_GAP)
        canvas.raster(banner_logo.crop(ANIMAL_TM_BOX), round(left), ANIMAL_TM_BOX[1] + round(last[1] - ANIMAL_TM_TILE[1]))
    return canvas.result()


def animal_stock_banner_logo(banner_data: bytes) -> Image.Image:
    """일본판 HOME 배너의 공통 모델 로고(L4 알파 × ETC1 색)."""
    offsets, cwav = read_cbmd(banner_data)
    return _banner_logo(_model(banner_data, offsets, cwav, 0))


def animal_title_logo(banner_data: bytes, size: tuple[int, int]) -> Image.Image:
    """시작 화면 제목 텍스처: 배너와 같은 짜임을 일본판 제목과 같은 배율(넘치면 그만큼 작게)로 가운데에 그린다."""
    stock = animal_stock_banner_logo(banner_data)
    # 높이(나무 끝~타일 아래)로 배율을 정하고, 가로는 배너처럼 글자 줄·타일 줄의 가운데(ANIMAL_CENTER)를 맞춘다.
    # 나무가 첫 글자 왼쪽으로 조금 나가고 ™이 오른쪽에 붙어 있어 전체 테두리 상자의 가운데는 쓰지 않는다.
    full = animal_logo(stock, (512, 256), trademark=False)
    _, y0, _, y1 = full.getchannel("A").point(lambda v: 255 if v > 128 else 0).getbbox()
    unit = min(ANIMAL_TITLE_SCALE, ANIMAL_TITLE_HEIGHT / (y1 - y0))
    origin = (ANIMAL_TITLE_CENTER[0] - unit * ANIMAL_CENTER, ANIMAL_TITLE_CENTER[1] - unit * (y0 + y1) / 2)
    return animal_logo(stock, size, unit, origin)


# ── 피크민 제목 ────────────────────────────────────────────────────────────────
# 짜임은 일본판 HOME 배너 로고(512×256)를 재서 따른다. 시작 화면 제목(512×256)은 같은 짜임을 0.683배로 줄인 것이다(알파로 맞춤).
# 윗줄: 동물의 숲과 같은 그림(사진기 크기·모양 같음)이 5 아래에 있고, 테와 렌즈는 짙은 녹색이다.
# 빨간 피크민 머리(꽃 달린 잎줄기)는 첫 글자 뒤에 숨어 고개를 내민다: 일본판은 ｢い｣의 흰 왼쪽 끝(26)에서 4~48에 밑동이 있고 104행부터 테에 덮인다.
# 아랫줄: Wii 한국판 표지의 꽃 글자 ｢피크민｣을 글자째 떼어(상자로 자르지 않는다) 일본판 글자 높이 75로 맞추고, 잎 테두리 상자가 거의 맞닿게 늘어놓는다.
PIKMIN_GREEN = (58, 99, 58)
PIKMIN_LINE_DY = 5.0
PIKMIN_HEAD_BOX = (14, 40, 117, 104)      # 일본판 머리·꽃(아래 끝은 ｢い｣의 테가 덮기 시작하는 행, 오른쪽은 ｢っ｣의 테 앞까지)
PIKMIN_HEAD_GLYPH_LEFT = 26               # 일본판 첫 글자 ｢い｣의 흰 왼쪽 끝
PIKMIN_HEAD_REACH = 30                    # 머리 밑동을 아래로 이어 테에 닿게 할 때 찾는 깊이
PIKMIN_WORD_BOX = (28, 95, 322, 186)      # 표지에서 ｢피크민｣을 찾는 범위(아래 ｢PIKMIN｣ 앞까지)
PIKMIN_COVER_TM = (305, 174, 316, 182)    # 표지 ™(｢민｣ 잎 오른쪽 아래에 붙은 연두 글씨). 이 칸에서 잎(r<95)보다 밝은 화소를 뺀다.
PIKMIN_LETTER_TOP = 173.0                 # 일본판 ｢クミン｣ 잎 테두리 위·아래 끝
PIKMIN_LETTER_BOTTOM = 248.0
PIKMIN_LETTER_GAP = 1.0                   # 글자 상자 사이(일본판 0~2, 잎 끝은 들쭉날쭉해 실제 틈은 0~5)
PIKMIN_WORD_CENTER = 258.0                # 일본판 ｢ピ｣ 왼쪽 끝(98)~™ 오른쪽 끝(418)의 가운데
PIKMIN_TM_BOX = (403, 174, 418, 182)      # 일본판 ™
PIKMIN_TM_SHIFT = -2                      # ™ 왼쪽 = 마지막 글자 오른쪽 끝 − 2, 위 = 그 글자 윗끝(일본판 ｢ン｣ 405·174)
PIKMIN_TITLE_SCALE = 0.683                # 시작 화면 제목 = 배너 × 0.683 + (80.65, 25.70)
PIKMIN_TITLE_ORIGIN = (80.65, 25.70)
PIKMIN_JP_WORD_BOX = (96, 168, 420, 252)  # 일본판 배너의 꽃 글자 ｢ピクミン｣: 한국어 꽃 글자의 색 기준


def _pikmin_letter(crop: Image.Image, mask: Image.Image) -> Image.Image:
    """mask(한 글자의 잎 테두리 안쪽) 속 화소를 떼어 낸다. 가장자리에 섞인 표지 색은 옆 잎 색으로 바꾼다."""
    width, height = crop.size
    pixels = crop.get_flattened_data()
    green = [min(g - r, g - b) for r, g, b in pixels]
    core = mask.filter(ImageFilter.MinFilter(9))
    nearby = sorted(((dx, dy) for dy in range(-4, 5) for dx in range(-4, 5)),
                    key=lambda pair: pair[0] ** 2 + pair[1] ** 2)
    colors = []
    for index, (rgb, inside, solid) in enumerate(zip(pixels, mask.get_flattened_data(), core.get_flattened_data(), strict=True)):
        r, g, b = rgb
        level = green[index]
        if not inside or (r > 175 and r - g > 41 and b < g * 0.6):
            colors.append((0, 0, 0, 0))
            continue
        opacity = 255 if solid else max(0, min(255, (level - 9) * 9))
        if opacity and not solid:
            # 녹색 윤곽의 부분 투명 화소에 섞인 표지색을 인접한 잎 색으로 바꾼다.
            x, y = index % width, index // width
            for dx, dy in nearby:
                ix, iy = x + dx, y + dy
                neighbor = ix + iy * width
                if 0 <= ix < width and 0 <= iy < height and green[neighbor] >= 35 and pixels[neighbor][1] <= 202:
                    r, g, b = pixels[neighbor]
                    break
        colors.append((r, g, b, opacity))
    result = Image.new("RGBA", crop.size)
    result.putdata(colors)
    return result


def _lab(r: int, g: int, b: int) -> tuple[float, float, float]:
    """sRGB → CIE L*a*b*(D65)."""
    def linear(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    def f(t):
        return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116

    rl, gl, bl = linear(r), linear(g), linear(b)
    fx = f((0.4124564 * rl + 0.3575761 * gl + 0.1804375 * bl) / 0.95047)
    fy = f(0.2126729 * rl + 0.7151522 * gl + 0.0721750 * bl)
    fz = f((0.0193339 * rl + 0.1191920 * gl + 0.9503041 * bl) / 1.08883)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def _srgb(lightness: float, a: float, b: float) -> tuple[int, int, int]:
    """CIE L*a*b*(D65) → sRGB(범위 밖은 자른다)."""
    def finv(t):
        return t ** 3 if t ** 3 > 216 / 24389 else (116 * t - 16) / (24389 / 27)

    def gamma(c):
        c = min(1.0, max(0.0, c))
        return round(255 * (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055))

    fy = (lightness + 16) / 116
    x, y, z = finv(fy + a / 500) * 0.95047, finv(fy), finv(fy - b / 200) * 1.08883
    return (gamma(3.2404542 * x - 1.5371385 * y - 0.4985314 * z),
            gamma(-0.9692660 * x + 1.8760108 * y + 0.0415560 * z),
            gamma(0.0556434 * x - 0.2040259 * y + 1.0572252 * z))


def _pikmin_parts(r: int, g: int, b: int) -> tuple[float, float, float]:
    """꽃 글자 화소가 잎·꽃잎·꽃술(노랑)인 정도. 합은 1이고 경계에서는 부드럽게 넘어간다."""
    leaf = min(1.0, max(0.0, (min(g - r, g - b) - 6) / 12))
    center = min(1.0, max(0.0, (min(r, g) - b - 35) / 20)) * (1 - leaf)
    return leaf, 1 - leaf - center, center


def _quantiles(source: list[float], target: list[float]):
    """source 분포의 값을 같은 순위의 target 분포 값으로 옮기는 함수."""
    source, target = sorted(source), sorted(target)
    last = len(target) - 1

    def move(value: float) -> float:
        rank = (bisect.bisect_left(source, value) + bisect.bisect_right(source, value)) / 2 / len(source)
        position = min(last, max(0.0, rank * len(target) - 0.5))
        low = int(position)
        high = min(last, low + 1)
        return target[low] + (target[high] - target[low]) * (position - low)
    return move


def _pikmin_recolor(letters: list[Image.Image], reference: Image.Image) -> list[Image.Image]:
    """표지 꽃 글자의 색을 일본판 꽃 글자의 색에 맞춘다.

    잎·꽃잎·꽃술마다 L*·a*·b* 분포를 일본판 같은 부분의 분포로 옮긴다(순위가 같은 값으로). 표지는 잎이 청록·흐린 녹색, 꽃잎이 크림색,
    꽃술이 옅은 노랑이고, 일본판은 잎이 짙고 선명한 녹색, 꽃잎이 푸른 기 도는 흰색, 꽃술이 진한 노랑이다.
    분포는 불투명한 화소로 재고, 경계 화소는 _pikmin_parts의 비율로 섞는다."""
    def samples(images):
        parts = ([], [], [])
        for image in images:
            for r, g, b, a in image.get_flattened_data():
                if a >= 250:
                    weights = _pikmin_parts(r, g, b)
                    parts[weights.index(max(weights))].append(_lab(r, g, b))
        return parts

    source, target = samples(letters), samples([reference])
    moves = [[_quantiles([v[k] for v in s], [v[k] for v in t]) for k in range(3)] for s, t in zip(source, target, strict=True)]
    result = []
    for image in letters:
        colors = []
        for r, g, b, a in image.get_flattened_data():
            if not a:
                colors.append((0, 0, 0, 0))
                continue
            lab = _lab(r, g, b)
            mixed = [0.0, 0.0, 0.0]
            for weight, move in zip(_pikmin_parts(r, g, b), moves, strict=True):
                if weight:
                    for k in range(3):
                        mixed[k] += weight * move[k](lab[k])
            colors.append((*_srgb(*mixed), a))
        recolored = Image.new("RGBA", image.size)
        recolored.putdata(colors)
        result.append(recolored)
    return result


def pikmin_letters(reference: Image.Image) -> list[tuple[Image.Image, tuple[int, int]]]:
    """표지의 ｢피｣·｢크｣·｢민｣을 잎 테두리째 떼어 (그림, 표지에서의 왼쪽 위) 목록으로 돌려준다. 글자는 잎 테두리가 서로 떨어져 있어 연결 요소로 나뉜다.
    reference는 일본판 꽃 글자 그림이고 색을 거기에 맞춘다."""
    if hashlib.sha256(PIKMIN_SOURCE.read_bytes()).hexdigest() != PIKMIN_SOURCE_SHA:
        raise ValueError("피크민 Wii 한국판 표지 원본이 다릅니다.")
    with Image.open(PIKMIN_SOURCE) as image:
        source = image.convert("RGB")
    crop = source.crop(PIKMIN_WORD_BOX)
    width, height = crop.size
    pixels = crop.get_flattened_data()
    mask = Image.new("L", crop.size)
    mask.putdata([255 if min(g - r, g - b) > 13 else 0 for r, g, b in pixels])
    # 표지 ™은 ｢민｣의 잎에 붙어 있다: 그 칸에서 잎보다 밝은 연두 화소를 뺀다.
    tm = [v - o for v, o in zip(PIKMIN_COVER_TM, PIKMIN_WORD_BOX[:2] * 2)]
    for y in range(tm[1], tm[3]):
        for x in range(tm[0], tm[2]):
            if pixels[x + y * width][0] > 95:
                mask.putpixel((x, y), 0)
    padded = Image.new("L", (width + 4, height + 4))
    padded.paste(mask, (2, 2))
    padded = padded.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
    ImageDraw.floodfill(padded, (0, 0), 127)
    inside = padded.crop((2, 2, width + 2, height + 2)).point(lambda value: 255 if value != 127 else 0)
    letters = []
    work = inside.copy()
    for y in range(height):
        for x in range(width):
            if work.getpixel((x, y)) != 255:
                continue
            ImageDraw.floodfill(work, (x, y), 100)
            part = work.point(lambda value: 255 if value == 100 else 0)
            work = work.point(lambda value: 50 if value == 100 else value)
            if sum(1 for value in part.get_flattened_data() if value) < 1000:
                continue                  # 잎 끝 부스러기
            letter = _pikmin_letter(crop, part)
            box = letter.getbbox()
            letters.append((letter.crop(box), (box[0] + PIKMIN_WORD_BOX[0], box[1] + PIKMIN_WORD_BOX[1])))
    letters.sort(key=lambda item: item[1][0])
    if len(letters) != 3:
        raise ValueError("피크민 표지에서 글자 셋을 찾지 못했습니다.")
    recolored = _pikmin_recolor([letter for letter, _ in letters], reference)
    return [(letter, at) for letter, (_, at) in zip(recolored, letters, strict=True)]


def pikmin_stock_banner_logo(banner_data: bytes) -> Image.Image:
    """일본판 HOME 배너의 공통 모델 로고."""
    offsets, cwav = read_cbmd(banner_data)
    return _banner_logo(_model(banner_data, offsets, cwav, 0))


def _extend_head(canvas: _PhotoCanvas, head: Image.Image, outline: Image.Image) -> None:
    """머리 밑동(빨강)을 열마다 아래로 이어 윗줄 테 밑까지 닿게 한다. 테가 그 위를 덮으므로 머리는 글자 뒤에서 나온 모양이 된다."""
    ss = canvas.ss
    x0, _, x1, _ = head.getbbox()
    base = round(canvas.y(PIKMIN_HEAD_BOX[3] - 2))
    reach = round(canvas.length(PIKMIN_HEAD_REACH))
    overlap = 2 * ss
    hp, op = head.load(), outline.load()
    for x in range(x0, x1):
        bottom = next((y for y in range(min(head.height, base + 4 * ss) - 1, base - 1, -1) if hp[x, y][3] >= 128), None)
        if bottom is None:
            continue
        r, g, b, _ = hp[x, bottom]
        if r < g + 40:
            continue                          # 빨간 밑동만 잇는다(꽃잎은 그대로)
        hit = next((y for y in range(bottom, min(outline.height, bottom + reach)) if op[x, y] >= 128), None)
        if hit is None:
            continue
        for y in range(bottom + 1, min(head.height, hit + overlap)):
            hp[x, y] = (r, g, b, 255)


def pikmin_logo(banner_logo: Image.Image, size: tuple[int, int], unit: float = 1.0,
                origin: tuple[float, float] = (0.0, 0.0)) -> Image.Image:
    """한국어 ｢함께 [사진기] 사진 / 피크민｣ 로고. banner_logo는 일본판 HOME 배너 로고(피크민 머리·™을 옮긴다)."""
    canvas = _PhotoCanvas(size, unit, origin)
    outline, fill, letters, camera_center = _top_line(canvas, PIKMIN_LINE_DY)

    # 머리: 첫 글자 흰 왼쪽 끝에서 일본판과 같은 자리에 두고, 밑동을 테 밑까지 잇는다(머리 → 테 → 흰 글자 순서로 칠한다).
    dx = round(letters[0][1] - PIKMIN_HEAD_GLYPH_LEFT)
    head = Image.new("RGBA", canvas.image.size)
    canvas.raster(banner_logo.crop(PIKMIN_HEAD_BOX), PIKMIN_HEAD_BOX[0] + dx, PIKMIN_HEAD_BOX[1], into=head)
    _extend_head(canvas, head, outline)
    canvas.image.alpha_composite(head)
    _paint(canvas.image, outline, PIKMIN_GREEN)
    _paint(canvas.image, fill, (255, 255, 255))
    _lens(canvas, camera_center, PIKMIN_LINE_DY, PIKMIN_GREEN)

    # 아랫줄 꽃 글자: 표지에서의 세로 자리를 지키며 일본판 글자 높이로 맞추고, 글자 상자 사이를 PIKMIN_LETTER_GAP으로 늘어놓는다.
    pieces = pikmin_letters(banner_logo.crop(PIKMIN_JP_WORD_BOX))
    heights = sorted(piece.height for piece, _ in pieces)
    scale = (PIKMIN_LETTER_BOTTOM - PIKMIN_LETTER_TOP) / heights[len(heights) // 2]
    bottoms = sorted(at[1] + piece.height for piece, at in pieces)
    reference = bottoms[len(bottoms) // 2]
    tm = banner_logo.crop(PIKMIN_TM_BOX)
    word = sum(piece.width * scale for piece, _ in pieces) + PIKMIN_LETTER_GAP * (len(pieces) - 1)
    left = PIKMIN_WORD_CENTER - (word + PIKMIN_TM_SHIFT + tm.width) / 2
    for piece, (_, source_top) in pieces:
        top = PIKMIN_LETTER_BOTTOM - (reference - source_top) * scale
        canvas.raster(piece, left, top, scale)
        last = (left + piece.width * scale, top)
        left += piece.width * scale + PIKMIN_LETTER_GAP
    canvas.raster(tm, round(last[0] + PIKMIN_TM_SHIFT), round(last[1]))
    return canvas.result()


def pikmin_title_logo(banner_data: bytes, size: tuple[int, int]) -> Image.Image:
    """시작 화면 제목 텍스처: 배너와 같은 짜임을 일본판 제목과 같은 배율·자리로 그린다."""
    return pikmin_logo(pikmin_stock_banner_logo(banner_data), size, PIKMIN_TITLE_SCALE, PIKMIN_TITLE_ORIGIN)


def logo_window(banner_data: bytes) -> tuple[float, float, float, float]:
    """공통 모델의 로고 면이 텍스처에서 보여 주는 범위(텍스처 화소: 왼쪽, 위, 오른쪽, 아래).
    두 사진 앱의 로고 면은 정점 넷짜리 네모이고 세로 UV는 텍스처 폭을 단위로 한다(면의 가로세로 비 27.08:11.65 = 512:220.4,
    실기에서도 36행 위가 잘렸다 — docs/TESTING.md T108). 그래서 512×256 텍스처의 위 35.6행은 화면에 나오지 않는다."""
    offsets, sound_at = read_cbmd(banner_data)
    model = _model(banner_data, offsets, sound_at, 0)
    width, height, *_ = textures(bytearray(model))["COMMON1"]
    for at in range(0, len(model) - 0x40, 4):
        if struct.unpack_from("<I", model, at)[0] != 0x40000002:
            continue
        size, data = struct.unpack_from("<2I", model, at + 0x14)
        stride, count, table = struct.unpack_from("<3I", model, at + 0x24)
        if not (0 < stride <= 64 and 0 < count <= 8 and size == 4 * stride and at + 0x18 + data + size <= len(model)):
            continue
        for index in range(count):
            entry = at + 0x2C + table + 4 * index
            attribute = entry + struct.unpack_from("<I", model, entry)[0]
            usage, = struct.unpack_from("<I", model, attribute + 4)
            kind, number = struct.unpack_from("<2I", model, attribute + 36)
            offset, = struct.unpack_from("<I", model, attribute + 48)
            if (usage, kind, number) != (4, 0x1406, 2):     # 텍스처 좌표 0, float 둘
                continue
            uv = [struct.unpack_from("<2f", model, at + 0x18 + data + vertex * stride + offset) for vertex in range(4)]
            us, vs = [u for u, _ in uv], [v for _, v in uv]
            return min(us) * width, height - max(vs) * width, max(us) * width, height - min(vs) * width
    raise ValueError("배너 공통 모델에서 로고 면을 찾지 못했습니다.")


def _fit_window(banner_data: bytes, logo: Image.Image) -> None:
    left, top, right, bottom = logo_window(banner_data)
    x0, y0, x1, y1 = logo.getchannel("A").getbbox()
    if x0 < left + 1 or y0 < top + 1 or x1 > right - 1 or y1 > bottom - 1:
        raise ValueError(f"배너 로고({x0}, {y0})~({x1}, {y1})가 모델이 보여 주는 범위"
                         f"({left:.1f}, {top:.1f})~({right:.1f}, {bottom:.1f})를 벗어납니다.")


def banner(banner_data: bytes, logo: Image.Image) -> bytes:
    """일본 칸 모델의 로고 텍스처를 logo(텍스처 크기로 자리 잡은 그림)로 바꾼 한국 칸을 더한다."""
    offsets, sound_at = read_cbmd(banner_data)
    if offsets[KOREA_SLOT]:
        raise ValueError("HOME 배너에 이미 한국어 칸이 있습니다.")
    _fit_window(banner_data, logo)
    model = bytearray(_model(banner_data, offsets, sound_at, 9))
    tex = textures(model)
    width, height, *_ = tex["COMMON1"]
    image = logo
    color = Image.new("RGB", image.size, (0, 0, 0))
    color.paste(image.convert("RGB"), mask=image.getchannel("A"))
    for key, plane in (("COMMON1", image.getchannel("A")), ("COMMON2", color)):
        w, h, fmt, start, length = tex[key]
        raw = encode(plane.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert("RGBA"), fmt)
        if plane.size != (w, h) or len(raw) != length:
            raise ValueError(f"배너 제목 텍스처 크기가 다릅니다. {key}")
        model[start:start + length] = raw
    out = bytearray(banner_data[:sound_at])
    out.extend(bytes(-len(out) % 4))
    struct.pack_into("<I", out, CBMD_REGIONS + 4 * KOREA_SLOT, len(out))
    out.extend(compress(bytes(model)))
    out.extend(bytes(-len(out) % 32))
    struct.pack_into("<I", out, CWAV_OFFSET, len(out))
    out.extend(banner_data[sound_at:])
    read_cbmd(out)
    return bytes(out)


def localized_romfs(romfs: Path, name: str, logo_texture: str) -> dict[str, bytes]:
    language = "LocalizedData/JpJapanese"
    out = {}
    table = mario_photo.translations()
    translated = mario_photo.all_labels(table)
    layouts = {}
    fonts = mario_photo._bundle(romfs / language / "LayoutData/Font.szs")
    system = mario_photo.system_font()
    wanted = {font: set() for font in fonts}
    pane_map = dict(mario_photo.PANE_OF)
    if name == PIKMIN_TITLE:
        pane_map["CameraMenu_Home"] = ("CameraMenu", "TxtHomeButton_00")
    for label, (layout_name, pane_name) in pane_map.items():
        if layout_name not in layouts:
            layouts[layout_name] = mario_photo.text_boxes((romfs / "LayoutData" / f"{layout_name}.szs").read_bytes())
        pane = layouts[layout_name][pane_name]
        wanted[pane["font"]].update(map(ord, translated[label].replace("\n", "")))
    for font in ("MessageFont14.bcfnt", "MessageFont18.bcfnt"):
        for label in ("SDCard_03", "SDCard_04", "SDCard_06"):
            wanted[font].update(map(ord, translated[label].replace("\n", "")))
    for font, glyphs in wanted.items():
        fonts[font], report = mario_photo.extend_font(fonts[font], system, glyphs)
        if any("가" <= ch <= "힣" for ch in report["unavailable"]):
            raise ValueError(f"한글 글리프 누락: {font}")
    for label, (layout_name, pane_name) in pane_map.items():
        pane = layouts[layout_name][pane_name]
        font = bcfnt.parse(fonts[pane["font"]])
        lines = translated[label].splitlines()
        if any(mario_photo.line_width(font, line, pane["fsize"][0], system) > pane["w"] for line in lines):
            raise ValueError(f"사진 앱 번역이 글 상자 폭을 넘습니다. {label}")
    out[f"{language}/LayoutData/Font.szs"] = mario_photo._pack(fonts)
    for bundle, changes in table.items():
        path = f"{language}/MessageData/{bundle}.szs"
        stock = mario_photo._bundle(romfs / path)
        if {key: set(read_msbt(data)) for key, data in stock.items()} != {key: set(words) for key, words in changes.items()}:
            raise ValueError(f"순정 사진 앱의 문구 목록과 번역이 다릅니다. {bundle}")
        if bundle == "LayoutMessage":
            changes["TitleLogo.msbt"]["TitleLogo_Nintendo"] = read_msbt(stock["TitleLogo.msbt"])["TitleLogo_Nintendo"]
        out[path] = mario_photo.message_bundle((romfs / path).read_bytes(), changes)
    assets = mario_photo._bundle(romfs / TITLE_ARCHIVE)
    stock, _ = load(assets[logo_texture])
    if name == ANIMAL_TITLE:
        logo = animal_title_logo(_animal_stock_banner(), stock.size)
    else:
        logo = pikmin_title_logo(_pikmin_stock_banner(), stock.size)
        # 일본판 텍스처는 투명한 곳도 녹색 바탕색을 가진다(RGBA4 가장자리 섞임).
        ground = Image.new("RGBA", stock.size, stock.getpixel((0, 0)))
        ground.alpha_composite(logo)
        logo = ground
    assets[logo_texture] = store(assets[logo_texture], logo)
    out[TITLE_ARCHIVE] = mario_photo._pack(assets)
    return out


def animal_romfs(romfs: Path) -> dict[str, bytes]:
    return localized_romfs(romfs, ANIMAL_TITLE, ANIMAL_TITLE_TEXTURE)


def _animal_stock_banner() -> bytes:
    title = lookup("Photos with Animal Crossing", "jpn", "eshop-app")
    return (find_extracted(title, 0) / "exefs" / "banner.bin").read_bytes()


def animal_banner_logo(stock: Image.Image) -> Image.Image:
    """HOME 배너 로고. 한글 ｢함｣이 가나보다 높아 나무가 일본판보다 12행 위(30행)에서 시작하는데, 배너 모델은 텍스처의 위 35.6행을
    보여 주지 않는다(logo_window). 짜임은 그대로 두고 일본판 로고가 차지하는 세로 범위(42~249행)에 들게 전체를 줄인다."""
    solid = lambda image: image.getchannel("A").point(lambda v: 255 if v > 128 else 0).getbbox()
    full = animal_logo(stock, stock.size)
    (_, top, _, bottom), (_, y0, _, y1) = solid(stock), solid(full)
    unit = min(1.0, (bottom - top) / (y1 - y0))
    origin = (ANIMAL_CENTER * (1 - unit), (top + bottom) / 2 - unit * (y0 + y1) / 2)
    return animal_logo(stock, stock.size, unit, origin)


def animal_banner(data: bytes) -> bytes:
    return banner(data, animal_banner_logo(animal_stock_banner_logo(data)))


def pikmin_romfs(romfs: Path) -> dict[str, bytes]:
    return localized_romfs(romfs, PIKMIN_TITLE, PIKMIN_TITLE_TEXTURE)


def _pikmin_stock_banner() -> bytes:
    title = lookup("Photos with Pikmin", "jpn", "eshop-app")
    return (find_extracted(title, 0) / "exefs" / "banner.bin").read_bytes()


def pikmin_banner(data: bytes) -> bytes:
    return banner(data, pikmin_logo(pikmin_stock_banner_logo(data), (512, 256)))
