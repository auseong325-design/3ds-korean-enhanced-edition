"""닌텐도 비디오(일본판 v3072)·어느새 TV(v3072) 한국어화: 문구 표의 글자·줄 폭, 일본판이 문구 파일 하나만 읽는다는 근거,
로고 그림만 바뀌는지를 고정한다(docs/NINTENDO_VIDEO.md 5절, docs/ITSUNOMA_TV.md 7절). 원본을 풀어 두지 않았으면 건너뛴다."""
from __future__ import annotations

import hashlib

import pytest

from k3ee import easter
from k3ee.darc import read_darc
from k3ee.manual_pics import load
from k3ee.paths import EXTRACTED, ROOT

APPS = {  # 모듈: (원본 폴더, 문구 파일, 번역 JSON, 로고 그림, 빌더)
    "nintendo-video": ("jpn/000400000004A900_v3072", "message/JP/EasterWorld.msbt", "EasterWorld.json",
                       "logo/timg/logo_jp.bclim", "k3ee.nintendo_video"),
    "itsunoma-tv": ("jpn/0004000000034700_v3072", "message/JP/JapanOnly.msbt", "JapanOnly.json",
                    "logo/timg/logo.bclim", "k3ee.itsunoma_tv"),
}


def _base(module):
    base = EXTRACTED / APPS[module][0]
    if not (base / "exefs" / "code.bin").exists() or not easter.KO_FONT.exists():
        pytest.skip("원본 또는 한국 공유 글꼴을 풀어 두지 않음")
    return base


@pytest.mark.parametrize("module", sorted(APPS))
def test_table_fits_and_uses_korean_shared_font_glyphs(module):
    base = _base(module)
    _, msbt, table_name, *_ = APPS[module]
    original = easter.msbt_table(base / "romfs" / msbt)
    table, cfg = easter.load_table(ROOT / "modules" / module / "strings" / table_name)
    assert easter.check(original, table, cfg.get("_extra_lines"), cfg.get("_limits")) == []
    # 원문이 있는 레이블은 모두 옮겼다
    assert sorted(k for k, v in original.items() if v.strip() and k not in table) == []


@pytest.mark.parametrize("module", sorted(APPS))
def test_app_reads_one_message_file_regardless_of_language(module):
    base = _base(module)
    code = (base / "exefs" / "code.bin").read_bytes()
    assert code.count(b"rom:/message/") == 1
    assert b"rom:/" + APPS[module][1].encode() + b"\0" in code


def test_check_catches_overflow_and_missing_glyph():
    original = {"a": "あいう\nえお", "b": "決定"}
    assert easter.check(original, {"a": "가나다\n라마"}) == []
    assert any("줄 폭" in p for p in easter.check(original, {"a": "가나다라마바사아자차카타파하가나다라마바사"}))
    assert any("없는 글자" in p for p in easter.check(original, {"b": "힣"}))      # KS X 1001 밖의 글자
    assert any("줄 수" in p for p in easter.check(original, {"b": "가\n나"}))


@pytest.mark.parametrize("module", sorted(APPS))
def test_logo_changes_only_the_title_texture(module):
    import importlib

    base = _base(module)
    *_, logo, builder = APPS[module]
    if module == "itsunoma-tv":
        from k3ee.itsunoma_tv import TITLE_FONT
        if not TITLE_FONT.exists():
            pytest.skip("Jua 글꼴(workspace/fonts)이 없음")
    original = (base / "romfs" / "logo.arc").read_bytes()
    made = importlib.import_module(builder).romfs_files(base / "romfs")
    assert sorted(made) == ["logo.arc"] and len(made["logo.arc"]) == len(original)
    before, after = read_darc(original), read_darc(made["logo.arc"])
    assert sorted(before) == sorted(after)
    changed = [name for name in before if before[name] != after[name]]
    assert changed == [logo]
    old, info = load(before[logo])
    new, info2 = load(after[logo])
    assert info == info2 and old.size == new.size
    # 다시 만들어도 같은 바이트
    again = importlib.import_module(builder).romfs_files(base / "romfs")["logo.arc"]
    assert hashlib.sha256(again).digest() == hashlib.sha256(made["logo.arc"]).digest()


@pytest.mark.parametrize("where", ["APP", "BANNER"])
def test_itsunoma_antenna_stroke_has_no_seam(where):
    """｢새｣의 세로획을 위로 늘린 기둥은 이음새 없이 글자 획과 같은 굵기로 이어진다(덧붙인 기둥이면 만나는 곳에서 굵기가 바뀐다)."""
    from k3ee import itsunoma_tv as it
    if not it.TITLE_FONT.exists():
        pytest.skip("Jua 글꼴(workspace/fonts)이 없음")
    base = _base("itsunoma-tv")
    geo = getattr(it, where)
    if where == "APP":
        original, _ = load(read_darc((base / "romfs" / "logo.arc").read_bytes())[it.LOGO])
    else:
        from k3ee.cbmd import COMMON, model, texture
        original = texture(model((base / "exefs" / "banner.bin").read_bytes(), COMMON), "COMMON1")
    px = it.korean_logo(original, geo).load()
    ink = lambda x, y: px[x, y][3] >= 128 and max(px[x, y][:3]) < 200          # noqa: E731
    first_row = geo.mast_top + geo.stroke                                     # 둥근 윗끝 아래부터
    top_cols = [x for x in range(original.width) if ink(x, first_row)]
    center = (top_cols[0] + top_cols[-1]) // 2
    widths = []
    for y in range(first_row, geo.letters[0] + geo.stroke):                  # 글자 줄 안쪽까지(만나는 곳 포함)
        assert ink(center, y), y
        x0, x1 = center, center                                               # 가운데 열을 포함한 칠한 구간(옆 획은 빈칸으로 떨어져 있다)
        while ink(x0 - 1, y):
            x0 -= 1
        while ink(x1 + 1, y):
            x1 += 1
        widths.append(x1 - x0 + 1)
    assert max(widths) - min(widths) <= 1, widths


def test_nintendo_video_logo_keeps_latin_logo():
    """｢Nintendo Video｣ 로고(가타카나 줄 위)는 화소 그대로, 아래 줄만 바뀐다."""
    base = _base("nintendo-video")
    from k3ee import nintendo_video as nv
    files = read_darc((base / "romfs" / "logo.arc").read_bytes())
    old, _ = load(files[nv.LOGO_JP])
    new = nv.korean_logo(old)
    top = (0, 0, old.width, nv.KANA_BOX[1])
    assert old.convert("RGBA").crop(top).tobytes() == new.crop(top).tobytes()
    assert old.convert("RGBA").crop(nv.KANA_BOX).tobytes() != new.crop(nv.KANA_BOX).tobytes()
