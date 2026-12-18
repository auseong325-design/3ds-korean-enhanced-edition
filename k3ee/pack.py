"""차이 팩(`*.k3k`, "K3EEPAK3")을 만들고 풀어 본다. 본체 도구(apps/k3ee-rs)의 src/core/pack.rs와 같은 형식이다.

팩은 **설치된 타이틀의 RomFS**(본체의 FS가 돌려주는 레벨 3 바이트)와 팩에 든 새 데이터로 목표 CIA를 다시 만드는
지시서다. 원본이 CIA 파일이 아니라 설치된 타이틀이므로, 사용자의 CIA가 암호화돼 있든 어디서 났든 설치만 되면 쓸 수 있다.
원본을 하나도 주지 않으면 새 데이터만으로 된 팩이 된다(광장의 정발 복원 팩: 실기 FS가 설치된 SD 타이틀을 열어 주지 않는다, TESTING T109).

    머리 0x80(리틀 엔디언)
      00 "K3EEPAK3"   08 목표 타이틀 ID(u64)   10 목표 버전(u16)   12 원본 수(u16)
      14 표본 수(u32)  18 지시 수(u32)          1C 설치할 곳('N'|'S')
      20 결과 크기(u64) 28 새 데이터 크기(u64)   30 결과 SHA-256   50 머리(이 칸은 0)+표의 SHA-256
      70 되돌릴 정발 버전(u16)  72 그 값이 있음(1)
    원본 0x18   {타이틀 ID u64, 버전 u16, 콘텐츠 번호 u16, 'N'|'S', 0×3, 읽는 끝 u64}
    표본 0x30   {원본 번호 u16(0xFFFF = 목표), 콘텐츠 번호 u16, 길이 u32, 위치 u64, SHA-256}
    지시 0x10   {종류 u8, 0, 원본 번호 u16, 길이 u32, 값 u64}
                0 복사(값 = 원본 RomFS 안 위치)  1 압축(zlib, 값 = 압축 크기)  2 0 채움  3 그대로
    새 데이터   지시 순서대로 이어 붙인 것
"""

from __future__ import annotations

import hashlib
import mmap
import struct
import zlib
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from . import sarc
from .build import BuildError

MAGIC = b"K3EEPAK3"
HEAD = 0x80
BLOCK_MAX = 0x40000
TARGET = 0xFFFF
OP_COPY, OP_DEFLATE, OP_ZERO, OP_STORED = 0, 1, 2, 3
MAX_OPS = 262144              # 본체가 표를 통째로 메모리에 올린다(지시 하나 16바이트)
MAX_SOURCES = 4096

ANCHOR = 32                   # 원본에서 같은 자리를 찾는 열쇠 길이
MIN_SPAN = 512                # 이보다 짧은 복사는 새 데이터로 싣는다(SD에서 자리를 옮겨 읽는 값이 더 든다)
OUTPUT_STEP = 16              # RomFS의 파일 자료는 16바이트 경계에 놓인다
SOURCE_STEP = 256
EXTEND = 65536
PROBE = 0x4000
RUN_MAX = 0x40000000          # 지시 하나의 길이(u32) 한도 안쪽

# 실기 FS는 본체 저장 메모리의 시스템 앱·애플릿(위 32비트 00040010·00040030)의 RomFS를 SaveDataAndContent 아카이브로
# 열어 주지 않는다(FS 결과 D9004676 = 설명 630, 2026-12-07 실기 점검 보고서, docs/TESTING.md T68). 같은 길로 SD의 업데이트·추가 콘텐츠와
# 시스템 데이터 아카이브(0004001B)는 열리고, 같은 타이틀의 ExeFS도 열린다. Azahar는 모두 열어 주므로 에뮬레이터 시험으로는 드러나지 않는다.
NAND_ROMFS_REFUSED = (0x00040010, 0x00040030)

_SOURCE = struct.Struct("<QHHc3xQ")
_PROBE = struct.Struct("<HHIQ32s")
_OP = struct.Struct("<BxHIQ")


def _align(n: int) -> int:
    return (n + 63) & ~63


@dataclass
class Content:
    index: int
    size: int
    offset: int                       # CIA 파일 안 위치
    level3: tuple[int, int] | None    # RomFS 레벨 3의 (파일 안 위치, 크기)


@dataclass
class Cia:
    path: Path
    data: mmap.mmap
    tid: int
    version: int
    contents: list[Content]

    @property
    def media(self) -> bytes:
        return b"S" if self.tid >> 32 in (0x00040000, 0x00040002, 0x0004000E, 0x0004008C) else b"N"


