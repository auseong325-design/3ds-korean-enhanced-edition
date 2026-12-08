"""배지 뽑기 센터 코드 패치를 unicorn으로 실행해 본다(원본이 있을 때만).

2026-11-28 실기(T13 1차)에서 앞 판이 효과가 없었던 원인은 초기화 FUN_0033B460이 한국을 일본으로 바꿔 넣는 것이었다.
그래서 이제는 초기화부터 실행해(본체 지역·언어는 cfg 함수를 가로채 넣는다) 객체에 들어가는 값과 그 뒤의 언어 코드를 함께 본다.
"""
import json
import struct
import tempfile
from pathlib import Path

import pytest

from k3ee.badgecade_l10n import append_dialogue_table
from k3ee.build import _code_includes, assemble, build_code_patch, module_meta
from k3ee.paths import EXTRACTED, PRIVATE
from k3ee import msbt

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "modules" / "badge-arcade"
CODE = EXTRACTED / "usa/0004000E00153500_v5136/exefs/code.bin"
BASE = 0x100000
OBJ = 0x08000000
STACK = 0x08100000
RETURN = 0x08200000

INIT = 0x33B460              # 시스템 정보 객체 초기화
LANG_CODE = 0x25E1AC         # 언어 코드("JPja", "USen", …)
LOCALE_INDEX = 0x2572B8      # 지역·언어 → 자료 번호(0 일본, 1 일본, 2 미국, 3~7 유럽)
CFG_REGION = 0x12D338
CFG_LANGUAGE = 0x12C898
INIT_STUBS = (0x2AE254, 0x1A7218, 0x1A74AC, 0x12D2B4, 0x1A7C28)   # 초기화가 부르는 다른 함수(값을 쓰지 않음)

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
        meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
        build_code_patch(CODE, MODULE / "patch/code.s", out, _code_includes(meta, MODULE, CODE.parents[1]))
        return apply_ips(CODE.read_bytes(), out.read_bytes())


def machine(code: bytes, region: int, language: int = 0):
    """cfg의 지역·언어를 가로챈 에뮬레이터"""
    uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
    size = (len(code) + 0xFFF) & ~0xFFF
    uc.mem_map(BASE, size)
    uc.mem_write(BASE, code)
    for addr in (OBJ, STACK - 0x10000, RETURN):
        uc.mem_map(addr, 0x10000)
    regs = unicorn.arm_const

    def returning(value):
        def hook(uc, address, size, _):
            if value is not None:
                uc.reg_write(regs.UC_ARM_REG_R0, value)
            uc.reg_write(regs.UC_ARM_REG_PC, uc.reg_read(regs.UC_ARM_REG_LR))
        return hook

    uc.hook_add(unicorn.UC_HOOK_CODE, returning(region), begin=CFG_REGION, end=CFG_REGION)
    uc.hook_add(unicorn.UC_HOOK_CODE, returning(language), begin=CFG_LANGUAGE, end=CFG_LANGUAGE)
    for stub in INIT_STUBS:
        uc.hook_add(unicorn.UC_HOOK_CODE, returning(None), begin=stub, end=stub)
    uc.reg_write(regs.UC_ARM_REG_SP, STACK - 0x100)
    uc.reg_write(regs.UC_ARM_REG_LR, RETURN)
    return uc, regs, size


def init(code: bytes, region: int, language: int) -> tuple[int, int]:
    """FUN_0033B460 실행 뒤 객체의 (지역, 언어)"""
    uc, regs, _ = machine(code, region, language)
    uc.reg_write(regs.UC_ARM_REG_R0, OBJ)
    uc.emu_start(INIT, RETURN, count=200)
    return tuple(uc.mem_read(OBJ + 0x11, 2))


def lang_code(code: bytes, cfg_region: int, obj_region: int, obj_language: int) -> bytes:
    uc, regs, size = machine(code, cfg_region)
    uc.mem_write(OBJ + 0x11, bytes((obj_region, obj_language)))
    uc.reg_write(regs.UC_ARM_REG_R0, OBJ)
    uc.emu_start(LANG_CODE, RETURN, count=200)
    r0 = uc.reg_read(regs.UC_ARM_REG_R0)
    return bytes(uc.mem_read(r0, 5)) if BASE <= r0 < BASE + size else b""


