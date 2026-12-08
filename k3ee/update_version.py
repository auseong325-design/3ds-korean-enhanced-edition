"""자작 업데이트 타이틀의 버전 올리기: 순정 NS가 업데이트를 쓰게 하는 두 버전을 맞춘다.

순정 NS(0004013000008002 v23553)의 0x111454는 업데이트를 쓸지 정할 때 pm:app 명령 8(GetTitleExheaderFlags, IPC 0x00080100)로
업데이트와 본편 각각의 확장 헤더 SystemInfoFlags를 받아, 그 안의 **remaster 버전(확장 헤더 SCI +0x0E, u16)**을 비교한다
(업데이트 > 본편일 때만 쓴다, 부호 없는 비교). TMD 타이틀 버전은 이 길에서 비교하지 않는다(docs/FLIPNOTE.md 7절).
닌텐도 타이틀은 remaster = TMD 버전 >> 10이다(광장 본편 v5120 → 5, 공식 업데이트 v9216 → 9). 그래서 새 업데이트는 TMD 버전을 본편보다 높이고
remaster를 그 >> 10으로 둔다. 바꾸는 바이트는 콘텐츠 0의 확장 헤더 remaster 2바이트와 NCCH 머리의 확장 헤더 해시(0x160)뿐이다.
"""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path

NCCH_EXHEADER_HASH = 0x160
NCCH_EXHEADER_SIZE = 0x180
NCCH_FLAGS = 0x188
NO_CRYPTO = 0x04
REMASTER = 0x0E                 # 확장 헤더 SCI 안의 remaster 버전(u16)


def remaster(ncch: bytes) -> int:
    """CXI(암호화하지 않은 NCCH)의 확장 헤더 remaster 버전."""
    return struct.unpack_from("<H", ncch, 0x200 + REMASTER)[0]


def remaster_for(version: int) -> int:
    return version >> 10


def set_remaster(ncch: bytes, value: int) -> bytes:
    """remaster 버전만 바꾸고 NCCH 머리의 확장 헤더 해시를 다시 쓴 CXI. 다른 바이트는 그대로다."""
    data = bytearray(ncch)
    if data[0x100:0x104] != b"NCCH" or not data[NCCH_FLAGS + 7] & NO_CRYPTO:
        raise ValueError("암호화하지 않은 NCCH가 아니다")
    size = struct.unpack_from("<I", data, NCCH_EXHEADER_SIZE)[0]
    if size != 0x400:
        raise ValueError(f"확장 헤더 크기가 0x400이 아니다: {size:#x}")
    if hashlib.sha256(data[0x200:0x200 + size]).digest() != bytes(data[NCCH_EXHEADER_HASH:NCCH_EXHEADER_HASH + 0x20]):
        raise ValueError("원래 확장 헤더 해시가 맞지 않는다")
    struct.pack_into("<H", data, 0x200 + REMASTER, value)
    data[NCCH_EXHEADER_HASH:NCCH_EXHEADER_HASH + 0x20] = hashlib.sha256(data[0x200:0x200 + size]).digest()
    return bytes(data)


CODE_BASE = 0x00100000
MEDIA_UNIT = 0x200


def code_range(ncch: bytes) -> tuple[int, int]:
    """CXI 안에서 ExeFS `.code`가 놓인 (시작, 끝) 오프셋."""
    exefs = struct.unpack_from("<I", ncch, 0x1A0)[0] * MEDIA_UNIT
    for i in range(10):
        name, offset, size = struct.unpack_from("<8sII", ncch, exefs + i * 0x10)
        if name.rstrip(b"\0") == b".code":
            return exefs + 0x200 + offset, exefs + 0x200 + offset + size
    raise ValueError("ExeFS에 .code가 없다")


