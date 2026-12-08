r"""Flipnote Studio 3D(미국판 본편 v2128) 실기 시험용 본편 CIA를 만든다(개발·시험 전용 — 닌텐도 파일이 들어 있어 배포물이 아니다).

    .venv\Scripts\python.exe scripts\build_flipnote_base_cia.py [--sd D:\]

왜 필요한가(docs/SHOP.md ｢HOME 메뉴는 본편의 아이콘·배너만 읽는다｣, docs/FLIPNOTE.md 10절):
한국판 HOME 메뉴는 아이콘(SMDH)과 배너를 **본편 타이틀에서만** 읽는다. 업데이트 CIA에 넣은 한국어 이름은 쓰이지 않아 HOME에서 이름이 빈칸이고,
배너의 로고도 영문 그대로다. 이 스크립트는 소유자 SD의 설치본(읽기만)에서 본편을 꺼내 ExeFS의 두 파일만 바꿔 다시 묶는다.
- icon: 한국어 칸(언어 7)에 ｢플립노트 스튜디오 3D｣. 약관 판(1.1)·표시(약관 동의 요구 없음)는 그대로다.
- banner: 한국 칸(0x44)에 한글 로고 그림 묶음(k3ee/flipnote_title.korean_banner). 공통 모델·일본어 칸·소리는 그대로다.
실행 파일(압축된 그대로)·확장 헤더·RomFS·설명서는 원본과 같다(다시 읽어 대조). 코드 패치와 한국어 자료는 전과 같이 LayeredFS나 업데이트 CIA가 싣는다.

버전은 2128 → 2129로 올린다: HOME 메뉴의 아이콘 캐시는 (타이틀 ID, 타이틀 버전, 매체)가 같으면 예전 SMDH를 그대로 쓴다(배지 뽑기 센터에서 확인).
확장 헤더의 remaster 버전(2)은 그대로라 순정 NS가 업데이트 v3073(remaster 3)을 쓰는 조건은 달라지지 않는다.

입력: 소유자 SD의 설치본(--sd, movable.sed로 읽기만. TMD도 거기 것을 쓴다), 티켓·인증서 틀(build_flipnote_cia.cia_frame — 구조만 쓴다).
출력: workspace/build/flipnote/cia/flipnote-usa-kor-base-v2129.cia, workspace/build/flipnote/flipnote-usa-kor-base.cxi(격리 Azahar용).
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

from k3ee.flipnote_title import korean_banner  # noqa: E402
from k3ee.paths import ensure_boot9  # noqa: E402
from k3ee.plaza_cia import assemble_ncch, build_exefs, ncch_parts, retitle, set_content, write_cia  # noqa: E402

SOURCE_VERSION, VERSION = 2128, 2129
NCCH_FLAGS = 0x188
NO_CRYPTO, USES_SEED = 0x04, 0x20


def _update_script():
    spec = importlib.util.spec_from_file_location("build_flipnote_cia", ROOT / "scripts" / "build_flipnote_cia.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sd_tmd(update, sd: Path) -> bytes:
    """소유자 SD 설치본의 TMD(읽기만)."""
    ensure_boot9()
    from pyctr.type.sd import SDFilesystem

    sdfs = SDFilesystem(sd / "Nintendo 3DS", sd_key_file=str(update.MOVABLE))
    path = f"/title/{update.BASE_ID >> 32:08x}/{update.BASE_ID & 0xFFFFFFFF:08x}/content"
    for id1 in sdfs.id1s:
        try:
            names = [n for n in sdfs.listdir(path, id1=id1) if n.endswith(".tmd")]
        except OSError:
            continue
        if names:
            with sdfs.open(f"{path}/{names[0]}", "rb", id1=id1) as stream:
                return stream.read()
    raise FileNotFoundError("SD에 설치된 본편의 TMD를 찾지 못했다")


def build(sd: Path) -> dict:
    update = _update_script()
    base, out = update.BASE, update.OUT
    info = json.loads((base / "info.json").read_text(encoding="utf-8"))
    recorded = info["contents"]["0"]["files"]
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        apps = update.decrypt_sd_contents(sd, work)
        if sorted(apps) != [0, 1]:
            raise ValueError(f"본편 콘텐츠가 0·1이 아니다: {sorted(apps)}")
        parts = ncch_parts(update.TOOL, apps[0], work / "program")
        if hashlib.sha256(parts["exh"].read_bytes()).hexdigest() != recorded["exheader.bin"]:
            raise ValueError("SD의 확장 헤더가 풀어 둔 본편과 다르다")
        files = update.exefs_files(parts["exefs"].read_bytes())
        for name, key in (("banner", "exefs/banner.bin"), ("icon", "exefs/icon.bin")):
            if hashlib.sha256(files[name]).hexdigest() != recorded[key]:
                raise ValueError(f"SD의 ExeFS {name}이 풀어 둔 본편과 다르다")
        untouched = {name: hashlib.sha256(data).hexdigest() for name, data in files.items() if name not in ("banner", "icon")}
        files["icon"] = update.korean_smdh(files["icon"])
        files["banner"] = korean_banner(files["banner"])
        parts["exefs"].write_bytes(build_exefs(list(files.items())))
        program = work / "program.cxi"
        assemble_ncch(update.TOOL, "cxi", program, parts)
        manual = apps[1]
        for path in (program, manual):
            header = path.read_bytes()[:0x200]
            flags = header[NCCH_FLAGS:NCCH_FLAGS + 8]
            if header[0x100:0x104] != b"NCCH" or not flags[7] & NO_CRYPTO or flags[7] & USES_SEED:
                raise ValueError(f"암호화하지 않은 NCCH가 아니다: {path.name} {flags.hex()}")
            if struct.unpack_from("<Q", header, 0x118)[0] != update.BASE_ID:
                raise ValueError(f"프로그램 ID가 다르다: {path.name}")
        # 다시 풀어 대조: 실행 파일·RomFS·확장 헤더는 원본 그대로
        check = ncch_parts(update.TOOL, program, work / "check")
        again = update.exefs_files(check["exefs"].read_bytes())
        if {n: hashlib.sha256(d).hexdigest() for n, d in again.items() if n not in ("banner", "icon")} != untouched:
            raise ValueError("ExeFS의 다른 파일이 바뀌었다")
        if check["exh"].read_bytes() != parts["exh"].read_bytes() or check["romfs"].read_bytes() != parts["romfs"].read_bytes():
            raise ValueError("확장 헤더나 RomFS가 바뀌었다")

        certs, ticket, _frame_tmd = update.cia_frame(work)
        tmd = bytearray(sd_tmd(update, sd))
        retitle(tmd, ticket, update.BASE_ID, VERSION)
        set_content(tmd, 0, program)
        set_content(tmd, 1, manual)
        destination = out / "cia" / f"flipnote-usa-kor-base-v{VERSION}.cia"
        staged = work / destination.name
        report = write_cia(staged, certs, bytes(ticket), bytes(tmd), {0: program, 1: manual})
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(destination)
        cxi = out / "flipnote-usa-kor-base.cxi"
        shutil.copyfile(program, cxi)
        icon = files["icon"]
    report.update(path=str(destination), cxi=str(cxi), version=VERSION, banner_bytes=len(files["banner"]),
                  korean_name=icon[8 + 7 * 0x200:8 + 7 * 0x200 + 0x80].decode("utf-16-le").rstrip("\0"),
                  sha256=hashlib.sha256(destination.read_bytes()).hexdigest())
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sd", type=Path, default=Path("D:/"), help="소유자 SD 카드 루트(읽기만)")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    print(json.dumps(build(args.sd), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
