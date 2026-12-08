"""마리오와 함께 사진(미국판 v0) 한국어 전자 설명서와 설명서 업데이트(docs/MARIO_PHOTO.md 7절).

미국판 설명서 원본·정발 한국판 BcmaInfo·앱 화면(app-shots)이 없으면 그것이 필요한 시험은 건너뛴다.
"""

import json
import struct

import pytest

from k3ee.bcma import Layout, check_bcma, read_bcma
from k3ee.manual import FontMetrics, Page, check_page, page_numbers
from k3ee.paths import BUILD, EXTRACTED, ROOT

SPEC = json.loads((ROOT / "modules/mario-photo/manual/pages.json").read_text(encoding="utf-8"))
RECIPE = json.loads((ROOT / "modules/mario-photo/manual/pictures.json").read_text(encoding="utf-8"))
SOURCE = EXTRACTED / "usa" / "0004000000130500_v0" / "content1" / "romfs" / "Manual.bcma"
JPN = EXTRACTED / "jpn" / "00040000000B4600_v0" / "content1" / "romfs" / "Manual.bcma"
KOR_INFO = EXTRACTED / "kor" / "0004001000027000_v7168" / "content1" / "romfs" / "Manual.bcma"
APP_SHOTS = BUILD / "mario-photo-manual" / "app-shots"
CIA = BUILD / "mario-photo-manual" / "cia" / "mario-photo-manual-kor-v1025.cia"   # v1024는 remaster 0이라 쓰이지 않음(test_update_version)
needs_sources = pytest.mark.skipif(
    not (SOURCE.exists() and KOR_INFO.exists() and JPN.exists() and (APP_SHOTS / "pict_step_1.png").exists()),
    reason="설명서 원본·앱 화면을 풀어 두지 않음")
TOC_LIMIT = 280            # 목차 단추가 글을 ｢…｣로 자르는 폭(격리 Azahar: 298에서 잘리고 193은 다 나온다)


@pytest.fixture(scope="module")
def built():
    from k3ee.mario_photo_manual import build_default
    return build_default()


@pytest.fixture(scope="module")
def original():
    return read_bcma(SOURCE.read_bytes())


@pytest.fixture(scope="module")
def font():
    from k3ee.plaza_manual import korean_font
    return FontMetrics(korean_font())


def _layouts(files, number, size):
    prefix = f"blyt/Page_{number:03d}_{size}_"
    return [(name, Layout(files[name])) for name in sorted(files) if name.startswith(prefix) and name.endswith(".bclyt")]


@needs_sources
def test_korean_slot_official_bcmainfo_and_merged_common_textures(built, original):
    """언어 자리는 KOR_ko, BcmaInfo는 정발 한국판과 바이트까지 같다. 그 BcmaInfo는 그림 묶음을 KOR_ko_texture.arc 하나만 적으므로
    공통 그림 33장을 거기에 합친다(빼면 격리 Azahar에서 공통 그림이 뜨지 않았다). 쪽 짜임은 원본 그대로."""
    manual, _ = built
    arcs = read_bcma(manual)
    assert list(arcs) == ["BcmaInfo.arc", "KOR_ko_index.arc", "KOR_ko_large.arc", "KOR_ko_small.arc", "KOR_ko_texture.arc"]
    assert arcs["BcmaInfo.arc"] == read_bcma(KOR_INFO.read_bytes())["BcmaInfo.arc"]
    info = Layout(arcs["BcmaInfo.arc"]["blyt/BcmaInfo.bclyt"])
    assert info.user_data(info.find("KOR_ko")) == {"TexResNum": [1], "TexRes_0000": "KOR_ko_texture.arc"}
    assert check_bcma(manual) == []
    texture = arcs["KOR_ko_texture.arc"]
    assert set(texture) == set(original["Common_texture.arc"]) | set(original["USA_en_texture.arc"])
    for path, blob in original["Common_texture.arc"].items():
        assert texture[path] == blob                         # 공통 그림은 바이트까지 원본
    for part in ("large", "small"):
        assert sorted(arcs[f"KOR_ko_{part}.arc"]) == sorted(original[f"USA_en_{part}.arc"])


