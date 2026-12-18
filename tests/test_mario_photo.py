"""마리오와 함께 사진(미국판 v0) 한국어화: 한국 본체가 읽는 폴더(코드 실행), 묶음 왕복, 문구·글꼴·칸 폭, 모듈 빌드.
끝에 일본판 v0: 일본판 레이아웃이 쓰는 글꼴에 글자가 다 있는지, 미국판 글꼴에 더하기만 했는지."""
from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest

from k3ee.paths import EXTRACTED
from k3ee.titles import find, lookup

ROOT = Path(__file__).resolve().parents[1]
_APP = lookup("Photos with Mario", "usa", "eshop-app")
TITLE = EXTRACTED / "usa" / f"{_APP}_v{find(_APP)['input_version']}"
ROMFS = TITLE / "romfs"
MODULE = ROOT / "modules" / "mario-photo"

pytestmark = pytest.mark.skipif(not (TITLE / "exefs" / "code.bin").exists(), reason="미국판을 풀어 두지 않음")

REGION_BYTE = 0x2776C0        # [지역<<4, 지역|언어 코드]
SET_REGION = 0x10101C         # 지역 문자열(Eu/Jp/Us/Cn/Kr/Tw) → 지역 바이트
SET_LANGUAGE = 0x100C38       # 지역 바이트 + 본체 언어 → 폴더 코드
GET_LANGUAGE = 0x102514       # 본체 설정 블록 0xA0002(언어) 읽기
BUILD_REGION = 0x10055C       # 빌드에 박힌 지역 문자열
NAME_TABLE = 0x2558B4         # (코드, 폴더 이름) 16쌍


def _code() -> bytes:
    return (TITLE / "exefs" / "code.bin").read_bytes()


def _run(code: bytes, language: int) -> int:
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

    from k3ee.code2elf import parse_exheader

    cs = parse_exheader((TITLE / "exheader.bin").read_bytes())
    end = cs.data_addr + cs.data_size + cs.bss_size
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x100000, (end - 0x100000 + 0xFFF) & ~0xFFF)
    uc.mem_write(0x100000, code)                     # 텍스트·읽기 전용·자료가 0x100000부터 이어진다(exheader의 쪽 수 그대로)
    uc.mem_map(0x0F000000, 0x10000)                  # 스택
    uc.mem_map(0x1000, 0x1000)                       # 돌아올 자리

    def hook(uc, address, size, _):
        if address == GET_LANGUAGE:
            uc.reg_write(UC_ARM_REG_R0, language)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    for func, arg in ((SET_REGION, BUILD_REGION), (SET_LANGUAGE, 0)):
        uc.reg_write(UC_ARM_REG_SP, 0x0F008000)
        uc.reg_write(UC_ARM_REG_LR, 0x1000)
        uc.reg_write(UC_ARM_REG_R0, arg)
        uc.emu_start(func, 0x1000, count=10000)
    return uc.mem_read(REGION_BYTE + 1, 1)[0]


def _folder(code: bytes, value: int) -> str:
    base = 0x100000
    for i in range(16):
        key, name = struct.unpack_from("<II", code, NAME_TABLE - base + 8 * i)
        if key == value:
            return code[name - base:code.index(b"\0", name - base)].decode()
    return "JpJapanese"                              # 표에 없으면 기본값(0x255934)


def test_korean_console_reads_us_english():
    """한국 본체(언어 7)에서 미국판은 UsEnglish를 읽는다 — 그래서 코드 패치 없이 그 자리 파일만 바꾼다."""
    code = _code()
    assert hashlib.sha256(code).hexdigest() == json.loads((MODULE / "module.json").read_text(encoding="utf-8"))["code_sha256"]
    assert code[BUILD_REGION - 0x100000:BUILD_REGION - 0x100000 + 3] == b"Us\0"
    assert _folder(code, _run(code, 7)) == "UsEnglish"
    assert _folder(code, _run(code, 1)) == "UsEnglish"
    assert _folder(code, _run(code, 2)) == "UsFrench"
    assert _folder(code, _run(code, 5)) == "UsSpanish"
    assert _folder(code, 0x47) == "KrKorean"           # 엔진에는 한국어 자리가 있지만 미국판 빌드는 쓰지 않는다


