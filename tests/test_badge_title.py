"""배지 뽑기 센터 타이틀 간판 ｢배지 뽑기 센터｣(k3ee/badge_title.py, docs/SHOP.md 2절 6차).

소유자 지적(2026-11-30, 세 차례)을 시험으로 붙든다.
- 글자가 납작하지 않고 여섯 자의 위아래 끝이 같을 것 → 금속 테가 밖으로 튀어나오지 않고 글자 사이에서만 안으로 들어갈 것
- 빨간 띠가 덩어리가 아니라 글자를 따라가고, 영문판처럼 낱말마다 떨어져 있을 것(낱말 안에서는 이어질 것)
- 영문판 서체의 이음새(줄기 옆 틈·가운데 홈)가 있을 것, ｢뽑｣의 ㅃ이 무겁지 않을 것
- ☆Nintendo☆ 인쇄는 영문판 그대로일 것
글자 마스크는 Affinity에서 그려 modules/badge-arcade/title/에 둔 것이다. 영문판 원본을 풀어 두지 않았으면 원본이 필요한 시험은 건너뛴다.
"""
import re

import pytest
from PIL import Image, ImageChops

from k3ee import badge_title as bt
from k3ee.paths import EXTRACTED

SOURCE = EXTRACTED / "usa" / "0004000E00153500_v5136" / "romfs" / "region_USA" / "model" / "TitleSt.bch.szs"
needs_source = pytest.mark.skipif(not SOURCE.exists(), reason="영문판 업데이트를 풀어 두지 않음")
S = bt.S
RED_TOP = bt.TEXT_TOP - bt.RED
RED_BOTTOM = bt.TEXT_TOP + bt.GLYPH_H + bt.RED
RIM_TOP = RED_TOP - bt.SILVER
RIM_BOTTOM = RED_BOTTOM + bt.RED_DEPTH + bt.SILVER


def span(mask: Image.Image, x: float):
    """512×128 기준 x 열에서 마스크의 (맨 위 y, 맨 아래 y). 비어 있으면 None."""
    column = mask.crop((round(x * S), 0, round(x * S) + 1, mask.height)).tobytes()
    on = [index for index, value in enumerate(column) if value > 127]
    return (on[0] / S, (on[-1] + 1) / S) if on else None


def ink(index: int, x: float, y: float) -> int:
    """index번째 글자 칸의 (x, y)가 글자면 255."""
    box = bt.boxes()[index]
    return bt.shapes()["text"].getpixel((round((box[0] + x) * S), round((box[1] + y) * S)))


def test_masks_agree_with_the_layout_and_the_affinity_script():
    for name in bt.MASK_NAMES:
        assert bt._mask(name).size == (bt.SIZE[0] * S, bt.SIZE[1] * S), name
    boxes, words = bt.boxes(), bt.layout()["words"]
    assert len(boxes) == 6 and words == ((0, 1), (2, 3), (4, 5))                  # 배지 / 뽑기 / 센터
    text = bt.shapes()["text"]
    for x0, y0, x1, y1 in boxes:
        box = text.crop((round(x0 * S), 0, round(x1 * S), text.height)).getbbox()
        assert (box[1] / S, box[3] / S) == (bt.TEXT_TOP, bt.TEXT_TOP + bt.GLYPH_H)   # 여섯 자의 위아래 끝이 같다
        assert 1.0 <= (x1 - x0) / (y1 - y0) <= 1.12                                # 납작하지 않다(칸 40~42 × 38)
    gaps = [b[0] - a[2] for a, b in zip(boxes, boxes[1:])]
    assert gaps == [bt.SYLLABLE_GAP, bt.WORD_GAP, bt.SYLLABLE_GAP, bt.WORD_GAP, bt.SYLLABLE_GAP]
    assert abs((boxes[0][0] + boxes[-1][2]) / 2 - bt.SIZE[0] / 2) < 0.3            # 가운데 정렬
    assert bt.GLYPH_H > 31                                                        # 영문판 글자(31)보다 크게
    # 마스크를 그린 스크립트의 수치와 같다
    script = (bt.MASKS / "title_logo.affinity.js").read_text(encoding="utf-8")
    found = re.search(r"const H = ([\d.]+), TOP = ([\d.]+), SYL = ([\d.]+), WORD = ([\d.]+), RED = ([\d.]+), SILVER = ([\d.]+);", script)
    assert [float(v) for v in found.groups()] == [bt.GLYPH_H, bt.TEXT_TOP, bt.SYLLABLE_GAP, bt.WORD_GAP, bt.RED, bt.SILVER]
    # 내보낸 선의 굵기대로: 세로획 위에서 빨간 띠는 글자에서 RED, 금속 테의 바탕은 RED + SILVER 떨어져 있다
    x = boxes[1][2] - 5                                                           # ｢지｣의 ㅣ
    assert abs(span(bt._mask("red0"), x)[0] - RED_TOP) < 0.3 and abs(span(bt._mask("red0"), x)[1] - RED_BOTTOM) < 0.3
    assert abs(span(bt._mask("band"), x)[0] - RIM_TOP) < 0.3


