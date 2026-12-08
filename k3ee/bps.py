"""BPS 코드 패치를 만들고, Luma3DS 로더가 적용하는 규칙대로 적용해 본다.

왜 BPS인가(docs/TESTING.md T65): Luma 로더는 한 타이틀에 `code.bps` → `code.ips` → `code.ups`를 차례로 모두 적용한다
(`sysmodules/loader/source/patcher.c` patchCode). 다른 프로젝트(BadgeCade)가 `code.ips`를 통째로 바꾸거나 끄거나 비켜 둬도
우리 코드를 `code.bps`에 따로 두면 빠지지 않고, 우리도 그쪽 파일을 고치지 않는다. 같은 자리는 나중에 적용되는 그쪽 IPS가 이긴다.

Luma의 BPS 적용(`bps_patcher.cpp`)은 이렇다. 여기 `apply_luma`가 같은 판단을 한다.
- 원본 크기·대상 크기가 코드 버퍼보다 크거나 메타데이터가 있으면 실패, 원본 CRC32가 다르면 실패, 결과의 CRC32가 다르면 실패.
  실패하면 로더가 멈춘다(svcBreak). 그래서 원본은 적용 직전의 코드와 바이트까지 같아야 한다: Luma 내장 패치가 먼저 걸리는
  타이틀(HOME 메뉴·본체 설정·NS 등)이나 버전이 다른 타이틀에는 쓸 수 없다.
- 대상 버퍼(코드 영역 전체)를 0으로 지운 뒤 명령대로 채운다. 코드 크기는 대상 크기가 된다.
- 적용하는 동안 APPLICATION 메모리를 잠시 빌린다. 게임 위에 뜨는 애플릿에서는 모자랄 수 있어 앱(00040000)에만 쓴다.

만드는 쪽은 SourceRead(같은 바이트)와 TargetRead(바뀐 바이트)만 쓴다. 바뀐 자리가 적어 패치가 작다.
"""

from __future__ import annotations

import zlib

MAGIC = b"BPS1"
FOOTER = 12        # 원본 CRC32, 대상 CRC32, 패치 CRC32
SOURCE_READ, TARGET_READ, SOURCE_COPY, TARGET_COPY = range(4)


def _number(value: int) -> bytes:
    out = bytearray()
    while True:
        low = value & 0x7F
        value >>= 7
        if value == 0:
            out.append(0x80 | low)
            return bytes(out)
        out.append(low)
        value -= 1


def make_bps(source: bytes, target: bytes, *, gap: int = 4) -> bytes:
    """source를 target으로 바꾸는 BPS. 같은 바이트가 gap개보다 적게 끼어 있으면 바뀐 묶음에 함께 넣는다."""
    out = bytearray(MAGIC)
    out += _number(len(source)) + _number(len(target)) + _number(0)
    size = len(target)

    def same(i: int) -> bool:
        return i < len(source) and source[i] == target[i]

    pos = 0
    while pos < size:
        end = pos
        if same(pos):
            while end < size and same(end):
                end += 1
            out += _number((end - pos - 1) << 2 | SOURCE_READ)
        else:
            while end < size:
                if not same(end):
                    end += 1
                    continue
                run = end
                while run < size and same(run) and run - end < gap:
                    run += 1
                if run - end >= gap or run == size:
                    break                       # 긴 같은 묶음(또는 끝까지 같음)은 SourceRead로
                end = run                       # 짧은 같은 묶음은 바뀐 묶음에 함께 넣는다
            out += _number((end - pos - 1) << 2 | TARGET_READ) + target[pos:end]
        pos = end
    out += zlib.crc32(source).to_bytes(4, "little") + zlib.crc32(target).to_bytes(4, "little")
    out += zlib.crc32(bytes(out)).to_bytes(4, "little")
    return bytes(out)


class LumaRefused(ValueError):
    """Luma 로더가 이 패치를 적용하지 못한다(실기에서는 로더가 멈춘다)."""


def _read_number(patch: bytes, at: int) -> tuple[int, int]:
    data, shift = 0, 1
    while at < len(patch):
        x = patch[at]
        at += 1
        data += (x & 0x7F) * shift
        if x & 0x80:
            break
        shift <<= 7
        data += shift
    return data, at


def apply_luma(code: bytes, max_size: int, patch: bytes) -> bytes:
    """Luma 로더처럼 적용한다. code는 지금의 코드(코드 크기만큼), max_size는 코드 영역 전체 크기.
    결과는 대상 크기만큼의 코드(그 뒤는 Luma가 0으로 지운다). 적용하지 못하면 LumaRefused."""
    if patch[:4] != MAGIC:
        raise LumaRefused("BPS1 머리가 아니다")
    source_size, at = _read_number(patch, 4)
    target_size, at = _read_number(patch, at)
    metadata_size, at = _read_number(patch, at)
    if source_size > max_size or target_size > max_size or metadata_size != 0:
        raise LumaRefused("크기가 코드 영역보다 크거나 메타데이터가 있다")
    end = len(patch) - FOOTER
    source_crc = int.from_bytes(patch[end:end + 4], "little")
    target_crc = int.from_bytes(patch[end + 4:end + 8], "little")
    source = bytes(code) + bytes(max_size - len(code))
    if zlib.crc32(source[:source_size]) != source_crc:
        raise LumaRefused("원본 CRC32가 다르다(다른 버전이거나 먼저 바뀐 코드)")
    target = bytearray(max_size)
    out = 0
    source_rel = target_rel = 0
    while at < end:
        data, at = _read_number(patch, at)
        command, length = data & 3, (data >> 2) + 1
        if out + length > max_size:
            raise LumaRefused("대상 버퍼를 넘는다")
        if command == SOURCE_READ:
            if out + length > len(source):
                raise LumaRefused("원본을 넘는다")
            target[out:out + length] = source[out:out + length]
        elif command == TARGET_READ:
            if at + length > len(patch):
                raise LumaRefused("패치가 잘렸다")
            target[out:out + length] = patch[at:at + length]
            at += length
        elif command == SOURCE_COPY:
            delta, at = _read_number(patch, at)
            source_rel += -(delta >> 1) if delta & 1 else delta >> 1
            if source_rel < 0 or source_rel + length > len(source):
                raise LumaRefused("원본 복사가 범위를 넘는다")
            target[out:out + length] = source[source_rel:source_rel + length]
            source_rel += length
        else:
            delta, at = _read_number(patch, at)
            target_rel += -(delta >> 1) if delta & 1 else delta >> 1
            if target_rel < 0 or target_rel + length > max_size:
                raise LumaRefused("대상 복사가 범위를 넘는다")
            for i in range(length):
                target[out + i] = target[target_rel]
                target_rel += 1
        out += length
    if zlib.crc32(bytes(target[:target_size])) != target_crc:
        raise LumaRefused("결과 CRC32가 다르다")
    return bytes(target[:target_size])
