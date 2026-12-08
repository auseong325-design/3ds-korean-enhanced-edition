r"""배지 뽑기 센터(미국판 본편 v4096) 실기 시험용 본편 CIA를 만든다(개발·시험 전용 — 닌텐도 파일이 들어 있어 배포물이 아니다).

    .venv\Scripts\python.exe scripts\build_badge_base_cia.py

왜 필요한가(2026-11-30 실기 T13 10차, docs/SHOP.md ｢HOME 메뉴는 본편의 아이콘·배너만 읽는다｣):
한국판 HOME 메뉴(v15361)는 아이콘(SMDH)과 배너를 **본편 타이틀에서만** 읽는다. 업데이트 CIA의 ExeFS에 넣은 한국어 이름·배너 한국 칸은
쓰이지 않아, 한국어 업데이트 v5152를 설치해도 HOME에서 이름이 빈칸이고 배너에 간판이 없었다. 실행할 때마다 이용 약관 창이 뜨는 것도
HOME 메뉴가 본편 SMDH의 약관 판(1.3)을 본체가 동의한 판과 견주기 때문이다(한국 본체의 약관은 그 판까지 올라가지 않는다).

이 스크립트는 소유자 본편 CIA의 ExeFS에서 두 파일만 바꿔 다시 묶는다.
- icon: 한국어 칸(언어 7)에 ｢배지 뽑기 센터｣, 약관 판 1.3 → 1.0(한국 지역 순정 타이틀과 같은 값. 약관 동의 요구 표시는 그대로 둔다)
- banner: 한국 칸(0x44)에 한국어 간판(k3ee/badge_banner.py — v5152 업데이트에 실었던 것과 같은 바이트)
실행 파일·RomFS·확장 헤더·설명서는 원본 그대로다(다시 읽어 대조). 한국어 자료와 코드 패치는 전과 같이 업데이트 CIA가 싣는다.

버전은 4096 → 4097로 올린다: HOME 메뉴의 아이콘 캐시는 (타이틀 ID, 타이틀 버전, 매체)가 같으면 예전 SMDH를 그대로 쓴다
(HOME 0x247858의 캐시 조회, 버전은 본편의 것 — 0x220558). 버전이 같으면 다시 설치해도 빈 이름·약관 판 1.3이 남는다.

입력: 소유자 CIA(workspace/dumps/usa/ 또는 K3EE_CIA_DIR, 해시는 풀어 둔 info.json으로 확인).
출력: workspace/build/badge-arcade/cia/badge-arcade-usa-kor-base-v4097.cia, workspace/build/badge-arcade/badge-usa-kor-base.cxi(격리 Azahar용).
서명이 맞지 않아 서명 패치가 있는 본체(Luma)에서만 설치된다.
"""
from __future__ import annotations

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

from k3ee.badge_banner import korean_banner  # noqa: E402
from k3ee.paths import BUILD, EXTRACTED, ensure_boot9  # noqa: E402
from k3ee.plaza_cia import (assemble_ncch, build_exefs, ncch_parts, read_cia, retitle, set_content,  # noqa: E402
                            source_cia, write_cia)

TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
OUT = BUILD / "badge-arcade"
SOURCE_VERSION, VERSION = 4096, 4097
EULA_VERSION = (1, 0)                 # (주, 부). 미국판은 1.3
SMDH_EULA_MINOR, SMDH_EULA_MAJOR = 0x202C, 0x202D
NCCH_FLAGS = 0x188
NO_CRYPTO, USES_SEED = 0x04, 0x20


