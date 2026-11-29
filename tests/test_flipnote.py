"""Flipnote Studio 3D(modules/flipnote): 지역 판단 패치, 번역 문구, BLZ 문구 묶음.

1. 원본 0x102E24는 본체 지역 1 → US, 2 → EU, 그 밖(한국 5 포함) → JP 자원을 고른다(미국판에는 JP 자원이 없다).
   패치는 그 함수의 지역 조회 한 곳만 새 루틴으로 돌려 5를 1로 바꾼다. unicorn으로 원본·패치본을 돌려 본다.
2. 문구: 끼워 넣기 표시·버튼 글리프가 원문과 같고, 한국 공유 글꼴에 있는 글자만 쓰고, 줄 폭이 상자를 넘지 않는다
   (단추·이름표는 그 레이블의 영·불·서 원문 가장 긴 줄, 대화 상자 본문은 같은 MSBT 본문의 가장 긴 줄).
3. BLZ: 원본을 풀었다 다시 압축하면 원본과 같은 바이트. 빌드한 묶음은 바꾼 MSBT 말고는 원본과 같다.
원본(workspace/extracted)이 없으면 건너뛴다.
"""
from __future__ import annotations

import json
import re
import struct
from pathlib import Path

import pytest

from k3ee.code2elf import parse_exheader
from k3ee.paths import EXTRACTED

ROOT = Path(__file__).resolve().parents[1]
TITLE = EXTRACTED / "usa" / "00040000000C6600_v2128"
MODULE = ROOT / "modules" / "flipnote"
MESSAGES = TITLE / "romfs" / "messageData"
KOR_FONT = EXTRACTED / "common" / "0004009B00014202_v1024" / "romfs" / "cbf_ko-Hang-KR.bcfnt.lz"
STD_FONT = EXTRACTED / "common" / "0004009B00014002_v0" / "romfs" / "cbf_std.bcfnt.lz"
TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"

pytestmark = pytest.mark.skipif(not (TITLE / "exefs" / "code.bin").exists(), reason="Flipnote Studio 3D 원본을 풀어 두지 않음")

TAG = re.compile(r"</?\d+\.\d+(?::[0-9A-F]*)?>")
STOP, STACK = 0x0FF00000, 0x0E000000
REGION_FN, GET_REGION, CALL_SITE = 0x102E24, 0x10E9DC, 0x102E2C
REGION_FIELD = 0x5F0


@pytest.fixture(autouse=True)
def _quiet_faulthandler():
    """unicorn 훅 안에서 레지스터를 바꾸면 faulthandler가 쓸데없는 스택을 찍는다."""
    import faulthandler
    import sys

    was = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if was:
        faulthandler.enable(file=sys.__stderr__)


def _code() -> bytes:
    return (TITLE / "exefs" / "code.bin").read_bytes()


@pytest.fixture(scope="module")
def patched() -> bytes:
    from k3ee.build import build_module
    from k3ee.ips import apply_ips

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        build_module(MODULE, Path(tmp))
        ips = (Path(tmp) / "luma/titles/00040000000C6600/code.ips").read_bytes()
    return apply_ips(_code(), ips)


def resource_region(code: bytes, console_region: int) -> tuple[int, str]:
    """0x102E24를 돌려 객체에 적힌 지역 번호(+0x5F0)와 고른 지역 문자열(UTF-16)을 돌려준다.
    지역 조회는 흉내 내고, 문자열 대입(0x260EA0)에서 인자를 읽은 뒤 나머지(언어·글꼴 준비)는 하지 않고 끝낸다."""
    unicorn = pytest.importorskip("unicorn")
    from unicorn import UC_HOOK_CODE
    from unicorn import arm_const as a

    cs = parse_exheader((TITLE / "exheader.bin").read_bytes())
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
    end = cs.data_addr + cs.data_size + cs.bss_size
    uc.mem_map(0x100000, (end - 0x100000 + 0xFFF) & ~0xFFF)
    uc.mem_write(0x100000, code)
    uc.mem_map(STACK - 0x10000, 0x20000)
    uc.mem_map(STOP, 0x1000)
    obj = STACK - 0x8000
    seen: list[str] = []

    def hook(uc, address, size, user):
        if address == 0x11609C:                      # CFG:SecureInfoGetRegion 래퍼: 바이트를 써 준다
            uc.mem_write(uc.reg_read(a.UC_ARM_REG_R0), bytes([console_region]))
            uc.reg_write(a.UC_ARM_REG_R0, 0)
            uc.reg_write(a.UC_ARM_REG_PC, uc.reg_read(a.UC_ARM_REG_LR))
        elif address == 0x260EA0:                    # 문자열 대입
            raw = bytes(uc.mem_read(uc.reg_read(a.UC_ARM_REG_R1), 16))
            seen.append(raw.decode("utf-16le").split("\0")[0])
            uc.emu_stop()

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(a.UC_ARM_REG_SP, STACK)
    uc.reg_write(a.UC_ARM_REG_LR, STOP)
    uc.reg_write(a.UC_ARM_REG_R0, obj)
    uc.emu_start(REGION_FN, STOP, count=200)
    return struct.unpack("<I", bytes(uc.mem_read(obj + REGION_FIELD, 4)))[0], seen[0]


