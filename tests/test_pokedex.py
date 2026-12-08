from pathlib import Path
import struct

import pytest
from PIL import Image, ImageChops, ImageStat

from k3ee import bcfna, cbmd, ctrtex, lzh8, pokedex, pokedex_black2, pokedex_logo
from k3ee.bcma import read_bcma
from k3ee.cgfx import textures
from k3ee.build import BuildError, find_extracted
from k3ee.manual import FontMetrics
from k3ee.plaza_manual import korean_font
from k3ee.pokedex_manual import build as build_manual
from k3ee.swapdoodle_banner import KOREA_SLOT, read_cbmd
from k3ee.titles import lookup


@pytest.fixture(scope="module")
def source() -> Path:
    title = lookup("Pokédex 3D Pro", "jpn", "eshop-app")
    try:
        return find_extracted(title, 1040)
    except BuildError:
        pytest.skip("포켓몬 전국도감 Pro v1040 원본 없음")


def test_lzh8_literal_store_round_trips_all_byte_values():
    sample = bytes(range(256)) * 5 + b"end"
    assert lzh8.decompress(lzh8.store(sample)) == sample


def test_pokedex_name_lists_follow_korean_order(source):
    """기술마다 배우는 포켓몬 목록(pokemonlistpool, 기술 559개 × 2)은 앱이 미리 이름순으로 정렬해 둔 표다.
    한국어 이름 가나다순, 같은 이름은 원래 차례. (도감 목록의 ｢이름｣ 정렬은 data.flz의 차례 표다.)"""
    romfs = source / "romfs"
    patched = pokedex.romfs_files(romfs)
    names = pokedex.species_names(lzh8.decompress(patched["data/en/data.flz"]), lzh8.decompress(patched["data/en/stringpool.binz"]))
    stock = pokedex.list_blocks(lzh8.decompress((romfs / "data/en/pokemonlistpool.binz").read_bytes()))
    lists = pokedex.list_blocks(lzh8.decompress(patched["data/en/pokemonlistpool.binz"]))
    assert len(lists) == len(stock) == 1118
    for old, new in zip(stock, lists):
        assert sorted(old) == sorted(new)
        assert [names[i] for i in new] == sorted(names[i] for i in new)
        for a, b in zip(new, new[1:]):
            if names[a] == names[b]:
                assert old.index(a) < old.index(b)
    longest = max(lists, key=len)
    assert names[longest[0]].startswith("가")


def test_pokedex_reads_back_every_localized_species_name(source):
    romfs = source / "romfs"
    patched = pokedex.romfs_files(romfs)
    stock = lzh8.decompress((romfs / "data/en/data.flz").read_bytes())
    records = lzh8.decompress(patched["data/en/data.flz"])
    bank = pokedex.pool_strings(lzh8.decompress(patched["data/en/stringpool.binz"]))
    translation = pokedex._read("data.json")
    names = []
    for index in range(649):
        at = 0xE760 + 0xF8 * index
        prior, new = (struct.unpack_from("<I", file, at)[0] for file in (stock, records))
        name = bank[new].decode("utf-8")
        assert name == translation[str(prior)]
        assert any("가" <= char <= "힣" for char in name)
        names.append(name)
    assert [names[index - 1] for index in (1, 25, 152, 252, 387, 494, 649)] == [
        "이상해씨", "피카츄", "치코리타", "나무지기", "모부기", "비크티니", "게노세크트",
    ]
    sub = patched["font/sub_eu.bcfna"]
    assert struct.unpack_from("<H", sub, 36)[0] == 3
    official = pokedex_black2.load()["descriptions"]
    for index in range(738):
        at = 0xE760 + 0xF8 * index
        number = struct.unpack_from("<I", stock, at + 4)[0] + 1
        refs = struct.unpack_from("<4I", records, at - 0x18)
        assert [bank[ref].decode() for ref in refs] == [official[number]] * 4


def _texts(records: bytes, pool: dict[int, bytes], places: list[int]) -> list[str]:
    return [pool[struct.unpack_from("<I", records, at)[0]].decode("utf-8") for at in places]


def _fields(stock: bytes, stock_pool: dict[int, bytes]) -> dict[str, list[int]]:
    moves = [pokedex.MOVE_NAMES + index * 0x48 for index in range(pokedex_black2.MOVE_COUNT)]
    notes = [at + offset for at in moves for offset in (-16, -12)
             if struct.unpack_from("<I", stock, at + offset)[0] != 0xFFFFFFFF]
    species = [0xE760 + index * 0xF8 for index in range(738)]
    by_text = {text: offset for offset, text in stock_pool.items()}
    first, last = by_text[b"\x08Level up"], by_text[b"\x08Link trade while it is holding a Prism Scale"]
    evolution = [offset for offset in stock_pool if first <= offset <= last]
    return {
        "기술 이름": moves,
        "기술 설명": [at - 28 for at in moves],
        "기술 효과": [at - 20 for at in moves],
        "기술 보충": notes,
        "특성 이름": [pokedex.ABILITIES + index * 0x20 for index in range(pokedex_black2.ABILITY_COUNT)],
        "특성 설명": [pokedex.ABILITIES + index * 0x20 + 4 for index in range(pokedex_black2.ABILITY_COUNT)],
        "분류": [pokedex.CLASSIFICATIONS + index * 0x18 for index in range(pokedex_black2.SPECIES_COUNT)],
        "종 이름": species,
        "도감 설명": [at - 0x18 for at in species],
        # 진화 조건은 레코드 대신 문자열 위치로 고른다(빌드에서 같은 위치를 쓴다).
        "진화 조건": [-offset for offset in evolution],
    }


