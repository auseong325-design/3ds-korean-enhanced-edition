"""손글씨 글꼴의 글자 모양에서 획의 가운데 선을 뽑아 펜 획으로 쓴다. docs/SWAPDOODLE.md 7절

일러스트 교환 일기의 안내 편지는 글자 그림이 아니라 펜으로 그은 획(점 목록)이다. 한 사람의 필체로 모든 글자를 고르게 쓰려고,
공개 손글씨 글꼴(SIL OFL)의 글자를 그려 가늘게 깎고(장-수엔 세선화) 그 뼈대를 따라가 획으로 만든다. 글자마다 꼴이 하나이고
크기·기준선·글자 사이는 글꼴의 것이라 줄이 고르다. 글꼴 파일은 workspace/fonts에 둔다(Git 밖). 없으면 쓰는 쪽이 예전 생성기로 넘어간다.

좌표: 글자 꼴은 글꼴 크기(em)를 1로, x는 글자 원점이 0, y는 기준선이 0(아래가 +). line_strokes는 쪽 화소 좌표를 돌려준다.
"""
from __future__ import annotations

import atexit
import json
import math
import os
from functools import lru_cache
from pathlib import Path

from .paths import BUILD, WORKSPACE

FONT = WORKSPACE / "fonts" / "GamjaFlower-Regular.ttf"          # 기본 글꼴. K3EE_PEN_FONT로 바꿀 수 있다
TRACE_VERSION = 2           # 뼈대를 따는 방법이 바뀌면 올린다(글자 꼴 캐시 workspace/build/penfont를 새로 만든다)
RENDER = 96                 # 글자를 그리는 크기(화소). 뼈대는 이 해상도에서 따고 em 단위로 돌려준다
SPUR = 2.1                  # 모양의 끝까지 잰 길이가 획 굵기 절반의 이 배수보다 짧은 곁가지는 세선화가 모서리에서 만든 잔가지로 보고 뗀다
STRAIGHT = 40.0             # 갈림목에서 두 가지를 한 획으로 잇는 꺾임 한도(도)
SMOOTH_EPS = 0.012          # 뼈대의 화소 계단을 펴는 정도(em)
REFERENCE = "가나다라마바사아자차카타파하각난닫랄맘밥삿앙잦을를은는이의에게요일기친구편지그림보내"      # 글자 높이를 재는 글자들(받침 있는 것 포함)

Point = tuple[float, float]


def font_path() -> Path:
    return Path(os.environ.get("K3EE_PEN_FONT") or FONT)


def available() -> bool:
    return font_path().is_file()


@lru_cache(maxsize=4)
def _font(path: str):
    from PIL import ImageFont

    return ImageFont.truetype(path, RENDER)


# ── 세선화 ─────────────────────────────────────────────────────────────────

_RING = ((0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1))       # 위부터 시계 방향(P2…P9)