def test_narc_round_trip():
    from k3ee import narc
    from k3ee.sarc import yaz0_decompress

    bundles = sorted(ROMFS.rglob("*.szs"))
    assert len(bundles) == 65
    for path in bundles:
        data = yaz0_decompress(path.read_bytes())
        assert narc.write(narc.read(data)) == data, path


@pytest.fixture(scope="module")
def built():
    from k3ee import mario_photo

    if not mario_photo.SYSTEM_FONT.exists():
        pytest.skip("한국 공유 글꼴이 없음(scripts/fetch_nus.py --group fonts)")
    return mario_photo.romfs_files(ROMFS)


def test_messages_are_korean_and_complete(built):
    from k3ee import mario_photo, narc
    from k3ee.msbt import read_msbt
    from k3ee.sarc import yaz0_decompress

    table = mario_photo.translations()
    assert sorted(built) == ["LayoutData/TitleLogo.szs", "LocalizedData/UsEnglish/LayoutData/Font.szs",
                             "LocalizedData/UsEnglish/MessageData/LayoutMessage.szs", "LocalizedData/UsEnglish/MessageData/SystemMessage.szs"]
    for bundle, changes in table.items():
        rel = f"LocalizedData/UsEnglish/MessageData/{bundle}.szs"
        old = narc.read(yaz0_decompress((ROMFS / rel).read_bytes()))
        new = narc.read(yaz0_decompress(built[rel]))
        assert list(new) == list(old)
        for name in old:
            before, after = read_msbt(old[name]), read_msbt(new[name])
            assert sorted(before) == sorted(after) == sorted(changes[name]), name    # 모든 레이블을 옮겼다
            for label, text in after.items():
                assert text == changes[name][label]
                assert [c for c in before[label] if 0xE000 <= ord(c) <= 0xE0FF] == [c for c in text if 0xE000 <= ord(c) <= 0xE0FF]


def test_fonts_have_every_glyph(built):
    from k3ee import bcfnt, mario_photo, narc
    from k3ee.sarc import yaz0_decompress

    labels = mario_photo.all_labels()
    old = narc.read(yaz0_decompress((ROMFS / "LocalizedData/UsEnglish/LayoutData/Font.szs").read_bytes()))
    new = narc.read(yaz0_decompress(built["LocalizedData/UsEnglish/LayoutData/Font.szs"]))
    assert list(new) == list(old)
    for name, members in mario_photo.FONT_OF.items():
        before, after = bcfnt.parse(old[name]), bcfnt.parse(new[name])
        assert after.tglp["format"] == before.tglp["format"] and after.tglp["cell_width"] == before.tglp["cell_width"]
        for code, index in before.cmap.items():                      # 원래 글리프는 그대로
            assert after.glyph(after.cmap[code]) == before.glyph(index) and after.widths[after.cmap[code]] == before.widths[index]
        for label in members:
            for ch in labels[label]:
                if ch != "\n" and not 0xE000 <= ord(ch) <= 0xE0FF:   # 버튼 그림은 원본도 공유 글꼴에서 그린다
                    assert ord(ch) in after.cmap, (name, label, ch)
    assert len(built["LocalizedData/UsEnglish/LayoutData/Font.szs"]) < 64 * 1024


def test_text_fits_layout_boxes(built):
    from k3ee import bcfnt, mario_photo, narc
    from k3ee.sarc import yaz0_decompress

    fonts = {n: bcfnt.parse(d) for n, d in narc.read(yaz0_decompress(built["LocalizedData/UsEnglish/LayoutData/Font.szs"])).items()}
    system = mario_photo.system_font()
    labels = mario_photo.all_labels()
    assert set(mario_photo.PANE_OF) == {k for k in labels if not k.startswith("SDCard_")}
    for label, (layout, pane) in mario_photo.PANE_OF.items():
        box = mario_photo.text_boxes((ROMFS / "LayoutData" / f"{layout}.szs").read_bytes())[pane]
        assert label in mario_photo.FONT_OF[box["font"]], (label, box["font"])
        lines = labels[label].split("\n")
        width = max(mario_photo.line_width(fonts[box["font"]], line, box["fsize"][0], system) for line in lines)
        assert width <= box["w"], (label, width, box["w"])
        assert len(lines) * box["fsize"][1] + (len(lines) - 1) * box["ls"] <= box["h"] + 1, label