def locale_index(code: bytes, obj_region: int, obj_language: int) -> int:
    uc, regs, _ = machine(code, obj_region)
    uc.mem_write(OBJ + 0x11, bytes((obj_region, obj_language)))
    uc.reg_write(regs.UC_ARM_REG_R0, OBJ + 0x100)
    uc.reg_write(regs.UC_ARM_REG_R1, OBJ)
    uc.emu_start(LOCALE_INDEX, RETURN, count=50)
    return struct.unpack("<I", uc.mem_read(OBJ + 0x100, 4))[0]


# (본체 지역, 본체 언어) → 초기화 뒤 (지역, 언어). 언어 번호: 0 ja 1 en 2 fr 3 de 4 it 5 es 6 zh 7 ko 11 zh-TW
@pytest.mark.parametrize("cfg, expected", [
    ((5, 7), (1, 1)),     # 한국 → 미국·영어 자료(패치)
    ((0, 0), (0, 0)),     # 일본
    ((1, 1), (1, 1)),     # 미국
    ((1, 2), (1, 1)),     # 미국 프랑스어 → 순정도 영어로
    ((2, 3), (2, 3)),     # 유럽 독일어
    ((6, 11), (0, 0)),    # 대만: 순정 그대로(일본)
    ((4, 6), (0, 0)),     # 중국: 순정 그대로(일본)
])
def test_init_region(patched, cfg, expected):
    assert init(patched, *cfg) == expected


def test_original_init_turns_korea_into_japan():
    assert init(CODE.read_bytes(), 5, 7) == (0, 0)


@pytest.mark.parametrize("cfg_region, obj", [
    (5, (1, 1)),   # 한국 본체(초기화 뒤 미국 칸)
    (1, (1, 1)),   # BadgeCade 지역 맞춤(locale.txt "USA EN")으로 Luma가 cfg 답을 미국으로 바꾼 한국 본체
    (0, (0, 0)),
    (2, (2, 1)),
])
def test_language_code_is_always_korean(patched, cfg_region, obj):
    """한국어 업데이트에만 들어가는 패치라 본체 지역과 관계없이 한국어 폴더(2026-12-01, BadgeCade와 함께 쓰기)."""
    assert lang_code(patched, cfg_region, *obj) == b"KRko\0"


def test_original_language_codes():
    original = CODE.read_bytes()
    assert lang_code(original, 1, 1, 1) == b"USen\0"
    assert lang_code(original, 0, 0, 0) == b"JPja\0"
    assert lang_code(original, 2, 2, 1) == b"EUen\0"


DEAD_FUNC = (0x153BC0, 0x1540D4)   # 순정에서 부르지 않는 함수(docs/SHOP.md ｢코드 자리｣)
HOOKS = {0x10D61C, 0x2297FC, 0x247AA4, 0x25E1AC, 0x25E2A4, 0x2AE240, 0x33B498}


def _installed_code() -> bytes:
    module = ROOT / "modules/badge-arcade-installed"
    meta = module_meta(module)
    return assemble(CODE, module / meta["code_patch"], _code_includes(meta, module, CODE.parents[1]), meta["code_defines"])


def _changed_words(original: bytes, patched: bytes) -> set[int]:
    return {(i & ~3) + BASE for i in range(len(original)) if original[i] != patched[i]}


@pytest.mark.parametrize("build", ["update", "installed"])
def test_patch_stays_out_of_shared_padding(patched, build):
    """코드 끝 여백(Luma LayeredFS·BadgeCade 게임 패치가 쓰는 곳)은 건드리지 않고, 추가 코드는 빈 함수 자리에만 둔다(T63)."""
    original = CODE.read_bytes()
    code = patched if build == "update" else _installed_code()
    changed = _changed_words(original, code)
    assert not [a for a in changed if a >= 0x3D7000 and a < 0x3D8000]
    extra = HOOKS | ({0x106C5C, 0x106CFC, 0x1078E8, 0x25E1B0, 0x25E1B4, 0x25E1B8, 0x25E1BC, 0x25E1C0, 0x25E1C4}
                     if build == "installed" else set())
    outside = sorted(a for a in changed if not DEAD_FUNC[0] <= a < DEAD_FUNC[1] and a not in extra
                     and not (build == "installed" and 0x423800 <= a < 0x424000))
    assert outside == []
    # 혹시 불려도 바로 돌아간다(원래 함수 머리 자리).
    assert struct.unpack_from("<I", code, DEAD_FUNC[0] - BASE)[0] == 0xE12FFF1E


