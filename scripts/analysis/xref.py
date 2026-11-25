r"""code.bin에서 주소를 가리키는 곳을 찾는다: ARM bl/b 분기와 리터럴 풀의 32비트 값.

사용: .venv\Scripts\python.exe scripts\analysis\xref.py <추출 폴더> <주소(16진)> [...]
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from k3ee.code2elf import parse_exheader  # noqa: E402


def xrefs(code: bytes, base: int, text_size: int, target: int) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {"bl": [], "b": [], "lit": []}
    for off in range(0, min(text_size, len(code)) - 3, 4):
        w = struct.unpack_from("<I", code, off)[0]
        if (w & 0x0E000000) == 0x0A000000 and (w >> 28) != 0xF:
            imm = w & 0xFFFFFF
            if imm & 0x800000:
                imm -= 0x1000000
            if base + off + 8 + imm * 4 == target:
                out["bl" if w & 0x01000000 else "b"].append(base + off)
    for off in range(0, len(code) - 3, 4):
        if struct.unpack_from("<I", code, off)[0] == target:
            out["lit"].append(base + off)
    return out


def main() -> int:
    folder = Path(sys.argv[1])
    code = (folder / "exefs" / "code.bin").read_bytes()
    cs = parse_exheader((folder / "exheader.bin").read_bytes())
    for a in sys.argv[2:]:
        r = xrefs(code, cs.text_addr, cs.text_pages * 0x1000, int(a, 16))
        print(a, {k: [f"{x:#x}" for x in v] for k, v in r.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
