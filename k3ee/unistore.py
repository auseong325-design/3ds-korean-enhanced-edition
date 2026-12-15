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
from .release import GUIDE, NOTICES, cia_path

AUTHOR = "auseong325-design"
REPO = f"https://github.com/{AUTHOR}/3ds-korean-enhanced-edition"
LATEST = f"{REPO}/releases/latest/download"
STORE = "k3ee.unistore"
STORE_URL = f"{LATEST}/{STORE}"
SHEET = "k3ee.t3x"


def store_data(stamp: str, tag: str | None = None, *, cia: bool = False) -> dict:
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}", stamp):
        raise BuildError("빌드 번호가 올바르지 않습니다.")
    try:
        when = datetime.strptime(stamp, "%Y%m%d-%H%M%S").replace(tzinfo=timezone(timedelta(hours=9)))
    except ValueError as error:
        raise BuildError("빌드 날짜가 올바르지 않습니다.") from error
    if tag is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", tag):
        raise BuildError("릴리스 태그를 확인하십시오.")
    source = f"{REPO}/releases/download/{tag}" if tag else LATEST
    temp = f"sdmc:/k3ee-uu-{stamp}.zip"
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
            "k3ee.3dsx": [
                {"type": "downloadFile", "file": f"{source}/k3ee-{stamp}.zip", "output": temp},
                {"type": "extractFile", "file": temp, "input": "", "output": "sdmc:/"},
                {"type": "deleteFile", "file": temp},
            ],
        }],
    }
    if cia:
        temp = f"sdmc:/k3ee-uu-{stamp}-cia.zip"
        installer = "sdmc:/" + cia_path(stamp)
        data["storeContent"][0]["k3ee.cia"] = [
            {"type": "downloadFile", "file": f"{source}/k3ee-{stamp}-cia.zip", "output": temp},
            {"type": "extractFile", "file": temp, "input": "", "output": "sdmc:/"},
            {"type": "deleteFile", "file": temp},
            {"type": "installCia", "file": installer},
            {"type": "deleteFile", "file": installer},
        ]
    return data


def build_unistore(summary: dict, tool: Path, tag: str | None = None) -> Path:
    import qrcode

    archive = summary["zip"]
    out = archive.parent
    data = store_data(summary["build"], tag, cia="cia_zip" in summary)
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
