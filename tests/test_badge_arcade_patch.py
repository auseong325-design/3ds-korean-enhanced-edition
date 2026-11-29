"""배지 뽑기 센터 코드 패치를 unicorn으로 실행해 본다(원본이 있을 때만).

2026-11-28 실기(T13 1차)에서 앞 판이 효과가 없었던 원인은 초기화 FUN_0033B460이 한국을 일본으로 바꿔 넣는 것이었다.
그래서 이제는 초기화부터 실행해(본체 지역·언어는 cfg 함수를 가로채 넣는다) 객체에 들어가는 값과 그 뒤의 언어 코드를 함께 본다.
"""
import json
import struct
import tempfile
from pathlib import Path

import pytest

from k3ee.build import build_code_patch
from k3ee.paths import EXTRACTED

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "modules" / "badge-arcade"
CODE = EXTRACTED / "usa/0004000E00153500_v5136/exefs/code.bin"
BASE = 0x100000
OBJ = 0x08000000
STACK = 0x08100000
RETURN = 0x08200000

INIT = 0x33B460              # 시스템 정보 객체 초기화
LANG_CODE = 0x25E1AC         # 언어 코드("JPja", "USen", …)
LOCALE_INDEX = 0x2572B8      # 지역·언어 → 자료 번호(0 일본, 1 일본, 2 미국, 3~7 유럽)
CFG_REGION = 0x12D338
CFG_LANGUAGE = 0x12C898
INIT_STUBS = (0x2AE254, 0x1A7218, 0x1A74AC, 0x12D2B4, 0x1A7C28)   # 초기화가 부르는 다른 함수(값을 쓰지 않음)

unicorn = pytest.importorskip("unicorn")
pytestmark = pytest.mark.skipif(not CODE.exists(), reason="배지 뽑기 센터 원본을 풀어 두지 않음")


@pytest.fixture(autouse=True)
def _quiet_faulthandler():
    """unicorn은 Windows에서 내부 예외로 메모리를 잡는데, faulthandler가 이를 치명 오류처럼 찍는다."""
    import faulthandler
    import sys

    was = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if was:
        faulthandler.enable(file=sys.__stderr__)


def apply_ips(code: bytes, ips: bytes) -> bytes:
    out = bytearray(code)
    pos = 5
    while ips[pos:pos + 3] != b"EOF":
        off = int.from_bytes(ips[pos:pos + 3], "big")
        size = int.from_bytes(ips[pos + 3:pos + 5], "big")
        pos += 5
        out[off:off + size] = ips[pos:pos + size]
        pos += size
    return bytes(out)


@pytest.fixture(scope="module")
def patched():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "code.ips"
        build_code_patch(CODE, MODULE / "patch/code.s", out)
        return apply_ips(CODE.read_bytes(), out.read_bytes())


def machine(code: bytes, region: int, language: int = 0):
    """cfg의 지역·언어를 가로챈 에뮬레이터"""
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
    size = (len(code) + 0xFFF) & ~0xFFF
    uc.mem_map(BASE, size)
    uc.mem_write(BASE, code)
    for addr in (OBJ, STACK - 0x10000, RETURN):
        uc.mem_map(addr, 0x10000)
    regs = unicorn.arm_const

    def returning(value):
        def hook(uc, address, size, _):
            if value is not None:
                uc.reg_write(regs.UC_ARM_REG_R0, value)
            uc.reg_write(regs.UC_ARM_REG_PC, uc.reg_read(regs.UC_ARM_REG_LR))
        return hook

    uc.hook_add(unicorn.UC_HOOK_CODE, returning(region), begin=CFG_REGION, end=CFG_REGION)
    uc.hook_add(unicorn.UC_HOOK_CODE, returning(language), begin=CFG_LANGUAGE, end=CFG_LANGUAGE)
    for stub in INIT_STUBS:
        uc.hook_add(unicorn.UC_HOOK_CODE, returning(None), begin=stub, end=stub)
    uc.reg_write(regs.UC_ARM_REG_SP, STACK - 0x100)
    uc.reg_write(regs.UC_ARM_REG_LR, RETURN)
    return uc, regs, size


