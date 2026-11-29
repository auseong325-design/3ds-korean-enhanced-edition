r"""엇갈림 Mii 광장 후기 버전의 한국어 전자 설명서를 만들고, 업데이트 CIA에 넣는다.

    .venv\Scripts\python.exe scripts\build_plaza_manual.py                설명서만(workspace/build/plaza-manual/Manual.bcma)
    .venv\Scripts\python.exe scripts\build_plaza_manual.py --cia          + 설명서를 넣은 업데이트 CIA
    .venv\Scripts\python.exe scripts\build_plaza_manual.py --cia --update <업데이트 CIA>

--cia는 이미 만든 업데이트 CIA(기본: 실기 확인된 빌드 25, workspace/build/plaza-integration-25)의 콘텐츠 0을 바이트 그대로 두고
설명서 콘텐츠(1)만 더한다. 버전은 14465(실기 확인된 빌드 25의 14464 다음)로 올린다. 일본판 후기 업데이트 CIA(설명서 콘텐츠의 바탕)는
scripts/build_plaza.py와 같은 곳(받은 파일 폴더 또는 PLAZA_CIA_DIR)에서 찾는다.
만든 뒤 다시 읽어 콘텐츠 0이 원래 CIA와 같은지, 설명서 콘텐츠의 RomFS가 만든 Manual.bcma를 담았는지 확인한다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.bcma import BcmaError, check_bcma  # noqa: E402
from k3ee.paths import BUILD, CONFIGS, EXTRACTED  # noqa: E402
from k3ee.plaza_cia import source_cia, tmd_chunks  # noqa: E402
from k3ee.plaza_manual import MANUAL_INDEX, PLAZA, add_manual_to_update, build, read_plain_cia  # noqa: E402
from k3ee.titles import lookup  # noqa: E402

OUT = BUILD / "plaza-manual"
VERSION = 14465


BASE_UPDATE = BUILD / "plaza-integration-25/cia/plaza-update-kor.cia"    # 실기 확인된 빌드 25(설명서 없음, v14464)


def default_update() -> Path:
    """설명서를 더할 바탕. configs/features.json의 광장 업데이트 build_path는 이 스크립트가 만든 CIA를 가리키므로 쓰지 않는다."""
    config = json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))
    plaza = next(item for item in config["cia_features"] if item["id"] == "plaza")
    update = next(item for item in plaza["install"] if item["title_id"] == lookup(PLAZA, "kor", "update"))
    if BUILD / update["build_path"] != OUT / "cia" / "plaza-update-kor.cia":
        raise SystemExit("configs/features.json의 광장 업데이트 build_path가 이 스크립트의 출력이 아니다: 확인하십시오")
    return BASE_UPDATE


def romfs_file(cfa: bytes, name: str) -> bytes:
    """암호화하지 않은 CFA의 RomFS에서 파일 하나를 꺼낸다(3dstool)."""
    tool = ROOT / "tools/3dstool/3dstool.exe"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "c.cfa").write_bytes(cfa)
        subprocess.run([str(tool), "-xvtf", "cfa", str(work / "c.cfa"), "--romfs", str(work / "romfs.bin")],
                       check=True, capture_output=True)
        subprocess.run([str(tool), "-xvtf", "romfs", str(work / "romfs.bin"), "--romfs-dir", str(work / "tree")],
                       check=True, capture_output=True)
        return (work / "tree" / name).read_bytes()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cia", action="store_true")
    parser.add_argument("--update", type=Path, help="설명서를 더할 업데이트 CIA(콘텐츠 0 하나)")
    args = parser.parse_args()

    try:
        manual, report = build()
    except BcmaError as exc:
        print(f"[실패] {exc}")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "Manual.bcma").write_bytes(manual)
    textures = report.pop("textures")
    (OUT / "report.json").write_text(json.dumps({**report, "textures": textures}, ensure_ascii=False, indent=2), "utf8")
    print(f"설명서: {len(manual):,} 바이트, 채운 쪽 {sorted(report['filled'])}, 정발 쪽 {report['kept']}, 새 그림 {len(report['pictures'])}개")
    if not args.cia:
        return 0

    update = args.update or default_update()
    root = next(EXTRACTED.glob("jpn/0004000E00020800_v14464"))
    donor = source_cia(root, "PLAZA_CIA_DIR")
    out = OUT / "cia" / "plaza-update-kor.cia"
    info = add_manual_to_update(update, donor, manual, out, VERSION, OUT / "cia-work")
    print(f"CIA: {out}  {info}")

    # 다시 읽어 확인
    _, _, old_tmd, old = read_plain_cia(update)
    _, _, tmd, contents = read_plain_cia(out)
    problems = []
    if contents.get(0) != old[0]:
        problems.append("콘텐츠 0이 원래 CIA와 다르다")
    for chunk in tmd_chunks(tmd):
        data = contents[chunk["index"]]
        if hashlib.sha256(data).digest() != bytes(tmd[chunk["at"] + 0x10:chunk["at"] + 0x30]) or len(data) != chunk["size"]:
            problems.append(f"콘텐츠 {chunk['index']}의 크기·해시가 TMD와 다르다")
    stored = romfs_file(contents[MANUAL_INDEX], "Manual.bcma")
    if stored != manual:
        problems.append("설명서 콘텐츠의 Manual.bcma가 만든 것과 다르다")
    problems += check_bcma(stored)
    if problems:
        print("[실패] " + "; ".join(problems))
        return 1
    print("확인: 콘텐츠 0은 원래 CIA와 같다, 설명서 콘텐츠의 Manual.bcma가 만든 것과 같다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
