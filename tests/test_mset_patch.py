"""정발 본체 설정의 복원 코드를 순정 호출 조건으로 실행한다."""

import struct

import pytest
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn import arm_const as reg

from k3ee.build import BuildError, build_fragments, find_extracted
from k3ee.ips import apply_ips
from k3ee.mset_manual import SOURCES
from k3ee.paths import ROOT


@pytest.fixture(scope="module")
def binaries():
    title, version, _ = SOURCES["korean_base"]
    try:
        root = find_extracted(title, version)
    except BuildError:
        pytest.skip("본체 설정 원본을 풀어 두지 않음")
    stock = (root / "exefs/code.bin").read_bytes()
    fragments = build_fragments(ROOT / "modules/mset")
    return stock, {name: apply_ips(stock, patch) for name, patch in fragments.items()}


@pytest.fixture(autouse=True)
def unicorn_memory():
    import faulthandler

    was_enabled = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if was_enabled:
        faulthandler.enable()


def machine(code):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x100000, 0x300000)
    uc.mem_write(0x100000, code)
    uc.reg_write(reg.UC_ARM_REG_SP, 0x3FE000)
    uc.reg_write(reg.UC_ARM_REG_LR, 0x3FF000)
    return uc


def returns(uc, address, value=None, *, visits=None):
    def fake(cpu, pc, _size, _data):
        if visits is not None:
            visits.append((pc, cpu.reg_read(reg.UC_ARM_REG_R0)))
        if value is not None:
            cpu.reg_write(reg.UC_ARM_REG_R0, value)
        cpu.reg_write(reg.UC_ARM_REG_PC, cpu.reg_read(reg.UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, fake, begin=address, end=address)


@pytest.mark.parametrize("upper,lower,have,want,read_ok,result", [
    (0x40010, 0x2C000, 0x100, 0x103, True, 1),
    (0x40010, 0x2C000, 0x100, 0x103, False, 0),
    (0x40010, 0x2C000, 0x103, 0x103, True, 1),
    (0x40010, 0x22000, 0x100, 0x103, True, 0),
    (0x40010, 0x22000, 0x103, 0x103, True, 1),
    (0x40000, 0x2C000, 0x100, 0x103, True, 0),
])
def test_nnid_eula_is_limited_to_the_expected_title(binaries, upper, lower, have, want, read_ok, result):
    _stock, patched = binaries
    uc = machine(patched["nnid"])
    buffer = 0x3F0000
    returns(uc, 0x1D3164, buffer)
    returns(uc, 0x1A13D0, 0 if read_ok else 0x80000000)
    returns(uc, 0x1D1820)
    uc.mem_write(buffer + 0x202C, struct.pack("<H", want))
    uc.mem_write(0x2AFD00, struct.pack("<H", have))
    uc.reg_write(reg.UC_ARM_REG_R0, lower)
    uc.reg_write(reg.UC_ARM_REG_R1, upper)
    uc.emu_start(0x19C014, 0x3FF000, count=100)
    assert uc.reg_read(reg.UC_ARM_REG_PC) == 0x3FF000
    assert uc.reg_read(reg.UC_ARM_REG_R0) == result


@pytest.mark.parametrize("has_3d", [False, True])
def test_parental_rows_keep_model_specific_mapping(binaries, has_3d):
    stock, patched = binaries

    def rows(code, region):
        uc = machine(code)
        returns(uc, 0x1BE9E4, int(has_3d))
        uc.mem_write(0x297600, struct.pack("<I", region))
        result = []
        for index in range(12 if has_3d else 11):
            uc.reg_write(reg.UC_ARM_REG_R0, index)
            uc.reg_write(reg.UC_ARM_REG_LR, 0x3FF000)
            uc.emu_start(0x1962F4, 0x3FF000, count=100)
            result.append(uc.reg_read(reg.UC_ARM_REG_R0))
        return result

    expected = list(range(12))
    if not has_3d:
        expected.remove(3)
    assert rows(stock, 0) == expected
    assert rows(patched["miiverse-parental"], 5) == expected
    assert rows(stock, 5) != expected


@pytest.mark.parametrize("korean,calls", [(True, [0x232C7C, 0x193C70, 0x19F098]),
                                         (False, [0x193C70, 0x19F098])])
def test_raku_uses_the_japanese_initializer_in_the_korean_path(binaries, korean, calls):
    stock, patched = binaries
    uc = machine(patched["raku-raku"])
    entry = struct.unpack("<I", uc.mem_read(0x23177C, 4))[0] if korean else 0x231B28
    assert uc.mem_read(0x231778, 4) == stock[0x131778:0x13177C]
    visits = []
    for target in (0x232C7C, 0x193C70, 0x19F098):
        returns(uc, target, visits=visits)
    uc.emu_start(entry, 0x231B3C, count=20)
    assert uc.reg_read(reg.UC_ARM_REG_PC) == 0x231B3C
    assert [address for address, _ in visits] == calls
    # user_info 검색 호출을 마치면 원래 산술 명령으로 복귀한다.
    assert uc.mem_read(visits[-1][1], len(b"user_info\0")) == b"user_info\0"
