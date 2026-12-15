"""Exercise the Korean title metadata entry points with stock ARM caller state."""
import struct

import pytest

from k3ee.build import build_fragments, find_extracted, module_meta
from k3ee.ips import apply_ips
from k3ee.paths import ROOT
from k3ee.title_media import entries, romfs_files
from k3ee.title_name import KOREAN, PUBLISHER, korean_fields
from k3ee.titles import lookup

uc = pytest.importorskip("unicorn")
from unicorn import arm_const as reg

DATA = 0x8000000
STACK = 0x8100000
RETURN = 0x8200000
FLIPNOTE = int(lookup("Flipnote Studio 3D", "jpn", "eshop-app"), 16)


@pytest.fixture(autouse=True)
def quiet_unicorn():
    import faulthandler

    enabled = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if enabled:
        faulthandler.enable()


@pytest.fixture(scope="module")
def binaries():
    result = {}
    for key in ("home-menu", "mset", "activity-log"):
        module = ROOT / "modules" / key
        meta = module_meta(module)
        code = find_extracted(meta["title_id"], meta["version"]) / "exefs/code.bin"
        fragments = build_fragments(module)
        if key == "home-menu":
            result["stock"] = code.read_bytes()
            result["badge"] = apply_ips(result["stock"], fragments["badge-arcade"])
        result[key] = apply_ips(code.read_bytes(), fragments["all" if key == "activity-log" else "title-media"])
    return result


def cpu(code):
    machine = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
    machine.mem_map(0x100000, (len(code) + 0xFFF) & ~0xFFF)
    machine.mem_write(0x100000, code)
    for address in (DATA, STACK - 0x1000, RETURN):
        machine.mem_map(address, 0x1000)
    machine.reg_write(reg.UC_ARM_REG_SP, STACK - 0x100)
    machine.reg_write(reg.UC_ARM_REG_LR, RETURN)
    return machine


def words(code, address, count):
    return struct.unpack(f"<{count}I", code.mem_read(address, count * 4))


@pytest.mark.parametrize("region", [*range(8), 0xFFFFFFFF])
def test_badge_region_lookup_only_redirects_korea(binaries, region):
    def run(binary):
        machine = cpu(binary)

        def read_region(arm, address, size, data):
            arm.reg_write(reg.UC_ARM_REG_R0, region)
            arm.reg_write(reg.UC_ARM_REG_PC, arm.reg_read(reg.UC_ARM_REG_LR))

        machine.hook_add(uc.UC_HOOK_CODE, read_region, begin=0x2320BC, end=0x2320BC)
        machine.emu_start(0x200AA0, RETURN, count=40)
        assert machine.reg_read(reg.UC_ARM_REG_PC) == RETURN
        assert machine.reg_read(reg.UC_ARM_REG_SP) == STACK - 0x100
        return machine.reg_read(reg.UC_ARM_REG_R0) | machine.reg_read(reg.UC_ARM_REG_R1) << 32

    usa = int(lookup("Nintendo Badge Arcade", "usa", "eshop-app"), 16)
    assert run(binaries["badge"]) == (usa if region == 5 else run(binaries["stock"]))


@pytest.mark.parametrize("binary,key,version,required,expected", [
    ("stock", "badge-usa", 0x103, True, 0x103),
    ("home-menu", "badge-usa", 0x103, True, 0x103),
    ("badge", "badge-usa", 0x103, True, 0x100),
    ("badge", "badge-usa-update", 0x103, True, 0x100),
    ("badge", "badge-usa", 0x103, False, 0),
    ("badge", "badge-usa", 0x104, True, 0x104),
    ("badge", "badge-usa", 0x100, True, 0x100),
    ("badge", "badge-jpn", 0x103, True, 0x103),
    ("badge", "flipnote-usa", 0x103, True, 0x103),
    ("badge", "other-type", 0x103, True, 0x103),
])
def test_badge_home_launch_requirement(binaries, binary, key, version, required, expected):
    machine = cpu(binaries[binary])
    rows = dict(entries())
    tid = int(rows[key]["id"], 16) if key in rows else int(rows["badge-usa"]["id"], 16) ^ (1 << 32)
    machine.mem_write(DATA + 8, struct.pack("<Q", tid))
    smdh = struct.pack("<IH", 0x5F5 | (8 if required else 0), version)
    machine.mem_write(DATA + 0x228, smdh)
    saved = {reg.UC_ARM_REG_R4: DATA, reg.UC_ARM_REG_R5: DATA + 0x200,
             reg.UC_ARM_REG_R1: 123, reg.UC_ARM_REG_R12: 456, reg.UC_ARM_REG_SP: STACK - 0x100}
    for register, value in saved.items():
        machine.reg_write(register, value)
    machine.emu_start(0x220788, 0x2207A8, count=40)
    assert machine.reg_read(reg.UC_ARM_REG_PC) == 0x2207A8
    assert machine.mem_read(DATA + 0x1AA, 2) == struct.pack("<H", expected)
    assert machine.mem_read(DATA + 0x1AD, 1) == bytes([required])
    assert machine.mem_read(DATA + 0x228, len(smdh)) == smdh
    for register, value in saved.items():
        assert machine.reg_read(register) == value


