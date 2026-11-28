"""HOME 메뉴 테마숍 패치(S1~S3)를 unicorn으로 실행해 한국 본체에서 만들어지는 SpotPass 주소와 프로그램 ID를 확인한다.

FUN_001FB320(작업 객체, 종류, ?, 번호)이 주소를 만드는 snprintf 래퍼(FUN_001FB224)를 부르는 순간까지 실행하고,
서식 문자열과 인자로 주소를 다시 만들어 본다. 지역(FUN_002320BC)은 5(한국), 본체 국가 번호는 136(KR),
본체 언어 번호(FUN_0021DD2C)는 7(ko)로 둔다. 원본이 없으면 건너뛴다.
"""
import re
import struct
import tempfile
from pathlib import Path

import pytest

from k3ee.build import build_code_patch
from k3ee.paths import EXTRACTED

ROOT = Path(__file__).resolve().parents[1]
CODE = EXTRACTED / "kor/000400300000A902_v15361/exefs/code.bin"
PATCH = ROOT / "modules/home-menu/patch/code.s"
BASE = 0x100000
OBJ = 0x08000000
STACK = 0x08100000
RETURN = 0x08200000
COUNTRY = 0x32D6B8           # 본체 국가 번호(u16)
REGION_FN = 0x2320BC
LANG_FN = 0x21DD2C
SNPRINTF = 0x1FB224
URL_FN = 0x1FB320
PROGRAM_FN = 0x1FB8AC

unicorn = pytest.importorskip("unicorn")
pytestmark = pytest.mark.skipif(not CODE.exists(), reason="한국판 HOME 메뉴 원본을 풀어 두지 않음")


@pytest.fixture(autouse=True)
def _quiet_faulthandler():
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


def build(**options) -> bytes:
    """code.s의 OPT_* 값을 바꿔 빌드한 뒤 원본에 입힌 code.bin"""
    text = PATCH.read_text(encoding="utf-8")
    for name, value in options.items():
        text, n = re.subn(rf"^{name}(\s+)equ \d+", rf"{name}\g<1>equ {value}", text, flags=re.M)
        assert n == 1, name
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "code.s"
        src.write_text(text, encoding="utf-8")
        out = Path(tmp) / "code.ips"
        build_code_patch(CODE, src, out)
        return apply_ips(CODE.read_bytes(), out.read_bytes())


@pytest.fixture(scope="module")
def patched():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "code.ips"
        build_code_patch(CODE, PATCH, out)
        return apply_ips(CODE.read_bytes(), out.read_bytes())


@pytest.fixture(scope="module")
def patched_list():
    """S4(판매 목록 질의)까지 켠 판"""
    return build(OPT_THEME_SHOP_LIST=1)


def machine(code: bytes):
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
    size = (len(code) + 0xFFF) & ~0xFFF
    uc.mem_map(BASE, size)
    uc.mem_write(BASE, code)
    for addr in (OBJ, STACK - 0x10000, RETURN):
        uc.mem_map(addr, 0x10000)
    uc.mem_write(COUNTRY, struct.pack("<H", 136))
    regs = unicorn.arm_const

    def fake(value):
        def hook(uc, address, size, _):
            uc.reg_write(regs.UC_ARM_REG_R0, value)
            uc.reg_write(regs.UC_ARM_REG_PC, uc.reg_read(regs.UC_ARM_REG_LR))
        return hook

    uc.hook_add(unicorn.UC_HOOK_CODE, fake(5), begin=REGION_FN, end=REGION_FN)
    uc.hook_add(unicorn.UC_HOOK_CODE, fake(7), begin=LANG_FN, end=LANG_FN)
    uc.reg_write(regs.UC_ARM_REG_SP, STACK - 0x100)
    uc.reg_write(regs.UC_ARM_REG_LR, RETURN)
    return uc, regs


def cstr(uc, addr: int) -> str:
    return bytes(uc.mem_read(addr, 0x80)).split(b"\0", 1)[0].decode("ascii")


def url_for(code: bytes, kind: int, number: int = 73) -> str:
    """kind: 0 thmnews, 1 thmtop, 2 thmlist, 3 thmdtls"""
    uc, regs = machine(code)
    seen = {}

    def on_snprintf(uc, address, size, _):
        sp = uc.reg_read(regs.UC_ARM_REG_SP)
        args = [uc.reg_read(regs.UC_ARM_REG_R3)] + list(struct.unpack("<3I", uc.mem_read(sp, 12)))
        seen["fmt"] = cstr(uc, uc.reg_read(regs.UC_ARM_REG_R2))
        seen["args"] = args
        uc.emu_stop()

    uc.hook_add(unicorn.UC_HOOK_CODE, on_snprintf, begin=SNPRINTF, end=SNPRINTF)
    uc.reg_write(regs.UC_ARM_REG_R0, OBJ)
    uc.reg_write(regs.UC_ARM_REG_R1, kind)
    uc.reg_write(regs.UC_ARM_REG_R2, 0)
    uc.reg_write(regs.UC_ARM_REG_R3, number)
    uc.emu_start(URL_FN, RETURN, count=400)
    assert "fmt" in seen, "snprintf까지 가지 못함"
    args = iter(seen["args"])

    def fill(m):
        value = next(args)
        return cstr(uc, value) if m.group(1) == "s" else f"{value:{m.group(0)[1:-1]}d}"

    return re.sub(r"%(?:0?\d*)([sud])", fill, seen["fmt"])


