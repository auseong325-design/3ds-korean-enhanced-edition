"""Universal-Updater용 독립 UniStore. build_release가 검사한 공개용 ZIP만 설치한다."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .build import BuildError
from .paths import CONFIGS
from .release import GUIDE, NOTICES, RESTORE_SUMS, cia_path

AUTHOR = "auseong325-design"
REPO = f"https://github.com/{AUTHOR}/3ds-korean-enhanced-edition"
LATEST = f"{REPO}/releases/latest/download"
STORE = "k3ee.unistore"
STORE_URL = f"{LATEST}/{STORE}"
SHEET = "k3ee.t3x"


def _steps(source: str, stamp: str, suffix: str, *, install: bool = False) -> list[dict]:
    temp = f"sdmc:/k3ee-uu-{stamp}{suffix}.zip"
    steps = [
        {"type": "downloadFile", "file": f"{source}/k3ee-{stamp}{suffix}.zip", "output": temp},
        {"type": "extractFile", "file": temp, "input": "", "output": "sdmc:/"},
        {"type": "deleteFile", "file": temp},
    ]
    if install:
        installer = "sdmc:/" + cia_path(stamp)
        steps.extend([{"type": "installCia", "file": installer}, {"type": "deleteFile", "file": installer}])
    return steps


def store_data(stamp: str, tag: str | None = None, *, cia: bool = False, split: bool = False, restore: bool = False) -> dict:
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}", stamp):
        raise BuildError("빌드 번호가 올바르지 않습니다.")
    try:
        when = datetime.strptime(stamp, "%Y%m%d-%H%M%S").replace(tzinfo=timezone(timedelta(hours=9)))
    except ValueError as error:
        raise BuildError("빌드 날짜가 올바르지 않습니다.") from error
    if tag is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", tag):
        raise BuildError("릴리스 태그를 확인하십시오.")
    source = f"{REPO}/releases/download/{tag}" if tag else LATEST
    data = {
        "storeInfo": {
            "title": "K3EE", "author": AUTHOR, "description": "3DS 한국판 패치",
            "file": STORE, "url": STORE_URL, "sheet": SHEET, "sheetURL": f"{source}/{SHEET}",
            "version": 3, "revision": int(when.timestamp()),
        },
        "storeContent": [{
            "info": {
                "title": "3DS 한국판 패치", "author": AUTHOR, "wiki": REPO, "license": "GPL-3.0",
                "description": "한국판 3DS용 패치 도구와 엇갈림 Mii 광장 팩",
                "console": ["3DS"], "category": ["utility"], "version": stamp,
                "last_updated": when.astimezone(timezone.utc).strftime("%Y-%m-%d at %H:%M (UTC)"),
                "icon_index": 0, "sheet_index": 0,
            },
            "k3ee.3dsx": _steps(source, stamp, ""),
        }],
    }
    entry = data["storeContent"][0]
    if cia:
        entry["k3ee.cia"] = _steps(source, stamp, "-cia", install=True)
    if split:
        entry["info"]["description"] = "처음 설치는 k3ee, RC4부터는 빠른 업데이트. 광장 팩만 따로 받을 수도 있습니다."
        entry["빠른 업데이트.3dsx"] = _steps(source, stamp, "-tool-3dsx")
        if cia:
            entry["빠른 업데이트.cia"] = _steps(source, stamp, "-tool-cia", install=True)
        entry["광장 팩만"] = _steps(source, stamp, "-plaza")
    if restore:
        # 도구가 ｢설치된 정발판을 읽을 수 없습니다｣라고 알린 본체에서만 받는다(TESTING T110).
        if not entry["info"]["description"].endswith("."):      # 나누지 않은 묶음의 설명은 마침표 없이 끝난다(T112)
            entry["info"]["description"] += "."
        entry["info"]["description"] += " 도구가 설치된 정발판을 읽지 못한다고 알리면 광장 복원 팩도 받으세요."
        entry["광장 복원 팩"] = _steps(source, stamp, "-restore")
    return data


def _check_restore(summary: dict, packs: set[str]) -> bool:
    """복원 팩 ZIP이 있으면 경로와 해시를 확인한다. 기본 팩과 같은 폴더에 다른 이름으로만 풀려야 한다."""
    if "restore_zip" not in summary:
        return False
    archive = summary["restore_zip"]
    if (archive != summary["zip"].with_name(f"k3ee-{summary['build']}-restore.zip")
            or hashlib.sha256(archive.read_bytes()).hexdigest() != summary["restore_zip_sha256"]):
        raise BuildError("복원 팩 ZIP이 바뀌었습니다.")
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist()) - {RESTORE_SUMS}
        if (len(zf.namelist()) != len(names) + 1 or not names or names & packs
                or not all(re.fullmatch(r"k3ee/packs/[\w-]+\.k3k", name) for name in names)):
            raise BuildError("UniStore 복원 팩 경로를 확인하십시오.")
    return True


def _subset(archive: Path, dest: Path, members: set[str], sums: str) -> None:
    """검사한 전체 ZIP에서만 가져온다. 각 분할 ZIP은 자신이 쓰는 파일만 검증한다."""
    hashes = {}
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(dest, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        for name in sorted(members):
            data = src.read(name)
            hashes[name] = hashlib.sha256(data).hexdigest()
            target.writestr(name, data)
        manifest = "".join(f"{digest} *{name}\r\n" for name, digest in hashes.items()).encode()
        target.writestr(sums, manifest)
    with zipfile.ZipFile(dest) as check:
        if (check.read(sums) != manifest or len(check.namelist()) != len(hashes) + 1
                or any(hashlib.sha256(check.read(name)).hexdigest() != digest for name, digest in hashes.items())):
            raise BuildError(f"분할 ZIP 대조 실패: {dest.name}")


def _split_archives(summary: dict, packs: set[str]) -> bool:
    # 설치본의 팩을 검사할 수 없는 스토어이므로 RC4와 한 바이트라도 달라지면 전체 설치만 제공한다.
    archive, stamp = summary["zip"], summary["build"]
    baseline = json.loads((CONFIGS / "unistore-rc4-packs.json").read_text(encoding="utf-8"))
    with zipfile.ZipFile(archive) as src:
        current = {name: hashlib.sha256(src.read(name)).hexdigest() for name in packs}
    if "cia_zip" in summary:
        with zipfile.ZipFile(summary["cia_zip"]) as src:
            if any(hashlib.sha256(src.read(name)).hexdigest() != digest for name, digest in current.items()):
                raise BuildError("설치형과 일반 ZIP의 광장 팩이 다릅니다.")
    if current != baseline:
        return False
    common = {GUIDE, NOTICES, "k3ee/LICENSE.txt"}
    _subset(archive, archive.with_name(f"k3ee-{stamp}-tool-3dsx.zip"),
            common | {"3ds/k3ee.3dsx"}, "k3ee/SHA256SUMS.txt")
    if "cia_zip" in summary:
        _subset(summary["cia_zip"], archive.with_name(f"k3ee-{stamp}-tool-cia.zip"),
                common | {cia_path(stamp)}, "k3ee/SHA256SUMS-CIA.txt")
    _subset(archive, archive.with_name(f"k3ee-{stamp}-plaza.zip"), packs, "k3ee/SHA256SUMS-plaza.txt")
    return True


def build_unistore(summary: dict, tool: Path, tag: str | None = None) -> Path:
    import qrcode

    archive = summary["zip"]
    out = archive.parent
    if (archive.name != f"k3ee-{summary['build']}.zip"
            or hashlib.sha256(archive.read_bytes()).hexdigest() != summary["zip_sha256"]):
        raise BuildError("공개용 ZIP이 바뀌었습니다.")
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        fixed = {"3ds/k3ee.3dsx", GUIDE, NOTICES, "k3ee/LICENSE.txt", "k3ee/SHA256SUMS.txt"}
        packs = set(names) - fixed
        if (len(names) != len(set(names)) or not fixed.issubset(names) or not packs
                or not all(re.fullmatch(r"k3ee/packs/[\w-]+\.k3k", name) for name in packs)):
            raise BuildError("UniStore 설치 경로를 확인하십시오.")
    if "cia_zip" in summary:
        cia_zip = summary["cia_zip"]
        if (cia_zip != out / f"k3ee-{summary['build']}-cia.zip"
                or hashlib.sha256(cia_zip.read_bytes()).hexdigest() != summary["cia_zip_sha256"]):
            raise BuildError("설치형 ZIP이 바뀌었습니다.")
        expected = (fixed | packs) - {"3ds/k3ee.3dsx", "k3ee/SHA256SUMS.txt"}
        expected.update({cia_path(summary["build"]), "k3ee/SHA256SUMS-CIA.txt"})
        with zipfile.ZipFile(cia_zip) as zf:
            if sorted(zf.namelist()) != sorted(expected):
                raise BuildError("UniStore 설치형 경로를 확인하십시오.")
    restore = _check_restore(summary, packs)
    data = store_data(summary["build"], tag, cia="cia_zip" in summary, split=_split_archives(summary, packs), restore=restore)
    # WSL이 종료 후에도 작업 폴더를 잡아 둘 수 있어 빌드 폴더를 그대로 쓴다.
    (tool / "icon.t3s").write_text("--atlas -f rgba -z auto\nicon.png\n", encoding="ascii", newline="\n")
    try:
        subprocess.run(["wsl.exe", "-d", "Ubuntu", "--exec", "/opt/devkitpro/tools/bin/tex3ds",
                        "-i", "icon.t3s", "-o", SHEET], cwd=tool, check=True)
    except subprocess.CalledProcessError as error:
        raise BuildError("UniStore 아이콘 변환에 실패했습니다.") from error
    (tool / SHEET).replace(out / SHEET)
    qrcode.make(STORE_URL).save(out / "k3ee-qr.png")
    (out / STORE).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return out / STORE
