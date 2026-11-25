r"""추출한 타이틀의 code.bin 일부를 역어셈블한다.

사용: .venv\Scripts\python.exe scripts\analysis\dis.py <추출 폴더> <주소(16진)> [길이=0x100] [--thumb] [--func]
  --func  주소가 속한 함수(앞쪽 push ~ 뒤쪽 pop pc/bx lr)를 통째로 보여 준다(ARM 전용 어림).
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from capstone import CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB, Cs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from k3ee.code2elf import parse_exheader  # noqa: E402

for _s in (sys.stdout, sys.stderr):
    _s.reconfigure(errors="replace")


def load(folder: Path):
    code = (folder / "exefs" / "code.bin").read_bytes()
    cs = parse_exheader((folder / "exheader.bin").read_bytes())
    return code, cs


def func_bounds(code: bytes, off: int) -> tuple[int, int]:
    s = off & ~3
    while s > 0:
        w = struct.unpack_from("<I", code, s)[0]
        if (w & 0xFFFF4000) == 0xE92D4000:
            break
        s -= 4
    e = off & ~3
    while e < len(code) - 4:
        w = struct.unpack_from("<I", code, e)[0]
        if (w & 0xFFFF8000) == 0xE8BD8000 or w == 0xE12FFF1E:
            break
        e += 4
    return s, e + 4


def disasm(code: bytes, base: int, off: int, length: int, thumb: bool = False) -> list[str]:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB if thumb else CS_MODE_ARM)
    md.skipdata = True
    out = []
    for i in md.disasm(code[off : off + length], base + off):
        note = ""
        if "[pc, #" in i.op_str and i.mnemonic.startswith("ldr") and not thumb:
            try:
                disp = int(i.op_str.split("[pc, #")[1].rstrip("]"), 0)
                lit = i.address + 8 + disp - base
                note = f"   ; ={struct.unpack_from('<I', code, lit)[0]:#x}"
            except (ValueError, struct.error):
                pass
        out.append(f"{i.address:08X}  {i.bytes.hex():<8}  {i.mnemonic} {i.op_str}{note}")
    return out


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    folder, addr = Path(args[0]), int(args[1], 16)
    length = int(args[2], 16) if len(args) > 2 else 0x100
    code, cs = load(folder)
    off = addr - cs.text_addr
    if "--func" in sys.argv:
        s, e = func_bounds(code, off)
        off, length = s, e - s
    print("\n".join(disasm(code, cs.text_addr, off, length, "--thumb" in sys.argv)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