def program_id(code: bytes) -> int:
    uc, regs = machine(code)
    uc.emu_start(PROGRAM_FN, RETURN, count=100)
    return uc.reg_read(regs.UC_ARM_REG_R1) << 32 | uc.reg_read(regs.UC_ARM_REG_R0)


NSA = "https://npdl.cdn.nintendowifi.net/p01/nsa/"


@pytest.mark.parametrize("kind, expected", [
    (1, "YapN7dMun6U6CVPx/thmtop/US/en/top"),
    (0, "YapN7dMun6U6CVPx/thmnews/en/news"),
    (2, "YapN7dMun6U6CVPx/thmlist/US/en/73"),
    (3, "YapN7dMun6U6CVPx/thmdtls/US/en/00000073"),
])
def test_korea_uses_usa_theme_shop(patched, kind, expected):
    assert url_for(patched, kind) == NSA + expected


@pytest.mark.parametrize("kind, expected", [
    (1, "/thmtop/KR/ko/top"),
    (3, "/thmdtls/KR/ko/00000073"),
])
def test_original_korea_has_empty_app_id(kind, expected):
    assert url_for(CODE.read_bytes(), kind) == NSA + expected


def test_program_id(patched):
    assert program_id(patched) == 0x000400100002CD00          # 미국 테마숍
    assert program_id(CODE.read_bytes()) == 0x000400100002CC00  # 원본 한국 = 일본 칸


# ── S4: 판매 목록(filelist) 주소 ──
FILELIST_FN = 0x171F34
FILELIST_SNPRINTF = 0x215FB8
FILELIST_CALLERS = (0x2445AC, 0x2448C4)   # 두 호출처에서 작업 이름을 r2로 읽는 ldr


def u32(code: bytes, addr: int) -> int:
    return struct.unpack_from("<I", code, addr - BASE)[0]


def ldr_target(code: bytes, addr: int) -> int:
    """ldr rX, [pc, #imm]가 읽는 값"""
    word = u32(code, addr)
    assert word & 0x0F7F0000 == 0x051F0000, hex(word)
    imm = word & 0xFFF
    return u32(code, addr + 8 + (imm if word >> 23 & 1 else -imm))


def code_str(code: bytes, addr: int) -> str:
    off = addr - BASE
    return code[off:code.index(b"\0", off)].decode("ascii")


def filelist_url(code: bytes, caller: int) -> str:
    """FUN_00171F34(작업 객체, 앱 ID, 작업 이름, …)이 주소를 만드는 snprintf까지 실행한다."""
    uc, regs = machine(code)
    seen = {}

    def on_snprintf(uc, address, size, _):
        sp = uc.reg_read(regs.UC_ARM_REG_SP)
        app, task = struct.unpack("<2I", uc.mem_read(sp, 8))
        fmt = cstr(uc, uc.reg_read(regs.UC_ARM_REG_R2))
        seen["url"] = fmt.replace("%s", "{}", 3).format(cstr(uc, uc.reg_read(regs.UC_ARM_REG_R3)), cstr(uc, app), cstr(uc, task))
        uc.emu_stop()

    uc.hook_add(unicorn.UC_HOOK_CODE, on_snprintf, begin=FILELIST_SNPRINTF, end=FILELIST_SNPRINTF)
    uc.mem_write(OBJ + 0x18, struct.pack("<I", 1))        # 작업 객체가 준비됨
    sp = STACK - 0x2000
    uc.reg_write(regs.UC_ARM_REG_SP, sp)
    uc.mem_write(sp, bytes(0x40))
    uc.reg_write(regs.UC_ARM_REG_R0, OBJ)
    uc.reg_write(regs.UC_ARM_REG_R1, 0x314AC4)            # 미국 앱 ID(S1 뒤 한국 본체가 넘기는 값)
    uc.reg_write(regs.UC_ARM_REG_R2, ldr_target(code, caller))
    uc.reg_write(regs.UC_ARM_REG_R3, 0)
    uc.emu_start(FILELIST_FN, RETURN, count=300)
    assert "url" in seen, "snprintf까지 가지 못함"
    return seen["url"]


FILELIST = "https://npfl.c.app.nintendowifi.net/p01/filelist/YapN7dMun6U6CVPx/"


@pytest.mark.parametrize("caller", FILELIST_CALLERS)
def test_filelist_query_is_usa(patched_list, caller):
    assert filelist_url(patched_list, caller) == FILELIST + "thmdtls?c=US&l=en"
    assert filelist_url(CODE.read_bytes(), caller) == FILELIST + "thmdtls"   # 원본: c·l은 BOSS가 KR·ko로 붙임


@pytest.mark.parametrize("caller", FILELIST_CALLERS)
def test_filelist_default_is_stock(patched, caller):
    """S4는 기본으로 끈다(T15 3차): 판매 목록 요청은 순정 그대로"""
    assert filelist_url(patched, caller) == FILELIST + "thmdtls"
    assert u32(patched, 0x1722C8) == 0xE3A01007


def test_filelist_country_language_flags_off(patched_list):
    assert u32(CODE.read_bytes(), 0x1722C8) == 0xE3A01007      # mov r1, #7
    assert u32(patched_list, 0x1722C8) == 0xE3A01004           # mov r1, #4 (c·l 끔)


def test_task_name_literal_untouched(patched_list):
    """0x2449D4는 같은 리터럴을 작업 이름으로 쓴다. 리터럴은 그대로 "thmdtls"여야 한다."""
    assert code_str(patched_list, ldr_target(patched_list, 0x2449D4)) == "thmdtls"
    assert code_str(patched_list, 0x314AEC) == ""              # 다음 칸(빈 문자열)을 넘지 않음