def test_pokedex_korean_text_fits_english_box_widths(source):
    """글 칸 넘침 계산 검사: 칸 종류마다 영문 원문의 가장 넓은 줄 폭과 줄 수를 넘지 않는다."""
    romfs = source / "romfs"
    patched = pokedex.romfs_files(romfs)
    stock = lzh8.decompress((romfs / "data/en/data.flz").read_bytes())
    stock_pool = pokedex.pool_strings(lzh8.decompress((romfs / "data/en/stringpool.binz").read_bytes()))
    records = lzh8.decompress(patched["data/en/data.flz"])
    pool = pokedex.pool_strings(lzh8.decompress(patched["data/en/stringpool.binz"]))
    advances = bcfna.advances(patched["font/font_eu.bcfna"])
    translation = pokedex._read("data.json")

    def width(text: str) -> int:
        return max(sum(advances[ord(char)] for char in line if char != "\b") for line in text.split("\n"))

    for kind, places in _fields(stock, stock_pool).items():
        if kind == "진화 조건":
            english = [stock_pool[-at].decode() for at in places]
            korean = [translation[str(-at)] for at in places]
        else:
            english, korean = _texts(stock, stock_pool, places), _texts(records, pool, places)
        assert all(any("가" <= char <= "힣" for char in text) for text in korean), kind
        box, lines = max(map(width, english)), max(text.count("\n") for text in english)
        assert not [text for text in korean if width(text) > box], kind
        assert max(text.count("\n") for text in korean) <= lines, kind


def test_pokedex_uses_black2_move_ability_and_classification_text(source):
    official = pokedex_black2.load()
    romfs = source / "romfs"
    patched = pokedex.romfs_files(romfs)
    stock = lzh8.decompress((romfs / "data/en/data.flz").read_bytes())
    stock_pool = pokedex.pool_strings(lzh8.decompress((romfs / "data/en/stringpool.binz").read_bytes()))
    records = lzh8.decompress(patched["data/en/data.flz"])
    pool = pokedex.pool_strings(lzh8.decompress(patched["data/en/stringpool.binz"]))
    fields = _fields(stock, stock_pool)
    moves = range(1, pokedex_black2.MOVE_COUNT + 1)
    assert _texts(records, pool, fields["기술 이름"]) == [official["move_names"][n] for n in moves]
    assert _texts(records, pool, fields["기술 설명"]) == [official["move_descriptions"][n] for n in moves]
    assert _texts(records, pool, [at + 4 for at in fields["기술 설명"]]) == _texts(records, pool, fields["기술 설명"])
    assert _texts(records, pool, fields["분류"]) == official["classifications"][1:]
    abilities = dict(zip(_texts(records, pool, fields["특성 이름"]), _texts(records, pool, fields["특성 설명"]),
                         strict=True))
    assert abilities == dict(zip(official["ability_names"][1:], official["ability_descriptions"][1:], strict=True))
    # 영문 원문으로 기술 번호와 특성 순서를 확인한다.
    english = _texts(stock, stock_pool, fields["기술 이름"])
    assert [english[n - 1] for n in (1, 33, 71, 557, 559)] == ["Pound", "Tackle", "Absorb", "V-create", "Fusion Bolt"]
    assert official["move_names"][1] == "막치기" and abilities["달마모드"] == "위급할 때 모습이 변화한다."
    assert _texts(stock, stock_pool, fields["특성 이름"])[-1] == "Zen Mode"
    assert _texts(records, pool, fields["분류"])[:3] == ["씨앗포켓몬"] * 3


def test_pokedex_shows_japanese_metric_height_and_weight(source):
    romfs = source / "romfs"
    patched = pokedex.romfs_files(romfs)
    records = lzh8.decompress(patched["data/en/data.flz"])
    pool = pokedex.pool_strings(lzh8.decompress(patched["data/en/stringpool.binz"]))
    japanese = lzh8.decompress((romfs / "data/ja/data.flz").read_bytes())
    japanese_pool = pokedex.pool_strings(lzh8.decompress((romfs / "data/ja/stringpool.binz").read_bytes()))
    # 마지막 4개 레코드(쓰이지 않는 바스라오)는 키·몸무게가 Null이다.
    places = [pokedex.SPECIES_NAMES + index * pokedex.SPECIES_SIZE + offset
              for index in range(pokedex.SPECIES_RECORDS - 4) for offset in (-4, 8)]
    korean = _texts(records, pool, places)
    assert korean == _texts(japanese, japanese_pool, places)
    assert korean[459 * 2:459 * 2 + 2] == ["2.2m", "135.5kg"]
    # AR 뷰어의 「??? 단위」도 일본어판과 같은 단위를 쓴다.
    script = patched["scripts_en/page_ar3d.fsb"]
    begin, end, strings = pokedex.fsb_strings(script)
    pool_at = struct.unpack_from("<I", script, 12)[0]
    pushed = {script[pool_at + offset:script.index(b"\0", pool_at + offset)].decode()
              for offset in (int.from_bytes(script[at + 1:at + 4], "little")
                             for at in range(begin, end) if script[at] == 0x13)
              if pool_at + offset < len(script)}
    assert {"kg", "m"} <= pushed and not {"lbs.", "ft."} & pushed


def test_pokedex_type_badges_use_black2_korean_type_names(source):
    """타입 배지·기술 목록 타입 열의 글자(0x4CBD8부터 0x18씩 17개, 영문은 약자 NRM…)가 블랙 2의 타입 이름이다."""
    romfs = source / "romfs"
    patched = pokedex.romfs_files(romfs)
    places = [0x4CBD8 + index * 0x18 for index in range(17)]
    stock = lzh8.decompress((romfs / "data/en/data.flz").read_bytes())
    stock_pool = pokedex.pool_strings(lzh8.decompress((romfs / "data/en/stringpool.binz").read_bytes()))
    records = lzh8.decompress(patched["data/en/data.flz"])
    pool = pokedex.pool_strings(lzh8.decompress(patched["data/en/stringpool.binz"]))
    assert _texts(stock, stock_pool, places)[:3] == ["NRM", "FIR", "WTR"]
    assert _texts(records, pool, places) == [
        "노말", "불꽃", "물", "전기", "풀", "에스퍼", "격투", "독", "땅", "비행", "드래곤", "벌레", "바위", "고스트", "얼음",
        "강철", "악",
    ]


