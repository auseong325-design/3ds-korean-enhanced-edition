r"""시스템 모듈 패치(modules/ns, modules/act)를 만들고, 원하면 SD에 올리거나 내린다(k3ee/sysmodule.py).

    .venv\Scripts\python.exe scripts\build_sysmodule_patch.py ns act               만들기만
    .venv\Scripts\python.exe scripts\build_sysmodule_patch.py ns --sd D:           SD의 luma/sysmodules에 올린다
    .venv\Scripts\python.exe scripts\build_sysmodule_patch.py act --sd D: --remove 내린다
    .venv\Scripts\python.exe scripts\build_sysmodule_patch.py ns act --sd D: --status

ns: 다른 소프트웨어가 NNID 설정으로 바로 점프할 때 미국판(설치된 것)을 연다.
act: 본체에서 새 PNID를 만들 때 계정 언어를 ko 대신 en으로 보낸다(Pretendo가 ko를 아직 받지 않음).
둘 다 에뮬레이터가 실제 모듈로 돌리지 않아 실기에서만 확인된다. 올린 뒤 이상하면 --remove로 내린다(NAND는 건드리지 않는다).
Nimbus·NetPass가 같은 파일을 쓰면 병합한다. 그쪽이 업데이트로 파일을 덮어쓰면 이 스크립트로 다시 올린다.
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
from k3ee.ips import apply_ips  # noqa: E402
from k3ee.paths import BUILD  # noqa: E402
from k3ee.sysmodule import build, deploy, remove, state  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modules", nargs="+", choices=["ns", "act"])
    parser.add_argument("--sd", type=Path)
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    if args.sd and not (args.sd / "luma").is_dir():
        print(f"[실패] {args.sd}에 luma 폴더가 없다")
        return 1
    failed = False
    for name in args.modules:
        try:
            original, ours, meta = build(name)
        except (BuildError, ValueError) as exc:
            print(f"[실패] {exc}")
            failed = True
            continue
        out = BUILD / "sysmodules" / meta["luma_path"]
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(ours)
        changed = [i for i, (a, b) in enumerate(zip(original, apply_ips(original, ours))) if a != b]
        print(f"{name}: {out.name} ({len(ours)}바이트, 바뀐 바이트 {len(changed)}개 @ {changed[0]:#x}~{changed[-1]:#x})")
        if not args.sd:
            continue
        try:
            if args.status:
                print(f"  SD: {state(args.sd, meta['luma_path'])}")
            elif args.remove:
                print(f"  SD: {remove(args.sd, meta['luma_path'])}")
            else:
                print(f"  SD: {deploy(args.sd, original, ours, meta['luma_path'])}")
        except ValueError as exc:
            print(f"  [실패] {exc}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
