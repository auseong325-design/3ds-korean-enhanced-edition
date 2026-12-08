r"""마리오와 함께 사진(미국판 v0) 실기 시험용 CIA·에뮬레이터용 CXI를 만든다(개발·시험 전용 — 닌텐도 파일이 들어 있어 배포물이 아니다).

    .venv\Scripts\python.exe scripts\build_mario_photo_cia.py

왜 필요한가: 소유자 미국판 CIA는 시드 암호화가 아니라 한국 본체에 그대로 설치·실행된다(지역 잠금은 Luma가 푼다). 다만 SMDH의 한국어 칸(언어 7)이
비어 있어 한국 HOME 메뉴에서 이름이 빈칸이다. 이 스크립트는 그 칸에 ｢마리오와 함께 사진｣을 넣고 암호화하지 않은 NCCH로 다시 묶는다.
실행 파일·RomFS·배너·설명서는 원본 그대로(다시 읽어 대조), 한국어 문구·글꼴은 LayeredFS(scripts\deploy_sd.py D:\ mario-photo)로 올린다.
HOME 메뉴 이름이 빈칸이어도 괜찮다면 이 CIA 없이 소유자 원본 CIA를 그대로 설치해도 된다.

입력: 소유자 CIA(workspace/dumps/usa/, 해시는 풀어 둔 info.json으로 확인).
출력: workspace/build/mario-photo/cia/mario-photo-usa-kor-v0.cia, workspace/build/mario-photo/mario-photo-usa.cxi(격리 Azahar용).
--korean-banner: HOME 배너에 한국 칸을 더한 것을 workspace/build/mario-photo-title/cia/mario-photo-usa-kor-v0-banner.cia·mario-photo-usa-banner.cxi로 따로 만든다.
서명이 맞지 않아 서명 패치가 있는 본체(Luma)에서만 설치된다.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from k3ee.paths import BUILD, EXTRACTED, ensure_boot9  # noqa: E402
from k3ee.plaza_cia import (assemble_ncch, build_exefs, ncch_parts, read_cia, retitle, set_content,  # noqa: E402
                            source_cia, write_cia)
from k3ee.titles import find, lookup  # noqa: E402

_APP = lookup("Photos with Mario", "usa", "eshop-app")          # configs/titles.json의 이름
TITLE_ID = int(_APP, 16)
VERSION = find(_APP)["input_version"]
BASE = EXTRACTED / "usa" / f"{_APP}_v{VERSION}"
TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
OUT = BUILD / "mario-photo"
KOREAN_NAME = "마리오와 함께 사진"
NCCH_FLAGS = 0x188
NO_CRYPTO, USES_SEED = 0x04, 0x20


def _swapdoodle_helpers():
    spec = importlib.util.spec_from_file_location("build_swapdoodle_cia", ROOT / "scripts" / "build_swapdoodle_cia.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.korean_smdh, module.exefs_files


def build(out: Path = OUT, korean_banner: bool = False) -> dict:
    """korean_banner면 HOME 배너에 한국 칸(0x44)을 더한다(k3ee.mario_photo_title, 공통·일본 칸 그대로). 기본은 이전과 같은 바이트."""
    korean_smdh, exefs_files = _swapdoodle_helpers()
    ensure_boot9()
    info = json.loads((BASE / "info.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        certs, ticket, tmd, apps = read_cia(source_cia(BASE), work / "source")
        if sorted(apps) != [0, 1]:
            raise ValueError(f"콘텐츠가 0·1이 아니다: {sorted(apps)}")
        parts = ncch_parts(TOOL, apps[0], work / "program")
        files = exefs_files(parts["exefs"].read_bytes())
        recorded = info["contents"]["0"]["files"]
        for name, data in files:
            key = {"banner": "exefs/banner.bin", "icon": "exefs/icon.bin"}.get(name)
            if key and hashlib.sha256(data).hexdigest() != recorded[key]:
                raise ValueError(f"풀어 둔 본편과 ExeFS {name}이 다르다")
        files = [(name, korean_smdh(data, KOREAN_NAME) if name == "icon" else data) for name, data in files]
        if korean_banner:
            from k3ee.mario_photo_title import add_korean_banner
            files = [(name, add_korean_banner(data) if name == "banner" else data) for name, data in files]
        parts["exefs"].write_bytes(build_exefs(files))
        program = work / "program.cxi"
        assemble_ncch(TOOL, "cxi", program, parts)
        manual = apps[1]
        for path in (program, manual):
            header = path.read_bytes()[:0x200]
            flags = header[NCCH_FLAGS:NCCH_FLAGS + 8]
            if header[0x100:0x104] != b"NCCH" or not flags[7] & NO_CRYPTO or flags[7] & USES_SEED:
                raise ValueError(f"암호화하지 않은 NCCH가 아니다: {path.name} {flags.hex()}")
            if struct.unpack_from("<Q", header, 0x118)[0] != TITLE_ID:
                raise ValueError(f"프로그램 ID가 다르다: {path.name}")
        retitle(tmd, ticket, TITLE_ID, VERSION)
        set_content(tmd, 0, program)
        set_content(tmd, 1, manual)
        suffix = "-banner" if korean_banner else ""
        destination = out / "cia" / f"mario-photo-usa-kor-v{VERSION}{suffix}.cia"
        staged = work / destination.name
        report = write_cia(staged, certs, bytes(ticket), bytes(tmd), {0: program, 1: manual})
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(destination)
        cxi = out / f"mario-photo-usa{suffix}.cxi"
        shutil.copyfile(program, cxi)
    report.update(path=str(destination), cxi=str(cxi), korean_name=KOREAN_NAME, korean_banner=korean_banner)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--korean-banner", action="store_true",
                        help="HOME 배너에 한국 칸을 더한 CIA·CXI를 workspace/build/mario-photo-title/에 따로 만든다(기존 시험용 CIA는 그대로)")
    args = parser.parse_args()
    out = BUILD / "mario-photo-title" if args.korean_banner else OUT
    print(json.dumps(build(out, korean_banner=args.korean_banner), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
