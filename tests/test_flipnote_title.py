"""Flipnote Studio 3D 타이틀 로고의 한글판(k3ee/flipnote_title.py, docs/FLIPNOTE.md 9절).

글자를 그리는 부분은 원본 없이 시험하고, 그림 묶음을 바꾸는 부분은 원본(workspace/extracted)이 있을 때만 시험한다.
"""
from __future__ import annotations

import pytest
from PIL import Image, ImageOps

from k3ee import flipnote_title as ft
from k3ee.paths import BUILD, EXTRACTED

PACK = EXTRACTED / "usa" / "00040000000C6600_v2128" / "romfs" / ft.PACK
needs = pytest.mark.skipif(not PACK.exists(), reason="Flipnote Studio 3D 원본을 풀어 두지 않음")


def _bbox(mask, floor=24):
    return mask.point(lambda v: 255 if v >= floor else 0).getbbox()


def test_every_glyph_fills_its_cell_top_to_bottom():
    """글자는 모두 칸의 위·아래 끝까지 쓴다(어느 글자만 높이가 달라 튀지 않게)."""
    for line in ft.LINES:
        for ch in line.text:
            pad = 8
            box = _bbox(ft.glyph_mask(ch, line, 4, pad))
            assert abs(box[1] / 4 - pad) <= 1.5 and abs(box[3] / 4 - (pad + line.h)) <= 1.5, (ch, box)
            assert box[0] / 4 >= pad - 1 and box[2] / 4 <= pad + line.w + 1, (ch, box)


def test_strokes_keep_their_gaps_open():
    """획이 많은 글자(플·립·튜)도 가로획 사이가 막히지 않는다: 칸 가운데 세로줄을 따라 가면 획 수만큼 끊어져 있다."""
    line = ft.LINES[0]
    for ch, bars in (("플", 6), ("트", 4), ("튜", 4)):
        pad, scale = 8, 4
        mask = ft.glyph_mask(ch, line, scale, pad)
        x = round((pad + line.w * 0.5) * scale) if ch != "튜" else round((pad + line.w * 0.5) * scale)
        column = [mask.getpixel((x, y)) >= 128 for y in range(mask.height)]
        runs = sum(1 for a, b in zip([False] + column, column) if b and not a)
        assert runs == bars, (ch, runs)


def test_wordmark_sits_inside_the_visible_board():
    """글자판은 화면보다 6화소 위에서 시작하므로 글자는 판의 y 12 아래에 두고, ｢3D｣(x 270부터)와는 띄운다."""
    mark = ft._levels(ft.wordmark())
    x0, y0, x1, y1 = mark.getbbox()
    assert x0 >= 16 and y0 >= 11 and y1 <= 118 and x1 <= 262
    second = mark.crop((0, 66, 384, 128)).getbbox()
    assert second[2] <= 262                                    # 둘째 줄 오른쪽 끝과 ｢3D｣ 사이
    first = mark.crop((0, 0, 384, 62)).getbbox()
    assert second[0] - first[0] >= 24                          # 둘째 줄을 원본처럼 오른쪽으로 들인다
    assert {value for _count, value in mark.getcolors()} <= {v * 17 for v in range(16)}      # A4의 16단계


def test_tilt_and_hop_are_gentle():
    """원본처럼 꼬불거리지 않게: 글자 기울기는 3도 안쪽, 오르내림은 2화소 안쪽."""
    assert max(abs(t) for t in ft.TILTS) * ft.TILT <= 3.0
    assert max(abs(h) for h in ft.HOPS) <= 2.0
    upright = ft.wordmark(bounce=0.0, tilt=0.0)
    for line in ft.LINES:
        band = upright.crop((0, round(line.y) - 3, 384, round(line.y + line.h) + 3))
        box = _bbox(band, 128)
        assert box[3] - box[1] <= line.h + 1                    # 기울기·오르내림을 끄면 줄의 위아래가 반듯하다


