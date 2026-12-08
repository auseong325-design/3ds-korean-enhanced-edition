"""손글씨 글꼴의 글자에서 획의 가운데 선을 뽑아 안내 편지를 쓰는 k3ee/penfont.py (docs/SWAPDOODLE.md 7절).

글꼴(workspace/fonts, Git 밖)을 받아 두지 않았으면 글꼴이 필요한 시험은 건너뛴다. 뼈대를 따는 부분은 글꼴 없이 시험한다.
"""
import json
import math

import pytest

from k3ee import penfont

needs = pytest.mark.skipif(not penfont.available(), reason="손글씨 글꼴을 받아 두지 않음(workspace/fonts)")


def _bar(x0, y0, x1, y1):
    return {(x, y) for x in range(x0, x1) for y in range(y0, y1)}


def test_thinning_leaves_a_one_pixel_centre_line():
    bones = penfont._thin(_bar(10, 20, 70, 27))
    assert 40 <= len(bones) <= 62 and {y for _x, y in bones} <= {22, 23, 24}
    strokes = penfont._trace(bones, 3.0, _bar(10, 20, 70, 27))
    assert len(strokes) == 1 and abs(strokes[0][0][0] - strokes[0][-1][0]) >= 45


def test_trace_keeps_real_branches_and_joins_the_straight_pair():
    """ㅏ 꼴: 세로획은 갈림목을 지나 한 획으로 이어지고, 짧아도 모양의 끝까지 뻗은 곁줄기는 남는다."""
    shape = _bar(20, 10, 27, 80) | _bar(27, 40, 45, 47)
    strokes = penfont._trace(penfont._thin(shape), 7.0, shape)
    assert len(strokes) == 2
    spans = sorted((abs(s[0][0] - s[-1][0]), abs(s[0][1] - s[-1][1])) for s in strokes)
    assert spans[0][1] >= 55 and spans[1][0] >= 12           # 세로 한 획, 가로 곁줄기 하나


def test_points_keep_straight_strokes_straight():
    """곧은 획은 꺾이는 곳 없이 고르게 나뉜 점으로 옮겨진다(촘촘히 찍어 반올림한 계단이 없다)."""
    line = [(10.0 + i * 0.5, 20.0 + i * 0.05) for i in range(81)]
    (points,) = penfont.to_points([line])
    assert points[0] == (10, 20) and points[-1] == (50, 24) and len(points) <= 12
    ys = [y for _x, y in points]
    assert ys == sorted(ys)
    ring = [(30 + 6 * math.cos(a / 20 * 2 * math.pi), 30 + 6 * math.sin(a / 20 * 2 * math.pi)) for a in range(20)]
    (loop,) = penfont.to_points([ring + [ring[0]]])
    assert loop[0] == loop[-1] and len(set(loop)) >= 6        # 작은 고리(ㅇ)가 선으로 접히지 않는다


@needs
def test_font_covers_every_letter_text():
    """안내 편지·레슨 정의에 쓰인 글자가 모두 글꼴에 있다(없으면 그 글자가 비어 나간다)."""
    from k3ee.swapdoodle import PAGES, dlc_sheets

    texts = []
    for file in sorted(PAGES.glob("RT*.json")):
        for specs in json.loads(file.read_text(encoding="utf-8")).values():
            if isinstance(specs, list):
                texts += [spec["t"] for spec in specs if isinstance(spec, dict) and spec.get("t")]
    for specs in dlc_sheets("CLS0008").values():
        texts += ["".join(g[0] for g in spec["glyphs"]) for spec in specs if "glyphs" in spec]
    assert len(texts) > 300
    assert penfont.missing("".join(texts).replace("\n", "")) == ""


@needs
def test_glyphs_are_pen_strokes_of_one_hand():
    strokes, advance = penfont.glyph("가")
    assert 2 <= len(strokes) <= 4 and 0.5 < advance < 1.2
    assert all(len(st) >= 2 for st in strokes)
    assert penfont.glyph("가") == (strokes, advance)           # 꼴은 글자마다 하나(쓸 때마다 같다)
    ring = max(penfont.glyph("이")[0], key=lambda st: -math.dist(st[0], st[-1]))
    assert math.dist(ring[0], ring[-1]) < 0.05                 # ㅇ은 닫힌 한 획
    assert len(penfont.glyph("빨")[0]) > len(penfont.glyph("니")[0])