def level3_span(data, base: int, size: int) -> tuple[int, int] | None:
    """평문 NCCH 콘텐츠 안 RomFS 레벨 3의 (위치, 크기). 본체의 FS가 설치된 콘텐츠에서 돌려주는 바이트와 같은 범위다."""
    if size < 0x200 or data[base + 0x100:base + 0x104] != b"NCCH":
        return None
    romfs, length = (n * 0x200 for n in struct.unpack_from("<II", data, base + 0x1B0))
    if length < 0x60 or romfs + length > size or data[base + romfs:base + romfs + 4] != b"IVFC":
        return None
    if not data[base + 0x18F] & 4:
        raise BuildError("복호화된 NCCH가 필요합니다(원본 CIA를 복호화한 것으로 준비하십시오).")
    master, = struct.unpack_from("<I", data, base + romfs + 8)
    level3, = struct.unpack_from("<Q", data, base + romfs + 0x44)
    block = 1 << min(struct.unpack_from("<I", data, base + romfs + 0x4C)[0], 20)
    start = (0x60 + master + block - 1) // block * block
    if start + level3 > length:
        return None
    return base + romfs + start, level3


def write_source_folder(out: Path, title_id: int, version: int, images: dict[int, Path]) -> None:
    """RomFS 이미지(IVFC, 3dstool이 만든 것)들로 ｢원본 폴더｣를 만든다. 원본 CIA 파일이 없을 때 CIA 대신 원본으로 넘긴다.

    폴더에는 `data.bin`(콘텐츠마다 레벨 3 바이트를 이어 붙인 것)과 `source.json`이 놓인다.
    """
    import json

    out.mkdir(parents=True)
    contents, at = [], 0
    with (out / "data.bin").open("wb") as sink:
        for index in sorted(images):
            data = images[index].read_bytes()
            if data[:4] != b"IVFC":
                raise BuildError(f"{images[index].name}: RomFS 이미지가 아닙니다.")
            master, = struct.unpack_from("<I", data, 8)
            size, = struct.unpack_from("<Q", data, 0x44)
            block = 1 << min(struct.unpack_from("<I", data, 0x4C)[0], 20)
            start = (0x60 + master + block - 1) // block * block
            sink.write(data[start:start + size])
            contents.append({"index": index, "offset": at, "size": size})
            at += size
    (out / "source.json").write_text(json.dumps({"title": f"{title_id:016X}", "version": version, "contents": contents}, indent=1), "utf-8")


def _open_folder(stack: ExitStack, path: Path) -> Cia:
    import json

    info = json.loads((path / "source.json").read_text("utf-8"))
    stream = stack.enter_context((path / "data.bin").open("rb"))
    data = stack.enter_context(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))
    contents = [Content(c["index"], c["size"], c["offset"], (c["offset"], c["size"])) for c in info["contents"]]
    if any(c.offset + c.size > len(data) for c in contents):
        raise BuildError(f"{path.name}: data.bin이 source.json보다 짧습니다.")
    return Cia(path, data, int(info["title"], 16), info["version"], contents)


