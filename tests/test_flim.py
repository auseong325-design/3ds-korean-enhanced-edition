"""k3ee.flim: 방향·채움 크기·형식 바꾸기."""
import struct

import pytest
from PIL import Image

from k3ee import ctrtex, flim


def make(width, height, fmt, swizzle):
    pw, ph = flim._pad(width), flim._pad(height)
    size = pw * ph * ctrtex.BPP[fmt] // 8
    raw = bytes((i * 7 + i // 256) & 0xFF for i in range(size))
    footer = b"FLIM" + struct.pack("<HHIIHH", 0xFEFF, 0x14, 0x07020000, size + 0x28, 1, 0)
    number = {v: k for k, v in ctrtex.FORMATS.items()}[fmt]
    footer += b"imag" + struct.pack("<IHHHBBI", 0x10, width, height, 0x80, number, swizzle, size)
    return raw + footer


@pytest.mark.parametrize("fmt", ["LA8", "A8", "RGBA8", "L8"])
@pytest.mark.parametrize("swizzle", [0, 4, 8])
def test_round_trip(fmt, swizzle):
    data = make(54, 24, fmt, swizzle)
    img = flim.decode(data)
    assert img.size == (64, 32)
    assert flim.encode(data, img) == data


def test_orientation_is_consistent():
    """왼쪽 위 한 점을 찍으면 방향 값과 관계없이 다시 읽어도 왼쪽 위다."""
    for swizzle in (0, 4, 8):
        data = make(100, 20, "RGBA8", swizzle)
        canvas = Image.new("RGBA", (128, 32), (0, 0, 0, 0))
        canvas.putpixel((3, 1), (255, 0, 0, 255))
        back = flim.decode(flim.encode(data, canvas))
        assert back.getpixel((3, 1)) == (255, 0, 0, 255)


def test_format_change_updates_header():
    data = make(64, 64, "LA8", 4)
    out = flim.encode(data, flim.decode(data), "RGBA8")
    info = flim.info(out)
    assert info["format"] == "RGBA8" and info["size"] == 64 * 64 * 4
    assert struct.unpack_from("<I", out, len(out) - 0x28 + 0x0C)[0] == len(out)
    assert info["swizzle"] == 4 and (info["width"], info["height"]) == (64, 64)


def test_recompress_keeps_yaz0_alignment():
    """다시 묶은 .szs는 원본의 정렬 값을 지킨다(0이면 실기에서 GPU가 멈췄다)."""
    from k3ee import badge_pics, sarc

    original = sarc.yaz0_compress(b"abc" * 100, alignment=0x80)
    packed = badge_pics._recompress(original, b"xyz" * 50)
    assert struct.unpack_from(">I", packed, 8)[0] == 0x80
    assert sarc.yaz0_decompress(packed) == b"xyz" * 50


def test_layout_archive_refills_padding_from_new_picture(monkeypatch):
    """그림을 바꾸면 2의 거듭제곱으로 채운 바깥쪽도 새 그림의 마지막 열·행으로 다시 채운다(옛 가장자리가 남지 않게)."""
    from k3ee import badge_pics, sarc

    member = "timg/Tag.bflim"
    files = {member: make(54, 24, "LA8", 4), "blyt/Tag.bflyt": bytes(0x40)}
    packed = sarc.yaz0_compress(sarc.write(files, align=4, data_align=0x80, aligns={member: 0x80}), alignment=0x80)
    monkeypatch.setitem(badge_pics.LAYOUT, ("Tag", "Tag"), dict(lines=["가"], px=14, fill=(255, 255, 255)))
    out, changed = badge_pics.localize_layout_archive("Tag", packed)
    assert changed == ["Tag"] and out[8:12] == packed[8:12]
    img = flim.decode(sarc.read(sarc.yaz0_decompress(out))[member]).convert("RGBA")
    assert img.size == (64, 32)
    edge_col = [img.getpixel((53, y)) for y in range(24)]
    assert all([img.getpixel((x, y)) for y in range(24)] == edge_col for x in (54, 63))
    edge_row = [img.getpixel((x, 23)) for x in range(64)]
    assert [img.getpixel((x, 31)) for x in range(64)] == edge_row
    assert any(img.getpixel((x, y))[3] for x in range(54) for y in range(24))        # 글자가 그려졌다
