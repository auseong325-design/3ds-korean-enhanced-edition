r"""본체 도구(apps/k3ee-rs)가 쓰는 차이 팩(*.k3k)을 만든다.

    .venv\Scripts\python.exe scripts\build_pack.py --target <확인을 마친 목표 CIA> --out <팩.k3k> [--official <버전>] <정발 CIA…>
    .venv\Scripts\python.exe scripts\build_pack.py --undo --target <정발 CIA> --out <되돌리기 팩.k3k> [<같은 정발 CIA>]
    .venv\Scripts\python.exe scripts\build_pack.py --check <팩.k3k> [<정발 CIA…>]

--undo는 되돌리기 팩이다: 목표가 정발 CIA 그 자체라서, 본체 도구가 새 버전을 설치하기 직전에
정발 CIA를 SD(k3ee/rollback)에 만들어 둔다. 사용자가 정발 CIA 파일을 갖고 있지 않아도 되돌릴 수 있게 하는 것이다.
원본을 주지 않으면 정발 CIA 전체를 팩에 담는다(설치본을 읽지 못하는 실기에서도 만들 수 있다, docs/TESTING.md T109).
원본으로 같은 정발 CIA를 주면 설치돼 있는 정발 타이틀에서 다시 만드는 작은 팩이 된다(RC6까지의 방식).

정발 CIA는 복호화한 것이어야 한다(팩을 만드는 PC에서만 그렇다. 사용자의 본체에서는 그 타이틀이 설치돼 있기만 하면 된다).
만든 뒤 팩을 PC에서 다시 풀어 목표 CIA와 SHA-256이 같은지 확인한다. 팩은 workspace/ 아래에 둔다(형식: k3ee/pack.py).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.build import BuildError  # noqa: E402
from k3ee.pack import apply_pack, build_pack  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", type=Path, help="목표 CIA")
    parser.add_argument("--out", type=Path, help="만들 팩 파일")
    parser.add_argument("--official", type=int, help="되돌릴 때 설치할 정발 버전(없던 타이틀이면 생략)")
    parser.add_argument("--undo", action="store_true", help="되돌리기 팩으로 만든다(목표 = 정발 CIA)")
    parser.add_argument("--check", type=Path, help="있는 팩을 풀어 보기만 한다")
    parser.add_argument("sources", type=Path, nargs="*", help="정발 CIA(복호화한 것). 되돌리기 팩은 생략할 수 있다")
    args = parser.parse_args()
    try:
        if args.check:
            print(apply_pack(args.check, args.sources))
            return 0
        if not args.target or not args.out:
            parser.error("--target과 --out이 필요합니다.")
        if not args.sources and not args.undo:
            parser.error("원본 CIA가 필요합니다(원본 없이 만드는 것은 --undo 팩뿐입니다).")
        report = build_pack(args.target, args.sources, args.out, official=args.official, undo=args.undo)
        if apply_pack(args.out, args.sources) != report["output_sha256"]:
            raise BuildError("만든 팩을 풀어 보니 목표와 다릅니다.")
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0
    except BuildError as error:
        if args.out and not args.check and args.out.exists():
            args.out.unlink()
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