def test_module_builds(tmp_path):
    from k3ee import mario_photo
    from k3ee.build import build_module

    if not mario_photo.SYSTEM_FONT.exists():
        pytest.skip("한국 공유 글꼴이 없음")
    made = build_module(MODULE, tmp_path)
    rel = sorted(p.relative_to(tmp_path).as_posix() for p in made)
    assert rel == ["luma/titles/0004000000130500/romfs/LayoutData/TitleLogo.szs"] + [
        f"luma/titles/0004000000130500/romfs/LocalizedData/UsEnglish/{p}" for p in
        ("LayoutData/Font.szs", "MessageData/LayoutMessage.szs", "MessageData/SystemMessage.szs")]
    assert not (tmp_path / "luma/titles/0004000000130500/code.ips").exists()


def test_rebuilt_bundles_keep_texture_alignment(built):
    """크래시 점검표(TESTING): 다시 묶은 그림 묶음의 텍스처는 0x80 경계. 글꼴 시트는 파일 안 0x80, 파일은 NARC 자료 안 0x80에 놓인다."""
    _check_font_alignment(built["LocalizedData/UsEnglish/LayoutData/Font.szs"])


def _check_font_alignment(font_szs: bytes) -> None:
    from k3ee.sarc import yaz0_decompress

    data = yaz0_decompress(font_szs)
    fat = 16
    count = struct.unpack_from("<H", data, fat + 8)[0]
    fnt = fat + struct.unpack_from("<I", data, fat + 4)[0]
    gmif = fnt + struct.unpack_from("<I", data, fnt + 4)[0]
    assert data[gmif:gmif + 4] == b"GMIF" and (gmif + 8) % 0x80 == 0 and len(data) % 0x80 == 0
    for i in range(count):
        start, end = struct.unpack_from("<II", data, fat + 12 + 8 * i)
        assert start % 0x80 == 0
        font = data[gmif + 8 + start:gmif + 8 + end]
        tglp = struct.unpack_from("<I", font, 0x14 + 0x10)[0] - 8          # FINF의 TGLP 위치(절 머리 앞)
        assert font[tglp:tglp + 4] == b"TGLP" and struct.unpack_from("<I", font, tglp + 0x1C)[0] % 0x80 == 0


# 일본판 ----------------------------------------------------------------------------------------------------------
# 같은 글 칸의 글꼴이 판마다 다르다. 미국판 글꼴을 그대로 넣었던 RC6은 일본판 저장 확인 창이 ｢DS 카 에 / 저장 습니｣로 나왔다(TESTING T107).

@pytest.fixture(scope="module")
def jpn():
    from k3ee import mario_photo
    from k3ee.build import BuildError, find_extracted, module_meta

    meta = module_meta(ROOT / "modules" / "mario-photo-jpn")
    try:
        romfs = find_extracted(meta["title_id"], meta["version"]) / "romfs"
    except BuildError:
        pytest.skip("일본판을 풀어 두지 않음")
    if not mario_photo.SYSTEM_FONT.exists():
        pytest.skip("한국 공유 글꼴이 없음(scripts/fetch_nus.py --group fonts)")
    return romfs, mario_photo.romfs_files_jpn(romfs)


def _jpn_layout(romfs: Path, files: dict[str, bytes], layout: str) -> bytes:
    """이 판이 실제로 읽는 레이아웃: 바꿔 넣는 것(제목 화면)이 있으면 그것, 아니면 일본판 원본."""
    rel = f"LayoutData/{layout}.szs"
    return files[rel] if rel in files else (romfs / rel).read_bytes()


