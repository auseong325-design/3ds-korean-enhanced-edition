"""한국판 본체 설정의 HOME 배너·전자 설명서 교체용 개발 빌드."""

from __future__ import annotations

import hashlib
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .bcma import check_bcma
from .cia import build_cia, verify_cia
from .mset_manual import BASE_TITLE, SOURCES
from .paths import DUMPS, EXTRACTED, ROOT
from .plaza_cia import (assemble_ncch, build_exefs, build_romfs, encrypt_ncch_like, ncch_parts,
                        raw_ncch_header, read_cia, retitle, set_content, write_cia)
from .swapdoodle_banner import CBMD_REGIONS, CWAV_OFFSET, KOREA_SLOT, _model, read_cbmd
from .titles import lookup
from .zone_cia import read_exefs

BASE_VERSION = SOURCES["korean_base"][1]
DEV_VERSION = BASE_VERSION + 1
BANNER_PATH = "k3ee/mset-banner.bin"


def restore_banner(korean: bytes, japanese: bytes) -> bytes:
    """일본판 공통 모델과 정발 한국어 제목·소리를 합친다."""
    kr, kr_sound = read_cbmd(korean)
    jp, jp_sound = read_cbmd(japanese)
    if [i for i, offset in enumerate(kr) if offset] != [0, KOREA_SLOT]:
        raise ValueError("한국판 배너의 모델 목록이 예상과 다르다")
    jp_end = min([offset for offset in jp[1:] if offset] + [jp_sound])
    if not (0x88 <= kr[0] < kr[KOREA_SLOT] < kr_sound and 0x88 <= jp[0] < jp_end):
        raise ValueError("배너의 모델 순서가 예상과 다르다")

    out = bytearray(korean[:kr[0]])
    out += japanese[jp[0]:jp_end]
    out += bytes(-len(out) % 4)
    kr_title = len(out)
    out += korean[kr[KOREA_SLOT]:kr_sound]
    out += bytes(-len(out) % 0x20)
    sound = len(out)
    out += korean[kr_sound:]
    struct.pack_into("<I", out, CBMD_REGIONS + KOREA_SLOT * 4, kr_title)
    struct.pack_into("<I", out, CWAV_OFFSET, sound)
    restored = bytes(out)
    models, audio = read_cbmd(restored)
    if (_model(restored, models, audio, 0) != _model(japanese, jp, jp_sound, 0)
            or _model(restored, models, audio, KOREA_SLOT) != _model(korean, kr, kr_sound, KOREA_SLOT)
            or restored[audio:] != korean[kr_sound:]):
        raise ValueError("합친 배너의 모델 또는 소리가 원본과 다르다")
    return restored


def banner_files(_home_romfs: Path) -> dict[str, bytes]:
    """HOME 메뉴가 읽을 정발 본체 설정 교체 배너."""
    jp_id, jp_version, _ = SOURCES["donor"]
    kr_id, kr_version, _ = SOURCES["korean_base"]
    source = "exefs/banner.bin"
    korean = EXTRACTED / "kor" / f"{kr_id}_v{kr_version}" / source
    japanese = EXTRACTED / "jpn" / f"{jp_id}_v{jp_version}" / source
    return {BANNER_PATH: restore_banner(korean.read_bytes(), japanese.read_bytes())}


def banner_target_assembly() -> bytes:
    high, low = divmod(BASE_TITLE, 1 << 32)
    return (f"MSET_BANNER_LOW equ 0x{low:x}\n"
            f"MSET_BANNER_TYPE equ 0x{high & ~255:x}\n"
            f"MSET_BANNER_SUBTYPE equ 0x{high & 255:x}\n").encode("ascii")


def banner_sd_path() -> bytes:
    home = lookup("HOME Menu", "kor", "applet")
    return f"/luma/titles/{home}/romfs/{BANNER_PATH}\0".encode("ascii")


