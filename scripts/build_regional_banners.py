r"""기존 한국어판의 HOME 배너를 소유자 원본에 적용하는 개발·시험 전용 빌드.

    .venv\Scripts\python.exe scripts\build_regional_banners.py --reference-root D:\cias
    .venv\Scripts\python.exe scripts\build_regional_banners.py --reference-root D:\cias --import-only

기존 한국어판의 배너·타이틀 화면을 해시로 확인한다. 시험 CIA는 대상 지역
본편의 ExeFS 배너와 SMDH 한국어 이름 칸만 바꾼다. 배포용 3dsx에는 넣지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from k3ee import cia, plaza_cia
from k3ee.build import find_extracted, module_meta
from k3ee.paths import BUILD, DUMPS
from k3ee.regional_reference import CONFIG, import_references, reference_file
from k3ee.swapdoodle_banner import read_cbmd
from k3ee.titles import lookup
from k3ee.zone_cia import read_exefs

TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
KOREAN_NAME = slice(8 + 7 * 0x200, 8 + 8 * 0x200)


def build_banner(module: str, config: dict, out: Path) -> dict:
    meta = module_meta(ROOT / "modules" / module)
    ref = meta["title_ref"]
    title_id = lookup(*ref[:2], "eshop-app") if "target_base_version" in config else meta["title_id"]
    version = config.get("target_base_version", meta["version"])
    target = find_extracted(title_id, version)
    info = json.loads((target / "info.json").read_text(encoding="utf-8"))
    banner = reference_file(module, "exefs", "banner")
    reference_icon = reference_file(module, "exefs", "icon")
    read_cbmd(banner)

    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        installed_to_nand = info.get("container") == "cdn"
        if installed_to_nand:
            source = work / "stock.cia"
            cia.build_cia(DUMPS / "nus" / target.name, source)
        else:
            source = plaza_cia.source_cia(target)
        certs, ticket, tmd, contents = plaza_cia.read_cia(source, work / "contents")
        if struct.unpack_from(">Q", tmd, plaza_cia.TMD_TITLE_ID)[0] != int(title_id, 16):
            raise ValueError(f"{module}: 대상 타이틀 ID 불일치")
        if struct.unpack_from(">H", tmd, plaza_cia.TMD_VERSION)[0] != version:
            raise ValueError(f"{module}: 대상 버전 불일치")
        parts = plaza_cia.ncch_parts(TOOL, contents[0], work / "parts")
        original_exefs = dict(read_exefs(parts["exefs"].read_bytes()))
        original_icon = original_exefs["icon"]
        if original_icon[:4] != b"SMDH" or reference_icon[:4] != b"SMDH" or not any(reference_icon[KOREAN_NAME]):
            raise ValueError(f"{module}: SMDH 한국어 이름 확인 실패")
        icon = bytearray(original_icon)
        icon[KOREAN_NAME] = reference_icon[KOREAN_NAME]
        # 그림, 설정, 등급, 지역 플래그는 대상 본편 SMDH의 원본 값을 유지한다.
        expected = {**original_exefs, "banner": banner, "icon": bytes(icon)}
        parts["exefs"].write_bytes(plaza_cia.build_exefs(list(expected.items())))
        program = work / "program.cxi"
        plaza_cia.assemble_ncch(TOOL, "cxi", program, parts)
        if installed_to_nand:
            original_header = plaza_cia.raw_ncch_header(source)
            program.write_bytes(plaza_cia.encrypt_ncch_like(program.read_bytes(), original_header))

        version += 1  # HOME 메뉴가 버전별로 캐시한 기존 배너·이름을 갱신한다.
        plaza_cia.retitle(tmd, ticket, int(title_id, 16), version)
        contents[0] = program
        for index, content in contents.items():
            plaza_cia.set_content(tmd, index, content)
        name = f"{module}-home-v{version}.cia"
        staged = work / name
        report = plaza_cia.write_cia(staged, certs, ticket, tmd, contents)
        problems = cia.verify_cia(staged)
        if problems:
            raise ValueError(f"{module}: CIA 확인 실패 {problems}")
        _, _, written_tmd, written = plaza_cia.read_cia(staged, work / "written")
        if written_tmd != tmd or written.keys() != contents.keys():
            raise ValueError(f"{module}: CIA의 TMD 또는 콘텐츠 목록 불일치")
        if installed_to_nand:
            header = plaza_cia.raw_ncch_header(staged)
            if header[:0x100] != original_header[:0x100] or header[0x188:0x190] != original_header[0x188:0x190]:
                raise ValueError(f"{module}: NAND 타이틀 암호화 플래그 또는 키Y 불일치")
        checked = plaza_cia.ncch_parts(TOOL, written[0], work / "check")
        if dict(read_exefs(checked["exefs"].read_bytes())) != expected:
            raise ValueError(f"{module}: ExeFS 확인 실패")
        for section in ("exh", "romfs", "plain", "logo"):
            if section in parts and checked[section].read_bytes() != parts[section].read_bytes():
                raise ValueError(f"{module}: {section} 변경")
        for index in written.keys() - {0}:
            if written[index].read_bytes() != contents[index].read_bytes():
                raise ValueError(f"{module}: 다른 CIA 콘텐츠에 변경이 있음 ({index})")
        destination = out / name
        staged.replace(destination)
    with destination.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {**report, "path": str(destination), "sha256": digest, "banner_sha256": hashlib.sha256(banner).hexdigest()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-root", type=Path, default=Path("D:/cias"))
    parser.add_argument("--import-only", action="store_true")
    parser.add_argument("--out", type=Path, default=BUILD / "regional-banners")
    parser.add_argument("--module", action="append", help="지정한 지역판만 준비한다. 여러 번 지정할 수 있다.")
    args = parser.parse_args()
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    selected = {name: config[name] for name in (args.module or config)}
    import_references(args.reference_root, selected)
    if args.import_only:
        return
    args.out.mkdir(parents=True, exist_ok=True)
    reports = []
    for module, entry in selected.items():
        report = build_banner(module, entry, args.out)
        print(json.dumps(report, ensure_ascii=False), flush=True)
        reports.append(report)
    (args.out / "report.json").write_text(json.dumps(reports, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
