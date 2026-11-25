"""CIA / NCCH(CXI, .app) 컨테이너를 분석용 디렉터리로 풀어낸다.

출력 구조::

    <out>/
      info.json            타이틀 ID·버전·제품 코드·code.bin SHA-256 등
      exheader.bin
      exefs/code.bin       (압축 해제된 ARM11 코드)
      exefs/banner.bin, icon.bin, logo.bin ...
      romfs/...            RomFS 전체

GodMode9로 뽑은 복호화 CIA/CXI는 키 없이 열린다. 암호화된 입력(NUS에서 받은
CDN 콘텐츠 등)은 pyctr가 boot9.bin을 찾을 수 있어야 한다(docs/DUMPING.md 참고).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pyctr.type.cia import CIAReader, CIASection
from pyctr.type.exefs import CODE_DECOMPRESSED_NAME
from pyctr.type.ncch import NCCHReader, NCCHSection

_EXEFS_NAMES = {".code": "code.bin", "banner": "banner.bin", "icon": "icon.bin", "logo": "logo.bin"}
_CHUNK = 1 << 20


def _copy_stream(src, dst_path: Path) -> str:
    """src 스트림을 파일로 쓰고 SHA-256을 돌려준다."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with open(dst_path, "wb") as dst:
        while chunk := src.read(_CHUNK):
            digest.update(chunk)
            dst.write(chunk)
    return digest.hexdigest()


def _dump_romfs(romfs, out_dir: Path) -> int:
    count = 0
    stack = ["/"]
    while stack:
        current = stack.pop()
        entry = romfs.get_info_from_path(current)
        for name in entry.contents:
            child = f"{current.rstrip('/')}/{name}"
            info = romfs.get_info_from_path(child)
            if info.type == "dir":
                (out_dir / child.lstrip("/")).mkdir(parents=True, exist_ok=True)
                stack.append(child)
            else:
                with romfs.open(child) as src:
                    _copy_stream(src, out_dir / child.lstrip("/"))
                count += 1
    return count


def extract_ncch(ncch: NCCHReader, out_dir: Path) -> dict:
    """NCCH 하나를 out_dir에 푼다. 요약 정보를 dict로 돌려준다."""
    out_dir.mkdir(parents=True, exist_ok=True)
    info: dict = {
        "program_id": f"{ncch.program_id}",
        "partition_id": f"{ncch.partition_id}",
        "product_code": ncch.product_code,
        "ncch_version": ncch.version,
        "files": {},
    }

    if NCCHSection.ExtendedHeader in ncch.sections:
        with ncch.open_raw_section(NCCHSection.ExtendedHeader) as src:
            info["files"]["exheader.bin"] = _copy_stream(src, out_dir / "exheader.bin")

    if ncch.exefs is not None:
        exefs = ncch.exefs
        code_was_compressed = False
        if ".code" in exefs.entries:
            code_was_compressed = exefs.decompress_code()
        info["code_compressed"] = code_was_compressed
        for name in exefs.entries:
            if name == CODE_DECOMPRESSED_NAME:
                continue
            source_name = name
            if name == ".code" and code_was_compressed:
                source_name = CODE_DECOMPRESSED_NAME
            out_name = _EXEFS_NAMES.get(name, name.lstrip(".") + ".bin")
            with exefs.open(source_name) as src:
                info["files"][f"exefs/{out_name}"] = _copy_stream(src, out_dir / "exefs" / out_name)

    if ncch.romfs is not None:
        info["romfs_file_count"] = _dump_romfs(ncch.romfs, out_dir / "romfs")

    return info


def extract(path: Path, out_dir: Path) -> dict:
    """CIA 또는 NCCH 파일을 out_dir에 푼다."""
    path = Path(path)
    with open(path, "rb") as f:
        head = f.read(0x104)
    is_ncch = head[0x100:0x104] == b"NCCH"

    if is_ncch:
        with NCCHReader(path) as ncch:
            info = extract_ncch(ncch, out_dir)
        info["container"] = "ncch"
    else:
        with CIAReader(path) as cia:
            tmd = cia.tmd
            info = {
                "container": "cia",
                "title_id": tmd.title_id,
                "title_version": int(tmd.title_version),
                "contents": {},
            }
            for section, ncch in cia.contents.items():
                # 본편(0)은 out_dir 바로 아래, 나머지(설명서·DLP 자식 등)는 하위 폴더
                index = int(section)
                target = out_dir if section == CIASection.Application else out_dir / f"content{index}"
                info["contents"][str(index)] = extract_ncch(ncch, target)

    info["source"] = path.name
    info["source_sha256"] = _sha256_file(path)
    (out_dir / "info.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    return info


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()
