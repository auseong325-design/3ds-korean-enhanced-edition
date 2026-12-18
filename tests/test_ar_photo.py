from PIL import ImageDraw
import pytest

from k3ee.ar_photo import (
    ANIMAL_BROWN, ANIMAL_SOURCE, ANIMAL_TILES, PIKMIN_COVER_TM, PIKMIN_GREEN, PIKMIN_JP_WORD_BOX, PIKMIN_SOURCE,
    PIKMIN_TITLE_ORIGIN, PIKMIN_TITLE_SCALE, _animal_stock_banner, _pikmin_parts, _pikmin_stock_banner, animal_logo,
    animal_stock_banner_logo, animal_title_logo, pikmin_letters, pikmin_logo, pikmin_stock_banner_logo, pikmin_title_logo,
)
from k3ee.build import BuildError


def _animal_banners():
    if not ANIMAL_SOURCE.is_file():
        pytest.skip("동물의 숲 한글 로고 원본 없음")
    try:
        data = _animal_stock_banner()
    except BuildError:
        pytest.skip("동물의 숲 사진 앱 일본판 원본 없음")
    stock = animal_stock_banner_logo(data)
    return data, stock, animal_logo(stock, (512, 256))


def _runs(image, y, solid=128):
    xs = [x for x in range(image.width) if image.getpixel((x, y))[3] > solid]
    runs, start = [], xs[0]
    for previous, x in zip(xs, xs[1:]):
        if x != previous + 1:
            runs.append((start, previous))
            start = x
    runs.append((start, xs[-1]))
    return runs


def _longest_white(image, y):
    best = length = 0
    for x in range(image.width):
        r, g, b, a = image.getpixel((x, y))
        length = length + 1 if min(r, g, b) * a > 0.62 * 255 * 255 else 0
        best = max(best, length)
    return best