@needs
def test_pack_changes_only_the_two_wordmark_boards():
    from k3ee.ctrtex import bclim_decode
    from k3ee.darc import read_darc
    from k3ee.lz import decompress

    original = PACK.read_bytes()
    before = read_darc(decompress(original))
    after = read_darc(decompress(ft.korean_pack(original)))
    assert list(before) == list(after)
    assert [name for name in before if before[name] != after[name]] == [ft.LEFT, ft.RIGHT]
    assert ft.korean_pack(original) == ft.korean_pack(original)                 # 같은 입력이면 같은 바이트

    def alpha(files, name):
        return ImageOps.flip(bclim_decode(files[name]).getchannel("A"))

    old_right, new_right = alpha(before, ft.RIGHT), alpha(after, ft.RIGHT)
    box = (ft.KEEP[0], ft.KEEP[1], old_right.width, old_right.height)
    assert old_right.crop(box).tobytes() == new_right.crop(box).tobytes()      # ｢3D｣는 화소 그대로
    assert old_right.crop(box).getbbox() is not None
    # 원본 글자의 끝(e, ™)은 남지 않는다: ｢3D｣ 바깥에는 한글 글자판의 화소만 있다
    mark = ft._levels(ft.wordmark())
    expected = mark.crop((256, 0, 384, 128))
    expected.paste(old_right.crop(box), ft.KEEP)
    assert new_right.tobytes() == expected.tobytes()
    assert alpha(after, ft.LEFT).tobytes() == mark.crop((0, 0, 256, 128)).tobytes()
    for name in (ft.LEFT, ft.RIGHT):                             # 그림 정보(크기·형식)와 꼬리는 그대로
        assert before[name][-0x28:] == after[name][-0x28:] and len(before[name]) == len(after[name])


# ── HOME 메뉴 배너와 본편 CIA ──

BANNER = EXTRACTED / "usa" / "00040000000C6600_v2128" / "exefs" / "banner.bin"
BASE_CIA = BUILD / "flipnote" / "cia" / "flipnote-usa-kor-base-v2129.cia"
needs_banner = pytest.mark.skipif(not BANNER.exists(), reason="Flipnote Studio 3D 원본을 풀어 두지 않음")


def test_owner_chose_upright_letters():
    """소유자 확정(2026-12-01): 글자를 기울이지 않는다."""
    assert ft.TILT == 0.0


def _banner_textures(banner, slot):
    from k3ee.cgfx import textures
    from k3ee.ctrtex import decode
    from k3ee.swapdoodle_banner import _model, read_cbmd

    offsets, cwav = read_cbmd(banner)
    model = _model(banner, offsets, cwav, slot)
    return model, {name: ImageOps.flip(decode(model[at:at + size], w, h, fmt)).convert("RGBA")
                   for name, (w, h, fmt, at, size) in textures(model).items()}


@needs_banner
def test_banner_gets_a_korean_slot_and_keeps_the_rest():
    from k3ee.cgfx import textures
    from k3ee.swapdoodle_banner import read_cbmd

    original = BANNER.read_bytes()
    new = ft.korean_banner(original)
    old_offsets, old_cwav = read_cbmd(original)
    offsets, cwav = read_cbmd(new)
    assert old_offsets[ft.KOR_SLOT] == 0 and offsets[ft.KOR_SLOT] >= old_cwav
    assert [o for i, o in enumerate(offsets) if i != ft.KOR_SLOT] == [o for i, o in enumerate(old_offsets) if i != ft.KOR_SLOT]
    assert new[0x88:old_cwav] == original[0x88:old_cwav]                       # 공통 모델·일본어 칸 그대로
    assert new[cwav:] == original[old_cwav:] and cwav % 0x20 == 0              # 소리 그대로
    with pytest.raises(ValueError):
        ft.korean_banner(new)                                                  # 한국 칸이 이미 있으면 다시 더하지 않는다
    # 한국 칸은 일본어 칸과 같은 짜임의 묶음이고 그림 화소만 다르다
    japan, _ = _banner_textures(original, ft.JPN_SLOT)
    korea, pictures = _banner_textures(new, ft.KOR_SLOT)
    assert len(korea) == len(japan) and textures(korea) == textures(japan)
    expected = bytearray(japan)
    for _name, (_w, _h, _fmt, at, size) in textures(korea).items():
        expected[at:at + size] = korea[at:at + size]
    assert bytes(expected) == korea
    # 지운 영문 글자·새 글자에서 먼 곳(｢3D｣의 오른쪽 아래, 공책)은 영문 공통 그림의 화소 그대로이고,
    # 지운 ｢e｣ 옆의 ｢3D｣는 테두리만 다시 그려지고 검은 속은 그대로다
    _common, english = _banner_textures(original, 0)
    art, old_art = ft.banner_art(pictures), ft.banner_art(english)
    for box in ((290, 84, 384, 124), (130, 136, 260, 224)):
        assert art.crop(box).tobytes() == old_art.crop(box).tobytes(), box

    def ink(image, box):
        part = image.crop(box)
        return [a >= 200 and l < 64 for a, l in zip(part.getchannel("A").tobytes(), part.convert("L").tobytes())]

    assert ink(art, (268, 68, 384, 124)) == ink(old_art, (268, 68, 384, 124)) and sum(ink(art, (268, 68, 384, 124))) > 2000
    assert art.crop((28, 20, 250, 60)).tobytes() != old_art.crop((28, 20, 250, 60)).tobytes()
    # 세 장이 겹치는 자리(글자판 아래 32줄과 공책 판 위 32줄)가 서로 맞는다
    assert pictures["COMMON3"].crop((0, 0, 256, 32)).tobytes() == art.crop((63, 96, 319, 128)).tobytes()
    # 검은 속은 흰 테두리로 둘러싸인다: 속 화소에서 3화소 떨어진 곳은 모두 덮여 있다
    alpha, lum = art.getchannel("A"), art.convert("L")
    fill = [(x, y) for y in range(8, 120) for x in range(8, 376) if alpha.getpixel((x, y)) >= 200 and lum.getpixel((x, y)) < 64]
    assert len(fill) > 6000
    assert all(alpha.getpixel((x + dx, y + dy)) >= 128 for x, y in fill[::7] for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3)))