@pytest.mark.parametrize("console, field, folder", [(0, 0, "JP"), (1, 1, "US"), (2, 2, "EU"), (5, 0, "JP"), (6, 0, "JP")])
def test_original_region_choice(console, field, folder):
    assert resource_region(_code(), console) == (field, folder)


@pytest.mark.parametrize("console, field, folder", [(0, 0, "JP"), (1, 1, "US"), (2, 2, "EU"), (5, 1, "US"), (6, 0, "JP")])
def test_patched_region_choice(patched, console, field, folder):
    assert resource_region(patched, console) == (field, folder)


def test_patch_touches_only_call_site_and_padding(patched):
    code = _code()
    diff = [i + 0x100000 for i in range(len(code)) if code[i] != patched[i]]
    assert all(CALL_SITE <= a < CALL_SITE + 4 or 0x35BFE0 <= a < 0x35C000 for a in diff)
    assert struct.unpack_from("<I", code, CALL_SITE - 0x100000)[0] == 0xEB002EEA     # 원본: bl 0x10E9DC
    assert code[0x35B530 - 0x100000:0x35C000 - 0x100000] == bytes(0x35C000 - 0x35B530)   # 빈 공간이었다


def test_keyboard_language_function_still_sees_korea():
    """0x2DB46C(키보드 언어)는 0x10E9DC를 직접 부르므로 패치 뒤에도 한국(5)+한국어(7)를 받는다."""
    code = _code()
    off = 0x2DB480 - 0x100000
    word = struct.unpack_from("<I", code, off)[0]
    target = 0x2DB480 + 8 + ((word & 0xFFFFFF) - (0x1000000 if word & 0x800000 else 0)) * 4
    assert (word & 0x0F000000) == 0x0B000000 and target == GET_REGION


# ── 문구 ──

def _metrics():
    from k3ee.bcfnt import parse
    from k3ee.lz import decompress
    from k3ee.manual import FontMetrics

    if not (KOR_FONT.exists() and STD_FONT.exists()):
        pytest.skip("공유 글꼴을 풀어 두지 않음")
    return (FontMetrics(parse(decompress(KOR_FONT.read_bytes()))),
            FontMetrics(parse(decompress(STD_FONT.read_bytes()))))


def _messages(lang: str, name: str) -> dict[str, dict[str, str]]:
    from k3ee.darc import read_darc
    from k3ee.flipnote import blz_decompress
    from k3ee.msbt import read_msbt

    return {f: read_msbt(v) for f, v in read_darc(blz_decompress((MESSAGES / lang / f"{name}.blz").read_bytes())).items()}


def is_body(name: str, key: str) -> bool:
    """대화 상자 본문(상자가 넓다). 단추·제목·레이아웃 이름표는 아니다."""
    if name == "LayoutMessage" or key.startswith(("ConfigMenu", "WindowInfo_Title", "BrushPaint", "Application", "MemoDetail")):
        return False
    return not key.endswith(("_Ok", "_Cancel", "_A", "_B", "_Title", "Button", "_Next", "DefaultOk", "DefaultCancel",
                             "DefaultNext", "_JPEG")) and "ButtonText" not in key