def test_pokedex_small_font_hangul_is_black2_bitmap(source):
    """본문 글꼴의 한글은 모두 블랙 2 대화창 글꼴 비트맵 그대로다(공유 글꼴을 줄인 반투명 글자가 없다)."""
    patched = pokedex.romfs_files(source / "romfs")
    hangul = pokedex_black2.load_font()["glyphs"]
    font = patched["font/font_eu.bcfna"]
    codes = [code for code in bcfna.advances(font) if 0xAC00 <= code <= 0xD7A3]
    assert len(codes) > 1000
    for code in codes:
        image, (left, width, advance) = bcfna.glyph(font, code)
        expected = [[15 if row >> (11 - x) & 1 else 0 for x in range(11)] for row in hangul[code]]
        assert image[2:12] == expected and not any(map(any, image[:2] + image[12:])), chr(code)
        assert (left, advance) == (0, 11) and not any(any(line[width:]) for line in image), chr(code)
    # 큰 글꼴(공유 글꼴을 줄여 만든다)도 그린 화소가 글리프 폭 안에 있다. 앱은 셀 왼쪽부터 글리프 폭만큼만 그린다.
    sub = patched["font/sub_eu.bcfna"]
    for code in (code for code in bcfna.advances(sub) if 0xAC00 <= code <= 0xD7A3):
        image, (_, width, _) = bcfna.glyph(sub, code)
        assert not any(any(line[width:]) for line in image), chr(code)


def test_pokedex_black2_font_glyphs_fit_small_font_cell():
    font = pokedex_black2.load_font()
    assert font["width"] == 12 and len(font["glyphs"]) == 2355
    # 10행이고 12번째 열은 비어 있어 본문 글꼴 셀(11×14)에 들어간다.
    assert all(len(rows) == 10 and any(rows) and not any(row & 1 for row in rows) for rows in font["glyphs"].values())


def test_pokedex_black2_text_is_complete():
    official = pokedex_black2.load()
    assert len(official["descriptions"]) == len(official["classifications"]) - 1 == pokedex_black2.SPECIES_COUNT
    assert len(official["move_names"]) == len(official["move_descriptions"]) == pokedex_black2.MOVE_COUNT + 1
    assert len(official["ability_names"]) == len(official["ability_descriptions"]) == pokedex_black2.ABILITY_COUNT + 1
    assert all(text.count("\n") == 2 for text in official["descriptions"].values())
    assert official["classifications"][1] == "씨앗포켓몬"
    assert official["move_names"][559] == "크로스썬더"


def test_pokedex_translation_has_no_text_replaced_by_black2(source):
    """블랙 2 원문으로 바뀌는 자리(분류, 기술 이름·설명, 특성 설명, 도감 설명)의 예전 번역은 두지 않는다."""
    stock = lzh8.decompress((source / "romfs/data/en/data.flz").read_bytes())
    moves = [pokedex.MOVE_NAMES + index * 0x48 for index in range(pokedex_black2.MOVE_COUNT)]
    places = [*moves, *(at - 28 for at in moves),
              *(pokedex.ABILITIES + index * 0x20 + 4 for index in range(pokedex_black2.ABILITY_COUNT)),
              *(pokedex.CLASSIFICATIONS + index * 0x18 for index in range(pokedex_black2.SPECIES_COUNT))]
    replaced = {struct.unpack_from("<I", stock, at)[0] for at in places}
    for index in range(738):
        replaced.update(struct.unpack_from("<4I", stock, 0xE760 + index * 0xF8 - 0x18))
    # 특성 이름은 Pro의 영어 이름순 표를 블랙 2 번호에 잇는 데 쓰므로 남긴다.
    names = {struct.unpack_from("<I", stock, pokedex.ABILITIES + index * 0x20)[0]
             for index in range(pokedex_black2.ABILITY_COUNT)}
    assert not {int(offset) for offset in pokedex._read("data.json")} & (replaced - names)


def test_pokedex_home_banner_updates_only_korean_model(source):
    before = (source / "exefs/banner.bin").read_bytes()
    after = pokedex_logo.home_banner(before, (source / "romfs/gui/jp/gui_title.z5").read_bytes())
    before_slots, before_wav = read_cbmd(before)
    after_slots, after_wav = read_cbmd(after)
    assert before[before_wav:] == after[after_wav:]
    assert before_wav % 32 == after_wav % 32
    assert [bool(at) for at in before_slots] == [bool(at) for at in after_slots]
    for slot, offset in enumerate(before_slots):
        if offset:
            assert (cbmd.model(before, slot) == cbmd.model(after, slot)) == (slot != KOREA_SLOT)