@needs_banner
@pytest.mark.skipif(not BASE_CIA.exists(), reason="본편 CIA를 만들어 두지 않음")
def test_base_cia_changes_only_name_and_banner():
    """본편 CIA(v2129): 실행 파일·확장 헤더는 원본과 같고, 아이콘의 한국어 이름과 배너의 한국 칸만 다르다."""
    import hashlib
    import json
    import struct

    from k3ee.plaza_cia import TMD_TITLE_ID, TMD_VERSION
    from k3ee.plaza_manual import read_plain_cia

    base = EXTRACTED / "usa" / "00040000000C6600_v2128"
    recorded = json.loads((base / "info.json").read_text(encoding="utf-8"))["contents"]["0"]["files"]
    _certs, _ticket, tmd, contents = read_plain_cia(BASE_CIA)
    assert struct.unpack_from(">Q", tmd, TMD_TITLE_ID)[0] == 0x00040000000C6600
    assert struct.unpack_from(">H", tmd, TMD_VERSION)[0] == 2129 and sorted(contents) == [0, 1]
    ncch = contents[0]
    assert ncch[0x100:0x104] == b"NCCH" and ncch[0x18F] & 0x04                 # 암호화하지 않은 NCCH
    assert hashlib.sha256(ncch[0x200:0xA00]).hexdigest() == recorded["exheader.bin"]
    assert struct.unpack_from("<H", ncch, 0x200 + 0x0E)[0] == 2               # remaster 그대로(업데이트 v3073의 3보다 낮다)
    exefs_at, = struct.unpack_from("<I", ncch, 0x1A0)
    exefs = ncch[exefs_at * 0x200:]
    files = {}
    for i in range(10):
        name = exefs[i * 0x10:i * 0x10 + 8].rstrip(b"\0").decode("ascii")
        offset, size = struct.unpack_from("<II", exefs, i * 0x10 + 8)
        if name:
            files[name] = exefs[0x200 + offset:0x200 + offset + size]
    icon, original_icon = files["icon"], (base / "exefs" / "icon.bin").read_bytes()
    at = 8 + 7 * 0x200
    assert icon[at:at + 0x80].decode("utf-16-le").rstrip("\0") == "플립노트 스튜디오 3D"
    assert icon[:at] == original_icon[:at] and icon[at + 0x200:] == original_icon[at + 0x200:]
    assert files["banner"] == ft.korean_banner(BANNER.read_bytes())
    assert hashlib.sha256(files[".code"]).hexdigest() != "" and sorted(files) == [".code", "banner", "icon"]
