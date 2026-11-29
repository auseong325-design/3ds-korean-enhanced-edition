"""HOME 메뉴 설명서(New 3DS의 ｢HOME 메뉴 설명서｣ 앱 000400102002D700)의 한국어 완전판(Manual.bcma).

정발 한국판(v32)은 21쪽으로, 일본판(v65, 24쪽)에 있는 ｢테마를 변경하기｣·｢테마숍｣·｢마이 HOME 메뉴｣ 쪽이 없고
HOME 메뉴 화면·소프트웨어 시작·HOME 메뉴 설정 쪽에서도 Miiverse·테마·배지·마이 HOME 메뉴 항목이 빠져 있다.
일본판의 쪽 구성을 틀로 삼고, 내용이 같은 쪽은 정발 한국판 쪽을 그대로(쪽 번호만 새 번호로) 쓰며,
달라진 쪽은 일본판 틀에 한국어를 넣는다. 본문은 modules/home-manual/manual/pages.json, 새 그림은 pictures.json.
"""

from __future__ import annotations

import json
from pathlib import Path

from .bcma import read_bcma
from .manual import FontMetrics, build_korean_manual
from .manual_pics import build_pictures
from .paths import ROOT
from .plaza_manual import MANUAL_PARTITION, _extracted, korean_font
from .shotedit import TextPainter
from .titles import lookup

MODULE = ROOT / "modules" / "home-manual" / "manual"
NAME = "HOME Menu manual (New 3DS)"
BASE_TITLE = int(lookup(NAME, "kor", "app"), 16)
UPDATE_TITLE = int(lookup(NAME, "kor", "update"), 16)
SOURCES = {
    "donor": (lookup(NAME, "jpn", "app"), 65, "content1/romfs/Manual.bcma"),        # 일본판 HOME 메뉴 설명서(24쪽)
    "korean_base": (lookup(NAME, "kor", "app"), 32, "content1/romfs/Manual.bcma"),  # 정발 한국판(21쪽)
}


def _textures(blob: bytes) -> dict[str, bytes]:
    arcs = read_bcma(blob)
    name = next(n for n in arcs if n.endswith("_texture.arc"))
    return {path.split("/")[-1]: content for path, content in arcs[name].items()}


UPDATE_VERSION = 1024          # 1.0.0. 업데이트 타이틀 버전(본편 v32와 따로 센다)
JUMP_ID = 0x1C8                # 확장 헤더의 점프 ID: 닌텐도 업데이트는 업데이트 타이틀 ID로 바꿔 둔다(광장 v9216과 같다)


def build_update_cia(manual: bytes, out: Path, work: Path) -> dict:
    """정발 본편(v32, 닌텐도 CDN 원본)으로 업데이트 타이틀 0004000E2002D700의 CIA를 만든다.

    콘텐츠 0(실행 파일)은 본편과 같은 실행 헤더·ExeFS(코드)를 쓰고 NCCH ID와 확장 헤더의 점프 ID만 업데이트 ID로 바꾼다.
    콘텐츠 1(설명서 CFA)은 본편의 것에서 RomFS의 Manual.bcma를 바꾸고 프로그램 ID만 업데이트 ID로 바꾼다
    (파티션 ID는 설명서 공통값 000400000FF3FF00 그대로). TMD·티켓은 본편 것을 업데이트 ID·UPDATE_VERSION으로 고친다.
    """
    import hashlib
    import shutil
    import struct

    from .cia import build_cia
    from .paths import DUMPS
    from .plaza_cia import (assemble_ncch, build_romfs, ncch_parts, read_cia, retitle, set_content, set_ncch_identity,
                            write_cia)

    tool = ROOT / "tools/3dstool/3dstool.exe"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    base_cia = work / "base.cia"
    build_cia(DUMPS / "nus" / f"{BASE_TITLE:016X}_v{SOURCES['korean_base'][1]}", base_cia)
    certs, ticket, tmd, apps = read_cia(base_cia, work / "apps")
    if sorted(apps) != [0, 1]:
        raise ValueError(f"본편 콘텐츠가 0·1이 아니다: {sorted(apps)}")

    parts = ncch_parts(tool, apps[0], work / "program")
    exheader = bytearray(parts["exh"].read_bytes())
    if struct.unpack_from("<Q", exheader, JUMP_ID)[0] != BASE_TITLE:
        raise ValueError("확장 헤더의 점프 ID가 본편 ID가 아니다")
    struct.pack_into("<Q", exheader, JUMP_ID, UPDATE_TITLE)
    parts["exh"].write_bytes(exheader)
    program = work / "program.cxi"
    assemble_ncch(tool, "cxi", program, parts)
    set_ncch_identity(program, UPDATE_TITLE)
    rebuilt = ncch_parts(tool, program, work / "program-check")
    if rebuilt["exefs"].read_bytes() != parts["exefs"].read_bytes():
        raise ValueError("다시 묶은 실행 파일의 ExeFS가 본편과 다르다")
    exefs_sha256 = hashlib.sha256(parts["exefs"].read_bytes()).hexdigest()

    manual_parts = ncch_parts(tool, apps[1], work / "manual")
    tree = work / "romfs-tree"
    tree.mkdir()
    (tree / "Manual.bcma").write_bytes(manual)
    build_romfs(tool, tree, manual_parts["romfs"])
    cfa = work / "manual.cfa"
    assemble_ncch(tool, "cfa", cfa, {k: v for k, v in manual_parts.items() if k in ("header", "romfs")})
    with cfa.open("r+b") as stream:
        header = stream.read(0x200)
        if header[0x100:0x104] != b"NCCH" or struct.unpack_from("<Q", header, 0x108)[0] != MANUAL_PARTITION:
            raise ValueError("설명서 CFA 머리가 예상과 다르다")
        stream.seek(0x118)
        stream.write(struct.pack("<Q", UPDATE_TITLE))

    retitle(tmd, ticket, UPDATE_TITLE, UPDATE_VERSION)
    set_content(tmd, 0, program)
    set_content(tmd, 1, cfa)
    report = write_cia(out, certs, bytes(ticket), bytes(tmd), {0: program, 1: cfa})
    report["exefs_sha256"] = exefs_sha256
    shutil.rmtree(work)
    return report


def build(module_dir: Path = MODULE) -> tuple[bytes, dict]:
    """(Manual.bcma, 보고)."""
    data = {key: _extracted(*src) for key, src in SOURCES.items()}
    font = korean_font()
    spec = {k: v for k, v in json.loads((module_dir / "pages.json").read_text(encoding="utf-8")).items() if not k.startswith("_")}
    recipe = json.loads((module_dir / "pictures.json").read_text(encoding="utf-8"))
    pictures = build_pictures(recipe, {"jp": _textures(data["donor"]), "kr": _textures(data["korean_base"])}, TextPainter(font))
    manual, report = build_korean_manual(data["donor"], data["korean_base"], spec, FontMetrics(font), pictures=pictures)
    report["pictures"] = sorted(pictures)
    return manual, report
