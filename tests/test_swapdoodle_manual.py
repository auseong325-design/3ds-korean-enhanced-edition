"""일러스트 교환 일기(일본판 v4176) 한국어 전자 설명서와 설명서 업데이트 CIA(docs/SWAPDOODLE.md 13절).

일본판 설명서 원본(workspace/extracted)이 없으면 원본이 필요한 시험은 건너뛴다.
"""

import json
import re
import struct

import pytest

from k3ee.bcma import Layout, check_bcma, read_bcma
from k3ee.manual import FontMetrics, Page, page_numbers
from k3ee.paths import EXTRACTED, ROOT

SPEC = json.loads((ROOT / "modules/swapdoodle/manual/pages.json").read_text(encoding="utf-8"))
SOURCE = EXTRACTED / "jpn" / "00040000001A2C00_v4176" / "content1" / "romfs" / "Manual.bcma"
KOR_INFO = EXTRACTED / "kor" / "0004001000027000_v7168" / "content1" / "romfs" / "Manual.bcma"
needs_sources = pytest.mark.skipif(not (SOURCE.exists() and KOR_INFO.exists()), reason="설명서 원본을 풀어 두지 않음")
REF = re.compile(r"→\s*(\d+)")


@pytest.fixture(scope="module")
def built():
    from k3ee.swapdoodle_manual import build_default
    return build_default()


@pytest.fixture(scope="module")
def original():
    return read_bcma(SOURCE.read_bytes())


def _texts(files, number, size):
    prefix = f"blyt/Page_{number:03d}_{size}_"
    return [p for name in sorted(files) if name.startswith(prefix) for p in Layout(files[name]).panes if p.kind == "txt1"]


@needs_sources
def test_korean_language_slot_with_official_bcmainfo(built, original):
    """언어 자리는 KOR_ko(한국 본체가 한국어 글꼴로 연다), BcmaInfo는 정발 한국판 설명서의 것과 바이트까지 같다."""
    manual, _ = built
    arcs = read_bcma(manual)
    assert list(arcs) == ["BcmaInfo.arc", "KOR_ko_index.arc", "KOR_ko_large.arc", "KOR_ko_small.arc", "KOR_ko_texture.arc"]
    assert arcs["BcmaInfo.arc"] == read_bcma(KOR_INFO.read_bytes())["BcmaInfo.arc"]
    assert check_bcma(manual) == []
    for part in ("large", "small"):          # 쪽 짜임(조각 파일 이름·수)은 원본과 같다
        assert sorted(arcs[f"KOR_ko_{part}.arc"]) == sorted(original[f"JPN_ja_{part}.arc"])


@needs_sources
def test_index_has_13_korean_pages_and_same_split_counts(built, original):
    from k3ee.swapdoodle_manual import leftover
    arcs = read_bcma(built[0])
    new = Layout(arcs["KOR_ko_index.arc"]["blyt/Index.bclyt"])
    old = Layout(original["JPN_ja_index.arc"]["blyt/Index.bclyt"])
    assert new.user_data(new.find("MetaData")) == old.user_data(old.find("MetaData"))
    assert page_numbers(arcs["KOR_ko_large.arc"]) == list(range(13))
    for name, text in SPEC["titles"].items():
        assert new.find(name).text == text
    assert not [p.text for p in new.panes if p.kind == "txt1" and leftover(p.text)]
    assert new.find("PageTitle_007").text == "시작하기"      # 앱 문구 ｢전자설명서 ｢8 시작하기｣의 맨 아래｣가 가리키는 쪽


@needs_sources
def test_no_japanese_left_and_references_kept(built, original):
    """모든 쪽·두 크기에 가나·한자가 없고, 쪽마다 ｢(→N)｣ 참조 번호가 원본과 같다."""
    from k3ee.swapdoodle_manual import leftover
    arcs = read_bcma(built[0])
    for size in ("large", "small"):
        for number in range(13):
            new = _texts(arcs[f"KOR_ko_{size}.arc"], number, size)
            old = _texts(original[f"JPN_ja_{size}.arc"], number, size)
            assert not [p.text for p in new if leftover(p.text)], (size, number)
            refs_new = sorted(REF.findall("".join(p.text for p in new).replace("\n", "")))
            refs_old = sorted(REF.findall("".join(p.text for p in old).replace("\n", "").replace("（", "(")))
            assert refs_new == refs_old, (size, number, refs_new, refs_old)


@needs_sources
def test_pages_fit(built):
    from k3ee.manual import check_page
    from k3ee.plaza_manual import korean_font
    font = FontMetrics(korean_font())
    arcs = read_bcma(built[0])
    for size in ("large", "small"):
        for number in range(13):
            page = Page(arcs[f"KOR_ko_{size}.arc"], number, size)
            assert check_page(page, font) == [], (size, number)