def test_pokedex_banner_reuses_the_title_screen_logo(source):
    """한국 칸은 일본 칸 모델(두 줄 로고)을 본뜨고, 로고는 시작 화면의 한국어 로고를 줄인 것이다."""
    banner = (source / "exefs/banner.bin").read_bytes()
    title = (source / "romfs/gui/jp/gui_title.z5").read_bytes()
    after = pokedex_logo.home_banner(banner, title)
    japan, korea = cbmd.model(banner, cbmd.JPN_SLOT), cbmd.model(after, KOREA_SLOT)
    # 텍스처와 모델 이름(JPN_JP → 원래 한국 칸의 KOR_KR) 말고는 일본 칸 모델과 바이트가 같다.
    w, h, fmt, at, size = textures(japan)["COMMON1"]
    assert len(japan) == len(korea) and japan[at + size:] == korea[at + size:]
    renamed = japan[:at].replace(b"\x00JPN_JP\x00", b"\x00KOR_KR\x00")
    assert renamed != japan[:at] and renamed == korea[:at]
    assert b"\x00KOR_KR\x00" in cbmd.model(banner, KOREA_SLOT)
    stock = cbmd.texture(japan, "COMMON1")
    # 합성 규칙: 일본판 텍스처를 이어 붙였다 되돌리면 그대로다.
    assert pokedex_logo._banner_atlas(stock, pokedex_logo._banner_composite(stock)).tobytes() == stock.tobytes()
    logo = pokedex_logo._banner_composite(cbmd.texture(korea, "COMMON1"))
    _, app = pokedex_logo._korean_app_atlas(title)
    def worst(want, region):
        diff = ImageChops.difference(want.convert("RGB"), logo.convert("RGB"))
        return max(ImageStat.Stat(diff, mask=region).extrema[channel][1] for channel in range(3))

    # 위 줄(포켓몬)·아래 줄(전국도감)은 시작 화면 한국어 줄을 일본판 배너의 짜임대로, 전체 비율만 줄여 놓은 것(RGBA4 양자화만큼만 다르다).
    pro = pokedex_logo._placed(app.crop(pokedex_logo._APP_PRO), pokedex_logo._fitted_place("pro"), logo.size)
    for name, box in (("upper", (25, 0, 285, 64)), ("lower", (6, 66, 349, 144))):
        want = pokedex_logo._placed(app.crop(box), pokedex_logo._fitted_place(name), logo.size)
        region = want.getchannel("A").point(lambda value: 255 if value == 255 else 0)
        if name == "lower":
            region = ImageChops.subtract(region, pro.getchannel("A").point(lambda value: 255 if value else 0))
        assert region.getbbox() and worst(want, region) <= 17
    # 읽기 줄(ぜんこくずかんプロ) 자리는 비었다.
    assert logo.crop((0, 134, 160, 158)).getchannel("A").getbbox() is None
    # Pro 몸과 ™는 배너 원본 픽셀을 같은 비율로 줄인 것이다.
    stock_logo = pokedex_logo._banner_composite(stock)
    shrunk = pokedex_logo._placed(stock_logo, (pokedex_logo._BANNER_FIT, *pokedex_logo._fitted(0, 0)), logo.size)
    body = pro.getchannel("A").point(lambda value: 255 if value >= 250 else 0)
    assert body.getbbox() and worst(shrunk, body) <= 17
    (x0, y0), (x1, y1) = (pokedex_logo._fitted(*corner) for corner in ((301, 155), (320, 166)))
    mark = Image.new("L", logo.size)
    mark.paste(shrunk.getchannel("A").crop((int(x0), int(y0), int(x1) + 1, int(y1) + 1))
               .point(lambda value: 255 if value == 255 else 0), (int(x0), int(y0)))
    assert mark.getbbox() and worst(shrunk, mark) <= 17


# HOME 메뉴(Azahar)에서 로고 판을 격자로 채워 잰, 합성본 행마다 보이는 오른쪽 끝. 그 바깥(오른쪽 위 곡선 밖)은 그려지지 않는다.
_POKEDEX_BANNER_VISIBLE = ((0, 209.4), (4, 222.0), (8, 232.4), (12, 245.8), (16, 255.4), (20, 265.1), (24, 271.7),
                           (28, 279.9), (32, 287.3), (36, 293.3), (40, 299.2), (44, 305.9), (48, 311.1), (52, 317.0),
                           (56, 320.0))


def test_pokedex_banner_logo_stays_inside_the_drawn_area(source):
    """한국어 "몬"의 오른쪽 위가 HOME 메뉴가 그리지 않는 곡선 밖으로 나가 잘려 보이던 것(2026-12-06)을 막는다."""
    banner = (source / "exefs/banner.bin").read_bytes()
    after = pokedex_logo.home_banner(banner, (source / "romfs/gui/jp/gui_title.z5").read_bytes())
    logo = pokedex_logo._banner_composite(cbmd.texture(cbmd.model(after, KOREA_SLOT), "COMMON1"))
    alpha = logo.getchannel("A")

    def edge(y: float) -> float:
        for (y0, x0), (y1, x1) in zip(_POKEDEX_BANNER_VISIBLE, _POKEDEX_BANNER_VISIBLE[1:]):
            if y <= y1 + 0.5:
                return x0 + (x1 - x0) * max(0.0, y + 0.5 - (y0 + 0.5)) / (y1 - y0)
        return 320.0

    room = min(edge(y) - (x + 1) for y in range(60) for x in range(logo.width) if alpha.getpixel((x, y)) > 8)
    assert room >= 4
    # 줄인 만큼만 줄였다: 로고 오른쪽 끝이 판 오른쪽에서 20px 안쪽이다.
    assert alpha.getbbox()[2] >= 300


