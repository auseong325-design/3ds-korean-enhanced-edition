r"""공개용 묶음(SD 카드에 그대로 푸는 zip)을 만든다.

    .venv\Scripts\python.exe scripts\build_release.py --tool tool-20261206d
    .venv\Scripts\python.exe scripts\build_release.py --tool tool-20261206d --packs workspace\build\tool-rs\packs --out release-20261206

--tool은 scripts\build_tool.py로 만든 배포용 빌드 폴더(workspace\build 아래)다. 개발용(--dev) 빌드나 시험용 주소가 든 빌드는 거부한다.
--packs에서 배포용 ｢만들어 설치｣ 항목의 팩과 되돌리기 팩만 골라 넣는다. 결과는 workspace\build\<out>\sd(묶음 폴더)와
workspace\build\<out>\k3ee-<빌드>.zip이다. 구성은 k3ee/release.py 머리에 있다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.build import BuildError  # noqa: E402
from k3ee.paths import BUILD  # noqa: E402
from k3ee.release import build_release  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tool", required=True, help="workspace/build 아래 도구 빌드 폴더 이름")
    parser.add_argument("--packs", type=Path, default=BUILD / "tool-rs" / "packs", help="팩(*.k3k)이 있는 폴더")
    parser.add_argument("--out", help="workspace/build 아래 결과 폴더 이름(기본: release-<빌드>)")
    args = parser.parse_args()
    tool = BUILD / args.tool
    try:
        stamp = (tool / "romfs" / "pkg" / "index.txt").read_text(encoding="utf-8").splitlines()[1].removeprefix("build ")
        summary = build_release(tool, args.packs, BUILD / (args.out or f"release-{stamp}"))
    except (BuildError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    for name, (size, sha) in summary["files"].items():
        print(f"  {sha[:12]}  {size:>10}  {name}")
    print(f"{summary['zip']}  {summary['zip'].stat().st_size}  sha256 {summary['zip_sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
