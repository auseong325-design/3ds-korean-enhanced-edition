"""k3ee.ctrtex의 ETC1 압축: 풀었을 때 원래 그림과 가깝고, 바뀌지 않은 블록은 원래 바이트를 지킨다."""
from PIL import Image, ImageDraw

from k3ee import ctrtex


def picture(alpha: bool) -> Image.Image:
    img = Image.new("RGBA", (32, 16), (40, 90, 200, 255))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 15, 7), fill=(250, 220, 30, 255))
    d.rectangle((16, 8, 31, 15), fill=(200, 30, 40, 0 if alpha else 255))
    for x in range(32):
        img.putpixel((x, 4), (x * 8, 255 - x * 8, 128, 255))
    return img


def error(a: Image.Image, b: Image.Image) -> float:
    pa, pb = list(a.convert("RGBA").getdata()), list(b.convert("RGBA").getdata())
    return sum(abs(x - y) for p, q in zip(pa, pb) for x, y in zip(p, q)) / (len(pa) * 4)


def test_etc1_round_trip_is_close():
    for fmt in ("ETC1", "ETC1A4"):
        src = picture(fmt == "ETC1A4")
        raw = ctrtex.encode(src, fmt)
        assert len(raw) == 32 * 16 * ctrtex.BPP[fmt] // 8
        assert error(ctrtex.decode(raw, 32, 16, fmt), src) < 6


def test_unchanged_blocks_keep_original_bytes():
    src = picture(True)
    raw = ctrtex.encode(src, "ETC1A4")
    decoded = ctrtex.decode(raw, 32, 16, "ETC1A4")
    assert ctrtex.encode(decoded, "ETC1A4", original=raw) == raw      # 아무것도 안 바꾸면 바이트가 같다
    changed = decoded.copy()
    changed.putpixel((30, 1), (255, 255, 255, 255))
    again = ctrtex.encode(changed, "ETC1A4", original=raw)
    blocks = [i for i in range(0, len(raw), 16) if raw[i:i + 16] != again[i:i + 16]]
    assert len(blocks) == 1


def test_reference_rgb_block_keeps_encoded_colors_with_original_alpha():
    fmt = "ETC1A4"
    original = ctrtex.encode(Image.new("RGBA", (8, 8), (60, 130, 210, 170)), fmt)
    reference = ctrtex.encode(Image.new("RGBA", (8, 8), (245, 215, 30, 255)), fmt)
    target = ctrtex.decode(original, 8, 8, fmt)
    colors = ctrtex.decode(reference, 8, 8, fmt).crop((0, 4, 4, 8))
    colors.putalpha(target.getchannel("A").crop((0, 4, 4, 8)))
    target.paste(colors, (0, 4))

    actual = ctrtex.encode(target, fmt, original=original, reference=reference)

    assert actual == original[:8] + reference[8:16] + original[16:]
    assert ctrtex.decode(actual, 8, 8, fmt).tobytes() == target.tobytes()
