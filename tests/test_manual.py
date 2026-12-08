"""전자 설명서(Manual.bcma) 도구와 엇갈림 Mii 광장 후기 한국어 설명서.

정발 한국판·일본판 설명서 원본(workspace/extracted)이 없으면 원본이 필요한 시험은 건너뛴다.
"""

from collections import Counter

import pytest
from PIL import Image

from k3ee.bcma import BcmaError, Layout, build_inner, check_bcma, read_bcma
from k3ee.darc import read_darc
from k3ee.lz import decompress
from k3ee.manual import FontMetrics, Page, break_lines, check_page, page_numbers
from k3ee.paths import EXTRACTED
from k3ee.shotedit import fill_background

PLAZA = {
    "korean_base": "0004001000027800_v5120",
    "donor": "0004000E00020800_v14464",
    "donor_base": "0004001000020800_v5121",
    "font": "0004009B00014202_v1024",
}
have_sources = all(list(EXTRACTED.glob(f"*/{folder}")) for folder in PLAZA.values()) if EXTRACTED.is_dir() else False
needs_sources = pytest.mark.skipif(not have_sources, reason="광장 설명서 원본을 풀어 두지 않음")


@pytest.fixture(scope="module")
def korean_base():
    from k3ee.plaza_manual import SOURCES, _extracted
    return _extracted(*SOURCES["korean_base"])


@pytest.fixture(scope="module")
def metrics():
    from k3ee.plaza_manual import korean_font
    return FontMetrics(korean_font())


@pytest.fixture(scope="module")
def built():
    from k3ee.plaza_manual import build
    return build()


def _arc(arcs, suffix):
    return next(files for name, files in arcs.items() if name.endswith(suffix))


# ── 원본으로 도구 확인 ────────────────────────────────────────────────

@needs_sources
def test_rebuilt_inner_archives_match_official(korean_base):
    """안쪽 묶음을 다시 묶으면 원본(압축 풀기 전 darc)과 바이트까지 같다(정렬: bclim 0x80, 나머지 4)."""
    arcs = read_bcma(korean_base)
    for name, blob in read_darc(korean_base).items():
        assert build_inner(arcs[name]) == decompress(blob), name


@needs_sources
def test_layouts_round_trip(korean_base):
    for files in read_bcma(korean_base).values():
        for name, blob in files.items():
            if name.endswith(".bclyt"):
                assert Layout(blob).to_bytes() == blob, name


@needs_sources
def test_width_formula_matches_official_justified_lines(korean_base, metrics):
    """정발 한국판의 양쪽 맞춤 줄(자간 > 0)은 폭 식으로 재면 거의 모두 블록 오른쪽 끝(−1~+3)에서 끝난다."""
    large = _arc(read_bcma(korean_base), "_large.arc")
    ends = []
    for number in page_numbers(large):
        page = Page(large, number, "large")
        for block in page.blocks:
            for row in block.rows:
                for pane in row.texts:
                    text = pane.text.replace("\n", "")
                    if len(text) > 3 and pane.char_space > 0.01 and not metrics.missing(text):
                        ends.append(pane.x + metrics.width(text, pane.font_size, pane.char_space) - block.right)
    near = sum(1 for end in ends if -1.5 <= end <= 3.5)
    assert len(ends) > 200 and near / len(ends) > 0.9, Counter(round(e) for e in ends).most_common(8)


# ── 줄 나누기 ─────────────────────────────────────────────────────────

class FixedFont:
    """글자마다 폭 10(크기 10 기준)인 글꼴."""

    def width(self, text, size, space=0.0):
        return len(text) * size + space * max(0, len(text) - 1)


def test_break_lines_fills_each_width():
    lines = break_lines("가나다라마바사아자차카", [50, 30], 10, FixedFont())
    assert lines == ["가나다라마", "바사아", "자차카"]


def test_break_lines_keeps_closing_marks_off_line_start():
    # 다섯 자 폭에 "가나다라마." — 마침표가 다음 줄 첫머리에 오지 않게 한 글자를 물린다
    assert break_lines("가나다라마.바사", [50], 10, FixedFont()) == ["가나다라", "마.바사"]


def test_break_lines_drops_space_at_line_start():
    assert break_lines("가나다라마 바사", [50], 10, FixedFont()) == ["가나다라마", "바사"]


def test_break_lines_refuses_too_narrow():
    with pytest.raises(BcmaError):
        break_lines("가나", [5], 10, FixedFont())


# ── 그림 ───────────────────────────────────────────────────────────────