def build_base_cia(manual: bytes, out: Path) -> dict:
    """정발 본편의 코드·아이콘·실행 설정을 보존한 채 배너와 설명서만 바꾼다."""
    problems = check_bcma(manual)
    if problems:
        raise ValueError(f"설명서 검사 실패: {problems}")
    jp_id, jp_version, _ = SOURCES["donor"]
    donor = EXTRACTED / "jpn" / f"{jp_id}_v{jp_version}" / "exefs/banner.bin"
    tool = ROOT / "tools/3dstool/3dstool.exe"
    out.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(dir=out.parent) as tmp:
        work = Path(tmp)
        stock = work / "stock.cia"
        build_cia(DUMPS / "nus" / f"{BASE_TITLE:016X}_v{BASE_VERSION}", stock)
        certs, ticket, tmd, apps = read_cia(stock, work / "stock")
        if set(apps) != {0, 1} or int.from_bytes(tmd[0x18C:0x194], "big") != BASE_TITLE:
            raise ValueError("본편 타이틀 또는 콘텐츠 구성이 예상과 다르다")

        program = ncch_parts(tool, apps[0], work / "program")
        exefs = dict(read_exefs(program["exefs"].read_bytes()))
        if set(exefs) != {".code", "icon", "banner"}:
            raise ValueError("본편 ExeFS 구성이 예상과 다르다")
        exefs["banner"] = restore_banner(exefs["banner"], donor.read_bytes())
        program["exefs"] = work / "exefs.bin"
        program["exefs"].write_bytes(build_exefs(list(exefs.items())))

        guide = ncch_parts(tool, apps[1], work / "guide")
        tree = work / "guide-tree"
        _unpack_romfs(tool, guide["romfs"], tree)
        (tree / "Manual.bcma").write_bytes(manual)
        guide["romfs"] = work / "romfs.bin"
        build_romfs(tool, tree, guide["romfs"])

        rebuilt = {0: work / "program.cxi", 1: work / "manual.cfa"}
        assemble_ncch(tool, "cxi", rebuilt[0], program)
        assemble_ncch(tool, "cfa", rebuilt[1], guide)
        retitle(tmd, ticket, BASE_TITLE, DEV_VERSION)
        for index, path in rebuilt.items():
            original_header = raw_ncch_header(stock, index)
            data = path.read_bytes()
            if data[:0x100] != original_header[:0x100] or data[0x108:0x120] != original_header[0x108:0x120]:
                raise ValueError(f"콘텐츠 {index}의 서명 원본 또는 식별자가 바뀌었다")
            path.write_bytes(encrypt_ncch_like(data, original_header))
            set_content(tmd, index, path)

        staged = work / "staged.cia"
        report = write_cia(staged, certs, ticket, tmd, rebuilt)
        problems = verify_cia(staged)
        if problems:
            raise ValueError(f"CIA 검사 실패: {problems}")
        _, _, _, checked = read_cia(staged, work / "checked")
        for index, expected in ((0, program), (1, guide)):
            parts = ncch_parts(tool, checked[index], work / f"checked-{index}")
            if parts.keys() != expected.keys() or any(
                parts[name].read_bytes() != expected[name].read_bytes() for name in expected if name != "header"
            ):
                raise ValueError(f"콘텐츠 {index}를 다시 읽었을 때 변경 내역이 일치하지 않는다")
        readback_tree = work / "guide-readback"
        _unpack_romfs(tool, guide["romfs"], readback_tree)
        expected_files = {p.relative_to(tree): p.read_bytes() for p in tree.rglob("*") if p.is_file()}
        readback_files = {p.relative_to(readback_tree): p.read_bytes() for p in readback_tree.rglob("*") if p.is_file()}
        if readback_files != expected_files:
            raise ValueError("설명서 RomFS를 다시 읽었을 때 원본 목록 또는 내용과 다르다")
        report["sha256"] = hashlib.sha256(staged.read_bytes()).hexdigest()
        staged.replace(out)
    return report


def _unpack_romfs(tool: Path, data: Path, tree: Path) -> None:
    subprocess.run([str(tool), "-xvtf", "romfs", str(data), "--romfs-dir", str(tree)],
                   check=True, capture_output=True)