@pytest.mark.parametrize("known,same_kind,sd_result,expected", [
    (True, True, 0, ["sd"]),
    (True, True, 0xC8804478, ["sd", "stock"]),
    (True, False, 0, ["stock"]),
    (False, True, 0, ["stock"]),
])
@pytest.mark.parametrize("component,file_kind,start,end,entry,stock_resume,ext", [
    ("home-menu", b"banner", 0x228424, RETURN, 0x228424, 0x22842C, "bn"),
    ("mset", b"icon", 0x158034, 0x158038, 0x1C6518, 0x1C6518, "ic"),
])
def test_sd_metadata_reads_and_stock_fallback(binaries, known, same_kind, sd_result, expected,
                                              component, file_kind, start, end, entry, stock_resume, ext):
    machine = cpu(binaries[component])
    sp = machine.reg_read(reg.UC_ARM_REG_SP)
    title = FLIPNOTE if known else FLIPNOTE + (1 << 32)
    kind = file_kind if same_kind else b".code"
    machine.mem_write(DATA, struct.pack("<QII", title, 1, 0))
    machine.mem_write(DATA + 0x20, struct.pack("<III8s", 0, 0, 2, kind))
    machine.mem_write(sp, struct.pack("<8I", 2, DATA, 16, 2, DATA + 0x20, 20, 1, 0))
    machine.reg_write(reg.UC_ARM_REG_R3, 0x2345678A)
    calls = []

    def native(arm, address, _size, _):
        if address == entry and arm.reg_read(reg.UC_ARM_REG_R3) == 9:
            args = arm.reg_read(reg.UC_ARM_REG_SP)
            empty, _empty_pointer, size, path_type, path, path_size, mode, flags = words(arm, args, 8)
            assert (empty, size, path_type, mode, flags) == (1, 1, 3, 1, 0)
            home = lookup("HOME Menu", "kor", "applet")
            short = f"{title:016X}"[6:]
            assert arm.mem_read(path, path_size) == f"/luma/titles/{home}/romfs/k3/t/{short}.{ext}\0".encode()
            calls.append("sd")
            arm.reg_write(reg.UC_ARM_REG_R0, sd_result)
            arm.reg_write(reg.UC_ARM_REG_PC, arm.reg_read(reg.UC_ARM_REG_LR))
        elif address == stock_resume:
            calls.append("stock")
            assert arm.reg_read(reg.UC_ARM_REG_R3) == 0x2345678A
            assert arm.reg_read(reg.UC_ARM_REG_SP) == sp - (56 if component == "home-menu" else 0)
            arm.reg_write(reg.UC_ARM_REG_PC, end)

    machine.hook_add(uc.UC_HOOK_CODE, native, begin=entry, end=stock_resume)
    machine.emu_start(start, end, count=500)
    assert calls == expected
    if sd_result == 0 and calls == ["sd"]:
        assert machine.reg_read(reg.UC_ARM_REG_SP) == sp


@pytest.mark.parametrize("key,short,long_name", [
    ("flipnote-jpn", "플립노트 스튜디오 3D", "플립노트 스튜디오 3D"),
    ("badge-usa", "배지 뽑기 센터", "배지 뽑기 센터"),
    ("badge-usa-update", "배지 뽑기 센터", "배지 뽑기 센터\nVer.1.3.1"),
    ("badge-jpn-update", "배지 뽑기 센터 Ver.1.3.1", "배지 뽑기 센터\nVer.1.3.1"),
    ("microsd", "microSD 카드 관리", "PC에서의 microSD 카드 관리"),
])
def test_home_name_overrides_the_stock_copy_after_cache_lookup(binaries, key, short, long_name):
    machine = cpu(binaries["home-menu"])
    row = dict(entries())[key]
    machine.mem_write(DATA + 8, struct.pack("<Q", int(row["id"], 16)))
    icon = DATA + 0x1000
    machine.mem_map(icon, 0x4000)
    original = (find_extracted(row["id"], row["version"]) / "exefs/icon.bin").read_bytes()
    machine.mem_write(icon, original)
    machine.reg_write(reg.UC_ARM_REG_R4, DATA)
    machine.reg_write(reg.UC_ARM_REG_R6, icon)
    machine.emu_start(0x2206B0, 0x2206B4, count=1800)
    patched = bytes(machine.mem_read(icon, 0x36C0))
    assert korean_fields(patched) == (short, long_name, "Nintendo")
    assert patched[:KOREAN] == original[:KOREAN]
    assert patched[PUBLISHER.stop:] == original[PUBLISHER.stop:]


