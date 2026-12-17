"""닌텐도 존 한국어 본편 CIA(k3ee/zone_cia.py): 배너(CBMD)·아이콘(SMDH) 고치기. 원본이 없으면 건너뛴다."""
import struct

import pytest

from k3ee.paths import EXTRACTED

ZONE = EXTRACTED / "jpn/0004001000020B00_v1034/exefs"
pytestmark = pytest.mark.skipif(not (ZONE / "banner.bin").exists(), reason="닌텐도 존 원본을 풀어 두지 않음")


def test_banner_changes_only_the_korean_wordmark_texture_and_uv():
    from PIL import Image

    from k3ee.cgfx import textures
    from k3ee.ctrtex import decode
    from k3ee.lz import decompress
    from k3ee.zone_cia import LOGO_TEXTURE, SHARED_EDGE, WORDMARK_GUARD, WORDMARK_VERTICES, localize_banner, read_cbmd
    original = (ZONE / "banner.bin").read_bytes()
    new, _, logo = localize_banner(original)
    old_offsets, old_cwav = read_cbmd(original)
    new_offsets, new_cwav = read_cbmd(new)
    assert new_offsets[0] == old_offsets[0] and new_cwav % 0x20 == 0
    assert new[new_cwav:] == original[old_cwav:]                                    # 소리 그대로
    for a, b, a2, b2 in zip(old_offsets[1:], new_offsets[1:], old_offsets[2:] + [old_cwav], new_offsets[2:] + [new_cwav]):
        assert original[a:a2].rstrip(b"\0") == new[b:b2].rstrip(b"\0")              # 지역 모델 그대로
    old_common = decompress(original[old_offsets[0]:old_offsets[1]])
    new_common = decompress(new[new_offsets[0]:new_offsets[1]])
    assert len(old_common) == len(new_common)
    w, h, fmt, at, size = textures(old_common)[LOGO_TEXTURE]
    assert textures(new_common)[LOGO_TEXTURE] == (w, h, fmt, at, size)
    expected = bytearray(old_common)
    expected[at:at + size] = new_common[at:at + size]
    for vertex in WORDMARK_VERTICES:
        u, = struct.unpack_from("<f", old_common, vertex + 16)
        struct.pack_into("<f", expected, vertex + 16, u - WORDMARK_GUARD / w)
    assert bytes(expected) == new_common
    assert old_common[at:at + size] != new_common[at:at + size]
    assert logo.size == (w, h) and logo.getchannel("A").getbbox()
    original_texture = decode(old_common[at:at + size], w, h, fmt).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    korean_texture = decode(new_common[at:at + size], w, h, fmt).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    original_right = original_texture.getchannel("A").point(lambda a: 255 if a >= 128 else 0).getbbox()[2]
    for end in range(at + w * 8, at + size + 1, w * 8):
        assert new_common[end - 64:end] == old_common[end - 64:end]
    assert max(struct.unpack_from("<f", new_common, v + 16)[0] * w for v in WORDMARK_VERTICES) < w - SHARED_EDGE - 1
    subtitle = korean_texture.getchannel("A").crop((0, 0, w - SHARED_EDGE, h))
    korean_right = subtitle.point(lambda a: 255 if a >= 128 else 0).getbbox()[2]
    assert subtitle.crop((w - WORDMARK_GUARD, 0, w - SHARED_EDGE, h)).getbbox() is None
    assert abs(korean_right + WORDMARK_GUARD - original_right) <= 2


def test_zone_home_banner_uses_the_current_model_for_both_regions():
    from k3ee.regional_reference import home_banner
    from k3ee.title_media import PAIRED_BANNERS
    from k3ee.zone_cia import localize_banner

    assert PAIRED_BANNERS["zone-jpn"] == PAIRED_BANNERS["zone-usa"]
    assert home_banner(PAIRED_BANNERS["zone-jpn"]) == localize_banner((ZONE / "banner.bin").read_bytes())[0]


