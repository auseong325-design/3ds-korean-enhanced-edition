r"""Flipnote Studio 3D(미국판) 한국어 업데이트 CIA를 만든다(실기 설치용, 개발·시험 전용 — 닌텐도 파일이 들어 있어 배포물이 아니다).

    .venv\Scripts\python.exe scripts\build_flipnote_cia.py [--sd D:\]

왜 업데이트인가: 전자 설명서는 타이틀의 콘텐츠 1이라 Luma LayeredFS로 바꿀 수 없다. 이 앱에는 공식 업데이트가 없어(e숍 앱 업데이트는
CDN에서 503) 본편을 바탕으로 업데이트 타이틀 0004000E000C6600을 새로 만든다. 배지 뽑기 센터 때 실기 확인한 방식대로
코드 패치(modules/flipnote/patch/code.s)와 한국어 문구를 업데이트 NCCH 안에 직접 넣고(LayeredFS 없이도 한국어),
콘텐츠 1에 한국어 설명서(k3ee/flipnote_manual.py)를 넣는다. HOME 메뉴 이름(SMDH 한국어 칸)도 채운다.

입력: 소유자 SD의 설치본(--sd, movable.sed로 읽기만), 틀로 쓸 공식 업데이트 CIA(광장 일본판 v14464 — TMD·티켓 구조만 쓴다).
출력: workspace/build/flipnote/cia/flipnote-update-kor-v<버전>.cia. 서명이 맞지 않아 서명 패치가 있는 본체에서만 설치된다.
"""
from __future__ import annotations

import argparse
import json
import shutil
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from k3ee.build import build_module  # noqa: E402
from k3ee.ips import apply_ips  # noqa: E402
from k3ee.paths import BUILD, EXTRACTED, ensure_boot9  # noqa: E402
from k3ee.plaza_cia import (assemble_ncch, build_exefs, build_romfs, keep_contents, ncch_parts, read_cia,  # noqa: E402
                            retitle, set_content, set_ncch_identity, source_cia, write_cia)

BASE_ID = 0x00040000000C6600
UPDATE_ID = 0x0004000E000C6600
VERSION = 16
BASE = EXTRACTED / "usa" / "00040000000C6600_v2128"
TEMPLATE = EXTRACTED / "jpn" / "0004000E00020800_v14464"       # 콘텐츠 0·1을 가진 공식 업데이트(구조만 쓴다)
MODULE = ROOT / "modules" / "flipnote"
TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
OUT = BUILD / "flipnote"
MOVABLE = ROOT / "workspace" / "private" / "sdprobe" / "movable.sed"
MANUAL_PARTITION = 0x000400000FF3FF00
KOREAN_NAME = "플립노트 스튜디오 3D"


def korean_smdh(smdh: bytes, title: str = KOREAN_NAME) -> bytes:
    """SMDH의 한국어 칸(언어 7)에 이름을 넣는다(비어 있으면 한국 본체 HOME 메뉴에서 이름이 빈칸)."""
    if smdh[:4] != b"SMDH":
        raise ValueError("SMDH가 아님")
    out = bytearray(smdh)
    at = 8 + 7 * 0x200
    publisher = smdh[8 + 0x200 + 0x180:8 + 0x200 + 0x200]
    out[at:at + 0x80] = title.encode("utf-16-le").ljust(0x80, b"\0")
    out[at + 0x80:at + 0x180] = title.encode("utf-16-le").ljust(0x100, b"\0")
    out[at + 0x180:at + 0x200] = publisher
    return bytes(out)


