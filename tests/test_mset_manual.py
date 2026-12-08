"""본체 설정(mset) 전자 설명서 한국어 완전판과 설명서 업데이트 CIA(docs/MANUAL.md 6절).

일본판·정발 한국판 설명서 원본(workspace/extracted)이 없으면 원본이 필요한 시험은 건너뛴다.
"""

import hashlib
import json
import re
import struct

import pytest

from k3ee.bcma import Layout, check_bcma, read_bcma
from k3ee.home_manual import home_update_title
from k3ee.manual import NO_LINE_END, FontMetrics, Page, check_page, page_numbers
from k3ee.paths import DUMPS, EXTRACTED, ROOT

SPEC = json.loads((ROOT / "modules/mset/manual/pages.json").read_text(encoding="utf-8"))
FOLDERS = ("0004001000020000_v12289", "0004001000027000_v7168", "0004009B00014202_v1024")
have_sources = EXTRACTED.is_dir() and all(list(EXTRACTED.glob(f"*/{folder}")) for folder in FOLDERS)
needs_sources = pytest.mark.skipif(not have_sources, reason="본체 설정 설명서 원본을 풀어 두지 않음")
KANA_KANJI = re.compile(r"[぀-ヺー-ヿ一-鿿]")


@pytest.fixture(scope="module")
def built():
    from k3ee.mset_manual import build
    return build()


@pytest.fixture(scope="module")
def korean():
    from k3ee.mset_manual import SOURCES
    from k3ee.plaza_manual import _extracted
    return read_bcma(_extracted(*SOURCES["korean_base"]))


@pytest.fixture(scope="module")
def metrics():
    from k3ee.plaza_manual import korean_font
    return FontMetrics(korean_font())


def _arc(arcs, suffix):
    return next(files for name, files in arcs.items() if name.endswith(suffix))


def _texts(files, number, size):
    prefix = f"blyt/Page_{number:03d}_{size}_"
    return [p.text for name in sorted(files) if name.startswith(prefix) for p in Layout(files[name]).panes if p.kind == "txt1"]


# ── HOME 메뉴가 찾는 업데이트 타이틀 ID(정적 분석) ─────────────────────────

def test_home_update_title_formula():
    assert home_update_title(0x0004001000027000) == 0x0004000E00027000       # 본체 설정 → 이 CIA의 타이틀
    assert home_update_title(0x0004000000055D00) == 0x0004000E00055D00       # 보통 게임: 0004000E + 같은 하위
    assert home_update_title(0x000400102002D700) == 0x0004000E0002D700       # New 전용 앱: 하위 맨 위 니블이 빠진다


def test_update_title_matches_titles_json():
    from k3ee.mset_manual import BASE_TITLE, UPDATE_TITLE
    assert BASE_TITLE == 0x0004001000027000
    assert UPDATE_TITLE == home_update_title(BASE_TITLE)


# ── 설명서 ──────────────────────────────────────────────────────────────

@needs_sources
def test_mset_manual_has_32_pages_and_korean_index(built):
    manual, report = built
    assert check_bcma(manual) == [] and not report["problems"]
    arcs = read_bcma(manual)
    assert sorted(arcs) == ["BcmaInfo.arc", "KOR_ko_index.arc", "KOR_ko_large.arc", "KOR_ko_small.arc", "KOR_ko_texture.arc"]
    index = Layout(arcs["KOR_ko_index.arc"]["blyt/Index.bclyt"])
    meta = index.user_data(index.find("MetaData"))
    assert meta["PageNum"] == [32]
    titles = [p.text for p in index.panes if p.kind == "txt1" and (p.name.startswith("PageTitle_") or p.name.startswith("Category_0"))]
    assert titles and not [t for t in titles if KANA_KANJI.search(t)]
    for name, text in SPEC["titles"].items():
        assert index.find(name).text == text, name
    assert index.find("PageTitle_022").text == "PC에서의 microSD 카드 관리"
    for size, key in (("large", "SplitNumL"), ("small", "SplitNumS")):
        files = arcs[f"KOR_ko_{size}.arc"]
        assert page_numbers(files) == list(range(32))
        counts = []
        for number in range(32):
            prefix = f"blyt/Page_{number:03d}_{size}_"
            counts.append(sum(1 for name in files if name.startswith(prefix) and name[len(prefix):-len(".bclyt")].isdigit()))
        assert meta[key] == counts


@needs_sources
def test_restored_settings_have_instructions_in_both_manual_sizes(built):
    arcs = read_bcma(built[0])
    for size in ("large", "small"):
        files = _arc(arcs, f"_{size}.arc")
        wifi = " ".join(_texts(files, 7, size))
        parental = " ".join(_texts(files, 16, size))
        for text in ("라쿠라쿠 무선 스타트", "녹색", "주황색", "접속 테스트"):
            assert text in wifi
        for text in ("Miiverse", "투고만", "열람"):
            assert text in parental


