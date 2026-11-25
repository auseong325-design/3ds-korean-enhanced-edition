"""extract_title.py가 푼 폴더에서 Ghidra용 ELF를 만든다.

    .venv\Scripts\python.exe scripts\code2elf.py workspace\extracted\kor\000400300000A902_v15361

exheader.bin과 exefs/code.bin을 읽어 같은 폴더에 <이름>.elf를 쓴다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 콘솔 인코딩(cp949 등)으로 못 쓰는 글자가 있어도 죽지 않게 한다
for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from k3ee.code2elf import convert, parse_exheader  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dirs", nargs="+", type=Path, help="추출된 타이틀 폴더")
    args = parser.parse_args()
    for folder in args.dirs:
        cs = parse_exheader((folder / "exheader.bin").read_bytes())
        out = convert(folder)
        print(
            f"{out}\n  .text {cs.text_addr:08X}+{cs.text_pages * 0x1000:X}  .rodata {cs.rodata_addr:08X}"
            f"  .data {cs.data_addr:08X}  .bss {cs.bss_addr:08X}+{cs.bss_size:X}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