def decrypt_sd_contents(sd: Path, work: Path) -> dict[int, Path]:
    """소유자 SD의 본편 콘텐츠를 복호화한 NCCH 파일로(읽기만)."""
    ensure_boot9()
    from pyctr.type.ncch import NCCHSection
    from pyctr.type.sd import SDFilesystem
    from pyctr.type.sdtitle import SDTitleReader

    sdfs = SDFilesystem(sd / "Nintendo 3DS", sd_key_file=str(MOVABLE))
    path = f"/title/{BASE_ID >> 32:08x}/{BASE_ID & 0xFFFFFFFF:08x}/content"
    # ID1(SD 카드마다 다른 폴더 이름)은 저장소에 적지 않고 SD에서 찾는다: 이 타이틀이 들어 있는 것
    id1 = None
    for candidate in sdfs.id1s:
        try:
            names = sdfs.listdir(path, id1=candidate)
        except OSError:
            continue
        if any(n.endswith(".tmd") for n in names):
            id1 = candidate
            break
    if id1 is None:
        raise FileNotFoundError(f"SD에 설치된 본편({BASE_ID:016X})을 찾지 못했다")
    tmd = next(n for n in sdfs.listdir(path, id1=id1) if n.endswith(".tmd"))
    reader = SDTitleReader(f"{path}/{tmd}", sdfs=sdfs, sd_id1=id1)
    if int(reader.tmd.title_version) != 2128:
        raise ValueError(f"본편 버전이 2128이 아니다: {reader.tmd.title_version}")
    out = {}
    for index, ncch in reader.contents.items():
        out[int(index)] = work / f"{int(index):04x}.app"
        with ncch.open_raw_section(NCCHSection.FullDecrypted) as src, out[int(index)].open("wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 22)
    return out


def exefs_files(exefs: bytes) -> dict[str, bytes]:
    """ExeFS 머리 순서대로 {이름: 내용}."""
    files = {}
    for i in range(10):
        name = exefs[i * 0x10:i * 0x10 + 8].rstrip(b"\0").decode("ascii")
        offset, size = struct.unpack_from("<II", exefs, i * 0x10 + 8)
        if name:
            files[name] = exefs[0x200 + offset:0x200 + offset + size]
    return files


def build(sd: Path, out: Path = OUT) -> dict:
    from k3ee.manual import FontMetrics
    from k3ee.flipnote_manual import build as build_manual
    from k3ee.plaza_manual import korean_font

    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        build_module(MODULE, work / "module")
        titles = work / "module" / "luma" / "titles" / f"{BASE_ID:016X}"
        ips = (titles / "code.ips").read_bytes()
        apps = decrypt_sd_contents(sd, work)
        if sorted(apps) != [0, 1]:
            raise ValueError(f"본편 콘텐츠가 0·1이 아니다: {sorted(apps)}")

        # 콘텐츠 0: 실행 파일(코드 패치·한국어 문구·한국어 이름)
        parts = ncch_parts(TOOL, apps[0], work / "program")
        exheader = bytearray(parts["exh"].read_bytes())
        exheader[0x0D] &= ~0x01                       # .code 압축 표시를 끈다(압축하지 않은 코드를 넣음)
        parts["exh"].write_bytes(exheader)
        files = exefs_files(parts["exefs"].read_bytes())
        if files["icon"] != (BASE / "exefs" / "icon.bin").read_bytes():
            raise ValueError("SD의 아이콘이 풀어 둔 본편과 다르다")
        files[".code"] = apply_ips((BASE / "exefs" / "code.bin").read_bytes(), ips)
        files["icon"] = korean_smdh(files["icon"])
        parts["exefs"].write_bytes(build_exefs(list(files.items())))
        tree = work / "romfs"
        shutil.copytree(BASE / "romfs", tree)
        replaced = []
        for path in sorted(p for p in (titles / "romfs").rglob("*") if p.is_file()):
            rel = path.relative_to(titles / "romfs")
            if not (tree / rel).exists():
                raise FileNotFoundError(f"본편에 없는 파일: {rel}")
            shutil.copyfile(path, tree / rel)
            replaced.append(rel.as_posix())
        build_romfs(TOOL, tree, parts["romfs"])
        program = work / "program.cxi"
        assemble_ncch(TOOL, "cxi", program, parts)
        set_ncch_identity(program, UPDATE_ID)

        # 콘텐츠 1: 한국어 전자 설명서
        manual, manual_report = build_manual(FontMetrics(korean_font()))
        mparts = ncch_parts(TOOL, apps[1], work / "manual")
        mtree = work / "manual-tree"
        mtree.mkdir()
        (mtree / "Manual.bcma").write_bytes(manual)
        build_romfs(TOOL, mtree, mparts["romfs"])
        cfa = work / "manual.cfa"
        assemble_ncch(TOOL, "cfa", cfa, {k: v for k, v in mparts.items() if k in ("header", "romfs")})
        with cfa.open("r+b") as stream:
            header = stream.read(0x200)
            # 이 앱의 설명서 파티션 ID는 옛 방식(00050000_<본편 하위>)이다. 원본 값을 그대로 둔다
            if header[0x100:0x104] != b"NCCH" or struct.unpack_from("<Q", header, 0x108)[0] not in (
                    MANUAL_PARTITION, 0x0005000000000000 | (BASE_ID & 0xFFFFFFFF)):
                raise ValueError("설명서 CFA 머리가 예상과 다르다")
            stream.seek(0x118)
            stream.write(struct.pack("<Q", UPDATE_ID))

        certs, ticket, tmd, _ = read_cia(source_cia(TEMPLATE), work / "template", set())
        tmd = keep_contents(tmd, {0, 1})
        retitle(tmd, ticket, UPDATE_ID, VERSION)
        set_content(tmd, 0, program)
        set_content(tmd, 1, cfa)
        destination = out / "cia" / f"flipnote-update-kor-v{VERSION}.cia"
        staged = work / destination.name
        report = write_cia(staged, certs, bytes(ticket), bytes(tmd), {0: program, 1: cfa})
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(destination)
        (out / "manual").mkdir(exist_ok=True)
        (out / "manual" / "Manual.bcma").write_bytes(manual)
    report.update(path=str(destination), replaced=replaced, code_patch_bytes=len(ips),
                  manual_boxes=manual_report["filled"])
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sd", type=Path, default=Path("D:/"), help="소유자 SD 카드 루트(읽기만)")
    args = parser.parse_args()
    print(json.dumps(build(args.sd), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
