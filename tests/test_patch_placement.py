"""코드 패치 자리 검사(k3ee/placement.py): 구획 경계, .bss, Luma LayeredFS 자리."""
import struct
from pathlib import Path

import pytest

from k3ee.build import BuildError, build_fragments, find_extracted, module_meta
from k3ee.ips import ips_ranges
from k3ee.placement import CODE_GUARD, LAYERED_CODE, LAYERED_PATH, PATH_GUARD, check

ROOT = Path(__file__).resolve().parent.parent
MODULES = sorted(p.parent.name for p in (ROOT / "modules").glob("*/module.json")
                 if '"code_patch"' in p.read_text(encoding="utf-8"))


def exheader(text=(0x100000, 3, 0x2E00), rodata=(0x103000, 2, 0x1800), data=(0x105000, 1, 0x900)) -> bytes:
    out = bytearray(0x40)
    for offset, row in ((0x10, text), (0x20, rodata), (0x30, data)):
        struct.pack_into("<III", out, offset, *row)
    return bytes(out)


def at(start: int, end: int) -> list[tuple[int, int]]:
    return [(start - 0x100000, end - 0x100000)]


def test_in_place_edits_and_far_padding_pass():
    size = 0x6000
    assert check(exheader(), size, at(0x100100, 0x100104) + at(0x103010, 0x103020)) == []
    clear = 0x102E00 + LAYERED_CODE + CODE_GUARD
    assert check(exheader(), size, at(clear, 0x103000)) == []
    assert check(exheader(), size, at(0x104800 + LAYERED_PATH + PATH_GUARD, 0x105000)) == []


def test_layeredfs_payload_and_path_are_protected():
    size = 0x6000
    assert "LayeredFS" in check(exheader(), size, at(0x102E00 + LAYERED_CODE, 0x102F80))[0]
    assert "LayeredFS" in check(exheader(), size, at(0x104800 + LAYERED_PATH, 0x104880))[0]
    assert check(exheader(), size, at(0x102E00, 0x102F80), layeredfs=False) == []
    # 여백이 페이로드보다 작으면 Luma가 쓰지 않는다
    small = exheader(text=(0x100000, 3, 0x2FB0))
    assert check(small, size, at(0x102FB0, 0x103000)) == []


def test_data_and_bss_are_refused():
    size = 0x6000
    assert ".data 초깃값" in check(exheader(), size, at(0x105000, 0x105004))[0]
    assert ".bss" in check(exheader(), size, at(0x105900, 0x105904))[0]
    # .rodata 여백의 표가 다음 쪽의 .data로 넘어간 경우(HOME 메뉴 이름 표)
    problems = check(exheader(), size, at(0x104F00, 0x10501A))
    assert any(".data 초깃값" in p for p in problems) and any("경계" in p for p in problems)
    assert "밖" in check(exheader(), size, at(0x105F00, 0x106004))[0]


@pytest.mark.parametrize("name", MODULES)
def test_every_module_patch_stays_inside_its_segment(name):
    module = ROOT / "modules" / name
    meta = module_meta(module)
    if meta.get("prebuilt_ips"):
        pytest.skip("미리 만든 IPS는 원본 구획 정보가 없다")
    try:
        find_extracted(meta["title_id"], meta["version"])
    except BuildError:
        pytest.skip("풀어 둔 원본이 없다")
    fragments = build_fragments(module, meta)       # 자리 검사에 걸리면 BuildError
    assert fragments and all(ips_ranges(patch) for patch in fragments.values())


def test_only_known_titles_opt_out_of_the_layeredfs_guard():
    # 둘 다 Luma가 LayeredFS 진입점을 못 찾는 타이틀(빌드가 luma_loader로 확인, tests/test_luma_loader.py). mint는 T69
    opted_out = [name for name in MODULES if module_meta(ROOT / "modules" / name).get("layeredfs") is False]
    assert sorted(opted_out) == ["memolib", "mint"]