@needs
def test_lines_sit_on_one_height_with_even_gaps():
    height = 20.0
    for text in ("일러스트 교환 일기로", "할 수 있는 일이나", "조금씩 소개할게요!"):
        strokes = penfont.line_strokes(text, 10, 50, height)
        ys = [y for st in strokes for _x, y in st]
        xs = [x for st in strokes for x, _y in st]
        assert 50 - 0.2 * height <= min(ys) and max(ys) <= 50 + 1.3 * height
        assert min(xs) == pytest.approx(10, abs=0.01)
        assert max(xs) - min(xs) == pytest.approx(penfont.text_width(text) * height, abs=0.01)
    # 글자 사이는 글꼴의 나아가는 폭이 아니라 실제 획의 폭 + 같은 틈이다
    one, two = penfont.text_width("기"), penfont.text_width("기기")
    assert two == pytest.approx(2 * one + penfont.GAP, abs=1e-6)
    assert penfont.text_width("기 기") == pytest.approx(2 * one + penfont.GAP + penfont.SPACE, abs=1e-6)


@needs
def test_letters_are_written_with_the_pen_font(monkeypatch):
    """편지 쪽의 보통 글씨는 같은 쪽 안에서 같은 크기로 쓰이고(자리마다 달라도 가운데값보다 크게 쓰지 않는다), 쪽 밖으로 나가지 않는다."""
    from k3ee.doodle import Sheet, Stroke
    from k3ee.swapdoodle import rewrite_sheet

    def scribble(x0, y0, x1, y1):
        return Stroke([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], 0)

    # 같은 글을 높이가 다른 네 자리에: 넉넉한 세 자리는 같은 크기로, 좁은 한 자리만 작게 쓰인다
    sheet = Sheet([scribble(20, 20, 220, 44), scribble(30, 70, 230, 94), scribble(20, 120, 220, 150), scribble(60, 200, 200, 213)], b"")
    specs = [{"s": [i, i], "t": "그림을 그려서"} for i in range(4)]
    warnings = []
    new = rewrite_sheet(sheet, specs, 0, warnings.append)
    count = len(penfont.line_strokes("그림을 그려서", 0, 0, 20))
    assert not warnings and len(new.strokes) == 4 * count
    heights = []
    for i in range(4):
        boxes = [s.bbox() for s in new.strokes[i * count:(i + 1) * count]]
        heights.append(max(b[3] for b in boxes) - min(b[1] for b in boxes))
    assert max(heights[:3]) - min(heights[:3]) <= 1 and heights[3] < min(heights[:3]) - 3
    assert all(2 <= x <= 253 and 2 <= y <= 253 for s in new.strokes for x, y in s.points)
    with pytest.raises(KeyError):                              # 글꼴에 없는 글자는 조용히 비우지 않는다
        rewrite_sheet(sheet, [{"s": [0, 0], "t": "日"}])


@needs
def test_emphasis_is_hollow_when_large_and_bold_when_small():
    """원판의 강조 낱말은 속 빈 글자다. 자리가 작거나 정의에 "plain"을 적은 낱말은 굵게 쓴다."""
    from k3ee.swapdoodle import BOLD_THICK_HEIGHT, HOLLOW_MIN_HEIGHT, pen_emphasis

    strokes, mode, real = pen_emphasis(["단짝"], (20, 20, 200, 70), {})
    assert mode == "hollow" and real >= HOLLOW_MIN_HEIGHT
    assert all(s[0] == s[-1] or math.dist(s[0], s[-1]) <= 3 for s in strokes)          # 윤곽은 닫힌 고리들
    assert pen_emphasis(["읽기 친구"], (20, 20, 120, 44), {})[1] == "double"
    assert pen_emphasis(["단짝"], (20, 20, 200, 70), {"plain": True})[1] == "thick"
    assert pen_emphasis(["단짝"], (20, 20, 200, 70), {"plain": True, "thick": False})[1] == "double"
    assert BOLD_THICK_HEIGHT > HOLLOW_MIN_HEIGHT
