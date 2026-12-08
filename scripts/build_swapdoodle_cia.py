r"""일러스트 교환 일기(일본판 v4176) 실기 시험용 CIA를 만든다(개발·시험 전용 — 닌텐도 파일이 들어 있어 배포물이 아니다).

    .venv\Scripts\python.exe scripts\build_swapdoodle_cia.py          본편
    .venv\Scripts\python.exe scripts\build_swapdoodle_cia.py --dlc    추가 콘텐츠(레슨 세트·상품 팩) 한국어판

왜 필요한가: 소유자가 가진 일본판 CIA는 e숍 시드 암호화 타이틀이다. 한국 본체에는 이 타이틀의 시드가 없어(구입 기록이 없음)
그대로 설치하면 실행하지 못한다. 그래서 workspace/private/seeddb.bin의 시드로 풀어 암호화하지 않은 NCCH로 다시 묶는다
(SD에 설치하는 타이틀이라 TESTING 점검표의 NoCrypto 문제는 해당하지 않는다 — 그 문제는 NAND 타이틀에서만 났다).
같이 HOME 메뉴 이름(SMDH 한국어 칸, 원본은 비어 있음)을 ｢일러스트 교환 일기｣로 채운다. 그 밖의 실행 파일·RomFS·설명서는 원본 그대로이고,
한국어 문구·안내 편지·상점 자료는 LayeredFS(scripts\deploy_sd.py D:\ swapdoodle)로 올린다 — 배포 방식 그대로 시험하기 위해서다.

입력: 소유자 CIA(workspace/dumps/jpn/, 해시는 풀어 둔 info.json으로 확인), 시드(workspace/private/seeddb.bin).
출력: workspace/build/swapdoodle/cia/swapdoodle-jpn-kor-v4176.cia. 서명이 맞지 않아 서명 패치가 있는 본체(Luma)에서만 설치된다.

--dlc: 추가 콘텐츠(0004008C001A2C00 v48)는 LayeredFS로 바꿀 수 없어(앱이 DLC 아카이브를 따로 연다) 한국어 자료를 넣어
다시 묶는다. 바뀌는 콘텐츠(k3ee.swapdoodle.dlc_files: 레슨 세트·상품 팩의 문구 `ko` 칸과 색 이름, 콘텐츠 0의 한국어
추가 콘텐츠 이름표)만 RomFS를 다시 만들고 나머지는 원본을 푼 그대로 담는다. 티켓·TMD는 원본 것에서 암호화 표시만 뺀다.
출력: workspace/build/swapdoodle/cia/swapdoodle-dlc-jpn-kor-v48.cia.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from k3ee.paths import BUILD, EXTRACTED, ensure_boot9  # noqa: E402
from k3ee.plaza_cia import (assemble_ncch, build_exefs, keep_contents, ncch_parts, read_cia, rebuild_romfs_ncch,  # noqa: E402
                            retitle, set_content, source_cia, tmd_chunks, write_cia)
from k3ee.titles import find, lookup  # noqa: E402

NAME = "Swapdoodle (イラスト交換日記)"           # configs/titles.json의 이름(일본판)
_APP = lookup(NAME, "jpn", "eshop-app")
_DLC = lookup(NAME, "jpn", "dlc")
TITLE_ID = int(_APP, 16)
VERSION = find(_APP)["input_version"]
BASE = EXTRACTED / "jpn" / f"{_APP}_v{VERSION}"
TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
OUT = BUILD / "swapdoodle"
KOREAN_NAME = "일러스트 교환 일기"
PUBLISHER = "Nintendo"
NCCH_FLAGS = 0x188                      # NCCH 머리의 플래그 8바이트
NO_CRYPTO, USES_SEED = 0x04, 0x20       # flags[7]
BANNER_STYLE = "wave"
DLC_ID = int(_DLC, 16)
DLC_VERSION = find(_DLC)["input_version"]
DLC_BASE = EXTRACTED / "jpn" / f"{_DLC}_v{DLC_VERSION}"


def korean_smdh(smdh: bytes, title: str = KOREAN_NAME) -> bytes:
    """SMDH의 한국어 칸(언어 7)에 이름을 넣는다(비어 있으면 한국 본체 HOME 메뉴에서 이름이 빈칸)."""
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


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def korean_banner(banner: bytes, style: str = BANNER_STYLE) -> bytes:
    """배너(CBMD)에 한국 칸(0x44)을 더한다(k3ee/swapdoodle_banner.py)."""
    from k3ee.swapdoodle_banner import add_korean_model, korean_logo, logo_texture

    return add_korean_model(banner, korean_logo(logo_texture(banner), style))


def build(out: Path = OUT, banner_style: str = BANNER_STYLE) -> dict:
    ensure_boot9()
    info = json.loads((BASE / "info.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        certs, ticket, tmd, apps = read_cia(source_cia(BASE), work / "source")
        if sorted(apps) != [0, 1]:
            raise ValueError(f"콘텐츠가 0·1이 아니다: {sorted(apps)}")

        # 콘텐츠 0: 아이콘(SMDH)만 바꾸고 나머지는 원본 그대로, 암호화하지 않고 다시 묶는다
        parts = ncch_parts(TOOL, apps[0], work / "program")
        files = exefs_files(parts["exefs"].read_bytes())
        names = [name for name, _ in files]
        recorded = info["contents"]["0"]["files"]          # .code는 압축된 채라 풀어 둔 code.bin과 견주지 않는다
        for name, data in files:
            key = {"banner": "exefs/banner.bin", "icon": "exefs/icon.bin"}.get(name)
            if key and hashlib.sha256(data).hexdigest() != recorded[key]:
                raise ValueError(f"풀어 둔 본편과 ExeFS {name}이 다르다")
        files = [(name, korean_smdh(data) if name == "icon" else korean_banner(data, banner_style) if name == "banner" else data)
                 for name, data in files]
        parts["exefs"].write_bytes(build_exefs(files))
        program = work / "program.cxi"
        assemble_ncch(TOOL, "cxi", program, parts)

        # 콘텐츠 1(전자 설명서): 풀린 원본 그대로
        manual = apps[1]

        for path in (program, manual):
            header = path.read_bytes()[:0x200]
            flags = header[NCCH_FLAGS:NCCH_FLAGS + 8]
            if header[0x100:0x104] != b"NCCH" or not flags[7] & NO_CRYPTO or flags[7] & USES_SEED:
                raise ValueError(f"암호화하지 않은 NCCH가 아니다: {path.name} {flags.hex()}")
            if struct.unpack_from("<Q", header, 0x118)[0] != TITLE_ID:
                raise ValueError(f"프로그램 ID가 다르다: {path.name}")

        retitle(tmd, ticket, TITLE_ID, VERSION)          # 콘텐츠의 암호화 표시를 뺀다(ID·버전은 그대로)
        set_content(tmd, 0, program)
        set_content(tmd, 1, manual)
        destination = out / "cia" / f"swapdoodle-jpn-kor-v{VERSION}.cia"
        staged = work / destination.name
        report = write_cia(staged, certs, bytes(ticket), bytes(tmd), {0: program, 1: manual})
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(destination)
    report.update(path=str(destination), exefs=names, korean_name=KOREAN_NAME)
    return report


def _check_plain(path: Path, title_id: int):
    header = path.read_bytes()[:0x200]
    flags = header[NCCH_FLAGS:NCCH_FLAGS + 8]
    if header[0x100:0x104] != b"NCCH" or not flags[7] & NO_CRYPTO or flags[7] & USES_SEED:
        raise ValueError(f"암호화하지 않은 NCCH가 아니다: {path.name} {flags.hex()}")
    if struct.unpack_from("<Q", header, 0x118)[0] != title_id:
        raise ValueError(f"프로그램 ID가 다르다: {path.name}")


def build_dlc(out: Path = OUT, skip_dummy: bool = True) -> dict:
    from k3ee.swapdoodle import dlc_files

    ensure_boot9()
    warnings: list[str] = []
    files = dlc_files(DLC_BASE, warnings.append)
    if warnings:
        raise ValueError("DLC 한국어 자료에 빠진 것이 있다:\n" + "\n".join(warnings))
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        certs, ticket, tmd, apps = read_cia(source_cia(DLC_BASE), work / "source")
        if sorted(apps) != sorted(c["index"] for c in tmd_chunks(tmd)):
            raise ValueError("CIA 콘텐츠가 TMD와 다르다")
        for index, replacements in sorted(files.items()):
            romfs = DLC_BASE / ("romfs" if index == 0 else f"content{index}/romfs")
            rebuild_romfs_ncch(TOOL, apps[index], romfs, replacements, work / f"rebuild{index}")
        # 데이터 관리의 DLC 목록은 본편과 별도로 콘텐츠 0의 SMDH를 읽는다.
        metadata = ncch_parts(TOOL, apps[0], work / "metadata")
        exefs = dict(exefs_files(metadata["exefs"].read_bytes()))
        exefs["icon"] = korean_smdh(exefs["icon"])
        metadata["exefs"].write_bytes(build_exefs(list(exefs.items())))
        renamed = work / "named.cfa"
        assemble_ncch(TOOL, "cfa", renamed, metadata)
        apps[0] = renamed
        if skip_dummy:
            # 빈 자리(DMY0000만 든 콘텐츠 1–7·27–71, 52개)는 담지 않는다. DLC 콘텐츠는 선택 설치(TMD 종류 0x4000)라 일부만 설치할 수 있다.
            # 실기 FBI 설치가 이 작은 콘텐츠들을 연달아 만드는 구간(3.5MiB 언저리)에서 멈췄다(2026-11-29).
            dummy = {i for i in apps if i and sorted(p.name for p in (DLC_BASE / f"content{i}/romfs").iterdir()) == ["DMY0000"]}
            keep = set(apps) - dummy
            tmd = keep_contents(tmd, keep)
            apps = {i: apps[i] for i in sorted(keep)}
        for path in apps.values():
            _check_plain(path, DLC_ID)
        retitle(tmd, ticket, DLC_ID, DLC_VERSION)          # 콘텐츠의 암호화 표시를 뺀다(ID·버전은 그대로)
        for index, path in apps.items():
            set_content(tmd, index, path)
        destination = out / "cia" / f"swapdoodle-dlc-jpn-kor-v{DLC_VERSION}.cia"
        staged = work / destination.name
        report = write_cia(staged, certs, bytes(ticket), bytes(tmd), apps)
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(destination)
    report.update(path=str(destination), changed_contents=len(files), skip_dummy=skip_dummy,
                  changed_files=sum(len(v) for v in files.values()))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dlc", action="store_true", help="추가 콘텐츠(레슨 세트·상품 팩) 한국어판 CIA를 만든다")
    parser.add_argument("--banner", choices=("wave", "flat"), default=BANNER_STYLE, help="배너 한국어 로고: 첫 줄 물결(wave) 또는 반듯하게(flat)")
    parser.add_argument("--with-dummy", action="store_true", help="--dlc에서 빈 자리 콘텐츠 52개도 담는다(원본과 같은 94개)")
    args = parser.parse_args()
    print(json.dumps(build_dlc(skip_dummy=not args.with_dummy) if args.dlc else build(banner_style=args.banner), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