@needs_sources
def test_mset_banner_uses_overseas_common_and_korean_title_and_audio():
    from k3ee.mset_base import restore_banner
    from k3ee.mset_manual import SOURCES
    from k3ee.plaza_manual import _extracted
    from k3ee.swapdoodle_banner import KOREA_SLOT, _model, read_cbmd

    def banner(source):
        tid, version, _ = SOURCES[source]
        return _extracted(tid, version, "exefs/banner.bin")

    korea, japan = banner("korean_base"), banner("donor")
    korean_models, korean_audio = read_cbmd(korea)
    japanese_models, japanese_audio = read_cbmd(japan)
    restored = restore_banner(korea, japan)
    models, audio = read_cbmd(restored)
    assert [slot for slot, offset in enumerate(models) if offset] == [0, KOREA_SLOT]
    assert _model(restored, models, audio, 0) == _model(japan, japanese_models, japanese_audio, 0)
    assert _model(restored, models, audio, KOREA_SLOT) == _model(korea, korean_models, korean_audio, KOREA_SLOT)
    assert restored[audio:] == korea[korean_audio:]


def test_mset_stock_mixed_ncch_encryption_round_trip(tmp_path):
    from pyctr.type.cia import CIAReader
    from pyctr.type.ncch import NCCHSection

    from k3ee.cia import build_cia
    from k3ee.mset_base import BASE_TITLE, BASE_VERSION
    from k3ee.paths import ensure_boot9
    from k3ee.plaza_cia import encrypt_ncch_like, read_cia

    cdn = DUMPS / "nus" / f"{BASE_TITLE:016X}_v{BASE_VERSION}"
    if not cdn.exists() or ensure_boot9() is None:
        pytest.skip("본체 설정 CDN 파일 또는 boot9가 없음")
    cia = tmp_path / "stock.cia"
    build_cia(cdn, cia)
    _, _, _, apps = read_cia(cia, tmp_path / "plain")
    with CIAReader(cia) as reader:
        for index, method in ((0, 1), (1, 0)):
            with reader.contents[index].open_raw_section(NCCHSection.Raw) as stream:
                raw = stream.read()
            assert raw[0x18B] == method
            assert encrypt_ncch_like(apps[index].read_bytes(), raw[:0x200]) == raw


@needs_sources
def test_mset_manual_filled_pages_are_korean_and_fit(built, metrics):
    from k3ee.mset_manual import CHANGED_PAGES, NEW_PAGES
    manual, report = built
    assert sorted(report["filled"]) == sorted(NEW_PAGES + CHANGED_PAGES)
    arcs = read_bcma(manual)
    for size in ("large", "small"):
        files = _arc(arcs, f"_{size}.arc")
        for key in report["filled"]:
            page = Page(files, int(key), size)
            for name in SPEC["wide_blocks"].get(key, []):        # 빌드와 같이: 단계 번호 칸 블록은 글 상자 폭까지
                block = page.block(name)
                block.width = max(p.x + p.width for row in block.rows for p in row.texts) - block.x
            assert check_page(page, metrics) == [], (key, size)
            texts = _texts(files, int(key), size)
            assert not [t for t in texts if KANA_KANJI.search(t)], (key, size)
            for block in page.blocks:
                for row in block.rows:
                    for pane in row.texts[:1]:
                        start = pane.text.strip()[:1]
                        # 일본어 여는 괄호 자리(왼쪽으로 내어 단 줄)에 괄호 아닌 글이 남으면 왼쪽 테두리에 걸친다(Azahar 구형 프로필에서 본 것)
                        assert not (start and start not in NO_LINE_END and pane.x < 0), (key, size, block.name, pane.text)


@needs_sources
def test_mset_manual_headings_break_between_words(built):
    """큰 글자의 제목 줄은 낱말 사이에서 나뉜다(한 글자만 다음 줄로 넘어가지 않는다)."""
    files = _arc(read_bcma(built[0]), "_large.arc")
    expect = {(3, "TextBox_12"): ["닌텐도 네트워크 ID를", "등록하기"],
              (3, "TextBox_33"): ["다른 3DS 시리즈 본체를", "가지고 계신 분께"],
              (22, "TextBox_29"): ["PC에서의 microSD 카드", "관리에 관한 주의"]}
    expect[(2, "TextBox_02")] = ["닌텐도 e숍에서 무료", "소프트웨어나 체험판", "소프트웨어를 다운로드", "Miiverse(미버스)에서의",
                                 "커뮤니케이션", "닌텐도 e숍의 잔액을 Wii U와", "공유"]        # 짧은 글머리표도 한 글자만 넘기지 않는다
    for (number, name), rows in expect.items():
        block = Page(files, number, "large").block(name)
        got = ["".join(p.text for p in r.texts).strip() for r in block.rows if r.texts]
        assert [g for g in got if g] == rows, (number, name, got)
    small = Page(_arc(read_bcma(built[0]), "_small.arc"), 2, "small").block("TextBox_02")
    got = ["".join(p.text for p in r.texts).strip() for r in small.rows if r.texts]
    assert "Miiverse(미버스)에서의 커뮤니케이션" in got


