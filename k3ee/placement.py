"""코드 패치가 고치는 자리를 대상 타이틀의 구획(.text/.rodata/.data)과 견준다.

code.bin은 세 구획을 쪽(0x1000) 단위로 이어 붙인 것이고, 실기에서는 .text와 .rodata가 읽기 전용,
.data 바로 뒤(`data.addr + data.size`)부터 .bss가 이어진다. 새 코드와 표는 구획 끝의 쪽 여백에 두는데,
아래 경우는 조립이 되더라도 실기에서 깨진다(2026-12-04 점검에서 실제로 나온 것들):

- 표가 .rodata 여백을 넘어 다음 쪽의 .data 초깃값을 덮는다(HOME 메뉴 이름 표가 0x329000을 0x1A바이트 넘었다).
- .data 끝 여백은 파일에서는 0이지만 실기에서는 .bss의 첫 부분이라 프로그램이 쓴다.
- Luma LayeredFS는 .text 끝 여백의 맨 앞에 페이로드(v13.5에서 0x114바이트)를, .rodata 끝 여백의 맨 앞에
  경로 문자열을 code.ips 적용 뒤에 덮어쓴다. 여백이 페이로드보다 작으면 Luma는 다른 자리를 쓴다.

build_fragments가 조각을 만들 때마다 부르고, 문제가 있으면 빌드를 멈춘다.
"""

from __future__ import annotations

import struct

BASE = 0x100000
PAGE = 0x1000
LAYERED_CODE = 0x114     # Luma v13.5 romfs 재지정 페이로드
LAYERED_PATH = 0x26      # /luma/titles/<TID>/romfs 경로 문자열
# 다른 Luma 판에서 페이로드가 커져도 닿지 않게 두는 틈. 경로는 길이가 정해져 있지만 페이로드는 Luma가 기능을 더하면 커진다.
# 2026-12-07까지는 0x20이라 본체 설정의 코드가 페이로드 끝에서 0x34바이트 뒤에 있었다(docs/TESTING.md T64)
CODE_GUARD = 0x200
PATH_GUARD = 0x1A


def segments(exheader: bytes) -> dict[str, tuple[int, int, int]]:
    """{구획: (주소, 쪽 끝 주소, 쓰인 끝 주소)}"""
    out = {}
    for name, offset in (("text", 0x10), ("rodata", 0x20), ("data", 0x30)):
        address, pages, size = struct.unpack_from("<III", exheader, offset)
        out[name] = (address, address + pages * PAGE, address + size)
    return out


def check(exheader: bytes, code_size: int, ranges: list[tuple[int, int]], *, layeredfs: bool = True) -> list[str]:
    """ranges는 code.bin 안의 [시작, 끝) 오프셋(k3ee.ips.ips_ranges). 문제 설명 목록을 돌려준다(없으면 빈 목록)."""
    layout = segments(exheader)
    base = layout["text"][0]
    problems: list[str] = []
    for start, end in sorted(ranges):
        a, b = start + base, end + base
        if end > code_size:
            problems.append(f"{a:#x}~{b:#x}: code.bin 밖이다")
            continue
        for name, (address, page_end, used_end) in layout.items():
            lo, hi = max(a, address), min(b, page_end)
            if lo >= hi:
                continue
            if name == "data":
                where = ".bss가 시작되는 .data 끝 여백" if hi > used_end else ".data 초깃값"
                problems.append(f"{lo:#x}~{hi:#x}: {where}을 고친다")
                continue
            if hi <= used_end or not layeredfs:
                continue
            payload, guard = (LAYERED_CODE, CODE_GUARD) if name == "text" else (LAYERED_PATH, PATH_GUARD)
            if page_end - used_end < payload:
                continue                      # 여백이 모자라 Luma가 이 자리를 쓰지 않는다
            if max(lo, used_end) < used_end + payload + guard:
                problems.append(f"{max(lo, used_end):#x}~{hi:#x}: Luma LayeredFS가 덮어쓰는 .{name} 끝 여백"
                                f"({used_end:#x}~{used_end + payload + guard:#x})과 겹친다")
        if not any(address <= a and b <= page_end for address, page_end, _ in layout.values()):
            problems.append(f"{a:#x}~{b:#x}: 한 구획 안에 들어 있지 않다(구획 경계를 넘거나 구획 밖이다)")
    return problems