def init(code: bytes, region: int, language: int) -> tuple[int, int]:
    """FUN_0033B460 실행 뒤 객체의 (지역, 언어)"""
    uc, regs, _ = machine(code, region, language)
    uc.reg_write(regs.UC_ARM_REG_R0, OBJ)
    uc.emu_start(INIT, RETURN, count=200)
    return tuple(uc.mem_read(OBJ + 0x11, 2))


def lang_code(code: bytes, cfg_region: int, obj_region: int, obj_language: int) -> bytes:
    uc, regs, size = machine(code, cfg_region)
    uc.mem_write(OBJ + 0x11, bytes((obj_region, obj_language)))
    uc.reg_write(regs.UC_ARM_REG_R0, OBJ)
    uc.emu_start(LANG_CODE, RETURN, count=200)
    r0 = uc.reg_read(regs.UC_ARM_REG_R0)
    return bytes(uc.mem_read(r0, 5)) if BASE <= r0 < BASE + size else b""


def locale_index(code: bytes, obj_region: int, obj_language: int) -> int:
    uc, regs, _ = machine(code, obj_region)
    uc.mem_write(OBJ + 0x11, bytes((obj_region, obj_language)))
    uc.reg_write(regs.UC_ARM_REG_R0, OBJ + 0x100)
    uc.reg_write(regs.UC_ARM_REG_R1, OBJ)
    uc.emu_start(LOCALE_INDEX, RETURN, count=50)
    return struct.unpack("<I", uc.mem_read(OBJ + 0x100, 4))[0]


# (본체 지역, 본체 언어) → 초기화 뒤 (지역, 언어). 언어 번호: 0 ja 1 en 2 fr 3 de 4 it 5 es 6 zh 7 ko 11 zh-TW
@pytest.mark.parametrize("cfg, expected", [
    ((5, 7), (1, 1)),     # 한국 → 미국·영어 자료(패치)
    ((0, 0), (0, 0)),     # 일본
    ((1, 1), (1, 1)),     # 미국
    ((1, 2), (1, 1)),     # 미국 프랑스어 → 순정도 영어로
    ((2, 3), (2, 3)),     # 유럽 독일어
    ((6, 11), (0, 0)),    # 대만: 순정 그대로(일본)
    ((4, 6), (0, 0)),     # 중국: 순정 그대로(일본)
])
def test_init_region(patched, cfg, expected):
    assert init(patched, *cfg) == expected


def test_original_init_turns_korea_into_japan():
    assert init(CODE.read_bytes(), 5, 7) == (0, 0)


@pytest.mark.parametrize("cfg_region, obj, expected", [
    (5, (1, 1), b"KRko\0"),   # 한국 본체(초기화 뒤 미국 칸) → 한국어 폴더
    (1, (1, 1), b"USen\0"),
    (0, (0, 0), b"JPja\0"),
    (2, (2, 1), b"EUen\0"),
])
def test_language_code(patched, cfg_region, obj, expected):
    assert lang_code(patched, cfg_region, *obj) == expected


def test_original_korea_language_is_japanese():
    region, language = init(CODE.read_bytes(), 5, 7)
    assert lang_code(CODE.read_bytes(), 5, region, language) == b"JPja\0"


def test_korea_uses_usa_data(patched):
    """초기화 → 자료 번호: 한국은 2(미국), 원본은 1(일본 본체와 같은 일본 자료 — T13 1차 실기 화면과 일치)"""
    assert locale_index(patched, *init(patched, 5, 7)) == 2
    original = CODE.read_bytes()
    assert locale_index(original, *init(original, 5, 7)) == 1


def test_module_lists_korean_message_folders():
    meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    files = [entry["file"] for entry in meta["sarc"]]
    assert all("/KRko/" in f for f in files)


def test_eula_version_check_always_passes(patched):
    """A3: 약관 판 비교의 "낮으면 0"이 1이 된다(원본 movlo r0, #0)."""
    at = 0x2AE240 - BASE
    assert struct.unpack_from("<I", CODE.read_bytes(), at)[0] == 0x33A00000
    assert struct.unpack_from("<I", patched, at)[0] == 0x33A00001
