"""배지 뽑기 센터 HOME 배너의 한국 칸(k3ee/badge_banner.py, docs/SHOP.md).

미국판 배너는 간판 로고가 지역 칸 모델에만 있고 한국 칸이 없어, 한국어 본체의 HOME 메뉴에서 로고가 빠졌다.
한국 칸은 미국 영어 칸 모델을 본떠 이름을 KOR_KR로, 로고·광택 지도를 한국어 간판으로 바꾼 것이다. 원본을 풀어 두지 않았으면 건너뛴다.
"""
import struct

import pytest
from PIL import Image

from k3ee import badge_banner as bb
from k3ee.cgfx import textures
from k3ee.paths import EXTRACTED
from k3ee.swapdoodle_banner import CWAV_OFFSET, KOREA_SLOT, USA_EN_SLOT, _model, read_cbmd

BANNER = EXTRACTED / "usa" / "0004000000153500_v4096" / "exefs" / "banner.bin"
TITLE = EXTRACTED / "usa" / "0004000E00153500_v5136" / "romfs" / "region_USA" / "model" / "TitleSt.bch.szs"
HOME_CODE = EXTRACTED / "kor" / "000400300000A902_v15361" / "exefs" / "code.bin"
needs_source = pytest.mark.skipif(not (BANNER.exists() and TITLE.exists()), reason="배지 뽑기 센터 원본을 풀어 두지 않음")


@pytest.fixture(scope="module")
def built():
    original = BANNER.read_bytes()
    return original, bb.korean_banner(original, TITLE.read_bytes())


@needs_source
def test_original_banner_has_the_logo_only_in_region_slots_and_no_korean_slot():
    original = BANNER.read_bytes()
    offsets, cwav = read_cbmd(original)
    assert all(offsets[:14]) and offsets[14:] == [0, 0, 0]
    assert bb.LOGO not in textures(_model(original, offsets, cwav, 0))          # 공통 모델에는 로고가 없다
    usa = _model(original, offsets, cwav, USA_EN_SLOT)
    assert usa.count(bb.USA_MODEL) == 1 and {bb.LOGO, bb.GLOSS} <= set(textures(usa))


@pytest.mark.skipif(not HOME_CODE.exists(), reason="한국판 HOME 메뉴 코드를 풀어 두지 않음")
def test_home_menu_looks_for_the_region_model_named_kor_kr():
    """한국판 HOME 메뉴의 지역 칸 모델 이름 표(0x3061A8, 8바이트 간격): …, CHN_CN, KOR_KR, TWN_EN, TWN_TW."""
    code = HOME_CODE.read_bytes()
    at = 0x3061A8 - 0x100000
    names = [code[at + i * 8:at + i * 8 + 6].decode("ascii") for i in range(17)]
    assert names[:5] == ["JPN_JP", "USA_EN", "USA_FR", "USA_SP", "USA_PO"] and names[13:] == ["CHN_CN", "KOR_KR", "TWN_EN", "TWN_TW"]
    assert bb.KOR_MODEL.rstrip(b"\0").decode() == names[14] and bb.USA_MODEL.rstrip(b"\0").decode() == names[1]


@needs_source
def test_korean_slot_is_added_and_everything_else_is_byte_identical(built):
    original, new = built
    old_offsets, old_cwav = read_cbmd(original)
    offsets, cwav = read_cbmd(new)
    assert offsets[:14] == old_offsets[:14] and offsets[14] == offsets[16] == 0
    assert offsets[KOREA_SLOT] >= old_cwav - 3 and offsets[KOREA_SLOT] % 4 == 0 and cwav % 0x20 == 0
    assert new[0x88:old_cwav] == original[0x88:old_cwav]                         # 공통·다른 칸
    assert new[cwav:] == original[old_cwav:]                                     # 소리
    head = bytearray(new[:0x88])
    struct.pack_into("<I", head, 0x08 + 4 * KOREA_SLOT, 0)
    struct.pack_into("<I", head, CWAV_OFFSET, old_cwav)
    assert bytes(head) == original[:0x88]


@needs_source
def test_korean_model_is_the_usa_model_renamed_with_only_two_textures_changed(built):
    original, new = built
    old_offsets, old_cwav = read_cbmd(original)
    offsets, cwav = read_cbmd(new)
    usa, kor = _model(original, old_offsets, old_cwav, USA_EN_SLOT), _model(new, offsets, cwav, KOREA_SLOT)
    assert len(usa) == len(kor) and kor.count(bb.KOR_MODEL) == 1 and kor.count(bb.USA_MODEL) == 0
    spans = [(at, at + size) for name, (_w, _h, _f, at, size) in textures(usa).items() if name in (bb.LOGO, bb.GLOSS)]
    name_at = usa.index(bb.USA_MODEL)
    spans.append((name_at, name_at + len(bb.USA_MODEL)))
    different = [i for i in range(len(usa)) if usa[i] != kor[i]]
    assert different and all(any(a <= i < b for a, b in spans) for i in different)
    assert textures(usa).keys() == textures(kor).keys()


@needs_source
def test_korean_logo_sits_in_the_english_logo_area_at_one_scale(built):
    original, new = built
    english, english_gloss = bb.english_textures(original)
    offsets, cwav = read_cbmd(new)
    model = _model(new, offsets, cwav, KOREA_SLOT)
    from k3ee.ctrtex import decode
    w, h, fmt, at, size = textures(model)[bb.LOGO]
    logo = decode(model[at:at + size], w, h, fmt).transpose(Image.FLIP_TOP_BOTTOM).convert("RGBA")
    ex0, ey0, ex1, ey1 = english.getchannel("A").point(lambda v: 255 if v >= 24 else 0).getbbox()
    x0, y0, x1, y1 = logo.getchannel("A").point(lambda v: 255 if v >= 24 else 0).getbbox()
    assert ex0 <= x0 and x1 <= ex1 and abs(y0 - ey0) <= 1 and abs(y1 - ey1) <= 1          # 위·아래 끝이 영어 로고와 같다
    assert abs((x0 + x1) - (ex0 + ex1)) <= 2                                              # 가운데 맞춤
    from k3ee import bch, sarc
    from k3ee.badge_title import title_logo
    raw = sarc.yaz0_decompress(TITLE.read_bytes())
    title = title_logo(bch.decode(raw, bch.find(raw, 512, 128, "RGBA4", 0x1C300)).convert("RGBA"))
    scale, source, target = bb.placement(english, title)
    assert 1.3 < scale < 1.45
    assert abs((target[2] - target[0]) / (source[2] - source[0]) - (target[3] - target[1]) / (source[3] - source[1])) < 0.01
    w, h, fmt, at, size = textures(model)[bb.GLOSS]
    gloss = decode(model[at:at + size], w, h, fmt).transpose(Image.FLIP_TOP_BOTTOM).getchannel("A")
    assert gloss.size == english_gloss.size == bb.GLOSS_SIZE
    gx0, gy0, gx1, gy1 = gloss.point(lambda v: 255 if v >= 17 else 0).getbbox()
    assert abs(gx0 * 4 - x0) <= 8 and abs(gx1 * 4 - x1) <= 8 and abs(gy0 * 2 - y0) <= 6 and abs(gy1 * 2 - y1) <= 6
    with pytest.raises(ValueError):
        bb.add_korean_banner(new, title, title)                                            # 한국 칸이 이미 있으면 멈춘다
