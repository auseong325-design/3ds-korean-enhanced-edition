r"""HOME 메뉴 설명서(New 3DS ｢HOME 메뉴 설명서｣ 앱)의 한국어 완전판을 만들고, 업데이트 CIA로 묶는다.

    .venv\Scripts\python.exe scripts\build_home_manual.py          설명서만(workspace/build/home-manual/v<버전>/Manual.bcma)
    .venv\Scripts\python.exe scripts\build_home_manual.py --cia    + 업데이트 CIA(workspace/build/home-manual/v<버전>/cia/home-manual-kor-v<버전>.cia)

버전마다 폴더를 따로 둔다. 첫 빌드 v1024는 workspace/build/home-manual/ 바로 아래(Manual.bcma, cia/home-manual-kor.cia)에 그대로 둔다.
이미 있는 CIA는 덮어쓰지 않고 멈춘다.

본편(000400102002D700 v32)은 닌텐도 CDN 덤프(workspace/dumps/nus)에서 읽는다. 업데이트 타이틀 0004000E2002D700은
SD에 설치되고 지우면 본편의 정발 설명서로 돌아간다. 만든 뒤 다시 읽어 실행 코드가 본편과 같은지, 설명서가 만든 것과 같은지 확인한다.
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
from k3ee.home_manual import SOURCES, UPDATE_TITLE, UPDATE_VERSION, build, build_update_cia  # noqa: E402
from k3ee.paths import BUILD, EXTRACTED  # noqa: E402
from k3ee.plaza_cia import tmd_chunks  # noqa: E402
from k3ee.plaza_manual import read_plain_cia  # noqa: E402

OUT = BUILD / "home-manual" / f"v{UPDATE_VERSION}"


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
    parser.add_argument("--cia", action="store_true")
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
    if not args.cia:
        return 0

    out = OUT / "cia" / f"home-manual-kor-v{UPDATE_VERSION}.cia"
    if out.exists():
        print(f"[멈춤] {out}이 이미 있다(덮어쓰지 않는다)")
        return 1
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
    for name, offset in ((b".code", 0), (b"icon", 0x10)):
        if exefs_code[offset:offset + len(name)] != name:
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