@needs_sources
def test_pictures_round_trip_unchanged(korean_base):
    """설명서 그림을 읽어 고치지 않고 다시 넣으면 원본과 같다(모든 형식)."""
    from k3ee.ctrtex import bclim_info
    from k3ee.manual_pics import load, store
    textures = _arc(read_bcma(korean_base), "_texture.arc")
    formats = set()
    for name, blob in textures.items():
        image, info = load(blob)
        assert image.size == info[:2]
        assert store(blob, image) == blob, name
        formats.add(bclim_info(blob)[2])
    assert formats


def test_fill_background_restores_gradient():
    """완만한 그러데이션 위의 글자를 지우면 바탕과 1 이내로 같다."""
    clean = Image.new("RGBA", (40, 20))
    for y in range(20):
        for x in range(40):
            clean.putpixel((x, y), (100 + 2 * x, 50 + 3 * y, 200 - x - y, 255))
    dirty = clean.copy()
    for y in range(7, 13):
        for x in range(12, 28):
            if (x + y) % 3:
                dirty.putpixel((x, y), (0, 0, 0, 255))
    fixed = fill_background(dirty, (11, 6, 29, 14))
    for y in range(20):
        for x in range(40):
            assert all(abs(a - b) <= 1 for a, b in zip(fixed.getpixel((x, y)), clean.getpixel((x, y)))), (x, y)


# ── 광장 후기 한국어 설명서 ────────────────────────────────────────────

@needs_sources
def test_plaza_manual_builds_clean(built, metrics):
    manual, report = built
    assert check_bcma(manual) == []
    assert report["filled"] and not report["problems"]
    for name in report["pictures"]:
        assert report["textures"][name] == "새 그림"
    assert set(report["textures"].values()) <= {"새 그림", "정발 한국판", "원본(일본판)"}
    arcs = read_bcma(manual)
    assert "BcmaInfo.arc" in arcs and len(arcs) == 5


@needs_sources
def test_plaza_manual_pages_fit_their_text_boxes(built, metrics):
    """채운 쪽마다 줄이 블록·글 상자 폭을 넘지 않는다. 상자를 넘는 글은 설명서 보기가 상자 안에서 다시 줄바꿈해 겹친다."""
    manual, report = built
    arcs = read_bcma(manual)
    for size in ("large", "small"):
        files = _arc(arcs, f"_{size}.arc")
        for key in report["filled"]:
            assert check_page(Page(files, int(key), size), metrics) == [], (key, size)


@needs_sources
def test_check_page_catches_text_wider_than_its_box(built, metrics):
    manual, report = built
    files = _arc(read_bcma(manual), "_large.arc")
    page = Page(files, int(sorted(report["filled"])[0]), "large")
    pane = next(p for b in page.blocks for r in b.rows for p in r.texts if p.text)
    pane.text = pane.text + "가" * 40
    assert any("글 상자 폭" in problem or "블록을" in problem for problem in check_page(page, metrics))


@needs_sources
def test_plaza_manual_keeps_split_counts_in_index(built):
    """목차의 쪽마다 조각 수(SplitNumL/S)가 실제 조각 파일 수와 같다."""
    manual, _ = built
    arcs = read_bcma(manual)
    index = Layout(_arc(arcs, "_index.arc")["blyt/Index.bclyt"])
    meta = index.user_data(index.find("MetaData"))
    for size, key in (("large", "SplitNumL"), ("small", "SplitNumS")):
        files = _arc(arcs, f"_{size}.arc")
        counts = []
        for number in page_numbers(files):
            prefix = f"blyt/Page_{number:03d}_{size}_"
            counts.append(sum(1 for name in files if name.startswith(prefix) and name[len(prefix):-len(".bclyt")].isdigit()))
        assert meta[key] == counts


# ── 줄 나누기: 영문 낱말·쪽 번호 지키기(HOME 메뉴 설명서가 쓴다) ─────────────

def test_break_lines_keeps_latin_words_when_asked():
    assert break_lines("가나 HOME 다라", [50], 10, FixedFont()) == ["가나 HO", "ME 다라"]
    assert break_lines("가나 HOME 다라", [50], 10, FixedFont(), keep_words=True) == ["가나", "HOME", "다라"]


def test_break_lines_keeps_arrow_with_page_number():
    assert break_lines("가나다(→10)", [50], 10, FixedFont(), keep_words=True) == ["가나다", "(→10)"]


def test_break_lines_cuts_words_longer_than_a_line():
    assert break_lines("ABCDEFGH", [50], 10, FixedFont(), keep_words=True) == ["ABCDE", "FGH"]


# ── 실기 확인된 광장 설명서가 바뀌지 않았는지 ─────────────────────────────

PLAZA_MANUAL_SHA256 = "87c4491ef891a7def733ffb3bc439e2506e68457c2d9f198c8f2a63d6cd3ff22"   # 2026-11-29 실기 확인(T17)


