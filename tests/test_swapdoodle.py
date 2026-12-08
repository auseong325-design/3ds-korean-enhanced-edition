"""일러스트 교환 일기(modules/swapdoodle): 언어 경로, 문구, 필적·묶음 형식, 안내 편지, 상점 자료.

1. 코드 패치 없이 되는 근거: 일본판은 언어 7(한국어)을 English 갈래로 보내 `rom:/lang/JP_English/`를 찾고,
   안내 편지는 언어 코드 표의 7번째 "ko"로 `rom:/tutorial/JPN/ko/`를 찾는다. 그 표와 갈래를 코드에서 직접 읽어 확인한다.
2. 문구(message.json): 태그·끼워 넣기 표시·버튼 글리프가 원문과 같고, 한국 공유 글꼴에 있는 글자만 쓴다.
3. BPK1·SHEET1: 원본을 읽었다 다시 쓰면 원본과 같은 바이트.
4. 안내 편지: 22통이 모두 한국어 필적으로 바뀌고, 건드리지 않기로 한 획(그림)은 그대로이고, 쪽이 넘치지 않는다.
5. 상점·배포 자료: 표의 문구 검사, 만든 묶음에 일본어가 남지 않는다.
원본(workspace/extracted)이 없으면 건너뛴다.
"""
from __future__ import annotations

import io
import json
import re
import struct
from pathlib import Path

import pytest

from k3ee.paths import EXTRACTED
from k3ee.titles import find, lookup

ROOT = Path(__file__).resolve().parents[1]
_APP = lookup("Swapdoodle (イラスト交換日記)", "jpn", "eshop-app")
_DLC = lookup("Swapdoodle (イラスト交換日記)", "jpn", "dlc")
TITLE = EXTRACTED / "jpn" / f"{_APP}_v{find(_APP)['input_version']}"
ROMFS = TITLE / "romfs"
MODULE = ROOT / "modules" / "swapdoodle"
KOR_FONT = EXTRACTED / "common" / "0004009B00014202_v1024" / "romfs" / "cbf_ko-Hang-KR.bcfnt.lz"
STD_FONT = EXTRACTED / "common" / "0004009B00014002_v0" / "romfs" / "cbf_std.bcfnt.lz"

pytestmark = pytest.mark.skipif(not (TITLE / "exefs" / "code.bin").exists(), reason="일러스트 교환 일기 원본을 풀어 두지 않음")

BASE = 0x100000
TAG = re.compile(r"<[^>]*>")
FORMAT = re.compile(r"%-?\d*(?:ls|lc|d|s|u)")
JAPANESE = re.compile(r"[ぁ-ヺー-ヿ一-鿿]")       # 가운뎃점(・)은 한국어 문구에도 쓴다


def _code() -> bytes:
    return (TITLE / "exefs" / "code.bin").read_bytes()


def _word(code: bytes, address: int) -> int:
    return struct.unpack_from("<I", code, address - BASE)[0]


def _pc_string(code: bytes, address: int) -> str:
    """`add rX, pc, #imm`이 가리키는 UTF-16 문자열."""
    word = _word(code, address)
    assert word & 0x0FFF0000 == 0x028F0000, hex(word)
    rotate, imm = (word >> 8) & 0xF, word & 0xFF
    value = (imm >> (2 * rotate) | imm << (32 - 2 * rotate)) & 0xFFFFFFFF if rotate else imm
    at = address + 8 + value - BASE
    return code[at:at + 0x40].decode("utf-16-le").split("\0")[0]


# ---------------------------------------------------------------- 1. 언어 경로

LANGUAGE_SWITCH, LANGUAGE_TABLE, REGION_PREFIX = 0x104788, 0x104790, 0x104778
LANGUAGE_CODES = 0x3DB894


def test_code_is_the_analysed_build():
    import hashlib

    meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(_code()).hexdigest() == meta["code_sha256"]
    assert "patch" not in meta and not (MODULE / "patch").exists()      # 코드 패치가 없는 모듈


def test_korean_goes_to_the_english_folder():
    code = _code()
    assert _word(code, LANGUAGE_SWITCH) == 0x379FF100                   # ldrlo pc, [pc, r0, lsl #2]
    targets = [_word(code, LANGUAGE_TABLE + 4 * i) for i in range(10)]
    names = [_pc_string(code, t) for t in targets]
    assert names[0] == "Japanese" and names[1] == "English"
    assert names[7] == "English" and targets[7] == targets[1]           # 한국어(7)는 English 갈래
    assert _pc_string(code, REGION_PREFIX) == "JP"                      # → rom:/lang/JP_English
    assert not (ROMFS / "lang" / "JP_English").exists()                 # 원본에 없는 자리


def test_tutorial_language_code_is_ko():
    code = _code()
    codes = []
    for i in range(12):
        at = _word(code, LANGUAGE_CODES + 4 * i) - BASE
        codes.append(code[at:at + 4].split(b"\0")[0].decode())
    assert codes[0] == "ja" and codes[7] == "ko"
    assert not (ROMFS / "tutorial" / "JPN" / "ko").exists()


# ---------------------------------------------------------------- 2. 문구

@pytest.fixture(scope="module")
def fonts():
    from k3ee.bcfnt import parse
    from k3ee.lz import decompress
    from k3ee.manual import FontMetrics

    return (FontMetrics(parse(decompress(KOR_FONT.read_bytes()))), FontMetrics(parse(decompress(STD_FONT.read_bytes()))))