def test_pokedex_title_preserves_japanese_layout_and_original_pro(source):
    original = (source / "romfs/gui/jp/gui_title.z5").read_bytes()
    before = lzh8.decompress(original)
    after = lzh8.decompress(pokedex_logo.app_logo(original))
    assert len(before) == len(after)
    assert before[:0x2F0C] == after[:0x2F0C]
    stock, localized = (ctrtex.decode(raw[0x2F0C:], 512, 256, "RGBA8") for raw in (before, after))
    pro = (190, 197, 343, 256)
    assert stock.crop(pro).tobytes() == localized.crop(pro).tobytes()
    assert stock.crop((25, 0, 285, 64)).tobytes() != localized.crop((25, 0, 285, 64)).tobytes()
    assert (230, 0, 18, 255) in {
        localized.getpixel((x, y)) for x in range(67, 87) for y in range(12, 22)
    }
    # 볼 위아래에서 ㅍ의 은색 획이 이어져 각각의 테두리를 구분한다.
    assert min(localized.getpixel((76, 8))[:3]) >= 200
    assert min(localized.getpixel((76, 34))[:3]) >= 200
    assert localized.crop((0, 219, 187, 249)).getchannel("A").getbbox() is None
    rows = ((25, 0, 285, 64), (6, 66, 349, 144))
    row_bounds = []
    for image in (stock, localized):
        visible = []
        for box in rows:
            alpha = image.crop(box).getchannel("A").point(lambda value: 255 if value >= 128 else 0)
            _, top, _, bottom = alpha.getbbox()
            visible.append((box[1] + top, box[1] + bottom))
        row_bounds.append(visible)
    for (old_top, old_bottom), (new_top, new_bottom) in zip(*row_bounds, strict=True):
        assert abs((new_bottom - new_top) - (old_bottom - old_top)) <= 3
    for upper, lower in row_bounds:
        assert 5 <= lower[0] - upper[1] <= 8
    for box in rows:
        alpha = localized.crop(box).getchannel("A")
        left, top, right, bottom = alpha.getbbox()
        assert min(left, top, alpha.width - right, alpha.height - bottom) >= 2
    for box, samples in zip(rows, (
        ((18, (221, 226, 223, 255)), (25, (80, 78, 78, 255)), (43, (255, 255, 255, 255))),
        ((18, (255, 251, 234, 255)), (25, (125, 53, 0, 255)), (43, (38, 0, 0, 255)),
         (49, (215, 151, 3, 255)), (59, (255, 228, 81, 255))),
    ), strict=True):
        for image in (stock, localized):
            row = image.crop(box)
            for y, expected in samples:
                assert any(row.getpixel((x, y)) == expected for x in range(row.width))


@pytest.fixture(scope="module")
def built_manual(source):
    return build_manual(FontMetrics(korean_font()))


def test_pokedex_manual_preserves_source_images(source, built_manual):
    original = read_bcma((source / "content1/romfs/Manual.bcma").read_bytes())
    localized, report = built_manual
    pictures = read_bcma(localized)["KOR_ko_texture.arc"]
    expected = {key: picture for name, archive in original.items() if name == "Common_texture.arc" or name[0].isdigit()
                for key, picture in archive.items()}
    assert report["pages"] == 21
    assert len(expected) == 180
    assert pictures == expected


# 설명서에 남아도 되는 영문: 제품·기기 이름, 버튼·능력치 표기(TM·HM·HP·PP), 저작권 줄, 주소, 제품 번호
MANUAL_LATIN = {"HOME", "Pro", "AR", "SD", "PP", "HP", "TM", "HM", "L", "ON", "OFF", "BGM", "3D", "2D", "3DS", "1m", "Z", "A",
                "C", "x", "Nintendo", "DS", "Pokémon", "Creatures", "Inc", "GAME", "FREAK", "inc", "EU", "SUPPORT",
                "NINTENDO", "COM", "www", "nintendo", "com", "ippolicy", "CTR", "P", "AQ9A", "USZ"}


def test_pokedex_manual_is_korean_and_keeps_icons(source, built_manual):
    """2026-12-07(T67): 예전 설명서는 기계 번역이었고 글 사이의 버튼 그림이 엉뚱한 자리에 남았다."""
    import re

    from k3ee.manual import Page, page_numbers

    original = read_bcma((source / "content1/romfs/Manual.bcma").read_bytes())
    built = read_bcma(built_manual[0])
    for size in ("large", "small"):
        stock, files = dict(original[f"KOR_en_{size}.arc"]), dict(built[f"KOR_ko_{size}.arc"])
        assert page_numbers(files) == page_numbers(stock)
        for number in page_numbers(files):
            before, after = Page(stock, number, size), Page(files, number, size)
            texts = [pane.text for block in after.blocks for row in block.rows for pane in row.texts if pane.text.strip()]
            assert texts, (size, number)
            for text in texts:
                assert "{>}" not in text and "{|}" not in text, (size, number, text)
                words = set(re.findall(r"[A-Za-zé0-9]*[A-Za-zé][A-Za-zé0-9]*", text)) - MANUAL_LATIN
                assert not words, (size, number, text)
            # 원문에서 보이던 버튼 그림은 모두 보인다(글 줄을 비울 때 그림까지 숨기지 않았다)
            shown = lambda page: sum(p.visible for block in page.blocks for row in block.rows for p in row.pictures)
            assert shown(after) == shown(before), (size, number)


def test_pokedex_manual_text_is_not_machine_translation():
    import json

    pages = json.loads((Path(__file__).resolve().parents[1] / "modules/pokedex/manual/pages.json").read_text(
        encoding="utf-8"))
    text = json.dumps(pages, ensure_ascii=False)
    for phrase in ("당신", "귀하", "포켓몬스터 도감", "기기에서", "탭하", "스타일러스", "Pokédex 3D"):
        assert phrase not in text, phrase


# 2026-12-07(T67): 도감·기술 도감의 ｢이름｣ 정렬, 색인 탭, 이름 첫 글자 자판, 특성 고르기, 메인 메뉴 날짜가
# 영어 그대로(영어 이름 차례·A~Z·월/일/년)였다. 아래 시험은 그 한글화를 지킨다.

@pytest.fixture(scope="module")
def built(source) -> dict[str, bytes]:
    return pokedex.romfs_files(source / "romfs")


def _data(files: dict[str, bytes] | Path) -> tuple[bytes, bytes]:
    if isinstance(files, Path):
        return tuple(lzh8.decompress((files / f"data/en/{name}").read_bytes()) for name in ("data.flz", "stringpool.binz"))
    return tuple(lzh8.decompress(files[f"data/en/{name}"]) for name in ("data.flz", "stringpool.binz"))