def test_jpn_text_has_every_glyph_in_the_font_its_layout_draws_with(jpn):
    from k3ee import bcfnt, mario_photo, narc
    from k3ee.sarc import yaz0_decompress

    romfs, files = jpn
    labels = mario_photo.all_labels()
    system = mario_photo.system_font()
    other_font = set()
    for language in ("JpJapanese", "UsEnglish"):                      # 일본판은 두 폴더에 같은 것을 둔다
        fonts = {n: bcfnt.parse(d) for n, d in
                 narc.read(yaz0_decompress(files[f"LocalizedData/{language}/LayoutData/Font.szs"])).items()}
        for label, (layout, pane) in mario_photo.PANE_OF.items():
            box = mario_photo.text_boxes(_jpn_layout(romfs, files, layout))[pane]
            font = fonts[box["font"]]
            for ch in labels[label]:
                if ch != "\n" and not 0xE000 <= ord(ch) <= 0xE0FF:   # 버튼 그림은 공유 글꼴에서 그린다
                    assert ord(ch) in font.cmap, (language, label, box["font"], ch)
            lines = labels[label].split("\n")
            width = max(mario_photo.line_width(font, line, box["fsize"][0], system) for line in lines)
            assert width <= box["w"], (label, width, box["w"])
            assert len(lines) * box["fsize"][1] + (len(lines) - 1) * box["ls"] <= box["h"] + 1, label
            if label not in mario_photo.FONT_OF[box["font"]]:
                other_font.add(label)
        for name in ("MessageFont14.bcfnt", "MessageFont18.bcfnt"):  # 그려지는 자리를 모르는 SD 카드 문구는 두 글꼴에 다
            for label in (k for k in labels if k.startswith("SDCard_")):
                assert all(ord(ch) in fonts[name].cmap for ch in labels[label] if ch != "\n"), (name, label)
    # 미국판과 다른 글꼴로 그리는 칸. 늘거나 줄면 레이아웃을 다시 본다
    assert other_font == {"GuideCamera_InCam", "GuideCamera_OutCam", "WindowConfirm_Message"}


def test_jpn_font_adds_to_the_us_font_without_changing_it(jpn, built):
    """일본판 글꼴 = 미국판 한국어 글꼴(실기에서 본 것) + 일본판 레이아웃이 다른 글꼴로 그리는 글자. 있던 글리프는 그대로다."""
    from k3ee import bcfnt, mario_photo, narc
    from k3ee.sarc import yaz0_decompress

    _, files = jpn
    data = files["LocalizedData/JpJapanese/LayoutData/Font.szs"]
    assert files["LocalizedData/UsEnglish/LayoutData/Font.szs"] == data
    assert files["LayoutData/TitleLogo.szs"] == built["LayoutData/TitleLogo.szs"]
    old = narc.read(yaz0_decompress(built["LocalizedData/UsEnglish/LayoutData/Font.szs"]))
    new = narc.read(yaz0_decompress(data))
    assert list(new) == list(old)
    added = {}
    for name in old:
        before, after = bcfnt.parse(old[name]), bcfnt.parse(new[name])
        assert after.tglp["format"] == before.tglp["format"] and after.tglp["cell_width"] == before.tglp["cell_width"]
        for code, index in before.cmap.items():
            assert after.glyph(after.cmap[code]) == before.glyph(index) and after.widths[after.cmap[code]] == before.widths[index]
        added[name] = "".join(sorted(chr(code) for code in set(after.cmap) - set(before.cmap)))
    labels = mario_photo.all_labels()
    moved = "".join(labels[k] for k in ("GuideCamera_InCam", "GuideCamera_OutCam", "WindowConfirm_Message"))
    assert added["MarioFont32.bcfnt"] == added["MessageFont14.bcfnt"] == ""
    assert added["MessageFont18.bcfnt"] and set(added["MessageFont18.bcfnt"]) <= set(moved)
    assert len(data) < 64 * 1024
    _check_font_alignment(data)


def test_jpn_messages_are_korean_in_both_folders(jpn):
    from k3ee import mario_photo, narc
    from k3ee.msbt import read_msbt
    from k3ee.sarc import yaz0_decompress

    romfs, files = jpn
    table = mario_photo.translations()
    assert sorted(files) == sorted(["LayoutData/TitleLogo.szs"] + [
        f"LocalizedData/{language}/{rel}" for language in ("JpJapanese", "UsEnglish")
        for rel in ("LayoutData/Font.szs", "MessageData/LayoutMessage.szs", "MessageData/SystemMessage.szs")])
    for language in ("JpJapanese", "UsEnglish"):
        for bundle, changes in table.items():
            rel = f"LocalizedData/{language}/MessageData/{bundle}.szs"
            old = narc.read(yaz0_decompress((romfs / rel).read_bytes()))
            new = narc.read(yaz0_decompress(files[rel]))
            assert list(new) == list(old)
            for name in old:
                assert sorted(read_msbt(old[name])) == sorted(changes[name]), name
                assert read_msbt(new[name]) == changes[name]
