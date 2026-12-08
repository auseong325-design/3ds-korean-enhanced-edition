"""e숍 애플릿(mint) 한국판: 빈 문구를 코드에 넣은 한국어로 채우는 훅을 순정 호출 조건으로 실행한다(docs/TESTING.md T69)."""

import struct

import pytest
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn import arm_const as reg

from k3ee import mint_text
from k3ee.build import BuildError, build_fragments, find_extracted, module_meta
from k3ee.ips import apply_ips, ips_ranges
from k3ee.msbt import encode_text
from k3ee.paths import ROOT

MODULE = ROOT / "modules/mint"
LOOKUP = 0x1221F4          # 순정 문구 찾기(메시지 객체, 레이블)
TAIL_CALL = 0x186A90       # 그것을 부르는 유일한 곳(레이블로 문구를 찾는 함수 0x186A84의 끝)
BASE = 0x100000
LABEL_AT = 0x3F0000
STOCK_TEXT_AT = 0x3F1000
RETURN_TO = 0x3FF000


@pytest.fixture(scope="module")
def binaries():
    meta = module_meta(MODULE)
    try:
        root = find_extracted(meta["title_id"], meta["version"])
    except BuildError:
        pytest.skip("mint 한국판 원본을 풀어 두지 않음")
    stock = (root / "exefs/code.bin").read_bytes()
    fragments = build_fragments(MODULE)
    assert len(fragments) == 1
    patch = next(iter(fragments.values()))
    return stock, apply_ips(stock, patch), patch, (root / "exheader.bin").read_bytes()


@pytest.fixture(autouse=True)
def unicorn_memory():
    import faulthandler

    was_enabled = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if was_enabled:
        faulthandler.enable()


def _branch_target(code: bytes, at: int) -> int | None:
    word = struct.unpack_from("<I", code, at - BASE)[0]
    if (word >> 25) & 0b111 != 0b101:
        return None
    offset = word & 0xFFFFFF
    if offset & 0x800000:
        offset -= 1 << 24
    return at + 8 + offset * 4


def _text_size(exheader: bytes) -> int:
    return struct.unpack_from("<I", exheader, 0x18)[0]


def test_stock_lookup_has_a_single_caller(binaries):
    stock, _, _, exheader = binaries
    callers = [BASE + i for i in range(0, _text_size(exheader), 4) if _branch_target(stock, BASE + i) == LOOKUP]
    assert callers == [TAIL_CALL]
    # 함수 포인터로 부르는 길도 없다(주소 낱말이 코드 어디에도 없다)
    assert struct.pack("<I", LOOKUP) not in stock


def test_patch_touches_only_the_tail_call_and_padding(binaries):
    _, _, patch, exheader = binaries
    text_end = BASE + _text_size(exheader)
    ro_address, _, ro_size = struct.unpack_from("<III", exheader, 0x20)
    for start, end in ips_ranges(patch):
        a, b = BASE + start, BASE + end
        assert TAIL_CALL <= a < b <= TAIL_CALL + 4 or text_end <= a < b <= 0x202000 \
            or ro_address + ro_size <= a < b <= 0x213000, hex(a)


def _run(code: bytes, label: bytes | None, stock_result: str | None) -> int:
    """패치한 0x186A90부터 실행한다. 순정 찾기(0x1221F4)는 stock_result를 돌려주는 가짜로 바꾼다(None이면 0)."""
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(BASE, 0x300000)
    uc.mem_write(BASE, code)
    uc.reg_write(reg.UC_ARM_REG_SP, 0x3FE000)
    uc.reg_write(reg.UC_ARM_REG_LR, RETURN_TO)
    uc.reg_write(reg.UC_ARM_REG_R0, 0x3F8000)        # 메시지 객체(가짜 찾기가 읽지 않는다)
    if label is not None:
        uc.mem_write(LABEL_AT, label + b"\0")
    uc.reg_write(reg.UC_ARM_REG_R1, LABEL_AT if label is not None else 0)
    if stock_result is not None:
        uc.mem_write(STOCK_TEXT_AT, encode_text(stock_result))

    def fake_lookup(cpu, _pc, _size, _data):
        assert cpu.reg_read(reg.UC_ARM_REG_R1) == (LABEL_AT if label is not None else 0)
        cpu.reg_write(reg.UC_ARM_REG_R0, STOCK_TEXT_AT if stock_result is not None else 0)
        cpu.reg_write(reg.UC_ARM_REG_PC, cpu.reg_read(reg.UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, fake_lookup, begin=LOOKUP, end=LOOKUP)
    uc.emu_start(TAIL_CALL, RETURN_TO, count=20000)
    assert uc.reg_read(reg.UC_ARM_REG_SP) == 0x3FE000
    return uc.reg_read(reg.UC_ARM_REG_R0)


@pytest.mark.parametrize("label", list(mint_text.texts()))
def test_empty_korean_text_is_filled_from_code(binaries, label):
    _, patched, _, _ = binaries
    address = _run(patched, label.encode(), "")
    assert 0x212820 <= address < 0x213000
    want = encode_text(mint_text.texts()[label])
    assert patched[address - BASE:address - BASE + len(want)] == want


@pytest.mark.parametrize("label,stock,expect_stock", [
    ("CommonSignIn_01_06", "비밀번호 저장", True),     # 정발 문구가 있으면 그대로
    ("CommonBtn_02_02", "이미 있는 글", True),        # 표에 있어도 정발이 비어 있지 않으면 그대로
    ("Charge_txt08_01", "", True),                   # 표에 없는 빈 문구는 그대로(빈 채)
    ("CommonBtn_02_0", "", True),                    # 앞부분만 같은 레이블
    ("CommonBtn_02_022", "", True),                  # 뒤가 더 긴 레이블
])
def test_other_labels_keep_the_stock_result(binaries, label, stock, expect_stock):
    _, patched, _, _ = binaries
    assert _run(patched, label.encode(), stock) == STOCK_TEXT_AT


def test_missing_label_or_null_label(binaries):
    _, patched, _, _ = binaries
    assert _run(patched, b"NoSuchLabel_00", None) == 0
    assert _run(patched, None, None) == 0
    address = _run(patched, b"CommonBtn_02_02", None)
    assert 0x212820 <= address < 0x213000


def test_table_in_code_matches_the_translation(binaries):
    _, patched, _, _ = binaries
    target = _branch_target(patched, TAIL_CALL)
    assert target is not None and 0x2018A8 <= target < 0x202000
    table = mint_text.texts()
    # 표의 첫 항목 자리: 훅 코드의 `add r6, pc, #imm`에서 읽는다
    found = {}
    for at in range(target, target + 0x100, 4):
        word = struct.unpack_from("<I", patched, at - BASE)[0]
        if word & 0xFFFFF000 == 0xE28F6000:
            rot, imm = (word >> 8) & 0xF, word & 0xFF
            entry = at + 8 + ((imm >> (2 * rot)) | (imm << (32 - 2 * rot))) % (1 << 32)
            while True:
                label_at, text_at = struct.unpack_from("<II", patched, entry - BASE)
                if label_at == 0:
                    break
                end = patched.index(b"\0", label_at - BASE)
                found[patched[label_at - BASE:end].decode()] = text_at
                entry += 8
            break
    assert list(found) == list(table)
    for label, text_at in found.items():
        want = encode_text(table[label])
        assert patched[text_at - BASE:text_at - BASE + len(want)] == want