@pytest.mark.parametrize("path, text_end", [
    (CODE, 0x3D799C),
    (EXTRACTED / "jpn/0004000E00134600_v5200/exefs/code.bin", 0x3D7B0C),     # 일본판도 같은 자리에 코드를 둔다(T66에 더함)
], ids=["usa-v5136", "jpn-v5200"])
def test_dead_function_is_unreferenced(path, text_end):
    """빈 함수 자리를 가리키는 분기·호출·주소 값·PC 기준 읽기·ADR가 순정 code.bin 어디에도 없다."""
    if not path.exists():
        pytest.skip("원본을 풀어 두지 않음")
    code = path.read_bytes()
    lo, hi = DEAD_FUNC
    for i in range(0, len(code) - 3, 4):
        here = i + BASE
        if lo <= here < hi:
            continue
        w = struct.unpack_from("<I", code, i)[0]
        assert not lo <= (w & ~1) < hi, hex(here)            # 주소 값(.text·.rodata·.data 모두)
        if here >= text_end:
            continue
        if (w >> 25) & 7 == 5:                                # B/BL/BLX
            imm = w & 0xFFFFFF
            target = here + 8 + ((imm - 0x1000000) if imm & 0x800000 else imm) * 4
            assert not lo <= target < hi + 2, hex(here)
        if (w & 0x0E0F0000) == 0x040F0000:                    # ldr/str [pc, #imm]
            imm = w & 0xFFF
            target = here + 8 + (imm if w & 0x00800000 else -imm)
            assert not lo <= target < hi, hex(here)
        if (w & 0x0FEF0000) in (0x028F0000, 0x024F0000):      # ADR(add/sub rd, pc, #imm): 주소를 계산해 넘기는 곳(T66)
            imm, rot = w & 0xFF, ((w >> 8) & 0xF) * 2
            imm = ((imm >> rot) | (imm << (32 - rot))) & 0xFFFFFFFF
            target = here + 8 + (imm if w & 0x00800000 else -imm)
            assert not lo <= target < hi, hex(here)
    for i in range(0, text_end - BASE - 3, 2):                # Thumb BL/BLX 쌍
        h1, h2 = struct.unpack_from("<HH", code, i)
        if 0xF000 <= h1 <= 0xF7FF and (h2 >= 0xF800 or 0xE800 <= h2 <= 0xEFFF):
            off = ((h1 & 0x7FF) - (0x800 if h1 & 0x400 else 0)) << 12 | (h2 & 0x7FF) << 1
            assert not lo <= (i + BASE + 4 + off) & ~3 < hi, hex(i + BASE)
    # 앞 함수는 bx lr로 끝나고 정렬용 nop 하나가 있다(흘러 들어오지 않음).
    assert struct.unpack_from("<2I", code, lo - 8 - BASE) == (0xE12FFF1E, 0xE1A00000)


