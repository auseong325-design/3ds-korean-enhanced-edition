"""속이 빈 테두리 글자. 일러스트 교환 일기 레슨 그림 속 의성어(｢おっけー!｣ 같은 큰 글자)를 한국어로 바꿀 때 쓴다.

원본 글자는 펜으로 윤곽만 그린 굵은 글씨다. 같은 모양을 만들려고 글자 하나씩 굵은 한글 글꼴(Noto Sans KR 700)로
크게 그려 기울이고 조금 부풀린 뒤, 그 윤곽(바깥선과 구멍)을 마칭 스퀘어로 따라 펜 획(점 목록)으로 바꾼다.
좌표는 필적과 같은 0~255 칸이다.

글자 정의: [글자, 가운데 x, 가운데 y, 높이, 기울기(도, 시계 반대 방향이 +)]. 높이는 한글 ｢가｣의 높이 기준이라
｢!｣·｢~｣처럼 작은 글자도 같은 글자 크기로 그려진다.
"""
from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFilter

SCALE = 4            # 필적 1칸을 몇 화소로 그려 윤곽을 딸지
BULGE = 0.5          # 부풀리기(필적 칸 단위). 끝이 둥글어져 손으로 그린 테두리 글자에 가까워진다
WEIGHT = 700         # 900이면 30칸 안팎 글자에서 ㅔ·ㅂ의 틈이 막힌다
STEP = 1.6           # 윤곽 위 점 간격(필적 칸). 안내 편지 손글씨와 같다
TOLERANCE = 0.35     # 윤곽을 줄일 때 허용하는 어긋남(필적 칸)

Point = tuple[int, int]

# 마칭 스퀘어: 칸의 네 모서리(왼위 8·오른위 4·오른아래 2·왼아래 1)가 글자 안이면 켠다 → 잇는 변 가운데점 짝.
# 변: T 위·R 오른·B 아래·L 왼. 대각선만 안인 칸(5·10)은 두 모서리를 떼어 놓는다(구멍이 이어 붙지 않게).
_SEGMENTS = {1: ("LB",), 2: ("BR",), 3: ("LR",), 4: ("TR",), 5: ("TR", "LB"), 6: ("TB",), 7: ("TL",),
             8: ("TL",), 9: ("TB",), 10: ("TL", "BR"), 11: ("TR",), 12: ("LR",), 13: ("BR",), 14: ("LB",)}


def _edge(x: int, y: int, side: str) -> tuple[int, int]:
    """칸 (x, y)의 변 가운데점(2배 좌표)."""
    return {"T": (2 * x + 1, 2 * y), "B": (2 * x + 1, 2 * y + 2), "L": (2 * x, 2 * y + 1), "R": (2 * x + 2, 2 * y + 1)}[side]


def contours(mask: Image.Image) -> list[list[tuple[float, float]]]:
    """흑백 그림(L, 128 이상이 안)의 윤곽 고리들(화소 좌표, 닫힌 고리는 첫 점을 끝에 되풀이하지 않는다)."""
    w, h = mask.size
    data = mask.tobytes()
    grid = [[0] * (w + 2)]
    for y in range(h):
        grid.append([0] + [1 if v >= 128 else 0 for v in data[y * w:(y + 1) * w]] + [0])
    grid.append([0] * (w + 2))
    neighbours: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for y in range(h + 1):
        top, bottom = grid[y], grid[y + 1]
        for x in range(w + 1):
            case = top[x] << 3 | top[x + 1] << 2 | bottom[x + 1] << 1 | bottom[x]
            if case == 0 or case == 15:
                continue
            for a, b in _SEGMENTS[case]:
                p, q = _edge(x, y, a), _edge(x, y, b)
                neighbours.setdefault(p, []).append(q)
                neighbours.setdefault(q, []).append(p)
    loops = []
    seen: set[tuple[int, int]] = set()
    for start in neighbours:
        if start in seen:
            continue
        loop = [start]
        seen.add(start)
        previous, current = None, start
        while True:
            options = [n for n in neighbours[current] if n != previous]
            following = options[0] if options else neighbours[current][0]
            if following == start:
                break
            if following in seen:          # 모양이 깨진 고리(없어야 한다)
                break
            loop.append(following)
            seen.add(following)
            previous, current = current, following
        # 2배 좌표 → 화소 좌표(칸 모서리 기준 -1: 둘레에 붙인 빈 줄)
        loops.append([(px / 2 - 1, py / 2 - 1) for px, py in loop])
    return loops


