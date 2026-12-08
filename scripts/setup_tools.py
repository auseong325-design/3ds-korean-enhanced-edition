"""configs/tools.lock.json에 고정된 PC 도구를 tools/ 아래에 내려받는다.

    .venv\\Scripts\\python.exe scripts\\setup_tools.py            # 작은 도구만
    .venv\\Scripts\\python.exe scripts\\setup_tools.py --all      # Ghidra 포함
    .venv\\Scripts\\python.exe scripts\\setup_tools.py ghidra     # 이름 지정

처음 받을 때 SHA-256을 tools.lock.json에 기록하고, 이후에는 같은 값인지 대조한다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 콘솔 인코딩(cp949 등)으로 못 쓰는 글자가 있어도 죽지 않게 한다
for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")
LOCK = ROOT / "configs" / "tools.lock.json"
TOOLS = ROOT / "tools"
CACHE = TOOLS / "_downloads"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _find_7z() -> str | None:
    found = shutil.which("7z")
    if found:
        return found
    for candidate in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if Path(candidate).is_file():
            return candidate
    return None


def install_wsl(name: str, spec: dict) -> bool:
    """WSL Ubuntu의 rustup으로 고정한 Rust 툴체인을 받는다(tools/가 아니라 WSL의 ~/.rustup에 놓인다)."""
    toolchain = spec["version"]
    script = ("source ~/.cargo/env 2>/dev/null; command -v rustup >/dev/null || exit 3; "
              f"rustup toolchain install {toolchain} --profile minimal --component rust-src >/dev/null 2>&1; "
              f"rustc +{toolchain} --version")
    result = subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-c", script], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    if result.returncode == 3:
        print(f"[오류] {name}: WSL Ubuntu에 rustup이 없다. https://rustup.rs 의 안내대로 먼저 설치한다.")
        return False
    found = result.stdout.strip()
    if result.returncode != 0 or found != spec["check"]:
        print(f"[오류] {name}: 기대한 컴파일러가 아니다\n  기대 {spec['check']}\n  실제 {found or result.stderr.strip()[-200:]}")
        return False
    print(f"[있음] {name} {toolchain} (WSL)")
    return True


def install(name: str, spec: dict) -> bool:
    if spec.get("wsl") == "rustup":
        return install_wsl(name, spec)
    target = TOOLS / name
    if (target / spec["check"]).is_file():
        print(f"[있음] {name} {spec['version']}")
        return True

    archive = CACHE / spec["url"].rsplit("/", 1)[-1]
    if not archive.is_file():
        CACHE.mkdir(parents=True, exist_ok=True)
        print(f"[받는 중] {name} {spec['version']} ...")
        part = archive.with_name(archive.name + ".part")
        with urllib.request.urlopen(spec["url"], timeout=120) as response, open(part, "wb") as out:
            shutil.copyfileobj(response, out, 1 << 20)
        part.replace(archive)

    actual = _sha256(archive)
    expected = spec.get("sha256")
    if expected and expected != actual:
        print(f"[오류] {name}: SHA-256 불일치\n  기대 {expected}\n  실제 {actual}")
        return False
    spec["sha256"] = actual

    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    if spec["archive"] == "zip":
        with zipfile.ZipFile(archive) as z:
            z.extractall(target)
    elif spec["archive"] == "7z":
        seven = _find_7z()
        if not seven:
            print(f"[오류] {name}: 7z를 찾지 못했다 (7-Zip 설치 필요)")
            return False
        subprocess.run([seven, "x", "-y", f"-o{target}", str(archive)], check=True, stdout=subprocess.DEVNULL)
    else:
        raise ValueError(spec["archive"])

    # 압축 안에 단일 최상위 폴더만 있고 check 파일이 그 안에 있으면 한 단계 올린다
    if not (target / spec["check"]).is_file():
        children = list(target.iterdir())
        if len(children) == 1 and children[0].is_dir() and (children[0] / spec["check"]).is_file():
            inner = children[0]
            for item in inner.iterdir():
                item.rename(target / item.name)
            inner.rmdir()
    if not (target / spec["check"]).is_file():
        found = list(target.rglob(Path(spec["check"]).name))
        print(f"[오류] {name}: {spec['check']}가 없다 (발견: {[str(f.relative_to(target)) for f in found][:3]})")
        return False
    print(f"[설치] {name} {spec['version']} -> {target}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="*", help="받을 도구 이름 (생략하면 작은 도구 전부)")
    parser.add_argument("--all", action="store_true", help="large 표시 도구(Ghidra)까지 포함")
    args = parser.parse_args()

    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    tools = lock["tools"]
    names = args.names or [n for n, s in tools.items() if args.all or not s.get("large")]
    unknown = [n for n in names if n not in tools]
    if unknown:
        parser.error(f"모르는 도구: {unknown}")

    ok = True
    for name in names:
        try:
            ok &= install(name, tools[name])
        except Exception as exc:
            print(f"[실패] {name}: {type(exc).__name__}: {exc}")
            ok = False
    LOCK.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