def test_red_band_is_split_per_word_and_follows_the_letters():
    sh = bt.shapes()
    boxes = bt.boxes()
    red, text = sh["red"], sh["text"]
    first, second, third = sh["words"]
    assert not ImageChops.darker(first, second).getbbox() and not ImageChops.darker(second, third).getbbox()
    middle = bt.TEXT_TOP + bt.GLYPH_H / 2
    row = red.crop((0, round(middle * S), red.width, round(middle * S) + 1)).tobytes()
    runs = bt._runs([value > 127 for value in row], 1)
    assert len(runs) == 3                                                         # 낱말마다 한 덩어리, 낱말 사이는 끊김
    columns = bt._runs([value > 0 for value in red.resize((red.width, 1), Image.BOX).tobytes()], 1)
    assert len(columns) == 3
    for (_a, end), (start, _b) in zip(columns, columns[1:]):
        assert abs((start - end) / S - (bt.WORD_GAP - 2 * bt.RED)) < 0.3          # 그 사이로 금속과 두 줄이 4px 넘게 보인다
    for index in (1, 3):                                                          # 낱말 사이 열에는 위아래 어디에도 빨강이 없다
        assert span(red, (boxes[index][2] + boxes[index + 1][0]) / 2) is None
    for index in (0, 2, 4):                                                       # 낱말 안: 이어져 있고, 위아래에 뾰족한 홈
        top, bottom = span(red, (boxes[index][2] + boxes[index + 1][0]) / 2)
        assert 2.0 <= top - RED_TOP <= bt.RED + 0.5 and 2.0 <= RED_BOTTOM - bottom <= bt.RED + 1.0
        assert bottom - top > bt.GLYPH_H - 2
    box = red.getbbox()
    small = red.resize((red.width // 8, red.height // 8))
    filled = sum(small.tobytes()) / 255 * 64
    assert filled / ((box[2] - box[0]) * (box[3] - box[1])) < 0.93                # 네모난 판이 아니다
    assert not Image.composite(text, Image.new("L", text.size, 0), Image.eval(red, lambda v: 255 - v)).getbbox()


def test_metal_frame_is_level_and_only_dips_inward_between_letters():
    sh = bt.shapes()
    boxes = bt.boxes()
    silver, red = sh["silver"], sh["red"]
    tops, bottoms = [], []
    x = boxes[0][0]
    while x <= boxes[-1][2]:
        top, bottom = span(silver, x)
        if not bt.TAB[0] - 6 <= x <= bt.TAB[2] + 6:                               # 꼬리표 밑은 따로 본다
            tops.append(top - RIM_TOP)
        bottoms.append(RIM_BOTTOM - bottom)
        x += 0.5
    assert min(tops) > -0.3 and min(bottoms) > -0.3                               # 밖으로 튀어나온 곳이 없다
    assert max(tops) <= 3.0 and max(bottoms) <= 5.5                               # 들어간 곳도 얕다
    assert sum(1 for value in tops if value < 0.3) > len(tops) * 0.6              # 대부분은 반듯한 윗선
    for index in (0, 4):                                                          # 글자 사이에서는 안으로 들어간다(꼬리표 바깥의 두 곳)
        top, bottom = span(silver, (boxes[index][2] + boxes[index + 1][0]) / 2)
        assert 1.5 <= top - RIM_TOP <= 3.0 and 0.8 <= RIM_BOTTOM - bottom <= 3.0
    for index in (1, 3):                                                          # 낱말 사이는 아래에서 더 깊이
        _top, bottom = span(silver, (boxes[index][2] + boxes[index + 1][0]) / 2)
        assert 3.5 <= RIM_BOTTOM - bottom <= 5.5
    # 양 끝: 첫 글자와 끝 글자에서 같은 거리, 같은 높이
    middle = round((bt.TEXT_TOP + bt.GLYPH_H / 2) * S)
    row = silver.crop((0, middle, silver.width, middle + 1)).getbbox()
    assert abs(boxes[0][0] - row[0] / S - (bt.RED + bt.SILVER)) < 0.4 and abs(row[2] / S - boxes[-1][2] - (bt.RED + bt.SILVER)) < 0.4
    left, right = span(silver, boxes[0][0] + 3), span(silver, boxes[-1][2] - 6)
    assert abs(left[0] - RIM_TOP) < 0.3 and abs(right[0] - RIM_TOP) < 0.3
    assert abs(left[1] - RIM_BOTTOM) < 0.3 and abs(right[1] - RIM_BOTTOM) < 0.6
    # 테의 폭: 빨간 띠 바깥으로 SILVER, 아래는 옆면만큼 더
    x = boxes[0][2] - 12
    assert abs((span(red, x)[0] - span(silver, x)[0]) - bt.SILVER) < 0.5
    assert abs((span(silver, x)[1] - span(red, x)[1]) - (bt.SILVER + bt.RED_DEPTH)) < 0.5
    # 꼬리표: 영문판 윤곽을 올려 얹은 것 — 위 끝과 좌우 끝
    assert abs(span(silver, 255)[0] - (20 + bt.TAB_SHIFT)) < 0.3
    tab_row = silver.crop((0, round((30 + bt.TAB_SHIFT) * S), silver.width, round((30 + bt.TAB_SHIFT) * S) + 1)).getbbox()
    assert abs(tab_row[0] / S - 179.5) < 2 and abs(tab_row[2] / S - 330.5) < 2
    assert silver.getbbox()[3] / S <= 104.5 + 2.5                                 # 아래 끝은 영문판(104)보다 2px 남짓만 내려간다


def test_letters_have_the_seams_of_the_original_typeface_and_a_light_double_bieup():
    # 이음새: 폭 1px 남짓한 틈의 가운데는 비어 있고 양옆은 글자다(영문판 B·D·R의 줄기 옆 틈)
    seams = {"배 ㅂ의 아래 가로획 왼쪽": (0, 34.5, 8.07, 6.5, 9.8), "지 ㅈ의 오른 다리": (1, 18.0, 16.27, 15.0, 17.6),
             "뽑 받침 ㅂ의 가운데 가로획 왼쪽": (2, 30.0, 7.57, 6.0, 9.2), "센 ㅅ의 오른 다리": (4, 14.0, 10.52, 9.2, 11.9)}
    for name, (index, y, gap, left, right) in seams.items():
        assert (ink(index, left, y), ink(index, gap, y), ink(index, right, y)) == (255, 0, 255), name
    assert (ink(5, 0.7, 14.0), ink(5, 0.7, 19.0), ink(5, 3.4, 19.0)) == (255, 0, 255)     # 터 ㅌ: E처럼 왼쪽 가운데에 홈
    # 반듯하게 잘린 끝: 삐침의 발이 기준선에서 가로로 잘려 있다(둥근 끝이 아니다)
    for index, x0, x1 in ((1, 0.8, 8.2), (3, 8.3, 15.7)):                          # 지 ㅈ의 왼 발, 기 ㄱ의 발
        assert ink(index, x0, bt.GLYPH_H - 0.4) == ink(index, x1, bt.GLYPH_H - 0.4) == 255
    # ｢뽑｣: ㅃ의 줄기가 다른 글자의 줄기보다 가늘고, 속이 줄기보다 넓다
    box = bt.boxes()[2]
    text = bt.shapes()["text"]
    row = text.crop((round(box[0] * S), round((box[1] + 2.5) * S), round(box[2] * S), round((box[1] + 2.5) * S) + 1)).tobytes()
    runs = [(a / S, b / S) for a, b in bt._runs([value > 127 for value in row], 1)]
    assert len(runs) == 4                                                         # ㅃ의 줄기 넷
    assert all(5.0 <= b - a <= 6.5 for a, b in runs)
    assert all(b[0] - a[1] >= 3.5 for a, b in zip(runs, runs[1:]))                # 줄기 사이(속 7, 두 ㅂ 사이 4)
    assert runs[1][0] - runs[0][1] > runs[0][1] - runs[0][0]
    stem = text.crop((round(bt.boxes()[1][0] * S), round((box[1] + 19) * S), round(bt.boxes()[1][2] * S), round((box[1] + 19) * S) + 1)).tobytes()
    widest = max(b - a for a, b in bt._runs([value > 127 for value in stem], 1)) / S
    assert widest >= 8.0                                                          # ｢지｣의 ㅣ는 8.5


@needs_source
def test_textures_keep_the_nintendo_print_and_are_reproducible():
    from k3ee import bch, sarc
    raw = sarc.yaz0_decompress(SOURCE.read_bytes())
    original = bch.decode(raw, bch.find(raw, 512, 128, "RGBA4", 0x1C300)).convert("RGBA")
    color, gloss = bt.title_logo(original), bt.title_gloss(original)
    assert color.size == gloss.size == (512, 128) and color.mode == "RGBA"
    assert color.tobytes() == bt.title_logo(original).tobytes() and gloss.tobytes() == bt.title_gloss(original).tobytes()
    # ☆Nintendo☆가 인쇄된 곳은 영문판 화소 그대로(4px 위로)
    box = (190, 28, 322, 46)
    moved = (box[0], box[1] + bt.TAB_SHIFT, box[2], box[3] + bt.TAB_SHIFT)
    assert color.crop(moved).tobytes() == original.crop(box).tobytes()
    alpha = color.getchannel("A")
    assert alpha.getbbox()[1] >= 14 and alpha.getbbox()[3] <= 108 and alpha.getbbox()[0] > 90 and alpha.getbbox()[2] < 422
    # 색: 글자 면은 노랑, 글자 둘레는 빨강, 테는 회색, 낱말 사이는 빨강이 아니다
    boxes = bt.boxes()
    middle = round(bt.TEXT_TOP + bt.GLYPH_H / 2)
    r, g, b, _a = color.getpixel((round(boxes[1][2] - 4), middle))                # ｢지｣의 세로획
    assert r > 230 and g > 180 and b < 80
    r, g, b, _a = color.getpixel((round(boxes[1][2] + 2), middle))                # 그 바로 오른쪽
    assert r > 200 and g < 80 and b < 80
    r, g, b, a = color.getpixel((round(boxes[0][0] - bt.RED - 4), middle))        # 왼쪽 테
    assert abs(r - g) < 24 and abs(g - b) < 24 and a == 255
    for index in (1, 3):
        r, g, b, a = color.getpixel((round((boxes[index][2] + boxes[index + 1][0]) / 2), middle))
        assert a == 255 and not (r > 200 and g < 100)                             # 두 줄(분홍·청회색)이나 금속
        assert g > 120
    # 광택 지도: 위를 보는 테는 강하고, 빨간 띠는 0, 꼬리표 안쪽은 영문판처럼 낮다(38)
    value = gloss.getchannel("A")
    x = round((boxes[0][0] + boxes[0][2]) / 2)
    assert value.getpixel((x, round(RIM_TOP + 3))) > 200
    assert value.getpixel((round(boxes[1][2] + 2), middle)) == 0
    assert abs(value.getpixel((255, 30 + bt.TAB_SHIFT)) - 38) <= 2


@needs_source
def test_model_file_changes_only_the_two_title_textures():
    from k3ee import bch, sarc
    from k3ee.badge_models import recipes
    data = sarc.yaz0_decompress(SOURCE.read_bytes())
    new = data
    for width, height, fmt, addr, draw in recipes()["TitleSt"]:
        tex = bch.find(new, width, height, fmt, addr)
        new = bch.replace(new, tex, draw(bch.decode(new, tex).convert("RGBA")))
    assert len(new) == len(data)
    changed = []
    for tex in bch.textures(new):
        a, b = bch._range(data, tex, "data")
        if data[a:b] != new[a:b]:
            changed.append((tex["width"], tex["height"], tex["format"], tex["addr"]))
    assert changed == [(512, 128, "RGBA4", 0x1C300), (512, 128, "A8", 0x3C700)]
    spans = [bch._range(new, bch.find(new, 512, 128, fmt, addr), "data") for fmt, addr in (("RGBA4", 0x1C300), ("A8", 0x3C700))]
    assert all(data[i] == new[i] or any(a <= i < b for a, b in spans) for i in range(0, len(data), 97))
