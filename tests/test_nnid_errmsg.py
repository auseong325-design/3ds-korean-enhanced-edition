"""NNID 설정: 에러 문구를 rom:의 사본에서 읽게 하는 패치(N8)와 그 사본, 안내 그림(docs/TESTING.md T69)."""

import io
import struct

import pytest
from PIL import Image
from unicorn import UC_ARCH_ARM, UC_MODE_ARM, Uc
from unicorn import arm_const as reg

from k3ee import errmsg, nnid_pics
from k3ee.build import BuildError, build_fragments, find_extracted, module_meta
from k3ee.ips import apply_ips
from k3ee.lz import decompress
from k3ee.msbt import read_msbt
from k3ee.paths import EXTRACTED, ROOT

MODULE = ROOT / "modules/nnid-settings"
BASE = 0x100000
NAME_FUNC, NAME_TEXT, VTABLE = 0x385E58, 0x385E60, 0x3C78D4
READER, READER_CALLER = 0x1A9C28, 0x1E7C44


@pytest.fixture(scope="module")
def binaries():
    meta = module_meta(MODULE)
    try:
        root = find_extracted(meta["title_id"], meta["version"])
    except BuildError:
        pytest.skip("NNID 설정 원본을 풀어 두지 않음")
    stock = (root / "exefs/code.bin").read_bytes()
    fragments = build_fragments(MODULE)
    assert len(fragments) == 1
    return stock, apply_ips(stock, next(iter(fragments.values())))


@pytest.fixture(scope="module")
def tree():
    try:
        return errmsg.romfs_files()
    except BuildError:
        pytest.skip("에러 문구 자료를 풀어 두지 않음")


def _word(code, address):
    return struct.unpack_from("<I", code, address - BASE)[0]


def _words(code, value):
    needle, out = struct.pack("<I", value), []
    at = code.find(needle)
    while at >= 0:
        if at % 4 == 0:
            out.append(BASE + at)
        at = code.find(needle, at + 1)
    return out


def test_archive_name_function_is_used_by_the_error_reader_only(binaries):
    stock, _ = binaries
    assert _word(stock, NAME_FUNC) == 0xE28F0000 and _word(stock, NAME_FUNC + 4) == 0xE12FFF1E   # add r0, pc, #0; bx lr
    assert stock[NAME_TEXT - BASE:NAME_TEXT - BASE + 4] == b"msg\0"
    assert _words(stock, NAME_FUNC) == [VTABLE + 8]           # 이 vtable 하나에만 있다
    assert len(_words(stock, VTABLE)) == 1                    # 그 vtable을 쓰는 곳은 에러 문구 읽기 하나
    # 그 읽기의 경로 형식(롬 사본의 파일 이름과 같아야 한다)
    assert stock[0x1A9F4C - BASE:].startswith(b"/%d.bin\0")
    assert stock[0x1A9F58 - BASE:].startswith(b"/%s/%d_msbt_LZ.bin\0")


def test_patched_name_function_returns_rom(binaries):
    stock, patched = binaries
    changed = [BASE + i for i in range(len(stock)) if stock[i] != patched[i]]
    assert [a for a in changed if NAME_FUNC <= a < NAME_TEXT + 4] == [NAME_TEXT, NAME_TEXT + 1, NAME_TEXT + 2]
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(BASE, (len(patched) + 0xFFF) & ~0xFFF)
    uc.mem_write(BASE, patched)
    uc.reg_write(reg.UC_ARM_REG_LR, 0x1000)
    uc.mem_map(0, 0x2000)
    uc.emu_start(NAME_FUNC, 0x1000, count=10)
    address = uc.reg_read(reg.UC_ARM_REG_R0)
    assert bytes(uc.mem_read(address, 4)) == b"rom\0"


def test_reader_is_only_reached_from_the_script_binding(binaries):
    stock, _ = binaries
    callers = []
    for i in range(0, len(stock) - 3, 4):
        w = struct.unpack_from("<I", stock, i)[0]
        if (w >> 25) & 7 == 5 and (w >> 28) != 0xF:
            off = w & 0xFFFFFF
            off -= (1 << 24) if off & 0x800000 else 0
            if BASE + i + 8 + off * 4 == READER:
                callers.append(BASE + i)
    assert callers == [READER_CALLER]


# N9: 에러 표시가 rom: 사본의 문구를 에러 애플릿에 넘긴다 ------------------------------------------------------------