def _simplify(points: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    """더글러스-포이커(열린 선). 양 끝은 남긴다."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (x0, y0), (x1, y1) = points[a], points[b]
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        worst, at = 0.0, -1
        for i in range(a + 1, b):
            px, py = points[i]
            d = abs(dy * (px - x0) - dx * (py - y0)) / length if length else math.hypot(px - x0, py - y0)
            if d > worst:
                worst, at = d, i
        if worst > tolerance and at > 0:
            keep[at] = True
            stack += [(a, at), (at, b)]
    return [p for p, k in zip(points, keep) if k]


def _smooth(loop: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """차이킨 한 번(닫힌 고리): 화소 계단을 누그러뜨린다."""
    out = []
    for i, (x0, y0) in enumerate(loop):
        x1, y1 = loop[(i + 1) % len(loop)]
        out += [(0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1), (0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1)]
    return out


def _resample(loop: list[tuple[float, float]], step: float) -> list[Point]:
    """닫힌 고리를 step 간격의 정수 점으로(끝에 첫 점을 다시 넣어 닫는다)."""
    ring = loop + [loop[0]]
    out: list[Point] = []
    carry = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
        seg = math.hypot(x1 - x0, y1 - y0)
        t = carry
        while t < seg:
            f = t / seg
            p = (min(255, max(0, round(x0 + (x1 - x0) * f))), min(255, max(0, round(y0 + (y1 - y0) * f))))
            if not out or out[-1] != p:
                out.append(p)
            t += step
        carry = t - seg
    if out and out[-1] != out[0]:
        out.append(out[0])
    return out


def _perimeter(loop: list[tuple[float, float]]) -> float:
    return sum(math.hypot(x1 - x0, y1 - y0) for (x0, y0), (x1, y1) in zip(loop, loop[1:] + loop[:1]))


def _font_size(height: float, weight: int) -> int:
    from .badge_pics import font

    probe = 200
    box = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), "가", font=font(probe, weight))
    return max(8, round(probe * height * SCALE / (box[3] - box[1])))


def glyph_mask(ch: str, height: float, angle: float = 0.0, weight: int = WEIGHT, bulge: float = BULGE) -> Image.Image:
    """글자 하나의 모양(L, SCALE배, 잉크 가운데가 그림 가운데)."""
    from .badge_pics import font

    size = _font_size(height, weight)
    canvas = Image.new("L", (size * 3, size * 3), 0)
    draw = ImageDraw.Draw(canvas)
    draw.text((size * 1.5, size * 1.5), ch, font=font(size, weight), fill=255, anchor="mm")
    box = canvas.getbbox()
    if box is None:
        raise ValueError(f"글꼴에 없는 글자: {ch!r}")
    pad = int(bulge * SCALE) + 4
    canvas = canvas.crop((box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad))
    if angle:
        canvas = canvas.rotate(angle, resample=Image.BICUBIC, expand=True)
    if bulge:
        radius = bulge * SCALE
        canvas = canvas.filter(ImageFilter.GaussianBlur(radius)).point(lambda v: 255 if v >= 40 else 0)
    return canvas.point(lambda v: 255 if v >= 128 else 0)


def outline_glyphs(glyphs: list[list], step: float = STEP, tolerance: float = TOLERANCE, weight: int = WEIGHT,
                   bulge: float = BULGE) -> list[list[Point]]:
    """글자 정의 목록 → 펜 획(닫힌 점 목록)들. 글자 차례대로, 글자마다 바깥 윤곽 먼저(큰 것부터)."""
    strokes: list[list[Point]] = []
    for ch, cx, cy, height, *rest in glyphs:
        angle = rest[0] if rest else 0.0
        if ch.isspace():
            continue
        mask = glyph_mask(ch, height, angle, weight, bulge)
        ox, oy = cx - mask.size[0] / SCALE / 2, cy - mask.size[1] / SCALE / 2
        loops = []
        for loop in contours(mask):
            loop = [(ox + x / SCALE, oy + y / SCALE) for x, y in loop]
            if _perimeter(loop) < 4:
                continue
            loop = _smooth(loop)
            loop = _simplify(loop + [loop[0]], tolerance)[:-1]
            if len(loop) >= 3:
                loops.append(loop)
        def area(loop):
            xs, ys = [p[0] for p in loop], [p[1] for p in loop]
            return (max(xs) - min(xs)) * (max(ys) - min(ys))
        for loop in sorted(loops, key=area, reverse=True):
            points = _resample(loop, step)
            if len(points) >= 3:
                strokes.append(points)
    return strokes


# ── 버블 글자(손글씨 뼈대 + 굵은 펜의 윤곽) ──────────────────────────────
# 정발 어느새 교환 일기의 강조 글자(｢어느새 교환 일기｣ ｢엇갈림 통신｣ ｢여기｣ 등)는 손글씨 획을 굵게 그은 모양의 둘레를 다시
# 펜으로 따라 그린 속 빈 글자다(k3ee/swapnote_letter.py로 꺼내 본 것). 같은 방식으로: 손글씨 자모 획(k3ee/handwriting.py,
# 정발 필체)을 굵은 둥근 펜으로 칠한 모양의 윤곽을 따고, 손으로 따라 그린 듯 조금 흔든다.
WOBBLE = 0.0              # 윤곽을 손으로 따라 그린 듯 흔드는 양. 화소에 옮기면 자글자글해 보여 껐다(소유자 지적, 2026-11-30)
PEN_RATIO = 0.13          # 펜 굵기 / 글자 높이(받침이 아래로 내려온 버블 배치 기준)


def _rotate(points, angle: float, center):
    """화면 좌표(y 아래)에서 angle도만큼 돌린다(+가 시계 반대 방향, PIL rotate와 같다)."""
    if not angle:
        return points
    a = math.radians(-angle)
    cx, cy = center
    c, s = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in points]


def _wobble(loop, rng, amount: float):
    """윤곽을 손으로 따라 그린 듯: 점마다 조금 밀고 이웃과 섞는다."""
    pushed = [(x + rng.uniform(-amount, amount), y + rng.uniform(-amount, amount)) for x, y in loop]
    n = len(pushed)
    return [((pushed[i - 1][0] + 2 * pushed[i][0] + pushed[(i + 1) % n][0]) / 4,
             (pushed[i - 1][1] + 2 * pushed[i][1] + pushed[(i + 1) % n][1]) / 4) for i in range(n)]


def bubble_strokes(skeleton: list[list[tuple[float, float]]], pen: float, seed: int = 0, step: float = STEP,
                   tolerance: float = TOLERANCE) -> list[list[Point]]:
    """뼈대 획들(실수 좌표, 0~255)을 굵기 pen의 둥근 펜으로 칠한 모양의 윤곽 → 닫힌 펜 획들(정수 좌표).
    차례는 왼쪽에서 오른쪽(가로 가운데), 같은 자리면 큰 윤곽(바깥) 먼저."""
    import random

    rng = random.Random(seed)
    pts = [p for s in skeleton for p in s]
    if not pts:
        return []
    pad = pen + 4
    x0, y0 = min(p[0] for p in pts) - pad, min(p[1] for p in pts) - pad
    x1, y1 = max(p[0] for p in pts) + pad, max(p[1] for p in pts) + pad
    w, h = int((x1 - x0) * SCALE) + 2, int((y1 - y0) * SCALE) + 2
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    r = pen * SCALE / 2
    for stroke in skeleton:
        q = [((x - x0) * SCALE, (y - y0) * SCALE) for x, y in stroke]
        if len(q) > 1:
            draw.line(q, fill=255, width=max(1, round(2 * r)), joint="curve")
        for px, py in (q[0], q[-1]):
            draw.ellipse((px - r, py - r, px + r, py + r), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(SCALE * 0.5)).point(lambda v: 255 if v >= 128 else 0)
    loops = []
    for loop in contours(mask):
        loop = [(x0 + x / SCALE, y0 + y / SCALE) for x, y in loop]
        if _perimeter(loop) < 5:
            continue
        loop = _smooth(_smooth(loop))
        loop = _simplify(loop + [loop[0]], tolerance)[:-1]
        if len(loop) < 3:
            continue
        loops.append(_wobble(_dense_loop(loop, 2.0), rng, WOBBLE) if WOBBLE else _dense_loop(loop, 2.0))

    def key(loop):
        xs, ys = [p[0] for p in loop], [p[1] for p in loop]
        return (round((min(xs) + max(xs)) / 2 / max(pen * 2, 1)), -(max(xs) - min(xs)) * (max(ys) - min(ys)))

    out = []
    for loop in sorted(loops, key=key):
        points = _resample(loop, step)
        if len(points) >= 3:
            out.append(points)
    return out


def _dense_loop(loop, spacing: float):
    out = []
    ring = loop + [loop[0]]
    for (ax, ay), (bx, by) in zip(ring, ring[1:]):
        n = max(1, int(math.hypot(bx - ax, by - ay) / spacing))
        out += [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n)]
    return out


def bubble_text(lines: list[str], starts: list[tuple[float, float]], height: float, cell: float, *, angle: float = 0.0,
                center=None, seed: int = 0, pen: float | None = None) -> list[list[Point]]:
    """여러 줄 버블 글자: 줄마다 왼쪽 위 starts, 글자 높이 height, 칸 폭 cell(손글씨 write_line과 같은 배치)."""
    from .handwriting import line_strokes

    skeleton = []
    for i, (line, (lx, ly)) in enumerate(zip(lines, starts)):
        skeleton += line_strokes(line, lx, ly, height, cell, seed=seed * 10 + i, wobble=0.25, step=0.6, style="bubble")
    if angle:
        if center is None:
            xs = [p[0] for s in skeleton for p in s]
            ys = [p[1] for s in skeleton for p in s]
            center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        skeleton = [_rotate(s, angle, center) for s in skeleton]
    return bubble_strokes(skeleton, pen if pen is not None else max(2.2, height * PEN_RATIO), seed)


def bubble_glyphs(glyphs: list[list], seed: int = 0) -> list[list[Point]]:
    """글자 정의 [글자, 가운데 x, 가운데 y, 높이, 기울기]마다 버블 글자(레슨 그림의 의성어 자리)."""
    from .handwriting import glyph, line_strokes

    skeleton = []
    for i, (ch, cx, cy, height, *rest) in enumerate(glyphs):
        if ch.isspace():
            continue
        angle = rest[0] if rest else 0.0
        h = height * 0.82                          # 버블의 펜 굵기만큼 바깥이 커지므로 뼈대는 조금 작게
        w = h * glyph(ch, "bubble")[1]
        strokes = line_strokes(ch, cx - w / 2, cy - h / 2, h, h, seed=seed * 100 + i, wobble=0.25, step=0.6, style="bubble")
        skeleton += [_rotate(s, angle, (cx, cy)) for s in strokes]
    pen = max(2.2, sum(g[3] for g in glyphs if not g[0].isspace()) / max(1, sum(1 for g in glyphs if not g[0].isspace())) * PEN_RATIO)
    return bubble_strokes(skeleton, pen, seed)
