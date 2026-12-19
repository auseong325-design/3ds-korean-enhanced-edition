"""광장 후기 실행부의 권한 표시 처리(modules/plaza/rights.c, install_rights_hook, replace_code).

순정 AM은 추가 콘텐츠 목록의 ｢구입함｣ 표시를 첫 티켓으로만 채운다(docs/TESTING.md T112). 설치된 항목에 그 표시를 더하는
코드를 실제로 컴파일해 unicorn에서 돌리고(WSL devkitARM 필요), 실행부에 거는 자리를 찾는 부분은 만든 코드로 본다.
"""
import hashlib
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from k3ee.plaza_cia import replace_code
from k3ee.plaza_port import (AM_FIND_HEADER, AM_LIST_HEADER, TEXT_SIZE, compile_rights, install_rights_hook,
                             rights_hook_sites)

ROOT = Path(__file__).resolve().parents[1]
BASE = 0x100000
CAVE = 0x00ED3BB0
LIST_STUB, FIND_STUB = 0x00160D48, 0x001730D4
PUSH, BX_LR, NOP = 0xE92D407F, 0xE12FFF1E, 0xE1A00000


def _have_devkitarm():
    if not shutil.which("wsl"):
        return False
    probe = subprocess.run(["wsl", "-d", "Ubuntu", "--", "test", "-x",
                            "/opt/devkitpro/devkitARM/bin/arm-none-eabi-gcc"], capture_output=True)
    return probe.returncode == 0


needs_devkitarm = pytest.mark.skipif(not _have_devkitarm(), reason="WSL devkitARM 없음")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return compile_rights(ROOT / "modules/plaza", tmp_path_factory.mktemp("rights"), CAVE, LIST_STUB, FIND_STUB)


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


def info(index: int, flags: int) -> bytes:
    return struct.pack("<HHIQB7x", index, 0, 0x100 + index, 0x1000 * (index + 1), flags)


BUF, COUNT_AT, INDICES, STACK, STOP = 0x10001000, 0x10000100, 0x10000200, 0x1000F000, 0x10000010
TITLE = 0x0004008C00027800


def run(built, entry: str, flags: list[int], *, asked: int, result: int = 0, reported: int | None = None, offset: int = 1):
    """entry를 부르고 (돌려준 값, 버퍼의 표시들, IPC 함수가 받은 인자)를 돌려준다. IPC 함수는 flags대로 버퍼를 채운다."""
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8,
                                   UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_SP)

    blob, symbols = built
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x00ED3000, 0x2000)
    uc.mem_write(CAVE, blob)
    for stub in (LIST_STUB, FIND_STUB):
        uc.mem_map(stub & ~0xFFF, 0x1000)
        uc.mem_write(stub, struct.pack("<I", BX_LR))
    uc.mem_map(0x10000000, 0x10000)
    canary = b"\xA5" * 0x18
    uc.mem_write(BUF, b"\xEE" * 0x18 * len(flags) + canary)
    seen = {}

    def stub(uc, address, _size, _user):
        if address not in (LIST_STUB, FIND_STUB):
            return
        regs = [uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        sp = uc.reg_read(UC_ARM_REG_SP)
        stack = struct.unpack("<3I", uc.mem_read(sp, 12))
        seen.update(address=address, regs=regs, stack=stack, aligned=sp % 8 == 0)
        out = regs[1] if address == LIST_STUB else regs[0]
        uc.mem_write(out, b"".join(info(i + offset, f) for i, f in enumerate(flags)))
        if address == LIST_STUB and result >= 0:
            uc.mem_write(regs[0], struct.pack("<I", len(flags) if reported is None else reported))
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        for scratch in (UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3):      # 부른 쪽이 믿으면 안 되는 레지스터
            uc.reg_write(scratch, 0xDEAD0000)

    uc.hook_add(UC_HOOK_CODE, stub)
    saved = (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
             UC_ARM_REG_R10, UC_ARM_REG_R11)
    for k, reg in enumerate(saved):
        uc.reg_write(reg, 0xC0DE0000 + k)
    uc.mem_write(COUNT_AT, struct.pack("<I", 0x77777777))
    if entry == "plaza_list_rights":
        args = (COUNT_AT, BUF, asked, 1)
        uc.mem_write(STACK, struct.pack("<QI", TITLE, offset))
    else:
        args = (BUF, 1, TITLE & 0xFFFFFFFF, TITLE >> 32)
        uc.mem_write(STACK, struct.pack("<II", INDICES, asked))
    for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
        uc.reg_write(reg, value)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, STOP)
    uc.emu_start(symbols[entry], STOP, count=20000)
    assert uc.reg_read(UC_ARM_REG_SP) == STACK
    assert [uc.reg_read(reg) for reg in saved] == [0xC0DE0000 + k for k in range(8)]
    assert bytes(uc.mem_read(BUF + 0x18 * len(flags), 0x18)) == canary
    raw = bytes(uc.mem_read(BUF, 0x18 * len(flags)))
    for i, flag in enumerate(flags):       # 표시 말고는 건드리지 않는다
        want = bytearray(info(i + offset, flag))
        got = bytearray(raw[i * 0x18:(i + 1) * 0x18])
        want[0x10] = got[0x10] = 0
        assert got == want
    value = uc.reg_read(UC_ARM_REG_R0)
    return value - (1 << 32) if value >> 31 else value, [raw[i * 0x18 + 0x10] for i in range(len(flags))], seen