@needs_sources
def test_index_six_korean_pages_titles_fit_the_toc(built, original, font):
    arcs = read_bcma(built[0])
    new = Layout(arcs["KOR_ko_index.arc"]["blyt/Index.bclyt"])
    old = Layout(original["USA_en_index.arc"]["blyt/Index.bclyt"])
    assert new.user_data(new.find("MetaData")) == old.user_data(old.find("MetaData"))
    assert page_numbers(arcs["KOR_ko_large.arc"]) == list(range(6))
    for name, text in SPEC["titles"].items():
        pane = new.find(name)
        assert pane.text == text
        assert font.width(text, pane.font_size) <= TOC_LIMIT, name


@needs_sources
def test_every_page_is_korean_fits_and_clears_pictures(built, font):
    """두 크기 모든 쪽: 옮기지 않은 영어 없음, 글이 블록·글 상자 안, 글이 화면 사진·그 틀에 걸치지 않음(빌드도 같은 검사로 멈춘다)."""
    from k3ee.mario_photo_manual import leftover, overlaps
    arcs = read_bcma(built[0])
    for size in ("large", "small"):
        files = arcs[f"KOR_ko_{size}.arc"]
        for number in page_numbers(files):
            page = Page(files, number, size)
            assert check_page(page, font) == [], (size, number)
            assert overlaps(page, font, f"{number:03d}") == [], (size, number)
            for layout in page.layouts.values():
                for pane in layout.panes:
                    if pane.kind == "txt1":
                        assert not leftover(pane.text), (size, number, pane.name, pane.text)


@needs_sources
def test_button_glyphs_and_icons_stay_on_their_pages(built, original):
    """버튼 글자(Ⓐ·Ⓑ·Ⓧ·Ⓨ·L·R·십자 버튼·슬라이드 패드)와 글 줄의 아이콘이 원본과 같은 쪽에 같은 수만큼 있다."""
    arcs = read_bcma(built[0])
    for size in ("large", "small"):
        for number in range(6):
            def glyphs(files, prefix):
                text = "".join(p.text for _, lay in _layouts(files, number, size) for p in lay.panes if p.kind == "txt1")
                return sorted(ch for ch in text if 0xE000 <= ord(ch) < 0xE100)
            assert glyphs(arcs[f"KOR_ko_{size}.arc"], "KOR_ko") == glyphs(original[f"USA_en_{size}.arc"], "USA_en"), (size, number)


@needs_sources
def test_emphasis_panes_hold_only_the_quoted_names(built, original):
    """1쪽에서 원본이 검은 글자로 강조한 글 상자(Health and Safety Information, Open)에는 ｢안전을 위한 주의사항｣·｢열기｣만 들어간다."""
    arcs = read_bcma(built[0])
    for size in ("large", "small"):
        old = dict(_layouts(original[f"USA_en_{size}.arc"], 0, size))
        new = dict(_layouts(arcs[f"KOR_ko_{size}.arc"], 0, size))
        emphasized = []
        for name, layout in old.items():
            for a, b in zip(layout.panes, new[name].panes):
                if a.kind == "txt1" and a.text.strip() and a.color.hex() == "000000ff":
                    emphasized.append(b.text.strip())
        joined = "".join(emphasized)
        assert joined.replace("｢안전을 위한 주의사항｣", "").replace("｢열기｣", "") == "", (size, emphasized)


@needs_sources
def test_pictures_changed_keep_format_and_the_rest_are_original(built, original):
    from k3ee.manual_pics import load
    arcs = read_bcma(built[0])
    new, old = arcs["KOR_ko_texture.arc"], original["USA_en_texture.arc"]
    changed = {f"timg/{name}.bclim" for name in RECIPE if not name.startswith("_")}
    assert changed == set(old)                                # 언어 그림 5장 모두 한국어
    for path in old:
        a, fa = load(old[path])
        b, fb = load(new[path])
        assert fa == fb and len(new[path]) == len(old[path])
        assert new[path] != old[path]
    # 35cm: 일본판 그림의 왼쪽 위를 그대로 옮겼다
    jp = read_bcma(JPN.read_bytes())["JPN_ja_texture.arc"]["timg/illust_AR_4.bclim"]
    assert load(new["timg/illust_AR_4.bclim"])[0].crop((0, 0, 46, 24)).tobytes() == load(jp)[0].crop((0, 0, 46, 24)).tobytes()


