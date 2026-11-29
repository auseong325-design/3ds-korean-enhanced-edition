r"""홈브류 앱(apps/k3ee-manager, apps/k3ee-badge)을 빌드한다.

    .venv\Scripts\python.exe scripts\build_manager.py              패키지를 만들고 두 앱을 빌드
    .venv\Scripts\python.exe scripts\build_manager.py --no-package  패키지는 그대로 두고 앱만 다시 빌드

관리 앱(k3ee.3dsx)은 패치 묶음(패키지)을 RomFS에 담는다. 패키지는 configs/features.json과 modules/에서 만들며
(k3ee/package.py), 풀어 둔 원본(workspace/extracted)과 CDN 덤프(workspace/dumps/nus)가 있어야 한다.
빌드는 WSL Ubuntu의 devkitPro로 하고, 결과는 workspace/build/manager/에 놓인다.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.build import BuildError  # noqa: E402
from k3ee.package import build_package  # noqa: E402
from k3ee.paths import BUILD  # noqa: E402

APP = ROOT / "apps" / "k3ee-manager"
APPS = {APP: "k3ee", ROOT / "apps" / "k3ee-badge": "k3ee-badge"}   # 앱 폴더 → Makefile의 TARGET


def wsl_path(path: Path) -> str:
    resolved = str(path.resolve()).replace("\\", "/")
    return f"/mnt/{resolved[0].lower()}{resolved[2:]}"


def make(app: Path, *, clean: bool = False) -> bool:
    script = f"set -e; source /etc/profile.d/devkit-env.sh 2>/dev/null || true; " \
             f"export DEVKITPRO=/opt/devkitpro DEVKITARM=/opt/devkitpro/devkitARM; cd '{wsl_path(app)}'; " \
             + ("make clean >/dev/null; " if clean else "") + "make -j4"
    result = subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-lc", script], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    warnings = [line for line in (result.stdout + result.stderr).splitlines() if "warning:" in line or "error:" in line]
    for line in warnings[:40]:
        print("   ", line)
    if result.returncode != 0:
        print(app.name, result.stdout[-4000:], result.stderr[-4000:])
    return result.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-package", action="store_true", help="패키지를 다시 만들지 않는다")
    parser.add_argument("--clean", action="store_true", help="앱을 처음부터 다시 빌드한다")
    args = parser.parse_args()

    package = APP / "romfs" / "pkg"
    if not args.no_package:
        try:
            summary = build_package(package)
        except (BuildError, KeyError, FileNotFoundError) as exc:
            print(f"[패키지 실패] {exc}")
            return 1
        print(f"패키지: 모듈 {len(summary['modules'])}개, 순정 타이틀 {len(summary['titles'])}개, {summary['bytes']:,} 바이트")
        print(json.dumps(summary["modules"], ensure_ascii=False))
    elif not (package / "index.txt").is_file():
        print("패키지가 없다(--no-package 없이 한 번 빌드해야 한다)")
        return 1

    out = BUILD / "manager"
    out.mkdir(parents=True, exist_ok=True)
    for app, target in APPS.items():
        if not make(app, clean=args.clean):
            return 1
        shutil.copyfile(app / f"{target}.3dsx", out / f"{target}.3dsx")
        print(out / f"{target}.3dsx", (out / f"{target}.3dsx").stat().st_size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