def test_sd_icons_keep_original_art_and_follow_the_korean_title_metadata():
    files = romfs_files(ROOT)
    for key, row in entries():
        if "version" not in row:
            continue
        stock = (find_extracted(row["id"], row["version"]) / "exefs/icon.bin").read_bytes()
        localized = files[f"k3/t/{row['id'][6:]}.ic"]
        assert korean_fields(localized) == (row["ko"], row.get("ko_long", row["ko"]), "Nintendo"), key
        assert localized[:KOREAN] == stock[:KOREAN], key
        assert localized[PUBLISHER.stop:] == stock[PUBLISHER.stop:], key


def test_activity_log_copies_original_entry_then_fills_miiverse_name(binaries):
    machine = cpu(binaries["activity-log"])
    tid = int(lookup("Miiverse (olv)", "jpn", "applet"), 16)
    source = b"\0" * 0x180 + b"\x31" * 0x80
    machine.mem_write(DATA + 0x300, source)
    for register, value in ((reg.UC_ARM_REG_R0, DATA), (reg.UC_ARM_REG_R1, DATA + 0x300),
                            (reg.UC_ARM_REG_R2, 0x200), (reg.UC_ARM_REG_R7, tid & 0xFFFFFFFF),
                            (reg.UC_ARM_REG_R8, tid >> 32)):
        machine.reg_write(register, value)

    def copy(arm, _address, _size, _):
        arm.mem_write(DATA, source)
        arm.reg_write(reg.UC_ARM_REG_PC, arm.reg_read(reg.UC_ARM_REG_LR))

    machine.hook_add(uc.UC_HOOK_CODE, copy, begin=0x17ED6C, end=0x17ED6C)
    machine.emu_start(0x1B3F24, 0x1B3F28, count=1800)
    result = machine.mem_read(DATA, 0x200)
    name = "미버스".encode("utf-16-le")
    assert result == name.ljust(0x80, b"\0") + name.ljust(0x100, b"\0") + source[0x180:]


@pytest.mark.parametrize("target,sd_result,expected", [
    (True, 0, ["sd"]),
    (True, 0xC8804478, ["sd", "stock"]),
    (False, 0, ["stock"]),
])
def test_home_opens_the_settings_banner_from_sd_and_falls_back(target, sd_result, expected):
    from k3ee.mset_base import BASE_TITLE, banner_sd_path

    module = ROOT / "modules/home-menu"
    meta = module_meta(module)
    code = find_extracted(meta["title_id"], meta["version"]) / "exefs/code.bin"
    machine = cpu(apply_ips(code.read_bytes(), build_fragments(module)["mset-banner"]))
    sp = machine.reg_read(reg.UC_ARM_REG_SP)
    machine.mem_write(DATA, struct.pack("<QII", BASE_TITLE if target else BASE_TITLE + 0x100, 1, 0))
    machine.mem_write(sp, struct.pack("<8I", 2, DATA, 16, 2, DATA + 0x20, 20, 1, 0))
    caller = (0x11111111, DATA + 0x100, 0, 0x2345678A, 0x44444444, 0x55555555, 0x66666666)
    for index, value in enumerate(caller):
        machine.reg_write(reg.UC_ARM_REG_R0 + index, value)
    calls = []

    def native(arm, _address, _size, _):
        args = arm.reg_read(reg.UC_ARM_REG_SP)
        if arm.reg_read(reg.UC_ARM_REG_R3) == 9:
            empty, empty_pointer, size, path_type, path, path_size, mode, flags = words(arm, args, 8)
            assert (empty, size, path_type, mode, flags) == (1, 1, 3, 1, 0)
            assert bytes(arm.mem_read(empty_pointer, 1)) == b"\0"
            assert bytes(arm.mem_read(path, path_size)) == banner_sd_path()
            assert (arm.reg_read(reg.UC_ARM_REG_R0), arm.reg_read(reg.UC_ARM_REG_R1)) == caller[:2]
            calls.append("sd")
            arm.reg_write(reg.UC_ARM_REG_R0, sd_result)
        else:
            assert args == sp
            assert tuple(arm.reg_read(reg.UC_ARM_REG_R0 + index) for index in range(7)) == caller
            calls.append("stock")
            arm.reg_write(reg.UC_ARM_REG_R0, 0)
        arm.reg_write(reg.UC_ARM_REG_PC, arm.reg_read(reg.UC_ARM_REG_LR))

    machine.hook_add(uc.UC_HOOK_CODE, native, begin=0x228424, end=0x228424)
    machine.emu_start(0x161E70, 0x161E74, count=300)
    assert calls == expected
    assert machine.reg_read(reg.UC_ARM_REG_PC) == 0x161E74
    assert machine.reg_read(reg.UC_ARM_REG_SP) == sp
    assert tuple(machine.reg_read(reg.UC_ARM_REG_R4 + index) for index in range(3)) == caller[4:]
    assert machine.reg_read(reg.UC_ARM_REG_R0) == 0