@pytest.fixture(scope="module")
def messages():
    from k3ee.msbt import read_msbt

    japanese = read_msbt((ROMFS / "lang" / "JP_Japanese" / "message.msbt").read_bytes())
    korean = {k: v for k, v in json.loads((MODULE / "strings" / "message.json").read_text(encoding="utf-8")).items()
              if not k.startswith("_")}
    return japanese, korean


def test_messages_cover_the_original(messages):
    japanese, korean = messages
    assert not [k for k in korean if k not in japanese]
    untouched = [k for k, v in japanese.items() if v.strip() and k not in korean]
    assert len(untouched) <= 8, untouched                               # 날짜 틀·버전처럼 글이 없는 것만 남긴다
    assert not [k for k in untouched if JAPANESE.search(TAG.sub("", japanese[k]))]


def test_messages_keep_tags_and_placeholders(messages):
    japanese, korean = messages
    for label, text in korean.items():
        source = japanese[label]
        assert sorted(TAG.findall(text)) == sorted(TAG.findall(source)), label
        assert sorted(FORMAT.findall(text)) == sorted(FORMAT.findall(source)), label
        private = lambda s: sorted(c for c in s if 0xE000 <= ord(c) <= 0xF8FF)      # 버튼 그림 글자
        assert private(text) == private(source), label
        assert not JAPANESE.search(TAG.sub("", text)), label


def test_messages_use_glyphs_of_the_korean_font(messages, fonts):
    korean_font, _ = fonts
    for label, text in messages[1].items():
        assert not korean_font.missing(TAG.sub("", text)), label


# ---------------------------------------------------------------- 3. 형식 왕복

def _bundles():
    for path in sorted(ROMFS.rglob("*")):
        if path.is_file() and path.suffix in ("", ".bin", ".itm", ".tri", ".sta", ".tut"):
            yield path


def test_bpk_rebuild_is_identical():
    from k3ee import bpk
    from k3ee.lz import decompress

    count = 0
    for path in _bundles():
        raw = path.read_bytes()
        try:
            blocks, head = bpk.read_bpk(raw)
        except ValueError:
            continue
        plain = raw if raw[:4] == bpk.MAGIC else decompress(raw)
        assert bpk.build_bpk(blocks, head, pack=False) == plain, path.name
        assert bpk.read_bpk(bpk.build_bpk(blocks, head))[0] == blocks, path.name         # 압축해도 다시 읽힌다
        count += 1
    assert count >= 55


def test_checksum_is_the_apps_crc():
    from k3ee.bpk import checksum

    assert checksum(b"") == 0x04C11DB7
    raw = (ROMFS / "tutorial" / "JPN" / "ja" / "RT001.tut").read_bytes()
    from k3ee.lz import decompress

    data = decompress(raw)
    offset, size, crc = struct.unpack_from("<3I", data, 0x40)
    assert checksum(data[offset:offset + size]) == crc


def test_sheet_rewrite_is_identical():
    from k3ee.bpk import read_bpk
    from k3ee.doodle import read_sheet, write_sheet

    sheets = 0
    for path in sorted((ROMFS / "tutorial" / "JPN" / "ja").glob("*.tut")) + sorted((ROMFS / "merchandise").rglob("*.tri")):
        for block in read_bpk(path.read_bytes())[0]:
            if block.name == "SHEET1":
                assert write_sheet(read_sheet(block.data)) == block.data, path.name
                sheets += 1
    assert sheets >= 84


# ---------------------------------------------------------------- 4. 안내 편지

@pytest.fixture(scope="module")
def letters():
    from k3ee.badge_pics import font
    from k3ee.swapdoodle import tutorial_files

    try:
        font(12)
    except FileNotFoundError:
        pytest.skip("Noto Sans KR 글꼴이 없음(사진의 글자를 다시 그릴 때 쓴다)")
    warnings = []
    return tutorial_files(ROMFS, warnings.append), warnings


