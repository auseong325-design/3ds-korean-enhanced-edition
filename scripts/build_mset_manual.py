r"""본체 설정 전자 설명서의 한국어 완전판(닌텐도 네트워크 ID 3쪽·PC에서의 microSD 카드 관리 추가)을 만들고, 업데이트 CIA로 묶는다.

    .venv\Scripts\python.exe scripts\build_mset_manual.py          설명서만(workspace/build/mset-manual/Manual.bcma)
    .venv\Scripts\python.exe scripts\build_mset_manual.py --cia    + 업데이트 CIA(workspace/build/mset-manual/cia/mset-manual-kor.cia)
    .venv\Scripts\python.exe scripts\build_mset_manual.py --base-cia  + 본편 배너·설명서 개발 CIA(workspace/private/mset-base/)

본편(0004001000027000 v7168)은 닌텐도 CDN 덤프(workspace/dumps/nus)에서 읽는다. 업데이트 타이틀 0004000E00027000은
SD에 설치되고 지우면 본편(NAND)의 정발 설명서로 돌아간다. 만든 뒤 다시 읽어 실행 코드가 본편과 같은지,
설명서가 만든 것과 같은지 확인한다(docs/MANUAL.md 6절).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.bcma import BcmaError, check_bcma  # noqa: E402
from k3ee.mset_manual import SOURCES, UPDATE_TITLE, build, build_update_cia  # noqa: E402
from k3ee.paths import BUILD, EXTRACTED, PRIVATE  # noqa: E402
from k3ee.plaza_cia import tmd_chunks  # noqa: E402
from k3ee.plaza_manual import read_plain_cia  # noqa: E402

OUT = BUILD / "mset-manual"


def unpack(ncch: bytes, kind: str) -> dict[str, bytes]:
    """암호화하지 않은 NCCH에서 ExeFS의 .code·확장 헤더 또는 RomFS의 Manual.bcma를 꺼낸다(3dstool)."""
    tool = ROOT / "tools/3dstool/3dstool.exe"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "n.bin").write_bytes(ncch)
        if kind == "cxi":
            subprocess.run([str(tool), "-xvtf", "cxi", str(work / "n.bin"), "--exh", str(work / "exh.bin"),
                            "--exefs", str(work / "exefs.bin")], check=True, capture_output=True)
            return {"exh": (work / "exh.bin").read_bytes(), "exefs": (work / "exefs.bin").read_bytes()}
        subprocess.run([str(tool), "-xvtf", "cfa", str(work / "n.bin"), "--romfs", str(work / "romfs.bin")],
                       check=True, capture_output=True)
        subprocess.run([str(tool), "-xvtf", "romfs", str(work / "romfs.bin"), "--romfs-dir", str(work / "tree")],
                       check=True, capture_output=True)
        return {"Manual.bcma": (work / "tree/Manual.bcma").read_bytes()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cia = parser.add_mutually_exclusive_group()
    cia.add_argument("--cia", action="store_true")
    cia.add_argument("--base-cia", action="store_true")
    args = parser.parse_args()
    try:
        manual, report = build()
    except BcmaError as exc:
        print(f"[실패] {exc}")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "Manual.bcma").write_bytes(manual)
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf8")
    print(f"설명서: {len(manual):,} 바이트, 채운 쪽 {sorted(report['filled'])}, 정발 쪽 {len(report['kept'])}개, "
          f"쪽 번호 고침 {len(report['renumbered'])}곳, 새 그림 {len(report['pictures'])}개")
    if args.base_cia:
        from k3ee.mset_base import DEV_VERSION, build_base_cia

        if report["problems"]:
            print(f"[실패] {report['problems']}")
            return 1
        out = PRIVATE / "mset-base" / f"mset-kor-banner-manual-v{DEV_VERSION}.cia"
        info = build_base_cia(manual, out)
        print(f"개발용 CIA: {out}  {info}")
        return 0
    if not args.cia:
        return 0

    out = OUT / "cia" / "mset-manual-kor.cia"
    info = build_update_cia(manual, out, OUT / "cia-work")
    print(f"CIA: {out}  {info}")

    # 다시 읽어 확인
    _, _, tmd, contents = read_plain_cia(out)
    problems = []
    for chunk in tmd_chunks(tmd):
        data = contents[chunk["index"]]
        if hashlib.sha256(data).digest() != bytes(tmd[chunk["at"] + 0x10:chunk["at"] + 0x30]) or len(data) != chunk["size"]:
            problems.append(f"콘텐츠 {chunk['index']}의 크기·해시가 TMD와 다르다")
    base = next(EXTRACTED.glob(f"*/{SOURCES['korean_base'][0]}_v{SOURCES['korean_base'][1]}"))
    program = unpack(contents[0], "cxi")
    exefs_code = program["exefs"]
    base_exh = (base / "exheader.bin").read_bytes()
    expected_exh = bytearray(base_exh)
    expected_exh[0x1C8:0x1D0] = UPDATE_TITLE.to_bytes(8, "little")
    if program["exh"][:len(expected_exh)] != bytes(expected_exh):
        problems.append("확장 헤더가 본편과 점프 ID 말고도 다르다")
    if info["exefs_sha256"] != hashlib.sha256(exefs_code).hexdigest():
        problems.append("CIA의 ExeFS가 본편 ExeFS와 다르다")
    names = {exefs_code[i * 0x10:i * 0x10 + 8].rstrip(b"\0") for i in range(10)}     # 본체 설정은 .code·banner·icon
    for name in (b".code", b"banner", b"icon"):
        if name not in names:
            problems.append(f"ExeFS 머리에 {name!r}가 없다")
    for index, kind in ((0, "program"), (1, "manual")):
        header = contents[index][0x100:0x200]
        if int.from_bytes(header[0x18:0x20], "little") != UPDATE_TITLE:
            problems.append(f"콘텐츠 {index}({kind})의 프로그램 ID가 업데이트 ID가 아니다")
    stored = unpack(contents[1], "cfa")["Manual.bcma"]
    if stored != manual:
        problems.append("설명서 콘텐츠의 Manual.bcma가 만든 것과 다르다")
    problems += check_bcma(stored)
    if problems:
        print("[실패] " + "; ".join(problems))
        return 1
    print("확인: 확장 헤더는 점프 ID만 다르다, 프로그램 ID는 업데이트 ID, 설명서 콘텐츠의 Manual.bcma가 만든 것과 같다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
