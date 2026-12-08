r"""일러스트 교환 일기(일본판 v4176) 한국어 전자 설명서와 설명서 업데이트 CIA를 만든다(개발·시험 전용 — 닌텐도 파일이 들어 있어 배포물이 아니다).

    .venv\Scripts\python.exe scripts\build_swapdoodle_manual.py          설명서만(workspace/build/swapdoodle-manual/Manual.bcma)
    .venv\Scripts\python.exe scripts\build_swapdoodle_manual.py --cia    + 업데이트 CIA(workspace/build/swapdoodle-manual/cia/swapdoodle-manual-kor-v5120.cia)
    .venv\Scripts\python.exe scripts\build_swapdoodle_manual.py --bump   이미 만든 v1024 CIA(swapdoodle-manual-kor.cia)의 버전만 올린 v5120

버전(2026-11-30): 순정 NS는 업데이트 실행 파일의 확장 헤더 remaster 버전이 본편보다 높을 때만 업데이트의 설명서를 쓴다(k3ee.update_version).
처음 만든 v1024는 remaster가 본편 v4176(4.5.0)과 같은 4라 쓰이지 않는다 → v5120(5.0.0, remaster 5). v1024 파일은 보존한다.

설명서는 콘텐츠 1이라 LayeredFS로 바꿀 수 없다. 광장 설명서(실기 확인, T17)·HOME 메뉴·본체 설정 설명서와 같은 꼴의 업데이트 타이틀
0004000E001A2C00을 새로 만든다: 콘텐츠 0은 실기 시험용 본편 CIA(scripts/build_swapdoodle_cia.py, 시드를 푼 평문 NCCH + 한국어 SMDH 이름·배너)의
실행 파일에서 NCCH ID와 확장 헤더의 점프 ID만 업데이트 ID로, 콘텐츠 1은 본편 설명서 CFA의 Manual.bcma를 한국어판으로 바꾼다.
본편 CIA는 임시 폴더에서 원본(소유자 CIA)으로 다시 만들어 쓰므로 workspace/build/swapdoodle/cia의 본편·DLC CIA는 건드리지 않는다.
이미 만든 본편 CIA가 있으면 콘텐츠 0이 그것과 바이트까지 같은지 대조한다(설치 상태와 공존: 업데이트를 지우면 본편의 일본어 설명서로 돌아간다).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import struct
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.bcma import BcmaError, check_bcma  # noqa: E402
from k3ee.home_manual import build_manual_update_cia, home_update_title  # noqa: E402
from k3ee.paths import BUILD, EXTRACTED  # noqa: E402
from k3ee.plaza_cia import ncch_parts, tmd_chunks  # noqa: E402
from k3ee.plaza_manual import read_plain_cia  # noqa: E402
from k3ee.swapdoodle_manual import NAME, TITLE, VERSION, build_default  # noqa: E402
from k3ee.titles import lookup  # noqa: E402

OUT = BUILD / "swapdoodle-manual"
PREPARED = BUILD / "swapdoodle" / "cia" / f"swapdoodle-jpn-kor-v{VERSION}.cia"
UPDATE_TITLE = int(lookup(NAME, "jpn", "update"), 16)
UPDATE_VERSION = 5120          # 5.0.0. TMD는 본편 v4176(4.5.0)보다 높고 remaster(= 버전 >> 10) 5 > 본편 4라 NS가 업데이트의 설명서를 쓴다
REMASTER = UPDATE_VERSION >> 10
OLD_CIA = BUILD / "swapdoodle-manual" / "cia" / "swapdoodle-manual-kor.cia"   # 처음 만든 v1024(remaster 4, 쓰이지 않음, 보존)
BASE_EXHEADER = EXTRACTED / "jpn" / f"{TITLE}_v{VERSION}" / "exheader.bin"
TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"


def _base_cia_builder():
    spec = importlib.util.spec_from_file_location("build_swapdoodle_cia", ROOT / "scripts" / "build_swapdoodle_cia.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def unpack_manual(cfa: bytes, work: Path) -> bytes:
    import subprocess
    (work / "m.cfa").write_bytes(cfa)
    subprocess.run([str(TOOL), "-xvtf", "cfa", str(work / "m.cfa"), "--romfs", str(work / "romfs.bin")], check=True, capture_output=True)
    subprocess.run([str(TOOL), "-xvtf", "romfs", str(work / "romfs.bin"), "--romfs-dir", str(work / "tree")], check=True, capture_output=True)
    return (work / "tree" / "Manual.bcma").read_bytes()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cia", action="store_true")
    parser.add_argument("--bump", action="store_true", help="v1024 CIA의 버전만 올린 v5120을 만든다(설명서·실행 내용 그대로)")
    args = parser.parse_args()
    if args.bump:
        from k3ee.update_version import bump_update_cia
        out = OUT / "cia" / f"swapdoodle-manual-kor-v{UPDATE_VERSION}.cia"
        with tempfile.TemporaryDirectory(dir=OUT) as tmp:
            report = bump_update_cia(OLD_CIA, out, UPDATE_TITLE, UPDATE_VERSION, Path(tmp))
        print(json.dumps(report | {"path": str(out)}, ensure_ascii=False, indent=2))
        return 0
    try:
        manual, report = build_default()
    except BcmaError as exc:
        print(f"[실패] {exc}")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "Manual.bcma").write_bytes(manual)
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf8")
    print(f"설명서: {len(manual):,} 바이트, 채운 글 상자 {report['filled']}곳, 새 그림 {len(report['pictures'])}장")
    if not args.cia:
        return 0

    if UPDATE_TITLE != home_update_title(int(TITLE, 16)):
        print("[실패] titles.json의 업데이트 ID가 HOME 메뉴가 찾는 ID와 다르다")
        return 1
    out = OUT / "cia" / f"swapdoodle-manual-kor-v{UPDATE_VERSION}.cia"
    if out.exists():
        print(f"[멈춤] {out}이 이미 있다(덮어쓰지 않는다)")
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    problems = []
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        work = Path(tmp)
        base = _base_cia_builder().build(out=work / "base")["path"]          # 원본에서 다시 만든 본편 CIA(임시)
        _, _, _, base_contents = read_plain_cia(Path(base))
        if PREPARED.exists():
            _, _, _, prepared = read_plain_cia(PREPARED)
            if prepared[0] != base_contents[0]:
                problems.append("이미 만든 본편 CIA와 콘텐츠 0이 다르다(본편을 다시 만든 뒤 이 CIA도 다시 만들어야 한다)")
        info = build_manual_update_cia(manual, out, work / "update", int(TITLE, 16), VERSION, UPDATE_TITLE, UPDATE_VERSION,
                                       base_cia=Path(base), remaster=REMASTER)
        print(f"CIA: {out}  {info}")

        # 다시 읽어 확인
        _, _, tmd, contents = read_plain_cia(out)
        for chunk in tmd_chunks(tmd):
            data = contents[chunk["index"]]
            if hashlib.sha256(data).digest() != bytes(tmd[chunk["at"] + 0x10:chunk["at"] + 0x30]) or len(data) != chunk["size"]:
                problems.append(f"콘텐츠 {chunk['index']}의 크기·해시가 TMD와 다르다")
            if chunk["type"] & 1:
                problems.append(f"콘텐츠 {chunk['index']}에 암호화 표시가 있다")
        new_parts = ncch_parts(TOOL, _write(work / "u0.cxi", contents[0]), work / "u0")
        old_parts = ncch_parts(TOOL, _write(work / "b0.cxi", base_contents[0]), work / "b0")
        for key in ("exefs", "romfs"):
            if new_parts[key].read_bytes() != old_parts[key].read_bytes():
                problems.append(f"업데이트 실행 파일의 {key}가 본편과 다르다")
        exh_new, exh_old = bytearray(new_parts["exh"].read_bytes()), bytearray(old_parts["exh"].read_bytes())
        exh_old[0x1C8:0x1D0] = UPDATE_TITLE.to_bytes(8, "little")
        struct.pack_into("<H", exh_old, 0x0E, REMASTER)
        if exh_new != exh_old:
            problems.append("확장 헤더가 본편과 점프 ID·remaster 말고도 다르다")
        if struct.unpack_from("<Q", exh_new, 0x200)[0] != int(TITLE, 16):
            problems.append("확장 헤더 ARM11 권한의 프로그램 ID가 본편 ID가 아니다(Luma luma/titles 폴더가 맞지 않게 된다)")
        for index in (0, 1):
            if struct.unpack_from("<Q", contents[index], 0x118)[0] != UPDATE_TITLE:
                problems.append(f"콘텐츠 {index}의 프로그램 ID가 업데이트 ID가 아니다")
        stored = unpack_manual(contents[1], work)
        if stored != manual:
            problems.append("설명서 콘텐츠의 Manual.bcma가 만든 것과 다르다")
        problems += check_bcma(stored)
        from k3ee import manual_route
        if manual_route.available():                     # 만든 파일의 두 remaster로 NS 재현
            ns = manual_route.ns_uses_update_cxi(int(TITLE, 16), contents[0], BASE_EXHEADER.read_bytes())
            if not ns["uses_update"]:
                problems.append(f"NS 재현: 만든 업데이트를 쓰지 않는다 {ns}")
            print(f"NS(파일): remaster {ns['update_remaster']} > 본편 {ns['base_remaster']} → 업데이트 설명서 씀={ns['uses_update']}")
    if problems:
        print("[실패] " + "; ".join(problems))
        return 1
    print("확인: 실행 파일의 ExeFS·RomFS는 본편과 같고 확장 헤더는 점프 ID·remaster만 다르다, 프로그램 ID는 업데이트 ID, "
          "설명서 콘텐츠의 Manual.bcma가 만든 것과 같다" + (", 이미 만든 본편 CIA와 콘텐츠 0이 같다" if PREPARED.exists() else ""))
    return 0


def _write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


if __name__ == "__main__":
    raise SystemExit(main())
