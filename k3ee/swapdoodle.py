"""일러스트 교환 일기(일본판 00040000001A2C00 v4176) 한국어 자료 만들기. docs/SWAPDOODLE.md

한국 본체에서 이 앱은 문구를 `lang/JP_English/`에서, 니키의 안내 편지를 `tutorial/JPN/ko/`에서 찾는다(둘 다 원본에 없다).
문구는 module.json의 strings가 만들고, 여기서는 그 밖의 파일을 만든다.

상점 상품(merchandise/JPN/…)과 기본 배포 자료(default/JPN/dstsetting)도 BPK1 묶음이고, 문구는 그 안의
MSBT(MESG1·DSTMSG1·RECMSG1·CATMSG1·PALMSG1 → BPK1 → MSBT)와 색 이름(COLSLT1)에 들어 있다.

니키의 안내 편지(.tut)는 BPK1 묶음이다: 쪽마다 SHEET1(필적)·THUMB2(64×64 JPEG), 끝에 COLSLT1(색)·COMMON1.
쪽 정의(modules/swapdoodle/tutorial/<이름>.json)는 쪽마다 [{"s": [첫 획, 끝 획], "t": "한국어", …}, …]이다.
  s      지울 획 범위(여러 범위면 [[a, b], [c, d]]). 새 글씨는 그 자리(그린 순서도 같은 자리)에 들어간다
  t      쓸 글(줄 바꿈 \\n). 비우면 지우기만 한다
  box    글을 놓을 상자 [x0, y0, x1, y1](없으면 지운 획들의 테두리)
  h      글자 높이를 직접 정할 때.  thick  굵은 펜 여부를 직접 정할 때.  align  "left" | "center"
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

from .paths import ROOT

TUTORIAL_SRC = "tutorial/JPN/ja"
TUTORIAL_DST = "tutorial/JPN/ko"
PAGES = ROOT / "modules" / "swapdoodle" / "tutorial"
COLOR_NAMES = ROOT / "modules" / "swapdoodle" / "strings" / "colors.json"
STORE_TEXT = ROOT / "modules" / "swapdoodle" / "strings" / "store.json"
BUNDLES = ("merchandise/JPN/**/*.itm", "merchandise/JPN/**/*.tri", "merchandise/JPN/dstdatList.bin", "default/JPN/dstsetting")

_RUBY = re.compile(r"<0\.0:[0-9A-Fa-f]*>")        # 후리가나(읽는 법) 태그. 한국어에는 쓰지 않는다
_JAPANESE = re.compile(r"[ぁ-ヺー-ヿ一-鿿]")
_PLACEHOLDER = re.compile(r"COL_ID_\d+$|\(")       # 이름이 정해지지 않은 색 자리
_PRINTF = re.compile(r"%%|%[-+0-9.#]*(?:ll?|z)?[adiufseEgGxXcpo]")

MIN_HEIGHT = 12.0           # 이보다 작으면 한글이 뭉개진다
BUBBLE_MIN_HEIGHT = 18.0    # 테두리(버블) 글자는 이보다 작으면 획 사이가 막힌다
BOLD_THICK_HEIGHT = 40.0    # 굵게 쓴 글씨: (자리에 맞춘 뒤의) 글자 높이가 이만큼이면 굵은 펜, 그보다 작으면 가는 펜으로 한 번 덧긋는다
BUBBLE_THICK_HEIGHT = 64.0  # (예전 생성기) 버블 윤곽을 굵은 펜으로 긋는 최소 글자 높이
BOLD_MIN_HEIGHT = 18.0      # 이보다 작은 글씨는 덧그으면 획이 붙으므로 굵게 하지 않는다(말풍선 속 작은 글씨 등)
HOLLOW_MIN_HEIGHT = 30.0    # 속 빈 글자는 (자리에 맞춘 뒤의) 글자 높이가 이보다 작으면 윤곽 두 줄이 붙어 못 읽는다 → 그 낱말은 굵게 쓴 글씨로
HOLLOW_PEN = 0.115           # 속 빈 글자의 몸 굵기 / 글자 높이
HOLLOW_PEN_MIN = 3.4        # 몸 굵기의 아래 한도(칸): 이보다 가늘면 안쪽이 비지 않는다
GLYPH_PEN = 0.14            # 레슨 그림 의성어의 몸 굵기 / 글자 높이(원본처럼 통통하게)
HOLLOW_LEAD = 1.3           # 속 빈 글자의 줄 간격
EVEN_REACH = 1.6            # 쪽의 보통 글씨 높이를 가운데값에 맞추는 범위(이 배수보다 큰 글씨는 일부러 크게 쓴 것으로 보고 둔다)
PEN_SLACK = 1.15            # 손글씨 글꼴: 세로로는 상자를 이만큼 넘어도 줄이지 않는다(받침 ㄹ 등이 조금 내려온다)
THICK_MIN_HEIGHT = 30.0     # 굵은 펜은 이 높이부터
LEAD = 1.22                 # 줄 간격(글자 높이의 배수)


def stroke_groups(sheet, margin: int = 9) -> list[tuple[int, int]]:
    """이어 그린 가까운 획들을 묶는다(쪽 정의를 쓸 때 보는 단위). (첫 획, 끝 획) 목록."""
    groups: list[list[int]] = []
    box = None
    for index, stroke in enumerate(sheet.strokes):
        if stroke.mark:                 # 점이 아닌 표시는 묶음에 넣지 않는다(번호만 차지한다)
            box = None
            continue
        b = stroke.bbox()
        near = box is not None and sheet.strokes[groups[-1][0]].attr == stroke.attr and not (
            b[0] > box[2] + margin or b[2] < box[0] - margin or b[1] > box[3] + margin or b[3] < box[1] - margin)
        if near:
            groups[-1][1] = index
            box = (min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3]))
        else:
            groups.append([index, index])
            box = b
    return [(a, b) for a, b in groups]


def _ranges(spec: dict) -> list[tuple[int, int]]:
    s = spec["s"]
    return [tuple(s)] if isinstance(s[0], int) else [tuple(r) for r in s]


def layout_text(lines: list[str], box: tuple[float, float, float, float], height: float | None = None,
                align: str = "center") -> tuple[float, float, list[tuple[float, float]]]:
    """(글자 높이, 칸 폭, 줄마다 왼쪽 위 좌표). 상자에 맞게 크기를 고른다."""
    from .handwriting import DESCENT, has_final, text_width

    x0, y0, x1, y1 = box
    n = len(lines)
    widest = max(text_width(line) for line in lines) or 1.0
    descent = DESCENT if has_final(lines[-1]) else 1.0           # 받침이 줄 아래로 조금 내려온다(정발 필체)
    h = height or (y1 - y0) / (descent + (n - 1) * LEAD)
    cell = h * 0.92
    if widest * cell > (x1 - x0):                       # 좁으면 먼저 칸 폭을, 그래도 넘치면 높이도 줄인다
        cell = max((x1 - x0) / widest, h * 0.74)
        if widest * cell > (x1 - x0) and height is None:
            h = (x1 - x0) / widest / 0.74
            cell = h * 0.74
    total = h * (descent + (n - 1) * LEAD)
    top = y0 + ((y1 - y0) - total) / 2
    starts = []
    for i, line in enumerate(lines):
        w = text_width(line) * cell
        left = x0 if align == "left" else x0 + ((x1 - x0) - w) / 2
        starts.append((left, top + i * h * LEAD))
    return h, cell, starts


BUBBLE_LEAD = 1.42          # 버블 글자 줄 간격(받침이 크게 내려오므로)


def layout_bubble(lines: list[str], box, height: float | None = None) -> tuple[float, float, list[tuple[float, float]]]:
    """버블(테두리) 글자의 (글자 높이, 칸 폭, 줄마다 왼쪽 위). 펜 굵기만큼 바깥이 커지는 것까지 상자에 넣는다."""
    from .handwriting import BUBBLE_DESCENT, has_final, text_width
    from .lettering import PEN_RATIO

    x0, y0, x1, y1 = box
    n = len(lines)
    widest = max(text_width(line, "bubble") for line in lines) or 1.0
    descent = BUBBLE_DESCENT if has_final(lines[-1]) else 1.0
    squeeze = 0.92                                                  # 칸 폭 / 글자 높이(정발 버블 글자는 조금 홀쭉하다)
    h = height or min((y1 - y0) / (descent + (n - 1) * BUBBLE_LEAD + PEN_RATIO), (x1 - x0) / (widest * squeeze + PEN_RATIO))
    cell = h * squeeze
    total = h * (descent + (n - 1) * BUBBLE_LEAD)
    top = y0 + ((y1 - y0) - total) / 2
    starts = [(x0 + ((x1 - x0) - text_width(line, "bubble") * cell) / 2, top + i * h * BUBBLE_LEAD) for i, line in enumerate(lines)]
    return h, cell, starts


def _points_box(strokes) -> tuple[float, float, float, float]:
    xs = [p[0] for s in strokes for p in s]
    ys = [p[1] for s in strokes for p in s]
    return min(xs), min(ys), max(xs), max(ys)


def writing_angle(strokes) -> float:
    """획 묶음이 놓인 방향(도, 화면에서 시계 방향이 +). 점들의 주축이다 — 기운 종이에 쓴 낱말의 기울기를 원본에서 읽을 때 쓴다."""
    import math

    pts = [p for s in strokes for p in s]
    mx, my = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    syy = sum((p[1] - my) ** 2 for p in pts)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
    return math.degrees(0.5 * math.atan2(2 * sxy, sxx - syy))


def oriented_box(strokes, angle: float) -> tuple[float, float, float, float]:
    """획 묶음을 제 방향(angle)으로 눕혀 잰 상자: 가운데는 그대로 두고 폭·높이만 그 방향으로 잰 것."""
    import math

    pts = [p for s in strokes for p in s]
    x0, y0, x1, y1 = _points_box(strokes)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    cs, sn = math.cos(math.radians(-angle)), math.sin(math.radians(-angle))
    us = [(x - cx) * cs - (y - cy) * sn for x, y in pts]
    vs = [(x - cx) * sn + (y - cy) * cs for x, y in pts]
    mu, mv = (min(us) + max(us)) / 2, (min(vs) + max(vs)) / 2
    cs, sn = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    cx, cy = cx + mu * cs - mv * sn, cy + mu * sn + mv * cs
    w, h = max(us) - min(us), max(vs) - min(vs)
    return cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2


def fit_scale(strokes, box, angle: float = 0.0, grow: float = 1.0, lying: bool = False, slack: float = 1.0) -> float:
    """획들을 상자에 맞출 때의 배율(fit_strokes가 쓰는 값)."""
    import math

    x0, y0, x1, y1 = _points_box(strokes)
    w, h = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    bw, bh = box[2] - box[0], box[3] - box[1]
    if angle and not lying:                            # 돌린 뒤의 범위가 상자에 들어가게 미리 줄인다(lying: 상자가 이미 눕혀 잰 것)
        c, sn = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
        w, h = w * c + h * sn, w * sn + h * c
    return min(grow, bw / w, bh * slack / h)           # slack: 세로로는 상자를 이만큼 넘어도 줄이지 않는다(받침이 내려오는 손글씨)


def fit_strokes(strokes, box, align: str = "center", angle: float = 0.0, grow: float = 1.0, lying: bool = False, slack: float = 1.0):
    """획들을 상자에 맞춘다: 넘치면 같은 비율로 줄이고(grow > 1이면 그 배율까지 키우기도 한다), 가운데(또는 왼쪽)에 놓고, 가운데를 축으로 angle만큼 돌린다.

    후속작 일본판·영어판의 강조 낱말은 말풍선·종이 안에서 가운데에 놓이고 그 기울기를 따른다 — 글자 폭을 어림한 값이 아니라 실제로 그은 획의 범위로 맞춘다.
    """
    import math

    x0, y0, x1, y1 = _points_box(strokes)
    k = fit_scale(strokes, box, angle, grow, lying, slack)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    tx = box[0] + (x1 - x0) * k / 2 if align == "left" else (box[0] + box[2]) / 2
    ty = (box[1] + box[3]) / 2
    cs, sn = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    out = []
    for stroke in strokes:
        moved = []
        for x, y in stroke:
            dx, dy = (x - cx) * k, (y - cy) * k
            moved.append((tx + dx * cs - dy * sn, ty + dx * sn + dy * cs))
        out.append(moved)
    return out


def _ink(sheet, skip: set[int], margin: float = 2.0):
    """남는 획(그림)이 차지한 자리(256×256, margin만큼 넓힘). 새 글자가 그림에 닿는지 볼 때 쓴다."""
    from PIL import Image, ImageDraw

    img = Image.new("L", (256, 256), 0)
    draw = ImageDraw.Draw(img)
    for index, stroke in enumerate(sheet.strokes):
        if index in skip or not stroke.points:
            continue
        width = round((5 if stroke.thick else 2) + 2 * margin)
        if len(stroke.points) > 1:
            draw.line(stroke.points, fill=255, width=width, joint="curve")
        x, y = stroke.points[0]
        draw.ellipse([x - width / 2, y - width / 2, x + width / 2, y + width / 2], fill=255)
    return img.load()


def _touching(strokes, ink) -> int:
    count = 0
    for stroke in strokes:
        for (ax, ay), (bx, by) in zip(stroke, stroke[1:] or stroke):
            steps = max(1, int(max(abs(bx - ax), abs(by - ay))))
            for i in range(steps + 1):
                x, y = round(ax + (bx - ax) * i / steps), round(ay + (by - ay) * i / steps)
                if 0 <= x < 256 and 0 <= y < 256 and ink[x, y]:
                    count += 1
    return count


def _as_ints(strokes, step: float = 1.5) -> list[list[tuple[int, int]]]:
    """소수 좌표의 획을 화소 점으로 옮긴다. 선을 따라 step 간격으로 점을 찍어(끝점 포함) 점 수가 쪽 용량을 넘지 않게 하고 재생 속도도 고르게 한다."""
    out = []
    for stroke in strokes:
        if not stroke:
            out.append([])
            continue
        samples = [stroke[0]]
        carry = 0.0
        for (ax, ay), (bx, by) in zip(stroke, stroke[1:]):
            length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
            if not length:
                continue
            at = step - carry
            while at <= length:
                samples.append((ax + (bx - ax) * at / length, ay + (by - ay) * at / length))
                at += step
            carry = length - (at - step)
        samples.append(stroke[-1])
        ints: list[tuple[int, int]] = []
        for x, y in samples:
            p = (max(0, min(255, round(x))), max(0, min(255, round(y))))
            if not ints or ints[-1] != p:
                ints.append(p)
        out.append(ints)
    return out


def layout_pen(lines: list[str], box, height: float | None = None, align: str = "center",
               lead: float | None = None, gap: float | None = None) -> tuple[float, list[tuple[float, float]]]:
    """손글씨 글꼴(k3ee/penfont.py)로 쓸 때의 (글자 높이, 줄마다 왼쪽 위 좌표). 글꼴의 실제 폭으로 재서 상자에 맞는 크기를 고른다."""
    from . import penfont

    lead = lead or LEAD
    x0, y0, x1, y1 = box
    n = len(lines)
    widths = [penfont.text_width(line, gap=penfont.GAP if gap is None else gap) for line in lines]
    widest = max(widths) or 1.0
    h = height or min((y1 - y0) / (1 + (n - 1) * lead), (x1 - x0) / widest)
    top = y0 + ((y1 - y0) - h * (1 + (n - 1) * lead)) / 2
    starts = [(x0 if align == "left" else x0 + ((x1 - x0) - w * h) / 2, top + i * h * lead) for i, w in enumerate(widths)]
    return h, starts


def penfont_gap() -> float:
    """속 빈 글자의 글자 사이(한글 글자 높이의 배수): 보통 글씨의 틈 + 바깥으로 커지는 몸 굵기."""
    from . import penfont

    return penfont.GAP + HOLLOW_PEN * 1.25


def pen_emphasis(lines: list[str], box, spec: dict, angle: float = 0.0, lying: bool = False, seed: int = 0):
    """강조 낱말의 (획들, 쓰는 방식, 실제 글자 높이). 방식: "hollow"(속 빈 글자) | "thick"·"double"(굵게 쓴 글씨).

    원판은 강조 낱말을 속 빈 글자로 쓴다. 한글은 획이 많아, 놓을 자리에 맞춘 뒤의 글자 높이가 HOLLOW_MIN_HEIGHT보다 작으면 윤곽 두 줄이 붙어
    읽을 수 없다(원본의 가나·로마자는 된다). 그런 낱말과 정의에 "plain"을 적은 낱말은 굵게 써서 색과 굵기로 강조를 남긴다.
    """
    from . import penfont
    from .lettering import bubble_strokes

    if not spec.get("plain"):
        wide = penfont_gap()                 # 속 빈 글자는 몸 굵기만큼 바깥으로 커지므로 글자 사이를 그만큼 더 띄운다
        h, starts = layout_pen(lines, box, spec.get("h"), "center", HOLLOW_LEAD, wide)
        skeleton = [s for line, (lx, ly) in zip(lines, starts) for s in penfont.line_strokes(line, lx, ly, h, gap=wide)]
        hollow = bubble_strokes(skeleton, max(HOLLOW_PEN_MIN, h * HOLLOW_PEN), seed) if skeleton else []
        if hollow:
            real = h * fit_scale(hollow, box, angle, 1.0, lying, 1.0)
            if real >= HOLLOW_MIN_HEIGHT:
                return hollow, "hollow", real
    h, starts = layout_pen(lines, box, spec.get("h"), "center")
    plain = [s for line, (lx, ly) in zip(lines, starts) for s in penfont.line_strokes(line, lx, ly, h)]
    real = h * fit_scale(plain, box, angle, 1.0, lying, PEN_SLACK) if plain else h
    thick = spec.get("thick", real >= BOLD_THICK_HEIGHT)      # "thick": 눈으로 보고 정한 낱말(획이 적어 굵은 펜이 되는 낱말은 true, 많아 붙는 낱말은 false)
    return plain, ("thick" if thick else "double"), real


def _spec_box(old, spec: dict):
    """쪽 정의 한 항목의 (지운 획의 상자, 놓을 상자, 기울기, 눕혀 잰 상자인가)."""
    boxes = [s.bbox() for s in old]
    old_box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
    box = tuple(spec["box"]) if "box" in spec else old_box
    angle, lying = spec.get("angle", 0.0), False
    if angle == "auto":                      # 지운 일본어 낱말이 놓인 방향과 그 방향으로 잰 자리를 그대로 따른다
        angle = writing_angle([s.points for s in old if s.points])
        box = old_box = oriented_box([s.points for s in old if s.points], angle)
        lying = True
    return old_box, box, angle, lying


def pen_bubble_glyphs(glyphs: list[list], seed: int = 0):
    """글자 정의 [글자, 가운데 x, 가운데 y, 높이, 기울기]마다 손글씨 글꼴의 속 빈 글자(레슨 그림의 의성어 자리).

    글자마다 실제 획의 범위(높이와 폭 가운데 큰 쪽)가 정의의 높이에 차게 키운다 — 원본의 의성어는 글자 하나하나가 제 칸을 가득 채운 굵은 속 빈 글자다.
    """
    from . import penfont
    from .lettering import _rotate, bubble_strokes

    sized = [g[3] for g in glyphs if not g[0].isspace()]
    if not sized:
        return []
    pen = max(HOLLOW_PEN_MIN, sum(sized) / len(sized) * GLYPH_PEN)
    skeleton = []
    for ch, cx, cy, height, *rest in glyphs:
        if ch.isspace():
            continue
        strokes = penfont.line_strokes(ch, 0, 0, 100.0)
        if not strokes:
            continue
        x0, y0, x1, y1 = _points_box(strokes)
        k = max(height - pen, 4.0) / max(y1 - y0, x1 - x0, 1.0)
        moved = [[((x - (x0 + x1) / 2) * k + cx, (y - (y0 + y1) / 2) * k + cy) for x, y in s] for s in strokes]
        skeleton += [_rotate(s, rest[0] if rest else 0.0, (cx, cy)) for s in moved]
    return bubble_strokes(skeleton, pen, seed) if skeleton else []


def rewrite_sheet(sheet, specs: list[dict], seed: int = 0, warn=None):
    """쪽 정의대로 일본어 획을 지우고 한국어 손글씨를 넣은 새 Sheet.

    글씨는 손글씨 글꼴의 글자에서 뽑은 가운데 선으로 쓴다(k3ee/penfont.py — 한 사람의 필체로 모든 글자가 고르다. 글꼴을 받아 두지 않았으면
    예전 생성기). 실제로 그은 획의 범위를 놓을 상자(쪽 정의의 box, 없으면 지운 일본어 획의 범위)의 **가운데**에 맞춘다. 넘치면 같은 비율로 줄이고,
    남은 그림(말풍선 테두리 등)에 닿으면 닿지 않을 때까지 조금씩 줄인다. "angle": "auto"면 지운 일본어 획이 놓인 방향을 따라 기울인다.
    원본이 속 빈 글자로 쓴 강조 낱말("outline")은 같은 필체의 속 빈 글자로 긋고, 그러기에 자리가 작으면 굵게 쓴다.
    """
    from . import penfont
    from .doodle import THICK, Sheet, Stroke

    pen = penfont.available()
    if not pen:
        from .handwriting import write_line

    drop: set[int] = set()
    plans = []
    for number, spec in enumerate(specs):
        indices = [i for a, b in _ranges(spec) for i in range(a, b + 1)]
        if drop & set(indices):
            raise ValueError(f"획 범위가 겹친다: {spec}")
        if max(indices) >= len(sheet.strokes):
            raise ValueError(f"없는 획 번호: {spec}")
        drop |= set(indices)
        plans.append((number, spec, indices))
    ink = _ink(sheet, drop) if pen else None
    even: dict[int, float] = {}              # 쪽 안의 보통 글씨는 같은 크기로: 자리마다 들어가는 높이가 달라도 가운데값보다 크게 쓰지 않는다
    if pen:
        natural = {}
        for number, spec, indices in plans:
            if not spec.get("t") or spec.get("outline") or "h" in spec or "glyphs" in spec:
                continue
            old = [sheet.strokes[i] for i in indices]
            if spec.get("thick", bool(max(old, key=lambda s: len(s.points)).attr & THICK)):
                continue                     # 굵은 펜으로 크게 쓴 제목은 제 크기대로
            box = _spec_box(old, spec)[1]
            natural[number] = layout_pen(spec["t"].split("\n"), box, None, spec.get("align", "center"))[0]
        if len(natural) > 1:
            middle = sorted(natural.values())[len(natural) // 2]
            even = {number: middle for number, h in natural.items() if middle < h <= EVEN_REACH * middle}
    inserts: dict[int, list] = {}
    for number, spec, indices in plans:
        if "glyphs" in spec:                 # 테두리 글자(레슨 그림의 의성어): 같은 필체의 속 빈 글자. 색·굵기는 지운 획의 것
            attr = max((sheet.strokes[i] for i in indices), key=lambda s: len(s.points)).attr
            if pen:
                loops = penfont.to_points(pen_bubble_glyphs(spec["glyphs"], seed + number))
            else:
                from .lettering import bubble_glyphs

                loops = bubble_glyphs(spec["glyphs"], seed + number)
            inserts.setdefault(min(indices), []).extend(Stroke(pts, attr) for pts in loops)
            continue
        text = spec.get("t", "")
        if not text:
            continue
        if pen and penfont.missing(text.replace("\n", "")):         # 조용히 비워 두지 않는다(예전 생성기도 없는 글자는 KeyError)
            raise KeyError(f"손글씨 글꼴에 없는 글자 {penfont.missing(text)!r}: {text!r}")
        old = [sheet.strokes[i] for i in indices]
        old_box, box, angle, lying = _spec_box(old, spec)
        lines = text.split("\n")
        attr = max(old, key=lambda s: len(s.points)).attr
        bold = False
        hollow = False
        if pen and spec.get("outline"):      # 원본이 속 빈 글자로 쓴 강조 낱말
            new, mode, _real = pen_emphasis(lines, box, spec, angle, lying, seed * 1000 + number)
            if mode == "hollow":
                hollow = True
                attr &= ~THICK               # 속 빈 글자의 윤곽은 가는 펜(굵은 펜으로 그으면 두 줄 윤곽이 붙는다)
            else:
                bold = mode
                attr = (attr | THICK) if bold == "thick" else (attr & ~THICK)
        elif pen:
            h, starts = layout_pen(lines, box, spec.get("h") or even.get(number), spec.get("align", "center"))
            new = [s for line, (lx, ly) in zip(lines, starts) for s in penfont.line_strokes(line, lx, ly, h)]
            real = h * fit_scale(new, box, angle, 1.0, lying, PEN_SLACK) if new else h     # 자리에 맞춘 뒤의 글자 높이
            if real < MIN_HEIGHT and warn:
                warn(f"글자가 작다({real:.1f}): {text!r}")
            if spec.get("thick", bool(attr & THICK)):    # 원본이 굵은 펜으로 쓴 글씨: 작으면 굵은 펜으로는 획이 붙으므로 가는 펜으로 덧그어 굵게
                bold = "thick" if real >= BOLD_THICK_HEIGHT else "double" if real >= BOLD_MIN_HEIGHT else False
            attr = (attr | THICK) if bold == "thick" else (attr & ~THICK)
        elif spec.get("outline"):
            from .lettering import bubble_text

            h, cell, starts = layout_bubble(lines, box, spec.get("h"))
            if h < BUBBLE_MIN_HEIGHT and warn:
                warn(f"테두리 글자가 작다({h:.1f}): {text!r}")
            if h < BUBBLE_THICK_HEIGHT:      # 작은 버블을 굵은 펜으로 그으면 윤곽이 뭉쳐 보인다
                attr &= ~THICK
            new = bubble_text(lines, starts, h, cell, seed=seed * 1000 + number)
        else:
            h, cell, starts = layout_text(lines, box, spec.get("h"), spec.get("align", "center"))
            if h < MIN_HEIGHT and warn:
                warn(f"글자가 작다({h:.1f}): {text!r}")
            thick = spec.get("thick", bool(attr & THICK) and h >= THICK_MIN_HEIGHT)
            attr = (attr | THICK) if thick else (attr & ~THICK)
            new = []
            for i, (line, (lx, ly)) in enumerate(zip(lines, starts)):
                new += write_line(line, lx, ly, h, cell, seed=seed * 1000 + number * 10 + i, step=spec.get("step", 1.6))
        if pen:
            new = [s for s in new if s]
            if not new:
                continue
            margin = 0.0 if hollow else 1.0
            target = (max(box[0], 1 + margin), max(box[1], 1 + margin), min(box[2], 254 - margin), min(box[3], 254 - margin))
            slack = 1.0 if hollow else PEN_SLACK
            placed = fit_strokes(new, target, spec.get("align", "center"), angle, 1.0, lying, slack)
            # 남은 그림에 닿으면 가운데를 지키며 조금씩 줄인다. 원본 일본어 글씨가 그림 위에 쓰여 있던 곳(공책 그림 속 낙서 등)은 그만큼은 닿아도 된다
            allowed = _touching([s.points for s in old if s.points], ink) + 3
            if not spec.get("keep") and _touching(_as_ints(placed), ink) > allowed:
                cx, cy = (target[0] + target[2]) / 2, (target[1] + target[3]) / 2
                for step in range(1, 4):               # 가장 작게는 0.82배까지만(더 줄이면 글씨가 뭉개진다)
                    k = 1.0 - 0.06 * step
                    smaller = (cx - (target[2] - target[0]) * k / 2, cy - (target[3] - target[1]) * k / 2,
                               cx + (target[2] - target[0]) * k / 2, cy + (target[3] - target[1]) * k / 2)
                    trial = fit_strokes(new, smaller, "center", angle, 1.0, lying, slack)
                    if _touching(_as_ints(trial), ink) < _touching(_as_ints(placed), ink):
                        placed = trial
                    if _touching(_as_ints(placed), ink) <= allowed:
                        break
                else:
                    if warn and _touching(_as_ints(placed), ink) > allowed + 8:
                        warn(f"글자가 그림에 닿는다: {text!r}")
            px0, py0, px1, py1 = _points_box(placed)             # 쪽 밖으로 나간 만큼은 안으로 민다(세로로 상자를 조금 넘겨 쓴 윗줄 등)
            edge = 4 if attr & THICK else 2
            dx, dy = max(0.0, edge - px0) - max(0.0, px1 - (255 - edge)), max(0.0, edge - py0) - max(0.0, py1 - (255 - edge))
            if dx or dy:
                placed = [[(x + dx, y + dy) for x, y in stroke] for stroke in placed]
            new = penfont.to_points(placed)
            if bold == "double":             # 같은 획을 한 화소 비껴(오른쪽 아래) 한 번 더 그어 굵게: 가로획·세로획이 모두 한 화소씩 굵어진다
                new = [stroke for pts in new for stroke in (pts, [(min(255, x + 1), min(255, y + 1)) for x, y in pts])]
        elif angle:
            new = _as_ints(fit_strokes(new, box, spec.get("align", "center"), angle))
        inserts.setdefault(min(indices), []).extend(Stroke(pts, attr) for pts in new if pts)
    out = Sheet([], sheet.head)
    for index, stroke in enumerate(sheet.strokes):
        if index in inserts:
            out.strokes += inserts[index]
        if index not in drop:
            out.strokes.append(stroke)
    return out


def thumbnail(sheet, original: bytes) -> bytes:
    """쪽의 미리 보기(JPEG). 원본과 같은 크기로 다시 그린다."""
    from PIL import Image

    from .doodle import render

    old = Image.open(io.BytesIO(original))
    img = render(sheet, 2).resize(old.size, Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def sheet_palette(colors: bytes) -> dict[int, tuple[int, int, int]]:
    """필적의 색 칸 번호 → RGB. 레슨(.lsn)에서는 COLSLT1의 차례가 곧 칸 번호다(원본 미리 보기 색과 맞춰 봄)."""
    from .doodle import read_colors

    out = {}
    for index, color in enumerate(read_colors(colors)):
        v = color.rgba4444
        out[index] = ((v >> 12 & 0xF) * 17, (v >> 8 & 0xF) * 17, (v >> 4 & 0xF) * 17)
    return out


def patch_thumbnail(original: bytes, removed: list, added: list, palette: dict[int, tuple[int, int, int]]) -> bytes:
    """미리 보기(JPEG)에서 지운 획 자리를 바탕색으로 덮고 새 획을 그린다. 그 밖의 화소는 원본 그대로 둔다
    (레슨 미리 보기는 편지지 무늬·실제 색으로 그려져 있어 필적만으로 다시 그리면 달라진다). 필적 256칸 = 미리 보기 전체."""
    from PIL import Image, ImageDraw

    old = Image.open(io.BytesIO(original)).convert("RGB")
    w, h = old.size
    sx, sy = w / 256, h / 256
    # 바탕색: 지운 획 둘레의 밝은 화소 평균
    xs = [x for s in removed for x, _ in s.points]
    ys = [y for s in removed for _, y in s.points]
    region = old.crop((int(min(xs) * sx), int(min(ys) * sy), int(max(xs) * sx) + 1, int(max(ys) * sy) + 1))
    pixels = region.get_flattened_data() if hasattr(region, "get_flattened_data") else region.getdata()
    bright = [p for p in pixels if sum(p) >= 3 * 200] or [(248, 248, 248)]
    background = tuple(sum(p[i] for p in bright) // len(bright) for i in range(3))
    big = old.resize((256, 256), Image.BICUBIC)
    mask = Image.new("L", (256, 256), 0)
    draw, mark = ImageDraw.Draw(big), ImageDraw.Draw(mask)
    for stroke in removed:
        if len(stroke.points) > 1:
            draw.line(stroke.points, fill=background, width=14, joint="curve")
            mark.line(stroke.points, fill=255, width=16)
    for stroke in added:
        color = palette.get(stroke.color, (48, 48, 48))
        draw.line(stroke.points, fill=color, width=5 if stroke.thick else 4, joint="curve")
        mark.line(stroke.points, fill=255, width=8)
    small = big.resize((w, h), Image.LANCZOS)
    covered = mask.resize((w, h), Image.BILINEAR).point(lambda v: 255 if v else 0)
    buf = io.BytesIO()
    Image.composite(small, old, covered).save(buf, "JPEG", quality=90)
    return buf.getvalue()


def korean_lesson(raw: bytes, specs: list[dict], warn=None) -> bytes:
    """DLC 레슨 한 개(.lsn)의 그림 속 글자를 정의(spec: s 지울 획, glyphs 테두리 글자)대로 바꾸고 미리 보기를 고친다.
    단계 구분 표시(0xF)는 그대로라 새 획은 지운 획과 같은 단계에 들어간다."""
    from .bpk import MAGIC, Block, build_bpk, read_bpk
    from .doodle import read_sheet, write_sheet

    blocks, head = read_bpk(raw)
    names = [b.name for b in blocks]
    if names.count("SHEET1") != 1 or names.count("THUMB2") != 1:
        raise ValueError(f"레슨 형식이 예상과 다름: {names}")
    sheet = read_sheet(blocks[names.index("SHEET1")].data)
    new = rewrite_sheet(sheet, specs, 0, warn)
    kept = {id(s) for s in new.strokes}
    removed = [s for s in sheet.strokes if id(s) not in kept and not s.mark]
    original = {id(s) for s in sheet.strokes}
    added = [s for s in new.strokes if id(s) not in original]
    palette = sheet_palette(blocks[names.index("COLSLT1")].data) if "COLSLT1" in names else {}
    out = []
    for block in blocks:
        if block.name == "SHEET1":
            block = Block(block.name, write_sheet(new))
        elif block.name == "THUMB2":
            block = Block(block.name, patch_thumbnail(block.data, removed, added, palette))
        out.append(block)
    return build_bpk(out, head, pack=raw[:4] != MAGIC)


def korean_letter(raw: bytes, pages: dict[str, list[dict]], seed: int = 0, warn=None, photo: list[dict] | None = None) -> bytes:
    """안내 편지 한 통(.tut)을 쪽 정의대로 한국어로 바꾼다. pages: {"1": [...], "2": [...]}(쪽 번호는 1부터).
    photo는 붙은 화면 사진(PHOTO1)의 글자를 바꾸는 정의(k3ee/swapdoodle_pics.py)."""
    from .bpk import Block, build_bpk, read_bpk
    from .doodle import read_colors, read_sheet, rename_colors, write_sheet

    blocks, head = read_bpk(raw)
    names = color_names()
    out: list[Block] = []
    page = 0
    last_sheet = None
    for block in blocks:
        if block.name == "SHEET1":
            page += 1
            sheet = read_sheet(block.data)
            specs = pages.get(str(page), [])
            if specs:
                sheet = rewrite_sheet(sheet, specs, seed * 10 + page, warn)
                last_sheet = sheet
                out.append(Block(block.name, write_sheet(sheet)))
                continue
            last_sheet = None
        elif block.name == "THUMB2" and last_sheet is not None:
            out.append(Block(block.name, thumbnail(last_sheet, block.data)))
            last_sheet = None
            continue
        elif block.name == "COLSLT1":
            out.append(Block(block.name, korean_colors(block.data, names, warn)))
            continue
        elif block.name == "PHOTO1" and photo:
            from .swapdoodle_pics import korean_photo

            out.append(Block(block.name, korean_photo(block.data, photo)))
            continue
        elif block.name == "GAMICN1":
            out.append(Block(block.name, korean_game_icon(block.data, store_text(), warn)))
            continue
        out.append(block)
    return build_bpk(out, head)


GAME_NAME_SLOT = 0x80       # GICNAM1: 언어 12개(SMDH와 같은 순서)의 이름 칸
KOREAN_SLOT = 7


def korean_game_icon(raw: bytes, table: dict[str, str], warn=None) -> bytes:
    """편지에 붙은 게임 이미지(GAMICN1)의 소프트 이름에서 비어 있는("---") 한국어 칸을 채운다."""
    from .bpk import Block, build_bpk, read_bpk

    blocks, head = read_bpk(raw)
    out = []
    for block in blocks:
        data = block.data
        if block.name == "GICNAM1":
            japanese = data[:GAME_NAME_SLOT].decode("utf-16-le").split("\0")[0]
            if japanese in table:
                name = table[japanese].encode("utf-16-le")
                if len(name) > GAME_NAME_SLOT - 2:
                    raise ValueError(f"소프트 이름이 길다: {table[japanese]}")
                at = KOREAN_SLOT * GAME_NAME_SLOT
                data = data[:at] + name + bytes(GAME_NAME_SLOT - len(name)) + data[at + GAME_NAME_SLOT:]
            elif warn:
                warn(f"한국어 이름이 없는 소프트: {japanese}")
        out.append(Block(block.name, data))
    return build_bpk(out, head, pack=False)


def tutorial_files(romfs: Path, warn=None) -> dict[str, bytes]:
    """니키의 안내 편지. 쪽 정의가 있는 것은 한국어 손글씨로, 없으면 일본어 원본을 그대로 둔다."""
    from .swapdoodle_pics import photo_specs

    out = {}
    photos = photo_specs()
    for number, path in enumerate(sorted((romfs / TUTORIAL_SRC).glob("RT*.tut"))):
        spec = PAGES / f"{path.stem}.json"
        raw = path.read_bytes()
        if spec.exists():
            pages = {k: v for k, v in json.loads(spec.read_text(encoding="utf-8")).items() if not k.startswith("_")}
            raw = korean_letter(raw, pages, number + 1, (lambda m, n=path.stem: warn(f"{n}: {m}")) if warn else None,
                                photos.get(path.stem))
        out[f"{TUTORIAL_DST}/{path.name}"] = raw
    return out


def color_names() -> dict[str, str]:
    if not COLOR_NAMES.exists():
        return {}
    return {k: v for k, v in json.loads(COLOR_NAMES.read_text(encoding="utf-8")).items() if not k.startswith("_")}


def store_text() -> dict[str, str]:
    """상점·레슨 문구(일본어 원문 → 한국어). 색 이름도 같은 표로 찾는다."""
    table = dict(color_names())
    if STORE_TEXT.exists():
        table.update({k: v for k, v in json.loads(STORE_TEXT.read_text(encoding="utf-8")).items() if not k.startswith("_")})
    return table


def korean_colors(data: bytes, names: dict[str, str], warn=None) -> bytes:
    from .doodle import read_colors, rename_colors

    missing = [c.name for c in read_colors(data) if c.name and c.name not in names and not _PLACEHOLDER.match(c.name)]
    if missing and warn:
        warn(f"한국어 이름이 없는 색: {missing}")
    return rename_colors(data, names)


def korean_msbt(raw: bytes, table: dict[str, str], warn=None, labels: dict[str, str] | None = None) -> bytes:
    """MSBT의 문구를 바꾼다. labels(레이블 → 한국어)를 먼저, 없으면 table(일본어 원문 → 한국어)로 찾는다.
    어느 쪽에도 없는 일본어 문구는 그대로 두고 알린다."""
    from .msbt import patch_msbt, read_msbt

    changes = {}
    for label, text in read_msbt(raw).items():
        plain = _RUBY.sub("", text)
        if labels and label in labels:
            changes[label] = labels[label]
        elif plain in table:
            changes[label] = table[plain]
        elif warn and _JAPANESE.search(plain):
            warn(f"번역이 없는 문구 {label}: {plain[:24]!r}")
    return patch_msbt(raw, changes) if changes else raw


LANGUAGE_CODES = ("ja", "en", "fr", "de", "it", "es", "zh", "ko", "nl", "pt", "ru", "tw")   # 앱의 0x3195E4 표(언어 번호 순)


SLOT_SIZES = (0x4000, 0x8000, 0xA000)    # 문구 그릇의 칸 크기(0x2741D0·0x119448·0x25A35C). 그릇 종류마다 하나


def slot_capacity(japanese_size: int) -> int:
    """일본어 칸이 들어가는 가장 작은 칸 크기(= 그 문구가 실제로 쓰는 그릇이 적어도 이만큼은 된다)."""
    for size in SLOT_SIZES:
        if japanese_size <= size:
            return size
    raise ValueError(f"일본어 문구 칸이 가장 큰 그릇보다 크다: {japanese_size:#x}")


def korean_bundle(raw: bytes, table: dict[str, str], warn=None, labels: dict[str, str] | None = None,
                  source_language: str = "ja") -> bytes:
    """BPK1 묶음(상품·레슨·배포 자료)에 한국어를 넣는다. 바뀐 것이 없으면 원본 그대로.

    문구 묶음(MESG1·DSTMSG1·RECMSG1·CATMSG1·PALMSG1)은 언어 코드 이름의 MSBT 칸으로 된 BPK1이다. 앱(0x10EE68 등)은 문구 그릇을
    본체 언어 하나의 칸으로만 만들고(한국 본체 = 7 `ko`), 읽을 때(0x319300) 이름이 그 언어인 칸만 채운다. 일본판 파일에는 `ja`
    칸뿐이라 한국 본체에서는 아무 문구도 읽히지 않는다. 그래서 `ja`는 그대로 두고 한국어로 옮긴 `ko` 칸을 덧붙인다.
    색 이름(COLSLT1)은 언어 구분이 없어 그 자리에서 바꾼다."""
    from .bpk import MAGIC, Block, build_bpk, read_bpk

    blocks, head = read_bpk(raw)
    if blocks and all(b.data[:8] == b"MsgStdBn" and b.name in LANGUAGE_CODES for b in blocks):
        names = [b.name for b in blocks]
        if source_language not in names:
            return raw
        source = blocks[names.index(source_language)].data
        korean = korean_msbt(source, table, warn, labels)
        if korean == source:
            return raw
        limit = slot_capacity(len(source))
        if len(korean) > limit:
            raise ValueError(f"한국어 문구 칸이 그릇보다 크다: {len(korean):#x} > {limit:#x}")
        out = [b for b in blocks if b.name != "ko"] + [Block("ko", korean)]
        return build_bpk(out, head, pack=raw[:4] != MAGIC)
    out = []
    for block in blocks:
        data = block.data
        if data[:4] == MAGIC:
            data = korean_bundle(data, table, warn, labels, source_language)
        elif block.name == "COLSLT1":
            data = korean_colors(data, table, warn)
        out.append(Block(block.name, data))
    if all(a.data == b.data for a, b in zip(out, blocks)):
        return raw
    return build_bpk(out, head, pack=raw[:4] != MAGIC)


def store_files(romfs: Path, warn=None) -> dict[str, bytes]:
    """상점 상품과 기본 배포 자료 가운데 한국어로 바뀌는 파일."""
    table = store_text()
    out = {}
    for pattern in BUNDLES:
        for path in sorted(romfs.glob(pattern)):
            rel = path.relative_to(romfs).as_posix()
            raw = path.read_bytes()
            new = korean_bundle(raw, table, (lambda m, n=rel: warn(f"{n}: {m}")) if warn else None)
            if new != raw:
                out[rel] = new
    return out


def romfs_files(romfs: Path) -> dict[str, bytes]:
    """modules/swapdoodle의 generated 진입점: 원본 RomFS → {RomFS 상대 경로: 내용}."""
    return {**tutorial_files(romfs), **store_files(romfs)}


def _store_text_aliases(japanese: bytes, english: bytes, translations: dict[str, str]) -> dict[str, str]:
    """같은 상품 파일의 같은 태그·레이블을 기준으로 영어 원문에 번역을 연결한다."""
    from .bpk import MAGIC, read_bpk
    from .msbt import read_msbt

    ja = {block.name: block.data for block in read_bpk(japanese)[0]}
    en = {block.name: block.data for block in read_bpk(english)[0]}
    if "ja" in ja and "en" in en and ja["ja"].startswith(b"MsgStdBn") and en["en"].startswith(b"MsgStdBn"):
        jpn, usa = read_msbt(ja["ja"]), read_msbt(en["en"])
        out = {}
        for label, text in jpn.items():
            korean = translations.get(_RUBY.sub("", text))
            if korean is not None and label in usa and _PRINTF.findall(usa[label]) == _PRINTF.findall(korean):
                out[usa[label]] = korean
        return out
    out = {}
    for name in ja:
        if ja[name].startswith(MAGIC) and en.get(name, b"").startswith(MAGIC):
            out.update(_store_text_aliases(ja[name], en[name], translations))
    return out


def _usa_messages(stock: bytes) -> bytes:
    from .msbt import patch_msbt, read_msbt

    modules = ROOT / "modules"
    shared = json.loads((modules / "swapdoodle/strings/message.json").read_text(encoding="utf-8"))
    extra = json.loads((modules / "swapdoodle-usa/overrides.json").read_text(encoding="utf-8"))
    changes = {k: v for k, v in (shared | extra).items() if not k.startswith("_")}
    original = read_msbt(stock)
    for label, text in changes.items():
        if _PRINTF.findall(original[label]) != _PRINTF.findall(text):
            raise ValueError(f"미국판 {label}: 숫자·이름 삽입 인수가 원문과 다릅니다.")
    return patch_msbt(stock, changes)


def romfs_files_usa(romfs: Path) -> dict[str, bytes]:
    """미국판의 앱 문구와 안내 편지, 기본 상품·배포 자료의 한국어 슬롯."""
    from .build import find_extracted, module_meta

    meta = module_meta(ROOT / "modules" / "swapdoodle")
    japanese = find_extracted(meta["title_id"], meta["version"]) / "romfs"
    letters = tutorial_files(japanese)
    message = "lang/US_English/message.msbt"
    out = {message: _usa_messages((romfs / message).read_bytes())}
    for stock in sorted((romfs / "tutorial/USA/en").glob("RT*.tut")):
        out[f"tutorial/USA/ko/{stock.name}"] = letters[f"{TUTORIAL_DST}/{stock.name}"]
    table = store_text()
    for pattern in BUNDLES:
        for source in sorted(romfs.glob(pattern.replace("JPN", "USA"))):
            rel = source.relative_to(romfs).as_posix()
            original = source.read_bytes()
            reference = japanese / rel.replace("/USA/", "/JPN/")
            aliases = _store_text_aliases(reference.read_bytes(), original, table) if reference.is_file() else {}
            result = korean_bundle(original, {**table, **aliases}, source_language="en")
            if result != original:
                out[rel] = result
    return out


# ---- 추가 콘텐츠(DLC 0004008C001A2C00): 레슨 세트·상품 팩 ----------------------------------------------
# 콘텐츠 8–26은 상품 팩(PAK*.cls), 72–93은 레슨 세트(CLS*.cls)이고 27–71은 빈 자리(DMY)다. 콘텐츠마다 RomFS에
# .cls(CLASS1·LSNMLB1·THUMB2·COLSLT1·MESG1·TECPCT1)와 레슨(LSN*.lsn: SHEET1·THUMB2·COLSLT1·ILSINF1·COMMON1),
# 편지지(.sta)가 들어 있다. 문구는 .cls의 MESG1(언어 코드 칸 BPK1)에만 있고, 색 이름은 .cls·.lsn의 COLSLT1에 있다.
# DLC는 LayeredFS로 바꿀 수 없어 콘텐츠를 다시 묶은 CIA로 설치한다(scripts/build_swapdoodle_cia.py --dlc).
DLC_TEXT = ROOT / "modules" / "swapdoodle" / "dlc"
DLC_INFO = "ContentInfoArchive_JPN_ja.bin"      # 콘텐츠 0: 데이터 관리 화면의 추가 콘텐츠 이름
DLC_INFO_KO = "ContentInfoArchive_KOR_ko.bin"
INFO_NAME, INFO_DESCRIPTION, INFO_ENTRY = (0x08, 0x40), (0x48, 0x80), 0xC8
INFO_NAMES = {"大人による認証プログラム": "보호자 인증 프로그램"}   # 세트가 아닌 항목(콘텐츠 1)


def dlc_labels(name: str) -> dict[str, str]:
    """세트(.cls 이름) 하나의 번역(레이블 → 한국어). 없으면 빈 표(상점 표로만 찾는다)."""
    path = DLC_TEXT / f"{name}.json"
    if not path.exists():
        return {}
    return {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if not k.startswith("_")}


def dlc_sheets(name: str) -> dict[str, list[dict]]:
    """세트 하나의 레슨 그림 글자 정의(modules/swapdoodle/dlc/sheets/<세트>.json): {LSN 이름: [정의, …]}."""
    path = DLC_TEXT / "sheets" / f"{name}.json"
    if not path.exists():
        return {}
    return {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if not k.startswith("_")}


def _content_index(path: Path) -> int:
    match = re.fullmatch(r"content(\d+)", path.name)
    if not match:
        raise ValueError(f"콘텐츠 폴더 이름이 아니다: {path}")
    return int(match.group(1))


def dlc_files(dlc_root: Path, warn=None) -> dict[int, dict[str, bytes]]:
    """풀어 둔 DLC(workspace/extracted/jpn/0004008C001A2C00_v48) → {콘텐츠 번호: {RomFS 상대 경로: 바뀐 내용}}.

    레슨 세트마다 modules/swapdoodle/dlc/<세트>.json(레이블 → 한국어)을 먼저 쓰고, 없는 레이블은 상점 표(일본어 원문 →
    한국어)로 찾는다. 같은 콘텐츠의 .lsn은 색 이름만 바뀐다. 콘텐츠 0에는 한국어 추가 콘텐츠 이름표를 더한다."""
    table = store_text()
    out: dict[int, dict[str, bytes]] = {}
    titles: dict[str, str] = {}
    for content in sorted(dlc_root.glob("content*"), key=_content_index):
        romfs = content / "romfs"
        sets = sorted(romfs.glob("*.cls"))
        labels = dlc_labels(sets[0].stem) if sets else {}
        sheets = dlc_sheets(sets[0].stem) if sets else {}
        changed = {}
        for path in sorted(romfs.iterdir()):
            if path.suffix not in (".cls", ".lsn"):
                continue
            rel = path.relative_to(romfs).as_posix()
            raw = path.read_bytes()
            note = (lambda m, n=f"{content.name}/{rel}": warn(f"{n}: {m}")) if warn else None
            source = korean_lesson(raw, sheets[path.stem], note) if path.stem in sheets else raw
            new = korean_bundle(source, table, note, labels)
            if new != raw:
                changed[rel] = new
            if path.suffix == ".cls":
                titles.update(_set_titles(raw, new))
        if changed:
            out[_content_index(content)] = changed
    info = dlc_root / "romfs" / DLC_INFO
    if info.exists():
        out[0] = {DLC_INFO_KO: korean_content_info(info.read_bytes(), {**INFO_NAMES, **titles}, warn)}
    return out


def _set_titles(raw: bytes, korean: bytes) -> dict[str, str]:
    """세트의 이름 문구(CLASS_TITLE·PACK_TITLE): 일본어 → 한국어."""
    from .bpk import read_bpk
    from .msbt import read_msbt

    def find(data: bytes, lang: str) -> dict[str, str]:
        blocks, _ = read_bpk(data)
        for block in blocks:
            if block.data[:8] == b"MsgStdBn" and block.name == lang:
                return read_msbt(block.data)
            if block.data[:4] == b"BPK1":
                found = find(block.data, lang)
                if found:
                    return found
        return {}

    ja, ko = find(raw, "ja"), find(korean, "ko")
    return {_RUBY.sub("", ja[k]): ko[k] for k in ("CLASS_TITLE", "PACK_TITLE") if k in ja and k in ko}


def korean_us_content_info(usa: Path, japanese: Path) -> bytes:
    """미국판의 기존 항목 순서와 ID에 같은 상품의 한국어 이름을 붙인다."""
    import struct

    source = (usa / "romfs/ContentInfoArchive_USA_en.bin").read_bytes()
    table = store_text()
    titles = {"Adult_auth_dummyE": INFO_NAMES["大人による認証プログラム"]}
    references = {path.name: path for path in japanese.glob("content*/romfs/*.cls")}
    for path in usa.glob("content*/romfs/*.cls"):
        reference = references.get(path.name)
        if not reference:
            raise ValueError(f"일본판 대응 상품을 찾을 수 없습니다: {path.name}")
        original = reference.read_bytes()
        translated = korean_bundle(original, table, labels=dlc_labels(reference.stem))
        aliases = _store_text_aliases(original, path.read_bytes(), {**table, **_set_titles(original, translated)})
        for name, korean in aliases.items():
            if name in titles and titles[name] != korean:
                raise ValueError(f"미국판 추가 콘텐츠 이름의 번역이 겹칩니다: {name}")
            titles[name] = korean
    count, = struct.unpack_from("<I", source, 4)
    for index in range(1, count + 1):
        at = INFO_ENTRY * index + INFO_NAME[0]
        name = source[at:at + INFO_NAME[1]].split(b"\0", 1)[0].decode("utf-8")
        if name not in titles and not name.startswith("_____reserved_title_"):
            raise ValueError(f"미국판 추가 콘텐츠의 한국어 이름이 없습니다: {name}")
    return korean_content_info(source, titles)


def korean_content_info(raw: bytes, titles: dict[str, str], warn=None) -> bytes:
    """추가 콘텐츠 이름표(콘텐츠 정보 묶음)의 한국어판: 이름·설명 칸을 세트 이름의 한국어로 바꾼다(UTF-8).
    항목은 0xC8바이트(이름 0x40·설명 0x80·번호 8)이고 이름은 8 + 0xC8×번호에서 시작한다(0번은 Dummy)."""
    import struct

    if struct.unpack_from("<I", raw, 0)[0] != 1:
        raise ValueError("콘텐츠 정보 묶음 형식이 예상과 다름")
    count = struct.unpack_from("<I", raw, 4)[0]
    if len(raw) != 8 + INFO_ENTRY * (count + 1):      # 머리 8바이트 + 빈 항목(Dummy) + count개
        raise ValueError("콘텐츠 정보 묶음 크기가 예상과 다름")
    out = bytearray(raw)
    for i in range(count):
        at = INFO_ENTRY * (i + 1)
        name = bytes(out[at + INFO_NAME[0]:at + sum(INFO_NAME)]).split(b"\0")[0].decode("utf-8")
        if name not in titles:
            if warn and _JAPANESE.search(name):
                warn(f"한국어 이름이 없는 추가 콘텐츠: {name}")
            continue
        korean = titles[name].encode("utf-8")
        for offset, size in (INFO_NAME, INFO_DESCRIPTION):
            if len(korean) >= size:
                raise ValueError(f"추가 콘텐츠 이름이 길다: {titles[name]}")
            out[at + offset:at + offset + size] = korean.ljust(size, b"\0")
    return bytes(out)
