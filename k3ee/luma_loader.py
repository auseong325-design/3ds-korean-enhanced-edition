"""Luma3DS 로더가 타이틀 코드를 고치는 일을 PC에서 흉내 내, 우리 코드 패치가 그것과 부딪히는지 본다(빌드 검사·시험 전용).

Luma(v13.5, `external/Luma3DS/sysmodules/loader/source/patcher.c`의 `patchCode`)는 타이틀을 띄울 때 이 차례로 코드를 고친다.
1. 내장 패치(IPS보다 먼저): HOME 메뉴(지역 무관 SMDH 검사·설명서 SMDH 검사·DS 카트 허용 목록), 본체 설정(｢Ver.｣ 문자열 — 설정에 따라,
   날짜 고르기 2099년), NS(해외 카트 업데이트·New 3DS 클럭 — 설정에 따라·.rodata 표). 같은 자리에 우리 바이트를 쓰면 Luma의 고침이 사라지거나,
   New 3DS 클럭처럼 명령을 옮겨 놓는 고침은 우리 바이트와 섞여 깨진다.
2. 코드 패치 파일: code.bps → code.ips → code.ups 차례로, 있는 것을 모두 건다(v10.1~v13.5 patcher.c가 같다. code.bps는 v10.1부터,
   원본 CRC가 다르면 로더를 멈춘다). 우리 패치는 code.ips에, 배지 뽑기 센터 설치본은 설치된 코드를 확인했을 때 code.bps에 둔다
   (docs/TESTING.md T65). 여기서는 code.ips 꼴만 흉내 낸다: code.bps의 결과는 같은 조각을 IPS로 건 것과 같다(tests/test_bps.py).
3. LayeredFS(앱·애플릿에 `luma/titles/<ID>/romfs`가 있을 때): 고쳐진 코드에서 FS 함수 다섯 개를 명령 무늬로 찾고(못 찾으면 로더가 svcBreak로
   멈춘다), 업데이트 RomFS 이름(`ro2:` 등)을 코드 전체의 문자열에서 고르고, .text 끝 여백(모자라면 svcConnectToPort를 부르는 함수 하나를 통째로)에
   재지정 코드를, .rodata 끝 여백(모자라면 .data 끝 뒤)에 경로를 쓰고, FS 함수 두 개의 첫 명령을 그 코드로 가는 분기로 바꾼다.

여기서는 순정 코드와 우리 패치를 건 코드에 이 차례를 그대로 적용해 본다. 다른 프로젝트의 구현을 쓰는 것이 아니라 Luma가 어떻게 동작하는지 확인하는
것이다(AGENTS.md 2절의 ｢그 프로젝트가 동작하는지 확인｣). 다른 Luma 판에서 재지정 코드가 커지는 것은 k3ee/placement.py의 틈으로 막는다.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from functools import lru_cache

PAGE = 0x1000
PAYLOAD_SIZE = 0x114          # romfsredir(v13.5). k3ee/placement.py LAYERED_CODE와 같다
PATH_SIZE = 3 + 36            # "lf:" + "/luma/titles/0000000000000000/romfs" + NUL
VER_STRING_MAX = 19 * 2       # 사용자 ｢Ver.｣ 문자열(UTF-16, 최대 19글자)
UPDATE_MOUNTS = ("ro2:", "rom2:", "rex:", "patch:", "ext:")

HOME_MENUS = {0x0004003000008F02, 0x0004003000008202, 0x0004003000009802, 0x000400300000A902, 0x000400300000A102, 0x000400300000B102}
MSETS = {0x0004001000021000, 0x0004001000020000, 0x0004001000022000, 0x0004001000026000, 0x0004001000027000, 0x0004001000028000}
NS = 0x0004013000008002


@dataclass(frozen=True)
class Layout:
    text_size: int
    ro_address: int
    ro_size: int
    data_address: int
    data_size: int
    remaster: int

    @classmethod
    def parse(cls, exheader: bytes) -> "Layout":
        remaster = struct.unpack_from("<H", exheader, 0x0E)[0]
        _, _, text_size = struct.unpack_from("<III", exheader, 0x10)
        ro_address, _, ro_size = struct.unpack_from("<III", exheader, 0x20)
        data_address, _, data_size = struct.unpack_from("<III", exheader, 0x30)
        return cls(text_size, ro_address, ro_size, data_address, data_size, remaster)


def _rounded(size: int) -> int:
    return (size + PAGE - 1) & ~(PAGE - 1)


def _u16(code: bytes, at: int) -> int:
    return struct.unpack_from("<H", code, at)[0] if 0 <= at <= len(code) - 2 else -1


def _u32(code: bytes, at: int) -> int:
    return struct.unpack_from("<I", code, at)[0] if 0 <= at <= len(code) - 4 else -1


def _function_start(code: bytes, pos: int) -> int | None:
    """Luma findFunctionStart: 4바이트씩 거슬러 올라가 `push {…}`(윗 16비트 0xE92D)를 찾는다."""
    while pos >= 4:
        pos -= 4
        if _u16(code, pos + 2) == 0xE92D:
            return pos
    return None


def _branch_link(src: int, dst: int) -> int:
    return 0xEB000000 | ((((dst - src) >> 2) - 2) & 0xFFFFFF)


def _search(code: bytes | bytearray, pattern: bytes, start: int, end: int) -> int | None:
    at = bytes(code[start:end]).find(pattern)
    return None if at < 0 else start + at


@lru_cache(maxsize=4)
def builtin_patches(program_id: int, code: bytes, layout: Layout, *, new3ds: bool = True) -> tuple[dict[int, str], list[str]]:
    """내장 패치가 고치는 바이트 {code.bin 오프셋: 무엇}과, Luma가 무늬를 찾지 못해 로더가 멈출 일의 목록.

    설정에 따라 걸리는 것(｢Ver.｣ 문자열, New 3DS 클럭)은 걸린다고 보고(가장 넓게) 센다.
    """
    touched: dict[int, str] = {}
    fatal: list[str] = []
    text = layout.text_size

    def mark(start: int, length: int, what: str) -> None:
        for offset in range(start, start + length):
            touched.setdefault(offset, what)

    if program_id in HOME_MENUS:
        region_free = not ((program_id in (0x0004003000008F02, 0x0004003000008202, 0x0004003000009802) and layout.remaster <= 4)
                           or (program_id == 0x000400300000A902 and layout.remaster == 0))
        if region_free:
            found = _search(code, bytes([0x0A, 0x0C, 0x00, 0x10]), 0, text)
            if found is None:
                fatal.append("HOME 메뉴 지역 무관 패치의 무늬가 없다")
            else:
                mark(found - 31, 8, "Luma HOME 지역 무관(SMDH 지역 검사)")
        for i in range(4, text, 4):
            if _u32(code, i + 4) == 0xE1A0000D and (_u32(code, i) & 0xFFFFFF00) == 0x0A000000 and (_u32(code, i - 4) & 0xFFFFFF00) == 0xE1110000:
                mark(i, 4, "Luma HOME 설명서 SMDH 지역 검사")
                break
        else:
            fatal.append("HOME 메뉴 설명서 지역 검사의 무늬가 없다")
        temp = _search(code, bytes([0x10, 0xD1, 0xE5, 0x08, 0x00, 0x8D]), 0, text)
        start = None if temp is None else _function_start(code, temp - 1)
        if start is None:
            fatal.append("HOME 메뉴 DS 카트 허용 목록 함수를 찾지 못한다")
        else:
            mark(start, 8, "Luma HOME DS 카트 허용 목록")

    elif program_id in MSETS:
        found = _search(code, "Ve".encode("utf-16-le"), 0, text)
        if found is not None:          # 설정을 켰을 때만 걸고, 못 찾으면 멈춘다(설정을 끈 사용자는 상관없다)
            mark(found, VER_STRING_MAX, "Luma 본체 설정 ｢Ver.｣ 문자열(설정)")
        for off in range(0, text - 8, 4):
            if (_u32(code, off) & 0xFFF0FFFF) == 0xE3500032 and (_u32(code, off + 8) & 0xFFFF0FFF) == 0xC3A00032:
                mark(off, 1, "Luma 본체 설정 날짜 고르기(불러오기)")
                mark(off + 8, 1, "Luma 본체 설정 날짜 고르기(불러오기)")
                break
        else:
            fatal.append("본체 설정 날짜 고르기(불러오기) 무늬가 없다")
        for off in range(0, text - 4, 4):
            if _u32(code, off) == 0xE2800001 and _u32(code, off + 4) == 0xE3500032:
                mark(off + 4, 1, "Luma 본체 설정 날짜 고르기(바꾸기)")
                mark(off + 36, 1, "Luma 본체 설정 날짜 고르기(바꾸기)")
                break
        else:
            fatal.append("본체 설정 날짜 고르기(바꾸기) 무늬가 없다")

    elif program_id == NS:
        if layout.remaster > 4:
            start, hits = 0, 0
            while hits < 2:
                found = _search(code, bytes([0x0C, 0x18, 0xE1, 0xD8]), start, text)
                if found is None:
                    break
                mark(found, 4, "Luma NS 해외 카트 업데이트")
                hits += 1
                start = found + 4
            if hits == 0 or (hits == 1 and layout.remaster > 0xB):
                fatal.append("NS 해외 카트 업데이트 무늬가 모자라다")
        if new3ds:
            found = _search(code, bytes([0x0C, 0x00, 0x94, 0x15]), 0, text)
            if found is None:
                fatal.append("NS New 3DS 클럭 무늬가 없다")
            else:
                mark(found - 16, 32, "Luma NS New 3DS 클럭·L2 캐시(설정, 명령을 옮겨 쓴다)")
        if layout.remaster > 0x12:
            ro = _rounded(text)
            found = _search(code, bytes([0x00, 0xB1, 0x15, 0x00]), ro, ro + layout.ro_size)
            if found is None:
                fatal.append("NS .rodata 표 무늬가 없다")
            else:
                begin = found + 1
                end = begin + 8
                while _u32(code, end) != 0xCC010000:
                    if end >= ro + layout.ro_size - 12:
                        fatal.append("NS .rodata 표의 끝을 찾지 못한다")
                        break
                    end += 8
                mark(begin, end - begin, "Luma NS .rodata 표 지우기")
    return touched, fatal


@dataclass
class LayeredFs:
    symbols: dict[str, int | None]
    update_mount: str
    payload: tuple[int, int]          # [시작, 끝) code.bin 오프셋
    payload_in_function: bool         # 여백이 모자라 함수 하나를 덮는다
    path: tuple[int, int]


FIRST_WORDS = (0xE5970010, 0xE24DD028, 0xE2844001, 0xE353003A, 0xE3500008, 0xE351003A, 0x08030204)


def _aligned_hits(code: bytes, size: int, word: int) -> list[int]:
    """[0, size)에서 4바이트 정렬 자리에 word가 있는 오프셋(Luma처럼 4바이트씩 보는 것과 같다)."""
    pattern = struct.pack("<I", word)
    out, at = [], code.find(pattern, 0, size)
    while at >= 0:
        if at % 4 == 0:
            out.append(at)
        at = code.find(pattern, at + 1, size)
    return out


def _symbols(code: bytes, size: int) -> dict[str, int | None] | None:
    """Luma findLayeredFsSymbols. 4바이트씩 차례로 보는 대신 첫 낱말이 맞는 자리만 차례대로 본다(결과는 같다)."""
    names: dict[str, int | None] = {"mount": None, "register": None, "tryopen": None, "direct": None, "unmount": None}
    found = 0
    candidates = sorted(addr for word in FIRST_WORDS for addr in _aligned_hits(code, size, word))
    for addr in candidates:
        w = _u32(code, addr)

        def a(i: int) -> int:
            return _u32(code, addr + 4 * i)

        key = None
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
            start = _function_start(code, addr)
            if start is not None:
                names[key] = start
                found += 1
                if found == 5:
                    break
    if found == 5 or (found == 4 and names["unmount"] is None):
        return names
    return None


def layeredfs(code: bytes, layout: Layout) -> LayeredFs | None:
    """Luma가 이 코드에 LayeredFS를 거는 자리. 진입점이나 자리를 찾지 못하면 None(Luma는 그 타이틀을 svcBreak로 멈춘다)."""
    size = layout.text_size
    symbols = _symbols(code, size)
    if symbols is None:
        return None
    rounded_text, rounded_ro = _rounded(size), _rounded(layout.ro_size)
    payload, in_function = None, False
    if rounded_text - size >= PAYLOAD_SIZE:
        payload = size
    else:
        connect = next((addr - 4 for addr in _aligned_hits(code, size, 0xEF00002D) if addr >= 4), None)
        if connect is not None:
            func = None
            for i in range(4, size - 3, 4):
                if _u32(code, i) != _branch_link(i, connect):
                    continue
                func = _function_start(code, i)
                pos = None if func is None else func + 4
                while func is not None and pos <= size - 4 and _u16(code, pos + 2) != 0xE92D:
                    if _u32(code, pos) == 0xE200167E:
                        func = None
                    pos += 4
                if func is not None:
                    break
            if func:
                payload, in_function = func, True
    if _rounded(layout.ro_size) - layout.ro_size >= PATH_SIZE:
        path = rounded_text + layout.ro_size
    elif _rounded(layout.data_size) - layout.data_size >= PATH_SIZE:
        path = rounded_text + rounded_ro + layout.data_size
    else:
        starts = (_function_start(code, hit) for hit in _aligned_hits(code, size, 0xE3A00B42))
        path = next((start for start in starts if start is not None), None)
    if not payload or not path:
        return None
    mount = "rom:"
    for name in UPDATE_MOUNTS:
        if (b"\0" + name.encode()) in code:
            mount = name
            break
    return LayeredFs(symbols, mount, (payload, payload + PAYLOAD_SIZE), in_function, (path, path + PATH_SIZE))


def program_id(title_id: str) -> int:
    """패치 대상 타이틀 ID → Luma가 보는 프로그램 ID(업데이트 0004000E…는 본편 00040000…)."""
    value = int(title_id, 16)
    if value >> 32 == 0x0004000E:
        value = (0x00040000 << 32) | (value & 0xFFFFFFFF)
    return value


def is_app_or_applet(pid: int) -> bool:
    """Luma가 LayeredFS·지역 흉내를 거는 타이틀(앱·애플릿). 시스템 모듈은 아니다."""
    return ((pid >> 32) & ~0x12) == 0x00040000 or (pid >> 32) == 0x00040030


def _through_trampoline(code: bytes, at: int) -> int:
    """at에서 `push {…}` / `pop {…}`(같은 목록)를 건너뛰고 무조건 `b`이면 그 목적지, 아니면 at.

    Luma는 mount·unmount·register를 `bl`로 부르기만 하므로, 순정 함수로 바로 가는 다리는 순정 함수와 같다.
    """
    pos, pushed = at, None
    for _ in range(4):
        word = _u32(code, pos)
        if word >> 16 == 0xE92D and pushed is None:
            pushed = word & 0xFFFF
        elif word >> 16 == 0xE8BD and pushed == word & 0xFFFF:
            pushed = 0
        elif word >> 24 == 0xEA and pushed in (None, 0):
            offset = word & 0xFFFFFF
            if offset & 0x800000:
                offset -= 0x1000000
            return pos + 8 + offset * 4
        else:
            return at
        pos += 4
    return at


@dataclass
class Verdict:
    problems: list[str]
    # 순정 코드에서는 Luma가 LayeredFS 진입점을 찾지 못하고 우리 패치를 건 코드에서는 찾는다(전자 설명서 뷰어).
    # 이런 타이틀은 우리 code.ips 없이 romfs만 남으면 그 앱을 열 때 로더가 멈춘다
    needs_code: bool = False


def check(title_id: str, exheader: bytes, original: bytes, patched: bytes, ours: set[int], *,
          romfs: bool, layeredfs_possible: bool = True) -> Verdict:
    """우리 패치를 건 코드가 Luma 로더와 부딪히는 곳의 설명 목록(없으면 빈 목록).

    ours: 우리 패치가 쓰는 code.bin 오프셋(IPS 레코드 범위).
    romfs: 이 모듈이 RomFS 파일을 올린다. 올리지 않아도 다른 프로젝트가 romfs를 두면 LayeredFS가 걸리므로 앱·애플릿은 늘 본다.
    layeredfs_possible: False면(memolib) Luma가 이 타이틀에 LayeredFS를 걸 수 없다고 정해 둔 것이라 LayeredFS는 보지 않는다
    (그 대신 본체 도구가 그 폴더의 romfs를 위험으로 알린다, apps/k3ee-rs core/luma.rs HAZ_ROMFS).
    """
    layout = Layout.parse(exheader)
    pid = program_id(title_id)
    problems: list[str] = []

    touched, _ = builtin_patches(pid, original, layout)
    hits = sorted(ours & touched.keys())
    if hits:
        what = sorted({touched[i] for i in hits})
        problems.append(f"0x{0x100000 + hits[0]:06X} 등 {len(hits)}바이트: Luma 내장 패치 자리를 고친다({', '.join(what)})")

    if not is_app_or_applet(pid) or not layeredfs_possible:
        return Verdict(problems)
    stock = layeredfs(original, layout)
    mine = layeredfs(patched, layout)
    if mine is None:
        if stock is not None:
            problems.append("우리 패치를 건 코드에서 Luma가 LayeredFS 진입점·자리를 찾지 못한다(romfs가 있으면 로더가 멈춘다)")
        elif romfs:
            problems.append("Luma가 이 타이틀에서 LayeredFS 진입점을 찾지 못한다(올리는 RomFS 파일 때문에 로더가 멈춘다)")
        return Verdict(problems)
    if stock is not None:
        for name in ("mount", "unmount", "register", "tryopen", "direct"):
            want, got = stock.symbols[name], mine.symbols[name]
            if got == want:
                continue
            if name in ("mount", "unmount", "register") and got is not None and _through_trampoline(patched, got) == want:
                continue                      # 순정 함수로 바로 가는 다리(배지 뽑기 센터 설치본의 register)
            problems.append(f"Luma가 찾는 FS 함수({name}) 자리가 바뀐다: "
                            f"{'없음' if want is None else hex(0x100000 + want)} → {'없음' if got is None else hex(0x100000 + got)}")
        if mine.update_mount != stock.update_mount:
            problems.append(f"Luma가 고르는 업데이트 RomFS 이름이 {stock.update_mount} → {mine.update_mount}로 바뀐다(우리 문자열 때문)")
        if (mine.payload, mine.path) != (stock.payload, stock.path):
            problems.append("Luma LayeredFS 재지정 코드·경로 자리가 순정과 달라진다")
    for name in ("direct", "tryopen"):
        at = mine.symbols[name]
        if at is not None and ours & set(range(at, at + 4)):
            problems.append(f"0x{0x100000 + at:06X}: Luma가 첫 명령을 옮겨 놓고 분기로 바꾸는 FS 함수({name})의 첫 명령을 고친다")
    for (start, end), what in ((mine.payload, "LayeredFS 재지정 코드(함수를 덮는 자리)" if mine.payload_in_function else "LayeredFS 재지정 코드"),
                               (mine.path, "LayeredFS 경로")):
        hit = sorted(ours & set(range(start, end)))
        if hit:
            problems.append(f"0x{0x100000 + hit[0]:06X} 등 {len(hit)}바이트: Luma가 덮어쓰는 {what} 자리(0x{0x100000 + start:06X}~)를 고친다")
    return Verdict(problems, needs_code=stock is None)


def layeredfs_possible(title_id: str, exheader: bytes, code: bytes) -> bool:
    """Luma가 이 코드(패치를 건 것)에 LayeredFS를 걸 수 있는가(앱·애플릿이고 진입점·자리를 찾는다)."""
    return is_app_or_applet(program_id(title_id)) and layeredfs(code, Layout.parse(exheader)) is not None