@pytest.mark.parametrize("label", ["BossText_020", "BossText_352", "BossText_358"])
def test_spotpass_tutorial_uses_localized_text_and_length(patched, label):
    sample = PRIVATE / "badge-boss-message-audit-20261201/sample.msbt"
    if not sample.exists():
        pytest.skip("소유자 SpotPass 시험 자료가 없음")
    data = sample.read_bytes()
    sections = {kind: data[start:start + size] for kind, start, size in msbt._sections(data)}
    index = msbt._read_labels(sections[b"LBL1"])[label]
    txt = sections[b"TXT2"]
    off = struct.unpack_from("<I", txt, 4 + index * 4)[0]
    local = json.loads((MODULE / "strings/boss/boss/default/BossText.json").read_text(encoding="utf-8"))
    expected = msbt.encode_text(local[label])
    uc, regs, _ = machine(patched, 5)
    txt_addr = OBJ + 0x100
    uc.mem_write(txt_addr - 16, b"TXT2" + struct.pack("<I", len(txt)) + bytes(8))
    uc.mem_write(txt_addr, txt)
    obj = bytearray(0x40)
    obj[8] = 1
    struct.pack_into("<II", obj, 0xC, OBJ + 0x60, 0)
    struct.pack_into("<I", obj, 0x14, 0)
    uc.mem_write(OBJ, bytes(obj))
    uc.mem_write(OBJ + 0x60, struct.pack("<I", txt_addr))

    def run(entry):
        uc.reg_write(regs.UC_ARM_REG_R0, OBJ)
        uc.reg_write(regs.UC_ARM_REG_R1, index)
        uc.reg_write(regs.UC_ARM_REG_LR, RETURN)
        uc.emu_start(entry, RETURN, count=4000)
        assert uc.reg_read(regs.UC_ARM_REG_PC) == RETURN
        return uc.reg_read(regs.UC_ARM_REG_R0)

    pointer = run(0x2297D4)
    assert bytes(uc.mem_read(pointer, len(expected))) == expected
    assert run(0x10D5FC) == len(expected) - 2
    assert bytes(uc.mem_read(txt_addr, len(txt))) == txt

    # 외부 자료가 다른 문장을 보내면 두 경로 모두 원문을 쓴다.
    uc.mem_write(txt_addr + off, b"X")
    assert run(0x2297D4) == txt_addr + off
    assert run(0x10D5FC) == len(msbt._read_txt2(txt)[index]) - 2


@pytest.mark.parametrize("has_model, has_textures", [(False, False), (True, False), (True, True)])
def test_talkpic_uses_original_missing_texture_branch(patched, has_model, has_textures):
    uc, regs, _ = machine(patched, 5)
    model = OBJ if has_model else 0
    textures = OBJ + 0x100 if has_textures else 0
    uc.mem_write(OBJ + 0x38, struct.pack("<I", textures))
    uc.reg_write(regs.UC_ARM_REG_R8, model)
    target = 0x247AA8 if has_textures else 0x247B24
    uc.emu_start(0x247AA4, target, count=12)
    assert uc.reg_read(regs.UC_ARM_REG_PC) == target
    if has_textures:
        assert uc.reg_read(regs.UC_ARM_REG_R0) == textures


def test_badgecade_catalog_covers_captured_dialogue(patched):
    sample = PRIVATE / "badge-boss-message-audit-20261201/sample.msbt"
    if not sample.exists():
        pytest.skip("소유자 SpotPass 시험 자료가 없음")
    data = sample.read_bytes()
    sections = {kind: data[start:start + size] for kind, start, size in msbt._sections(data)}
    indices = msbt._read_labels(sections[b"LBL1"])
    txt = sections[b"TXT2"]
    spec = json.loads((MODULE / "strings/badgecade-spotpass.json").read_text(encoding="utf-8"))
    assert set(indices) == {row["label"] for row in spec["rows"]}
    meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    code = assemble(CODE, MODULE / "patch/code.s", _code_includes(meta, MODULE, CODE.parents[1]),
                    {"OPT_EXTENDED_BOSS": 1})
    code, _ = append_dialogue_table(code, (CODE.parents[1] / "exheader.bin").read_bytes(), spec)
    uc, regs, _ = machine(code, 5)
    txt_addr = OBJ + 0x100
    uc.mem_write(txt_addr - 16, b"TXT2" + struct.pack("<I", len(txt)) + bytes(8) + txt)
    uc.mem_write(OBJ, struct.pack("<16I", 0, 0, 1, OBJ + 0x60, 0, 0, *([0] * 10)))
    uc.mem_write(OBJ + 0x60, struct.pack("<I", txt_addr))
    for row in spec["rows"]:
        expected = msbt.encode_text(row["ko"])
        index = indices[row["label"]]
        for entry in (0x2297D4, 0x10D5FC):
            uc.reg_write(regs.UC_ARM_REG_R0, OBJ)
            uc.reg_write(regs.UC_ARM_REG_R1, index)
            uc.reg_write(regs.UC_ARM_REG_LR, RETURN)
            uc.emu_start(entry, RETURN, count=8000)
            assert uc.reg_read(regs.UC_ARM_REG_PC) == RETURN, row["label"]
            value = uc.reg_read(regs.UC_ARM_REG_R0)
            if entry == 0x2297D4:
                assert bytes(uc.mem_read(value, len(expected))) == expected, row["label"]
            else:
                assert value == len(expected) - 2, row["label"]
    assert bytes(uc.mem_read(txt_addr, len(txt))) == txt