VIEWER, VIEWER_HOLD = 0x1E7D50, 0x1E7CE4             # error_callErrorViewer, …WithCheckingHoldKey
FREE_VIEWER, GET_MESSAGE = 0x1E7C68, 0x1E7C20
SHOW, CLEANUP, ARG, RET_UNDEF, RET_NUMBER = 0x1EFA24, 0x1A9F6C, 0x1F3784, 0x1F379C, 0x1F37A8
DEAD = (0x1DD6B8, 0x1DD7F0)                          # 어디에서도 부르지 않는 복사 생성자
TEXT_END = 0x387CD8


def test_bindings_are_what_the_patch_assumes(binaries):
    """바인딩 이름과 함수, 순정 호출 모양: 코드만 넘기는 두 곳(세 번째 인자 0)과 문구를 넘기는 자유 문구 판."""
    stock, _ = binaries
    assert _word(stock, 0x1EE1F0 + 8 + 0x368) == VIEWER and stock[0x1EE564 - BASE:].startswith(b"error_callErrorViewer\0")
    assert _word(stock, 0x1EE218 + 8 + 0x35C) == VIEWER_HOLD
    assert _word(stock, 0x1EE23C + 8 + 0x368) == FREE_VIEWER and stock[0x1EE5B0 - BASE:].startswith(b"error_callFreeErrorViewer\0")
    assert _word(stock, 0x1EE254 + 8 + 0x370) == GET_MESSAGE
    # 같은 문맥(r3 = [등록자+0x328])으로 등록한다
    for at in (0x1EE1F4, 0x1EE21C, 0x1EE240, 0x1EE258):
        assert _word(stock, at) == 0xE5943328, hex(at)
    assert _word(stock, 0x1E7D78) == 0x13A02000 and _word(stock, 0x1E7D7C) == 0x1B000000 | ((SHOW - 0x1E7D7C - 8) // 4 & 0xFFFFFF)
    assert _word(stock, 0x1E7D28) == 0xE3A02000 and _word(stock, 0x1E7D30) == 0xEB000000 | ((SHOW - 0x1E7D30 - 8) // 4 & 0xFFFFFF)
    assert _word(stock, 0x1E7CC0) == 0xE59D2000 and _word(stock, 0x1E7CCC) == 0xEB000000 | ((SHOW - 0x1E7CCC - 8) // 4 & 0xFFFFFF)
    # error_getMessage: 문맥+0x54의 읽기 객체로 0x1A9C28을 부르고 끝에 0x1A9F6C로 정리한다
    assert _word(stock, 0x1E7C38) == 0xE5944054 and _word(stock, 0x1E7C64) == 0xEA000000 | ((CLEANUP - 0x1E7C64 - 8) // 4 & 0xFFFFFF)


def test_dead_function_is_unreferenced(binaries):
    """N9 앞은 무조건 복귀한다. 절대·상대 포인터와 분기, PC 기준 읽기, ADR도 검사한다(T89)."""
    stock, _ = binaries
    lo, hi = DEAD
    # 배지 센터처럼 바로 앞 명령으로 간접 진입해 본문으로 이어지는 경우를 놓치지 않는다.
    assert _word(stock, lo - 4) == 0xE8BD8010  # pop {r4, pc}
    for i in range(0, len(stock) - 3, 4):
        here = i + BASE
        if lo <= here < hi:
            continue
        w = struct.unpack_from("<I", stock, i)[0]
        assert not lo <= (w & ~1) < hi, hex(here)
        assert not lo <= ((here + w) & 0xFFFFFFFE) < hi, hex(here)
        if here >= TEXT_END:
            continue
        if (w >> 25) & 7 == 5:
            imm = w & 0xFFFFFF
            target = here + 8 + ((imm - 0x1000000) if imm & 0x800000 else imm) * 4
            if w >> 28 == 0xF:                                 # BLX(imm): H 비트로 반 낱말
                target += ((w >> 24) & 1) * 2
            assert not lo <= target < hi, hex(here)            # hi(0x1DD7F0)는 다음 함수 머리라 불려도 된다
        if (w & 0x0E0F0000) == 0x040F0000:
            imm = w & 0xFFF
            assert not lo <= here + 8 + (imm if w & 0x00800000 else -imm) < hi, hex(here)
        if (w & 0x0FEF0000) in (0x028F0000, 0x024F0000):
            imm, rot = w & 0xFF, ((w >> 8) & 0xF) * 2
            imm = ((imm >> rot) | (imm << (32 - rot))) & 0xFFFFFFFF
            assert not lo <= here + 8 + (imm if w & 0x00800000 else -imm) < hi, hex(here)
    for i in range(0, TEXT_END - BASE - 3, 2):
        h1, h2 = struct.unpack_from("<HH", stock, i)
        if 0xF000 <= h1 <= 0xF7FF and (h2 >= 0xF800 or 0xE800 <= h2 <= 0xEFFF):
            off = ((h1 & 0x7FF) - (0x800 if h1 & 0x400 else 0)) << 12 | (h2 & 0x7FF) << 1
            assert not lo <= (i + BASE + 4 + off) & ~3 < hi, hex(i + BASE)
    assert _word(stock, lo - 4) == 0xE8BD8010                 # 앞 함수는 pop {r4, pc}로 끝난다(흘러 들어오지 않음)
    assert _word(stock, lo) & 0xFFFF0000 == 0xE92D0000        # 이 자리는 함수 머리다


def test_patch_changes_only_the_known_places(binaries):
    stock, patched = binaries
    changed = sorted(BASE + i for i in range(len(stock)) if stock[i] != patched[i])
    allowed = [(0x135DE4, 4), (0x21DE24, 4), (0x21E08C, 4), (0x19BDD0, 4), (0x19C6A8, 4), (0x17A82C, 17), (0x1D5D74, 16),
               (NAME_TEXT, 3), (0x1E7D7C, 4), (0x1E7D30, 4), (DEAD[0], DEAD[1] - DEAD[0])]
    assert all(any(a <= x < a + n for a, n in allowed) for x in changed), [hex(x) for x in changed if not any(a <= x < a + n for a, n in allowed)]
    assert any(DEAD[0] <= x < DEAD[1] for x in changed) and any(0x1E7D7C <= x < 0x1E7D80 for x in changed)


class _Viewer:
    """바인딩을 실제 코드로 돌리고, 바깥 함수(인자 읽기 0x1F3784는 그대로)는 기록만 하는 흉내로 바꾼다."""

    CTX, ARGS, MGR, READER_OBJ, TEXT, STACK, END = 0x09000000, 0x09001000, 0x0A000000, 0x0A001000, 0x0A002000, 0x08000000, 0x0B000000

    def __init__(self, code, text: str | None, shown_result=0):
        from unicorn import UC_HOOK_CODE

        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(BASE, (len(code) + 0xFFF) & ~0xFFF)
        uc.mem_write(BASE, code)
        for address in (self.CTX, self.MGR, self.STACK, self.END):
            uc.mem_map(address, 0x10000)
        uc.mem_write(self.END, struct.pack("<I", 0xE12FFF1E))
        uc.mem_write(self.CTX + 0x4C, struct.pack("<I", self.MGR))
        uc.mem_write(self.CTX + 0x54, struct.pack("<I", self.READER_OBJ))
        if text is not None:
            uc.mem_write(self.TEXT, text.encode("utf-16-le") + b"\0\0")
        uc.reg_write(reg.UC_ARM_REG_C1_C0_2, uc.reg_read(reg.UC_ARM_REG_C1_C0_2) | (0xF << 20))
        uc.reg_write(reg.UC_ARM_REG_FPEXC, 0x40000000)
        self.text, self.shown_result, self.calls, self.number = text, shown_result, [], None
        uc.hook_add(UC_HOOK_CODE, self._hook)

    def _hook(self, uc, address, size, _):
        r = lambda n: uc.reg_read(getattr(reg, f"UC_ARM_REG_R{n}"))
        if address == 0x1A9C28:
            self.calls.append(("read", r(0), r(1)))
            ret = 0 if self.text is None else self.TEXT
        elif address == SHOW:
            text = None
            if r(2):
                raw = bytes(uc.mem_read(r(2), 0x400))
                text = raw[:next(i for i in range(0, len(raw), 2) if raw[i:i + 2] == b"\0\0")].decode("utf-16-le")
            self.calls.append(("show", r(0), r(1), text))
            ret = self.shown_result
        elif address == CLEANUP:
            self.calls.append(("cleanup", r(0)))
            ret = 0
        elif address in (RET_UNDEF, RET_NUMBER):
            if address == RET_NUMBER:
                self.number = struct.unpack("<d", struct.pack("<Q", uc.reg_read(reg.UC_ARM_REG_D0)))[0]
            ret = 0
        else:
            return
        uc.reg_write(reg.UC_ARM_REG_R0, ret)
        uc.reg_write(reg.UC_ARM_REG_PC, uc.reg_read(reg.UC_ARM_REG_LR))

    def run(self, entry, code_value, second=0.0):
        uc = self.uc
        uc.mem_write(self.ARGS, struct.pack("<d", float(code_value)) + bytes(8) + struct.pack("<d", float(second)))
        uc.reg_write(reg.UC_ARM_REG_R0, self.CTX + 0x800)        # 되돌림 값 자리
        uc.reg_write(reg.UC_ARM_REG_R2, self.ARGS)
        uc.reg_write(reg.UC_ARM_REG_R3, self.CTX)
        for n in (4, 5, 6, 7, 8):
            uc.reg_write(getattr(reg, f"UC_ARM_REG_R{n}"), 0x1111 * n)
        uc.reg_write(reg.UC_ARM_REG_SP, self.STACK + 0x8000)
        uc.reg_write(reg.UC_ARM_REG_LR, self.END)
        uc.emu_start(entry, self.END, count=2000)
        kept = [uc.reg_read(getattr(reg, f"UC_ARM_REG_R{n}")) for n in (4, 5, 6, 7, 8)]
        assert kept == [0x1111 * n for n in (4, 5, 6, 7, 8)] and uc.reg_read(reg.UC_ARM_REG_SP) == self.STACK + 0x8000
        return self.calls


def test_error_viewer_passes_the_rom_copy_text(binaries):
    _, patched = binaries
    v = _Viewer(patched, "입력된 내용이 잘못되었거나")
    assert v.run(VIEWER, 222613) == [("read", v.READER_OBJ, 222613), ("show", v.MGR, 222613, "입력된 내용이 잘못되었거나"),
                                     ("cleanup", v.READER_OBJ)]


@pytest.mark.parametrize("text", [None, ""])
def test_error_viewer_without_text_passes_only_the_code_like_stock(binaries, text):
    _, patched = binaries
    v = _Viewer(patched, text)
    assert v.run(VIEWER, 222613) == [("read", v.READER_OBJ, 222613), ("show", v.MGR, 222613, None), ("cleanup", v.READER_OBJ)]


def test_error_viewer_still_ignores_the_no_error_code(binaries):
    _, patched = binaries
    assert _Viewer(patched, "x").run(VIEWER, 9999999) == []


def test_stock_error_viewer_passed_only_the_code(binaries):
    stock, _ = binaries
    v = _Viewer(stock, "읽히지 않아야 한다")
    assert v.run(VIEWER, 222613) == [("show", v.MGR, 222613, None)]


@pytest.mark.parametrize("held, expected", [(0xC00, 1.0), (0, 0.0)])
def test_hold_key_viewer_passes_text_and_keeps_the_held_key_result(binaries, held, expected):
    _, patched = binaries
    v = _Viewer(patched, "본체를 다시 시작해 주십시오.", shown_result=held)
    assert v.run(VIEWER_HOLD, 222452, second=0xC00) == [("read", v.READER_OBJ, 222452),
                                                         ("show", v.MGR, 222452, "본체를 다시 시작해 주십시오."),
                                                         ("cleanup", v.READER_OBJ)]
    assert v.number == expected


def test_rom_copy_has_every_group_with_the_original_tables(tree):
    root = errmsg._root("kor", errmsg.VERSION)
    groups = sorted(p.stem for p in root.glob("*.bin"))
    assert groups and sorted(k[:-4] for k in tree if k.endswith(".bin") and "/" not in k) == groups
    for group in groups:
        assert tree[f"{group}.bin"] == (root / f"{group}.bin").read_bytes()
        assert f"KR_Hangeul/{group}_msbt_LZ.bin" in tree
    assert len(tree) == 2 * len(groups)


def test_rom_copy_fills_every_korean_blank_and_keeps_official_text(tree):
    filled = 0
    for name, data in tree.items():
        if not name.startswith("KR_Hangeul/"):
            continue
        group = name.split("/")[1].split("_")[0]
        ours = read_msbt(decompress(data))
        stock = errmsg._messages("kor", errmsg.VERSION, group)
        us = errmsg._messages("usa", errmsg.SOURCES["usa"], group)
        jp = errmsg._messages("jpn", errmsg.SOURCES["jpn"], group)
        assert list(ours) == list(stock)
        for label, text in ours.items():
            if stock[label].strip():
                assert text == stock[label], f"{group}/{label}"
            elif us.get(label, "").strip() or jp.get(label, "").strip():
                assert text.strip(), f"{group}/{label}"
                filled += 1
            else:
                assert text == stock[label]
    assert filled == 78


def test_password_error_from_the_hardware_report(tree):
    ours = read_msbt(decompress(tree["KR_Hangeul/220000_msbt_LZ.bin"]))
    assert ours["222613"].startswith("입력된 내용이 잘못되었거나")
    assert ours["222611"] == "비밀번호가 올바르지 않습니다."


def test_new_lines_are_no_wider_than_official_korean_lines():
    limit = errmsg.line_width_limit()
    for group, table in errmsg.translations().items():
        for label, text in table.items():
            for line in text.split("\n"):
                assert errmsg.line_width(line) <= limit, f"{group}/{label}: {line}"


def test_module_ships_the_copy_and_the_pictures():
    builders = [g["builder"] for g in module_meta(MODULE).get("generated", [])]
    assert builders == ["k3ee.errmsg:romfs_files", "k3ee.nnid_pics:romfs_files"]


# 안내 그림 ------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def pictures():
    if not (EXTRACTED / nnid_pics.WEB_IMAGES).exists():
        pytest.skip("NNID 웹 본문을 풀어 두지 않음")
    return {name: Image.open(io.BytesIO(data)) for name, data in nnid_pics.romfs_files().items()}


@pytest.mark.parametrize("name", list(nnid_pics.LAYOUT))
def test_picture_keeps_size_border_frame_and_arrow(pictures, name):
    ours = pictures[f"images/{name}"].convert("RGBA")
    original = Image.open(EXTRACTED / nnid_pics.WEB_IMAGES / name).convert("RGBA")
    assert ours.size == original.size
    kept = changed = 0
    for y in range(original.height):
        for x in range(original.width):
            a, b = original.getpixel((x, y)), ours.getpixel((x, y))
            if nnid_pics._keep_original(name, x, y) or a[3] != 255:
                assert a == b, (x, y)
                kept += 1
            elif a != b:
                changed += 1
    assert changed > 0.5 * (original.width * original.height - kept)   # 화면 부분은 한국어 화면으로 바뀌었다


@pytest.mark.parametrize("name", list(nnid_pics.LAYOUT))
def test_korean_screen_lines_up_with_the_original_icons(name):
    """아이콘(언어와 무관)이 원본 자리와 맞는다: 정한 자리에서의 차이가 반 화소 옮긴 것보다 작다."""
    from PIL import ImageChops, ImageStat

    if not (EXTRACTED / nnid_pics.WEB_IMAGES).exists():
        pytest.skip("NNID 웹 본문을 풀어 두지 않음")
    icons = [(70, 42, 102, 74), (216, 40, 250, 74), (70, 126, 102, 158), (216, 126, 248, 160)]
    original = Image.open(EXTRACTED / nnid_pics.WEB_IMAGES / name).convert("RGB")
    lay = nnid_pics.LAYOUT[name]
    x0, x1 = nnid_pics.CONTENT_X
    y0, y1 = lay["rows"]
    raw = Image.open(nnid_pics.KOREAN_SCREEN).convert("RGB")
    pad = 8                                        # 반 화소 옮겨 볼 때 화면 밖을 읽으므로 가장자리를 늘려 둔다
    screen = raw.resize((320 + 2 * pad, 240 + 2 * pad))
    screen.paste(raw, (pad, pad))

    def error(top):
        box = (pad, pad + (y0 - top) / nnid_pics.SCALE, pad + 320.0, pad + (y1 - top) / nnid_pics.SCALE)
        content = screen.resize((x1 - x0, y1 - y0), Image.BILINEAR, box=box)
        total = count = 0
        for sx0, sy0, sx1, sy1 in icons:
            b = (int(x0 + sx0 * nnid_pics.SCALE) + 1, int(top + sy0 * nnid_pics.SCALE) + 1,
                 int(x0 + sx1 * nnid_pics.SCALE) - 1, int(top + sy1 * nnid_pics.SCALE) - 1)
            diff = ImageChops.difference(original.crop(b), content.crop((b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0)))
            total += sum(ImageStat.Stat(diff).sum)
            count += (b[2] - b[0]) * (b[3] - b[1]) * 3
        return total / count

    here = error(lay["top"])
    assert here < 13
    assert here < error(lay["top"] - 0.5) and here < error(lay["top"] + 0.5)
