"""마리오와 함께 사진: 시작 화면 한국어 제목(LayeredFS)과 HOME 배너 한국 칸(docs/MARIO_PHOTO.md 8절).

미국판 원본을 풀어 두지 않았거나 제목 글꼴(Black Han Sans)이 없으면 건너뛴다. 배너 CIA를 만들지 않았으면 그 대조는 건너뛴다.
"""
import hashlib
import struct

import pytest

from k3ee.paths import BUILD, EXTRACTED

BASE = EXTRACTED / "usa" / "0004000000130500_v0"
ROMFS = BASE / "romfs"
BANNER_CIA = BUILD / "mario-photo-title" / "cia" / "mario-photo-usa-kor-v0-banner.cia"
OLD_CIA = BUILD / "mario-photo" / "cia" / "mario-photo-usa-kor-v0.cia"
V1025 = BUILD / "mario-photo-manual" / "cia" / "mario-photo-manual-kor-v1025.cia"


def _font_ok():
    try:
        from k3ee.mario_photo_title import title_font as font
        font(20)
        return True
    except (FileNotFoundError, OSError):
        return False


needs = pytest.mark.skipif(not ((ROMFS / "LayoutData" / "TitleLogo.szs").exists() and _font_ok()),
                           reason="원본 또는 제목 글꼴(Black Han Sans)이 없음")


@needs
def test_title_logo_changes_only_the_title_texture():
    from k3ee import narc
    from k3ee.manual_pics import load
    from k3ee.mario_photo_title import korean_title, title_logo_szs
    from k3ee.sarc import yaz0_decompress
    original = (ROMFS / "LayoutData" / "TitleLogo.szs").read_bytes()
    new_szs = title_logo_szs(original)
    assert new_szs == title_logo_szs(original)                                 # 다시 만들어도 같은 바이트
    old, new = narc.read(yaz0_decompress(original)), narc.read(yaz0_decompress(new_szs))
    assert list(old) == list(new)
    assert [k for k in old if old[k] != new[k]] == ["timg/Im_Title.bclim"]
    a, info_a = load(old["timg/Im_Title.bclim"])
    b, info_b = load(new["timg/Im_Title.bclim"])
    assert info_a == info_b and len(old["timg/Im_Title.bclim"]) == len(new["timg/Im_Title.bclim"])
    assert b.tobytes() == korean_title(a).tobytes()
    x0, y0, x1, y1 = b.getbbox()
    assert 60 <= x0 and x1 <= 452 and 2 <= y0 and y1 <= 142                     # 그림 안, 가장자리에 닿지 않는다
    assert abs((x0 + x1) / 2 - 255.5) <= 6                                      # 원본 로고(x 95–416)와 같은 가운데


@needs
def test_title_keeps_the_hat_as_visible_as_the_original():
    """모자는 ｢마｣ 위로 HAT_LIFT만큼 올려 두어 원본에서 보이던 만큼 다 보인다(｢ㅁ｣의 넓은 윗변에 가리지 않는다)."""
    from PIL import Image

    from k3ee import mario_photo_title as t
    from k3ee import narc
    from k3ee.manual_pics import load
    from k3ee.sarc import yaz0_decompress
    original, _ = load(narc.read(yaz0_decompress((ROMFS / "LayoutData" / "TitleLogo.szs").read_bytes()))["timg/Im_Title.bclim"])
    hat = t.hat_layer(original)
    drawn = t.whole_hat(original, lift=t.HAT_LIFT).load()                      # 끊긴 자리 두세 줄은 이어 그린 색이다
    new = t.korean_title(original)
    L = t.LAYOUT
    rim = L["inline"] + L["outline1"]
    unit = L["m_h"] / t.MARIO_HEIGHT
    dx = round(L["x"] - rim - t.HAT_ANCHOR[0])
    dy = round(L["m_top"] + (t.MARIO_BOX_TOP - t.MARIO_TOP) * unit - rim - t.HAT_ANCHOR[1]) - t.HAT_LIFT
    shown = total = 0
    hp, np_ = hat.load(), new.load()
    for y in range(t.HAT_BOX[1], t.HAT_BOX[3]):
        for x in range(t.HAT_BOX[0], t.HAT_BOX[2]):
            if hp[x, y][3] > 200:
                total += 1
                shown += np_[x + dx, y + dy][:3] == drawn[x, y][:3]
    assert total > 1000 and shown / total > 0.97, shown / total                  # 원본에서 보이던 모자 자리의 97% 넘게 그대로(나머지는 테두리 모서리에 닿는 챙 끝)
    for ch, (polygons, holes) in t.MARIO_GLYPHS.items():                        # 글자 자리표는 로고 조각 안, 구멍은 바깥 윤곽 안
        assert all(0 <= x <= 200 and 0 <= y <= 64 for poly in polygons for x, y in poly)
        assert all(0 < i < len(polygons) for i in holes)
    assert isinstance(new, Image.Image) and t.LINE1_TEXT == "와 함께" and t.LINE2_TEXT == "사진"


