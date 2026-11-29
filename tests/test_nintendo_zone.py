"""닌텐도 존 뷰어(modules/nintendo-zone): 한국 본체가 읽는 파일 경로, 번역 문구, 만든 RomFS 파일.

1. 경로: 일본판 v1034 code.bin의 두 함수를 unicorn으로 돌려 지역·언어별로 고르는 폴더를 본다.
   메시지 FUN_001006f8 — 지역 0 → JP_Japanese, 1 → US_*, 2·3 → EU_*, 그 밖(한국 5 포함) → US_English.
   오프라인 페이지 FUN_0018ad74 — 지역 1 → OFFLINE_US, 2·3 → OFFLINE_EU, 그 밖 → OFFLINE_JP, 뒤에 언어 코드(한국어 ko).
2. 문구: 영어 원문이 있는 레이블을 모두 옮겼는지, 서식(%d)·버튼 글리프·제어 표시를 지켰는지, 한국 공유 글꼴에 있는
   글자만 썼는지, 줄 폭이 일본어·영어 원문의 가장 긴 줄을 넘지 않는지.
3. 빌드: 모듈이 만드는 파일, 배너 darc에서 로고 텍스처만 바뀌었는지(정렬·오프셋 그대로), 그림 크기.
원본(workspace/extracted)이 없으면 건너뛴다.
"""
from __future__ import annotations

import io
import json
import re
import struct
from pathlib import Path

import pytest

from k3ee.code2elf import parse_exheader
from k3ee.paths import EXTRACTED

ROOT = Path(__file__).resolve().parents[1]
ZONE = EXTRACTED / "jpn" / "0004001000020B00_v1034"
MODULE = ROOT / "modules" / "nintendo-zone"
KOR_FONT = EXTRACTED / "common" / "0004009B00014202_v1024" / "romfs" / "cbf_ko-Hang-KR.bcfnt.lz"
STD_FONT = EXTRACTED / "common" / "0004009B00014002_v0" / "romfs" / "cbf_std.bcfnt.lz"
KOREA, KOREAN = 5, 7

pytestmark = pytest.mark.skipif(not (ZONE / "exefs" / "code.bin").exists(), reason="닌텐도 존 원본을 풀어 두지 않음")


# ── 1. 경로 ────────────────────────────────────────────────────

STOP, STACK = 0x0FF00000, 0x0E000000
REGION, LANGUAGE = 0x20A208, 0x20A1F8          # 본체 지역·언어 바이트를 돌려주는 함수
CFG_LANGUAGE = 0x105320                         # 오프라인 페이지 쪽 언어(cfg에서 바로 읽음)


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


def _machine():
    unicorn = pytest.importorskip("unicorn")
    from unicorn import arm_const as a

    code = (ZONE / "exefs" / "code.bin").read_bytes()
    cs = parse_exheader((ZONE / "exheader.bin").read_bytes())
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
    end = cs.data_addr + cs.data_size + cs.bss_size
    uc.mem_map(0x100000, (end - 0x100000 + 0xFFF) & ~0xFFF)
    uc.mem_write(0x100000, code)
    uc.mem_map(STACK - 0x10000, 0x20000)
    uc.mem_map(STOP, 0x1000)
    return uc, a


def _cstr(uc, addr: int) -> str:
    return bytes(uc.mem_read(addr, 128)).split(b"\0")[0].decode("ascii")


