"""NS 패치(modules/ns): 한국 본체에서 NNID 설정 점프 키만 미국판으로 바뀌는지 unicorn으로 확인하고, SD 올리기·내리기를 본다.

NS는 지역별 표를 시작할 때 계산해 써넣으므로 그 초기화 함수(0x11BA94)를 먼저 돌린 뒤 변환 함수(0x10FDAC)를 부른다.
본체 지역은 변환 함수가 캐시하는 칸(0x123590 플래그, 0x123594 번호)에 직접 넣는다. 원본이 없으면 건너뛴다.
"""
import struct
from pathlib import Path

import pytest

from k3ee.code2elf import parse_exheader
from k3ee.ips import apply_ips, make_ips
from k3ee.paths import EXTRACTED

ROOT = Path(__file__).resolve().parents[1]
NS = EXTRACTED / "common/0004013000008002_v23553"
INIT, CONVERT, CACHE = 0x11BA94, 0x10FDAC, 0x123590
STOP, STACK = 0x0FF00000, 0x0E000000
KEYS = {"mset": 0x0004001000020000, "eshop": 0x0004001000020900, "nnid": 0x000400100002BF00, "mii": 0x0004001000020700}

unicorn = pytest.importorskip("unicorn")
pytestmark = pytest.mark.skipif(not (NS / "exefs/code.bin").exists(), reason="NS 원본을 풀어 두지 않음")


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
    return sysmodule.build("ns")


def convert(code: bytes, region: int, title: int) -> int:
    from unicorn import UC_ARCH_ARM, UC_MODE_ARM, Uc
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP
    cs = parse_exheader((NS / "exheader.bin").read_bytes())
    base = cs.text_addr
    total = (cs.data_addr + cs.data_pages * 0x1000 + cs.bss_size + 0xFFF) & ~0xFFF
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(base, total - base)
    uc.mem_write(base, code)
    uc.mem_map(STACK, 0x100000)
    uc.mem_map(STOP, 0x1000)
    for start in (INIT, CONVERT):
        uc.reg_write(UC_ARM_REG_SP, STACK + 0x80000)
        uc.reg_write(UC_ARM_REG_LR, STOP)
        if start == CONVERT:
            uc.mem_write(CACHE, struct.pack("<II", 1, region))
            uc.reg_write(UC_ARM_REG_R0, title & 0xFFFFFFFF)
            uc.reg_write(UC_ARM_REG_R1, title >> 32)
        uc.emu_start(start, STOP, count=400000)
    return uc.reg_read(UC_ARM_REG_R0) | (uc.reg_read(UC_ARM_REG_R1) << 32)


def test_original_ns_sends_korean_nnid_jump_to_a_title_that_was_never_released(built):
    original, _, _ = built
    assert convert(original, 5, KEYS["nnid"]) == 0x000400100002C200
    assert convert(original, 1, KEYS["nnid"]) == 0x000400100002C000


def test_patched_ns_changes_only_the_nnid_row(built):
    original, ips, _ = built
    patched = apply_ips(original, ips)
    changed = [i for i, (a, b) in enumerate(zip(original, patched)) if a != b]
    assert changed and set(changed) <= {0xFE8C, 0xFE8D, 0xFE8E, 0xFE8F}        # 명령 하나(0x10FE8C)만 바뀐다
    for region in range(7):
        assert convert(patched, region, KEYS["nnid"]) == 0x000400100002C000
        for name in ("mset", "eshop", "mii"):
            assert convert(patched, region, KEYS[name]) == convert(original, region, KEYS[name]), (region, name)
        other = 0x0004000000055D00                                    # 표에 없는 타이틀은 그대로 지나간다
        assert convert(patched, region, other) == convert(original, region, other)
    assert convert(patched, 5, KEYS["mset"]) == 0x0004001000027000


def test_deploy_merges_with_another_projects_file_and_removes_cleanly(built, tmp_path):
    from k3ee import sysmodule as script
    original, ours, meta = built
    rel = meta["luma_path"]
    (tmp_path / "luma").mkdir()
    target = tmp_path / rel
    assert script.deploy(tmp_path, original, ours, rel) == "새로 올림" and target.read_bytes() == ours
    assert script.remove(tmp_path, rel) == "내림" and not target.exists()

    other = bytearray(original)
    other[0x100:0x104] = b"\x01\x02\x03\x04"                           # 다른 프로젝트의 NS 패치(다른 자리)
    foreign = make_ips(original, bytes(other), merge_gap=0)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(foreign)
    assert script.deploy(tmp_path, original, ours, rel) == "다른 프로젝트의 파일과 병합"
    merged = apply_ips(original, target.read_bytes())
    assert merged[0x100:0x104] == b"\x01\x02\x03\x04" and merged[0xFE8C:0xFE90] == apply_ips(original, ours)[0xFE8C:0xFE90]
    assert script.deploy(tmp_path, original, ours, rel) == "다른 프로젝트의 파일과 병합"      # 다시 올려도 같다
    assert script.remove(tmp_path, rel) == "내림" and target.read_bytes() == foreign

    clash = bytearray(original)
    clash[0xFE8C] ^= 0xFF                                               # 같은 바이트를 다르게 고치는 패치와는 합치지 않는다
    target.write_bytes(make_ips(original, bytes(clash), merge_gap=0))
    with pytest.raises(ValueError):
        script.deploy(tmp_path, original, ours, rel)
