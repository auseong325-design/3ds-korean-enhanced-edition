import pytest
from PIL import Image, ImageDraw

from k3ee.badge_type import BLOCK, JUA, PRIZE, fit_ink, lettering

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


needs_fonts = pytest.mark.skipif(not all(p.is_file() for p in (JUA, BLOCK, PRIZE)),
                                 reason="배지 효과 글꼴(workspace/fonts)이 없음")


@needs_fonts
def test_daily_giveaway_after_etc1a4_roundtrip():
    from PIL import ImageStat
    from k3ee import ctrtex
    from k3ee.badge_pics import daily_giveaway

    flip = Image.Transpose.FLIP_TOP_BOTTOM
    buf = ctrtex.encode(daily_giveaway().transpose(flip), "ETC1A4")
    assert len(buf) == 65536
    img = ctrtex.decode(buf, 256, 256, "ETC1A4").transpose(flip)
    assert img.getbbox()[3] <= 227
    assert not img.crop((0, 0, 256, 43)).getbbox()

    def green(box):
        return ImageStat.Stat(img.crop(box)).mean[1]

    # 말풍선 양쪽 별과 빗금의 명도 차이, 프레임의 분홍색, 세 줄 모두의 아래쪽 단차.
    assert green((197, 82, 205, 91)) - green((182, 85, 191, 94)) > 40
    assert green((51, 94, 58, 102)) - green((33, 92, 41, 100)) > 26
    r, g, b, a = ImageStat.Stat(img.crop((13, 75, 19, 135))).mean
    assert r > 230 and 85 < g < 130 and b > 180 and a == 255
    for left, top, right, bottom in ((88, 67, 151, 95), (30, 117, 197, 167), (36, 153, 225, 205)):
        depths = []
        for x in range(left, right):
            ink = [y for y in range(top, bottom) if min(img.getpixel((x, y))[:2]) > 205
                   and img.getpixel((x, y))[2] < 160]
            if ink:
                depths.append(sum(max(img.getpixel((x, max(ink)+i))[:3]) < 80 for i in range(1, 9)))
        assert sum(d >= 3 for d in depths) >= len(depths) * .45 > 12


@needs_fonts
def test_missing_glyph_cannot_be_packed_as_a_square():
    with pytest.raises(ValueError, match="글자가 없습니다"):
        lettering(chr(0xffff), (40, 20), "white")


@needs_fonts
def test_prizes_grow_without_clipping_or_asymmetric_slope():
    from k3ee.badge_pics import draw_layout

    original = Image.new("RGBA", (256, 128))
    previous_w = previous_h = 0
    for suffix, text, center in (("1", "1개 획득!", 65), ("2", "2개 획득!", 65),
                                 ("3", "3개 획득!", 62), ("4Over", "잔뜩 획득!", 66)):
        img = draw_layout(("MgCrEftGetPrize", "MgCrGetPrize" + suffix), original, original.size)
        alpha = img.getchannel("A")
        mask = alpha.point(lambda v: 255 if v > 160 else 0)
        # 원판의 옅은 바깥빛과 실제 글자 경계를 구분한다.
        assert alpha.getbbox()[0] < mask.getbbox()[0] - 5
        assert alpha.getbbox()[0] > 0 and alpha.getbbox()[2] < original.width
        l, t, r, b = mask.getbbox()
        # 같은 글꼴의 원래 비율을 실제 GetGT 표시 폭에서 재야 한다.
        ref = lettering(text, (1200, 300), "prize", arch=.145)
        assert (r-l) * (310/256) / (b-t) == pytest.approx(ref.width/ref.height, rel=.035)
        assert previous_w < r-l and previous_h < b-t
        assert 110 <= r-l <= 236 and 44 <= b-t <= 62
        assert l >= 9 and r <= 247 and abs(l+r-256) <= 2
        assert abs(t+b-2*center) <= 2
        left = mask.crop((l, 0, l+24, 128)).getbbox()
        right = mask.crop((r-24, 0, r, 128)).getbbox()
        assert left and right and abs(left[1]-right[1]) <= 6
        previous_w, previous_h = r-l, b-t


@pytest.mark.parametrize("bounds, display_x, target", [
    ((200, 40), 1, (80, 40)),
    ((100, 80), 1, (100, 50)),
    ((100, 80), 1.25, (100, 62)),
    ((100, 32), .8, (80, 32)),
])
def test_fit_ink_preserves_ratio_on_display(bounds, display_x, target):
    assert fit_ink(Image.new("L", (200, 100)), bounds, display_x=display_x).size == target