@needs
def test_module_adds_title_logo_and_keeps_the_other_three_files(tmp_path):
    from k3ee import mario_photo
    from k3ee.build import build_module
    if not mario_photo.SYSTEM_FONT.exists():
        pytest.skip("한국 공유 글꼴이 없음")
    build_module(mario_photo.MODULE, tmp_path)
    root = tmp_path / "luma/titles/0004000000130500/romfs"
    pinned = {   # 2026-11-29부터 바뀌지 않은 세 파일(MARIO_PHOTO.md 5절)
        "LocalizedData/UsEnglish/LayoutData/Font.szs": "1f13ae60386cef9ef9b84d8e9b92be342a0c6f29790f2aba5677a1a133ac5a2d",
        "LocalizedData/UsEnglish/MessageData/LayoutMessage.szs": "10740ca4e31a5c5e592f71bfaf9bfcfcdbe25d7d9db2a3b760a5c6c4e81a59d2",
        "LocalizedData/UsEnglish/MessageData/SystemMessage.szs": "a42060c57bed11393f0085d131025e7fc6a97969c51d9c8e5730541c44cae5e5",
    }
    for rel, sha in pinned.items():
        assert hashlib.sha256((root / rel).read_bytes()).hexdigest() == sha
    assert (root / "LayoutData/TitleLogo.szs").exists()


@needs
def test_banner_adds_only_a_korea_slot():
    from k3ee.cgfx import textures
    from k3ee.mario_photo_title import JPN_SLOT, add_korean_banner
    from k3ee.swapdoodle_banner import KOREA_SLOT, _model, read_cbmd
    banner = (BASE / "exefs" / "banner.bin").read_bytes()
    new = add_korean_banner(banner)
    old_offsets, old_cwav = read_cbmd(banner)
    offsets, cwav = read_cbmd(new)
    assert [o for i, o in enumerate(offsets) if i != KOREA_SLOT] == old_offsets[:KOREA_SLOT] + old_offsets[KOREA_SLOT + 1:]
    assert old_offsets[KOREA_SLOT] == 0 and offsets[KOREA_SLOT] == old_cwav
    head_new, head_old = bytearray(new[:0x88]), bytearray(banner[:0x88])
    for at in (0x08 + 4 * KOREA_SLOT, 0x84):                                  # 바뀌는 것은 한국 칸·CWAV 위치뿐
        head_new[at:at + 4] = head_old[at:at + 4] = bytes(4)
    assert head_new == head_old
    assert new[0x88:old_cwav] == banner[0x88:old_cwav]                         # 공통·일본 칸 바이트 그대로
    assert new[cwav:] == banner[old_cwav:]                                     # 소리 그대로
    korea, japan = textures(_model(new, offsets, cwav, KOREA_SLOT)), textures(_model(banner, old_offsets, old_cwav, JPN_SLOT))
    assert sorted(korea) == ["COMMON1", "COMMON2"] and sorted(japan) == ["JPN_JP1", "JPN_JP2"]
    assert korea["COMMON1"][:3] == japan["JPN_JP1"][:3] == (512, 256, "L4")
    assert korea["COMMON2"][:3] == japan["JPN_JP2"][:3] == (512, 256, "ETC1")


@pytest.mark.skipif(not (BANNER_CIA.exists() and OLD_CIA.exists()), reason="배너 CIA를 만들지 않음")
def test_banner_cia_keeps_program_name_and_manual():
    """배너 CIA는 시험용 본편 CIA와 설명서 콘텐츠(1)·코드·RomFS·한국어 SMDH·확장 헤더(remaster 0)가 같고 ExeFS 배너만 다르다.
    v1025 설명서 업데이트(remaster 1)는 그대로라 순정 NS 판단(업데이트 > 본편)도 그대로다."""
    import tempfile
    from pathlib import Path

    from k3ee.paths import ROOT, ensure_boot9
    from k3ee.plaza_cia import ncch_parts
    from k3ee.plaza_manual import read_plain_cia
    from k3ee.swapdoodle_banner import KOREA_SLOT, read_cbmd
    ensure_boot9()
    _, _, _, new = read_plain_cia(BANNER_CIA)
    _, _, _, old = read_plain_cia(OLD_CIA)
    assert new[1] == old[1]
    tool = ROOT / "tools/3dstool/3dstool.exe"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "n.cxi").write_bytes(new[0])
        (work / "o.cxi").write_bytes(old[0])
        a, b = ncch_parts(tool, work / "n.cxi", work / "n"), ncch_parts(tool, work / "o.cxi", work / "o")
        assert a["romfs"].read_bytes() == b["romfs"].read_bytes() and a["exh"].read_bytes() == b["exh"].read_bytes()
        import importlib.util
        spec = importlib.util.spec_from_file_location("bsc", ROOT / "scripts" / "build_swapdoodle_cia.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        fa, fb = dict(module.exefs_files(a["exefs"].read_bytes())), dict(module.exefs_files(b["exefs"].read_bytes()))
    assert sorted(fa) == sorted(fb) and [k for k in fa if fa[k] != fb[k]] == ["banner"]
    assert read_cbmd(fa["banner"])[0][KOREA_SLOT] and not read_cbmd(fb["banner"])[0][KOREA_SLOT]
    assert "마리오와 함께 사진".encode("utf-16-le") in fa["icon"]
    assert struct.unpack_from("<H", new[0], 0x200 + 0x0E)[0] == 0                # 본편 remaster(설명서 업데이트 v1025는 1)
    if V1025.exists():
        assert hashlib.sha256(V1025.read_bytes()).hexdigest() == "bcba21cfebd44b531cc4bdbd94d34057a5e956fccdac61e18c6078a452ef71ec"