@pytest.mark.parametrize("name", ["LayoutMessage", "SystemMessage"])
def test_strings(name):
    from k3ee.flipnote import load_strings

    kor, std = _metrics()
    langs = [_messages(lang, name) for lang in ("US_English", "US_French", "US_Spanish")]
    us = langs[0]
    ko = load_strings(name)

    def widest(fm, text):
        return max(fm.width("".join(c for c in line if fm.has(c)), 1.0) for line in TAG.sub("", text).split("\n"))

    for f, table in ko.items():
        for label, text in table.items():
            original = us[f][label]
            assert sorted(TAG.findall(text)) == sorted(TAG.findall(original)), label
            assert sorted(c for c in text if 0xE000 <= ord(c) <= 0xF8FF) == \
                sorted(c for c in original if 0xE000 <= ord(c) <= 0xF8FF), label
            assert kor.missing(TAG.sub("", text)) == [], label
            if is_body(name, label):
                ref = max(widest(std, t) for src in langs for k, t in src[f].items() if is_body(name, k))
            else:
                ref = max(widest(std, src[f].get(label, "")) for src in langs)
            assert widest(kor, text) <= ref + 0.5, label
    # 글자가 있는 영어 원문은 모두 옮겼다(숫자·버전·단위·SE1 같은 표시는 그대로 둔다)
    keep = {"IconEdit_TxtSave", "IconEditPop_TxtSave", "TinyDrawBar_TxtEnter", "MemoDetail_TxtKb", "MemoryBar_TxtMB", "TitleUpper_TxtVersion",
            "TitleUpper_TxtCopywrite", "SoundSequencer_TxtSE1", "SoundSequencer_TxtSE2", "SoundSequencer_TxtSE3",
            "SoundSequencer_TxtSE4"}
    left = [k for f, m in us.items() for k, t in m.items()
            if re.search(r"[A-Za-z]{2,}", TAG.sub("", t)) and k not in ko.get(f, {}) and k not in keep]
    assert left == []


# ── BLZ와 빌드 ──

@pytest.mark.skipif(not TOOL.exists(), reason="3dstool 없음")
@pytest.mark.parametrize("name", ["LayoutMessage", "SystemMessage"])
def test_blz_round_trip_is_identical(name):
    from k3ee.flipnote import blz_compress, blz_decompress

    original = (MESSAGES / "US_English" / f"{name}.blz").read_bytes()
    assert blz_compress(blz_decompress(original)) == original


@pytest.mark.skipif(not TOOL.exists(), reason="3dstool 없음")
def test_built_archives(tmp_path):
    from k3ee.build import build_module
    from k3ee.darc import read_darc
    from k3ee.flipnote import blz_decompress, load_strings
    from k3ee.msbt import read_msbt

    if not KOR_FONT.exists():
        pytest.skip("공유 글꼴을 풀어 두지 않음")
    build_module(MODULE, tmp_path)
    out = tmp_path / "luma/titles/00040000000C6600"
    files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert files == ["code.ips", "romfs/messageData/US_English/LayoutMessage.blz",
                     "romfs/messageData/US_English/SystemMessage.blz"]
    for name in ("LayoutMessage", "SystemMessage"):
        old = read_darc(blz_decompress((MESSAGES / "US_English" / f"{name}.blz").read_bytes()))
        new = read_darc(blz_decompress((out / "romfs/messageData/US_English" / f"{name}.blz").read_bytes()))
        table = load_strings(name)
        assert list(old) == list(new)
        assert [f for f in old if old[f] != new[f]] == [f for f in old if f in table]
        for f, labels in table.items():
            got = read_msbt(new[f])
            assert got == {k: labels.get(k, v) for k, v in read_msbt(old[f]).items()}


# ── 전자 설명서 ──

MANUAL = TITLE / "content1" / "romfs" / "Manual.bcma"


@pytest.fixture(scope="module")
def manual():
    from k3ee.flipnote_manual import build
    from k3ee.manual import FontMetrics
    from k3ee.plaza_manual import korean_font

    if not (MANUAL.exists() and KOR_FONT.exists()):
        pytest.skip("설명서·공유 글꼴을 풀어 두지 않음")
    data, report = build(FontMetrics(korean_font()))
    return data, report


def test_manual_only_english_slot_changes(manual):
    from k3ee.bcma import read_bcma

    data, report = manual
    old, new = read_bcma(MANUAL.read_bytes()), read_bcma(data)
    assert list(old) == list(new)
    changed = sorted(name for name in old if old[name] != new[name])
    assert changed == ["USA_en_index.arc", "USA_en_large.arc", "USA_en_small.arc"]
    for name in changed:
        assert sorted(old[name]) == sorted(new[name])            # 쪽 파일 구성은 그대로(구획을 더하거나 빼지 않음)
    assert report["filled"] > 600


def test_manual_index_is_korean(manual):
    from k3ee.bcma import Layout, read_bcma

    index = Layout(read_bcma(manual[0])["USA_en_index.arc"]["blyt/Index.bclyt"])
    titles = [pane.text for pane in index.panes if pane.kind == "txt1" and pane.name.startswith("PageTitle_")]
    assert len(titles) == 23 and all(re.search(r"[가-힣]", t) for t in titles)
