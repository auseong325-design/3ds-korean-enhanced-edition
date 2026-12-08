"""전자 설명서가 어느 타이틀의 설명서를 여는지(k3ee.manual_route): 한국판 HOME 메뉴·설명서 보기·NS 코드를 unicorn으로 돌린 정적 근거.
원본(workspace/extracted)이 없으면 건너뛴다. 실기 확인된 광장(T17)이 업데이트 설명서를 쓰는 것을 모형이 그대로 내는지가 기준이다."""
from __future__ import annotations

import pytest

from k3ee import manual_route as mr

pytestmark = pytest.mark.skipif(not mr.available(), reason="HOME 메뉴·NS·설명서 보기 원본을 풀어 두지 않음")


@pytest.fixture(autouse=True)
def _quiet_faulthandler():
    """unicorn이 메모리를 잡을 때 Windows가 내는 처리된 예외를 faulthandler가 찍지 않게 한다(tests/test_flipnote.py와 같다)."""
    import faulthandler
    import sys

    was = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if was:
        faulthandler.enable(file=sys.stderr)


def test_home_menu_builds_the_home_manual_title_per_model():
    """HOME 메뉴 설정 → ｢HOME 메뉴 설명서｣: 표 0x1B번(고유 ID 0x2D7), New 3DS면 하위에 0x20000000을 더한다."""
    assert mr.home_system_app_id(mr.HOME_MANUAL_INDEX) == 0x2D7
    assert mr.home_manual_launch_title(True) == (0x000400102002D700, 0)
    assert mr.home_manual_launch_title(False) == (0x000400100002D700, 0)


def test_update_formulas_clear_the_new3ds_nibble():
    """HOME 메뉴(아이콘)와 NS의 업데이트 ID 식은 같고, 하위의 맨 위 니블을 지운다 — 이 프로젝트 CIA의 0004000E2002D700과 다르다."""
    for tid in (0x000400102002D700, 0x000400100002D700):
        assert mr.home_update_formula(tid) == mr.ns_update_formula(tid) == 0x0004000E0002D700
    assert mr.ns_update_formula(0x0004001000027800) == 0x0004000E00027800


def test_viewer_asks_ns_and_has_no_update_logic_of_its_own():
    info = mr.viewer_has_update_logic()
    assert not info["has_0004000E"] and hex(mr.VIEWER_LOCK_SPECIAL_CONTENT + 0x44) in info["lock_special_content_header_at"]


def test_viewer_opens_overlay_and_retries_stock_when_unavailable():
    import struct

    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

    from k3ee.build import assemble
    from k3ee.paths import ROOT
    from k3ee.titles import lookup

    code = assemble(mr.VIEWER_CODE, ROOT / "modules/manual-viewer/patch/code.s")
    stock_path = b"man:/Manual.bcma"
    for title, has_overlay in (
        (lookup("System Settings (mset)", "kor", "app"), True),
        (lookup("Nintendo Badge Arcade", "jpn", "eshop-app"), True),
        (lookup("HOME Menu manual (New 3DS)", "kor", "app"), False),
    ):
        machine = mr._machine(code)
        expected = b"rom:/k3/" + title[-8:].encode("ascii")
        machine.mem_write(0x1CE788, struct.pack("<I", mr.ARG))
        machine.mem_write(mr.ARG + 4, struct.pack("<I", mr.ARG + 0x10))
        machine.mem_write(mr.ARG + 0x10, struct.pack("<Q", int(title, 16)))
        machine.mem_write(mr.ARG + 0x20, stock_path + b"\0")
        attempts = []

        def load(uc, _address, _size, _context):
            assert uc.reg_read(UC_ARM_REG_R0) == mr.ARG + 0x40
            path = bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R1), 18)).split(b"\0")[0]
            attempts.append(path)
            uc.reg_write(UC_ARM_REG_R0, int(path == stock_path or has_overlay))
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        machine.hook_add(UC_HOOK_CODE, load, begin=0x147980, end=0x147980)
        mr._call(machine, 0x1ADFB0, mr.ARG + 0x40, mr.ARG + 0x20)
        assert machine.reg_read(UC_ARM_REG_R0) == 1
        assert attempts == ([expected] if has_overlay else [expected, stock_path])


def test_viewer_exposes_sd_mount_to_layeredfs_and_keeps_stock_extdata():
    import struct

    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                                   UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)

    from k3ee.build import assemble
    from k3ee.paths import ROOT

    code = assemble(mr.VIEWER_CODE, ROOT / "modules/manual-viewer/patch/code.s")
    mount = 0x12F7D0
    words = [w[0] for w in struct.iter_unpack("<I", code[mount - mr.BASE:0x12F8F0 - mr.BASE])]
    assert [0xE5970010, 0xE1CD20D8, 0xE58D0000] == next(
        words[i:i + 3] for i in range(len(words) - 2)
        if words[i] == 0xE5970010 and words[i + 1] == 0xE1CD20D8
    )
    out, path, obj = mr.ARG, mr.ARG + 0x20, mr.ARG + 0x40
    extdata = bytes.fromhex("00000000ac000200")
    archive = 0x0123456789ABCDEF
    for candidate, path_type, expected in ((9, 1, b"\0"), (path, 2, extdata)):
        uc = mr._machine(code)
        uc.mem_write(path, extdata)
        uc.mem_write(0x1C1B18, struct.pack("<I", 42))

        def open_archive(machine, at, _size, _context):
            if at == 0x165FD0:
                sp = machine.reg_read(UC_ARM_REG_SP)
                address, size = struct.unpack("<II", machine.mem_read(sp, 8))
                assert machine.reg_read(UC_ARM_REG_R2) == (9 if path_type == 1 else 8)
                assert machine.reg_read(UC_ARM_REG_R3) == path_type
                assert machine.mem_read(address, size) == expected
                archive_out = machine.reg_read(UC_ARM_REG_R1)
                machine.mem_write(archive_out, struct.pack("<Q", archive))
                result = 0
            else:
                result = obj
            machine.reg_write(UC_ARM_REG_R0, result)
            machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

        for address in (0x165FD0, 0x1776B8):
            uc.hook_add(UC_HOOK_CODE, open_archive, begin=address, end=address)
        mr._call(uc, mount, out, candidate)
        assert uc.reg_read(UC_ARM_REG_R0) == 0
        assert struct.unpack("<I", uc.mem_read(out, 4))[0] == obj
        assert struct.unpack("<IIQ", uc.mem_read(obj, 16)) == (0x1B690C, 42, archive)


@pytest.mark.parametrize("title,uses", [
    (0x0004001000027800, True),      # 엇갈림 Mii 광장(한국): T17 실기에서 업데이트 설명서가 떴다 — 모형의 기준
    (0x0004001000020800, True),      # 광장(일본)
    (0x00040000000C6600, True),      # Flipnote(미국) — 보통 소프트웨어
    (0x00040000001A2C00, True),      # 일러스트 교환 일기(일본)
    (0x000400102002D700, False),     # HOME 메뉴 설명서(New): NS가 업데이트를 묻지도 않는다
    (0x000400100002D700, False),
    (0x0004001000027000, False),     # 본체 설정: 같은 이유로 업데이트 설명서를 쓰지 않는다
])
def test_ns_special_content_update_gate(title, uses):
    result = mr.ns_lock_uses_update(title)
    assert result["uses_update"] is uses
    assert bool(result["lookups"]) is uses
    if uses:
        assert result["lookups"][0] == {"title": f"{mr.ns_update_formula(title):016X}", "media": "sd"}