def test_animal_banner_logo_follows_stock_construction():
    _, stock, logo = _animal_banners()
    # 아랫줄: 일본판과 같은 크기의 둥근 타일 네 개(큰 것·큰 것·작은 것·큰 것), 가운데 맞춤, 아래 끝은 일본판과 같다.
    tiles = _runs(logo, 230)
    assert len(tiles) == 4
    widths = [right - left + 1 for left, right in tiles]
    assert [abs(width - expected) <= 1 for width, expected in zip(widths, (74, 74, 51, 74))] == [True] * 4
    assert abs((tiles[0][0] + tiles[-1][1] + 1) / 2 - 256) <= 1
    for (left, right), (_, spec, face, lip, _) in zip(tiles, ANIMAL_TILES, strict=True):
        column = [logo.getpixel(((left + right) // 2, y))[3] for y in range(162, 256)]
        top = 162 + next(i for i, a in enumerate(column) if a > 128)
        bottom = 162 + max(i for i, a in enumerate(column) if a > 128)
        assert abs(top - spec["top"]) <= 1 and abs(bottom + 1 - spec["bottom"]) <= 1
        # 타일 면에 무늬가 없다: 면·두께·흰색 세 색 그대로인 화소가 대부분이고, 나머지는 글자 가장자리의 섞임뿐이다.
        pixels = [logo.getpixel((x, y)) for y in range(round(spec["top"]) + 2, round(spec["bottom"]) - 2)
                  for x in range(left + 3, right - 2)]
        assert all(a == 255 for *_, a in pixels)
        assert sum(p[:3] in (face, lip, (255, 255, 255)) for p in pixels) > 0.8 * len(pixels)
        assert sum(p[:3] == face for p in pixels) > 0.3 * len(pixels)

    # 윗줄: ｢함께｣·사진기·｢사진｣의 테가 한 덩어리로 이어지고 가운데 맞춤이다.
    top = logo.crop((0, 70, 512, 157)).getchannel("A").point(lambda v: 255 if v > 128 else 0)
    seed = next((x, 125 - 70) for x in range(512) if top.getpixel((x, 125 - 70)))
    ImageDraw.floodfill(top, seed, 128)
    assert 255 not in top.get_flattened_data()
    line = _runs(logo, 125)
    assert abs((line[0][0] + line[-1][1] + 1) / 2 - 256) <= 1
    # ™은 윗줄 테와 겹치지 않고 일본판처럼 테 오른쪽 끝(152행)에서 떨어져 있다(일본판 468 → ™ 480).
    for image in (stock, logo):
        line_right = _runs(image, 152)[-1][1]
        mark = [x for y in range(155, 167) for x in range(line_right + 1, 512) if image.getpixel((x, y))[3] > 128]
        assert mark and min(mark) - line_right >= 10
    # 사진기는 일본판과 같은 크기다: 돌출부·몸체·깎은 모서리 높이에서 가장 긴 흰 구간의 폭, 렌즈 지름.
    for y in (80, 86, 93, 98, 148, 151):
        assert abs(_longest_white(logo, y) - _longest_white(stock, y)) <= 1
    lens = [x for x in range(512) if logo.getpixel((x, 121))[:3] == ANIMAL_BROWN and min(logo.getpixel((x, 100))[:3]) > 200]
    assert abs(len(lens) - 37) <= 2

    # 나무: 붉은 열매 셋이 있고, 줄기가 끊기지 않고 첫 글자의 테까지 내려온다.
    red = [(x, y) for y in range(20, 100) for x in range(512)
           if logo.getpixel((x, y))[3] > 200 and logo.getpixel((x, y))[0] > 200 and logo.getpixel((x, y))[1] < 120]
    assert len(red) > 300
    trunk_x = round(sum(x for x, _ in red) / len(red))
    column = [logo.getpixel((trunk_x, y)) for y in range(max(y for _, y in red), 125)]
    assert all(a > 200 for *_, a in column)


def test_animal_title_logo_fits_stock_texture():
    data, _, _ = _animal_banners()
    title = animal_title_logo(data, (512, 128))
    x0, y0, x1, y1 = title.getchannel("A").point(lambda v: 255 if v > 128 else 0).getbbox()
    assert y0 >= 0 and y1 <= 128
    assert abs((y0 + y1) / 2 - 63.5) <= 1
    # 가로 가운데는 ™을 뺀 몸체(타일 줄)로 맞춘다.
    tiles = _runs(title, y1 - 10)
    assert abs((tiles[0][0] + tiles[-1][1] + 1) / 2 - 255.5) <= 1


def _pikmin_banners():
    if not PIKMIN_SOURCE.is_file():
        pytest.skip("피크민 한국판 Wii 표지 원본 없음")
    try:
        data = _pikmin_stock_banner()
    except BuildError:
        pytest.skip("피크민 사진 앱 일본판 원본 없음")
    stock = pikmin_stock_banner_logo(data)
    return data, stock, pikmin_logo(stock, (512, 256))


def _components(mask):
    """255인 화소의 연결 요소 상자(왼, 위, 오른, 아래)와 넓이."""
    work, found = mask.copy(), []
    for y in range(work.height):
        for x in range(work.width):
            if work.getpixel((x, y)) == 255:
                ImageDraw.floodfill(work, (x, y), 100)
                part = work.point(lambda v: 255 if v == 100 else 0)
                found.append((part.getbbox(), sum(1 for v in part.get_flattened_data() if v)))
                work = work.point(lambda v: 50 if v == 100 else v)
    return found


def test_pikmin_letters_follow_their_leaves():
    _, stock, _ = _pikmin_banners()
    letters = pikmin_letters(stock.crop(PIKMIN_JP_WORD_BOX))
    assert len(letters) == 3
    for letter, _ in letters:
        alpha = letter.getchannel("A").point(lambda v: 255 if v > 128 else 0)
        # 상자로 자른 곧은 변이 없다: 잎 테두리는 들쭉날쭉해서 가장 바깥 줄·열에 걸친 화소가 적다.
        for edge in (alpha.crop((0, 0, 1, alpha.height)), alpha.crop((alpha.width - 1, 0, alpha.width, alpha.height)),
                     alpha.crop((0, 0, alpha.width, 1)), alpha.crop((0, alpha.height - 1, alpha.width, alpha.height))):
            assert sum(1 for v in edge.get_flattened_data() if v) < 0.3 * max(edge.size)
        pixels = letter.get_flattened_data()
        assert sum(min(r, g, b) > 190 and a > 220 for r, g, b, a in pixels) > 600
        assert sum(min(g - r, g - b) > 30 and a > 220 for r, g, b, a in pixels) > 1200
    # 표지의 ™(｢민｣ 잎 오른쪽 아래에 붙은 연두 글씨)은 들어오지 않는다.
    last, (left, top) = letters[-1]
    for y in range(PIKMIN_COVER_TM[1], PIKMIN_COVER_TM[3]):
        for x in range(PIKMIN_COVER_TM[0] + 2, PIKMIN_COVER_TM[2]):
            if 0 <= x - left < last.width and 0 <= y - top < last.height:
                assert last.getpixel((x - left, y - top))[3] == 0


def _camera_white(image, y, center):
    return max((len(run) for run in "".join("w" if min(image.getpixel((x, y))[:3]) > 200 and image.getpixel((x, y))[3] > 200
                                             else "." for x in range(center - 60, center + 60)).split(".")), default=0)


def test_pikmin_banner_logo_follows_stock_construction():
    _, stock, logo = _pikmin_banners()
    # 윗줄: 동물의 숲과 같은 짜임이 5 아래에 있다. 사진기는 일본판과 같은 크기, 테와 렌즈는 짙은 녹색, 줄은 가운데 맞춤.
    centers = []
    for image in (stock, logo):
        # 150행에서 가장 긴 흰 구간이 사진기 몸체다.
        white = [x for x in range(512) if min(image.getpixel((x, 150))[:3]) > 200 and image.getpixel((x, 150))[3] > 200]
        runs, start = [], white[0]
        for previous, x in zip(white, white[1:]):
            if x != previous + 1:
                runs.append((start, previous))
                start = x
        runs.append((start, white[-1]))
        body = max(runs, key=lambda run: run[1] - run[0])
        centers.append((body[0] + body[1]) // 2)
    # 일본판 두 앱의 사진기는 같은 그림이다(흰 폭을 소수로 재면 88.1·88.3). 정수 문턱으로 세면 ETC1 색 잡음으로 1 더 차이 날 수 있다.
    for y in (85, 91, 98, 103, 150, 155):
        assert abs(_camera_white(logo, y, centers[1]) - _camera_white(stock, y, centers[0])) <= 2
    assert logo.getpixel((centers[1], 126))[:3] == PIKMIN_GREEN
    line = _runs(logo, 130)
    assert abs((line[0][0] + line[-1][1] + 1) / 2 - 256) <= 1
    # 머리·꽃·윗줄이 한 덩어리다(머리 밑동이 첫 글자의 테 뒤로 이어진다).
    top = logo.crop((0, 30, 512, 166)).getchannel("A").point(lambda v: 255 if v > 128 else 0)
    parts = _components(top)
    assert len(parts) == 1
    red = [(x, y) for y in range(40, 120) for x in range(512)
           if logo.getpixel((x, y))[3] > 200 and logo.getpixel((x, y))[0] > logo.getpixel((x, y))[1] + 100]
    assert len(red) > 600
    # 빨간 밑동 바로 밑(경계 섞임 한 줄 건너)이 테 색이다.
    assert sum(1 for x, y in red if logo.getpixel((x, y + 2))[:3] == PIKMIN_GREEN) > 20
    # 아랫줄: 꽃 글자 셋이 일본판 글자 높이(173~248)로, 상자 사이가 거의 붙어 있다. ™은 마지막 글자 오른쪽 위.
    word = _components(logo.crop((0, 166, 512, 256)).getchannel("A").point(lambda v: 255 if v > 128 else 0))
    boxes = sorted(box for box, area in word if area > 1500)
    assert len(boxes) == 3
    for box in boxes:
        assert abs(box[1] + 166 - 173) <= 3 and abs(box[3] + 166 - 248) <= 2
    for left, right in zip(boxes, boxes[1:]):
        assert -2 <= right[0] - left[2] <= 3
    marks = sorted(box for box, area in word if area <= 1500 and box[0] > boxes[-1][2] - 4)
    assert marks and marks[0][1] + 166 < boxes[-1][1] + 166 + 10
    assert abs((boxes[0][0] + marks[-1][2]) / 2 - 258) <= 2


def test_pikmin_title_logo_is_banner_scaled_like_stock():
    data, _, logo = _pikmin_banners()
    title = pikmin_title_logo(data, (512, 256))
    alpha = lambda image: image.getchannel("A").point(lambda v: 255 if v > 128 else 0).getbbox()
    x0, y0, x1, y1 = alpha(logo)
    expected = [v * PIKMIN_TITLE_SCALE + o for v, o in zip((x0, y0, x1, y1), PIKMIN_TITLE_ORIGIN * 2)]
    assert all(abs(a - b) <= 1.5 for a, b in zip(alpha(title), expected))


def test_pikmin_letters_take_stock_colors():
    # 잎·꽃잎·꽃술의 색 분포(채널별 아래 사분위·가운데값)가 일본판 꽃 글자와 같다: 표지의 청록 잎·크림색 꽃잎·옅은 노랑 꽃술을 남기지 않는다.
    # 위 사분위는 보지 않는다: 표지가 더 흐려서 꽃잎과 잎 사이 밝은 연두 화소 띠가 일본판(1화소)보다 넓다(색이 아니라 선명도 차이).
    _, stock, _ = _pikmin_banners()
    reference = stock.crop(PIKMIN_JP_WORD_BOX)
    letters = pikmin_letters(reference)

    def quartiles(pixels):
        parts = ([], [], [])
        for r, g, b, a in pixels:
            if a >= 250:
                weights = _pikmin_parts(r, g, b)
                parts[weights.index(max(weights))].append((r, g, b))
        result = []
        for part in parts:
            assert len(part) > 1000
            result.append([[sorted(c[k] for c in part)[int(len(part) * f)] for f in (0.25, 0.5)] for k in range(3)])
        return result

    want = quartiles(reference.get_flattened_data())
    got = quartiles([pixel for letter, _ in letters for pixel in letter.get_flattened_data()])
    for want_part, got_part in zip(want, got, strict=True):
        for want_channel, got_channel in zip(want_part, got_part, strict=True):
            assert all(abs(a - b) <= 15 for a, b in zip(want_channel, got_channel, strict=True)), (want_part, got_part)

def test_banner_logos_stay_inside_what_the_model_shows():
    # 배너 모델의 로고 면은 512×256 텍스처의 위 35.6행을 보여 주지 않는다. RC6의 동물의 숲 로고는 나무가 30행에서 시작해
    # 실기 HOME에서 나무 끝이 잘렸다(docs/TESTING.md T108).
    from k3ee.ar_photo import animal_banner, animal_banner_logo, banner, logo_window, pikmin_banner

    data, stock, plain = _animal_banners()
    left, top, right, bottom = logo_window(data)
    assert (left, right, bottom) == (0, 512, 256) and 35 < top < 36
    logo = animal_banner_logo(stock)
    x0, y0, x1, y1 = logo.getchannel("A").getbbox()
    assert y0 >= top + 2 and y1 <= bottom - 2 and x0 > left and x1 < right
    # 일본판 로고가 차지하는 세로 범위에 들고 가로 가운데는 그대로다. 짜임은 줄이기만 했다(나무 열매 셋, 타일 넷).
    solid = lambda image: image.getchannel("A").point(lambda v: 255 if v > 128 else 0).getbbox()
    assert abs(solid(logo)[1] - solid(stock)[1]) <= 1 and abs(solid(logo)[3] - solid(stock)[3]) <= 1
    tiles = _runs(logo, solid(logo)[3] - 20)
    assert len(tiles) == 4 and abs((tiles[0][0] + tiles[-1][1] + 1) / 2 - 256) <= 1
    red = [(x, y) for y in range(y0, 110) for x in range(512)
           if logo.getpixel((x, y))[3] > 200 and logo.getpixel((x, y))[0] > 200 and logo.getpixel((x, y))[1] < 120]
    assert len(red) > 250 and min(y for _, y in red) > y0 + 3      # 맨 위 열매 위로 나무 관의 테가 남아 있다
    assert len(animal_banner(data)) > len(data)
    # 줄이지 않은 로고는 빌드가 막는다.
    with pytest.raises(ValueError, match="벗어납니다"):
        banner(data, plain)

    data, _, logo = _pikmin_banners()
    assert logo_window(data) == (left, top, right, bottom)
    x0, y0, x1, y1 = logo.getchannel("A").getbbox()
    assert y0 >= top + 2 and y1 <= bottom - 2
    assert len(pikmin_banner(data)) > len(data)