@needs_devkitarm
def test_list_marks_installed_contents_as_owned(built):
    # 실기에서 다른 티켓이 먼저 있을 때의 모습: 12개가 모두 설치됨(1)인데 구입함(2)은 없다
    result, flags, seen = run(built, "plaza_list_rights", [1] * 12, asked=100)
    assert result == 0 and flags == [3] * 12
    assert seen["address"] == LIST_STUB and seen["aligned"]
    assert seen["regs"] == [COUNT_AT, BUF, 100, 1] and seen["stack"] == (TITLE & 0xFFFFFFFF, TITLE >> 32, 1)


@needs_devkitarm
def test_list_leaves_missing_contents_and_other_bits_alone(built):
    result, flags, _ = run(built, "plaza_list_rights", [1, 0, 3, 2, 0x81, 0x80], asked=100)
    assert result == 0 and flags == [3, 0, 3, 2, 0x83, 0x80]


@needs_devkitarm
def test_list_failure_and_overlong_count_do_not_touch_the_buffer(built):
    result, flags, _ = run(built, "plaza_list_rights", [1, 1, 1], asked=3, result=-0x375F7C06)
    assert result == -0x375F7C06 and flags == [1, 1, 1]
    # 돌려받은 개수가 요청보다 커도 요청한 만큼만 본다(run이 버퍼 뒤의 표지를 확인한다)
    result, flags, _ = run(built, "plaza_list_rights", [1, 1, 1], asked=3, reported=9)
    assert result == 0 and flags == [3, 3, 3]
    result, flags, _ = run(built, "plaza_list_rights", [1, 1, 1], asked=3, reported=1)
    assert result == 0 and flags == [3, 1, 1]


@needs_devkitarm
def test_find_marks_installed_contents_as_owned(built):
    result, flags, seen = run(built, "plaza_find_rights", [1], asked=1, offset=8)
    assert result == 0 and flags == [3]
    assert seen["address"] == FIND_STUB and seen["aligned"]
    assert seen["regs"] == [BUF, 1, TITLE & 0xFFFFFFFF, TITLE >> 32] and seen["stack"][:2] == (INDICES, 1)
    result, flags, _ = run(built, "plaza_find_rights", [0, 1, 2, 3], asked=4)
    assert result == 0 and flags == [0, 3, 2, 3]
    result, flags, _ = run(built, "plaza_find_rights", [1, 1], asked=2, result=-1)
    assert result == -1 and flags == [1, 1]


