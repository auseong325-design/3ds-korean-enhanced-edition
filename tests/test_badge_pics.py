from PIL import Image, ImageDraw

from k3ee.badge_models import crane_shutter
from k3ee.badge_pics import DAILY_STICKER_BOX, _once_a_day


def test_daily_stickers_use_the_same_art_and_proportions():
    master = Image.new("RGBA", (168, 137), (0, 71, 187, 255))
    draw = ImageDraw.Draw(master)
    draw.line([(4, 1), (67, 126)], fill=(50, 161, 252), width=6)
    draw.rectangle((58, 35, 101, 83), fill=(255, 240, 51))

    blank = Image.new("RGBA", (512, 256), (62, 146, 189, 255))
    talk = _once_a_day(blank, master)
    shutter = crane_shutter(master)(blank)

    assert talk.crop(DAILY_STICKER_BOX).tobytes() == master.tobytes()
    expected = blank.copy()
    expected.alpha_composite(master.resize((92, 75), Image.Resampling.LANCZOS), (134, 8))
    assert shutter.tobytes() == expected.tobytes()
