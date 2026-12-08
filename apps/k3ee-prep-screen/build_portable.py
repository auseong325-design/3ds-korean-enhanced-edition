"""Build the standalone Windows preview from an allowlist of files."""
from __future__ import annotations

import json
import platform
import shutil
import sys
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from flow import HERE, INDEX, PROFILES, ROLLBACK_INDEX, ROOT, WORK, installed_exports, worker

NAME = "k3ee-sd-prep-preview-windows-x64.zip"
PACKAGES = ("pyctr", "pycryptodomex", "pillow")
SOURCES = (
    "LICENSE",
    "apps/k3ee-prep-screen/screen.py",
    "apps/k3ee-prep-screen/flow.py",
    "apps/k3ee-pc-prep/app.py",
    "apps/k3ee-pc-prep/machine_scene.py",
    "apps/k3ee-pc-prep/worker.py",
    "configs/features.json",
    "configs/titles.json",
    "k3ee/__init__.py",
    "k3ee/cia.py",
    "k3ee/extract.py",
    "k3ee/paths.py",
    "k3ee/titles.py",
    "scripts/fetch_nus.py",
)
LAUNCHER = (
    '@echo off\r\n'
    'setlocal\r\n'
    'set "K3EE_RUNTIME=%~dp0runtime"\r\n'
    'set "TCL_LIBRARY=%K3EE_RUNTIME%\\tcl\\tcl8.6"\r\n'
    'set "TK_LIBRARY=%K3EE_RUNTIME%\\tcl\\tk8.6"\r\n'
    'start "" "%K3EE_RUNTIME%\\pythonw.exe" "%~dp0apps\\k3ee-prep-screen\\screen.py"\r\n'
)


def copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def bundle_runtime(target: Path) -> dict[str, str]:
    base = Path(sys.base_prefix)
    tag = f"python{sys.version_info.major}{sys.version_info.minor}"
    for name in ("python.exe", "pythonw.exe", f"{tag}.dll", "python3.dll", "LICENSE.txt"):
        copy_file(base / name, target / name)
    for source in base.glob("vcruntime*.dll"):
        copy_file(source, target / source.name)
    shutil.copytree(base / "Lib", target / "Lib", ignore=shutil.ignore_patterns(
        "site-packages", "__pycache__", "test", "tests", "idlelib", "ensurepip", "venv", "*.pyc",
    ))
    shutil.copytree(base / "DLLs", target / "DLLs", ignore=shutil.ignore_patterns(
        "_test*", "_ctypes_test.pyd", "*.ico",
    ))
    for name in ("tcl8", "tcl8.6", "tk8.6"):
        shutil.copytree(base / "tcl" / name, target / "tcl" / name, ignore=shutil.ignore_patterns("demos"))
    (target / f"{tag}._pth").write_text(".\nLib\nDLLs\nLib/site-packages\nimport site\n", encoding="ascii")
    versions = {"python": platform.python_version()}
    for name in PACKAGES:
        package = distribution(name)
        versions[name] = package.version
        for relative in package.files or ():
            if ".." in relative.parts or "__pycache__" in relative.parts or relative.suffix in {".pyc", ".pth"}:
                continue
            copy_file(package.locate_file(relative), target / "Lib/site-packages" / relative)
    return versions


def bundle_index(target: Path) -> None:
    custom = set()
    for profile in PROFILES:
        prepared = {item["title_id"]: worker.BUILD / item["build_path"] for item in worker.feature(profile)["install"]}
        installed_exports(profile, prepared)
        custom.update(prepared)
    originals = worker.cdn_selection(list(worker.CDN_OPTIONS))
    rows = []
    associated = set()
    recorded = set()
    for line in INDEX.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if not fields:
            associated = set()
            continue
        kind = fields[0]
        if kind == "T" and fields[1] in originals:
            associated = {"t", "c"}
            recorded.add(fields[1])
        elif kind == "J" and fields[1] in custom:
            associated = {"K"}
        elif kind not in associated:
            associated = set()
            continue
        rows.append(line)
    zone = worker.read_json(ROOT / "modules/nintendo-zone/module.json")
    title, version = zone["title_id"], zone["version"]
    if title in originals and title not in recorded:
        rows.append(f"T {title} {version} N 0 Nintendo Zone (FBI)")
        cached = worker.cdn_cache(worker.paths.DUMPS, title, version)
        if cached:
            origin, _ = cached
            tmd, ticket = origin / "tmd", origin / "cetk"
            rows.append(f"t {tmd.stat().st_size} {worker.digest(tmd)} {ticket.stat().st_size} {worker.digest(ticket)}")
            for chunk in worker.parse_tmd_chunks(tmd.read_bytes()):
                name = f"{chunk['id']:08x}"
                rows.append(f"c {name} {chunk['index']} {chunk['size']} {worker.digest(origin / name)}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(rows) + "\n", encoding="utf-8")


def bundle_rollback_index(target: Path) -> None:
    pinned = {}
    for item in worker.feature("plaza")["rollback"]:
        identity = f"{item['title_id']}_v{item['version']}"
        info = worker.paths.EXTRACTED / "kor" / identity / "info.json"
        if info.is_file():
            sha = worker.read_json(info).get("source_sha256", "")
            if len(sha) == 64 and all(c in "0123456789abcdef" for c in sha):
                pinned[identity] = sha
    target.write_text(json.dumps(pinned, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"} or sys.maxsize < 2**32:
        raise SystemExit("Windows x64 Python에서 ZIP을 빌드하세요.")
    WORK.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="bundle-", dir=WORK) as temp:
        stage = Path(temp) / "bundle"
        for name in SOURCES:
            copy_file(ROOT / name, stage / name)
        copy_file(HERE / "README.md", stage / "README-ko.md")
        for _, modules in worker.CDN_OPTIONS.values():
            for module in modules:
                relative = Path("modules") / module / "module.json"
                config = worker.read_json(ROOT / relative)
                target = stage / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps({"installs": config["installs"]}), encoding="utf-8")
        badge = Path("modules/badge-arcade/module.json")
        (stage / badge).parent.mkdir(parents=True, exist_ok=True)
        (stage / badge).write_text(json.dumps({"version": worker.read_json(ROOT / badge)["version"]}), encoding="utf-8")
        bundle_index(stage / INDEX.relative_to(ROOT))
        bundle_rollback_index(stage / ROLLBACK_INDEX.relative_to(ROOT))
        versions = bundle_runtime(stage / "runtime")
        (stage / "portable.json").write_text(json.dumps(versions, indent=2) + "\n", encoding="utf-8")
        (stage / "START.cmd").write_bytes(LAUNCHER.encode("ascii"))
        packed = Path(temp) / NAME
        with ZipFile(packed, "w", ZIP_DEFLATED, compresslevel=6) as archive:
            for source in sorted(stage.rglob("*")):
                if source.is_file():
                    archive.write(source, source.relative_to(stage).as_posix())
        zip_path = packed.replace(WORK / NAME)
    print(f"{zip_path}\nSHA-256 {worker.digest(zip_path)}")


if __name__ == "__main__":
    main()