@needs_sources
def test_outdented_lead_panes_keep_their_place(built, original):
    """대시 목록 ｢-｣, 단계 번호 ｢1｣·｢.｣ 같은 앞머리 칸은 원본 자리 그대로다(자동 채우기의 내어쓰기 되돌림에 끌려가지 않는다)."""
    arcs = read_bcma(built[0])
    for size in ("large", "small"):
        for number in range(13):
            prefix = f"blyt/Page_{number:03d}_{size}_"
            for name, blob in original[f"JPN_ja_{size}.arc"].items():
                if not name.startswith(prefix) or name.endswith("info.bclyt"):
                    continue
                new = {p.name: p for p in Layout(arcs[f"KOR_ko_{size}.arc"][name]).panes if p.kind == "txt1"}
                for p in Layout(blob).panes:
                    if p.kind == "txt1" and p.text.strip() in ("-", "1", "2", "3", "4", "."):
                        assert abs(new[p.name].x - p.x) < 0.01 and new[p.name].text.strip() == p.text.strip(), (size, name, p.name)


@needs_sources
def test_service_end_notes_and_no_new_server_claims(built):
    """인터넷 기능 쪽(3·6·10쪽)에 닌텐도 3DS 온라인 서비스 종료(2024년 4월 8일)를 적고, 대체 서버는 언급하지 않는다."""
    arcs = read_bcma(built[0])
    for number in (2, 5, 9):
        for size in ("large", "small"):
            text = "".join(p.text for p in _texts(arcs[f"KOR_ko_{size}.arc"], number, size)).replace("\n", "")
            assert "2024년 4월 8일" in text, (number, size)
    every = "".join(p.text for size in ("large", "small") for n in range(13) for p in _texts(arcs[f"KOR_ko_{size}.arc"], n, size))
    for word in ("Pretendo", "프리텐도", "사설 서버", "대체 서버"):
        assert word not in every


@needs_sources
def test_pictures_only_listed_ones_change(built, original):
    from k3ee.ctrtex import bclim_info
    arcs = read_bcma(built[0])
    new, old = arcs["KOR_ko_texture.arc"], original["JPN_ja_texture.arc"]
    changed = sorted(p.split("/")[-1][:-6] for p in old if new[p] != old[p])
    recipe = json.loads((ROOT / "modules/swapdoodle/manual/pictures.json").read_text(encoding="utf-8"))
    assert changed == sorted(k for k in recipe if not k.startswith("_"))
    assert len(changed) == 16
    for path in old:
        assert len(new[path]) == len(old[path]) and bclim_info(new[path]) == bclim_info(old[path]), path


def test_manual_update_title_follows_home_rule():
    from k3ee.home_manual import home_update_title
    from k3ee.titles import lookup
    name = "Swapdoodle (イラスト交換日記)"
    assert int(lookup(name, "jpn", "update"), 16) == home_update_title(int(lookup(name, "jpn", "eshop-app"), 16))


@needs_sources
@pytest.mark.skipif(not list((ROOT / "workspace/dumps/jpn").glob("00040000001A2C00*.cia")) if (ROOT / "workspace/dumps/jpn").is_dir() else True,
                    reason="소유자 본편 CIA 없음")
def test_update_cia(built, tmp_path):
    import importlib.util

    from k3ee.home_manual import build_manual_update_cia
    from k3ee.plaza_cia import tmd_chunks
    from k3ee.plaza_manual import read_plain_cia
    spec = importlib.util.spec_from_file_location("bsc", ROOT / "scripts" / "build_swapdoodle_cia.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    base = module.build(out=tmp_path / "base")["path"]
    out = tmp_path / "u.cia"
    info = build_manual_update_cia(built[0], out, tmp_path / "work", 0x00040000001A2C00, 4176, 0x0004000E001A2C00, 1024,
                                   base_cia=base)
    assert info["title_id"] == "0004000E001A2C00" and info["version"] == 1024
    _, _, tmd, contents = read_plain_cia(out)
    _, _, _, base_contents = read_plain_cia(base)
    chunks = tmd_chunks(tmd)
    assert [c["index"] for c in chunks] == [0, 1] and all(not c["type"] & 1 for c in chunks)
    for data in contents.values():
        assert struct.unpack_from("<Q", data, 0x118)[0] == 0x0004000E001A2C00
    assert struct.unpack_from("<Q", contents[1], 0x108)[0] == 0x000400000FF3FF00
    exheader = contents[0][0x200:0xA00]
    assert struct.unpack_from("<Q", exheader, 0x1C8)[0] == 0x0004000E001A2C00
    assert struct.unpack_from("<Q", exheader, 0x200)[0] == 0x00040000001A2C00          # Luma luma/titles 폴더는 본편 ID 그대로
    assert len(contents[0]) == len(base_contents[0])