def _thin(pixels: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """장-수엔 세선화: 모양을 한 화소 굵기의 뼈대로 깎는다."""
    pixels = set(pixels)
    changed = True
    while changed:
        changed = False
        for step in (0, 1):
            drop = []
            for x, y in pixels:
                ring = [(x + dx, y + dy) in pixels for dx, dy in _RING]
                count = sum(ring)
                if not 2 <= count <= 6:
                    continue
                if sum(1 for i in range(8) if not ring[i] and ring[(i + 1) % 8]) != 1:
                    continue
                p2, p4, p6, p8 = ring[0], ring[2], ring[4], ring[6]
                if step == 0:
                    if (p2 and p4 and p6) or (p4 and p6 and p8):
                        continue
                elif (p2 and p4 and p8) or (p2 and p6 and p8):
                    continue
                drop.append((x, y))
            if drop:
                pixels.difference_update(drop)
                changed = True
    return pixels


def _crossings(p, pixels) -> int:
    ring = [(p[0] + dx, p[1] + dy) in pixels for dx, dy in _RING]
    return sum(1 for i in range(8) if not ring[i] and ring[(i + 1) % 8])


def _neighbours(p, pixels):
    return [(p[0] + dx, p[1] + dy) for dx, dy in _RING if (p[0] + dx, p[1] + dy) in pixels]


# ── 뼈대 → 획 ──────────────────────────────────────────────────────────────

def _trace(pixels: set[tuple[int, int]], spur: float = 3.0, shape: set[tuple[int, int]] | None = None) -> list[list[Point]]:
    """뼈대 화소를 따라가 획(화소 좌표의 점 목록)들로 만든다. 갈림목에서는 가장 곧게 이어지는 두 가지를 한 획으로 잇는다."""
    kind = {p: _crossings(p, pixels) for p in pixels}
    nodes = {p for p, c in kind.items() if c != 2}
    cluster: dict[tuple[int, int], int] = {}
    centres: list[Point] = []
    for p in sorted(nodes):                             # 붙어 있는 갈림목 화소는 한 마디로
        if p in cluster:
            continue
        group, stack = [], [p]
        cluster[p] = len(centres)
        while stack:
            q = stack.pop()
            group.append(q)
            for n in _neighbours(q, nodes):
                if n not in cluster:
                    cluster[n] = len(centres)
                    stack.append(n)
        centres.append((sum(q[0] for q in group) / len(group), sum(q[1] for q in group) / len(group)))
    edges: list[tuple[int | None, int | None, list[Point]]] = []      # (마디 a, 마디 b, 길)
    visited: set[tuple[int, int]] = set()
    direct: set[tuple[int, int]] = set()
    for p in sorted(nodes):
        for n in _neighbours(p, pixels):
            if n in nodes:
                a, b = cluster[p], cluster[n]
                if a != b and (min(a, b), max(a, b)) not in direct:
                    direct.add((min(a, b), max(a, b)))
                    edges.append((a, b, [centres[a], centres[b]]))
                continue
            if n in visited:
                continue
            path, prev, cur = [centres[cluster[p]]], p, n
            end = None
            while True:
                visited.add(cur)
                path.append((float(cur[0]), float(cur[1])))
                options = [q for q in _neighbours(cur, pixels) if q != prev and q not in visited]
                # 막 떠난 마디의 화소는 끝으로 치지 않는다(마디 옆을 스쳐 가는 첫 몇 칸)
                stop = [q for q in options if q in nodes and not (len(path) <= 3 and cluster[q] == cluster[p])]
                if stop:
                    stop.sort(key=lambda q: abs(q[0] - cur[0]) + abs(q[1] - cur[1]))
                    end = cluster[stop[0]]
                    path.append(centres[end])
                    break
                options = [q for q in options if q not in nodes]
                if not options:
                    break
                options.sort(key=lambda q: (abs(q[0] - cur[0]) + abs(q[1] - cur[1]), q in _neighbours(prev, pixels)))
                prev, cur = cur, options[0]
            edges.append((cluster[p], end, path))
    for p in sorted(pixels - nodes - visited):          # 마디 없는 고리(ㅇ)
        if p in visited:
            continue
        path, prev, cur = [], None, p
        while cur is not None and cur not in visited:
            visited.add(cur)
            path.append((float(cur[0]), float(cur[1])))
            options = [q for q in _neighbours(cur, pixels) if q != prev and q not in visited and q not in nodes]
            options.sort(key=lambda q: abs(q[0] - cur[0]) + abs(q[1] - cur[1]))
            prev, cur = cur, (options[0] if options else None)
        if len(path) > 2:
            path.append(path[0])
        edges.append((None, None, path))

    def length(path):
        return sum(math.dist(a, b) for a, b in zip(path, path[1:]))

    degree: dict[int, int] = {}
    for a, b, _path in edges:
        for node in (a, b):
            if node is not None:
                degree[node] = degree.get(node, 0) + 1
    def reach(path):                                    # 가지의 끝에서 가던 방향으로 모양의 가장자리까지 남은 길이
        if shape is None or len(path) < 2:
            return 0.0
        (ax, ay), (bx, by) = path[max(0, len(path) - 5)], path[-1]
        norm = math.hypot(bx - ax, by - ay)
        if not norm:
            return 0.0
        ux, uy, far = (bx - ax) / norm, (by - ay) / norm, 0.0
        while far < 40 and (round(bx + ux * (far + 0.5)), round(by + uy * (far + 0.5))) in shape:
            far += 0.5
        return far

    kept = []
    for a, b, path in edges:                            # 갈림목에 붙은 짧은 잔가지를 뗀다(모양의 끝까지 잰 길이로 판정: 짧아도 진짜 획이면 둔다)
        loose_a = a is None or degree.get(a, 0) == 1
        loose_b = b is None or degree.get(b, 0) == 1
        if loose_a != loose_b and length(path) + reach(path if loose_b else path[::-1]) < spur:
            continue
        kept.append((a, b, path))
    edges = kept
    ends: dict[int, list[tuple[int, int]]] = {}         # 마디 → [(가지 번호, 0 = 앞 끝 / 1 = 뒤 끝)]
    for index, (a, b, _path) in enumerate(edges):
        if a is not None:
            ends.setdefault(a, []).append((index, 0))
        if b is not None:
            ends.setdefault(b, []).append((index, 1))

    def heading(index, side):                           # 마디에서 가지 쪽으로 나가는 방향
        path = edges[index][2] if side == 0 else edges[index][2][::-1]
        far = path[min(len(path) - 1, 7)]
        return math.atan2(far[1] - path[0][1], far[0] - path[0][0])

    link: dict[tuple[int, int], tuple[int, int]] = {}
    for node, items in ends.items():
        pairs = []
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                turn = abs(math.degrees(heading(*items[i]) - heading(*items[j]))) % 360
                bend = abs(180 - (turn if turn <= 180 else 360 - turn))
                pairs.append((bend, items[i], items[j]))
        for bend, first, second in sorted(pairs):
            if bend <= STRAIGHT and first not in link and second not in link and first[0] != second[0]:
                link[first], link[second] = second, first
    strokes, used = [], set()
    for start in range(len(edges)):                     # 이어진 가지들을 한 획으로
        if start in used:
            continue
        index, side = start, 0
        while (index, side) in link and link[(index, side)][0] not in (start,):       # 획의 한쪽 끝까지 거슬러 간다
            nxt = link[(index, side)]
            index, side = nxt[0], 1 - nxt[1]
            if index == start:
                break
        path, seen = [], set()
        while index not in seen:
            seen.add(index)
            used.add(index)
            piece = edges[index][2] if side == 0 else edges[index][2][::-1]
            path += piece if not path else piece[1:]
            nxt = link.get((index, 1 - side))
            if nxt is None:
                break
            index, side = nxt
        if len(path) >= 2:
            strokes.append(path)
    return strokes


def _simplify(points: list[Point], eps: float) -> list[Point]:
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = points[a], points[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy)
        far, index = 0.0, -1
        for i in range(a + 1, b):
            px, py = points[i]
            d = abs((px - ax) * dy - (py - ay) * dx) / norm if norm else math.hypot(px - ax, py - ay)
            if d > far:
                far, index = d, i
        if far > eps:
            keep[index] = True
            stack += [(a, index), (index, b)]
    return [q for q, k in zip(points, keep) if k]


def _smooth(points: list[Point], eps: float) -> list[Point]:
    """화소 계단을 걷어 내고 부드러운 선으로(끝점과 닫힌 획은 지킨다)."""
    closed = len(points) > 6 and math.dist(points[0], points[-1]) < 1e-6
    pts = _simplify(points, eps)
    for _ in range(2):
        if len(pts) < 3:
            break
        ring = pts[:-1] if closed else pts
        pairs = list(zip(ring, ring[1:] + ring[:1])) if closed else list(zip(ring, ring[1:]))
        out = []
        for (ax, ay), (bx, by) in pairs:
            out.append((ax * 0.75 + bx * 0.25, ay * 0.75 + by * 0.25))
            out.append((ax * 0.25 + bx * 0.75, ay * 0.25 + by * 0.75))
        pts = (out + [out[0]]) if closed else ([pts[0]] + out + [pts[-1]])
    return pts


def _oriented(stroke: list[Point]) -> list[Point]:
    """획의 방향: 가로로 긴 획은 왼쪽에서, 그 밖에는 위에서 시작한다."""
    (ax, ay), (bx, by) = stroke[0], stroke[-1]
    if math.dist(stroke[0], stroke[-1]) < 1e-6:
        return stroke
    if abs(bx - ax) > abs(by - ay):
        return stroke if ax <= bx else stroke[::-1]
    return stroke if ay <= by else stroke[::-1]


# ── 글자 꼴 ────────────────────────────────────────────────────────────────

_cache: dict[str, dict[str, list]] = {}
_dirty: set[str] = set()


def _cache_file(path: Path) -> Path:
    return BUILD / "penfont" / f"{path.stem}-{RENDER}-v{TRACE_VERSION}.json"


def _load(path: Path) -> dict[str, list]:
    key = str(path)
    if key not in _cache:
        file = _cache_file(path)
        _cache[key] = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    return _cache[key]


@atexit.register
def _save() -> None:
    for key in _dirty:
        file = _cache_file(Path(key))
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(_cache[key], ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def glyph(ch: str, path: Path | None = None) -> tuple[list[list[Point]], float]:
    """글자 하나의 (획들, 나아가는 폭). em 단위, y는 기준선이 0(아래가 +). 글꼴에 없는 글자면 획이 비어 있다."""
    from PIL import Image, ImageDraw

    path = path or font_path()
    table = _load(path)
    if ch in table:
        strokes, advance = table[ch]
        return [[tuple(q) for q in st] for st in strokes], advance
    font = _font(str(path))
    advance = font.getlength(ch) / RENDER
    origin = (RENDER, RENDER * 2)
    canvas = Image.new("L", (RENDER * 3, RENDER * 3), 0)
    ImageDraw.Draw(canvas).text(origin, ch, font=font, fill=255, anchor="ls")
    box = canvas.getbbox()
    strokes: list[list[Point]] = []
    if box and not ch.isspace():
        px = canvas.load()
        pixels = {(x, y) for y in range(box[1], box[3]) for x in range(box[0], box[2]) if px[x, y] >= 128}
        bones = _thin(pixels)
        radius = len(pixels) / (2 * max(1, len(bones)))        # 획 굵기의 절반(넓이 ÷ 뼈대 길이 ÷ 2)
        for stroke in _trace(bones, max(2.5, SPUR * radius), pixels):
            stroke = _oriented(_smooth(stroke, SMOOTH_EPS * RENDER))
            strokes.append([(round((x - origin[0]) / RENDER, 4), round((y - origin[1]) / RENDER, 4)) for x, y in stroke])
        strokes.sort(key=lambda st: (round(min(q[1] for q in st) * 3), min(q[0] for q in st)))       # 대강 위에서 아래, 왼쪽에서 오른쪽
    table[ch] = [strokes, round(advance, 4)]
    _dirty.add(str(path))
    return strokes, advance


@lru_cache(maxsize=8)
def _metrics(path_text: str) -> tuple[float, float]:
    """한글 글자의 (위 끝, 아래 끝). 큰 글자 쪽(위 20%째·아래 80%째)으로 잡아 받침 있는 글자도 줄 높이 안에 든다. em 단위, 기준선이 0."""
    tops, bottoms = [], []
    for ch in REFERENCE:
        strokes, _advance = glyph(ch, Path(path_text))
        ys = [q[1] for st in strokes for q in st]
        if ys:
            tops.append(min(ys))
            bottoms.append(max(ys))
    tops.sort()
    bottoms.sort()
    return tops[len(tops) // 5], bottoms[len(bottoms) * 4 // 5]


SUBSTITUTE = {"…": "...", "‥": "..", "～": "~", "〜": "~", "！": "!", "？": "?"}      # 글꼴에 없을 때 바꿔 쓰는 글자


@lru_cache(maxsize=8)
def _covered(path_text: str) -> frozenset[int]:
    from fontTools.ttLib import TTFont

    return frozenset(TTFont(path_text, lazy=True).getBestCmap())


def has(ch: str, path: Path | None = None) -> bool:
    """글꼴에 그 글자가 있는가(없는 글자는 글꼴이 네모로 그리므로 획으로 판단하지 않는다)."""
    return ch.isspace() or ord(ch) in _covered(str(path or font_path()))


def _spell(text: str, path: Path) -> str:
    """글꼴에 없는 글자를 바꿔 쓸 수 있으면 바꾼다."""
    return "".join(ch if has(ch, path) else SUBSTITUTE.get(ch, ch) for ch in text)


def missing(text: str, path: Path | None = None) -> str:
    """text에서 글꼴로 쓸 수 없는 글자들."""
    path = path or font_path()
    return "".join(sorted({ch for ch in _spell(text, path) if not has(ch, path)}))


GAP = 0.18                  # 글자 사이(한글 글자 높이의 배수). 글꼴의 나아가는 폭 대신 실제 획의 폭 + 이 틈으로 놓는다(손글씨처럼 틈이 고르다)
SPACE = 0.42                # 띄어쓰기 한 칸이 더하는 폭(한글 글자 높이의 배수)


def _placed(text: str, path: Path, gap: float = GAP) -> tuple[list[tuple[list, float]], float]:
    """한 줄의 글자마다 (획들, x 옮김)과 줄 폭. em 단위. 글자는 실제 획의 왼쪽 끝이 제자리에 오게 놓는다."""
    top, bottom = _metrics(str(path))
    body = bottom - top
    items, cursor, pending = [], 0.0, False
    for ch in _spell(text, path):
        strokes, _advance = glyph(ch, path)
        if ch.isspace() or not strokes or not has(ch, path):      # 글꼴에 없는 글자는 띄어쓰기처럼 비워 둔다(빌드가 미리 알린다: missing)
            cursor += SPACE * body
            continue
        xs = [q[0] for st in strokes for q in st]
        if pending:
            cursor += gap * body
        items.append((strokes, cursor - min(xs)))
        cursor += max(xs) - min(xs)
        pending = True
    return items, cursor


def text_width(text: str, path: Path | None = None, gap: float = GAP) -> float:
    """한 줄의 폭(한글 글자 높이를 1로). gap: 글자 사이."""
    path = path or font_path()
    top, bottom = _metrics(str(path))
    return _placed(text, path, gap)[1] / (bottom - top)


def line_strokes(text: str, x: float, y: float, height: float, *, path: Path | None = None, gap: float = GAP) -> list[list[Point]]:
    """한 줄을 (x, y)를 왼쪽 위로, 한글 글자 높이 height 화소로 쓴 획들(소수 화소 좌표). gap: 글자 사이(속 빈 글자는 몸 굵기만큼 더 띄운다)."""
    path = path or font_path()
    top, bottom = _metrics(str(path))
    scale = height / (bottom - top)
    baseline = y + height / 2 - (top + bottom) / 2 * scale      # 글자 높이의 가운데를 줄 가운데에
    items, _width = _placed(text, path, gap)
    return [[(x + (shift + qx) * scale, baseline + qy * scale) for qx, qy in st] for strokes, shift in items for st in strokes]


POINT_EPS = 0.4             # 화소로 옮기기 전에 획을 펴는 정도(쪽 화소). 곧은 획은 두 끝점만 남아 계단 없이 곧게 그어진다
POINT_STEP = 4.0            # 남은 마디가 이보다 길면 고르게 나눈다(재생 속도가 고르게)


def to_points(strokes, eps: float = POINT_EPS, step: float = POINT_STEP) -> list[list[tuple[int, int]]]:
    """소수 좌표의 획을 쪽의 화소 점으로 옮긴다. 촘촘히 찍어 반올림하면 곧은 선이 자글자글해지므로, 꺾이는 곳만 남기고 긴 마디만 나눈다."""
    out = []
    for stroke in strokes:
        if not stroke:
            continue
        closed = len(stroke) > 3 and math.dist(stroke[0], stroke[-1]) < 1e-6
        kept = _simplify(list(stroke), eps)
        if closed and len(kept) < 4:                    # 작은 고리(ㅇ)가 선으로 접히지 않게
            kept = _simplify(list(stroke), eps / 3)
        samples = [kept[0]]
        for (ax, ay), (bx, by) in zip(kept, kept[1:]):
            n = max(1, math.ceil(math.hypot(bx - ax, by - ay) / step))
            samples += [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(1, n + 1)]
        ints: list[tuple[int, int]] = []
        for x, y in samples:
            p = (max(0, min(255, round(x))), max(0, min(255, round(y))))
            if not ints or ints[-1] != p:
                ints.append(p)
        out.append(ints)
    return out
