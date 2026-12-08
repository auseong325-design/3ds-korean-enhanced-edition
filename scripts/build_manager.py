r"""홈브류 앱(apps/k3ee-manager, apps/k3ee-badge)을 빌드한다.

    .venv\Scripts\python.exe scripts\build_manager.py              패키지를 만들고 두 앱을 빌드
    .venv\Scripts\python.exe scripts\build_manager.py --no-package  패키지는 그대로 두고 앱만 다시 빌드
    .venv\Scripts\python.exe scripts\build_manager.py --out manager-20261130   결과를 새 폴더에(있으면 덮어쓰지 않음)
    .venv\Scripts\python.exe scripts\build_manager.py --out manager-20261130-cia --cia   설치형 CIA도 같은 ELF·패키지로(docs/MANAGER.md 10절)
    .venv\Scripts\python.exe scripts\build_manager.py --release   설치본에 적용하는 패치 전용 3dsx 빌드

관리 앱(k3ee.3dsx)은 패치 묶음(패키지)을 RomFS에 담는다. 패키지는 configs/features.json과 modules/에서 만들며
(k3ee/package.py), 풀어 둔 원본(workspace/extracted)과 CDN 덤프(workspace/dumps/nus)가 있어야 한다.
빌드는 WSL Ubuntu의 devkitPro로 하고, 결과는 workspace/build/manager/에 놓인다.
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

from k3ee.build import BuildError  # noqa: E402
from k3ee.package import build_package  # noqa: E402
from k3ee.paths import BUILD  # noqa: E402

APP = ROOT / "apps" / "k3ee-manager"
APPS = {APP: "k3ee", ROOT / "apps" / "k3ee-badge": "k3ee-badge"}   # 앱 폴더 → Makefile의 TARGET


def wsl_path(path: Path) -> str:
    resolved = str(path.resolve()).replace("\\", "/")
    return f"/mnt/{resolved[0].lower()}{resolved[2:]}"


def make(app: Path, *, clean: bool = False, release: bool = False) -> bool:
    script = f"set -e; source /etc/profile.d/devkit-env.sh 2>/dev/null || true; " \
             f"export DEVKITPRO=/opt/devkitpro DEVKITARM=/opt/devkitpro/devkitARM; cd '{wsl_path(app)}'; " \
             + ("make clean >/dev/null; " if clean else "") + "make -j4" + (" K3EE_RELEASE=1" if release else "")
    result = subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-lc", script], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    warnings = [line for line in (result.stdout + result.stderr).splitlines() if "warning:" in line or "error:" in line]
    for line in warnings[:40]:
        print("   ", line)
    if result.returncode != 0:
        print(app.name, result.stdout[-4000:], result.stderr[-4000:])
    return result.returncode == 0


def build_release(out: Path) -> int:
    destination = out / "k3ee.3dsx"
    if destination.exists():
        print(f"{destination}에 이미 빌드가 있습니다. --out으로 다른 이름을 고르십시오.")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as directory:
        app = Path(directory) / "app"
        shutil.copytree(APP, app, ignore=shutil.ignore_patterns("build", "*.elf", "*.smdh", "*.3dsx", "pkg", "host", "cia"))
        package = app / "romfs" / "pkg"
        build_package(package, release=True)
        if not make(app, release=True):
            return 1
        artifact = app / "k3ee.3dsx"
        if (package / "index.txt").read_bytes() not in artifact.read_bytes():
            raise BuildError("패치 전용 색인이 3dsx에 포함되지 않았습니다.")
        shutil.copyfile(artifact, destination)
    print(destination, destination.stat().st_size)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-package", action="store_true", help="패키지를 다시 만들지 않는다")
    parser.add_argument("--clean", action="store_true", help="앱을 처음부터 다시 빌드한다")
    parser.add_argument("--out", default="manager",
                        help="결과를 놓을 workspace/build 아래 폴더(기본 manager). 기본이 아닌 폴더에 이미 결과가 있으면 덮어쓰지 않는다")
    parser.add_argument("--cia", action="store_true", help="같은 ELF·패키지로 설치형 CIA(k3ee-manager.cia)도 만든다")
    parser.add_argument("--cia-version", type=int, default=0, help="설치형 CIA의 타이틀 버전(기본 0)")
    parser.add_argument("--release", action="store_true", help="설치된 타이틀에 패치만 적용하는 관리 앱을 별도로 빌드")
    args = parser.parse_args()
    if args.release:
        if args.cia or args.no_package:
            parser.error("--release는 --cia 또는 --no-package와 함께 쓸 수 없습니다")
        try:
            return build_release(BUILD / ("manager-release" if args.out == "manager" else args.out))
        except (BuildError, KeyError, OSError, ValueError) as exc:
            print(f"[패키지 실패] {exc}")
            return 1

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

    out = BUILD / args.out
    if args.out != "manager" and (any((out / f"{target}.3dsx").exists() for target in APPS.values()) or (out / "k3ee-manager.cia").exists()):
        print(f"{out}에 이미 빌드가 있다: 보존하려면 다른 --out을 쓰십시오")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    stamp_line = (package / "index.txt").read_text(encoding="utf-8").splitlines()[1].encode("utf-8")   # "build <시각>"
    for app, target in APPS.items():
        # make는 RomFS(패키지)가 바뀐 것을 모른다: 소스가 그대로면 예전 패키지가 든 3dsx를 그대로 둔다(2026-11-30에 겪음).
        # 3dsx만 지워 두면 make가 RomFS를 지금 패키지로 다시 묶는다.
        (app / f"{target}.3dsx").unlink(missing_ok=True)
        if not make(app, clean=args.clean):
            return 1
        built = (app / f"{target}.3dsx").read_bytes()
        if app == APP and stamp_line not in built:
            print(f"[빌드 실패] {target}.3dsx에 지금 패키지({stamp_line.decode()})가 들어 있지 않다")
            return 1
        shutil.copyfile(app / f"{target}.3dsx", out / f"{target}.3dsx")
        print(out / f"{target}.3dsx", (out / f"{target}.3dsx").stat().st_size)
    if args.cia:
        # 설치형: 방금 3dsx를 만든 같은 ELF·같은 RomFS(패키지)로 CIA를 만든다(docs/MANAGER.md 10절)
        from k3ee.manager_cia import build_cia
        summary = build_cia(APP / "k3ee.elf", package.parent, out, version=args.cia_version)
        summary["elf"] = hashlib.sha256((APP / "k3ee.elf").read_bytes()).hexdigest()
        summary["package_build"] = stamp_line.decode()
        (out / "cia-build.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        print(out / "k3ee-manager.cia", summary["cia_size"], summary["cia"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
