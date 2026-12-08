"""Create a 3DS preparation recipe from pinned, decrypted CIA inputs and a known output."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import json
import mmap
from pathlib import Path
import struct
import zlib


HEADER = struct.Struct("<8sQ5I32s")
SOURCE = struct.Struct("<QI32s")
COMMAND = struct.Struct("<BII")
MAX_BODY = 0x70000000
ANCHOR = 32
MIN_SPAN = 128
SOURCE_STEP = 256
OUTPUT_STEP = 16
EXTEND_BLOCK = 65536
ZERO = 0xFE
LITERAL = 0xFF
DEFLATE = 0xFD
LITERAL_BLOCK = 128 * 1024


@dataclass
class Image:
    data: mmap.mmap
    tid: int
    version: int
    tmd: bytes
    start: int
    size: int

    def body_hash(self) -> bytes:
        return hashlib.sha256(memoryview(self.data)[self.start:self.start + self.size]).digest()


def align(n: int) -> int:
    return (n + 63) & ~63


def open_image(stack: ExitStack, path: Path) -> Image:
    stream = stack.enter_context(path.open("rb"))
    data = stack.enter_context(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))
    head, _, _, cert, ticket, tmd_size, _, size = struct.unpack_from("<IHHIIIIQ", data)
    tmd_start = align(head) + align(cert) + align(ticket)
    body = tmd_start + align(tmd_size)
    tmd = data[tmd_start:tmd_start + tmd_size]
    if head != 0x2020 or not (0xB04 <= tmd_size <= 65536 and 0 < size <= MAX_BODY) or len(data) < body + size:
        raise ValueError(f"CIA 구성이 잘못됐습니다. {path.name}")
    if tmd[:4] != b"\0\1\0\4":
        raise ValueError(f"지원하는 TMD가 아닙니다. {path.name}")
    tid, = struct.unpack_from(">Q", tmd, 0x18C)
    version, count = struct.unpack_from(">HH", tmd, 0x1DC)
    if tmd_size != 0xB04 + 0x30 * count:
        raise ValueError(f"TMD 콘텐츠 목록이 잘못됐습니다. {path.name}")
    # The body is the raw concatenation of included contents. The input header's bitmap
    # accommodates optional DLC contents that were absent from the user's own CIA.
    total = 0
    for i in range(count):
        _, index, kind, length = struct.unpack_from(">IHHQ", tmd, 0xB04 + 0x30 * i)
        if not data[0x20 + index // 8] & (0x80 >> (index % 8)):
            continue
        if kind & 1 or total + length > size:
            raise ValueError(f"복호화 CIA가 필요합니다. {path.name}")
        if length >= 0x200 and data[body + total + 0x100:body + total + 0x104] == b"NCCH":
            if not data[body + total + 0x18F] & 4:
                raise ValueError(f"복호화된 NCCH가 필요합니다. {path.name}")
        total += length
    if total != size:
        raise ValueError(f"포함된 콘텐츠의 크기가 맞지 않습니다. {path.name}")
    return Image(data, tid, version, tmd, body, size)


def prefix_length(a: mmap.mmap, at: int, b: mmap.mmap, bt: int, limit: int) -> int:
    found = ANCHOR
    while found < limit:
        n = min(limit - found, EXTEND_BLOCK)
        av = a[at + found:at + found + n]
        bv = b[bt + found:bt + found + n]
        if av != bv:
            return found + next(i for i, (x, y) in enumerate(zip(av, bv, strict=True)) if x != y)
        found += n
    return found


def write_literals(recipe, data: mmap.mmap, start: int, end: int, *, compressed: bool) -> int:
    blocks = 0
    for at in range(start, end, LITERAL_BLOCK):
        raw = data[at:min(end, at + LITERAL_BLOCK)]
        packed = zlib.compress(raw, level=6) if compressed else raw
        if len(packed) < len(raw):
            recipe.write(COMMAND.pack(DEFLATE, len(packed), len(raw)))
            recipe.write(packed)
            blocks += 1
        else:
            recipe.write(COMMAND.pack(LITERAL, 0, len(raw)))
            recipe.write(raw)
    return blocks


def build_recipe(target: Path, source_paths: list[Path], output: Path, *, compress: bool = True) -> dict:
    if not 1 <= len(source_paths) <= 6:
        raise ValueError("원본은 1~6개여야 합니다.")
    if output.resolve() in [path.resolve() for path in (target, *source_paths)]:
        raise ValueError("차이 패키지는 입력과 별도 파일이어야 합니다.")
    with ExitStack() as stack:
        sources = [open_image(stack, p) for p in source_paths]
        goal = open_image(stack, target)
        if goal.tid >> 32 not in (0x0004000E, 0x0004008C):
            raise ValueError("업데이트 또는 추가 콘텐츠만 만들 수 있습니다.")
        total = sum(struct.unpack_from(">Q", goal.tmd, at + 8)[0]
                    for at in range(0xB04, len(goal.tmd), 0x30))
        if total != goal.size:
            raise ValueError("출력 CIA의 TMD에는 포함된 콘텐츠만 있어야 합니다.")
        issuer = next((i for i, src in enumerate(sources) if src.tid == goal.tid), None)
        if issuer is None:
            raise ValueError("출력과 같은 타이틀의 원본 CIA가 필요합니다.")
        empty = bytes(ANCHOR)
        anchors = {}
        step = OUTPUT_STEP if sum(src.size for src in sources) <= 32 * 1024 * 1024 else SOURCE_STEP
        for i, src in enumerate(sources):
            for at in range(0, src.size - ANCHOR + 1, step):
                key = src.data[src.start + at:src.start + at + ANCHOR]
                if key != empty:
                    anchors.setdefault(key, (i, at))

        copied = literals = zeros = compressed_blocks = 0
        with output.open("xb") as recipe:
            recipe.write(HEADER.pack(b"K3EECIA2" if compress else b"K3EECIA1",
                                     goal.tid, goal.version, len(sources), issuer,
                                     len(goal.tmd), goal.size, goal.body_hash()))
            for src in sources:
                recipe.write(SOURCE.pack(src.tid, src.size, src.body_hash()))
            recipe.write(goal.tmd)

            position = pending = 0
            while position + ANCHOR <= goal.size:
                start = goal.start + position
                key = goal.data[start:start + ANCHOR]
                if key == empty:
                    length = ANCHOR
                    while position + length < goal.size:
                        n = min(EXTEND_BLOCK, goal.size - position - length)
                        following = goal.data[start + length:start + length + n]
                        if following.count(0) != n:
                            length += next(i for i, v in enumerate(following) if v)
                            break
                        length += n
                    kind, source_offset = ZERO, 0
                elif key in anchors:
                    kind, source_offset = anchors[key]
                    src = sources[kind]
                    limit = min(goal.size - position, src.size - source_offset)
                    length = prefix_length(goal.data, start, src.data, src.start + source_offset, limit)
                else:
                    position += OUTPUT_STEP
                    continue
                # A tiny copy record is cheaper to supply as literal bytes than to seek to
                # another part of a slow SD card for each occurrence.
                if length < MIN_SPAN:
                    position += OUTPUT_STEP
                    continue
                if pending < position:
                    compressed_blocks += write_literals(recipe, goal.data, goal.start + pending, start, compressed=compress)
                    literals += position - pending
                recipe.write(COMMAND.pack(kind, source_offset, length))
                if kind == ZERO:
                    zeros += length
                else:
                    copied += length
                pending = position + length
                position = (pending + OUTPUT_STEP - 1) & ~(OUTPUT_STEP - 1)
            if pending < goal.size:
                compressed_blocks += write_literals(recipe, goal.data, goal.start + pending,
                                                    goal.start + goal.size, compressed=compress)
                literals += goal.size - pending
        return {"title": f"{goal.tid:016X}", "version": goal.version, "recipe_bytes": output.stat().st_size,
                "body_bytes": goal.size, "copied": copied, "zeros": zeros, "literal": literals,
                "compressed_blocks": compressed_blocks,
                "inputs": [{"title": f"{src.tid:016X}", "version": src.version, "file": f"input{i}.cia"}
                           for i, src in enumerate(sources, 1)]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--raw-literals", action="store_true", help="이전 관리 앱에서 읽을 수 있는 형식으로 생성")
    parser.add_argument("sources", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps(build_recipe(args.target, args.sources, args.out, compress=not args.raw_literals),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
