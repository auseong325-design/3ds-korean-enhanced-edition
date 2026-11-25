r"""NS 시스템 모듈이 시작할 때 만드는 타이틀 ID 표를 에뮬레이션으로 뽑는다.

NS는 지역별 타이틀 ID 표를 상수로 두지 않고 정적 초기화 함수에서 계산해 .bss/.data에
써넣는다. 그 함수만 unicorn으로 돌려 쓰인 메모리를 읽는다.

사용: .venv\Scripts\python.exe scripts\analysis\ns_tables.py [추출 폴더]
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from capstone import CS_ARCH_ARM, CS_MODE_ARM, Cs
from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_ARM, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from k3ee.code2elf import parse_exheader  # noqa: E402
from k3ee.paths import EXTRACTED  # noqa: E402

for _s in (sys.stdout, sys.stderr):
    _s.reconfigure(errors="replace")

STOP = 0x0FF00000
STACK = 0x0E000000


def find_init_functions(code: bytes, base: int) -> list[tuple[int, int]]:
    """`sub sp, sp, #큰값`으로 시작하고 64비트 저장을 잔뜩 하는 함수 후보."""
    out = []
    for off in range(0, len(code) - 8, 4):
        w0, w1 = struct.unpack_from("<II", code, off)
        if (w0 & 0xFFFF0000) == 0xE92D0000 and (w1 & 0xFFFFF000) == 0xE24DD000:
            # 끝 찾기
            end = off + 8
            while end < len(code) - 4:
                w = struct.unpack_from("<I", code, end)[0]
                if (w & 0xFFFF8000) == 0xE8BD8000:
                    break
                end += 4
            if end - off > 0x400:
                out.append((base + off, base + end))
    return out


def run(extracted: Path, start: int, end: int) -> dict[int, int]:
    code = (extracted / "exefs" / "code.bin").read_bytes()
    cs = parse_exheader((extracted / "exheader.bin").read_bytes())
    base = cs.text_addr
    total = (cs.data_addr + cs.data_pages * 0x1000 + cs.bss_size + 0xFFF) & ~0xFFF
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(base, total - base)
    uc.mem_write(base, code)
    uc.mem_map(STACK, 0x100000)
    uc.mem_map(STOP, 0x1000)
    uc.reg_write(UC_ARM_REG_SP, STACK + 0x80000)
    uc.reg_write(UC_ARM_REG_LR, STOP)
    writes: dict[int, int] = {}

    def on_write(_uc, _access, addr, size, value, _data):
        if not (STACK <= addr < STACK + 0x100000):
            for i in range(size):
                writes[addr + i] = (value >> (8 * i)) & 0xFF

    uc.hook_add(UC_HOOK_MEM_WRITE, on_write)
    uc.emu_start(start, STOP, count=200000)
    return writes


def main() -> int:
    extracted = Path(sys.argv[1]) if len(sys.argv) > 1 else next((EXTRACTED / "common").glob("0004013000008002_v*"))
    code = (extracted / "exefs" / "code.bin").read_bytes()
    cs = parse_exheader((extracted / "exheader.bin").read_bytes())
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    for start, end in find_init_functions(code, cs.text_addr):
        body = code[start - cs.text_addr : end - cs.text_addr]
        calls = [i for i in md.disasm(body, start) if i.mnemonic in ("bl", "blx")]
        print(f"== 함수 {start:#x}..{end:#x} (bl {len(calls)}개)")
        if calls:
            continue
        writes = run(extracted, start, end)
        if not writes:
            continue
        lo, hi = min(writes), max(writes)
        print(f"   쓴 범위 {lo:#x}..{hi:#x} ({len(writes)} 바이트)")
        buf = bytearray(hi + 1 - lo)
        for a, v in writes.items():
            buf[a - lo] = v
        for o in range(0, len(buf) - 7, 8):
            if all((lo + o + k) in writes for k in range(8)):
                v = struct.unpack_from("<Q", buf, o)[0]
                print(f"   {lo + o:#x}: {v:016X}")
            else:
                part = [f"{buf[o+k]:02X}" if (lo + o + k) in writes else "--" for k in range(8)]
                if any(p != "--" for p in part):
                    print(f"   {lo + o:#x}: {' '.join(part)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