def _run(entry: int, region: int, language: int, hooks: dict) -> list[str]:
    """entry를 부르고, hooks의 주소(도우미 함수)는 흉내 낸 뒤 곧바로 돌아간다. 문자열 인자(r1)를 차례로 모은다."""
    uc, a = _machine()
    seen: list[str] = []
    values = {REGION: region, LANGUAGE: language, CFG_LANGUAGE: language}

    def hook(uc, address, size, user):
        if address not in hooks and address not in values:
            return
        kind = hooks.get(address)
        if address in values:
            uc.reg_write(a.UC_ARM_REG_R0, values[address])
        elif kind == "str":
            seen.append(_cstr(uc, uc.reg_read(a.UC_ARM_REG_R1)))
        elif kind == "strn":
            r1, r2 = uc.reg_read(a.UC_ARM_REG_R1), uc.reg_read(a.UC_ARM_REG_R2)
            seen.append(bytes(uc.mem_read(r1, r2)).decode("ascii"))
        uc.reg_write(a.UC_ARM_REG_PC, uc.reg_read(a.UC_ARM_REG_LR))

    from unicorn import UC_HOOK_CODE

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(a.UC_ARM_REG_SP, STACK)
    uc.reg_write(a.UC_ARM_REG_LR, STOP)
    for reg in (a.UC_ARM_REG_R0, a.UC_ARM_REG_R1, a.UC_ARM_REG_R2, a.UC_ARM_REG_R3):
        uc.reg_write(reg, STACK - 0x8000)
    uc.emu_start(entry, STOP, count=4000)
    return seen


def message_folder(region: int, language: int) -> str:
    # 0x20A274·0x20A218: 문자열 객체 준비, 0x20A140·0x20A1EC: 폴더 이름 대입, 0x20A0FC: sprintf(경로를 조립 — 보지 않음),
    # 0x10832C: 메시지 읽기(성공 1), 0x20A0D4·0x20A0C4: 정리
    hooks = {0x20A274: None, 0x20A218: None, 0x20A140: "str", 0x20A1EC: "str", 0x20A0FC: None,
             0x10832C: None, 0x20A0EC: None, 0x20A0D4: None, 0x20A0C4: None}
    seen = _run(0x1006F8, region, language, hooks)
    return seen[0]


def offline_folder(region: int, language: int) -> str:
    # 0x20A218: 시작 경로 대입, 0x205100: 덧붙이기, 0x205128: n글자 덧붙이기. 0x205170(언어 코드 표)은 그대로 돈다
    hooks = {0x20A218: "str", 0x205100: "str", 0x205128: "strn"}
    return "".join(_run(0x18AD74, region, language, hooks))


@pytest.mark.parametrize("region, language, folder", [
    (0, 0, "JP_Japanese"), (1, 1, "US_English"), (1, 2, "US_French"), (2, 3, "EU_German"),
    (KOREA, KOREAN, "US_English"), (4, 6, "US_English"), (6, 11, "US_English"),
])
def test_message_folder(region, language, folder):
    assert message_folder(region, language) == folder


@pytest.mark.parametrize("region, language, path", [
    (0, 0, "rom:/www/included_html/offline_mode/OFFLINE_JP/ja"),
    (1, 1, "rom:/www/included_html/offline_mode/OFFLINE_US/en"),
    (3, 2, "rom:/www/included_html/offline_mode/OFFLINE_EU/fr"),
    (KOREA, KOREAN, "rom:/www/included_html/offline_mode/OFFLINE_JP/ko"),
])
def test_offline_folder(region, language, path):
    assert offline_folder(region, language) == path


def test_korean_offline_folder_is_missing_in_original():
    """한국 본체가 찾는 ko 폴더는 원본에 없다 — 이 모듈이 새로 둔다."""
    base = ZONE / "romfs" / "www" / "included_html" / "offline_mode" / "OFFLINE_JP"
    assert (base / "ja" / "offline_mode.html").exists()
    assert not (base / "ko").exists()


# ── 2. 문구 ────────────────────────────────────────────────────

TAG = re.compile(r"<\d+\.\d+(?::[0-9A-F]*)?>")
FORMAT = re.compile(r"%\d*d")


def _strings():
    from k3ee.msbt import read_msbt

    messages = ZONE / "romfs" / "messages"
    us = read_msbt((messages / "US_English" / "mars.msbt").read_bytes())
    jp = read_msbt((messages / "JP_Japanese" / "mars.msbt").read_bytes())
    table = json.loads((MODULE / "strings" / "mars.json").read_text(encoding="utf-8"))
    return us, jp, {k: v for k, v in table.items() if not k.startswith("_")}


def test_every_english_label_translated():
    us, _jp, ko = _strings()
    assert set(ko) <= set(us)
    assert sorted(k for k, v in us.items() if v.strip() and k not in ko) == []


