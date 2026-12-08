r"""닌텐도 비디오·어느새 TV·애니메이션 채널 한국어 본편 CIA를 만든다(시험·개발 전용 — 닌텐도 파일이 들어 있어 배포물이 아니다).

    .venv\Scripts\python.exe scripts\build_group2_cia.py nintendo-video|itsunoma-tv|anime-channel [--emu]

소유자 원본 CIA(평문 NCCH)에서 바꾸는 것은 셋뿐이다:
  - ExeFS icon(SMDH): 한국어 칸(언어 7)에 이름을 넣는다(원본은 비어 있어 한국 HOME 메뉴에서 이름이 빈칸).
  - ExeFS banner: 한국 칸(0x44)을 더한다(닌텐도 비디오·어느새 TV, k3ee/cbmd.py). 애니메이션 채널은 유럽 8개 언어가 쓰는 영어 로고라 그대로.
  - 콘텐츠 1(전자 설명서): RomFS의 Manual.bcma를 한국어 설명서(k3ee/group2_manual.py, KOR_ko 자리)로 바꾼다.
HOME 메뉴는 배너·아이콘을 본편에서만 읽고(SHOP.md), NS는 업데이트가 없으면 본편 설명서를 쓰므로 한 CIA로 셋이 다 적용된다.
실행 파일(.code)·확장 헤더·RomFS(앱 문구는 LayeredFS로 따로)·TMD 버전은 원본 그대로다. 서명이 맞지 않아 서명 패치가 있는 본체(Luma)에서만 설치된다.

--emu: 같은 실행 파일 NCCH를 workspace/build/group2-cia/<모듈>.cxi로도 남긴다(격리 Azahar 확인용).
결과: workspace/build/group2-cia/<모듈>-kor-v<버전>.cia
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from k3ee.paths import BUILD, EXTRACTED, ensure_boot9  # noqa: E402
from k3ee.plaza_cia import (assemble_ncch, build_exefs, ncch_parts, read_cia, rebuild_romfs_ncch, retitle,  # noqa: E402
                            set_content, source_cia, write_cia)

TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
OUT = BUILD / "group2-cia"
NCCH_FLAGS = 0x188
NO_CRYPTO, USES_SEED = 0x04, 0x20
PUBLISHER = "Nintendo"

APPS = {  # 모듈: (풀어 둔 원본, 타이틀 ID, 버전, 한국어 이름, 배너 함수)
    "nintendo-video": ("jpn/000400000004A900_v3072", 0x000400000004A900, 3072, "닌텐도 비디오", "k3ee.nintendo_video:korean_banner"),
    "itsunoma-tv": ("jpn/0004000000034700_v3072", 0x0004000000034700, 3072, "어느새 TV", "k3ee.itsunoma_tv:korean_banner"),
    "anime-channel": ("eur/0004000000141200_v16", 0x0004000000141200, 16, "닌텐도 애니메이션 채널", None),
}


def korean_smdh(smdh: bytes, title: str) -> bytes:
    """SMDH 한국어 칸(언어 7: 짧은 이름 0x80, 긴 이름 0x100, 만든 곳 0x80바이트 UTF-16)에 이름을 넣는다. 다른 칸·아이콘·설정은 그대로."""
    if smdh[:4] != b"SMDH":
        raise ValueError("SMDH가 아님")
    out = bytearray(smdh)
    at = 8 + 7 * 0x200
    out[at:at + 0x80] = title.encode("utf-16-le").ljust(0x80, b"\0")
    out[at + 0x80:at + 0x180] = title.encode("utf-16-le").ljust(0x100, b"\0")
    out[at + 0x180:at + 0x200] = PUBLISHER.encode("utf-16-le").ljust(0x80, b"\0")
    return bytes(out)


def exefs_files(exefs: bytes) -> list[tuple[str, bytes]]:
    files = []
    for i in range(10):
        name = exefs[i * 0x10:i * 0x10 + 8].rstrip(b"\0").decode("ascii")
        offset, size = struct.unpack_from("<II", exefs, i * 0x10 + 8)
        if name:
            files.append((name, exefs[0x200 + offset:0x200 + offset + size]))
    return files


def _check_plain(path: Path, title_id: int) -> None:
    header = path.read_bytes()[:0x200]
    flags = header[NCCH_FLAGS:NCCH_FLAGS + 8]
    if header[0x100:0x104] != b"NCCH" or not flags[7] & NO_CRYPTO or flags[7] & USES_SEED:
        raise ValueError(f"암호화하지 않은 NCCH가 아니다: {path.name} {flags.hex()}")
    if struct.unpack_from("<Q", header, 0x118)[0] != title_id:
        raise ValueError(f"프로그램 ID가 다르다: {path.name}")


def build(module: str, emu: bool = False, out: Path = OUT, manual: bytes | None = None) -> dict:
    import importlib

    from k3ee.group2_manual import build_default

    source, title_id, version, name, banner_fn = APPS[module]
    base = EXTRACTED / source
    ensure_boot9()
    manual_report = {"pictures": None}
    if manual is None:
        manual, manual_report = build_default(module)
    info = json.loads((base / "info.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        certs, ticket, tmd, apps = read_cia(source_cia(base), work / "source")
        if sorted(apps) != [0, 1]:
            raise ValueError(f"콘텐츠가 0·1이 아니다: {sorted(apps)}")
        for path in apps.values():
            _check_plain(path, title_id)

        parts = ncch_parts(TOOL, apps[0], work / "program")
        files = exefs_files(parts["exefs"].read_bytes())
        recorded = info["contents"]["0"]["files"]
        for key, data in files:
            ref = {"banner": "exefs/banner.bin", "icon": "exefs/icon.bin"}.get(key)
            if ref and hashlib.sha256(data).hexdigest() != recorded[ref]:
                raise ValueError(f"풀어 둔 본편과 ExeFS {key}가 다르다")
        banner = None
        if banner_fn:
            mod, fn = banner_fn.split(":")
            banner = getattr(importlib.import_module(mod), fn)
        new = []
        for key, data in files:
            if key == "icon":
                data = korean_smdh(data, name)
            elif key == "banner" and banner:
                data = banner(data)
            new.append((key, data))
        parts["exefs"].write_bytes(build_exefs(new))
        program = work / "program.cxi"
        assemble_ncch(TOOL, "cxi", program, parts)

        manual_ncch = apps[1]
        rebuild_romfs_ncch(TOOL, manual_ncch, base / "content1" / "romfs", {"Manual.bcma": manual}, work / "manual")
        for path in (program, manual_ncch):
            _check_plain(path, title_id)

        retitle(tmd, ticket, title_id, version)
        set_content(tmd, 0, program)
        set_content(tmd, 1, manual_ncch)
        destination = out / f"{module}-kor-v{version}.cia"
        staged = work / destination.name
        report = write_cia(staged, certs, bytes(ticket), bytes(tmd), {0: program, 1: manual_ncch})
        if emu:
            shutil.copyfile(program, out / f"{module}.cxi")
        staged.replace(destination)
    report.update(path=str(destination), sha256=hashlib.sha256(destination.read_bytes()).hexdigest(), korean_name=name,
                  banner=bool(banner_fn), manual_sha256=hashlib.sha256(manual).hexdigest(), manual_pictures=manual_report["pictures"])
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("module", choices=sorted(APPS))
    parser.add_argument("--emu", action="store_true", help="격리 Azahar용 CXI도 남긴다")
    args = parser.parse_args()
    print(json.dumps(build(args.module, args.emu), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