def open_cia(stack: ExitStack, path: Path) -> Cia:
    if path.is_dir():
        return _open_folder(stack, path)
    stream = stack.enter_context(path.open("rb"))
    data = stack.enter_context(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))
    head, _type, _ver, cert, ticket, tmd_size, _meta, body_size = struct.unpack_from("<IHHIIIIQ", data)
    if head != 0x2020 or not 0xB04 <= tmd_size <= 0xB04 + 0x30 * 65535:
        raise BuildError(f"{path.name}: CIA 머리가 아닙니다.")
    tmd_at = _align(head) + _align(cert) + _align(ticket)
    body = tmd_at + _align(tmd_size)
    tmd = data[tmd_at:tmd_at + tmd_size]
    tid, = struct.unpack_from(">Q", tmd, 0x18C)
    version, count = struct.unpack_from(">HH", tmd, 0x1DC)
    if tmd_size != 0xB04 + 0x30 * count or len(data) < body + body_size:
        raise BuildError(f"{path.name}: TMD나 크기가 맞지 않습니다.")
    contents, at = [], body
    for i in range(count):
        _cid, index, kind, size = struct.unpack_from(">IHHQ", tmd, 0xB04 + 0x30 * i)
        if not data[0x20 + index // 8] & (0x80 >> (index % 8)):
            continue                                   # 이 CIA에 들어 있지 않은 콘텐츠(DLC)
        if kind & 1:
            raise BuildError(f"{path.name}: 암호화된 CIA입니다. 팩을 만들 때는 복호화한 CIA가 필요합니다.")
        if hashlib.sha256(data[at:at + size]).digest() != tmd[0xB04 + 0x30 * i + 0x10:0xB04 + 0x30 * i + 0x30]:
            raise BuildError(f"{path.name}: 콘텐츠 {index}의 해시가 TMD와 다릅니다.")
        contents.append(Content(index, size, at, level3_span(data, at, size)))
        at += size                                     # 콘텐츠는 사이 채움 없이 이어 붙어 있다
    return Cia(path, data, tid, version, contents)


@dataclass
class _Span:
    """원본 하나: 설치된 타이틀의 콘텐츠 하나의 RomFS."""
    cia: Cia
    index: int
    start: int
    size: int
    need: int = 0
    number: int = -1


def _common_suffix(a, a_end: int, b, b_end: int, limit: int) -> int:
    """a[..a_end]와 b[..b_end]가 끝에서부터 같은 길이(`limit`까지)."""
    found = 0
    while found < limit:
        n = min(limit - found, 4096)
        av, bv = a[a_end - found - n:a_end - found], b[b_end - found - n:b_end - found]
        if av == bv:
            found += n
            continue
        return found + next(i for i in range(n) if av[n - 1 - i] != bv[n - 1 - i])
    return found


def _common_prefix(a, at: int, b, bt: int, limit: int) -> int:
    found = 0
    while found < limit:
        n = min(limit - found, EXTEND)
        av, bv = a[at + found:at + found + n], b[bt + found:bt + found + n]
        if av == bv:
            found += n
            continue
        return found + next(i for i in range(n) if av[i] != bv[i])
    return found


def _zero_run(data, at: int, end: int) -> int:
    length = 0
    while at + length < end:
        chunk = data[at + length:min(end, at + length + EXTEND)]
        if chunk.count(0) == len(chunk):
            length += len(chunk)
            continue
        return length + next(i for i, value in enumerate(chunk) if value)
    return length


def _probe(source: int, index: int, data, base: int, offset: int, length: int) -> bytes:
    return _PROBE.pack(source, index, length, offset, hashlib.sha256(data[base + offset:base + offset + length]).digest())


def _member_copies(source: bytes, target: bytes):
    """바뀐 멤버 안에서도 같은 구간을 찾는다. 재압축으로 위치가 바뀔 수 있다."""
    if source == target:
        if source:
            yield 0, 0, len(source)
        return
    anchor = 16
    anchors = {source[at:at + anchor]: at for at in range(0, len(source) - anchor + 1, 16)}
    position = written = 0
    while position + anchor <= len(target):
        at = anchors.get(target[position:position + anchor])
        if at is not None:
            back = _common_suffix(target, position, source, at, min(position - written, at))
            bound = min(len(source) - at, len(target) - position)
            forward = anchor + _common_prefix(target, position + anchor, source, at + anchor, bound - anchor)
            if back + forward >= 48:
                yield position - back, at - back, back + forward
                written = position = position + forward
                continue
        position += 1


def sarc_resource_pack(stock: bytes, target: bytes, tid: int, version: int) -> bytes:
    """설치된 SD 업데이트의 SARC에서 같은 멤버를 복사해 교체 파일을 만드는 팩."""
    before, after = sarc.read(stock), sarc.read(target)
    source_positions = sarc.file_starts(stock)
    target_positions = sarc.file_starts(target)
    copies = sorted((target_positions[name] + start, source_positions[name] + offset, length)
                    for name, data in after.items() if name in before
                    for start, offset, length in _member_copies(before[name], data))
    if not copies:
        raise BuildError("원본과 동일한 SARC 멤버를 찾지 못했습니다.")
    ops, literals = bytearray(), bytearray()

    def literal(start: int, end: int) -> None:
        for offset in range(start, end, BLOCK_MAX):
            raw = target[offset:min(offset + BLOCK_MAX, end)]
            packed = zlib.compress(raw, 9)
            if len(packed) < len(raw):
                ops.extend(_OP.pack(OP_DEFLATE, 0, len(raw), len(packed)))
                literals.extend(packed)
            else:
                ops.extend(_OP.pack(OP_STORED, 0, len(raw), 0))
                literals.extend(raw)

    position = 0
    need = 0
    for start, offset, length in copies:
        if start < position:
            raise BuildError("SARC 멤버의 범위가 겹칩니다.")
        literal(position, start)
        ops.extend(_OP.pack(OP_COPY, 0, length, offset))
        position = start + length
        need = max(need, offset + length)
    literal(position, len(target))
    op_count = len(ops) // _OP.size
    if op_count > MAX_OPS:
        raise BuildError("SARC 변경분 지시가 너무 많습니다.")
    probes = b"".join(_probe(0, 0, stock, 0, offset, min(PROBE, len(stock) - offset))
                      for offset in sorted({0, len(stock) // 2, max(0, len(stock) - PROBE)}))
    table = _SOURCE.pack(tid, version, 0, b"S", need) + probes + bytes(ops)
    head = bytearray(HEAD)
    struct.pack_into("<8sQHHIIc3xQQ32s", head, 0, MAGIC, tid, version, 1, len(probes) // _PROBE.size,
                     op_count, b"S", len(target), len(literals), hashlib.sha256(target).digest())
    head[0x50:0x70] = hashlib.sha256(head + table).digest()
    return bytes(head) + table + bytes(literals)


def build_pack(target_path: Path, source_paths: list[Path], out: Path, *, official: int | None = None, undo: bool = False) -> dict:
    """`target_path`(확인을 마친 목표 CIA)를 `source_paths`(정발 CIA, 복호화한 것)가 설치된 본체에서 다시 만드는 팩을 쓴다.

    `undo`: 되돌리기 팩. 목표가 정발 CIA 그 자체이고, 본체 도구는 새 버전을 설치하기 직전에 이 팩으로 정발 CIA를 SD에 만들어 둔다.
    """
    if out.exists():
        raise BuildError(f"{out}: 이미 있습니다.")
    with ExitStack() as stack:
        goal = open_cia(stack, target_path)
        size = len(goal.data)
        spans: list[_Span] = []
        for path in source_paths:
            cia = open_cia(stack, path)
            if cia.media == b"N" and cia.tid >> 32 in NAND_ROMFS_REFUSED:
                raise BuildError(f"{path.name}: 원본 {cia.tid:016X}은 본체 저장 메모리의 시스템 앱이라 실기 도구가 그 RomFS를 읽지 못합니다"
                                 "(FS D9004676, TESTING T68). SD의 업데이트·추가 콘텐츠나 시스템 데이터 아카이브를 원본으로 쓰십시오.")
            spans +=[_Span(cia, c.index, *c.level3) for c in cia.contents if c.level3 and c.level3[1] >= MIN_SPAN]
        if source_paths and not spans:
            raise BuildError("원본 CIA에 RomFS가 있는 콘텐츠가 없습니다.")

        step = OUTPUT_STEP if sum(s.size for s in spans) <= 32 * 1024 * 1024 else SOURCE_STEP
        zero = bytes(ANCHOR)
        anchors: dict[bytes, tuple[int, int]] = {}
        for number, span in enumerate(spans):
            data, start = span.cia.data, span.start
            for at in range(0, span.size - ANCHOR + 1, step):
                key = data[start + at:start + at + ANCHOR]
                if key != zero:
                    anchors.setdefault(key, (number, at))

        # (종류, 원본, 길이, 값) — 새 데이터는 (None, 시작, 끝)으로 적어 두었다가 블록으로 나눈다
        runs: list[tuple] = []
        position = pending = 0

        def flush(until: int) -> None:
            if pending < until:
                runs.append((None, pending, until))

        target = goal.data
        while position + ANCHOR <= size:
            key = target[position:position + ANCHOR]
            if key == zero:
                length = _zero_run(target, position, size)
                if length >= MIN_SPAN:
                    flush(position)
                    runs.append((OP_ZERO, 0, length, 0))
                    pending = position + length
                    position = (pending + OUTPUT_STEP - 1) & ~(OUTPUT_STEP - 1)
                else:
                    position += OUTPUT_STEP
                continue
            hit = anchors.get(key)
            if hit is None:
                position += OUTPUT_STEP
                continue
            number, at = hit
            span = spans[number]
            source, base = span.cia.data, span.start
            back = _common_suffix(target, position, source, base + at, min(position - pending, at))
            forward = ANCHOR + _common_prefix(target, position + ANCHOR, source, base + at + ANCHOR,
                                              min(size - position, span.size - at) - ANCHOR)
            if back + forward < MIN_SPAN:
                position += OUTPUT_STEP
                continue
            flush(position - back)
            runs.append((OP_COPY, number, back + forward, at - back))
            span.need = max(span.need, at + forward)
            pending = position + forward
            position = (pending + OUTPUT_STEP - 1) & ~(OUTPUT_STEP - 1)
        flush(size)

        used = [span for span in spans if span.need]
        if len(used) > MAX_SOURCES:
            raise BuildError("원본 콘텐츠가 너무 많습니다.")
        for number, span in enumerate(used):
            span.number = number

        ops, literals, counts = bytearray(), [], {"copy": 0, "zero": 0, "new": 0, "packed": 0}
        for run in runs:
            if run[0] is None:
                for at in range(run[1], run[2], BLOCK_MAX):
                    raw = target[at:min(run[2], at + BLOCK_MAX)]
                    packed = zlib.compress(raw, 9)
                    if len(packed) < len(raw):
                        ops += _OP.pack(OP_DEFLATE, 0, len(raw), len(packed))
                        literals.append(packed)
                    else:
                        ops += _OP.pack(OP_STORED, 0, len(raw), 0)
                        literals.append(raw)
                    counts["new"] += len(raw)
                    counts["packed"] += len(literals[-1])
                continue
            kind, number, length, value = run
            done = 0
            while done < length:
                part = min(length - done, RUN_MAX)
                if kind == OP_COPY:
                    ops += _OP.pack(OP_COPY, spans[number].number, part, value + done)
                    counts["copy"] += part
                else:
                    ops += _OP.pack(OP_ZERO, 0, part, 0)
                    counts["zero"] += part
                done += part
        op_count = len(ops) // _OP.size
        if op_count > MAX_OPS:
            raise BuildError(f"지시가 너무 많습니다({op_count} > {MAX_OPS}). MIN_SPAN을 키우십시오.")

        probes = bytearray()
        for span in used:                       # 원본이 맞는지: 읽는 범위의 처음·가운데·끝
            last = max(0, span.need - PROBE) & ~0xF
            for offset in sorted({0, (last // 2) & ~0xF, last}):
                probes += _probe(span.number, span.index, span.cia.data, span.start, offset, min(PROBE, span.need - offset))
        # 설치된 것이 이 목표인지: 새 데이터가 많은 콘텐츠 둘의, 같은 번호의 정발 콘텐츠와 처음 달라지는 자리
        weights = []
        for content in goal.contents:
            if not content.level3:
                continue
            start, length = content.level3
            new = sum(min(run[2], start + length) - max(run[1], start) for run in runs
                      if run[0] is None and run[1] < start + length and run[2] > start)
            weights.append((new, content))
        for _new, content in sorted(weights, key=lambda item: (-item[0], item[1].index))[:2]:
            start, length = content.level3
            offset = 0
            same = next((s for s in spans if s.cia.tid == goal.tid and s.index == content.index), None)
            if same:
                shared = _common_prefix(target, start, same.cia.data, same.start, min(length, same.size))
                offset = min(shared, max(0, length - 16)) & ~0xF
            probes += _probe(TARGET, content.index, target, start, offset, min(PROBE, length - offset))

        sources = b"".join(_SOURCE.pack(s.cia.tid, s.cia.version, s.index, s.cia.media, s.need) for s in used)
        head = bytearray(HEAD)
        struct.pack_into("<8sQHHIIc3xQQ32s", head, 0, MAGIC, goal.tid, goal.version, len(used), len(probes) // _PROBE.size,
                         op_count, goal.media, size, counts["packed"], hashlib.sha256(target).digest())
        if official is not None:
            struct.pack_into("<HB", head, 0x70, official, 1)
        head[0x73] = 1 if undo else 0
        table = sources + bytes(probes) + bytes(ops)
        head[0x50:0x70] = hashlib.sha256(bytes(head) + table).digest()
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("xb") as stream:
            stream.write(head)
            stream.write(table)
            for block in literals:
                stream.write(block)
        return {
            "title": f"{goal.tid:016X}", "version": goal.version, "official": official, "undo": undo, "media": goal.media.decode(),
            "output_bytes": size, "output_sha256": hashlib.sha256(target).hexdigest(),
            "pack_bytes": out.stat().st_size, "copied": counts["copy"], "zeros": counts["zero"], "new": counts["new"],
            "operations": op_count,
            "sources": [{"title": f"{s.cia.tid:016X}", "version": s.cia.version, "content": s.index, "need": s.need} for s in used],
        }


@dataclass
class PackInfo:
    tid: int
    version: int
    media: str
    official: int | None
    undo: bool
    output_size: int
    output_sha: bytes
    sources: list[tuple[int, int, int, str, int]]       # (타이틀, 버전, 콘텐츠 번호, 매체, 읽는 끝)
    probes: list[tuple[int, int, int, int, bytes]]      # (원본, 콘텐츠 번호, 길이, 위치, 해시)
    ops: list[tuple[int, int, int, int]]                # (종류, 원본, 길이, 값)
    literal_at: int


def read_pack(data) -> PackInfo:
    """팩의 머리와 표를 읽는다(본체와 같은 검사). 맞지 않으면 BuildError."""
    if len(data) < HEAD or data[:8] != MAGIC:
        raise BuildError("팩 파일이 아닙니다.")
    (_magic, tid, version, sources, probes, ops, media, output_size, literal_size,
     output_sha) = struct.unpack_from("<8sQHHIIc3xQQ32s", data, 0)
    table = sources * _SOURCE.size + probes * _PROBE.size + ops * _OP.size
    if len(data) != HEAD + table + literal_size:
        raise BuildError("팩 파일의 크기가 표와 맞지 않습니다.")
    head = bytearray(data[:HEAD])
    head[0x50:0x70] = bytes(32)
    if hashlib.sha256(bytes(head) + data[HEAD:HEAD + table]).digest() != data[0x50:0x70]:
        raise BuildError("팩 파일의 표가 손상됐습니다.")
    at = HEAD
    source_rows = []
    for _ in range(sources):
        s_tid, s_version, index, s_media, need = _SOURCE.unpack_from(data, at)
        source_rows.append((s_tid, s_version, index, s_media.decode(), need))
        at += _SOURCE.size
    probe_rows = [_PROBE.unpack_from(data, at + i * _PROBE.size) for i in range(probes)]
    at += probes * _PROBE.size
    op_rows = [_OP.unpack_from(data, at + i * _OP.size) for i in range(ops)]
    official = struct.unpack_from("<H", data, 0x70)[0] if data[0x72] == 1 else None
    return PackInfo(tid, version, media.decode(), official, data[0x73] == 1, output_size, output_sha, source_rows, probe_rows, op_rows, HEAD + table)


def apply_pack(pack_path: Path, source_paths: list[Path], out: Path | None = None) -> str:
    """팩을 PC에서 풀어 본다(본체가 하는 일과 같다). 결과의 SHA-256을 돌려주고, 팩에 적힌 값과 다르면 BuildError."""
    with ExitStack() as stack:
        stream = stack.enter_context(pack_path.open("rb"))
        data = stack.enter_context(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))
        info = read_pack(data)
        installed = {}
        for path in source_paths:
            cia = open_cia(stack, path)
            for content in cia.contents:
                if content.level3:
                    installed[(cia.tid, cia.version, content.index)] = (cia.data, *content.level3)
        readers = []
        for tid, version, index, _media, need in info.sources:
            found = installed.get((tid, version, index))
            if not found or found[2] < need:
                raise BuildError(f"원본이 없습니다: {tid:016X} v{version} 콘텐츠 {index}")
            readers.append(found)
        for source, _index, length, offset, sha in info.probes:
            if source != TARGET:
                base, start, _size = readers[source]
                if hashlib.sha256(base[start + offset:start + offset + length]).digest() != sha:
                    raise BuildError("원본 표본이 맞지 않습니다.")
        digest = hashlib.sha256()
        sink = stack.enter_context(out.open("xb")) if out else None
        at = info.literal_at
        for kind, source, length, value in info.ops:
            if kind == OP_COPY:
                base, start, _size = readers[source]
                part = base[start + value:start + value + length]
            elif kind == OP_ZERO:
                part = bytes(length)
            elif kind == OP_DEFLATE:
                part = zlib.decompress(data[at:at + value])
                at += value
            elif kind == OP_STORED:
                part = data[at:at + length]
                at += length
            else:
                raise BuildError("모르는 지시입니다.")
            if len(part) != length:
                raise BuildError("지시의 길이가 맞지 않습니다.")
            digest.update(part)
            if sink:
                sink.write(part)
        if digest.digest() != info.output_sha:
            raise BuildError("팩을 풀어 보니 목표와 다릅니다.")
        return digest.hexdigest()