def test_formats_glyphs_and_tags_kept():
    us, jp, ko = _strings()
    for label, text in ko.items():
        assert sorted(FORMAT.findall(text)) == sorted(FORMAT.findall(us[label])), label
        pua = sorted(ch for ch in text if 0xE000 <= ord(ch) <= 0xF8FF)
        assert pua == sorted(ch for ch in us[label] if 0xE000 <= ord(ch) <= 0xF8FF), label
        tags = sorted(TAG.findall(text))
        assert all(t.startswith("<0.2:") for t in tags), label          # 글자 크기 표시만 쓴다
        if tags:
            assert tags in (sorted(TAG.findall(us[label])), sorted(TAG.findall(jp[label]))), label


def _metrics():
    from k3ee.bcfnt import parse
    from k3ee.lz import decompress
    from k3ee.manual import FontMetrics

    if not (KOR_FONT.exists() and STD_FONT.exists()):
        pytest.skip("공유 글꼴을 풀어 두지 않음")
    return (FontMetrics(parse(decompress(KOR_FONT.read_bytes()))),
            FontMetrics(parse(decompress(STD_FONT.read_bytes()))))


def test_glyphs_exist_in_korean_shared_font():
    kor, _std = _metrics()
    _us, _jp, ko = _strings()
    for label, text in ko.items():
        assert kor.missing(TAG.sub("", text)) == [], label


def test_lines_fit_original_width():
    """한국어 줄 폭(한국 공유 글꼴)이 그 레이블의 영어·일본어 원문 가장 긴 줄(일본·영어 공유 글꼴)을 넘지 않는다."""
    kor, std = _metrics()
    us, jp, ko = _strings()

    def widest(fm, text):
        return max(fm.width(line, 1.0) for line in TAG.sub("", text).split("\n"))

    for label, text in ko.items():
        refs = [widest(std, us[label])]
        if jp[label] not in ("", "翻訳不要"):
            refs.append(widest(std, jp[label]))
        assert widest(kor, text) <= max(refs) + 0.5, label


def test_help_icon_gap_matches_english():
    """｢Tap␣␣␣␣␣｣ 자리에 아이콘이 따로(영어 배치의 고정 위치에) 그려지고, 줄은 가운데 정렬이다.
    그래서 한국어 첫 줄을 가운데 맞춤했을 때의 빈칸이 영어 줄의 빈칸과 같은 자리(줄 가운데 기준)여야 한다.
    처음 문구(첫 줄이 영어보다 짧음)는 Azahar에서 아이콘이 ｢먼｣과 ｢저｣ 사이에 겹쳤고, 이 모형으로 그 위치가 맞게 계산됐다(2026-11-29)."""
    kor, std = _metrics()
    us, _jp, ko = _strings()
    en_line = us["App_PluginBanner_HelpModeExplain"].split("\n")[0]
    ko_line = ko["App_PluginBanner_HelpModeExplain"].split("\n")[0]
    assert en_line.startswith("Tap     ")
    en_w = std.width(en_line, 1.0)
    en_gap = (std.width("Tap", 1.0) - en_w / 2, std.width("Tap     ", 1.0) - en_w / 2)
    head = ko_line[: len(ko_line) - len(ko_line.lstrip("먼저"))] if ko_line.startswith("먼저") else ""
    spaces = len(ko_line[len(head):]) - len(ko_line[len(head):].lstrip(" "))
    ko_w = kor.width(ko_line, 1.0)
    ko_gap = (kor.width(head, 1.0) - ko_w / 2, kor.width(head + " " * spaces, 1.0) - ko_w / 2)
    assert abs(ko_gap[0] - en_gap[0]) <= 0.15 and abs(ko_gap[1] - en_gap[1]) <= 0.15, (en_gap, ko_gap)


# ── 3. 빌드 ────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from k3ee.build import build_module

    if not KOR_FONT.exists():
        pytest.skip("공유 글꼴을 풀어 두지 않음")
    out = tmp_path_factory.mktemp("zone")
    build_module(MODULE, out)
    return out / "luma" / "titles" / "0004001000020B00" / "romfs"


