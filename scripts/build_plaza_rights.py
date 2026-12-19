r"""엇갈림 Mii 광장 후기 업데이트 CIA에 권한 표시 처리를 넣은 새 버전(v14466)을 만든다.

    .venv\Scripts\python.exe scripts\build_plaza_rights.py [--update <바탕 업데이트 CIA>] [--out <폴더>]

바탕은 실기 확인된 빌드 25(workspace/build/plaza-integration-25, v14464)다. 콘텐츠 0의 실행 코드에서 바꾸는 것은
k3ee/plaza_port.py의 install_rights_hook가 하는 일뿐이다: .text 끝의 빈 공간에 modules/plaza/rights.c를 넣고,
추가 콘텐츠 정보를 받는 두 IPC 호출을 그쪽으로 돌린다. RomFS·아이콘·로고와 그 밖의 코드는 바이트 그대로다.
까닭과 시험은 docs/TESTING.md T112에 있다.

만든 뒤 다시 읽어 확인한다: 바탕과 달라진 바이트가 예상한 자리(실행 헤더의 .text 크기, 호출 두 곳, 빈 공간,
해시 세 곳)뿐인지, TMD의 콘텐츠 해시가 맞는지.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.paths import BUILD  # noqa: E402
from k3ee.plaza_cia import TMD_TITLE_ID, TMD_VERSION, replace_code, retitle, set_content, tmd_chunks, write_cia  # noqa: E402
from k3ee.plaza_manual import read_plain_cia  # noqa: E402
from k3ee.plaza_port import TEXT_SIZE, compile_rights, install_rights_hook  # noqa: E402

OUT = BUILD / "plaza-rights"
VERSION = 14466
BASE_UPDATE = BUILD / "plaza-integration-25/cia/plaza-update-kor.cia"    # 실기 확인된 빌드 25(v14464)
BASE_VERSIONS = (14464,)


def changed_ranges(old: bytes, new: bytes) -> list[tuple[int, int]]:
    """달라진 바이트를 이어진 구간 [시작, 끝)으로 묶는다."""
    if len(old) != len(new):
        raise ValueError("크기가 다름")
    out, start = [], None
    view_old, view_new = memoryview(old), memoryview(new)
    step = 1 << 16
    for block in range(0, len(old), step):
        if view_old[block:block + step] == view_new[block:block + step]:
            if start is not None:
                out.append((start, block))
                start = None
            continue
        for at in range(block, min(block + step, len(old))):
            if old[at] != new[at]:
                if start is None:
                    start = at
            elif start is not None:
                out.append((start, at))
                start = None
    if start is not None:
        out.append((start, len(old)))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--update", type=Path, default=BASE_UPDATE, help="바탕 업데이트 CIA(콘텐츠 0 하나, 암호화하지 않은 것)")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    certs, ticket, tmd, contents = read_plain_cia(args.update)
    base_version = struct.unpack_from(">H", tmd, TMD_VERSION)[0]
    if sorted(contents) != [0] or base_version not in BASE_VERSIONS:
        print(f"[실패] 바탕이 예상과 다르다: 콘텐츠 {sorted(contents)}, v{base_version}")
        return 1
    work = args.out / "rights-hook"
    patch = lambda code, header: install_rights_hook(  # noqa: E731
        code, header, lambda address, list_stub, find_stub: compile_rights(
            ROOT / "modules/plaza", work, address, list_stub, find_stub))
    ncch, report = replace_code(contents[0], patch)

    program = args.out / "cia-work" / "plaza-update.cxi"
    program.parent.mkdir(parents=True, exist_ok=True)
    program.write_bytes(ncch)
    ticket = bytearray(ticket)
    title_id = struct.unpack_from(">Q", tmd, TMD_TITLE_ID)[0]
    retitle(tmd, ticket, title_id, VERSION)
    set_content(tmd, 0, program)
    out = args.out / "cia" / "plaza-update-kor.cia"
    info = write_cia(out, certs, bytes(ticket), bytes(tmd), {0: program})
    program.unlink()
    program.parent.rmdir()

    # 다시 읽어 확인
    _, _, new_tmd, new_contents = read_plain_cia(out)
    new = new_contents[0]
    chunk = tmd_chunks(new_tmd)[0]
    problems = []
    if hashlib.sha256(new).digest() != bytes(new_tmd[chunk["at"] + 0x10:chunk["at"] + 0x30]) or len(new) != chunk["size"]:
        problems.append("콘텐츠 0의 크기·해시가 TMD와 다르다")
    exefs = struct.unpack_from("<I", new, 0x1A0)[0] * 0x200
    slot = next(i for i in range(10) if new[exefs + 0x10 * i:exefs + 0x10 * i + 8].rstrip(b"\0") == b".code")
    code_at = exefs + 0x200 + struct.unpack_from("<I", new, exefs + 0x10 * slot + 8)[0]
    base = 0x100000
    cave, size = int(report["cave"], 16), report["bytes"]
    allowed = {
        "실행 헤더의 .text 크기": (0x200 + TEXT_SIZE, 0x200 + TEXT_SIZE + 4),
        "NCCH 머리의 실행 헤더 해시": (0x160, 0x180),
        "NCCH 머리의 ExeFS 해시": (0x1C0, 0x1E0),
        "ExeFS 머리의 .code 해시": (exefs + 0x1E0 - 0x20 * slot, exefs + 0x200 - 0x20 * slot),
        "목록 호출": (code_at + int(report["list_call"], 16) - base, code_at + int(report["list_call"], 16) - base + 4),
        "찾기 호출": (code_at + int(report["find_call"], 16) - base, code_at + int(report["find_call"], 16) - base + 4),
        "빈 공간": (code_at + cave - base, code_at + cave - base + size),
    }
    ranges = changed_ranges(contents[0], new)
    for start, end in ranges:
        if not any(low <= start and end <= high for low, high in allowed.values()):
            problems.append(f"예상 밖의 변경: {start:#x}..{end:#x}")
    for name in ("목록 호출", "찾기 호출", "빈 공간", "실행 헤더의 .text 크기"):
        low, high = allowed[name]
        if not any(low <= start < high for start, _ in ranges):
            problems.append(f"{name}이(가) 바뀌지 않았다")
    report.update({"version": VERSION, "base_version": base_version, "base_sha256": hashlib.sha256(args.update.read_bytes()).hexdigest(),
                   "sha256": hashlib.sha256(out.read_bytes()).hexdigest(), "cia_bytes": out.stat().st_size,
                   "changed": [f"{start:#x}..{end:#x}" for start, end in ranges]})
    (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf8")
    print(f"CIA: {out}  {info}")
    print(f"권한 표시 처리: {size}바이트 @ {report['cave']}, 남은 빈 공간 {report['free']}바이트, "
          f"호출 {report['list_call']}·{report['find_call']}, 달라진 구간 {len(ranges)}곳")
    if problems:
        print("[실패] " + "; ".join(problems))
        return 1
    print("확인: 바탕과 달라진 곳은 실행 헤더의 .text 크기, 호출 두 곳, 빈 공간, 해시 세 곳뿐이다. TMD의 콘텐츠 해시가 맞다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