def _ability_names(records: bytes, pool: bytes) -> list[str]:
    return [pokedex._pool_text(pool, struct.unpack_from("<I", records, pokedex.ABILITIES + index * 0x20)[0])
            for index in range(pokedex_black2.ABILITY_COUNT)]


def test_pokedex_sort_tables_follow_korean_names(source, built):
    """도감·기술 도감 목록의 ｢이름｣ 정렬(차례 표 +0x12 열)이 한국어 가나다순이다."""
    records, pool = _data(built)
    names = pokedex.species_names(records, pool)
    species = pokedex._order_columns(records, pokedex.SPECIES_ORDER, pokedex.SPECIES_RECORDS, pokedex.SPECIES_ORDER_ROW)
    by_name = species[0x12]
    assert sorted(by_name) == list(range(pokedex.SPECIES_RECORDS))
    assert [names[s] for s in by_name] == sorted(names)
    assert names[by_name[0]] == "가디"
    moves = pokedex._order_columns(records, pokedex.MOVE_ORDER, pokedex_black2.MOVE_COUNT, pokedex.MOVE_ORDER_ROW)
    move_names = pokedex._move_names(records, pool)
    assert [move_names[m] for m in moves[0x12]] == sorted(move_names)
    assert [move_names[m] for m in moves[0x12][:4]] == ["10만볼트", "HP회복", "V제너레이트", "가드셰어"]
    # +0x1C는 언어마다 같은 열이라(이름이 끼지 않는다) 그대로 둔다.
    stock_records, _ = _data(source / "romfs")
    stock = pokedex._order_columns(stock_records, pokedex.SPECIES_ORDER, pokedex.SPECIES_RECORDS, pokedex.SPECIES_ORDER_ROW)
    assert species[0x1C] == stock[0x1C] and species[0x12] != stock[0x12]


def test_pokedex_abilities_are_korean_order_and_keep_each_species(source, built):
    """특성 표를 한국어 이름순으로 다시 놓고 종 기록의 특성 번호도 따라 바꿨다(특성 고르기 목록·특성 거르기·종 화면)."""
    stock_records, stock_pool = _data(source / "romfs")
    records, pool = _data(built)
    korean = _ability_names(records, pool)
    assert korean == sorted(korean) and len(set(korean)) == len(korean)
    english = [struct.unpack_from("<I", stock_records, pokedex.ABILITIES + index * 0x20)[0]
               for index in range(pokedex_black2.ABILITY_COUNT)]
    translation = pokedex._read("data.json")
    to_korean = {index: translation[str(offset)] for index, offset in enumerate(english)}
    assert set(to_korean.values()) == set(korean)
    for s in range(pokedex.SPECIES_RECORDS):
        for rel, fmt in pokedex._ABILITY_FIELDS:
            at = pokedex.SPECIES_NAMES + s * pokedex.SPECIES_SIZE + rel
            before, after = (struct.unpack_from(fmt, data, at)[0] for data in (stock_records, records))
            assert (after == -1) if before == -1 else korean[after] == to_korean[before], (s, rel)
    names = pokedex.species_names(records, pool)

    def abilities(name: str) -> list[str]:
        at = pokedex.SPECIES_NAMES + names.index(name) * pokedex.SPECIES_SIZE
        values = [struct.unpack_from(fmt, records, at + rel)[0] for rel, fmt in pokedex._ABILITY_FIELDS]
        return [korean[value] for value in values if value != -1]

    assert abilities("이상해씨")[0] == "심록" and abilities("피카츄")[0] == "정전기"
    assert abilities("앗차키")[0] == "먹보"    # 에뮬레이터 화면에서 본 것


def test_pokedex_name_index_tabs_use_korean_consonants(built):
    """｢이름｣ 정렬의 색 띠·색인 탭: 묶음 끝 자리(차례 표 행 1)와 탭 글자(page_viewer.fsb)가 첫 자음 묶음이다."""
    records, pool = _data(built)
    names = pokedex.species_names(records, pool)
    by_name = pokedex._order_columns(records, pokedex.SPECIES_ORDER, pokedex.SPECIES_RECORDS,
                                     pokedex.SPECIES_ORDER_ROW)[0x12]
    ends = pokedex._name_sections(records)
    assert len(ends) == len(pokedex.TAB_LEADS) == 10 and ends[-1] == pokedex.SPECIES_RECORDS
    bounds = [*(pokedex.CONSONANTS.index(lead) for lead in pokedex.TAB_LEADS), len(pokedex.CONSONANTS)]
    for tab, (start, end) in enumerate(zip([0, *ends[:-1]], ends)):
        group = pokedex.CONSONANTS[bounds[tab]:bounds[tab + 1]]
        leads = [pokedex.lead_consonant(names[s]) for s in by_name[start:end]]
        assert leads[0] == pokedex.TAB_LEADS[tab] and set(leads) <= set(group), tab
    assert pokedex.lead_consonant("까치") == "ㄱ" and pokedex.lead_consonant("뚜벅쵸") == "ㄷ"
    viewer = built["scripts_en/page_viewer.fsb"]
    begin, end, _ = pokedex.fsb_strings(viewer)
    labels = b"".join(lead.encode() + b"\0" for lead in pokedex.TAB_LEADS)
    assert viewer.find(labels, begin, end) > 0 and viewer.find(b"ABC\0DEF\0", begin, end) == -1


def _code_changes_are_grid_or_pool_refs(stock: bytes, patched: bytes, keep: range) -> None:
    """코드 영역에서 바뀐 바이트는 keep(글자 묶음) 안이거나, 문자열 풀을 미는 명령(0x13)의 피연산자뿐이다."""
    begin, end, _ = pokedex.fsb_strings(stock)
    for at in range(begin, end):
        if stock[at] != patched[at] and at not in keep:
            word = at - (at - begin) % 4
            assert stock[word] == 0x13 and at != word, hex(at)