def test_smdh_gets_korean_name_and_region():
    from k3ee.zone_cia import KOREAN_NAME, localize_smdh
    original = (ZONE / "icon.bin").read_bytes()
    new = localize_smdh(original)
    assert len(new) == len(original)
    at = 0x8 + 7 * 0x200
    assert new[at:at + 0x80].decode("utf-16-le").rstrip("\0") == KOREAN_NAME[0]
    assert new[at + 0x180:at + 0x200].decode("utf-16-le").rstrip("\0") == KOREAN_NAME[2]
    assert struct.unpack_from("<I", new, 0x2018)[0] == struct.unpack_from("<I", original, 0x2018)[0] | 0x20
    assert new[:at] == original[:at] and new[at + 0x200:0x2018] == original[at + 0x200:0x2018]   # 다른 언어 칸·설정 그대로


# ── NCCH 암호(실기 2026-11-29: NoCrypto로 만든 CIA가 배너 없음·loader 크래시) ──

from pathlib import Path  # noqa: E402

from k3ee.paths import BUILD  # noqa: E402

CDN_CIA = BUILD / "cia" / "0004001000020B00_v1034.cia"
KOR_CIA = BUILD / "zone" / "cia" / "nintendo-zone-kor.cia"


def _boot9():
    from k3ee.paths import ensure_boot9

    if ensure_boot9() is None:
        pytest.skip("boot9.bin이 없어 NCCH 암호를 다룰 수 없음")


@pytest.mark.skipif(not CDN_CIA.exists(), reason="닌텐도 CDN 원본 CIA를 묶어 두지 않음")
def test_encrypt_ncch_like_reproduces_the_cdn_original(tmp_path):
    """원본을 복호화한 NCCH를 다시 암호화하면 CDN 원본과 바이트까지 같다(키Y·카운터·구역이 맞다는 뜻)."""
    _boot9()
    from pyctr.type.cia import CIAReader
    from pyctr.type.ncch import NCCHSection

    from k3ee.plaza_cia import encrypt_ncch_like, raw_ncch_header, read_cia

    with CIAReader(CDN_CIA) as cia, cia.contents[0].open_raw_section(NCCHSection.Raw) as raw:
        original = raw.read()
    _, _, _, apps = read_cia(CDN_CIA, tmp_path, {0})
    plain = apps[0].read_bytes()
    assert plain[0x18F] & 0x4 and not original[0x18F] & 0x4
    assert encrypt_ncch_like(plain, raw_ncch_header(CDN_CIA)) == original


@pytest.mark.skipif(not (CDN_CIA.exists() and KOR_CIA.exists()), reason="CIA를 만들어 두지 않음(scripts/build_zone_cia.py)")
def test_korean_cia_keeps_original_ncch_crypto():
    """NAND에 설치되는 타이틀이므로 NoCrypto면 안 된다(Process9이 ExeFS 파일을 못 읽음). 플래그·키Y가 원본과 같고, 풀면 해시가 맞는다."""
    _boot9()
    import hashlib

    from pyctr.type.cia import CIAReader
    from pyctr.type.ncch import NCCHSection

    from k3ee.plaza_cia import raw_ncch_header

    ours, theirs = raw_ncch_header(KOR_CIA), raw_ncch_header(CDN_CIA)
    assert ours[0x188:0x190] == theirs[0x188:0x190] and not ours[0x18F] & 0x4
    assert ours[:0x100] == theirs[:0x100]
    with CIAReader(KOR_CIA) as cia:
        ncch = cia.contents[0]
        assert ncch.check_for_extheader()
        with ncch.open_raw_section(NCCHSection.ExeFS) as f:
            header = f.read(0x200)
        names = []
        for i in range(10):
            name, _off, size = struct.unpack_from("<8sII", header, i * 0x10)
            name = name.rstrip(b"\0").decode()
            if not name:
                continue
            with ncch.exefs.open(name) as f:
                data = f.read()
            assert len(data) == size and hashlib.sha256(data).digest() == header[0x1E0 - 0x20 * i:0x200 - 0x20 * i], name
            names.append(name)
        assert names == [".code", "banner", "icon", "logo"]
        with ncch.romfs.open("/www/included_html/offline_mode/OFFLINE_JP/ko/offline_mode.html") as f:
            assert b"zone_beaconscan" in f.read()