@pytest.mark.parametrize("mode", ["ok", "missing", "short", "corrupt", "out-of-memory"])
@pytest.mark.parametrize("heap_entry", [0x106C5C, 0x106CFC, 0x1078E8])
def test_installed_badgecade_reads_once_and_falls_back(mode, heap_entry):
    from k3ee.badge_installed import dialogue_catalog

    code = _installed_code()
    # boss_runtime_find(dialogue.s)는 빈 함수 자리에서 처음 나오는 `mov r8, r2`다.
    words = [struct.unpack_from("<I", code, a - BASE)[0] for a in range(*DEAD_FUNC, 4)]
    runtime_find = DEAD_FUNC[0] + 4 * words.index(0xE1A08002)
    arm, regs, _ = machine(code, 5)
    arm.mem_write(0x42DD78, struct.pack("<I", 29))
    # .bss 첫 객체는 순정 SDK의 잠금 객체다. 정적 생성자(0x38A848)가 0, 0, -1을 넣는다.
    lock = struct.pack("<3i", 0, 0, -1)
    arm.mem_write(0x4568F8, lock)
    catalog = dialogue_catalog()
    fingerprint, length, offset = struct.unpack_from("<3I", catalog, 8)
    translation_size, = struct.unpack_from("<H", catalog, offset)
    catalog_addr = 0x9000000
    reserve = (len(catalog) + 0xFFF) & ~0xFFF
    heap_size = 0x100000 if mode == "out-of-memory" else 0x200000
    expected_heap_size = heap_size if mode == "out-of-memory" else heap_size - reserve
    heap = catalog_addr - expected_heap_size
    arm.mem_map(catalog_addr, reserve)
    arm.hook_add(unicorn.UC_HOOK_INTR, lambda *_: None)
    trace = []

    def io(cpu, address, _size, _):
        r0 = cpu.reg_read(regs.UC_ARM_REG_R0)
        r1 = cpu.reg_read(regs.UC_ARM_REG_R1)
        stack = cpu.reg_read(regs.UC_ARM_REG_SP)
        result = 0
        if address == 0x2B82F8:
            assert (r0, r1) == (heap, expected_heap_size)
        elif address == 0x2B81DC:
            trace.append("open")
            assert r0 == 0x42DD78
            assert cpu.reg_read(regs.UC_ARM_REG_R3) == 9
            path, size = struct.unpack("<2I", cpu.mem_read(stack + 16, 8))
            assert b"/romfs/k3ee/badge-dialogue.bin\0" in cpu.mem_read(path, size)
            cpu.mem_write(r1, struct.pack("<I", 127))
            result = 0xC8804478 if mode == "missing" else 0
        elif address == 0x128560:
            trace.append("read")
            target, size = struct.unpack("<2I", cpu.mem_read(stack, 8))
            assert (target, size) == (catalog_addr, len(catalog))
            cpu.mem_write(target, catalog if mode != "corrupt" else catalog[:-1] + b"\x01")
            cpu.mem_write(r1, struct.pack("<I", size - int(mode == "short")))
        else:
            trace.append("close")
        cpu.reg_write(regs.UC_ARM_REG_R0, result)
        cpu.reg_write(regs.UC_ARM_REG_PC, cpu.reg_read(regs.UC_ARM_REG_LR))

    for address in (0x2B82F8, 0x2B81DC, 0x128560, 0x1285B8):
        arm.hook_add(unicorn.UC_HOOK_CODE, io, begin=address, end=address)

    arm.reg_write(regs.UC_ARM_REG_R0, heap)
    arm.reg_write(regs.UC_ARM_REG_R1, heap_size)
    arm.emu_start(heap_entry, heap_entry + 4, count=100)
    assert arm.reg_read(regs.UC_ARM_REG_PC) == heap_entry + 4

    for _ in range(2):
        sp = STACK - 0x100
        arm.mem_write(sp, struct.pack("<6I", 0, 0, 0, 0, 0, RETURN))
        arm.reg_write(regs.UC_ARM_REG_SP, sp)
        arm.reg_write(regs.UC_ARM_REG_R2, fingerprint)
        arm.reg_write(regs.UC_ARM_REG_R7, length)
        arm.emu_start(runtime_find, RETURN, count=200000)
        assert arm.reg_read(regs.UC_ARM_REG_PC) == RETURN
        pointer = arm.reg_read(regs.UC_ARM_REG_R0)
        if mode == "ok":
            assert bytes(arm.mem_read(pointer, translation_size)) == catalog[offset + 2:offset + 2 + translation_size]
        else:
            assert pointer == 0
    assert trace == {
        "ok": ["open", "read", "close"], "missing": ["open"],
        "short": ["open", "read", "close"], "corrupt": ["open", "read", "close"],
        "out-of-memory": [],
    }[mode]
    assert bytes(arm.mem_read(0x4568F8, 12)) == lock