@needs_sources
def test_plaza_manual_is_the_device_verified_build(built):
    import hashlib
    assert hashlib.sha256(built[0]).hexdigest() == PLAZA_MANUAL_SHA256


# ── HOME 메뉴 설명서 완전판 ──────────────────────────────────────────────

HOME = {"kor": "000400102002D700_v32", "jpn": "000400102002C800_v65"}
have_home = EXTRACTED.is_dir() and all(list(EXTRACTED.glob(f"*/{folder}")) for folder in HOME.values()) and have_sources
needs_home = pytest.mark.skipif(not have_home, reason="HOME 메뉴 설명서 원본을 풀어 두지 않음")


@pytest.fixture(scope="module")
def home_built():
    from k3ee.home_manual import build
    return build()


@pytest.fixture(scope="module")
def home_korean():
    from k3ee.home_manual import SOURCES
    from k3ee.plaza_manual import _extracted
    return read_bcma(_extracted(*SOURCES["korean_base"]))


@needs_home
def test_home_manual_has_24_korean_pages(home_built):
    import re
    manual, report = home_built
    assert check_bcma(manual) == [] and not report["problems"]
    arcs = read_bcma(manual)
    assert sorted(arcs) == ["BcmaInfo.arc", "KOR_ko_index.arc", "KOR_ko_large.arc", "KOR_ko_small.arc", "KOR_ko_texture.arc"]
    index = Layout(arcs["KOR_ko_index.arc"]["blyt/Index.bclyt"])
    meta = index.user_data(index.find("MetaData"))
    assert meta["PageNum"] == [24]
    titles = [p.text for p in index.panes if p.kind == "txt1" and (p.name.startswith("PageTitle_") or p.name.startswith("Category_0"))]
    assert not [t for t in titles if re.search(r"[぀-ヺー-ヿ一-鿿]", t)]
    assert index.find("PageTitle_008").text == "테마를 변경하기" and index.find("PageTitle_010").text == "마이 HOME 메뉴"
    for size, key in (("large", "SplitNumL"), ("small", "SplitNumS")):
        files = arcs[f"KOR_ko_{size}.arc"]
        assert page_numbers(files) == list(range(24))
        counts = []
        for number in range(24):
            prefix = f"blyt/Page_{number:03d}_{size}_"
            counts.append(sum(1 for name in files if name.startswith(prefix) and name[len(prefix):-len(".bclyt")].isdigit()))
        assert meta[key] == counts


@needs_home
def test_home_manual_keeps_korean_pages_and_renumbers_references(home_built, home_korean):
    """내용이 같은 쪽은 정발 한국판 쪽을 그대로 옮기고(쪽 번호가 바뀐 줄만 다르다), (→N)은 새 번호를 가리킨다."""
    manual, report = home_built
    new = _arc(read_bcma(manual), "_large.arc")
    old = _arc(home_korean, "_large.arc")
    for donor, base in ((0, 0), (1, 1), (3, 3), (4, 4), (6, 6), (11, 8), (19, 16), (23, 20)):
        for name, blob in old.items():
            prefix = f"blyt/Page_{base:03d}_large_"
            if not name.startswith(prefix):
                continue
            moved = new[f"blyt/Page_{donor:03d}_large_" + name[len(prefix):]]
            texts_old = [p.text for p in Layout(blob).panes if p.kind == "txt1"]
            texts_new = [p.text for p in Layout(moved).panes if p.kind == "txt1"]
            if texts_old == texts_new:
                assert moved == blob, name
            else:
                assert all(a == b or ("→" in a + b) or a[:2].isdigit() for a, b in zip(texts_old, texts_new)), name
    page14 = " ".join(p.text for name, blob in new.items() if name.startswith("blyt/Page_014_large_") for p in Layout(blob).panes if p.kind == "txt1")
    assert "전원 문제(→16)" in page14 and "수리 의뢰에 대하여(→23)" in page14 and "(→13)" not in page14
    assert len(report["renumbered"]) >= 20