@needs_fonts
@pytest.mark.parametrize("text, palette, tilt", [("오늘만!", "today", 0), ("무료", "wallet", 8)])
def test_wallet_letters_do_not_stretch_to_fill_a_wide_box(text, palette, tilt):
    narrow = lettering(text, (100, 200), palette, tilt=tilt)
    wide = lettering(text, (600, 72), palette, tilt=tilt)
    assert narrow.width/narrow.height == pytest.approx(wide.width/wide.height, rel=.025)


@needs_fonts
def test_wallet_has_distinct_highlights_and_shadows():
    from statistics import median

    def gold_green(label, row):
        # 위아래의 노란 획에서 녹색이 많을수록 밝은 금색이다.
        band = label.crop((0, row, label.width, row+7))
        return median(g for r, g, b, a in band.get_flattened_data() if r >= 235 and b < 140 and a > 240)

    today = lettering("오늘만!", (600, 120), "today")
    free = lettering("무료", (600, 120), "wallet")
    assert gold_green(today, 24) > gold_green(today, 87) + 15
    assert gold_green(free, 24) < gold_green(free, 87) - 25
    assert any(b > r+50 and a > 240 for r, g, b, a in today.get_flattened_data())
    assert not any(b > r+50 and a > 240 for r, g, b, a in free.get_flattened_data())


@needs_fonts
def test_start_uses_region_specific_pane_aspect():
    from k3ee.badge_pics import draw_layout
    from k3ee.badge_jpn_pics import _free_start

    original = Image.new("RGBA", (256, 128))
    us = draw_layout(("MgCrStart", "MgCrTextStart"), original, original.size)
    jp = _free_start(original)
    # 두 줄이 흰 판을 공유하므로 외곽 대신 주황색·빨간색 획 자체의 비율을 잰다.
    def aspect(img, stretch, top, bottom):
        crop = img.crop((0, top, 256, bottom))
        mask = Image.new("L", crop.size)
        mask.putdata([255 if r > 200 and g < 155 and b < 100 and a > 160 else 0
                      for r, g, b, a in crop.get_flattened_data()])
        left, high, right, low = mask.getbbox()
        return stretch * (right-left) / (low-high)

    for top, bottom in [(0, 60), (60, 128)]:
        assert aspect(us, 322/256, top, bottom) == pytest.approx(aspect(jp, 128/160, top, bottom), rel=.04)
    for img in (us, jp):
        assert min(img.getpixel((128, y))[3] for y in range(54, 65)) > 220


@needs_fonts
@pytest.mark.parametrize("name, size", [("MgCrGetLotHit", (254, 114)), ("MgCrGetLotHitSmall", (240, 64))])
def test_bonus_glow_fades_before_texture_boundary(name, size):
    from k3ee.badge_pics import draw_layout

    img = draw_layout(("MgCrEftGetLotWin", name), Image.new("RGBA", size), size)
    # ETC1A4의 첫 알파 단계는 17이다.
    alpha = img.getchannel("A")
    for y in (0, size[1]-1):
        assert alpha.crop((0, y, size[0], y+1)).getextrema()[1] < 8


def test_counter_stays_in_two_rows_above_number():
    from k3ee.badge_pics import draw_layout

    original = Image.new("RGBA", (86, 84))
    mask = draw_layout(("MgCrBtnPlay", "MgCrPlayTextLeft"), original, original.size).getchannel("A")
    mask = mask.point(lambda v: 255 if v > 70 else 0)
    a = mask.crop((0, 0, 86, 20)).getbbox()
    b = mask.crop((0, 20, 86, 84)).getbbox()
    assert a[1] >= 8 and b[3]+20 <= 34 and b[1]+20-a[3] >= 1
    assert 2 <= (a[0]+a[2]-b[0]-b[2])/2 <= 5


@needs_fonts
def test_wallet_is_independent_of_english_art():
    from k3ee.badge_pics import _free_today

    donor = Image.new("RGBA", (256, 256), "#0167bd")
    plates = {"TpOb_Intro01_Price01_256x154": donor}
    a, b = [_free_today(Image.new("RGBA", donor.size, c), plates) for c in ("black", "white")]
    assert a.tobytes() == b.tobytes()
    assert a.tobytes() != donor.tobytes()
    for box in ((0, 0, 256, 51), (0, 205, 256, 256), (214, 0, 256, 256)):
        assert a.crop(box).tobytes() == donor.crop(box).tobytes()


@needs_fonts
def test_seals_are_redrawn_on_clean_plates():
    from k3ee.badge_models import seal_two_days, seal_final_day, seal_new

    for draw in (seal_two_days, seal_final_day, seal_new):
        a, b = [draw(Image.new("RGBA", (64, 64), c)) for c in ("black", "white")]
        assert a.tobytes() == b.tobytes()
        assert a.getchannel("A").getextrema() == (255, 255)
