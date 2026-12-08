"""Luma 로더 흉내(k3ee/luma_loader.py)와 그것을 쓰는 빌드 검사(docs/TESTING.md T64)."""
import struct
from pathlib import Path

import pytest

from k3ee import luma_loader
from k3ee.build import BuildError, _check_placement, build_fragments, find_extracted, module_meta, romfs_hook_fragments
from k3ee.ips import apply_ips, ips_ranges, make_ips
from k3ee.placement import CODE_GUARD, LAYERED_CODE, check

ROOT = Path(__file__).resolve().parent.parent


def original(name: str):
    meta = module_meta(ROOT / "modules" / name)
    try:
        extracted = find_extracted(meta["title_id"], meta["version"])
    except BuildError:
        pytest.skip("풀어 둔 원본이 없다")
    return meta, extracted, (extracted / "exheader.bin").read_bytes(), (extracted / "exefs" / "code.bin").read_bytes()


def brute_symbols(code: bytes, size: int):
    """Luma findLayeredFsSymbols를 4바이트씩 그대로 도는 기준 구현(빠른 구현과 결과를 견준다)."""
    names = {"mount": None, "register": None, "tryopen": None, "direct": None, "unmount": None}
    found = 0
    for addr in range(0, size - 3, 4):
        def a(i):
            return struct.unpack_from("<I", code, addr + 4 * i)[0] if addr + 4 * i + 4 <= len(code) else -1
        w, key = a(0), None
        if w == 0xE5970010 and addr <= size - 12 and names["mount"] is None and a(1) == 0xE1CD20D8 and (a(2) & 0xFFFFFF) == 0x008D0000:
            key = "mount"
        elif w == 0xE24DD028 and addr <= size - 16 and names["mount"] is None and a(1) == 0xE1A04000 and a(2) == 0xE59F60A8 and a(3) == 0xE3A0C001:
            key = "mount"
        elif w == 0xE2844001 and addr <= size - 12 and names["unmount"] is None and a(1) == 0xE3540020 and a(2) == 0x3AFFFFF0:
            key = "unmount"
        elif w == 0xE353003A and addr <= size - 12 and names["unmount"] is None and (a(1) & 0xFFFFFF0F) == 0x0A000009 and (a(2) & 0xFFFF0FF0) == 0xE1A00400:
            key = "unmount"
        elif w == 0xE3500008 and addr <= size - 12 and names["register"] is None and (a(1) & 0xFFF00FF0) == 0xE1800400 and (a(2) & 0xFFF00FF0) == 0xE1800FC0:
            key = "register"
        elif w == 0xE351003A and addr <= size - 0x40 and names["tryopen"] is None and a(1) == 0x1AFFFFFC and a(0xD) == 0xE590C000 and a(0xF) == 0xE12FFF3C:
            key = "tryopen"
        elif w == 0x08030204 and names["direct"] is None:
            key = "direct"
        if key:
            pos = addr
            while pos >= 4:
                pos -= 4
                if struct.unpack_from("<H", code, pos + 2)[0] == 0xE92D:
                    names[key] = pos
                    found += 1
                    break
            if found == 5:
                break
    return names if found == 5 or (found == 4 and names["unmount"] is None) else None


@pytest.mark.parametrize("name", ["olv", "manual-viewer"])
def test_fast_symbol_search_matches_lumas_word_by_word_loop(name):
    _, _, exheader, code = original(name)
    size = luma_loader.Layout.parse(exheader).text_size
    assert luma_loader._symbols(code, size) == brute_symbols(code, size)


def test_manual_viewer_needs_our_code_before_luma_can_use_romfs():
    meta, _, exheader, code = original("manual-viewer")
    assert not luma_loader.layeredfs_possible(meta["title_id"], exheader, code)
    fragments = build_fragments(ROOT / "modules" / "manual-viewer", meta)
    assert romfs_hook_fragments(meta, fragments) == ["all"]
    assert luma_loader.layeredfs_possible(meta["title_id"], exheader, apply_ips(code, fragments["all"]))
    # 이 패치는 Luma가 덮는 재지정 코드 자리(여백이 모자라 함수 하나를 덮는다)와 경로 자리를 건드리지 않는다
    lfs = luma_loader.layeredfs(apply_ips(code, fragments["all"]), luma_loader.Layout.parse(exheader))
    assert lfs.payload_in_function


def test_other_romfs_modules_work_with_stock_code():
    for name in ("olv", "nnid-settings", "flipnote", "home-menu", "mset", "badge-arcade-installed"):
        meta, _, exheader, code = original(name)
        assert luma_loader.layeredfs_possible(meta.get("luma_title_id", meta["title_id"]), exheader, code), name