@needs_home
def test_home_manual_pages_fit_and_have_no_split_words(home_built, metrics):
    manual, report = home_built
    arcs = read_bcma(manual)
    for size in ("large", "small"):
        files = _arc(arcs, f"_{size}.arc")
        for key in report["filled"]:
            page = Page(files, int(key), size)
            assert check_page(page, metrics) == [], (key, size)
            for block in page.blocks:
                panes = [t for row in sorted(block.rows, key=lambda r: r.y) for t in row.texts if t.text.strip()]
                for a, b in zip(panes, panes[1:]):
                    end, start = a.text.rstrip("\n"), b.text
                    assert not end.endswith(("→", "(→")), (key, size, block.name, end)
                    if end[-1:].isascii() and end[-1:].isalnum() and start[:1].isascii() and start[:1].isalnum():
                        # 영문 낱말이 줄 사이에서 나뉘면 안 된다. ｢2DS XL｣의 공백에서 나뉜 것만 괜찮다
                        assert end.endswith("2DS") and start.startswith("XL"), (key, size, block.name, end, start)
                for row in block.rows:
                    for pane in row.texts[:1]:
                        first = pane.text.strip()[:1]
                        # 일본어 여는 괄호 자리(x −3으로 내어 단 줄)에 괄호 아닌 글이 오면 왼쪽 테두리에 걸친다(v1024 10쪽 큰 글자 ｢에서 ｢구입｣…｣)
                        assert not (first and first not in "([{｢「『" and pane.x < 0), (key, size, block.name, pane.text)
            # 글이 옆의 화면 사진(폭 40 이상) 밑으로 들어가지 않는다(v1025 초안 10쪽 큰 글자 ｢테마의 상세 정보 화면에서｣)
            pictures = [p for layout in page.layouts.values() for p in layout.panes if p.kind == "pic1" and p.visible and p.width >= 40]
            for block in page.blocks:
                for row in block.rows:
                    for pane in row.texts:
                        text = pane.text.strip()
                        if not text or metrics.missing(text):
                            continue
                        end = pane.x + metrics.width(text, pane.font_size, pane.char_space)
                        for picture in pictures:
                            beside = picture.x > pane.x + 20 and picture.y < pane.y + pane.line_height - 2 and picture.y + picture.height > pane.y + 2
                            assert not (beside and end > picture.x + 1), (key, size, block.name, text, picture.name)


@needs_home
def test_home_manual_new_pictures_replace_japanese_screens(home_built):
    _, report = home_built
    for name in ("cap_TShop_04", "cap_TShop_menu2", "cap_TShop_01", "cap_TShop_02", "cap_MyHomemenu"):
        assert report["textures"][name + ".bclim"] == "새 그림"
    donor_only = {n for n, origin in report["textures"].items() if origin == "원본(일본판)"}
    assert donor_only == {"cap_delete.bclim", "cap_favorite.bclim", "icon_menu-olive.bclim", "icon_menu-olive_2.bclim"}


@needs_home
@pytest.mark.skipif(not (EXTRACTED.parent / "dumps" / "nus" / "000400102002D700_v32").is_dir(), reason="CDN 덤프 없음")
def test_home_manual_update_cia(home_built, tmp_path):
    import struct

    from k3ee.home_manual import BASE_TITLE, UPDATE_TITLE, UPDATE_VERSION, build_update_cia
    from k3ee.plaza_cia import tmd_chunks
    from k3ee.plaza_manual import read_plain_cia
    manual, _ = home_built
    out = tmp_path / "u.cia"
    info = build_update_cia(manual, out, tmp_path / "work")
    assert info["title_id"] == f"{UPDATE_TITLE:016X}" and info["version"] == UPDATE_VERSION
    _, ticket, tmd, contents = read_plain_cia(out)
    assert sorted(contents) == [0, 1] and all(not c["type"] & 1 for c in tmd_chunks(tmd))
    for data in contents.values():
        assert struct.unpack_from("<Q", data, 0x118)[0] == UPDATE_TITLE
    assert struct.unpack_from("<Q", contents[0], 0x108)[0] == UPDATE_TITLE
    assert struct.unpack_from("<Q", contents[1], 0x108)[0] == 0x000400000FF3FF00
    exheader = contents[0][0x200:0xA00]
    assert struct.unpack_from("<Q", exheader, 0x1C8)[0] == UPDATE_TITLE
    assert struct.unpack_from("<Q", exheader, 0x200)[0] == BASE_TITLE      # ARM11 권한의 프로그램 ID는 본편 그대로


def test_break_lines_numbers_mode_keeps_numbers_and_addresses():
    """keep_words="numbers"(Flipnote 설명서만)는 10,000·18~19쪽·www.nintendo.com/… 와 여는 괄호 뒤를 떼지 않는다.
    keep_words=True(다른 설명서)의 동작은 그대로다."""
    from k3ee.manual import _joined

    assert _joined("0", ",", "numbers") and _joined(",", "0", "numbers") and _joined("8", "쪽", "numbers")
    assert _joined("w", ".", "numbers") and _joined(".", "n", "numbers") and _joined("(", "1", "numbers")
    assert not _joined("0", ",", True) and not _joined("8", "쪽", True) and not _joined("(", "1", True)
    assert _joined("a", "b", True) and not _joined("다", ".", "numbers")