@needs_sources
def test_mset_manual_keeps_korean_pages_and_renumbers_references(built, korean):
    """일본판 쪽에 짝지은 정발 한국판 쪽은 그대로 옮기고(쪽 번호가 바뀐 줄만 다르다), (→N)은 새 번호를 가리킨다."""
    manual, report = built
    arcs = read_bcma(manual)
    assert len(report["kept"]) == 24
    for size in ("large", "small"):
        new, old = _arc(arcs, f"_{size}.arc"), _arc(korean, f"_{size}.arc")
        for donor, base in SPEC["page_map"].items():
            if donor in report["filled"]:
                continue
            prefix_old, prefix_new = f"blyt/Page_{int(base):03d}_{size}_", f"blyt/Page_{int(donor):03d}_{size}_"
            for name, blob in old.items():
                if not name.startswith(prefix_old):
                    continue
                moved = new[prefix_new + name[len(prefix_old):]]
                a = [p.text for p in Layout(blob).panes if p.kind == "txt1"]
                b = [p.text for p in Layout(moved).panes if p.kind == "txt1"]
                if a == b:
                    assert moved == blob, (size, name)
                else:
                    assert all(x == y or "→" in x + y or "페이지" in x + y for x, y in zip(a, b)), (size, name)
    # 정발 한국판처럼 ｢(→23페이｣ / ｢지)｣로 줄이 나뉠 수 있어 글 상자를 이어 붙여 본다
    page26 = "".join(_texts(_arc(arcs, "_small.arc"), 25, "small")).replace("\n", "")
    assert "(→28, 29, 30페이지)" in page26 and "(→32페이지)" in page26 and "(→24, 25, 26" not in page26
    page20 = "".join(_texts(_arc(arcs, "_small.arc"), 19, "small")).replace("\n", "")
    for ref in ("(→21페이지)", "(→22페이지)", "(→23페이지)", "(→24페이지)", "(→25페이지)"):
        assert ref in page20, ref
    for size in ("large", "small"):
        raku = "".join(_texts(_arc(arcs, f"_{size}.arc"), 7, size)).replace("\n", "")
        assert "(→10페이지)" in raku
    assert len(report["renumbered"]) == 30


@needs_sources
def test_mset_manual_microsd_page_says_new_only(built):
    """PC에서의 microSD 카드 관리는 일본판(구형·New 공통 설명서)처럼 모든 기종에 두고 첫 문장에 New 계열 전용이라고 적는다."""
    for size in ("large", "small"):
        text = "".join(_texts(_arc(read_bcma(built[0]), f"_{size}.arc"), 22, size)).replace("\n", "").replace(" ", "")
        assert text.startswith("New3DS/New3DSXL/New2DSXL에서만사용할수있는기능입니다."), size


@needs_sources
def test_mset_manual_new_pictures(built):
    _, report = built
    assert report["pictures"] == [f"MSET_cap_{n}.bclim" for n in ("03", "03_02", 24, 38, 39, 40, 41, 42, 43, 44)]
    for name in report["pictures"]:
        assert report["textures"][name] == "새 그림"
    donor_only = sorted(n for n, origin in report["textures"].items() if origin == "원본(일본판)")
    assert donor_only == sorted(f"{n}.bclim" for n in SPEC["donor_pictures"])


@needs_sources
def test_mset_access_point_pictures_have_three_buttons_and_korean_labels(built, korean):
    """화면 7~11쪽의 접속 설정 방법 그림: 위·아래(액세스 포인트를 검색·수동 설정·뒤로)는 정발 한국판 화소, 가운데 버튼 줄은 일본판(라쿠라쿠 포함 세 버튼)."""
    from k3ee.manual_pics import load
    from k3ee.mset_manual import SOURCES
    from k3ee.plaza_manual import _extracted

    new = _arc(read_bcma(built[0]), "_texture.arc")
    kr = _arc(korean, "_texture.arc")
    jp = _arc(read_bcma(_extracted(*SOURCES["donor"])), "_texture.arc")
    for name, top, bottom in (("MSET_cap_03", 23, 42), ("MSET_cap_03_02", 36, 63)):
        path = f"timg/{name}.bclim"
        got, k, j = (load(t[path])[0].convert("RGB") for t in (new, kr, jp))
        width, height = got.size

        def diff(a, b, box):
            pa, pb = a.crop(box).tobytes(), b.crop(box).tobytes()
            return sum(abs(x - y) for x, y in zip(pa, pb)) / len(pa)

        # ETC1로 다시 눌러 담으므로 화소가 조금 다를 수 있다: 가까운 쪽과 먼 쪽을 견준다
        for box in ((0, 0, width, top), (0, bottom, width, height)):
            assert diff(got, k, box) < diff(got, j, box) / 3, (name, box)
        middle = (0, top + 2, width, bottom - 2)
        assert diff(got, j, middle) < diff(got, k, middle) / 3, name