def test_titles_luma_cannot_hook_are_known():
    for name in ("memolib", "activity-log", "mint"):
        meta, _, exheader, code = original(name)
        assert not luma_loader.layeredfs_possible(meta["title_id"], exheader, code), name


def test_only_the_manual_viewer_keeps_its_code_patch_for_romfs():
    """PC 배포 도구(scripts/deploy_sd.py)가 romfs를 code.ips 없이 두지 않는 타이틀. RomFS를 올리지 않는 발자취 수첩·메모는 들지 않는다."""
    from k3ee.build import romfs_needs_code

    found = []
    for path in sorted((ROOT / "modules").glob("*/module.json")):
        meta = module_meta(path.parent)
        try:
            if romfs_needs_code(meta):
                found.append(path.parent.name)
        except BuildError:      # 원본을 받아 두지 않은 모듈(RomFS를 올리면 빌드도 못 한다)
            continue
    assert found == ["manual-viewer"]


def test_badge_arcade_register_bridge_is_the_stock_function():
    meta, extracted, exheader, code = original("badge-arcade-installed")
    patch = build_fragments(ROOT / "modules" / "badge-arcade-installed", meta)["all"]
    patched = apply_ips(code, patch)
    layout = luma_loader.Layout.parse(exheader)
    stock, mine = luma_loader.layeredfs(code, layout), luma_loader.layeredfs(patched, layout)
    assert mine.symbols["register"] != stock.symbols["register"]
    assert luma_loader._through_trampoline(patched, mine.symbols["register"]) == stock.symbols["register"]
    ours = {o for s, e in ips_ranges(patch) for o in range(s, e)}
    assert luma_loader.check(meta["title_id"], exheader, code, patched, ours, romfs=True).problems == []


def test_changing_a_function_luma_hooks_is_refused():
    meta, extracted, exheader, code = original("olv")
    layout = luma_loader.Layout.parse(exheader)
    direct = luma_loader.layeredfs(code, layout).symbols["direct"]
    patched = bytearray(code)
    first = struct.unpack_from("<I", code, direct)[0]
    patched[direct:direct + 4] = struct.pack("<I", first ^ 0x1)   # push의 레지스터 목록만 바꾼다(함수 시작으로는 그대로 보인다)
    problems = luma_loader.check(meta["title_id"], exheader, code, bytes(patched), set(range(direct, direct + 4)), romfs=True).problems
    assert any("첫 명령" in p for p in problems)
    # 첫 명령을 push가 아닌 것으로 바꾸면 Luma가 다른 함수를 잡는다
    patched[direct:direct + 4] = struct.pack("<I", 0xE1A00000)
    problems = luma_loader.check(meta["title_id"], exheader, code, bytes(patched), set(range(direct, direct + 4)), romfs=True).problems
    assert any("(direct) 자리가 바뀐다" in p for p in problems)
    with pytest.raises(BuildError, match="자리가 바뀐다"):
        _check_placement(ROOT / "modules" / "olv", meta, extracted, code, make_ips(code, bytes(patched), merge_gap=0))


def test_writing_over_a_luma_builtin_patch_is_refused():
    meta, extracted, exheader, code = original("mset")
    touched, fatal = luma_loader.builtin_patches(luma_loader.program_id(meta["title_id"]), code, luma_loader.Layout.parse(exheader))
    assert fatal == [] and touched
    at = min(o for o, what in touched.items() if "날짜" in what)
    patched = bytearray(code)
    patched[at] ^= 0xFF
    problems = luma_loader.check(meta["title_id"], exheader, code, bytes(patched), {at}, romfs=True).problems
    assert any("내장 패치" in p and "날짜" in p for p in problems)


def test_mset_code_is_far_from_the_layeredfs_payload():
    meta, extracted, exheader, code = original("mset")
    layout = luma_loader.Layout.parse(exheader)
    end = layout.text_size + LAYERED_CODE
    # 2026-12-07까지의 자리(0x269800 = 페이로드 끝 + 0x34)는 이제 빌드가 거절한다
    assert check(exheader, len(code), [(0x169800, 0x1698A3)])
    assert 0x169800 - end < CODE_GUARD
    patches = build_fragments(ROOT / "modules" / "mset", meta)
    pad = [s for p in patches.values() for s, e in ips_ranges(p) if layout.text_size <= s < (layout.text_size + 0xFFF) & ~0xFFF]
    assert pad and min(pad) >= end + CODE_GUARD