def _pages() -> dict[str, dict]:
    out = {}
    for path in sorted((MODULE / "tutorial").glob("RT*.json")):
        out[path.stem] = {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    return out


def test_every_letter_has_korean_pages(letters):
    files, warnings = letters
    originals = sorted((ROMFS / "tutorial" / "JPN" / "ja").glob("RT*.tut"))
    assert len(originals) == 22 and sorted(_pages()) == [p.stem for p in originals]
    assert sorted(files) == [f"tutorial/JPN/ko/{p.name}" for p in originals]
    assert not warnings, warnings
    for path in originals:
        assert files[f"tutorial/JPN/ko/{path.name}"] != path.read_bytes()


def test_handwriting_has_every_glyph_used():
    from k3ee.handwriting import glyph

    for name, pages in _pages().items():
        for specs in pages.values():
            for spec in specs:
                for ch in spec.get("t", ""):
                    if not ch.isspace():
                        assert glyph(ch), (name, ch)


def test_outline_words_follow_the_original():
    """원본이 속 빈 테두리 글자인 강조어만 버블 글자로 쓴다. RT020 첫 쪽 ｢일기｣는 기운 종이에 맞춰 기울이고,
    RT040 ｢フレンド｣(검은 테두리)는 ｢친구｣로, RT121 ｢ヒミツページ｣(가는 빨간 글씨)는 테두리 글자가 아니다."""
    pages = _pages()
    outlined = [(name, page, spec["t"]) for name, p in pages.items() for page, specs in p.items() for spec in specs
                if spec.get("outline")]
    assert len(outlined) == 56
    assert all("box" in spec for p in pages.values() for specs in p.values() for spec in specs if spec.get("outline"))
    rt020 = next(s for s in pages["RT020"]["1"] if s["t"] == "일기")
    assert rt020.get("outline") and rt020["angle"] == "auto"            # 기울기는 원본 ｢日記｣가 놓인 방향에서 읽는다(k3ee.swapdoodle.writing_angle)
    assert ("RT040", "1", "친구") in outlined and ("RT040", "1", "단짝") in outlined
    assert not any(name == "RT121" for name, _, _ in outlined)


def test_bubble_words_fit_their_boxes():
    """버블 글자는 정의한 칸 안에 들어가고(윤곽 펜 굵기만큼 여유), 너무 작지 않다."""
    from k3ee.lettering import bubble_text
    from k3ee.swapdoodle import BUBBLE_MIN_HEIGHT, layout_bubble

    for name, p in _pages().items():
        for page, specs in p.items():
            for number, spec in enumerate(specs):
                if not spec.get("outline") or spec.get("angle"):
                    continue
                lines = spec["t"].split("\n")
                h, cell, starts = layout_bubble(lines, tuple(spec["box"]), spec.get("h"))
                assert h >= BUBBLE_MIN_HEIGHT, (name, page, spec["t"], h)
                points = [pt for loop in bubble_text(lines, starts, h, cell, seed=number) for pt in loop]
                x0, y0, x1, y1 = spec["box"]
                margin = 3
                assert min(x for x, _ in points) >= x0 - margin and max(x for x, _ in points) <= x1 + margin, (name, page, spec["t"])
                assert min(y for _, y in points) >= y0 - margin and max(y for _, y in points) <= y1 + margin, (name, page, spec["t"])


def test_swapnote_style_handwriting():
    """손글씨는 정발 어느새 교환 일기 필체를 따른다: 받침이 줄 아래로 내려오고, 버블 글자에서는 ㅐ·ㅔ 글자 칸이 넓고
    속이 좁은 자음(ㅊ·ㅌ·ㅍ·ㅃ)을 벌린 꼴을 쓴다. 배너가 쓰는 처음 꼴(plain)은 그대로다."""
    from k3ee.handwriting import BUBBLE_CONSONANT, DESCENT, SN_CONSONANT, glyph, has_final, text_width

    shape, width = glyph("일")
    assert 1.05 < max(y for stroke in shape for _, y in stroke) <= DESCENT
    assert max(y for stroke in glyph("이")[0] for _, y in stroke) <= 1.0
    assert has_final("일기") and not has_final("버스")
    assert glyph("레", "bubble")[1] > 1.0 and glyph("레")[1] == 1.0 and glyph("레", "plain")[1] == 1.0
    for ch in "ㅊㅌㅍㅃ":
        assert BUBBLE_CONSONANT[ch] != SN_CONSONANT[ch]
    assert glyph("교", "plain")[0] != glyph("교")[0]
    assert text_width("일기 친구") > text_width("일기 친구", "plain")


def test_letters_keep_drawings_and_fit_the_page(letters):
    from k3ee.bpk import read_bpk
    from k3ee.doodle import CAPACITY, read_sheet
    from k3ee.swapdoodle import _ranges

    files, _ = letters
    pages = _pages()
    for path in sorted((ROMFS / "tutorial" / "JPN" / "ja").glob("RT*.tut")):
        before = [b for b in read_bpk(path.read_bytes())[0]]
        after = [b for b in read_bpk(files[f"tutorial/JPN/ko/{path.name}"])[0]]
        assert [b.name for b in before] == [b.name for b in after], path.name
        number = 0
        for old, new in zip(before, after):
            if old.name != "SHEET1":
                if old.name not in ("THUMB2", "COLSLT1", "GAMICN1", "PHOTO1"):
                    assert old.data == new.data, (path.name, old.name)
                continue
            number += 1
            specs = pages[path.stem].get(str(number), [])
            source, result = read_sheet(old.data), read_sheet(new.data)
            dropped = {i for spec in specs for a, b in _ranges(spec) for i in range(a, b + 1)}
            kept = [s.points for i, s in enumerate(source.strokes) if i not in dropped]
            written = [s.points for s in result.strokes]
            position = 0
            for points in kept:                                         # 남긴 획은 순서도 그대로
                position = written.index(points, position) + 1
            count = struct.unpack_from("<I", new.data, 4)[0]
            assert count <= CAPACITY, (path.name, number, count)
            for stroke in result.strokes:
                for x, y in stroke.points:
                    assert 0 <= x <= 255 and 0 <= y <= 255, (path.name, number)
            if not specs:
                assert old.data == new.data, (path.name, number)


def test_letter_thumbnails_and_names(letters):
    from PIL import Image

    from k3ee.bpk import read_bpk
    from k3ee.doodle import read_colors
    from k3ee.swapdoodle import GAME_NAME_SLOT, KOREAN_SLOT

    files, _ = letters
    games = 0
    for name, raw in files.items():
        for block in read_bpk(raw)[0]:
            if block.name == "THUMB2":
                image = Image.open(io.BytesIO(block.data))
                assert image.format == "JPEG" and image.size == (64, 64), name
            elif block.name == "COLSLT1":
                for color in read_colors(block.data):
                    assert not JAPANESE.search(color.name), (name, color.name)
            elif block.name == "GAMICN1":
                for inner in read_bpk(block.data)[0]:
                    if inner.name == "GICNAM1":
                        at = KOREAN_SLOT * GAME_NAME_SLOT
                        korean = inner.data[at:at + GAME_NAME_SLOT].decode("utf-16-le").split("\0")[0]
                        assert korean in ("일러스트 교환 일기", "배지 뽑기 센터"), (name, korean)
                        assert len(inner.data) == 12 * GAME_NAME_SLOT
                        games += 1
    assert games == 2


def test_letter_photos_change_only_the_labels(letters):
    """붙은 화면 사진: 정의한 글자 자리만 바뀌고, 크기·형식은 그대로이며, 원본 사진이 쓰던 크기 안에 든다."""
    from PIL import Image, ImageChops, ImageDraw, ImageStat

    from k3ee.bpk import read_bpk
    from k3ee.swapdoodle_pics import MAX_BYTES, photo_specs

    files, _ = letters
    specs = photo_specs()
    changed = 0
    for path in sorted((ROMFS / "tutorial" / "JPN" / "ja").glob("RT*.tut")):
        before = [b.data for b in read_bpk(path.read_bytes())[0] if b.name == "PHOTO1"]
        after = [b.data for b in read_bpk(files[f"tutorial/JPN/ko/{path.name}"])[0] if b.name == "PHOTO1"]
        assert len(before) == len(after) <= 1
        if path.stem not in specs:
            assert before == after, path.name
            continue
        assert before and before != after, path.name
        old, new = Image.open(io.BytesIO(before[0])).convert("RGB"), Image.open(io.BytesIO(after[0]))
        assert new.format == "JPEG" and new.size == old.size and len(after[0]) <= MAX_BYTES, path.name
        new = new.convert("RGB")
        outside = Image.new("L", old.size, 255)
        for op in specs[path.stem]:
            x0, y0, x1, y1 = op["box"]
            ImageDraw.Draw(outside).rectangle((x0 - 3, y0 - 3, x1 + 2, y1 + 2), fill=0)
            inside = (max(0, x0), max(0, y0), x1, y1)
            assert max(ImageStat.Stat(ImageChops.difference(old.crop(inside), new.crop(inside))).mean) > 2, (path.name, op["t"])
        difference = ImageChops.difference(old, new).convert("L")
        assert ImageStat.Stat(difference, outside).mean[0] < 2.0, path.name         # 글자 자리 밖은 다시 압축한 차이뿐
        changed += 1
    assert changed == len(specs) == 11


def test_photo_text_must_fit_its_box():
    from k3ee.badge_pics import font
    from k3ee.swapdoodle_pics import korean_photo

    try:
        font(12)
    except FileNotFoundError:
        pytest.skip("Noto Sans KR 글꼴이 없음")
    from k3ee.bpk import read_bpk

    raw = (ROMFS / "tutorial" / "JPN" / "ja" / "RT020.tut").read_bytes()
    photo = next(b.data for b in read_bpk(raw)[0] if b.name == "PHOTO1")
    with pytest.raises(ValueError):
        korean_photo(photo, [{"box": [92, 12, 120, 32], "t": "아주 긴 이름표 글자", "px": 14}])


def test_rewrite_sheet_rejects_bad_ranges():
    from k3ee.bpk import read_bpk
    from k3ee.doodle import read_sheet
    from k3ee.swapdoodle import rewrite_sheet

    raw = (ROMFS / "tutorial" / "JPN" / "ja" / "RT001.tut").read_bytes()
    sheet = read_sheet(next(b.data for b in read_bpk(raw)[0] if b.name == "SHEET1"))
    with pytest.raises(ValueError):
        rewrite_sheet(sheet, [{"s": [0, 3], "t": "가"}, {"s": [3, 5], "t": "나"}])
    with pytest.raises(ValueError):
        rewrite_sheet(sheet, [{"s": [0, len(sheet.strokes)], "t": "가"}])
    with pytest.raises(KeyError):
        rewrite_sheet(sheet, [{"s": [0, 3], "t": "日"}])                # 손글씨에 없는 글자


# ---------------------------------------------------------------- 5. 상점·배포 자료

SIZE = re.compile(r"<0\.2:([0-9A-F]{2})00>")


def _width(font, text: str) -> float:
    best, scale = 0.0, 1.0
    for line in text.split("\n"):
        width, position = 0.0, 0
        for tag in TAG.finditer(line):
            width += font.width(line[position:tag.start()], 1.0) * scale
            size = SIZE.fullmatch(tag.group())
            if size:
                scale = int(size.group(1), 16) / 100
            position = tag.end()
        width += font.width(line[position:], 1.0) * scale
        best = max(best, width)
    return best


def test_store_text_is_sound(fonts):
    from k3ee.swapdoodle import _RUBY, store_text

    korean_font, standard_font = fonts
    table = store_text()
    assert len(table) >= 200
    widest = max(_width(standard_font, source) for source in table)       # 원문이 쓰는 가장 넓은 줄
    private = lambda s: sorted(c for c in s if 0xE000 <= ord(c) <= 0xF8FF)      # 그림 글자(하트·땀 등)
    for source, text in table.items():
        assert sorted(TAG.findall(text)) == sorted(t for t in TAG.findall(source) if not _RUBY.fullmatch(t)), text
        assert private(text) == private(source), text
        assert not JAPANESE.search(TAG.sub("", text)), text
        assert not korean_font.missing(TAG.sub("", text)), text
        assert text.count("\n") <= source.count("\n"), text
        assert _width(korean_font, text) <= widest, text
        assert len(text.encode("utf-16-le")) <= 0x3E or "\n" in text or source not in _color_names()


def _bundle_labels(raw: bytes):
    from k3ee.bpk import MAGIC, read_bpk
    from k3ee.msbt import read_msbt

    for block in read_bpk(raw)[0]:
        if block.data[:8] == b"MsgStdBn" and block.name == "ja":
            yield from read_msbt(block.data).items()
        elif block.data[:4] == MAGIC:
            yield from _bundle_labels(block.data)


def test_store_text_fits_its_box(fonts):
    """상점 상품·체험 레슨 문구를 레이블 범주의 칸(DLC와 같은 레이아웃, DLC_CAPS)에 견준다."""
    from k3ee.swapdoodle import _RUBY, BUNDLES, store_text

    korean_font, _ = fonts
    table = store_text()
    checked = 0
    for pattern in BUNDLES:
        for path in sorted(ROMFS.glob(pattern)):
            for label, source in _bundle_labels(path.read_bytes()):
                category = _dlc_category(label)
                text = table.get(_RUBY.sub("", source))
                if text is None or category not in DLC_CAPS:
                    continue
                width, lines = DLC_CAPS[category]
                assert _width(korean_font, text) <= width + 0.05, (path.name, label, text)
                assert text.count("\n") + 1 <= lines, (path.name, label)
                checked += 1
    assert checked > 150


# 본편 문구의 글 칸(layout/*.arc BFLYT txt1의 폭 ÷ 글꼴 크기, 디자이너가 적어 둔 ｢全角18文字6行｣ 등과 같다)
DIALOG_WIDTH = 17.6     # 아래 화면 대화·설명: Dlg3Btn_D·D_WaitDialog 등(全角18文字). 글 칸이 더 넓은 D_Dialog1Btn(21.2)·2Btn(20.0)도
                        # 대화 창 테두리 안쪽은 약 17.8칸이다(Azahar 실측, 2026-11-29)
UPPER_WIDTH = 22.2                      # 위 화면: Dlg_U·DlgInfo_U
DIALOG_BUTTON_WIDTHS = (8.6, 11.2, 12.7)   # DlgBtnNo·DlgReturnBtn / DlgBtnWide* / FavoriteCheckBtn
BUTTON_BOXES = {"1000Sendbtn": (5.6, 1), "0400RedoPanel": (4.0, 2), "0400UndoPanel": (4.0, 2)}   # SendBtn, UndoRedoArrow


def test_messages_fit_layout_boxes(messages, fonts):
    """아래 화면 대화·설명은 17.6(원문이 더 넓으면 원문 폭)을, 위 화면은 22.2를 넘지 않는다.
    줄 수는 원문(일본판, 있으면 미국판 영어) 가운데 많은 쪽까지."""
    from k3ee.msbt import read_msbt

    japanese, korean = messages
    korean_font, standard_font = fonts
    us_path = EXTRACTED / "usa" / "00040000001A2D00_v4160" / "romfs" / "lang" / "US_English" / "message.msbt"
    us = read_msbt(us_path.read_bytes()) if us_path.exists() else {}
    width = lambda font, text: _width(font, FORMAT.sub("XX", text))
    checked = 0
    for label, text in korean.items():
        lines = max(japanese[label].count("\n"), us.get(label, "").count("\n")) + 1
        if label in BUTTON_BOXES:
            box, lines = BUTTON_BOXES[label]
        elif "Dlog" in label and "btn" in label.lower():         # 대화 단추: DlgBtnNo 8.6 / DlgBtnWide 11.2 / 12.7, 2줄까지
            source = width(standard_font, japanese[label])
            box, lines = next(w for w in DIALOG_BUTTON_WIDTHS + (99.0,) if w >= source - 0.05), 2
        elif label.endswith("_U"):
            box = UPPER_WIDTH
        elif "Dlog" in label or label.endswith("_D") or label.startswith(("1510Set", "0000SpotPass")):
            box = max(DIALOG_WIDTH, width(standard_font, japanese[label]))
        else:
            continue
        assert width(korean_font, text) <= box + 0.05, (label, text)
        assert text.count("\n") + 1 <= lines, label
        checked += 1
    assert checked > 300


def _color_names() -> set[str]:
    from k3ee.swapdoodle import color_names

    return set(color_names())


def _texts(raw: bytes):
    from k3ee.bpk import MAGIC, read_bpk
    from k3ee.doodle import read_colors
    from k3ee.msbt import read_msbt

    blocks = read_bpk(raw)[0]
    names = [b.name for b in blocks]
    for block in blocks:
        if block.data[:8] == b"MsgStdBn":
            assert "ko" in names, names                                 # 한국 본체는 `ko` 칸만 읽는다
            if block.name == "ko":
                yield from read_msbt(block.data).values()
        elif block.data[:4] == MAGIC:
            yield from _texts(block.data)
        elif block.name == "COLSLT1":
            yield from (color.name for color in read_colors(block.data))


def test_store_files_are_korean():
    from k3ee.swapdoodle import store_files

    warnings = []
    files = store_files(ROMFS, warnings.append)
    assert not warnings, warnings
    assert len(files) == 34                                             # 상품 17 + 체험 레슨 15 + 목록 + 배포 설정
    assert "default/JPN/dstsetting" in files and "merchandise/JPN/dstdatList.bin" in files
    seen = 0
    for name, raw in files.items():
        assert raw != (ROMFS / name).read_bytes()
        for text in _texts(raw):
            assert not JAPANESE.search(TAG.sub("", text)), (name, text)
            seen += 1
    assert seen > 300


def test_message_bundles_get_a_korean_slot():
    """문구 묶음: `ja` 칸은 그대로, `ko` 칸이 덧붙고, 레이블은 `ja`와 같으며 그릇 크기 안에 든다."""
    from k3ee.bpk import MAGIC, read_bpk
    from k3ee.msbt import read_msbt
    from k3ee.swapdoodle import korean_bundle, slot_capacity, store_text

    raw = (ROMFS / "merchandise" / "JPN" / "PAK0000" / "PAK0000.itm").read_bytes()
    before = {b.name: b.data for b in read_bpk(raw)[0]}
    after = {b.name: b.data for b in read_bpk(korean_bundle(raw, store_text()))[0]}
    assert list(before) == list(after)
    changed = [name for name in before if before[name] != after[name]]
    assert changed == ["MESG1"]
    old = {b.name: b.data for b in read_bpk(before["MESG1"])[0]}
    new = {b.name: b.data for b in read_bpk(after["MESG1"])[0]}
    assert list(old) == ["ja"] and list(new) == ["ja", "ko"] and new["ja"] == old["ja"]
    assert set(read_msbt(new["ko"])) == set(read_msbt(old["ja"]))
    assert len(new["ko"]) <= slot_capacity(len(old["ja"]))
    assert before["MESG1"][:4] == MAGIC


def test_store_bundle_without_changes_is_untouched():
    from k3ee.swapdoodle import korean_bundle

    raw = (ROMFS / "stationery" / "default").glob("*.sta").__next__().read_bytes()
    assert korean_bundle(raw, {}) is raw


def test_module_builds_without_code_patch(tmp_path):
    from k3ee.build import build_module
    from k3ee.msbt import read_msbt

    build_module(MODULE, tmp_path)
    out = tmp_path / "luma" / "titles" / "00040000001A2C00"
    assert not (out / "code.ips").exists()
    korean = read_msbt((out / "romfs" / "lang" / "JP_English" / "message.msbt").read_bytes())
    assert korean["0020Dlog_FraudAccessDescription_D"].startswith("저장 데이터")
    assert len(list((out / "romfs" / "tutorial" / "JPN" / "ko").glob("RT*.tut"))) == 22
    assert (out / "romfs" / "merchandise" / "JPN" / "PAK0000" / "PAK0000.itm").exists()
    assert not (out / "romfs" / "lang" / "JP_Japanese").exists()         # 원본 자리는 건드리지 않는다


def test_cia_builder_fills_only_the_korean_name():
    import importlib.util

    spec = importlib.util.spec_from_file_location("build_swapdoodle_cia", ROOT / "scripts" / "build_swapdoodle_cia.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    icon = (TITLE / "exefs" / "icon.bin").read_bytes()
    korean = 8 + 7 * 0x200
    assert icon[korean:korean + 0x200] == bytes(0x200)                 # 원본 한국어 칸은 비어 있다
    new = builder.korean_smdh(icon)
    assert len(new) == len(icon) and new[:korean] == icon[:korean] and new[korean + 0x200:] == icon[korean + 0x200:]
    assert new[korean:korean + 0x80].decode("utf-16-le").rstrip("\0") == "일러스트 교환 일기"
    assert new[korean + 0x180:korean + 0x200].decode("utf-16-le").rstrip("\0") == "Nintendo"


# ---------------------------------------------------------------- 6. 추가 콘텐츠(DLC 0004008C001A2C00 v48)

DLC = EXTRACTED / "jpn" / f"{_DLC}_v{find(_DLC)['input_version']}"
needs_dlc = pytest.mark.skipif(not (DLC / "romfs").exists(), reason="DLC 원본을 풀어 두지 않음")
# 범주별 칸(글꼴 폭, 1.0 크기 / 줄 수): 폭은 일본판·미국판 영어 원문이 쓰는 가장 넓은 줄(레이아웃은 지역 공통),
# 줄 수는 일본판 원문의 가장 많은 줄. 레슨 말풍선은 4줄까지 든다(Azahar에서 5줄째가 테두리에 걸림, 폭은 약 19.9까지)
DLC_CAPS = {"CLASS_TITLE": (20.6, 1), "PACK_TITLE": (16.3, 1), "SELLINFO_CATCH_COPY": (19.2, 3),
            "SELLINFO_DESCRIPTION": (19.3, 5), "lesson_title": (17.3, 1), "step": (19.3, 4), "end": (19.4, 2)}


def _dlc_category(label: str) -> str:
    if label.startswith("LESSON_") and label.endswith("_TITLE"):
        return "lesson_title"
    if "_STEP_" in label:
        return "step"
    if label.endswith("_END"):
        return "end"
    return label


def _ja_labels(raw: bytes) -> dict[str, str]:
    from k3ee.bpk import MAGIC, read_bpk
    from k3ee.msbt import read_msbt

    for block in read_bpk(raw)[0]:
        if block.data[:8] == b"MsgStdBn" and block.name == "ja":
            return read_msbt(block.data)
        if block.data[:4] == MAGIC:
            found = _ja_labels(block.data)
            if found:
                return found
    return {}


@pytest.fixture(scope="module")
def dlc_sets():
    """세트 이름 → (일본어 레이블 표, 한국어 번역 표)."""
    from k3ee.swapdoodle import dlc_labels

    return {path.stem: (_ja_labels(path.read_bytes()), dlc_labels(path.stem))
            for path in sorted(DLC.glob("content*/romfs/*.cls"))}


@needs_dlc
def test_every_dlc_set_has_translations(dlc_sets):
    from k3ee.swapdoodle import DLC_TEXT

    assert len(dlc_sets) == 41                                           # 상품 팩 19 + 레슨 세트 22
    assert sorted(p.stem for p in DLC_TEXT.glob("*.json")) == sorted(dlc_sets)
    for name, (japanese, korean) in dlc_sets.items():
        assert not [k for k in korean if k not in japanese], name       # 원문에 없는 레이블 없음


@needs_dlc
def test_dlc_translations_are_sound(dlc_sets, fonts):
    from k3ee.swapdoodle import _RUBY

    korean_font, _ = fonts
    private = lambda s: sorted(c for c in s if 0xE000 <= ord(c) <= 0xF8FF)
    for name, (japanese, korean) in dlc_sets.items():
        for label, text in korean.items():
            source = japanese[label]
            assert sorted(TAG.findall(text)) == sorted(t for t in TAG.findall(source) if not _RUBY.fullmatch(t)), (name, label)
            assert private(text) == private(source), (name, label)
            assert not JAPANESE.search(TAG.sub("", text)), (name, label)
            assert not korean_font.missing(TAG.sub("", text)), (name, label)
            width, lines = DLC_CAPS[_dlc_category(label)]
            assert _width(korean_font, text) <= width + 0.05, (name, label, text)
            assert text.count("\n") + 1 <= lines, (name, label)


@pytest.fixture(scope="module")
def dlc_built():
    from k3ee.swapdoodle import dlc_files

    warnings = []
    files = dlc_files(DLC, warnings.append)
    return files, warnings


@needs_dlc
def test_dlc_files_are_korean(dlc_built):
    from k3ee.bpk import read_bpk

    files, warnings = dlc_built
    assert not warnings, warnings
    sets = {p.stem: int(p.parent.parent.name[7:]) for p in DLC.glob("content*/romfs/*.cls")}
    assert all(f"{name}.cls" in files[index] for name, index in sets.items())   # 세트마다 문구가 바뀐다
    assert sorted(files) == [0] + sorted(sets.values())
    seen = 0
    for index, changed in files.items():
        for name, raw in changed.items():
            if not name.endswith((".cls", ".lsn")):
                continue
            original = (DLC / f"content{index}" / "romfs" / name).read_bytes()
            assert raw != original
            assert [b.name for b in read_bpk(raw)[0]] == [b.name for b in read_bpk(original)[0]]
            for text in _texts(raw):
                assert not JAPANESE.search(TAG.sub("", text)), (index, name, text)
                seen += 1
    assert seen > 2500


@needs_dlc
def test_dlc_message_slots_keep_japanese_and_fit(dlc_built):
    from k3ee.bpk import MAGIC, read_bpk
    from k3ee.msbt import read_msbt
    from k3ee.swapdoodle import slot_capacity

    files, _ = dlc_built

    def slots(raw):
        for block in read_bpk(raw)[0]:
            if block.name == "MESG1":
                return {b.name: b.data for b in read_bpk(block.data)[0]}
            if block.data[:4] == MAGIC:
                found = slots(block.data)
                if found:
                    return found
        return None

    for index, changed in files.items():
        for name, raw in changed.items():
            if not name.endswith(".cls"):
                continue
            old, new = slots((DLC / f"content{index}" / "romfs" / name).read_bytes()), slots(raw)
            assert list(old) == ["ja"] and list(new) == ["ja", "ko"] and new["ja"] == old["ja"], name
            assert set(read_msbt(new["ko"])) == set(read_msbt(old["ja"])), name
            assert len(new["ko"]) <= slot_capacity(len(old["ja"])), name


@needs_dlc
def test_dlc_content_info_names_are_korean(dlc_built):
    from k3ee.swapdoodle import DLC_INFO_KO, INFO_ENTRY

    files, _ = dlc_built
    assert list(files[0]) == [DLC_INFO_KO]
    original = (DLC / "romfs" / "ContentInfoArchive_JPN_ja.bin").read_bytes()
    korean = files[0][DLC_INFO_KO]
    assert len(korean) == len(original) and korean[:8] == original[:8]
    count = struct.unpack_from("<I", original, 4)[0]
    for i in range(count + 1):
        at = 8 + INFO_ENTRY * i
        assert korean[at + 0xC0:at + 0xC8] == original[at + 0xC0:at + 0xC8]         # 항목 번호는 그대로
        name = korean[at:at + 0x40].split(b"\0")[0].decode("utf-8")
        assert not JAPANESE.search(name), name
    assert "드로 할아버지의 [수족관]".encode("utf-8") in korean


@needs_dlc
def test_cls0008_lesson_lettering(dlc_built):
    """밴드 브라더스 P 레슨 10개: 일본어 의성어 획만 한국어 테두리 글자로 바뀌고, 단계 구분·다른 획·다른 항목은 그대로."""
    from PIL import Image

    from k3ee.bpk import read_bpk
    from k3ee.doodle import CAPACITY, read_sheet
    from k3ee.swapdoodle import _ranges, dlc_sheets

    files, _ = dlc_built
    specs = dlc_sheets("CLS0008")
    assert sorted(specs) == [f"LSN{i}" for i in range(10, 20)]
    index = int(next(DLC.glob("content*/romfs/CLS0008.cls")).parent.parent.name[7:])
    for name, spec in specs.items():
        before = {b.name: b.data for b in read_bpk((DLC / f"content{index}" / "romfs" / f"{name}.lsn").read_bytes())[0]}
        after = {b.name: b.data for b in read_bpk(files[index][f"{name}.lsn"])[0]}
        for block in ("ILSINF1", "COMMON1"):
            assert after[block] == before[block], (name, block)
        old, new = read_sheet(before["SHEET1"]), read_sheet(after["SHEET1"])
        drop = sorted({i for s in spec for a, b in _ranges(s) for i in range(a, b + 1)})
        added = len(new.strokes) - (len(old.strokes) - len(drop))
        assert added > 0
        first = drop[0]
        # 지운 자리 앞뒤 획은 그대로, 새 획은 지운 자리(같은 단계)에 지운 획의 색으로 들어간다
        assert new.strokes[:first] == old.strokes[:first]
        assert new.strokes[first + added:] == [s for i, s in enumerate(old.strokes) if i > first and i not in drop]
        assert drop == list(range(first, first + len(drop)))                 # 정의는 이어진 범위 하나
        colors = {old.strokes[i].attr for i in drop}
        assert all(s.attr in colors and not s.mark for s in new.strokes[first:first + added])
        assert new.point_count() <= old.point_count() + 150 and new.point_count() + 16 <= CAPACITY
        thumb = Image.open(io.BytesIO(after["THUMB2"]))
        assert thumb.format == "JPEG" and thumb.size == Image.open(io.BytesIO(before["THUMB2"])).size


def test_banner_gets_a_korean_slot_and_keeps_the_rest():
    """배너: 한국 칸(0x44)만 더하고 공통·다른 지역 모델·소리는 그대로. 한국 로고는 덩굴·깃털 자리를 남기고 글자만 바뀐다."""
    from k3ee.swapdoodle_banner import KOREA_SLOT, _model, add_korean_model, korean_logo, logo_texture, read_cbmd

    original = (TITLE / "exefs" / "banner.bin").read_bytes()
    before, cwav = read_cbmd(original)
    assert before[KOREA_SLOT] == 0                                       # 일본판에는 한국 칸이 없다
    logo = korean_logo(logo_texture(original))
    new = add_korean_model(original, logo)
    after, new_cwav = read_cbmd(new)
    assert after[KOREA_SLOT] and new[new_cwav:] == original[cwav:]
    assert all(_model(original, before, cwav, i) == _model(new, after, new_cwav, i) for i in range(KOREA_SLOT) if before[i])
    shown = logo_texture(new, KOREA_SLOT)
    japanese = logo_texture(original)
    green = lambda im: sum(1 for r, g, b, a in im.getdata() if a > 200 and g > r + 12 and g > b + 12)
    assert abs(green(shown) - green(japanese)) < green(japanese) * 0.1   # 덩굴·깃털은 그대로
    assert shown.getchannel("A").getbbox()[0] < 70                       # 글자 자리(왼쪽)에 한국어가 있다


def test_banner_gyo_is_not_go():
    """굵은 펜에서 ｢교｣의 ㄱ 세로획과 ㅛ 오른쪽 획 사이에 펜 굵기보다 넓은 틈이 있다(｢고｣로 읽히지 않게)."""
    from k3ee.swapdoodle_banner import GLYPH_FIX

    hook, left, right, bar = GLYPH_FIX["교"]
    assert hook[-1][1] < left[0][1] and right[0][1] - hook[-1][1] >= 0.15     # ㄱ 끝과 ㅛ 획 위 끝의 세로 틈
    assert hook[-1][0] - right[0][0] >= 0.12                               # 가로로도 떨어져 있다


def test_lettering_traces_outer_and_inner_contours():
    from PIL import Image, ImageDraw

    from k3ee.lettering import contours, outline_glyphs

    mask = Image.new("L", (40, 40), 0)
    draw = ImageDraw.Draw(mask)
    draw.rectangle((5, 5, 34, 34), fill=255)
    draw.rectangle((15, 15, 24, 24), fill=0)
    assert len(contours(mask)) == 2                                    # 바깥선과 구멍
    strokes = outline_glyphs([["오", 60, 60, 40, 20]])
    assert len(strokes) == 2                                            # 오: 바깥선·ㅇ의 구멍
    for points in strokes:
        assert points[0] == points[-1] and all(0 <= x <= 255 and 0 <= y <= 255 for x, y in points)
