r"""관리 대상의 한국어 SMDH를 점검하고 소유자 원본으로 이름 수정 시험본을 만든다.

    .venv\Scripts\python.exe scripts\build_title_names.py [--audit-only] [--target miiverse]

이미 한국어 이름이 있는 본편과 배너 시험본도 대조한다. 생성한 CIA는 실기 확인용이다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from k3ee import cia, plaza_cia
from k3ee.build import find_extracted
from k3ee.paths import BUILD, CONFIGS, DUMPS, ensure_boot9
from k3ee.title_name import korean_fields, with_korean_name
from k3ee.titles import lookup
from k3ee.zone_cia import read_exefs

TOOL = ROOT / "tools/3dstool/3dstool.exe"


def read_icon(source: Path) -> tuple[str, int, tuple[str, str, str]]:
    from pyctr.type.cia import CIAReader, CIASection

    with CIAReader(source) as owner, owner.open_raw_section(CIASection.TitleMetadata) as meta:
        tmd = meta.read()
        tid = tmd[plaza_cia.TMD_TITLE_ID:plaza_cia.TMD_TITLE_ID + 8].hex().upper()
        version, = struct.unpack_from(">H", tmd, plaza_cia.TMD_VERSION)
        with owner.contents[0].exefs.open("icon") as stream:
            return tid, version, korean_fields(stream.read())


def build_names(source: Path, target: Path, title_id: str, version: int, name: str, *,
                long_name: str, nand: bool) -> dict:
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        work = Path(folder)
        certs, ticket, tmd, contents = plaza_cia.read_cia(source, work / "stock")
        if any(ticket[0x1D8:0x1DC]):
            raise ValueError("본체에 묶인 티켓을 시험 CIA로 내보낼 수 없습니다.")
        identity = tmd[plaza_cia.TMD_TITLE_ID:plaza_cia.TMD_TITLE_ID + 8].hex().upper()
        if identity != title_id or struct.unpack_from(">H", tmd, plaza_cia.TMD_VERSION)[0] != version:
            raise ValueError("입력 타이틀 ID·버전이 예상과 다릅니다.")

        parts = plaza_cia.ncch_parts(TOOL, contents[0], work / "parts")
        original = dict(read_exefs(parts["exefs"].read_bytes()))
        original_names = korean_fields(original["icon"])
        expected = {**original, "icon": with_korean_name(original["icon"], name, long_name=long_name)}
        parts["exefs"].write_bytes(plaza_cia.build_exefs(list(expected.items())))
        program = work / "program.cxi"
        plaza_cia.assemble_ncch(TOOL, "cxi", program, parts)
        if nand:
            header = plaza_cia.raw_ncch_header(source)
            program.write_bytes(plaza_cia.encrypt_ncch_like(program.read_bytes(), header))

        plaza_cia.retitle(tmd, ticket, int(title_id, 16), version + 1)
        contents[0] = program
        for index, path in contents.items():
            plaza_cia.set_content(tmd, index, path)
        staged = work / target.name
        report = plaza_cia.write_cia(staged, certs, bytes(ticket), bytes(tmd), contents)
        if errors := cia.verify_cia(staged):
            raise ValueError(errors)
        if nand:
            new_header = plaza_cia.raw_ncch_header(staged)
            if new_header[:0x100] != header[:0x100] or new_header[0x188:0x190] != header[0x188:0x190]:
                raise ValueError("NAND 타이틀의 키Y 또는 암호 플래그가 달라졌습니다.")
        _, _, written_tmd, written = plaza_cia.read_cia(staged, work / "verified")
        if written_tmd != tmd or written.keys() != contents.keys():
            raise ValueError("TMD 또는 콘텐츠 목록이 예상과 다릅니다.")
        check = plaza_cia.ncch_parts(TOOL, written[0], work / "check")
        if check.keys() != parts.keys() or dict(read_exefs(check["exefs"].read_bytes())) != expected:
            raise ValueError("ExeFS가 예상과 다릅니다.")
        for section in parts.keys() - {"header", "exefs"}:
            if check[section].read_bytes() != parts[section].read_bytes():
                raise ValueError(f"{section} 영역이 바뀌었습니다.")
        for index in written.keys() - {0}:
            if written[index].read_bytes() != contents[index].read_bytes():
                raise ValueError(f"콘텐츠 {index}가 바뀌었습니다.")
        if read_icon(staged) != (title_id, version + 1, korean_fields(expected["icon"])):
            raise ValueError("재설치용 버전 또는 이름이 예상과 다릅니다.")
        staged.replace(target)
    return {**report, "previous": original_names, "korean": korean_fields(expected["icon"]),
            "path": str(target), "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}


def swapdoodle_dlc(key: str, title_id: str, row: dict, out: Path, audit_only: bool) -> dict:
    """추가 콘텐츠 관리의 묶음 이름(SMDH)과 하위 상품 이름표를 준비한다."""
    from pyctr.type.cia import CIAReader
    from k3ee.swapdoodle import DLC_INFO_KO, korean_us_content_info

    version = row["version"]
    stock = find_extracted(title_id, version)
    source_romfs = stock / "romfs"
    prepared = BUILD / row["prepared"] if "prepared" in row else None
    record = {"key": key, "title_id": title_id, "stock_version": version, "status": "needs-name",
              "name_archive": DLC_INFO_KO}
    if audit_only:
        record["stock"] = korean_fields((stock / "exefs/icon.bin").read_bytes())
        if prepared:
            record["prepared"] = str(prepared)
            record["korean"] = read_icon(prepared)[2]
        return record
    if prepared:
        source = prepared
        names = None   # 이미 한국어로 만든 일본판 DLC의 RomFS를 보존한다.
    else:
        source = plaza_cia.source_cia(stock)
        reference = find_extracted(lookup("Swapdoodle (イラスト交換日記)", "jpn", "dlc"), version)
        names = korean_us_content_info(stock, reference)
    target = out / f"{key}-name-v{version + 1}.cia"
    with tempfile.TemporaryDirectory(dir=out) as folder:
        work = Path(folder)
        certs, ticket, tmd, contents = plaza_cia.read_cia(source, work / "original")
        if any(ticket[0x1D8:0x1DC]):
            raise ValueError("본체에 묶인 티켓을 시험 CIA로 내보낼 수 없습니다.")
        if (tmd[plaza_cia.TMD_TITLE_ID:plaza_cia.TMD_TITLE_ID + 8].hex().upper() != title_id or
                struct.unpack_from(">H", tmd, plaza_cia.TMD_VERSION)[0] != version):
            raise ValueError("DLC 타이틀 ID·버전 불일치")
        # 빈 슬롯을 전부 설치하던 일본판 DLC에서 실기 설치가 멈췄다. 선택형 DMY 슬롯만 뺀다.
        empty = {part["index"] for part in plaza_cia.tmd_chunks(tmd)
                 if part["index"] and part["type"] & 0x4000 and
                 [p.name for p in (stock / f"content{part['index']}/romfs").iterdir()] == ["DMY0000"]}
        if empty:
            tmd = plaza_cia.keep_contents(tmd, set(contents) - empty)
            contents = {index: path for index, path in contents.items() if index not in empty}
        expected = {index: hashlib.sha256(path.read_bytes()).digest() for index, path in contents.items() if index}
        if names is not None:
            plaza_cia.rebuild_romfs_ncch(TOOL, contents[0], source_romfs, {DLC_INFO_KO: names}, work / "metadata")
        parts = plaza_cia.ncch_parts(TOOL, contents[0], work / "parts")
        exefs = dict(read_exefs(parts["exefs"].read_bytes()))
        original_names = korean_fields(exefs["icon"])
        exefs["icon"] = with_korean_name(exefs["icon"], row["ko"])
        parts["exefs"].write_bytes(plaza_cia.build_exefs(list(exefs.items())))
        program = work / "metadata.cfa"
        plaza_cia.assemble_ncch(TOOL, "cfa", program, parts)
        contents[0] = program
        plaza_cia.retitle(tmd, ticket, int(title_id, 16), version + 1)
        for index, content in contents.items():
            plaza_cia.set_content(tmd, index, content)
        staged = work / target.name
        report = plaza_cia.write_cia(staged, certs, bytes(ticket), bytes(tmd), contents)
        if errors := cia.verify_cia(staged):
            raise ValueError(errors)
        _, _, check_tmd, verified = plaza_cia.read_cia(staged, work / "check")
        if check_tmd != tmd or {i: hashlib.sha256(path.read_bytes()).digest() for i, path in verified.items() if i} != expected:
            raise ValueError("DLC 콘텐츠가 바뀌었습니다.")
        check = plaza_cia.ncch_parts(TOOL, verified[0], work / "check-parts")
        if (dict(read_exefs(check["exefs"].read_bytes())) != exefs or
                check["romfs"].read_bytes() != parts["romfs"].read_bytes()):
            raise ValueError("DLC 이름과 RomFS가 예상과 다릅니다.")
        with CIAReader(staged) as reader:
            romfs = reader.contents[0].romfs
            with romfs.open("/" + DLC_INFO_KO) as stream:
                data = stream.read()
                if not data or (names is not None and data != names):
                    raise ValueError("DLC 한국어 이름표가 예상과 다릅니다.")
            if names is not None:
                for path in source_romfs.rglob("*"):
                    if path.is_file():
                        with romfs.open("/" + path.relative_to(source_romfs).as_posix()) as stream:
                            if stream.read() != path.read_bytes():
                                raise ValueError(f"DLC 메타데이터 원본이 바뀌었습니다: {path.name}")
        staged.replace(target)
    print(f"{key} built {DLC_INFO_KO}", flush=True)
    return {**record, **report, "status": "built", "path": str(target), "empty_slots_omitted": len(empty),
            "previous": original_names, "korean": korean_fields(exefs["icon"]),
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}


def main() -> None:
    config = json.loads((CONFIGS / "title_names.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit-only", action="store_true")
    parser.add_argument("--target", action="append", choices=config)
    parser.add_argument("--out", type=Path, default=BUILD / "title-names")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    ensure_boot9()
    args.out.mkdir(parents=True, exist_ok=True)

    records = []
    for key in args.target or config:
        row = config[key]
        title_id = lookup(*row["ref"])
        kind = row["ref"][2]
        if kind == "dlc":
            records.append(swapdoodle_dlc(key, title_id, row, args.out, args.audit_only))
            continue
        stock = find_extracted(title_id, row["version"]) if "version" in row else None
        raw_names = korean_fields((stock / "exefs/icon.bin").read_bytes()) if stock else None
        nand = kind in {"app", "applet"}
        short, long_name = row["ko"], row.get("ko_long", row["ko"])
        record = {"key": key, "title_id": title_id, "stock_version": row.get("version"), "stock": raw_names}
        prepared = BUILD / row["prepared"] if row.get("prepared") else None
        if prepared and prepared.is_file():
            tid, version, names = read_icon(prepared)
            if tid != title_id:
                raise ValueError(f"{key}: 기존 시험본의 타이틀 ID가 다릅니다.")
            record.update(prepared=str(prepared), prepared_version=version, korean=names)
            if names[:2] != (short, long_name) or not names[2].strip():
                if args.audit_only:
                    record["status"] = "needs-name"
                else:
                    target = args.out / f"{key}-name-v{version + 1}.cia"
                    record.update(build_names(prepared, target, title_id, version, short, long_name=long_name, nand=nand))
                    record["status"] = "built"
            else:
                record["status"] = "ready"
        elif not stock:
            raise FileNotFoundError(prepared)
        elif args.audit_only:
            record.update(status="needs-name", korean=raw_names)
        else:
            with tempfile.TemporaryDirectory(dir=args.out) as folder:
                info = json.loads((stock / "info.json").read_text(encoding="utf-8"))
                if info.get("container") == "cdn":
                    source = Path(folder) / "stock.cia"
                    cia.build_cia(DUMPS / "nus" / stock.name, source)
                else:
                    source = plaza_cia.source_cia(stock)
                version = row["version"]
                target = args.out / f"{key}-name-v{version + 1}.cia"
                record.update(build_names(source, target, title_id, version, short, long_name=long_name, nand=nand))
                if nand:
                    rollback = args.out / "rollback" / f"{key}-stock-v{version}.cia"
                    rollback.parent.mkdir(exist_ok=True)
                    shutil.copyfile(source, rollback)
                    if errors := cia.verify_cia(rollback):
                        raise ValueError(errors)
                    record["rollback"] = str(rollback)
                record["status"] = "built"
        records.append(record)
        print(f"{key} {record['status']} {record.get('korean')}", flush=True)

    (args.out / "report.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