@needs_sources
@pytest.mark.skipif(not (EXTRACTED.is_dir() and list(EXTRACTED.glob("*/000400102002D700_v32"))
                         and list(EXTRACTED.glob("*/0004001000027800_v5120"))), reason="HOME 메뉴·광장 설명서 원본 없음")
def test_manual_viewer_route_uses_builds_with_korean_pictures():
    """전자 설명서 뷰어 경로(manual-viewer 모듈)는 그림까지 한국어인 빌드를 싣는다(일본판 사진을 별칭으로 싣는 text_only 빌드가 아니다)."""
    from k3ee import home_manual, mset_manual, plaza_manual
    from k3ee.manual_library import build_files
    from k3ee.titles import lookup

    files = build_files(ROOT)
    for mod, ref in ((mset_manual, (mset_manual.NAME, "kor", "app")), (plaza_manual, (plaza_manual.PLAZA, "kor", "app")),
                     (home_manual, ("HOME Menu manual (New 3DS)", "kor", "app"))):
        data = files[f"k3/{lookup(*ref)[-8:].upper()}"]
        assert data == mod.build()[0], ref
        assert not [n for n in _arc(read_bcma(data), "_texture.arc") if "k3ee-jp-" in n], ref


# ── 고친 설명서 도구가 다른 설명서 결과를 바꾸지 않았는지 ────────────────────

HOME_MANUAL_SHA256 = "e22bdae9a3555bc125e99875a0bc4a8d158f2d90948a0fd767e47416ce694505"     # v1025(10쪽 큰 글자 왼쪽 테두리·3쪽 큰 글자 제목 두 곳). v1024는 06a49df2…


@pytest.mark.skipif(not (EXTRACTED.is_dir() and list(EXTRACTED.glob("*/000400102002D700_v32"))), reason="HOME 메뉴 설명서 원본 없음")
def test_home_manual_unchanged_by_shared_tool_changes():
    from k3ee.home_manual import build
    assert hashlib.sha256(build()[0]).hexdigest() == HOME_MANUAL_SHA256


# ── 업데이트 CIA ─────────────────────────────────────────────────────────

@needs_sources
@pytest.mark.skipif(not (DUMPS / "nus" / "0004001000027000_v7168").is_dir(), reason="CDN 덤프 없음")
def test_mset_manual_update_cia(built, tmp_path):
    from k3ee.mset_manual import BASE_TITLE, UPDATE_TITLE, UPDATE_VERSION, build_update_cia
    from k3ee.plaza_cia import tmd_chunks
    from k3ee.plaza_manual import read_plain_cia
    out = tmp_path / "u.cia"
    info = build_update_cia(built[0], out, tmp_path / "work")
    assert info["title_id"] == "0004000E00027000" and info["version"] == UPDATE_VERSION == 1024
    _, _, tmd, contents = read_plain_cia(out)
    assert sorted(contents) == [0, 1] and all(not c["type"] & 1 for c in tmd_chunks(tmd))
    assert struct.unpack_from(">Q", tmd, 0x18C)[0] == UPDATE_TITLE
    for data in contents.values():
        assert struct.unpack_from("<Q", data, 0x118)[0] == UPDATE_TITLE
    assert struct.unpack_from("<Q", contents[0], 0x108)[0] == UPDATE_TITLE
    assert struct.unpack_from("<Q", contents[1], 0x108)[0] == 0x000400000FF3FF00
    assert contents[0][0x188 + 5] & 0x02 and not contents[1][0x188 + 5] & 0x02          # 콘텐츠 0은 CXI, 1은 CFA
    exheader = contents[0][0x200:0xA00]
    assert struct.unpack_from("<Q", exheader, 0x1C8)[0] == UPDATE_TITLE
    assert struct.unpack_from("<Q", exheader, 0x200)[0] == BASE_TITLE      # ARM11 권한의 프로그램 ID는 본편 그대로(mset IPS가 그대로 걸린다)
