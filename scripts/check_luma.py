r"""SD의 Luma3DS(boot.firm)가 이 프로젝트와 맞는지 점검하고, 잘 되던 boot.firm을 PC에 보관·복원한다(k3ee/luma_compat.py).

    .venv\Scripts\python.exe scripts\check_luma.py D:\                 버전·IPS(v13.5 규칙)·config.ini 점검
    .venv\Scripts\python.exe scripts\check_luma.py D:\ --save          지금 boot.firm을 workspace/luma-firm/에 보관(잘 될 때)
    .venv\Scripts\python.exe scripts\check_luma.py D:\ --list          보관한 boot.firm 목록
    .venv\Scripts\python.exe scripts\check_luma.py D:\ --restore v13.5 보관본으로 SD boot.firm을 되돌림(지금 것은 먼저 보관)

Universal-Updater 등으로 Luma를 올린 뒤에는 이것부터 돌린다. 문제가 있으면 종료 코드 1.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.luma_compat import check_sd, firm_version  # noqa: E402
from k3ee.paths import ROOT as _ROOT  # noqa: E402

STORE = _ROOT / "workspace" / "luma-firm"


def stored() -> list[Path]:
    return sorted(STORE.glob("*.firm"))


def save(firm: Path) -> Path:
    data = firm.read_bytes()
    name = f"{firm_version(data) or 'unknown'}_{hashlib.sha256(data).hexdigest()[:8]}.firm"
    STORE.mkdir(parents=True, exist_ok=True)
    dest = STORE / name
    if not dest.exists():
        dest.write_bytes(data)
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sd", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--save", action="store_true", help="지금 SD의 boot.firm을 보관한다")
    group.add_argument("--list", action="store_true", help="보관한 boot.firm 목록")
    group.add_argument("--restore", metavar="버전|파일", help="보관본으로 SD의 boot.firm을 바꾼다")
    args = parser.parse_args()
    firm = args.sd / "boot.firm"

    if args.list:
        for path in stored():
            print(path.name)
        return 0
    if args.save:
        print(f"보관: {save(firm)}")
        return 0
    if args.restore:
        matches = [p for p in stored() if p.name == args.restore or p.name.startswith(args.restore + "_")]
        if len(matches) != 1:
            print(f"보관본을 하나로 고를 수 없다: {[p.name for p in matches] or '없음'} (--list로 확인)")
            return 2
        if firm.exists():
            print(f"지금 boot.firm 보관: {save(firm)}")
        shutil.copyfile(matches[0], firm)
        if firm.read_bytes() != matches[0].read_bytes():
            print("[실패] SD에 쓴 boot.firm이 보관본과 다르다")
            return 1
        print(f"SD boot.firm ← {matches[0].name}. 본체를 다시 켜야 적용된다.")
        return 0

    report = check_sd(args.sd)
    for line in report.lines():
        print(line)
    return 1 if report.problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
