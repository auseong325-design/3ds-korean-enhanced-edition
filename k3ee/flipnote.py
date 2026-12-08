"""Flipnote Studio 3D(미국판 00040000000C6600 v2128) 한국어 문구 묶음 만들기.

문구는 `messageData/US_English/LayoutMessage.blz`·`SystemMessage.blz`다. 각각 BLZ(코드 압축과 같은 역방향 LZ)로 압축한
darc이고 안에 MSBT가 들어 있다. 한국 본체는 코드 패치(modules/flipnote/patch/code.s)로 이 미국 영어 자리를 읽는다.
번역은 modules/flipnote/strings/<묶음 이름>.json({MSBT 파일: {레이블: 문구}}).
다시 압축은 3dstool(blz)로 한다 — 원본을 풀었다 다시 압축하면 원본과 같은 바이트가 나온다(tests/test_flipnote.py).
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path

from .darc import read_darc, replace_in_darc
from .msbt import patch_msbt, read_msbt
from .paths import ROOT

MODULE = ROOT / "modules" / "flipnote"
TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
ARCHIVES = ("LayoutMessage", "SystemMessage")
FOLDER = "messageData/US_English"
TAG = re.compile(r"</?\d+\.\d+(?::[0-9A-F]*)?>")


def blz_decompress(data: bytes) -> bytes:
    from pyctr.type.exefs import decompress_code

    return decompress_code(data)


def blz_compress(data: bytes) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / "in.bin", Path(tmp) / "out.blz"
        src.write_bytes(data)
        res = subprocess.run([str(TOOL), "-zvf", str(src), "--compress-type", "blz", "--compress-out", str(dst)],
                             capture_output=True, text=True, errors="replace")
        if res.returncode != 0 or not dst.exists():
            raise RuntimeError(f"3dstool blz 압축 실패: {res.stdout}{res.stderr}")
        out = dst.read_bytes()
    if blz_decompress(out) != data:
        raise RuntimeError("blz 왕복 검사 실패")
    return out


def load_strings(name: str, module_dir: Path = MODULE) -> dict[str, dict[str, str]]:
    table = json.loads((module_dir / "strings" / f"{name}.json").read_text(encoding="utf-8"))
    return {f: {k: v for k, v in labels.items()} for f, labels in table.items() if not f.startswith("_")}


def localize_archive(data: bytes, table: dict[str, dict[str, str]]) -> bytes:
    """BLZ darc 하나에 번역을 입힌다. 없는 파일·레이블, 원문과 다른 끼워 넣기 표시는 거부한다."""
    arc = blz_decompress(data)
    files = read_darc(arc)
    changes = {}
    for member, labels in table.items():
        if member not in files:
            raise KeyError(f"darc에 {member}가 없다")
        original = read_msbt(files[member])
        for label, text in labels.items():
            if label not in original:
                raise KeyError(f"{member}에 {label}이 없다")
            if sorted(TAG.findall(text)) != sorted(TAG.findall(original[label])):
                raise ValueError(f"{member} {label}: 끼워 넣기 표시가 원문과 다르다")
        changes[member] = patch_msbt(files[member], labels)
    return blz_compress(replace_in_darc(arc, changes))


def romfs_files(romfs: Path) -> dict[str, bytes]:
    """modules/flipnote의 generated 진입점: 원본 RomFS → {RomFS 상대 경로: 내용}."""
    out = {}
    for name in ARCHIVES:
        rel = f"{FOLDER}/{name}.blz"
        out[rel] = localize_archive((romfs / rel).read_bytes(), load_strings(name))
    from .flipnote_title import PACK, korean_pack       # 타이틀 로고 ｢플립노트 스튜디오｣(k3ee/flipnote_title.py)

    out[PACK] = korean_pack((romfs / PACK).read_bytes())
    return out


def romfs_files_jpn(romfs: Path) -> dict[str, bytes]:
    """한국 본체에서 일본판이 읽는 순정 이름 그대로 앱 자료를 교체한다."""
    from .flipnote_title import PACK, japanese_reference_pack
    from .regional_reference import reference_file

    extra = ROOT / "modules" / "flipnote-jpn" / "strings"
    out = {}
    for name in ARCHIVES:
        table = load_strings(name)
        for member, labels in load_strings(name, extra.parent).items():
            table.setdefault(member, {}).update(labels)
        rel = f"messageData/JP_Japanese/{name}.blz"
        out[rel] = localize_archive((romfs / rel).read_bytes(), table)
    pack = "TexturePack/JP/JPTexturePack.blz"
    out[pack] = japanese_reference_pack((romfs / pack).read_bytes(), reference_file("flipnote-jpn", "romfs", PACK))
    return out