def test_built_files(built):
    files = sorted(p.relative_to(built).as_posix() for p in built.rglob("*") if p.is_file())
    assert files == [
        "messages/US_English/mars.msbt",
        "www/included_html/3dbanner_JP.nwcla",
        "www/included_html/boss_page/BOSS_JP/ja/images/info.jpg",
        "www/included_html/boss_page/BOSS_JP/ja/images/info_content.jpg",
        "www/included_html/boss_page/BOSS_JP/ja/images/info_top.jpg",
        "www/included_html/boss_page/BOSS_JP/ja/images/no_content.jpg",
        "www/included_html/offline_mode/OFFLINE_JP/ko/offline_mode.gif",
        "www/included_html/offline_mode/OFFLINE_JP/ko/offline_mode.html",
        "www/included_html/offline_mode/OFFLINE_JP/ko/offline_mode_top.html",
    ]
    for p in built.rglob("*"):
        assert p.relative_to(built).as_posix().isascii()


def test_built_messages(built):
    from k3ee.msbt import _sections, read_msbt

    us, _jp, ko = _strings()
    original = (ZONE / "romfs" / "messages" / "US_English" / "mars.msbt").read_bytes()
    data = (built / "messages" / "US_English" / "mars.msbt").read_bytes()
    assert [name for name, *_ in _sections(data)] == [name for name, *_ in _sections(original)]
    got = read_msbt(data)
    assert got == {k: ko.get(k, v) for k, v in us.items()}


def test_banner_only_logo_changes(built):
    from k3ee.ctrtex import bclim_info
    from k3ee.darc import read_darc
    from k3ee.lz import decompress

    def entries(raw):
        tbl = struct.unpack_from("<I", raw, 0x10)[0]
        count = struct.unpack_from("<III", raw, tbl)[2]
        return [struct.unpack_from("<III", raw, tbl + i * 12) for i in range(count)]

    old = decompress((ZONE / "romfs" / "www" / "included_html" / "3dbanner_JP.nwcla").read_bytes())
    new = decompress((built / "www" / "included_html" / "3dbanner_JP.nwcla").read_bytes())
    assert len(old) == len(new) and entries(old) == entries(new)       # 오프셋·길이 그대로(텍스처 정렬 유지)
    a, b = read_darc(old), read_darc(new)
    assert [k for k in a if a[k] != b[k]] == ["timg/zone_rogo_J.bclim"]
    logo_old, logo_new = a["timg/zone_rogo_J.bclim"], b["timg/zone_rogo_J.bclim"]
    assert bclim_info(logo_old) == bclim_info(logo_new) and logo_old[-0x28:] == logo_new[-0x28:]


def test_pictures_keep_size_and_format(built):
    from PIL import Image

    html = ZONE / "romfs" / "www" / "included_html"
    pairs = {
        "offline_mode/OFFLINE_JP/ko/offline_mode.gif": "offline_mode/OFFLINE_JP/ja/offline_mode.gif",
        "boss_page/BOSS_JP/ja/images/info.jpg": "boss_page/BOSS_JP/ja/images/info.jpg",
        "boss_page/BOSS_JP/ja/images/info_top.jpg": "boss_page/BOSS_JP/ja/images/info_top.jpg",
        "boss_page/BOSS_JP/ja/images/no_content.jpg": "boss_page/BOSS_JP/ja/images/no_content.jpg",
        "boss_page/BOSS_JP/ja/images/info_content.jpg": "boss_page/BOSS_JP/ja/images/info_content.jpg",
    }
    for new, old in pairs.items():
        a = Image.open(html / old)
        b = Image.open(io.BytesIO((built / "www" / "included_html" / new).read_bytes()))
        assert (a.size, a.format) == (b.size, b.format), new
        assert "progressive" not in b.info, new
    for name in ("offline_mode.html", "offline_mode_top.html"):
        assert (built / "www/included_html/offline_mode/OFFLINE_JP/ko" / name).read_bytes() == \
            (html / "offline_mode/OFFLINE_JP/ja" / name).read_bytes()


def test_no_code_patch(built):
    assert not list(built.parent.glob("code.*"))
