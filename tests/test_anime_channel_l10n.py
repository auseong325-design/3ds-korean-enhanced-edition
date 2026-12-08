"""닌텐도 애니메이션 채널 한국어화(docs/ANIME_CHANNEL.md 7절): BMFont·.3dst 왕복, 번역에 쓴 글자가 두 글꼴에 모두 있는지,
원래 글리프가 그대로인지, 문구 파일의 짜임이 원본과 같은지를 고정한다. 원본을 풀어 두지 않았으면 건너뛴다."""
from __future__ import annotations

import json

import pytest

from k3ee import anime_channel as ac
from k3ee import bmfont
from k3ee.easter import KO_FONT
from k3ee.paths import EXTRACTED

ROMFS = EXTRACTED / "eur" / "0004000000141200_v16" / "romfs"
pytestmark = pytest.mark.skipif(not (ROMFS / ac.STRINGS).exists() or not KO_FONT.exists(),
                                reason="애니메이션 채널 원본 또는 한국 공유 글꼴을 풀어 두지 않음")


@pytest.fixture(scope="module")
def made():
    return ac.romfs_files(ROMFS)


@pytest.mark.parametrize("name", ["nintendo_14", "nintendo_18", "digits"])
def test_bmfont_and_texture_round_trip(name):
    fnt = (ROMFS / ac.RES / "fonts" / f"{name}.fnt").read_bytes()
    tex = (ROMFS / ac.RES / "fonts" / f"{name}_0.3dst").read_bytes()
    assert bmfont.write(bmfont.parse(fnt)) == fnt
    assert bmfont.write_tex(bmfont.read_tex(tex), tex) == tex


def test_strings_keep_structure_and_translate_everything(made):
    original = json.loads((ROMFS / ac.STRINGS).read_text(encoding="utf-8"))
    new = json.loads(made[ac.STRINGS].decode("utf-8"))
    assert set(new) == set(original) and set(new["strings"]) == set(original["strings"])
    assert set(new["exploded_strings"]) == set(original["exploded_strings"])
    # 숫자 자리(시간)는 원문 그대로, 나이 자리는 변수 하나를 그대로 둔다
    for key in ("MSG_TOTAL_DURATION", "MSG_CURRENT_TIME"):
        assert new["exploded_strings"][key] == original["exploded_strings"][key]
    variables = [p for p in new["exploded_strings"]["MSG_AGE_RATING"] if p["type"] == "variable"]
    assert variables == [{"type": "variable", "name": "AGE", "format": "%d"}]
    # 원문에 글이 있는 키는 모두 옮겼다(MSG_ID·시간 자리·화살표 그림 글자는 원문 그대로)
    kept = {k for k, v in original["strings"].items() if new["strings"][k] == v and v.strip()}
    assert kept <= {"MSG_ID", "MSG_TOTAL_DURATION", "MSG_CURRENT_TIME", "MSG_DOWN", "MSG_OK", "MSG_A_OK", "MSG_NEWICON"}
    # 버튼 그림 글자 수는 원문과 같다
    for k, v in original["strings"].items():
        for icon in ("\ue000", "\ue001", "\ue003", "\ue073"):
            assert v.count(icon) == new["strings"][k].count(icon), k


@pytest.mark.parametrize("name", ac.FONTS)
def test_fonts_cover_every_character_and_keep_original_glyphs(made, name):
    fnt = bmfont.parse(made[f"{ac.RES}/fonts/{name}.fnt"])
    page = bmfont.read_tex(made[f"{ac.RES}/fonts/{name}_0.3dst"])
    original = bmfont.parse((ROMFS / ac.RES / "fonts" / f"{name}.fnt").read_bytes())
    old_page = bmfont.read_tex((ROMFS / ac.RES / "fonts" / f"{name}_0.3dst").read_bytes())
    assert fnt.scale == ac.PAGE and page.size == ac.PAGE
    text = ac.used_text() + ac.LEARN_MORE_TEXT
    assert not [c for c in set(text) if c not in "\n\t" and ord(c) not in fnt.chars]
    # 원래 글리프의 자리·치수·화소는 그대로
    for code, g in original.chars.items():
        assert fnt.chars[code] == g
    assert page.crop((0, 0, *original.scale)).tobytes() == old_page.tobytes()
    # 새 글리프는 원래 영역 밖, 쪽 안, 서로 겹치지 않는다
    boxes = [(g.x, g.y, g.x + g.width, g.y + g.height) for c, g in fnt.chars.items() if c not in original.chars]
    for x0, y0, x1, y1 in boxes:
        assert x1 <= ac.PAGE[0] and y1 <= ac.PAGE[1]
        assert x0 >= original.scale[0] or y0 >= original.scale[1]
    boxes.sort()
    for a, b in zip(boxes, boxes[1:]):
        assert not (a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3])
    # 한글 높이가 라틴 대문자와 어울린다(｢가｣ 잉크 높이 ≈ ｢H｣의 0.9~1.3배)
    h = fnt.chars[ord("H")]
    ga = fnt.chars[ord("가")]
    assert 0.9 <= (ga.height - 2) / (h.height - 2) <= 1.3


def test_only_the_english_learn_more_strip_changes(made):
    meta = json.loads((ROMFS / f"{ac.ATLAS3}.json").read_text(encoding="utf-8"))
    x, y, w, h = meta["sprites"]["LearnMore_en.png"]["textureFrame"]
    old = bmfont.read_tex((ROMFS / f"{ac.ATLAS3}.3dst").read_bytes()).convert("RGBA")
    new = bmfont.read_tex(made[f"{ac.ATLAS3}.3dst"]).convert("RGBA")
    assert old.size == new.size
    outside = old.copy()
    outside.paste(new.crop((x, y, x + w, y + h)), (x, y))
    assert outside.tobytes() == new.tobytes()
    assert old.crop((x, y, x + w, y + h)).tobytes() != new.crop((x, y, x + w, y + h)).tobytes()


def test_no_nnid_skips_only_the_system_error_window(made):
    """022-1021(NNID 없음)만 시스템 에러 창을 건너뛴다. 한 줄만 바뀌고 줄바꿈(CRLF)·다른 에러 처리는 그대로."""
    old = (ROMFS / ac.CATALOG).read_bytes()
    new = made[ac.CATALOG]
    changed = [(a, b) for a, b in zip(old.split(b"\r\n"), new.split(b"\r\n")) if a != b]
    assert old.count(b"\r\n") == new.count(b"\r\n") and len(changed) == 1
    a, b = changed[0]
    assert a.strip().startswith(b"if ReedPlayer_isNetworkAvailable() then")
    assert b == a.replace(b"isNetworkAvailable() then", b"isNetworkAvailable() and errorcode ~= 221021 then")
    assert new.count(b"Application_displayErrorFromCode(errorcode)") == 1
    with pytest.raises(ValueError):
        ac.catalog_handler(new)                       # 이미 바꾼 파일이나 다른 판에는 덮어쓰지 않는다


def test_build_is_deterministic(made):
    again = ac.romfs_files(ROMFS)
    assert {k: v for k, v in again.items()} == made
