from k3ee import bcfnt
from k3ee.plaza_font import extend


def tiny_font(fmt=bcfnt.LA4, cell=(12, 12), sheet=(64, 32)):
    finf = {"type": 1, "linefeed": 14, "alter": 0, "left": 0, "glyph_width": 12, "char_width": 12,
            "encoding": 1, "height": 14, "width": 12, "ascent": 11}
    row, line = sheet[0] // (cell[0] + 1), sheet[1] // (cell[1] + 1)
    size = sheet[0] * sheet[1] // (2 if fmt == bcfnt.A4 else 1)
    tglp = {"cell_width": cell[0], "cell_height": cell[1], "baseline": 10, "max_width": 12, "sheet_size": size,
            "sheets": 0, "format": fmt, "row": row, "line": line, "sheet_width": sheet[0], "sheet_height": sheet[1]}
    return bcfnt.Font(finf, tglp, [], [])


def box(cell, x0, y0, x1, y1, value=(15, 15)):
    return [[value if x0 <= x < x1 and y0 <= y < y1 else (0, 0) for x in range(cell[0])] for y in range(cell[1])]


def test_build_and_parse_round_trip_across_sheets():
    font = tiny_font()
    glyphs = [(0x41 + n, box((12, 12), n % 5, 1, 6 + n % 5, 9, (15 - n, 15)), (0, 8 + n % 3, 10)) for n in range(11)]
    parsed = bcfnt.parse(bcfnt.build(font, glyphs))
    assert parsed.tglp["sheets"] == 2 and len(parsed.sheets) == 2      # 한 장에 4×2칸
    assert sorted(parsed.cmap) == [code for code, _, _ in glyphs]
    for code, image, widths in glyphs:
        assert parsed.glyph(parsed.cmap[code]) == image
        assert parsed.widths[parsed.cmap[code]] == widths


def test_extend_keeps_original_glyphs_and_adds_missing_ones():
    # 큰 글꼴(테두리 1화소)과 그 절반 크기의 시스템 글꼴을 같은 모양으로 만든다.
    system = tiny_font(cell=(8, 8), sheet=(64, 64))
    edge = tiny_font(cell=(18, 18), sheet=(128, 128))
    codes = list(range(0xAC00, 0xAC00 + 60))
    small, big = [], []
    for n, code in enumerate(codes):
        w, h = 3 + n % 3, 3 + (n // 3) % 3
        small.append((code, box((8, 8), 1, 1, 1 + w, 1 + h), (0, 7, 8)))
        fill = box((18, 18), 3, 3, 3 + 2 * w, 3 + 2 * h, (15, 15))
        ring = box((18, 18), 2, 2, 4 + 2 * w, 4 + 2 * h, (0, 15))
        big.append((code, [[f if f[0] else r for f, r in zip(a, b)] for a, b in zip(fill, ring)], (-1, 16, 16)))
    extra = 0xAC00 + 100
    small.append((extra, box((8, 8), 1, 1, 5, 5), (0, 7, 8)))
    system = bcfnt.parse(_as_la4(system, small))
    original = bcfnt.build(edge, big)
    data, report = extend(original, system, {codes[0], extra, 0x4E00})
    result = bcfnt.parse(data)
    assert report["original"] == 60 and report["added"] == 1 and report["unavailable"] == "一"
    assert report["scale"] == 2.0 and report["radius"] == 1
    before = bcfnt.parse(original)
    assert all(result.glyph(result.cmap[c]) == before.glyph(before.cmap[c]) for c in codes)
    made = result.glyph(result.cmap[extra])
    assert made[6][6] == (15, 15)                    # 획 안쪽
    column = [row[6] for row in made]
    assert any(lum == 0 and alpha > 0 for lum, alpha in column)   # 획 바깥은 테두리만
    assert all(alpha >= lum for row in made for lum, alpha in row)
    assert made[0][0] == (0, 0)
    assert result.widths[result.cmap[extra]] == (-1, 16, 16)


def _as_la4(font, glyphs):
    """시험용 시스템 글꼴. 합성기는 A 채널만 읽으므로 LA4로 써도 된다."""
    return bcfnt.build(font, glyphs)
