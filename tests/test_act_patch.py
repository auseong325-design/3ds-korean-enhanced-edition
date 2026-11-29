"""act 패치(modules/act): 계정 XML의 <language>만 한국어(7) → 영어(1)로 바뀌는지 unicorn으로 확인한다.

0x1167D0(Thumb)을 부르고, 안에서 부르는 두 함수(0x10EF70 언어 문자열 복사, 0x10EFF4 XML 요소 쓰기)를 가로채
0x10EF70에 넘어가는 언어 번호(r2)를 본다. 원본이 없으면 건너뛴다.
"""
import struct

import pytest

from k3ee.ips import apply_ips, ips_ranges, make_ips
from k3ee.paths import EXTRACTED

ACT = EXTRACTED / "common/0004013000003802_v9216"
XML_LANGUAGE, LANG_COPY, XML_WRITE = 0x1167D0, 0x10EF70, 0x10EFF4
TABLE_LOOKUP = 0x120EE0
NIMBUS_RANGE = (0x0E4F8, 0x0E56C)            # Nimbus의 act 패치가 고치는 자리(코드 기준 오프셋)
STOP, STACK, OBJ = 0x0FF00000, 0x0E000000, 0x0D000000

unicorn = pytest.importorskip("unicorn")
pytestmark = pytest.mark.skipif(not (ACT / "exefs/code.bin").exists(), reason="act 원본을 풀어 두지 않음")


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


@pytest.fixture(scope="module")
def built():
    from k3ee import sysmodule
    return sysmodule.build("act")


def language_passed(code: bytes, language: int) -> tuple[int, int]:
    """(0x10EF70에 넘어간 언어 번호, 함수가 돌려준 r0)."""
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP

    from k3ee.code2elf import parse_exheader
    cs = parse_exheader((ACT / "exheader.bin").read_bytes())
    total = (cs.data_addr + cs.data_pages * 0x1000 + cs.bss_size + 0xFFF) & ~0xFFF
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(cs.text_addr, total - cs.text_addr)
    uc.mem_write(cs.text_addr, code)
    for base in (STACK, STOP, OBJ):
        uc.mem_map(base, 0x100000)
    seen = {}

    def on_code(_uc, address, _size, _data):
        if address in (LANG_COPY, XML_WRITE):
            if address == LANG_COPY:
                seen["language"] = _uc.reg_read(UC_ARM_REG_R2)
            _uc.reg_write(UC_ARM_REG_R0, 0 if address == LANG_COPY else 1)
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.reg_write(UC_ARM_REG_SP, STACK + 0x80000)
    uc.reg_write(UC_ARM_REG_LR, STOP | 1)
    uc.reg_write(UC_ARM_REG_R0, OBJ)
    uc.reg_write(UC_ARM_REG_R1, language)
    uc.emu_start(XML_LANGUAGE | 1, STOP, count=2000)
    return seen["language"], uc.reg_read(UC_ARM_REG_R0)


def test_original_sends_korean_language_code(built):
    original, _, _ = built
    assert language_passed(original, 7) == (7, 0)


def test_patched_sends_english_only_instead_of_korean(built):
    original, ips, _ = built
    patched = apply_ips(original, ips)
    for language in range(12):
        expected = 1 if language == 7 else language
        assert language_passed(patched, language) == (expected, 0), language


def test_patch_leaves_the_shared_table_and_nimbus_area_alone(built):
    original, ips, _ = built
    patched = apply_ips(original, ips)
    table = struct.unpack_from("<I", original, TABLE_LOOKUP - 0x100000 + 0x10)[0]   # ldr r1, =0x12830C 의 값
    assert table == 0x12830C
    assert patched[0x2830C:0x2833C] == original[0x2830C:0x2833C]                   # 언어 표(헤더·약관 주소가 쓴다)
    for lo, hi in ips_ranges(ips):
        assert hi <= NIMBUS_RANGE[0] or lo >= NIMBUS_RANGE[1]


def test_merges_with_a_nimbus_style_act_patch(built, tmp_path):
    from k3ee import sysmodule
    original, ours, meta = built
    other = bytearray(original)
    other[NIMBUS_RANGE[0]:NIMBUS_RANGE[0] + 8] = bytes(range(1, 9))
    foreign = make_ips(original, bytes(other), merge_gap=0)
    target = tmp_path / meta["luma_path"]
    target.parent.mkdir(parents=True)
    target.write_bytes(foreign)
    assert sysmodule.deploy(tmp_path, original, ours, meta["luma_path"]) == "다른 프로젝트의 파일과 병합"
    merged = apply_ips(original, target.read_bytes())
    assert merged[NIMBUS_RANGE[0]:NIMBUS_RANGE[0] + 8] == bytes(range(1, 9))
    assert language_passed(merged, 7)[0] == 1
    assert sysmodule.state(tmp_path, meta["luma_path"]) == "올라가 있음(병합)"
    assert sysmodule.remove(tmp_path, meta["luma_path"]) == "내림" and target.read_bytes() == foreign
