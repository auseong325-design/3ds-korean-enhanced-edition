r"""공개용 묶음(SD 카드에 그대로 푸는 zip)을 만든다.

    .venv\Scripts\python.exe scripts\build_release.py --tool tool-20261206d
    .venv\Scripts\python.exe scripts\build_release.py --tool tool-next --cia --unistore
    .venv\Scripts\python.exe scripts\build_release.py --tool tool-20261206d --packs workspace\build\tool-rs\packs --out release-20261206

--tool은 scripts\build_tool.py로 만든 배포용 빌드 폴더(workspace\build 아래)다. 개발용(--dev) 빌드나 시험용 주소가 든 빌드는 거부한다.
--packs에서 배포용 ｢만들어 설치｣ 항목의 팩과 되돌리기 팩만 골라 넣는다. 결과는 workspace\build\<out>\sd(묶음 폴더)와
workspace\build\<out>\k3ee-<빌드>.zip이다. 구성은 k3ee/release.py 머리에 있다.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.build import BuildError  # noqa: E402
from k3ee.paths import BUILD  # noqa: E402
from k3ee.release import build_cia_release, build_release, build_restore_release  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tool", required=True, help="workspace/build 아래 도구 빌드 폴더 이름")
    parser.add_argument("--unistore", action="store_true", help="Universal-Updater 등록 파일과 QR도 생성")
    parser.add_argument("--cia", action="store_true", help="HOME 설치형 ZIP도 만들고 스토어에 두 형식 등록")
    parser.add_argument("--tag", help="ZIP과 아이콘을 고정할 GitHub 릴리스 태그(기본 latest)")
    parser.add_argument("--packs", type=Path, default=BUILD / "tool-rs" / "packs", help="팩(*.k3k)이 있는 폴더")
    parser.add_argument("--restore-packs", type=Path,
                        help="복원 팩(설치된 정발판을 읽지 않는 광장 팩) 폴더. 주면 선택 묶음 k3ee-<빌드>-restore.zip도 만든다")
    parser.add_argument("--out", help="workspace/build 아래 결과 폴더 이름(기본: release-<빌드>)")
    args = parser.parse_args()
    if args.tag and not args.unistore:
        parser.error("--tag는 --unistore와 함께 사용하십시오.")
    tool = BUILD / args.tool
    try:
        stamp = (tool / "romfs" / "pkg" / "index.txt").read_text(encoding="utf-8").splitlines()[1].removeprefix("build ")
        output = BUILD / (args.out or f"release-{stamp}")
        if args.unistore:
            from k3ee.unistore import build_unistore, store_data
            store_data(stamp, args.tag)  # 출력 폴더를 만들기 전에 태그와 빌드 번호부터 검사
        if (args.unistore or args.cia or args.restore_packs) and (output.resolve().parent != BUILD.resolve() or output.exists()):
            raise BuildError("workspace/build 아래에 새 결과 폴더 이름을 지정하십시오.")
        summary = build_release(tool, args.packs, output)
        if args.cia:
            print(build_cia_release(summary, tool), summary["cia_zip_sha256"])
        if args.restore_packs:
            print(build_restore_release(summary, args.packs, args.restore_packs), summary["restore_zip"].stat().st_size,
                  "sha256", summary["restore_zip_sha256"])
            for name, (size, sha) in summary["restore_files"].items():
                print(f"  {sha[:12]}  {size:>10}  {name}")
        if args.unistore:
            print(build_unistore(summary, tool, args.tag))
            extra = sorted(set(output.glob("*.zip")) - {summary["zip"], summary.get("cia_zip"), summary.get("restore_zip")})
            if not extra:
                print("광장 팩이 RC4와 달라 전체 설치만 제공합니다.")
            for path in extra:
                print(f"{path}  {path.stat().st_size}  sha256 {hashlib.sha256(path.read_bytes()).hexdigest()}")
    except (BuildError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    for name, (size, sha) in summary["files"].items():
        print(f"  {sha[:12]}  {size:>10}  {name}")
    print(f"{summary['zip']}  {summary['zip'].stat().st_size}  sha256 {summary['zip_sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
