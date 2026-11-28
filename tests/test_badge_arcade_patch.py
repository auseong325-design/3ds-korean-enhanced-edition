"""배지 뽑기 센터 코드 패치를 unicorn으로 실행해 지역별 언어 코드·언어 번호를 확인한다(원본이 있을 때만)."""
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


def run(code: bytes, entry: int, region: int, language: int = 1) -> tuple[int, bytes]:
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
    size = (len(code) + 0xFFF) & ~0xFFF
    uc.mem_map(BASE, size)
    uc.mem_write(BASE, code)
    for addr in (OBJ, STACK - 0x10000, RETURN):
        uc.mem_map(addr, 0x10000)
    uc.mem_write(OBJ + 0x11, bytes((region, language)))
    regs = unicorn.arm_const
    uc.reg_write(regs.UC_ARM_REG_R0, OBJ)
    uc.reg_write(regs.UC_ARM_REG_SP, STACK - 0x100)
    uc.reg_write(regs.UC_ARM_REG_LR, RETURN)
    uc.emu_start(entry, RETURN, count=200)
    r0 = uc.reg_read(regs.UC_ARM_REG_R0)
    text = bytes(uc.mem_read(r0, 5)) if BASE <= r0 < BASE + size else b""
    return r0, text


@pytest.mark.parametrize("region, expected", [(5, b"KRko\0"), (1, b"USen\0"), (0, b"JPja\0"), (2, b"EUen\0")])
def test_language_code_by_region(patched, region, expected):
    _, text = run(patched, 0x25E1AC, region)
    assert text == expected


def test_original_korea_falls_back_to_japanese():
    _, text = run(CODE.read_bytes(), 0x25E1AC, 5)
    assert text == b"JPja\0"


def test_module_lists_korean_message_folders():
    meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    files = [entry["file"] for entry in meta["sarc"]]
    assert all("/KRko/" in f for f in files)


def test_locale_index_for_korea_is_usa(patched):
    """FUN_002572B8(출력 포인터 r0, 시스템 정보 r1): 한국은 2(미국 자료)가 된다. 원본은 0(일본 자료)."""
    for code, expected in ((patched, 2), (CODE.read_bytes(), 0)):
        uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
        uc.mem_map(BASE, (len(code) + 0xFFF) & ~0xFFF)
        uc.mem_write(BASE, code)
        for addr in (OBJ, RETURN):
            uc.mem_map(addr, 0x10000)
        uc.mem_write(OBJ + 0x11, bytes((5, 7)))
        regs = unicorn.arm_const
        uc.reg_write(regs.UC_ARM_REG_R0, OBJ + 0x100)
        uc.reg_write(regs.UC_ARM_REG_R1, OBJ)
        uc.reg_write(regs.UC_ARM_REG_LR, RETURN)
        uc.emu_start(0x2572B8, RETURN, count=50)
        assert struct.unpack("<I", uc.mem_read(OBJ + 0x100, 4))[0] == expected