def test_update_id_is_what_home_and_ns_look_for():
    from k3ee.home_manual import home_update_title
    from k3ee.titles import lookup
    base = int(lookup("Photos with Mario", "usa", "eshop-app"), 16)
    update = int(lookup("Photos with Mario", "usa", "update"), 16)
    assert update == home_update_title(base) == 0x0004000E00130500


@pytest.fixture
def _quiet_faulthandler():
    import faulthandler
    enabled = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if enabled:
        faulthandler.enable()


def test_ns_uses_the_update_manual_only_when_newer(_quiet_faulthandler):
    """순정 NS(0x111454)는 이 앱(고유 ID 0x1305)에 업데이트 0004000E00130500를 SD에서 찾고, 확장 헤더 remaster가 본편보다 높을 때만 그 설명서를 쓴다."""
    from k3ee import manual_route
    if not manual_route.available():
        pytest.skip("NS·HOME 코드를 풀어 두지 않음")
    base = 0x0004000000130500
    assert manual_route.ns_update_formula(base) == 0x0004000E00130500
    used = manual_route.ns_lock_uses_update(base, 1, 0)          # remaster 1(v1025) > 본편 0
    assert used["uses_update"] and used["lookups"][0] == {"title": "0004000E00130500", "media": "sd"}
    assert not manual_route.ns_lock_uses_update(base, 0, 0)["uses_update"]


@pytest.mark.skipif(not CIA.exists(), reason="설명서 업데이트 CIA를 만들지 않음")
def test_update_cia_matches_the_verified_plaza_model():
    """실기 확인된 광장 업데이트와 같은 꼴: 콘텐츠 0 CXI·1 CFA, 두 프로그램 ID = 업데이트 ID, 실행 파일 파티션 = 업데이트 ID,
    설명서 CFA 파티션은 본편 설명서의 것 그대로, 확장 헤더 ARM11 프로그램 ID = 본편(LayeredFS 폴더 그대로), 암호화 표시 없음, 해시는 TMD와 같다."""
    import hashlib

    from k3ee.paths import ensure_boot9
    from k3ee.plaza_cia import tmd_chunks
    from k3ee.plaza_manual import read_plain_cia
    ensure_boot9()
    _, ticket, tmd, contents = read_plain_cia(CIA)
    assert struct.unpack_from(">QH", tmd, 0x18C)[0] == 0x0004000E00130500
    assert struct.unpack_from(">H", tmd, 0x1DC)[0] == 1025
    assert struct.unpack_from("<H", contents[0], 0x200 + 0x0E)[0] == 1      # 확장 헤더 remaster
    chunks = tmd_chunks(tmd)
    assert [c["index"] for c in chunks] == [0, 1]
    for c in chunks:
        data = contents[c["index"]]
        assert hashlib.sha256(data).digest() == bytes(tmd[c["at"] + 0x10:c["at"] + 0x30]) and not c["type"] & 1
        assert struct.unpack_from("<Q", data, 0x118)[0] == 0x0004000E00130500
    assert struct.unpack_from("<Q", contents[0], 0x108)[0] == 0x0004000E00130500
    assert struct.unpack_from("<Q", contents[1], 0x108)[0] == 0x0005000000130500
    assert contents[0][0x188 + 5] & 0x02 and not contents[1][0x188 + 5] & 0x02          # CXI / CFA
    exheader = contents[0][0x200:0x600]
    assert struct.unpack_from("<Q", exheader, 0x200)[0] == 0x0004000000130500
    assert struct.unpack_from("<Q", exheader, 0x1C8)[0] == 0x0004000E00130500
