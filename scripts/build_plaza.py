"""광장 4지역 DLC 자료와 업데이트 문구를 오프라인 작업 폴더에 모은다."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from k3ee.lz import decompress
from k3ee.paths import BUILD, CONFIGS, EXTRACTED
from k3ee import bcfnt
from k3ee.plaza import CONTROL, gfa_members, localize, merge_table, messages, row_ids, table_records, translatable
from k3ee.plaza_dlc import korean_region_files, korean_update_files
from k3ee.plaza_font import extend
from k3ee.plaza_port import (compile_hook, install_particle_hook, korean_exheader, patch_code,
                             skip_meet3_patch_prompt)

ROOT = Path(__file__).resolve().parents[1]
from k3ee.titles import load_catalog

REGIONS = ("kor", "usa", "jpn", "eur")


def inputs():
    result = {}
    for title in load_catalog()["titles"]:
        if title["name"] != "StreetPass Mii Plaza" or title["kind"] not in {"update", "dlc"}:
            continue
        region, version = title["region"], title["input_version"]
        root = EXTRACTED / region / f"{title['id']}_v{version}"
        info = json.loads((root / "info.json").read_text("utf8"))
        if (info["title_id"].upper(), info["title_version"]) != (title["id"], version):
            raise ValueError(f"추출 입력 불일치: {root}")
        result[region, title["kind"]] = root
    return result


def merge_dlc(roots, out):
    modules = {}
    member_names = {}
    for region in REGIONS:
        root = roots[region, "dlc"]
        for slot in root.glob("content*/romfs"):
            names = list((slot / "region_common/module").iterdir())
            if len(names) != 1:
                raise ValueError(f"모듈 판별 실패: {slot}")
            module = modules.setdefault(names[0].name, {"slots": {}, "files": {}})
            module["slots"][region] = slot.parent.name
            for p in sorted(slot.rglob("*")):
                if not p.is_file():
                    continue
                rel = p.relative_to(slot).as_posix()
                payload = p.read_bytes()
                digest = hashlib.sha256(payload).hexdigest()
                files = module["files"]
                if rel not in files:
                    dest = out / "dlc" / names[0].name / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(p, dest)
                    files[rel] = {"selected": region, "hashes": {}}
                files[rel]["hashes"][region] = digest
                if p.suffix.lower() == ".gfa":
                    member_names.setdefault((names[0].name, rel), {})[region] = gfa_members(payload)
    for (module_name, rel), names_by_region in member_names.items():
        file = modules[module_name]["files"][rel]
        chosen = file["selected"]
        added = set.union(*names_by_region.values()) - names_by_region[chosen]
        if added:
            file["gfa_missing_members"] = {
                name: [region for region, names in names_by_region.items() if name in names]
                for name in sorted(added)
            }
    return modules


# 정발 v9의 한글 테두리 글꼴 → 같은 용도의 후기판 글꼴 파일 이름
KOREAN_FONT_NAMES = {
    "KR_cbf_std_edge.bcfnt": "cbf_std_edge.bcfnt",
    "KR_telop_font_00.bcfnt": "telop_font_00.bcfnt",
    "KR_mgBtl_telop_font.bcfnt": "mgBtl_telop_font.bcfnt",
}
SHARED_FONT = rb"\font\A4\cbf_std.bcfnt"


def korean_font_base(name):
    """후기판 LA4 글꼴 이름에 맞는 정발 한글 글꼴(같은 용도: 일반 테두리, 자막, 배틀 자막)."""
    if "mgBtl_telop" in name:
        return "KR_mgBtl_telop_font.bcfnt"
    return "KR_telop_font_00.bcfnt" if "telop" in name else "KR_cbf_std_edge.bcfnt"


def korean_styles(data):
    """스타일 표의 글꼴 경로를 후기 실행 코드가 직접 여는 파일 이름으로 맞춘다.

    후기 코드는 `font/LA4/cbf_std_edge.bcfnt`·`telop_font_00.bcfnt`를 기본 글꼴로 미리 열고,
    게임별 글꼴은 그 게임에 들어갈 때 이름으로 연다. 스타일이 다른 이름(정발의 KR_*)을 가리키면
    같은 용도의 글꼴이 두 벌 올라가 실기에서 메모리가 모자란다(2026-11-28 실기 크래시).
    그래서 후기판 파일 이름을 그대로 두고 그 파일의 내용을 한글 글꼴로 바꾼다(extend_fonts).
    시스템(A4) 글꼴은 후기 코드가 본체 공유 글꼴로 대는 이름(cbf_std)으로 두면 한국 본체의
    한글 공유 글꼴을 쓰므로 RomFS에 글꼴을 따로 넣지 않는다.
    """
    def font_path(match):
        path = match.group()
        name = path.rsplit(b"\\", 1)[-1].decode("ascii")
        if b"\\A4\\" in path:
            dest = SHARED_FONT
        elif name in KOREAN_FONT_NAMES:
            dest = rb"\font\LA4" + b"\\" + KOREAN_FONT_NAMES[name].encode("ascii")
        else:
            return path
        # 경로 뒤 필드의 4바이트 정렬을 유지한다(빈 바이트는 필드 사이 채움으로 읽힌다).
        return dest + bytes((len(path) - len(dest)) % 4)

    return re.sub(rb"\\font\\[^\x00]+?\.bcfnt", font_path, data)


DONOR = "jpn"          # 후기 실행부·리소스의 기반 지역. 한국 정발이 옮긴 원판과 같다.
COMPARE = "usa"        # 같은 빌드의 다른 지역. 코드에서 지역 값 위치를 찾는 데 쓴다.
LANG_DIR = {"kor": "KR_Hangeul", "jpn": "JP_Japanese", "usa": "US_English"}


def stage_runtime(roots, out):
    """후기 일본판 실행 코드에 한국판 고유 ID를 넣고, 실행 헤더를 한국 타이틀로 맞춘다."""
    korean, donor, other = (roots[r, "update"] for r in ("kor", DONOR, COMPARE))
    source = (donor / "exheader.bin").read_bytes()
    code = (donor / "exefs/code.bin").read_bytes()
    pages = sum(struct.unpack_from("<I", source, start + 4)[0] for start in (16, 32, 48))
    if len(code) != pages * 4096:
        raise ValueError("광장 코드 배치 불일치")
    code, report = patch_code(code, (other / "exefs/code.bin").read_bytes(),
                              (korean / "exefs/code.bin").read_bytes())
    header = korean_exheader(source, (korean / "exheader.bin").read_bytes())
    # v9 세이브를 옮긴 뒤 닫힌 e숍에서 1세대 게임 2.0 콘텐츠를 받으려는 안내를 끈다(DLC에 이미 있음).
    code, skipped = skip_meet3_patch_prompt(code)
    report.update(skipped)
    # 정발처럼 [Kor:Particle] 표시를 받침에 맞는 조사로 바꾸는 처리를 되살린다.
    code, header, report["particle_hook"] = install_particle_hook(
        code, header, lambda address: compile_hook(ROOT / "modules/plaza", out / "particle-hook", address))
    dest = out / "runtime-work"
    dest.mkdir()
    (dest / "exheader.bin").write_bytes(header)
    (dest / "code.bin").write_bytes(code)
    return report


def stage_update(roots, out):
    """후기 실행부용 업데이트 RomFS와 4지역 교환 목록을 구성한다."""
    romfs = out / "romfs"
    # 후기판 리소스가 기반이다. 정발 v9의 리소스는 후기판에서 구조가 바뀌어(예: region_kor의
    # park/layout/main.gfa는 후기 코드가 찾는 button_pos_mask가 없음) 그대로 섞으면 멈춘다.
    # 정발에서는 한국어 테두리 글꼴만 가져오고, 그림 속 한글은 따로 합친다.
    donor = roots[DONOR, "update"] / "romfs"
    for entry in donor.iterdir():
        if entry.name == "message":
            continue
        dest = romfs / entry.name
        if entry.is_dir():
            shutil.copytree(entry, dest)
        else:
            shutil.copyfile(entry, dest)
    # 글꼴은 후기판 LA4 파일 이름을 그대로 두고 내용만 정발 한글 글꼴로 바꾼다(extend_fonts).
    # 정발 업데이트의 한국 전용 그림(엇갈림 배틀 아이콘)을 후기판 공통 파일에 옮긴다.
    # 후기판에서 일본어 글자가 든 그림(광장 간판, 커뮤니티 안내)은 영어·유럽판처럼 글자 없는
    # 공통 그림을 그대로 쓴다.
    korean_art, korean_art_report = korean_update_files(donor, roots["kor", "update"] / "romfs")
    for rel, data in korean_art.items():
        (romfs / rel).write_bytes(data)
    rel = Path("param/csv/exchangeCap.csv")
    def labels(path):
        rows = csv.reader(path.read_text("cp932").splitlines())
        return {row[0] for row in rows if row and row[0] and not row[0].startswith("#")}

    selected = labels(romfs / rel)
    by_region = {region: labels(roots[region, "update"] / "romfs" / rel) for region in REGIONS}
    if selected != set.union(*by_region.values()):
        raise ValueError("후기 교환 목록에 지역 한정 항목이 누락됨")
    return {"counts": {region: len(items) for region, items in by_region.items()},
            "added_to_kor": sorted(selected - by_region["kor"]),
            "korean_update_art": korean_art_report}


def korean_system_font():
    """한국 공유 글꼴(cbf_ko-Hang-KR). 테두리 글꼴의 빠진 글자를 만드는 원본으로만 쓴다."""
    font_title = next(
        title for title in load_catalog()["titles"] if title["name"] == "Shared font (KOR)"
    )
    font_inputs = list(EXTRACTED.glob(f"*/{font_title['id']}_v*/romfs/cbf_ko-Hang-KR.bcfnt.lz"))
    if not font_inputs:
        raise FileNotFoundError("한국 공유 글꼴이 없습니다. fetch_nus.py --group fonts를 실행하세요.")
    font_source = max(font_inputs, key=lambda path: int(path.parents[1].name.rsplit("_v", 1)[1]))
    font = decompress(font_source.read_bytes())
    if not font.startswith(b"CFNT"):
        raise ValueError("한국 공유 글꼴 형식 불일치")
    return font


DEFAULT_FONTS = ("cbf_std_edge.bcfnt", "telop_font_00.bcfnt")   # 후기 코드가 미리 여는 기본 글꼴


def extend_fonts(romfs, working, korean_fonts):
    """후기판 LA4 글꼴 파일마다 같은 용도의 정발 한글 글꼴에 그 글꼴로 쓰는 글자를 채워 바꿔 넣는다.

    정발 글꼴의 원래 글리프(라틴·그리스 문자 등 Mii 이름용 포함)는 그대로 두고, 그 파일을
    가리키는 스타일의 문구에 나오는 글자를 더한다. 이름·항목 같은 짧은 문구는 다른 스타일의
    대사에 끼워 넣어 표시될 수 있으므로 그 문구 파일이 쓰는 테두리 글꼴에 함께 넣는다.
    스타일 표에 없는 행(스타일 `nil`, 문구 `##`인 빈 자리)은 테두리 글꼴에 넣지 않는다.
    """
    font_dir = romfs / "font/LA4"
    style_font = {}
    for key, record in table_records((working / "meet.bmss").read_bytes(), 13):
        path = next((f for f in record.split(bytes(1)) if f.endswith(b".bcfnt")), b"").decode("ascii")
        style_font[key] = path.rsplit(chr(92), 1)[-1]
    targets = sorted(p.name for p in font_dir.glob("*.bcfnt"))
    if not set(DEFAULT_FONTS) <= set(targets):
        raise ValueError("후기판 기본 글꼴이 없음")
    referenced = {name for name in style_font.values() if name.startswith("KR_")}
    if referenced:
        raise ValueError(f"스타일이 정발 글꼴 이름을 가리킴: {sorted(referenced)}")
    wanted = {name: set() for name in targets}
    for file in sorted(working.rglob("*.bmsm")):
        used, shared = set(), set()
        for m in messages(file.read_bytes()):
            chars = {ord(c) for c in CONTROL.sub("", m.text) if c > " "} | {
                ord(c) for c in m.text if "\ue000" <= c <= "\uf8ff"}
            font = style_font.get(m.style)
            fonts = [font] if font in wanted else []
            for name in fonts:
                wanted[name] |= chars
            used.update(fonts)
            if len(m.text) <= 16 and "\r" not in m.text:
                shared |= chars
        for name in used:
            wanted[name] |= shared
    system = bcfnt.parse(korean_system_font())
    report = {}
    for name in targets:
        base = korean_font_base(name)
        data, report[name] = extend((korean_fonts / base).read_bytes(), system, wanted[name])
        report[name].update({"base": base, "bytes": len(data), "donor_bytes": (font_dir / name).stat().st_size})
        (font_dir / name).write_bytes(data)
    return report


def load_translations(stem):
    """`configs/plaza_ko/<파일명>.json`: 행 키 → 한국어."""
    path = CONFIGS / "plaza_ko" / f"{stem}.json"
    return json.loads(path.read_text("utf8")) if path.exists() else {}


def new_rows(korean, english):
    """정발 파일에 없어 해외판에서 덧붙는 행의 키(출현 횟수까지 대조)."""
    stock = Counter(m.key for m in korean)
    added = set()
    for m, row_id in zip(english, row_ids(english)):
        if stock[m.key]:
            stock[m.key] -= 1
        else:
            added.add(row_id)
    return added


def source_cia(root):
    """추출에 쓴 원본 CIA. 받은 파일 폴더(또는 PLAZA_CIA_DIR)에서 이름과 해시로 찾는다."""
    import os

    info = json.loads((root / "info.json").read_text("utf8"))
    folder = Path(os.environ.get("PLAZA_CIA_DIR", Path.home() / "Downloads"))
    path = folder / info["source"]
    if not path.exists():
        raise FileNotFoundError(f"원본 CIA가 없음: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 22), b""):
            digest.update(block)
    if digest.hexdigest() != info["source_sha256"]:
        raise ValueError(f"원본 CIA 해시 불일치: {path}")
    return path


def _read_cia(path, work, indices=None):
    """공식 CIA에서 인증서 사슬·티켓·TMD와 복호화한 콘텐츠(번호 → 파일)를 꺼낸다."""
    from k3ee.paths import ensure_boot9
    from pyctr.type.cia import CIAReader, CIASection
    from pyctr.type.ncch import NCCHSection

    ensure_boot9()
    work.mkdir(parents=True, exist_ok=True)
    apps = {}
    with CIAReader(path) as cia:
        parts = []
        for section in (CIASection.CertificateChain, CIASection.Ticket, CIASection.TitleMetadata):
            with cia.open_raw_section(section) as stream:
                parts.append(stream.read())
        for index, ncch in cia.contents.items():
            if indices is not None and index not in indices:
                continue
            apps[index] = work / f"{index:04x}.app"
            with ncch.open_raw_section(NCCHSection.FullDecrypted) as data, apps[index].open("xb") as dest:
                shutil.copyfileobj(data, dest, 1 << 22)
    return parts[0], bytearray(parts[1]), bytearray(parts[2]), apps


def prepare_dlc(roots, work):
    """한국판 ID DLC의 콘텐츠 13개(복호화된 NCCH)와 TMD·티켓·인증서를 만든다.

    - 콘텐츠 1–12: 기반 지역 DLC 그대로. 엇갈림 배틀(1)에는 정발 한국판의 한국풍 그림을 합친다.
    - 콘텐츠 0(DLC 정보): 정발 한국판 것(한국어 SMDH·제품 코드)을 바탕으로 RomFS의 콘텐츠 정보를
      12개 게임용으로 바꾼다. 정발처럼 `ContentInfoArchive_KOR_ko.bin`이고 설명 칸은 비운다.
    - 모든 NCCH의 타이틀 ID·제품 코드를 한국판 DLC 것으로 바꾼다.
    """
    from k3ee.plaza_cia import (assemble_ncch, build_romfs, content_info_archive, ncch_parts,
                                retitle, set_content, set_ncch_identity)

    tool = ROOT / "tools/3dstool/3dstool.exe"
    korean_info = json.loads((roots["kor", "dlc"] / "info.json").read_text("utf8"))
    korean_dlc = int(korean_info["title_id"], 16)
    product = korean_info["contents"]["0"]["product_code"].encode("ascii")
    certs, ticket, tmd, apps = _read_cia(source_cia(roots[DONOR, "dlc"]), work / "donor")
    # 엇갈림 배틀(콘텐츠 1)에 정발 한국판의 한국풍 병사·UI 그림을 합친다.
    late_romfs = roots[DONOR, "dlc"] / "content1/romfs"
    files, merged = korean_region_files(late_romfs, roots["kor", "dlc"] / "content1/romfs")
    rebuild_cfa(apps[1], late_romfs, files, work / "content1")
    # 콘텐츠 0은 정발 한국판 것을 바탕으로 한다.
    _, _, _, korean_apps = _read_cia(source_cia(roots["kor", "dlc"]), work / "korean", {0})
    parts = ncch_parts(tool, korean_apps[0], work / "content0")
    tree = work / "content0/romfs-tree"
    donor_root = roots[DONOR, "dlc"] / "romfs"
    shutil.copytree(roots["kor", "dlc"] / "romfs", tree)
    archive = next(donor_root.glob("ContentInfoArchive_*.bin")).read_bytes()
    (tree / "ContentInfoArchive_KOR_ko.bin").write_bytes(content_info_archive(archive))
    shutil.copyfile(donor_root / "MetaDataContentHeader.bin", tree / "MetaDataContentHeader.bin")
    build_romfs(tool, tree, parts["romfs"])
    assemble_ncch(tool, "cfa", apps[0], {k: v for k, v in parts.items() if k in ("header", "exefs", "romfs")})
    for path in apps.values():
        set_ncch_identity(path, korean_dlc, product)
    retitle(tmd, ticket, korean_dlc, struct.unpack_from(">H", tmd, 0x1DC)[0])
    for index, path in apps.items():
        set_content(tmd, index, path)
    return certs, ticket, tmd, apps, {"title_id": f"{korean_dlc:016X}", "contents": len(apps),
                                      "korean_battle_art": merged}


def stage_azahar_dlc(roots, out):
    """Azahar용 한국판 ID DLC: SD의 title/<상위>/<하위>/content/00000000.tmd와
    content/00000000/<콘텐츠 ID>.app(복호화된 NCCH). Azahar는 서명을 검사하지 않는다."""
    from k3ee.plaza_cia import tmd_chunks

    work = out.parent / "dlc-work"
    _, _, tmd, apps, report = prepare_dlc(roots, work)
    korean_dlc = int(report["title_id"], 16)
    title = out / f"{korean_dlc >> 32:08x}" / f"{korean_dlc & 0xFFFFFFFF:08x}" / "content"
    (title / "00000000").mkdir(parents=True)
    for chunk in tmd_chunks(tmd):
        shutil.move(apps[chunk["index"]], title / "00000000" / f"{chunk['id']:08x}.app")
    (title / "00000000.tmd").write_bytes(tmd)
    shutil.rmtree(work)
    return report


UPDATE_VERSION = 14464   # 일본판 후기 업데이트와 같은 번호. 정발 v9216보다 커서 업데이트로 설치된다.


def stage_cia(roots, out):
    """실기 설치용 CIA 두 개: 업데이트(0004000E00027800)와 DLC(0004008C00027800).

    업데이트는 정발 한국판 v9 업데이트의 NCCH 머리·로고·평문 영역에 이 빌드의 실행 헤더·코드·
    RomFS와 정발 아이콘(SMDH)을 넣는다. 코드는 압축하지 않으므로 실행 헤더의 압축 표시를 끈다.
    일본판 후기 업데이트의 두 번째 콘텐츠(일본어 전자 설명서)는 정발 업데이트에 없어 넣지 않는다.
    """
    from k3ee.plaza_cia import (assemble_ncch, build_exefs, build_romfs, keep_contents, ncch_parts,
                                retitle, set_content, write_cia)

    tool = ROOT / "tools/3dstool/3dstool.exe"
    work = out / "cia-work"
    report = {}
    certs, ticket, tmd, apps = _read_cia(source_cia(roots["kor", "update"]), work / "update", {0})
    parts = ncch_parts(tool, apps[0], work / "update/parts")
    exheader = bytearray((out / "runtime-work/exheader.bin").read_bytes())
    exheader[0x0D] &= ~0x01          # .code 압축 표시
    parts["exh"].write_bytes(exheader)
    icon = (roots["kor", "update"] / "exefs/icon.bin").read_bytes()
    parts["exefs"].write_bytes(build_exefs([(".code", (out / "runtime-work/code.bin").read_bytes()), ("icon", icon)]))
    build_romfs(tool, out / "romfs", parts["romfs"])
    program = work / "update/plaza-update.cxi"
    assemble_ncch(tool, "cxi", program, parts)
    tmd = keep_contents(tmd, {0})
    update_id = int(json.loads((roots["kor", "update"] / "info.json").read_text("utf8"))["title_id"], 16)
    retitle(tmd, ticket, update_id, UPDATE_VERSION)
    set_content(tmd, 0, program)
    report["update"] = write_cia(out / "cia/plaza-update-kor.cia", certs, bytes(ticket), bytes(tmd), {0: program})
    certs, ticket, tmd, apps, report["dlc_contents"] = prepare_dlc(roots, work / "dlc")
    report["dlc"] = write_cia(out / "cia/plaza-dlc-kor.cia", certs, bytes(ticket), bytes(tmd), apps)
    shutil.rmtree(work)
    return report


def rebuild_cfa(path, romfs_dir, replacements, work):
    """복호화된 CFA(RomFS만 있는 콘텐츠)의 RomFS를 파일 몇 개를 바꿔 다시 만든다(3dstool)."""
    import subprocess

    tool = ROOT / "tools/3dstool/3dstool.exe"
    if work.exists():
        shutil.rmtree(work)
    tree = work / "romfs"
    shutil.copytree(romfs_dir, tree)
    for rel, data in replacements.items():
        (tree / rel).write_bytes(data)
    (work / "header.bin").write_bytes(path.read_bytes()[:0x200])
    subprocess.run([str(tool), "-ctf", "romfs", str(work / "romfs.bin"), "--romfs-dir", str(tree)],
                   check=True, capture_output=True)
    subprocess.run([str(tool), "-ctf", "cfa", str(work / "out.cfa"), "--header", str(work / "header.bin"),
                    "--romfs", str(work / "romfs.bin"), "--not-encrypt"], check=True, capture_output=True)
    shutil.copyfile(work / "out.cfa", path)
    shutil.rmtree(work)


def message_dir(roots, region):
    return roots[region, "update"] / "romfs/message" / LANG_DIR[region] / "message"


def build(out, *, azahar_mod=False, cia=False):
    roots = inputs()
    modules = merge_dlc(roots, out)
    ko = message_dir(roots, "kor")
    donor_dir = message_dir(roots, DONOR)
    compare_dir = message_dir(roots, COMPARE)
    working = out / "romfs/message/KR_Hangeul/message"
    shutil.copytree(ko, working)
    exchange = stage_update(roots, out)
    runtime = stage_runtime(roots, out)
    for filename, width in (("meet.bmss", 13), ("meet.bmsc", 5)):
        donor = (donor_dir / filename).read_bytes()
        korean = (ko / filename).read_bytes()
        if width == 13:
            donor, korean = korean_styles(donor), korean_styles(korean)
        merged, _ = merge_table(korean, donor, width)
        (working / filename).write_bytes(merged)
    summary = {}
    pending = []
    for file in sorted(donor_dir.rglob("*.bmsm")):
        rel = file.relative_to(donor_dir)
        src = file.read_bytes()
        source_rows = messages(src)
        ids = row_ids(source_rows)
        # 번역은 일본어 원문을 옮기되 제어 표시는 미국판 행에 맞춘 곳이 있다. 두 지역은 같은
        # 실행 코드이므로 어느 쪽 표시든 채워진다.
        compare_rows = messages((compare_dir / rel).read_bytes())
        if [m.key for m in compare_rows] != [m.key for m in source_rows]:
            raise ValueError(f"{DONOR}·{COMPARE} 행 키가 다름: {rel}")
        alternatives = dict(zip(ids, (m.text for m in compare_rows)))
        dictionary = load_translations(file.stem)
        unknown = set(dictionary) - set(ids)
        if unknown:
            raise ValueError(f"원본에 없는 행 키: {rel} {sorted(unknown)[:5]}")
        localized, count = localize(src, dictionary, alternatives=alternatives)
        if (ko / rel).exists():
            korean = messages((ko / rel).read_bytes())
            added_ids = new_rows(korean, source_rows)
            rebuilt, added = merge_table((ko / rel).read_bytes(), localized, 6, wide_text=True)
            if len(added_ids) != added:
                raise ValueError(f"병합 행 수 불일치: {rel}")
            wanted = added_ids
            summary[rel.as_posix()] = {"source": f"kor+{DONOR}", "rows": len(korean), "added": added,
                                       "translated": len(wanted & set(dictionary))}
        else:
            rebuilt = localized
            wanted = set(ids)
            summary[rel.as_posix()] = {"source": DONOR, "rows": len(source_rows), "translated": count}
        dest = working / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(rebuilt)
        pending.extend({"file": rel.as_posix(), "key": row_id, "source": m.text}
                       for m, row_id in zip(source_rows, ids)
                       if row_id in wanted and row_id not in dictionary and translatable(m.text))
    fonts = extend_fonts(out / "romfs", working, roots["kor", "update"] / "romfs/font/LA4")
    provenance = {}
    for (region, kind), root in roots.items():
        info = json.loads((root / "info.json").read_text("utf8"))
        provenance[f"{region}/{kind}"] = {k: info[k] for k in ("title_id", "title_version", "source_sha256")}
    inventory = {"inputs": provenance, "donor": DONOR, "runtime": runtime,
                 "modules": modules, "exchange": exchange, "fonts": fonts, "messages": summary}
    for name, value in [("inventory", inventory), ("pending", pending)]:
        (out / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf8")
    if azahar_mod:
        update = provenance["kor/update"]["title_id"]
        # Azahar의 업데이트 모드 키는 업데이트 분류 비트를 제거한 NCCH ID다.
        mod_id = int(update, 16) & ~0x0000000E00000000
        dest = out / "azahar/load/mods" / f"{mod_id:016X}"
        shutil.copytree(out / "runtime-work", dest)
        shutil.copytree(out / "romfs", dest / "romfs")
        # LayeredFS는 덮어쓰기만 하고 하위 폴더 파일은 지울 수 없다(Azahar의 .stub는 최상위만).
        # 설치된 정발 업데이트의 region_kor 파일은 후기 코드가 region_common보다 먼저 읽으므로,
        # 후기판 region_common의 같은 파일로 덮는다. 실기용 CIA는 RomFS를 통째로 담아 필요 없다.
        base = roots["kor", "update"] / "romfs"
        shadowed = []
        for path in base.rglob("*"):
            rel = path.relative_to(base)
            if not path.is_file() or (out / "romfs" / rel).exists() or rel.parts[0] != "region_kor":
                continue
            late = out / "romfs/region_common" / Path(*rel.parts[1:]).relative_to("common")
            if late.exists():
                target = dest / "romfs" / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(late, target)
                shadowed.append(rel.as_posix())
        (out / "azahar/shadowed.json").write_text(json.dumps(shadowed, indent=1), "utf8")
        stage_azahar_dlc(roots, out / "azahar/dlc")
    if cia:
        report = stage_cia(roots, out)
        (out / "cia/report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=BUILD / "plaza")
    parser.add_argument("--azahar-mod", action="store_true", help="Azahar의 load/mods 경로도 생성")
    parser.add_argument("--cia", action="store_true", help="실기 설치용 업데이트·DLC CIA도 생성(Luma 서명 패치 필요)")
    args = parser.parse_args()
    target = args.out
    if target.exists():
        parser.error("이미 있는 작업 폴더입니다. --out으로 새 경로를 지정하세요.")
    from tempfile import TemporaryDirectory

    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "stage"
        build(stage, azahar_mod=args.azahar_mod, cia=args.cia)
        stage.rename(target)
    print(target)