def test_pokedex_name_keyboard_has_fifty_korean_keys(source, built):
    """이름 첫 글자 자판(KBType ASCII, 도감·기술 도감 모두): 14자음 + 빈 칸 36 = 50칸(SetKB는 50칸만 받는다).
    빈 칸 표시는 이 자판을 넘기는 곳에서만 1바이트 ｢_｣로 바꾸고, 다른 자판은 순정 ○ 그대로다."""
    stock = (source / "romfs/scripts_en/page_kb.fsb").read_bytes()
    kb = built["scripts_en/page_kb.fsb"]
    begin, end, strings = pokedex.fsb_strings(kb)
    grid = (pokedex.CONSONANTS + pokedex._KEY_FILLER * (pokedex.KEYBOARD_KEYS - len(pokedex.CONSONANTS))).encode()
    at = kb.find(grid + b"\0", begin, end)
    assert at > 0 and len(grid.decode()) == pokedex.KEYBOARD_KEYS == 50
    old = pokedex.FSB_BLOCKS["page_kb"][0]
    assert stock[at:at + len(old)] == old and kb.find(old, begin, end) == -1
    _code_changes_are_grid_or_pool_refs(stock, kb, range(at, at + len(old)))

    def marker(data: bytes, block_at: int) -> bytes:
        block = data[block_at:data.index(b"\0", block_at) + 1]
        (user,) = pokedex._block_users(data, block)
        _, _, pool = pokedex.fsb_strings(data)
        assert data[user - 4] == 0x13
        return pool[int.from_bytes(data[user - 3:user], "little")]

    assert marker(kb, at) == pokedex._KEY_FILLER.encode()
    # 순정 자판 여섯 개는 모두 50칸이고 ○를 빈 칸 표시로 받는다. 한국어 자판 말고는 그대로다.
    for grid_at in (0x1EB0, 0x1F48, 0x1FE0, 0x2078, 0x2110, 0x2174):
        assert len(stock[grid_at:stock.index(b"\0", grid_at)].decode()) == 50
        assert marker(stock, grid_at) == pokedex._EMPTY_KEY.encode()
        if grid_at != at:
            assert marker(kb, grid_at) == pokedex._EMPTY_KEY.encode()


def test_pokedex_main_menu_date_is_year_month_day(source, built):
    """메인 메뉴 위 화면 날짜: 어느 지역 경우든 년·월·일 차례로 밀고 서식은 %d.%d.%d(에뮬레이터 화면 ｢2026.12.7｣)."""
    stock = (source / "romfs/scripts_en/page_topmenu.fsb").read_bytes()
    menu = built["scripts_en/page_topmenu.fsb"]

    def sites(data: bytes) -> list[tuple[bytes, bytes]]:
        begin, end, strings = pokedex.fsb_strings(data)
        found = []
        for at in range(begin, end - 15, 4):
            text = strings.get(int.from_bytes(data[at + 13:at + 16], "little")) if data[at + 12] == 0x13 else None
            if text in (b"%d/%d/%d", b"%d.%d.%d"):
                found.append((data[at:at + 12], text))
        return found

    before, after = sites(stock), sites(menu)
    assert len(before) == len(after) == pokedex.DATE_SITES
    assert len({pushes for pushes, _ in before}) == 3       # 순정: 년/월/일·월/일/년·일/월/년
    assert all(pushes == b"".join(pokedex._DATE_LOCALS) == before[0][0] and text == b"%d.%d.%d"
               for pushes, text in after)


def test_pokedex_consonant_glyphs_come_from_syllables(built):
    """색인 탭·자판·필터 칸의 ㄱ~ㅎ은 ｢그·느…흐｣ 글리프에서 ㅡ를 떼어 낸 자음이다(공유 글꼴 호환 자모는 작다).
    라틴 대문자 자리에 놓이므로 높이를 그 글꼴 ｢H｣의 잉크 행에 맞추고(탭에서 ｢ABC｣ 9화소보다 ㄱ 7·ㄷ 6화소로
    작았다), 세로획을 넓혀 ｢H｣의 세로획 굵기에 가깝게 한다(탭에서 흐려 보였다).
    비트맵 글꼴(font_eu)은 행을 되풀이해 늘린다: 이어진 같은 행을 하나로 줄이면 떼어 낸 자음(넓힌 것)과 같고,
    가로획 행은 되풀이하지 않는다. 공유 글꼴을 줄이는 글꼴(sub_eu)은 원본에서 다시 줄이므로 자리·폭만 본다."""
    def ink_rows(image) -> list[int]:
        return [y for y, row in enumerate(image) if max(row) > 2]

    def ink_cols(image, rows) -> list[int]:
        return sorted({x for y in rows for x, value in enumerate(image[y]) if value > 2})

    def binary(row, amount=0) -> tuple[bool, ...]:
        return tuple(any(row[x - k] > 2 for k in range(amount + 1) if x - k >= 0) for x in range(len(row)))

    def collapse(rows: list) -> list:
        return [row for index, row in enumerate(rows) if index == 0 or row != rows[index - 1]]

    for name in ("font/font_eu.bcfna", "font/sub_eu.bcfna"):
        font = built[name]
        capital = bcfna.glyph(font, ord("H"))[0]
        cap = ink_rows(capital)
        stem = bcfna._cap_stem(capital)
        vowel = ink_rows(bcfna.glyph(font, ord("으"))[0])
        vowel_top = next(y for y in reversed(vowel) if y - 1 not in vowel)
        jamos = []
        for lead in pokedex.CONSONANTS:
            syllable = 0xAC00 + (pokedex._LEADS.index(lead) * 21 + 18) * 28
            source, (_, _, advance) = bcfna.glyph(font, syllable)
            jamo, (_, _, jamo_advance) = bcfna.glyph(font, ord(lead))
            rows = ink_rows(jamo)
            # 원본에서 다시 줄인 글리프는 가장자리 행이 옅어(ㅂ의 오른쪽 세로획 끝) 1행 안쪽에서 잉크로 셀 수 있다.
            slack = 0 if name == "font/font_eu.bcfna" else 1
            assert 0 <= rows[0] - cap[0] <= slack and 0 <= cap[-1] - rows[-1] <= slack, (name, lead)
            assert jamo_advance == advance, (name, lead)
            upper = [y for y in ink_rows(source) if y < vowel_top]
            upper_cols, cols = ink_cols(source, upper), ink_cols(jamo, rows)
            assert abs(cols[0] - upper_cols[0]) <= 1 and 0 <= cols[-1] - upper_cols[-1] <= 2, (name, lead)
            if name == "font/font_eu.bcfna":
                stretched = [binary(jamo[y]) for y in range(rows[0], rows[-1] + 1)]
                matches = [amount for amount in (0, 1)
                           if collapse([binary(source[y], amount) for y in range(upper[0], upper[-1] + 1)]) == collapse(stretched)]
                assert matches, (name, lead)
                bar = [y for y in range(upper[0], upper[-1] + 1)
                       if any(run > stem for run in bcfna._runs([15 * v for v in binary(source[y], matches[0])]))]
                assert sum(any(run > stem for run in bcfna._runs([15 * v for v in row])) for row in stretched) == len(bar)
            jamos.append(jamo)
        assert abs(bcfna._stem_width(jamos) - bcfna._stem_width([capital])) <= 0.75, name