def test_original_korea_language_is_japanese():
    region, language = init(CODE.read_bytes(), 5, 7)
    assert lang_code(CODE.read_bytes(), 5, region, language) == b"JPja\0"


def test_korea_uses_usa_data(patched):
    """초기화 → 자료 번호: 한국은 2(미국), 원본은 1(일본 본체와 같은 일본 자료 — T13 1차 실기 화면과 일치)"""
    assert locale_index(patched, *init(patched, 5, 7)) == 2
    original = CODE.read_bytes()
    assert locale_index(original, *init(original, 5, 7)) == 1


def test_module_lists_korean_message_folders():
    """앱 안 문구는 KRko 폴더에, SpotPass 기본 문구는 boss_USA/USen 자리에(A2b: SpotPass 뿌리는 USen)."""
    meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    files = sorted(entry["file"] for entry in meta["sarc"])
    assert files == ["message/boss_USA/USen/Center_DefaultRomfs.sarc", "message/rom/KRko/Center.sarc",
                     "message/rom/KRko/LayoutMsg.sarc"]


MGR_ROOT_CALL = 0x25E2A4       # MessageMgr 뿌리 'message/%s/%s/'의 언어 인자(원본 mov r3, r5)


def message_root_language(code: bytes, folder: bytes, language: bytes = b"KRko\0") -> bytes:
    """뿌리 폴더 이름(r2)·언어 코드(r5)로 0x25E2A4 한 줄을 실행해 r3이 가리키는 언어 코드"""
    uc, regs, size = machine(code, 5)
    uc.mem_write(OBJ, folder + b"\0")
    uc.mem_write(OBJ + 0x40, language)
    uc.reg_write(regs.UC_ARM_REG_R2, OBJ)
    uc.reg_write(regs.UC_ARM_REG_R5, OBJ + 0x40)
    uc.emu_start(MGR_ROOT_CALL, MGR_ROOT_CALL + 4, count=30)
    r3 = uc.reg_read(regs.UC_ARM_REG_R3)
    return bytes(uc.mem_read(r3, 5))


@pytest.mark.parametrize("folder, expected", [
    (b"rom", b"KRko\0"),          # 앱 안 문구: 한국어
    (b"boss_USA", b"USen\0"),     # SpotPass 문구: 서버(BadgeCade)가 주는 언어
    (b"boss_EUR", b"USen\0"),
    (b"bos", b"KRko\0"),
])
def test_spotpass_message_root_keeps_server_language(patched, folder, expected):
    """2026-12-01 실기 크래시(PC 0x247FD0): message/boss_USA/KRko/boss/slotD/07/Emergency.msbt가 없어 널 포인터를 읽었다."""
    assert message_root_language(patched, folder) == expected
    assert message_root_language(CODE.read_bytes(), folder) == b"KRko\0"     # 원본은 받은 언어 그대로(mov r3, r5)


def test_eula_version_check_always_passes(patched):
    """A3: 약관 판 비교의 "낮으면 0"이 1이 된다(원본 movlo r0, #0)."""
    at = 0x2AE240 - BASE
    assert struct.unpack_from("<I", CODE.read_bytes(), at)[0] == 0x33A00000
    assert struct.unpack_from("<I", patched, at)[0] == 0x33A00001
