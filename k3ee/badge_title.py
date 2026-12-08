"""배지 뽑기 센터 타이틀 간판 ｢배지 뽑기 센터｣ (region_USA/model/TitleSt.bch.szs의 색 텍스처와 광택 지도).

영문판 간판(☆Nintendo☆ 꼬리표 + BADGE ARCADE)을 재서 같은 짜임으로 다시 만든다(2026-11-30, docs/SHOP.md 2절 6차).

- 글자: Affinity에서 벡터로 그린 것을 마스크로 받아 쓴다(modules/badge-arcade/title/, 그린 스크립트는 title_logo.affinity.js).
  영문판 서체의 양식을 따른다 — 여섯 자의 위아래 끝이 같고, 끝은 반듯하게 잘리고, 바깥 어깨가 둥글고,
  줄기와 가지가 만나는 곳에 1px 남짓한 이음새가 있다(영문판 B·D·R의 줄기 옆 틈, E의 왼쪽 가운데 홈).
- 빨간 띠: 글자에서 5px 떨어진 등거리선. 영문판처럼 **낱말마다 따로**이고(낱말 사이로 금속과 두 줄이 보인다), 낱말 안에서는 이어진다.
- 금속 테: 글자에서 12.5px 떨어진 등거리선(아래로는 옆면만큼 더). 글자 높이가 같아 위아래가 반듯하고 글자 사이에서만 안으로 들어간다.
  꼬리표는 영문판 윤곽(위 모서리 반지름 18)을 4px 올려 얹는다.
- 금속 색: 영문판에서 잰 선 구성 — 바깥 어두운 선, 오른쪽의 밝은 선, 빨간 띠 둘레의 청회색·분홍 선, 가운데가 밝은 가로 반사.
- ☆Nintendo☆ 인쇄는 영문판 화소를 그대로 옮긴다.

마스크(512×128의 4배)를 받아 Pillow로 재질을 입힌 뒤 줄인다. 같은 입력이면 같은 그림이 나온다.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageMath

from k3ee.paths import ROOT

SIZE = (512, 128)
S = 4                                   # 마스크와 그리는 배율
MASKS = ROOT / "modules" / "badge-arcade" / "title"
MASK_NAMES = ("text", "red0", "red1", "red2", "band")

# ── 배치(512×128 기준) ──────────────────────────────────────────────────────
# 영문판: 글자 높이 31(y 58~89)·획 9, 빨간 띠 6, 금속 테 7~9, 꼬리표 위 끝 y 20, 아래 끝 y 104, 글자 사이 2~3·낱말 사이 13.
# 한글은 자소가 많아 글자를 38로 키우고(획 7~8.5), 그만큼 빨간 띠를 5로 줄이고 꼬리표를 4 올려 아래 끝을 영문판 +2px에 맞춘다
# (화면에서 간판 바로 아래에 건물 위 캐릭터가 있다). 아래 값은 Affinity 스크립트와 같아야 한다(시험이 마스크와 대조한다).
GLYPH_H = 38                            # 여섯 자 모두 같은 높이·같은 기준선
TEXT_TOP = 53
SYLLABLE_GAP, WORD_GAP = 7.5, 14.0
RED = 5.0                               # 글자 → 빨간 띠 바깥
RED_DEPTH = 3.0                         # 빨간 띠의 아래 옆면(어두운 빨강)
RED_SLIVER = 1.0                        # 낱말 안에서 빨간 띠의 폭 2px 미만 실틈은 메운다(｢터｣의 ㅌ과 ㅓ 사이 등)
RED_CLOSE = 5.0                         # 폭 10px 미만으로 좁아지는 깊은 틈을 찾는 반지름
INLET_AREA = 30.0                       # 그 가운데 메울 틈의 최소 넓이(px²). 글자 사이의 뾰족한 홈은 16 이하, 깊은 틈은 36 이상이다
SILVER = 7.5                            # 빨간 띠 → 금속 테 바깥
TAB_SHIFT = -4                          # 영문판 꼬리표(x 176~333, 위 끝 y 20)를 옮기는 양
TAB = (176.0, 20.0 + TAB_SHIFT, 334.0, 70.0)
TAB_RADIUS = 18.0
TAB_FILLET = 2.5


# ── Affinity에서 받은 마스크 ───────────────────────────────────────────────
def import_masks(source: Path) -> None:
    """Affinity가 내보낸 PNG(2048×512, 알파가 모양)를 1비트 마스크로 바꿔 모듈 폴더에 둔다."""
    MASKS.mkdir(parents=True, exist_ok=True)
    for name in MASK_NAMES:
        image = Image.open(Path(source) / f"{name}.png").convert("RGBA")
        if image.size != (SIZE[0] * S, SIZE[1] * S):
            raise ValueError(f"{name}.png 크기가 {image.size}다({SIZE[0] * S}×{SIZE[1] * S}여야 한다)")
        image.getchannel("A").point(lambda v: 255 if v > 127 else 0).convert("1").save(MASKS / f"{name}.png", optimize=True)
    _mask.cache_clear()
    for cached in (layout, shapes, facing, metal):
        cached.cache_clear()


@lru_cache(maxsize=None)
def _mask(name: str) -> Image.Image:
    return Image.open(MASKS / f"{name}.png").convert("L")


def _runs(values, gap: int) -> list[tuple[int, int]]:
    """참인 칸들의 구간 (시작, 끝+1). 이웃한 참인 칸의 번호 차가 gap 이하면 같은 구간이다(gap 1 = 붙어 있는 칸만)."""
    out, start, last = [], None, None
    for index, value in enumerate(values):
        if not value:
            continue
        if start is None:
            start = index
        elif index - last > gap:
            out.append((start, last + 1))
            start = index
        last = index
    if start is not None:
        out.append((start, last + 1))
    return out


@lru_cache(maxsize=1)
def layout() -> dict:
    """글자 마스크에서 읽은 배치: 글자 칸 boxes(x0, y0, x1, y1), 낱말별 글자 번호 words. 512×128 기준 px."""
    text = _mask("text")
    box = text.getbbox()
    columns = text.resize((text.width, 1), Image.BOX).tobytes()
    filled = [value > 0 for value in columns]
    # 글자 안의 자소 사이는 3px, 글자 사이는 6px, 낱말 사이는 14px
    boxes = [(x0 / S, box[1] / S, x1 / S, box[3] / S) for x0, x1 in _runs(filled, round(4.5 * S))]
    words = []
    for x0, x1 in _runs(filled, round(10 * S)):
        words.append([i for i, b in enumerate(boxes) if x0 / S - 0.5 <= b[0] and b[2] <= x1 / S + 0.5])
    return {"boxes": tuple(boxes), "words": tuple(tuple(word) for word in words)}


def boxes() -> tuple:
    return layout()["boxes"]


def text_width() -> float:
    all_boxes = boxes()
    return all_boxes[-1][2] - all_boxes[0][0]


# ── 그리기 도구 ────────────────────────────────────────────────────────────
def _canvas() -> Image.Image:
    return Image.new("L", (SIZE[0] * S, SIZE[1] * S), 0)


def _solid(mask: Image.Image) -> Image.Image:
    """바깥과 이어지지 않은 구멍(글자 세 개의 띠가 만나는 곳에 남는 바늘구멍 등)을 메운다."""
    work = mask.point(lambda v: 255 if v else 0)
    ImageDraw.floodfill(work, (0, 0), 128)
    return work.point(lambda v: 0 if v == 128 else 255)


def _shift(mask: Image.Image, dx: float, dy: float) -> Image.Image:
    out = Image.new(mask.mode, mask.size, 0)
    out.paste(mask, (round(dx * S), round(dy * S)))
    return out


def _union(*masks: Image.Image) -> Image.Image:
    out = masks[0]
    for mask in masks[1:]:
        out = ImageChops.lighter(out, mask)
    return out


def _minus(a: Image.Image, b: Image.Image) -> Image.Image:
    return ImageChops.subtract(a, b)


def _and(a: Image.Image, b: Image.Image) -> Image.Image:
    return ImageChops.darker(a, b)


def _plus_filter(mask: Image.Image, grow: bool) -> Image.Image:
    pick = ImageChops.lighter if grow else ImageChops.darker
    out = mask
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        moved = Image.new("L", mask.size, 0)
        moved.paste(mask, (dx, dy))
        out = pick(out, moved)
    return out


def _morph(mask: Image.Image, pixels: float, grow: bool) -> Image.Image:
    """팔각형에 가까운 원으로 부풀리기/깎기(정사각·십자 걸음을 번갈아). 반지름은 512×128 기준 px."""
    out = mask
    for step in range(round(pixels * S)):
        if step % 2:
            out = _plus_filter(out, grow)
        else:
            out = out.filter(ImageFilter.MaxFilter(3) if grow else ImageFilter.MinFilter(3))
    return out


def _parts(mask: Image.Image):
    """이어진 덩어리마다 (마스크, 512×128 기준 넓이)."""
    work = mask.point(lambda v: 255 if v > 127 else 0)
    while True:
        box = work.getbbox()
        if not box:
            return
        row = work.crop((box[0], box[1], box[2], box[1] + 1)).tobytes()
        ImageDraw.floodfill(work, (box[0] + row.index(255), box[1]), 128)
        part = work.point(lambda v: 255 if v == 128 else 0)
        yield part, part.histogram()[255] / (S * S)
        work = work.point(lambda v: 255 if v == 255 else 0)


def _fill_inlets(mask: Image.Image) -> Image.Image:
    """폭 2·RED_CLOSE 미만으로 좁아지는 깊은 틈을 메운다. 닫기 연산이 함께 메우는 글자 사이의 홈(넓이 INLET_AREA 미만)은 건드리지 않는다."""
    closed = _solid(_morph(_morph(mask, RED_CLOSE, True), RED_CLOSE, False))
    out = mask
    for part, area in _parts(_minus(closed, mask)):
        if area >= INLET_AREA:
            out = _union(out, part)
    return out


def _rounded(box, radius) -> Image.Image:
    mask = _canvas()
    ImageDraw.Draw(mask).rounded_rectangle(tuple(n * S for n in box), radius * S, fill=255)
    return mask


def _box_mask(box) -> Image.Image:
    mask = _canvas()
    ImageDraw.Draw(mask).rectangle(tuple(n * S for n in box), fill=255)
    return mask


def _float(image: Image.Image) -> Image.Image:
    return image.convert("F")


def _strip(points, vertical=False) -> Image.Image:
    """조절점 [(0~1 위치, 값)]을 잇는 한 방향 밝기 띠(F)."""
    length = (SIZE[1] if vertical else SIZE[0]) * S
    line = Image.new("F", (1, length) if vertical else (length, 1))
    values = []
    for i in range(length):
        t = i / (length - 1)
        for (t0, v0), (t1, v1) in zip(points, points[1:]):
            if t <= t1 or (t1, v1) == points[-1]:
                k = min(1.0, max(0.0, (t - t0) / max(1e-9, t1 - t0)))
                k = k * k * (3 - 2 * k)
                values.append(v0 + (v1 - v0) * k)
                break
    line.putdata(values)
    return line.resize((SIZE[0] * S, SIZE[1] * S))


# ── 모양 ───────────────────────────────────────────────────────────────────
@lru_cache(maxsize=1)
def shapes() -> dict:
    """글자·빨간 띠·금속 테 마스크(4배 크기 L)와 금속 테의 바깥에서부터의 깊이 고리."""
    text = _mask("text")
    # 낱말마다 따로 다듬는다(낱말 사이는 떨어진 채로 둔다). 영문판은 글자 사이가 2~3px라 낱말 안의 띠가 늘 이어지지만,
    # 한글은 ｢뽑｣과 ｢기｣의 삐침 사이처럼 띠가 닿지 않는 깊은 틈이 생긴다. 그런 틈만 메우고, 글자 사이의 뾰족한 홈은 그대로 둔다.
    words = []
    for index in range(3):
        word = _solid(_mask(f"red{index}"))
        word = _solid(_morph(_morph(word, RED_SLIVER, True), RED_SLIVER, False))
        words.append(_fill_inlets(word))
    red = _union(*words)
    side = _minus(_shift(red, 0, RED_DEPTH), red)                     # 빨간 띠의 아래 옆면
    line_pink = _morph(red, 1.0, True)
    line_cyan = _morph(red, 2.0, True)
    band = _solid(_mask("band"))
    band = _union(band, _shift(band, 0, RED_DEPTH))
    tab = _rounded(TAB, TAB_RADIUS)
    body = _union(band, tab)
    # 꼬리표 어깨: 꼬리표 옆선과 테 윗선이 만나는 오목한 모서리만 작은 반지름으로 메운다
    closed = _morph(_morph(body, TAB_FILLET, True), TAB_FILLET, False)
    top = TEXT_TOP - RED - SILVER
    shoulders = _union(_box_mask((TAB[0] - 8, top - 8, TAB[0] + 2, top + 2)), _box_mask((TAB[2] - 2, top - 8, TAB[2] + 8, top + 2)))
    silver = _union(body, _and(closed, shoulders))
    inner = [_morph(silver, depth, False) for depth in (1, 2, 3, 5)]
    return {"text": text, "red": red, "words": tuple(words), "side": side, "pink": line_pink, "cyan": line_cyan, "silver": silver,
            "ring0": _minus(silver, inner[0]), "ring1": _minus(inner[0], inner[1]), "ring2": _minus(inner[1], inner[2]),
            "rim": _minus(silver, inner[3]), "core": inner[3]}


def _ops(expression, **images) -> Image.Image:
    return ImageMath.lambda_eval(expression, **images)


@lru_cache(maxsize=4)
def facing(blur: float = 2.5) -> dict:
    """금속 테 화소가 어느 쪽을 보는가(바깥 법선): left·top·right·bottom 가중치(F, 테 가장자리 근처에서 합 1)."""
    silver = shapes()["silver"]
    soft = _float(silver.filter(ImageFilter.GaussianBlur(blur * S)))
    # 마스크는 안쪽이 밝다: (오른쪽 값 − 왼쪽 값)이 +이면 왼쪽이 바깥, (아래 값 − 위 값)이 +이면 위쪽이 바깥
    dx = _ops(lambda a: a["r"] - a["l"], r=_shift(soft, -1, 0), l=_shift(soft, 1, 0))
    dy = _ops(lambda a: a["d"] - a["u"], d=_shift(soft, 0, -1), u=_shift(soft, 0, 1))
    norm = _ops(lambda a: (a["x"] * a["x"] + a["y"] * a["y"]) ** 0.5 + 0.001, x=dx, y=dy)
    nx = _ops(lambda a: a["x"] / a["n"], x=dx, n=norm)
    ny = _ops(lambda a: a["y"] / a["n"], y=dy, n=norm)
    zero = Image.new("F", silver.size, 0.0)

    def positive(value):
        return _ops(lambda a: a["max"](a["v"], a["z"]) ** 2, v=value, z=zero)

    def negative(value):
        return _ops(lambda a: a["max"](a["z"] - a["v"], a["z"]) ** 2, v=value, z=zero)

    return {"left": positive(nx), "right": negative(nx), "top": positive(ny), "bottom": negative(ny)}


def _const(value: float) -> Image.Image:
    return Image.new("F", (SIZE[0] * S, SIZE[1] * S), float(value))


def _by_side(weights: dict, left, top, right, bottom) -> Image.Image:
    """보는 쪽에 따라 값을 섞는다. 값은 숫자 또는 F 그림."""
    values = {name: value if isinstance(value, Image.Image) else _const(value)
              for name, value in (("L", left), ("T", top), ("R", right), ("B", bottom))}
    return _ops(lambda a: (a["wl"] * a["L"] + a["wt"] * a["T"] + a["wr"] * a["R"] + a["wb"] * a["B"])
                / (a["wl"] + a["wt"] + a["wr"] + a["wb"] + 0.0001),
                wl=weights["left"], wt=weights["top"], wr=weights["right"], wb=weights["bottom"], **values)


def _scaled(image: Image.Image, factor: float) -> Image.Image:
    return _ops(lambda a: a["i"] * factor, i=image)


def _put(base: Image.Image, value, mask: Image.Image) -> Image.Image:
    layer = value if isinstance(value, Image.Image) else Image.new(base.mode, base.size, value)
    return Image.composite(layer, base, mask)


# ── 금속 테의 밝기 ─────────────────────────────────────────────────────────
def _span() -> tuple[float, float]:
    all_boxes = boxes()
    return all_boxes[0][0] - RED - SILVER, all_boxes[-1][2] + RED + SILVER


def _sweep(points, vertical=False) -> Image.Image:
    """조절점을 그림 좌표의 밝기 띠로. 가로는 간판 폭(0~1) 기준, 세로는 512×128의 y 기준."""
    if vertical:
        return _strip([(y / SIZE[1], v) for y, v in points], vertical=True)
    x0, x1 = _span()
    return _strip([(0.0, points[0][1])] + [((x0 + u * (x1 - x0)) / SIZE[0], v) for u, v in points] + [(1.0, points[-1][1])])


# 영문판에서 잰 테 가운데 밝기(왼쪽 0 → 오른쪽 1). 위쪽은 꼬리표 밑이 가장 밝고, 아래쪽은 가운데 조금 오른쪽이 흰색에 가깝다.
SWEEP_TOP = [(0.0, 128), (0.05, 140), (0.12, 156), (0.20, 192), (0.24, 232), (0.50, 228), (0.66, 208), (0.76, 192),
             (0.80, 184), (0.90, 172), (1.0, 158)]
SWEEP_BOTTOM = [(0.0, 100), (0.10, 114), (0.18, 136), (0.25, 165), (0.32, 196), (0.43, 216), (0.50, 240), (0.57, 254),
                (0.65, 246), (0.72, 220), (0.80, 204), (0.90, 176), (1.0, 160)]


def _streak(x: float, width: float, slant: float, amount: float) -> Image.Image:
    """꼬리표의 비스듬한 빛줄기(F, ±amount)."""
    mask = _canvas()
    top, bottom = TAB[1], TEXT_TOP
    ImageDraw.Draw(mask).polygon([((x + slant) * S, top * S), ((x + slant + width) * S, top * S),
                                  ((x + width) * S, bottom * S), (x * S, bottom * S)], fill=255)
    return _ops(lambda a: a["m"] * (amount / 255.0), m=_float(mask.filter(ImageFilter.GaussianBlur(3.5 * S))))


@lru_cache(maxsize=1)
def metal() -> Image.Image:
    """금속 테의 회색 값(F). 가운데 밝기 위에, 바깥 3px의 선(보는 쪽마다 다름)을 얹는다."""
    sh = shapes()
    top_y = TEXT_TOP - RED - SILVER + 4
    bottom_y = TEXT_TOP + GLYPH_H + RED + RED_DEPTH + SILVER - 4
    blend = _sweep([(0, 0.0), (top_y, 0.0), (bottom_y, 1.0), (SIZE[1], 1.0)], vertical=True)
    mid = _ops(lambda a: a["t"] + (a["b"] - a["t"]) * a["v"], t=_sweep(SWEEP_TOP), b=_sweep(SWEEP_BOTTOM), v=blend)
    mid = _ops(lambda a: a["m"] + a["s1"] + a["s2"], m=mid, s1=_streak(196, 16, 22, 20), s2=_streak(286, 26, 22, -16))
    w = facing(2.5)
    gray = mid
    gray = _put(gray, _by_side(w, mid, _scaled(mid, 0.90), 250, _scaled(mid, 0.92)), sh["ring2"])
    gray = _put(gray, _by_side(w, 34, _scaled(mid, 0.68), 196, _scaled(mid, 0.78)), sh["ring1"])
    gray = _put(gray, _by_side(w, 125, 55, 42, 17), sh["ring0"])
    return gray


def _rgb(red, green, blue) -> Image.Image:
    return Image.merge("RGB", [channel.convert("L") if channel.mode == "F" else channel for channel in (red, green, blue)])


def _flat(color) -> Image.Image:
    return Image.new("RGB", (SIZE[0] * S, SIZE[1] * S), color)


def _column(stops) -> Image.Image:
    """세로 색 띠(RGB). stops = [(512×128 기준 y, (r, g, b)), …]"""
    return _rgb(*[_sweep([(y, color[i]) for y, color in stops], vertical=True) for i in range(3)])


def title_logo(original: Image.Image, *, keep_tab: bool = True) -> Image.Image:
    """타이틀 간판의 색 텍스처(512×128 RGBA)."""
    sh = shapes()
    text, red = sh["text"], sh["red"]
    gray = metal()
    out = _rgb(gray, gray, gray)
    # 빨간 띠 둘레의 두 줄: 바깥 청회색, 안 분홍(아래쪽은 옆면까지 감싼다)
    cyan = _union(sh["cyan"], _shift(sh["cyan"], 0, RED_DEPTH))
    pink = _union(sh["pink"], _shift(sh["pink"], 0, RED_DEPTH))
    tint = _ops(lambda a: a["g"] * 0.80 + 22, g=gray)
    out = _put(out, _rgb(_scaled(tint, 0.90), _scaled(tint, 1.08), _scaled(tint, 1.08)), cyan)
    out = _put(out, _flat((234, 166, 166)), pink)
    # 빨간 띠: 아래 옆면(어두운 빨강) → 윗면
    out = _put(out, _flat((119, 0, 17)), sh["side"])
    out = _put(out, _flat((153, 17, 17)), _and(sh["side"], _shift(red, 0, 1)))
    out = _put(out, _flat((238, 17, 34)), red)
    out = _put(out, _flat((252, 44, 44)), _minus(red, _shift(red, 1, 1)))
    # 글자: 왼쪽 위 흰 선·오른쪽 아래 어두운 선(빨간 띠 위), 노란 면(아래로 짙어지는 색 + 빗금), 안쪽 모서리
    out = _put(out, _flat((255, 244, 236)), _minus(_shift(text, -1, -1), text))
    out = _put(out, _flat((160, 62, 17)), _minus(_shift(text, 1, 1), text))
    face = _column([(0, (255, 240, 0)), (TEXT_TOP, (255, 240, 0)), (TEXT_TOP + GLYPH_H * 0.45, (252, 222, 8)),
                    (TEXT_TOP + GLYPH_H, (240, 188, 17)), (SIZE[1], (240, 188, 17))])
    stripes = _canvas()
    draw = ImageDraw.Draw(stripes)
    height = SIZE[1] * S
    for x in range(-height, SIZE[0] * S, 7 * S):
        draw.line([(x, height), (x + height, 0)], fill=255, width=3 * S)
    fade = _sweep([(0, 0), (TEXT_TOP + 4, 0), (TEXT_TOP + GLYPH_H, 200), (SIZE[1], 200)], vertical=True).convert("L")
    face = _put(face, _flat((255, 232, 36)), ImageChops.multiply(stripes, fade))     # 아래로 갈수록 또렷한 밝은 빗금
    out = _put(out, face, text)
    out = _put(out, _flat((255, 255, 140)), _minus(text, _shift(text, 1, 1)))
    out = _put(out, _flat((226, 168, 12)), _minus(text, _shift(text, -1, -1)))
    image = out.convert("RGBA")
    image.putalpha(sh["silver"])
    image = image.resize(SIZE, Image.LANCZOS)
    image.putalpha(image.getchannel("A").point(lambda v: 0 if v < 24 else v))
    if keep_tab:
        surface, where = _tab_surface(original)
        image.paste(surface, (0, 0), where)
    return image


TAB_CLEAN_ROW = 48          # 영문판 꼬리표에서 인쇄 아래의 마지막 깨끗한 줄(그 아래는 빨간 띠 둘레 선)


def _tab_surface(original: Image.Image) -> tuple[Image.Image, Image.Image]:
    """영문판 꼬리표의 안쪽 면(결·빛줄기·☆Nintendo☆ 인쇄)을 화소 그대로 옮긴 그림과, 그것을 쓸 자리(L).

    꼬리표 테두리 3px은 새로 그린 금속 선을 쓰고 그 안쪽만 옮긴다. 인쇄 아래로는 영문판의 마지막 깨끗한 줄을 그대로 내려,
    글자 사이 홈까지 꼬리표 면이 이어지게 한다."""
    source = original.convert("RGBA")
    surface = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    left, right = int(TAB[0]), int(TAB[2])
    bottom = TEXT_TOP + 8
    surface.paste(source.crop((left, 0, right, TAB_CLEAN_ROW + 1)), (left, TAB_SHIFT))
    row = source.crop((left, TAB_CLEAN_ROW, right, TAB_CLEAN_ROW + 1))
    surface.paste(row.resize((right - left, bottom - (TAB_CLEAN_ROW + TAB_SHIFT))), (left, TAB_CLEAN_ROW + TAB_SHIFT))
    # 영문판에서 완전히 불투명하고 가장자리에서 3px 넘게 들어간 곳만 믿는다
    solid = source.getchannel("A").point(lambda v: 255 if v == 255 else 0).filter(ImageFilter.MinFilter(7))
    valid = Image.new("L", SIZE, 0)
    valid.paste(solid.crop((left, 0, right, TAB_CLEAN_ROW + 1)), (left, TAB_SHIFT))
    column = solid.crop((left, TAB_CLEAN_ROW, right, TAB_CLEAN_ROW + 1))
    valid.paste(column.resize((right - left, bottom - (TAB_CLEAN_ROW + TAB_SHIFT))), (left, TAB_CLEAN_ROW + TAB_SHIFT))
    sh = shapes()
    cyan = _union(sh["cyan"], _shift(sh["cyan"], 0, RED_DEPTH))
    inside = _minus(_morph(sh["silver"], 3, False), cyan).resize(SIZE, Image.LANCZOS)
    return surface, ImageChops.darker(valid, inside)


def title_gloss(_original: Image.Image) -> Image.Image:
    """타이틀 간판의 광택 지도(512×128, 알파가 값). 영문판처럼 위를 보는 테가 가장 강하고(≈250), 왼쪽은 중간, 오른쪽·아래는 약하다.
    꼬리표 안쪽과 글자 면은 낮고(≈38), 빨간 띠는 0, 빨간 띠 둘레 선과 글자의 왼쪽 위 모서리는 밝다."""
    sh = shapes()
    text, red = sh["text"], sh["red"]
    near, far = facing(2.5), facing(6.0)
    gloss = _const(0)
    gloss = _put(gloss, _const(38), sh["core"])
    gloss = _put(gloss, _by_side(near, 105, 245, 36, 30), sh["rim"])
    gloss = _put(gloss, _by_side(near, 105, 255, 36, 35), sh["ring2"])
    gloss = _put(gloss, _by_side(near, 181, 252, 36, 40), sh["ring1"])
    gloss = _put(gloss, _by_side(near, 152, 210, 20, 17), sh["ring0"])
    cyan = _union(sh["cyan"], _shift(sh["cyan"], 0, RED_DEPTH))
    pink = _union(sh["pink"], _shift(sh["pink"], 0, RED_DEPTH))
    gloss = _put(gloss, _by_side(far, 98, 165, 159, 245), cyan)
    gloss = _put(gloss, _by_side(far, 36, 80, 104, 136), pink)
    gloss = _put(gloss, _const(10), sh["side"])
    gloss = _put(gloss, _const(0), red)
    gloss = _put(gloss, _const(26), _minus(red, _shift(red, 0, 1)))
    gloss = _put(gloss, _const(38), text)
    gloss = _put(gloss, _const(175), _minus(text, _shift(text, 2, 2)))
    gloss = _put(gloss, _const(223), _minus(text, _shift(text, 1, 1)))
    value = _and(gloss.convert("L"), sh["silver"]).resize(SIZE, Image.LANCZOS).point(lambda v: 0 if v < 6 else v)
    image = Image.new("RGBA", SIZE, (255, 255, 255, 0))
    image.putalpha(value)
    return image


if __name__ == "__main__":
    import sys
    import_masks(Path(sys.argv[1]))
    print("마스크:", MASKS, layout())