def test_bcfna_cap_height_repeats_only_stem_and_gap_rows():
    """행 되풀이: 가로획 행(덩어리가 세로획 단면보다 긴 행)은 그대로, 세로획·빈 행 토막은 같은 배율로 늘린다."""
    art = ["...####....",       # ㅇ 윗획(가로획)
           "..##..##...",
           ".##....##..",
           ".##....##..",
           "..##..##...",
           "...####....",       # 아랫획(가로획)
           "...........",
           "..........."]
    image = [[(15, 15 if ch == "#" else 0) for ch in line] for line in ["..........."] * 2 + art]
    tall = bcfna._cap_height(image, 1, 9, 3)
    lines = ["".join("#" if alpha else "." for _, alpha in row) for row in tall]
    assert lines[1:10] == ["...####....", "..##..##...", "..##..##...", ".##....##..", ".##....##..", ".##....##..",
                           "..##..##...", "..##..##...", "...####...."]
    assert not any("#" in line for line in lines[:1] + lines[10:])


def test_pokedex_keyboard_hides_unused_key_frames(source, built):
    """이름 첫 글자 자판의 키 틀(26개, 10·10·6줄)은 스크립트가 아니라 GUI 묶음(gui01~06.z5, 창 모양 6가지)의
    page_kb 모형 정점이다. 14자음 뒤 12개 틀은 네 정점을 한 점에 모아 보이지 않게 한다(크기·다른 모형은 그대로).
    빈 칸은 눌러도 아무 일이 없다(에뮬레이터 확인, 2026-12-07)."""
    for skin in pokedex.GUI_SKINS:
        stock = lzh8.decompress((source / "romfs" / skin).read_bytes())
        patched = lzh8.decompress(built[skin])
        assert len(patched) == len(stock), skin
        models = pokedex.c5_models(stock)
        assert pokedex.c5_models(patched) == models
        at, size = models[pokedex.KEYBOARD_MODEL]
        assert stock[:at] == patched[:at] and stock[at + size:] == patched[at + size:], skin
        frames = pokedex._key_frames(stock[at:at + size])
        assert len(frames) == sum(pokedex._KEY_ROWS) == 26
        model = patched[at:at + size]
        for index, frame in enumerate(frames):
            corners = {struct.unpack_from("<2f", model, frame + 20 * k) for k in range(4)}
            assert (len(corners) == 1) == (index >= len(pokedex.CONSONANTS)), (skin, index)
        assert len(built[skin]) < 1.1 * len((source / "romfs" / skin).read_bytes()), skin


def test_pokedex_code_patch_maps_hangul_to_folded_lead():
    """modules/pokedex/patch/code.s의 HangulLead 표: 음절 → 첫 자음(겹자음은 홑자음), 파이썬 규칙(lead_consonant)과 같다."""
    from k3ee.build import assemble, module_meta

    module = Path(__file__).resolve().parents[1] / "modules/pokedex"
    meta = module_meta(module)
    try:
        code = find_extracted(meta["title_id"], meta["version"]) / "exefs/code.bin"
    except BuildError:
        pytest.skip("포켓몬 전국도감 Pro v1040 원본 없음")
    original = code.read_bytes()
    patched = assemble(code, module / meta["code_patch"])
    table_at = 0x18050C - 0x100000
    table = patched[table_at:table_at + 19]
    for syllable in range(0xAC00, 0xD7A4):
        assert chr(0x3100 + table[(syllable - 0xAC00) // 588]) == pokedex.lead_consonant(chr(syllable))
    changed = [at + 0x100000 for at in range(len(original)) if original[at] != patched[at]]
    # 고친 자리: 종 첫 글자 함수 끝(0x1804D4~0x18051F, 다음 함수 0x180520 앞), 종·기술 이름 비교의 정규화 두 곳, 기술 첫 글자 함수 끝.
    regions = (range(0x1804D4, 0x180520), range(0x180830, 0x180838), range(0x184A64, 0x184A78), range(0x1847A4, 0x1847A8))
    assert changed and all(any(at in region for region in regions) for at in changed)