def _stub(header: int) -> list[int]:
    """광장 실행부의 IPC 함수처럼 생긴 것: push, 리터럴을 읽는 ldr, 돌아가기, 리터럴."""
    return [PUSH, 0xE59F0004, NOP, BX_LR, header]          # ldr r0, [pc, #4] → 네 번째 낱말


def _bl(at: int, target: int) -> int:
    return 0xEB000000 | (((target - (at + 8)) >> 2) & 0xFFFFFF)


def _program(*, extra: list[tuple[int, int]] = (), pages: int = 2, text: int = 0x1100):
    """(코드, 실행 헤더, 자리). 0x100에 목록 함수, 0x200에 찾기 함수, 0x300·0x304에 그 호출."""
    words = [NOP] * (pages * 0x400)
    words[0x40:0x45] = _stub(AM_LIST_HEADER)
    words[0x80:0x85] = _stub(AM_FIND_HEADER)
    words[0xC0] = _bl(BASE + 0x300, BASE + 0x100)
    words[0xC1] = _bl(BASE + 0x304, BASE + 0x200)
    for at, word in extra:
        words[at // 4] = word
    code = bytearray(struct.pack(f"<{len(words)}I", *words))
    code[text:] = bytes(len(code) - text)
    header = bytearray(0x800)
    struct.pack_into("<III", header, 0x10, BASE, pages, text)
    return bytes(code), bytes(header)


def _fake_blob(address, list_stub, find_stub):
    assert (list_stub, find_stub) == (BASE + 0x100, BASE + 0x200)
    return b"\x11" * 40, {"plaza_list_rights": address + 8, "plaza_find_rights": address + 24}


def test_install_redirects_the_two_calls_into_the_cave():
    code, header = _program()
    assert rights_hook_sites(code) == {"list_stub": BASE + 0x100, "find_stub": BASE + 0x200,
                                       "list_call": BASE + 0x300, "find_call": BASE + 0x304}
    patched, new_header, report = install_rights_hook(code, header, _fake_blob)
    cave = 0x1100
    assert patched[cave:cave + 40] == b"\x11" * 40 and not any(patched[cave + 40:])
    assert struct.unpack_from("<I", patched, 0x300)[0] == _bl(BASE + 0x300, BASE + cave + 8)
    assert struct.unpack_from("<I", patched, 0x304)[0] == _bl(BASE + 0x304, BASE + cave + 24)
    assert struct.unpack_from("<I", new_header, TEXT_SIZE)[0] == cave + 40
    assert report["cave"] == hex(BASE + cave) and report["free"] == 0x2000 - cave - 40
    # 호출 두 낱말, 빈 공간, .text 크기 말고는 그대로다
    same = bytearray(patched)
    same[0x300:0x308] = code[0x300:0x308]
    same[cave:cave + 40] = bytes(40)
    assert bytes(same) == code and new_header[:TEXT_SIZE] == header[:TEXT_SIZE] and new_header[TEXT_SIZE + 4:] == header[TEXT_SIZE + 4:]


def test_install_starts_after_unaligned_text_and_checks_room():
    code, header = _program(text=0x1FAA)                    # 빈 공간은 0x1FB0부터 0x50바이트
    patched, new_header, report = install_rights_hook(code, header, _fake_blob)
    assert report["cave"] == hex(BASE + 0x1FB0) and struct.unpack_from("<I", new_header, TEXT_SIZE)[0] == 0x1FB0 + 40
    code, header = _program(text=0x1FE0)                    # 0x20바이트뿐
    with pytest.raises(ValueError, match="빈 공간"):
        install_rights_hook(code, header, _fake_blob)


@pytest.mark.parametrize("extra, message", [
    ([(0x400, AM_LIST_HEADER)], "하나로 정하지 못함"),                       # 같은 머리값이 두 곳
    ([(0x400, _bl(BASE + 0x400, BASE + 0x100))], "부르는 곳을 하나로"),      # 목록 함수를 부르는 곳이 둘
    ([(0x300, 0xEA000000 | ((BASE + 0x100 - (BASE + 0x300 + 8)) >> 2) & 0xFFFFFF)], "부르는 곳을 하나로"),   # bl이 아니라 b
    ([(0x400, BASE + 0x200)], "값으로 쥔 곳"),                               # 찾기 함수의 주소를 쥔 곳(함수 포인터)
    ([(0x100, NOP)], "함수의 시작"),                                         # push로 시작하지 않는다
    ([(0x104, NOP)], "함수의 시작"),                                         # 그 리터럴을 읽는 ldr가 없다
])
def test_install_refuses_code_it_does_not_recognise(extra, message):
    code, header = _program(extra=extra)
    with pytest.raises(ValueError, match=message):
        install_rights_hook(code, header, _fake_blob)


def _ncch(code: bytes, header: bytes) -> bytes:
    """암호화하지 않은 CXI의 뼈대: 머리, 실행 헤더, ExeFS(icon, .code), 뒤에 RomFS 자리."""
    exefs_header = bytearray(0x200)
    icon = b"\x33" * 0x300
    files = [("icon", icon), (".code", code)]
    body = bytearray()
    for i, (name, data) in enumerate(files):
        body += bytes(-len(body) % 0x200)
        struct.pack_into("<8sII", exefs_header, 0x10 * i, name.encode(), len(body), len(data))
        exefs_header[0x1E0 - 0x20 * i:0x200 - 0x20 * i] = hashlib.sha256(data).digest()
        body += data
    body += bytes(-len(body) % 0x200)
    exefs = bytes(exefs_header) + bytes(body)
    head = bytearray(0x200)
    head[0x100:0x104] = b"NCCH"
    head[0x18D], head[0x18F] = 0x02, 0x04
    struct.pack_into("<I", head, 0x180, 0x400)
    struct.pack_into("<III", head, 0x1A0, 0xA00 // 0x200, len(exefs) // 0x200, 1)
    head[0x160:0x180] = hashlib.sha256(header[:0x400]).digest()
    head[0x1C0:0x1E0] = hashlib.sha256(exefs[:0x200]).digest()
    return bytes(head) + header + exefs + b"\x44" * 0x400


def test_replace_code_rewrites_only_code_header_and_hashes():
    code, header = _program()
    ncch = _ncch(code, header)
    out, report = replace_code(ncch, lambda c, h: install_rights_hook(c, h, _fake_blob))
    exefs = 0xA00
    start = exefs + 0x200 + 0x400                                   # icon(0x300 → 0x400) 다음
    new_code, new_header = out[start:start + len(code)], out[0x200:0xA00]
    assert (new_code, new_header) == install_rights_hook(code, header, _fake_blob)[:2]
    assert out[exefs + 0x1C0:exefs + 0x1E0] == hashlib.sha256(new_code).digest()      # .code는 두 번째 파일
    assert out[exefs + 0x1E0:exefs + 0x200] == ncch[exefs + 0x1E0:exefs + 0x200]      # icon 해시는 그대로
    assert out[0x1C0:0x1E0] == hashlib.sha256(out[exefs:exefs + 0x200]).digest()
    assert out[0x160:0x180] == hashlib.sha256(new_header[:0x400]).digest()
    assert out[start + len(code):] == ncch[start + len(code):] and out[exefs + 0x200:start] == ncch[exefs + 0x200:start]
    assert report["list_call"] == hex(BASE + 0x300)


def test_replace_code_refuses_other_layouts():
    code, header = _program()
    ncch = bytearray(_ncch(code, header))
    with pytest.raises(ValueError, match="크기"):
        replace_code(bytes(ncch), lambda c, h: (c + b"\0", h, {}))
    broken = bytearray(ncch)
    broken[0xA00 + 0x200 + 0x400] ^= 1                                # .code가 해시와 다르다
    with pytest.raises(ValueError, match="해시"):
        replace_code(bytes(broken), lambda c, h: (c, h, {}))
    encrypted = bytearray(ncch)
    encrypted[0x18F] = 0
    with pytest.raises(ValueError, match="암호화하지 않은"):
        replace_code(bytes(encrypted), lambda c, h: (c, h, {}))