def patch_code(ncch: bytes, patches: list[tuple[int, bytes, bytes]]) -> bytes:
    """압축하지 않은 `.code`의 (주소, 원래 바이트, 새 바이트)들을 바꾸고 ExeFS 파일 해시·NCCH의 ExeFS 해시를 다시 쓴 CXI.

    업데이트 버전을 올릴 때 앱 자신이 업데이트 버전을 검사하는 곳을 함께 맞추는 데 쓴다(Flipnote: docs/FLIPNOTE.md 8절).
    원래 바이트·원래 해시가 맞지 않으면 멈춘다."""
    data = bytearray(ncch)
    if data[0x100:0x104] != b"NCCH" or not data[NCCH_FLAGS + 7] & NO_CRYPTO:
        raise ValueError("암호화하지 않은 NCCH가 아니다")
    if data[0x200 + 0x0D] & 1:
        raise ValueError(".code가 압축돼 있다")
    exefs = struct.unpack_from("<I", data, 0x1A0)[0] * MEDIA_UNIT
    region = struct.unpack_from("<I", data, 0x1A8)[0] * MEDIA_UNIT
    index = next(i for i in range(10) if bytes(data[exefs + i * 0x10:exefs + i * 0x10 + 8]).rstrip(b"\0") == b".code")
    file_hash = exefs + 0x200 - 0x20 * (index + 1)
    start, end = code_range(bytes(data))
    if hashlib.sha256(data[start:end]).digest() != bytes(data[file_hash:file_hash + 0x20]):
        raise ValueError("원래 .code 해시가 맞지 않는다")
    if hashlib.sha256(data[exefs:exefs + region]).digest() != bytes(data[0x1C0:0x1E0]):
        raise ValueError("원래 ExeFS 해시가 맞지 않는다")
    for address, old, new in patches:
        at = start + address - CODE_BASE
        if len(old) != len(new) or not start <= at or at + len(new) > end:
            raise ValueError(f"{address:#x}: 범위·길이가 맞지 않는다")
        if bytes(data[at:at + len(old)]) != old:
            raise ValueError(f"{address:#x}: 원래 바이트가 {old.hex()}가 아니다({bytes(data[at:at + len(old)]).hex()})")
        data[at:at + len(new)] = new
    data[file_hash:file_hash + 0x20] = hashlib.sha256(data[start:end]).digest()
    data[0x1C0:0x1E0] = hashlib.sha256(data[exefs:exefs + region]).digest()
    return bytes(data)


def changed_ranges(old: bytes, new: bytes) -> list[tuple[int, int]]:
    """두 바이트열이 다른 구간 [(시작, 끝)]."""
    if len(old) != len(new):
        raise ValueError("길이가 다르다")
    out, start = [], None
    for i, (a, b) in enumerate(zip(old, new)):
        if a != b and start is None:
            start = i
        elif a == b and start is not None:
            out.append((start, i))
            start = None
    if start is not None:
        out.append((start, len(old)))
    return out


def bump_update_cia(source: Path, destination: Path, title_id: int, version: int, work: Path,
                    code_patches: list[tuple[int, bytes, bytes]] | None = None) -> dict:
    """이미 만든 업데이트 CIA → 버전만 올린 새 CIA. 콘텐츠 1(설명서)은 바이트 그대로, 콘텐츠 0은 remaster와 확장 헤더 해시만
    (code_patches를 주면 그 코드 바이트와 ExeFS 해시도).
    TMD·티켓은 버전만 바꾸고(retitle) 콘텐츠 0의 해시를 다시 적는다. destination이 이미 있으면 멈춘다."""
    from .plaza_cia import TMD_TITLE_ID, TMD_VERSION, retitle, set_content, tmd_chunks, write_cia
    from .plaza_manual import read_plain_cia

    if destination.exists():
        raise FileExistsError(f"{destination}: 이미 있다(덮어쓰지 않는다)")
    certs, ticket, tmd, contents = read_plain_cia(source)
    if struct.unpack_from(">Q", tmd, TMD_TITLE_ID)[0] != title_id or sorted(contents) != [0, 1]:
        raise ValueError(f"{source}: {title_id:016X}의 콘텐츠 0·1 업데이트 CIA가 아니다")
    old_version = struct.unpack_from(">H", tmd, TMD_VERSION)[0]
    if version <= old_version:
        raise ValueError(f"새 버전({version})이 원본({old_version})보다 커야 한다")
    old_ids = [c["id"] for c in tmd_chunks(tmd)]
    work.mkdir(parents=True, exist_ok=True)
    program, manual = work / "program.cxi", work / "manual.cfa"
    bumped = set_remaster(contents[0], remaster_for(version))
    program.write_bytes(patch_code(bumped, code_patches) if code_patches else bumped)
    manual.write_bytes(contents[1])
    tmd, ticket = bytearray(tmd), bytearray(ticket)
    retitle(tmd, ticket, title_id, version)
    set_content(tmd, 0, program)
    set_content(tmd, 1, manual)
    if [c["id"] for c in tmd_chunks(tmd)] != old_ids:
        raise ValueError("콘텐츠 ID가 바뀌었다")
    staged = work / destination.name
    report = write_cia(staged, certs, bytes(ticket), bytes(tmd), {0: program, 1: manual})
    destination.parent.mkdir(parents=True, exist_ok=True)
    staged.replace(destination)
    report.update(source=str(source), source_version=old_version, remaster=remaster_for(version),
                  code_patches=[f"{a:#x}: {o.hex()} → {n.hex()}" for a, o, n in code_patches or []])
    return report
