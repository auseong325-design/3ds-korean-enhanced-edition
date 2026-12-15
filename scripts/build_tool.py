r"""본체 도구(apps/k3ee-rs, Rust)를 빌드한다.

    .venv\Scripts\python.exe scripts\build_tool.py                    패치 묶음(패키지)을 만들고 k3ee.3dsx를 빌드
    .venv\Scripts\python.exe scripts\build_tool.py --no-package        패키지는 그대로 두고 앱만 다시 빌드
    .venv\Scripts\python.exe scripts\build_tool.py --out tool-20261204  결과를 새 폴더에(있던 3dsx는 덮어쓰지 않음)
    .venv\Scripts\python.exe scripts\build_tool.py --host              PC용 실행 파일(시험·대조용)만 빌드
    .venv\Scripts\python.exe scripts\build_tool.py --test              PC에서 cargo test
    .venv\Scripts\python.exe scripts\build_tool.py --out tool-next --cia-version 4   같은 빌드의 HOME 설치형 CIA도 제작

결과는 workspace/build/<out>/k3ee.3dsx다. 패키지는 configs/features.json과 modules/에서 만든다(k3ee/package.py의 tool
방식: 기능 목록은 설치본 패치와 같고, 필요한 타이틀의 CDN 해시와 ｢만들어 설치｣ 항목이 더 들어간다).
빌드는 WSL Ubuntu에서 한다: devkitPro(/opt/devkitpro)와 rustup의 고정 야간 빌드(apps/k3ee-rs/rust-toolchain.toml,
scripts/setup_tools.py rust-3ds). 중간 산출물은 WSL의 ~/k3ee-target에 둔다(/mnt/c 위에서는 빌드가 매우 느리다).
"""

from __future__ import annotations

import argparse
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

APP = ROOT / "apps" / "k3ee-rs"
TARGET = "armv6k-nintendo-3ds"
TITLE = ("k3ee 패치", "3DS 한국판 기능 복원 도구", "3DS Korean Enhanced Edition")

PRELUDE = """set -e
source ~/.cargo/env
export DEVKITPRO=/opt/devkitpro DEVKITARM=/opt/devkitpro/devkitARM
export PATH=$DEVKITARM/bin:$DEVKITPRO/tools/bin:$PATH
export CARGO_TARGET_DIR=$HOME/k3ee-target
export CARGO_TARGET_ARMV6K_NINTENDO_3DS_LINKER=arm-none-eabi-gcc
cd '{app}'
"""


def wsl_path(path: Path) -> str:
    resolved = str(path.resolve()).replace("\\", "/")
    return f"/mnt/{resolved[0].lower()}{resolved[2:]}"


def wsl(script: str, work: Path) -> bool:
    """bash 스크립트를 파일로 써서 WSL에서 돌린다(한글 인자가 명령줄을 거치며 깨지지 않게)."""
    work.mkdir(parents=True, exist_ok=True)
    file = work / "build.sh"
    file.write_text(PRELUDE.format(app=wsl_path(APP)) + script, encoding="utf-8", newline="\n")
    result = subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", wsl_path(file)], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    text = result.stdout + result.stderr
    if result.returncode != 0:
        print(text[-6000:])
        return False
    for line in text.splitlines():
        if line.startswith(("test result", "warning: unused", "error")) or "k3ee.3dsx" in line or "k3ee-host" in line:
            print("   ", line)
    return True


def host_binary() -> str:
    """PC용 실행 파일의 WSL 경로."""
    return "$HOME/k3ee-target/release/k3ee"


def build_3dsx(out: Path, stamp: str) -> bool:
    from k3ee.manager_cia import icon_images
    icon_images()[0].save(out / "icon.png")
    staged = out / "k3ee.3dsx.new"
    script = f"""export K3EE_BUILD='{stamp}'
cargo build --release -Z build-std=std,panic_abort --target {TARGET}
elf=$CARGO_TARGET_DIR/{TARGET}/release/k3ee.elf
cp "$elf" '{wsl_path(out / "k3ee.elf")}'
smdhtool --create '{TITLE[0]}' '{TITLE[1]}' '{TITLE[2]}' '{wsl_path(out / "icon.png")}' '{wsl_path(out / "k3ee.smdh")}'
3dsxtool "$elf" "$HOME/k3ee-target/k3ee.3dsx" --smdh='{wsl_path(out / "k3ee.smdh")}' --romfs='{wsl_path(out / "romfs")}'
cp "$HOME/k3ee-target/k3ee.3dsx" '{wsl_path(staged)}'
arm-none-eabi-size "$elf" | tail -1
"""
    if not wsl(script, out):
        return False
    index = (out / "romfs" / "pkg" / "index.txt").read_bytes()
    if index not in staged.read_bytes():
        raise BuildError("패키지 색인이 3dsx에 들어가지 않았습니다.")
    staged.replace(out / "k3ee.3dsx")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="tool", help="workspace/build 아래 결과 폴더 이름")
    parser.add_argument("--no-package", action="store_true", help="패키지를 다시 만들지 않는다")
    parser.add_argument("--host", action="store_true", help="PC용 실행 파일만 빌드한다")
    parser.add_argument("--test", action="store_true", help="PC에서 cargo test를 돌린다")
    parser.add_argument("--cia-version", type=int, help="HOME 설치형 CIA도 제작할 때 버전(1~65535)")
    parser.add_argument("--dev", action="store_true", help="실기 확인 전인 ｢만들어 설치｣ 항목까지 넣는다(배포용 아님)")
    args = parser.parse_args()
    if args.cia_version is not None and (args.host or args.test or not 1 <= args.cia_version <= 65535):
        parser.error("--cia-version은 본체 빌드에서 1~65535로 지정하십시오.")
    out = BUILD / args.out
    if args.cia_version is not None and (out / "cia/k3ee.cia").exists():
        parser.error("이미 설치형 CIA가 있습니다. --out으로 새 빌드 폴더 이름을 고르십시오.")
    try:
        if args.test:
            return 0 if wsl("cargo test --release 2>&1\n", out) else 1
        if args.host:
            return 0 if wsl(f"cargo build --release 2>&1\necho k3ee-host {host_binary()}\n", out) else 1
        if (out / "k3ee.3dsx").exists() and args.out != "tool":
            print(f"{out / 'k3ee.3dsx'}에 이미 빌드가 있습니다. --out으로 다른 이름을 고르십시오.")
            return 1
        package = out / "romfs" / "pkg"
        if not args.no_package:
            summary = build_package(package, tool=True, dev=args.dev)
            print(f"패키지: 모듈 {len(summary['modules'])}개, 타이틀 {len(summary['titles'])}개, "
                  f"{summary['bytes'] / 1048576:.1f} MiB, 색인 {summary['index_lines']}줄")
        if not (package / "index.txt").is_file():
            print("패키지가 없습니다. --no-package 없이 다시 돌리십시오.")
            return 1
        stamp = (package / "index.txt").read_text(encoding="utf-8").splitlines()[1].removeprefix("build ")
        if not build_3dsx(out, stamp):
            return 1
        artifact = out / "k3ee.3dsx"
        print(artifact, artifact.stat().st_size)
        if args.cia_version is not None:
            from k3ee.tool_cia import build_installed
            print("HOME 설치형", build_installed(out, args.cia_version))
        return 0
    except (BuildError, ValueError, OSError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