def _update_script():
    spec = importlib.util.spec_from_file_location("build_badge_arcade_cia", ROOT / "scripts" / "build_badge_arcade_cia.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def exefs_files(exefs: bytes) -> list[tuple[str, bytes]]:
    files = []
    for i in range(10):
        name = exefs[i * 0x10:i * 0x10 + 8].rstrip(b"\0").decode("ascii")
        offset, size = struct.unpack_from("<II", exefs, i * 0x10 + 8)
        if name:
            files.append((name, exefs[0x200 + offset:0x200 + offset + size]))
    return files


def korean_icon(smdh: bytes, korean_smdh) -> bytes:
    """한국어 이름을 넣고 약관 판을 EULA_VERSION으로 낮춘 SMDH. 다른 바이트는 그대로다."""
    out = bytearray(korean_smdh(smdh))
    if (out[SMDH_EULA_MAJOR], out[SMDH_EULA_MINOR]) < EULA_VERSION:
        raise ValueError("원본의 약관 판이 이미 더 낮다")
    out[SMDH_EULA_MAJOR], out[SMDH_EULA_MINOR] = EULA_VERSION
    return bytes(out)


def build(out: Path = OUT) -> dict:
    update = _update_script()
    base, title_id = update.BASE, int(update.BASE_META["id"], 16)
    ensure_boot9()
    info = json.loads((base / "info.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        certs, ticket, tmd, apps = read_cia(source_cia(base), work / "source")
        if sorted(apps) != [0, 1]:
            raise ValueError(f"콘텐츠가 0·1이 아니다: {sorted(apps)}")
        parts = ncch_parts(TOOL, apps[0], work / "program")
        files = exefs_files(parts["exefs"].read_bytes())
        recorded = info["contents"]["0"]["files"]
        for name, data in files:
            key = {"banner": "exefs/banner.bin", "icon": "exefs/icon.bin"}.get(name)
            if key and hashlib.sha256(data).hexdigest() != recorded[key]:
                raise ValueError(f"풀어 둔 본편과 ExeFS {name}이 다르다")
        title_model = (update.UPDATE / "romfs" / "region_USA" / "model" / "TitleSt.bch.szs").read_bytes()
        new = {"icon": lambda d: korean_icon(d, update.korean_smdh), "banner": lambda d: korean_banner(d, title_model)}
        if not set(new) <= {name for name, _ in files}:
            raise ValueError("본편 ExeFS에 icon·banner가 없다")
        files = [(name, new[name](data) if name in new else data) for name, data in files]
        parts["exefs"].write_bytes(build_exefs(files))
        program = work / "program.cxi"
        assemble_ncch(TOOL, "cxi", program, parts)
        manual = apps[1]
        for path in (program, manual):
            header = path.read_bytes()[:0x200]
            flags = header[NCCH_FLAGS:NCCH_FLAGS + 8]
            if header[0x100:0x104] != b"NCCH" or not flags[7] & NO_CRYPTO or flags[7] & USES_SEED:
                raise ValueError(f"암호화하지 않은 NCCH가 아니다: {path.name} {flags.hex()}")
            if struct.unpack_from("<Q", header, 0x118)[0] != title_id:
                raise ValueError(f"프로그램 ID가 다르다: {path.name}")
        retitle(tmd, ticket, title_id, VERSION)
        set_content(tmd, 0, program)
        set_content(tmd, 1, manual)
        destination = out / "cia" / f"badge-arcade-usa-kor-base-v{VERSION}.cia"
        staged = work / destination.name
        report = write_cia(staged, certs, bytes(ticket), bytes(tmd), {0: program, 1: manual})
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(destination)
        cxi = out / "badge-usa-kor-base.cxi"
        shutil.copyfile(program, cxi)
        icon = dict(files)["icon"]
    report.update(path=str(destination), cxi=str(cxi), version=VERSION, eula=f"{icon[SMDH_EULA_MAJOR]}.{icon[SMDH_EULA_MINOR]}",
                  korean_name=icon[8 + 7 * 0x200:8 + 7 * 0x200 + 0x80].decode("utf-16-le").rstrip("\0"),
                  sha256=hashlib.sha256(destination.read_bytes()).hexdigest())
    return report


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        _stream.reconfigure(errors="replace")
    print(json.dumps(build(), ensure_ascii=False, indent=2))
