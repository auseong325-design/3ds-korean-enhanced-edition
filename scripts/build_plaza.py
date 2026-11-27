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
from k3ee.plaza import CONTROL, gfa_members, localize, merge_table, messages, row_ids, static_particles, table_records, translatable
from k3ee.plaza_font import extend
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


def korean_styles(data):
    # 지역판 폰트 파일은 동일한 용도(일반, 자막, 배틀 자막)별로 대응시킨다.
    def font_path(match):
        path = match.group()
        if b"\\KR_" in path:
            return path
        if b"\\A4\\" in path:
            dest = rb"\font\A4\cbf_ko-Hang-KR.bcfnt"
        elif b"mgBtl_telop" in path:
            dest = rb"\font\LA4\KR_mgBtl_telop_font.bcfnt"
        elif b"telop" in path:
            dest = rb"\font\LA4\KR_telop_font_00.bcfnt"
        else:
            dest = rb"\font\LA4\KR_cbf_std_edge.bcfnt"
        return dest + bytes((len(path) - len(dest)) % 4)

    return re.sub(rb"\\font\\[^\x00]+?\.bcfnt", font_path, data)


def stage_runtime(roots, out):
    # PC 작업용. 한국 타이틀과 저장소 식별자는 원본에 두고 코드 배치만 이식한다.
    korean, donor = (roots[r, "update"] for r in ("kor", "usa"))
    header = bytearray((korean / "exheader.bin").read_bytes()[:0x400])
    source = (donor / "exheader.bin").read_bytes()
    code = (donor / "exefs/code.bin").read_bytes()
    pages = sum(struct.unpack_from("<I", source, start + 4)[0] for start in (16, 32, 48))
    if len(code) != pages * 4096 or source[:8] != header[:8]:
        raise ValueError("광장 코드 배치 불일치")
    header[0x10:0x40] = source[0x10:0x40]
    dest = out / "runtime-work"
    dest.mkdir()
    (dest / "exheader.bin").write_bytes(header)
    (dest / "code.bin").write_bytes(code)


def stage_update(roots, out):
    """후기 실행부용 업데이트 RomFS와 4지역 교환 목록을 구성한다."""
    romfs = out / "romfs"
    for region in ("kor", "usa"):
        source = roots[region, "update"] / "romfs"
        for entry in source.iterdir():
            if entry.name == "message":
                continue
            dest = romfs / entry.name
            if entry.is_dir():
                shutil.copytree(entry, dest, dirs_exist_ok=True)
            else:
                shutil.copyfile(entry, dest)
    font_title = next(
        title for title in load_catalog()["titles"] if title["name"] == "Shared font (KOR)"
    )
    font_name = "cbf_ko-Hang-KR.bcfnt"
    font_inputs = list(EXTRACTED.glob(f"*/{font_title['id']}_v*/romfs/{font_name}.lz"))
    if not font_inputs:
        raise FileNotFoundError("한국 공유 글꼴이 없습니다. fetch_nus.py --group fonts를 실행하세요.")
    font_source = max(font_inputs, key=lambda path: int(path.parents[1].name.rsplit("_v", 1)[1]))
    font = decompress(font_source.read_bytes())
    if not font.startswith(b"CFNT"):
        raise ValueError("한국 공유 글꼴 형식 불일치")
    font_dir = romfs / "font/A4"
    font_dir.mkdir(parents=True, exist_ok=True)
    (font_dir / font_name).write_bytes(font)
    rel = Path("param/csv/exchangeCap.csv")
    def labels(path):
        rows = csv.reader(path.read_text("cp932").splitlines())
        return {row[0] for row in rows if row and row[0] and not row[0].startswith("#")}

    selected = labels(romfs / rel)
    by_region = {region: labels(roots[region, "update"] / "romfs" / rel) for region in REGIONS}
    if selected != set.union(*by_region.values()):
        raise ValueError("후기 교환 목록에 지역 한정 항목이 누락됨")
    return {"counts": {region: len(items) for region, items in by_region.items()},
            "added_to_kor": sorted(selected - by_region["kor"])}


def extend_fonts(romfs, working):
    """완성된 한국어 문구가 쓰는 글자를 스타일이 가리키는 테두리 글꼴마다 모아 빠진 글자를 채운다.

    이름·항목 같은 짧은 문구는 다른 스타일의 대사에 끼워 넣어 표시될 수 있으므로
    그 파일이 쓰는 모든 테두리 글꼴에 넣는다.
    """
    font_dir = romfs / "font/LA4"
    style_font = {}
    for key, record in table_records((working / "meet.bmss").read_bytes(), 13):
        path = next((f for f in record.split(bytes(1)) if f.endswith(b".bcfnt")), b"").decode("ascii")
        style_font[key] = path.rsplit(chr(92), 1)[-1]
    targets = sorted(p.name for p in font_dir.glob("KR_*.bcfnt"))
    wanted = {name: set() for name in targets}
    for file in sorted(working.rglob("*.bmsm")):
        used, shared = set(), set()
        for m in messages(file.read_bytes()):
            chars = {ord(c) for c in CONTROL.sub("", m.text) if c > " "} | {
                ord(c) for c in m.text if "\ue000" <= c <= "\uf8ff"}
            font = style_font.get(m.style)
            fonts = [font] if font in wanted else ([] if font else targets)
            for name in fonts:
                wanted[name] |= chars
            used.update(fonts)
            if len(m.text) <= 16 and "\r" not in m.text:
                shared |= chars
        for name in used:
            wanted[name] |= shared
    system = bcfnt.parse((romfs / "font/A4/cbf_ko-Hang-KR.bcfnt").read_bytes())
    report = {}
    for name in targets:
        data, report[name] = extend((font_dir / name).read_bytes(), system, wanted[name])
        (font_dir / name).write_bytes(data)
        report[name]["bytes"] = len(data)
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


def build(out, *, azahar_mod=False):
    roots = inputs()
    modules = merge_dlc(roots, out)
    ko = roots["kor", "update"] / "romfs/message/KR_Hangeul/message"
    en = roots["usa", "update"] / "romfs/message/US_English/message"
    working = out / "romfs/message/KR_Hangeul/message"
    shutil.copytree(ko, working)
    exchange = stage_update(roots, out)
    stage_runtime(roots, out)
    for filename, width in (("meet.bmss", 13), ("meet.bmsc", 5)):
        donor = (en / filename).read_bytes()
        if width == 13:
            donor = korean_styles(donor)
        merged, _ = merge_table((ko / filename).read_bytes(), donor, width)
        (working / filename).write_bytes(merged)
    summary = {}
    pending = []
    for file in sorted(en.rglob("*.bmsm")):
        rel = file.relative_to(en)
        src = file.read_bytes()
        english = messages(src)
        ids = row_ids(english)
        dictionary = load_translations(file.stem)
        unknown = set(dictionary) - set(ids)
        if unknown:
            raise ValueError(f"원본에 없는 행 키: {rel} {sorted(unknown)[:5]}")
        localized, count = localize(src, dictionary)
        if (ko / rel).exists():
            korean = messages((ko / rel).read_bytes())
            added_ids = new_rows(korean, english)
            rebuilt, added = merge_table((ko / rel).read_bytes(), localized, 6, wide_text=True)
            if len(added_ids) != added:
                raise ValueError(f"병합 행 수 불일치: {rel}")
            wanted = added_ids
            summary[rel.as_posix()] = {"source": "kor+usa", "rows": len(korean), "added": added,
                                       "translated": len(wanted & set(dictionary))}
        else:
            rebuilt = localized
            wanted = set(ids)
            summary[rel.as_posix()] = {"source": "usa", "rows": len(english), "translated": count}
        # 정발 행의 조사 선택 표시는 후기 실행 코드가 처리하지 못하므로 병기 표기로 바꾼다.
        rebuilt, particles = static_particles(rebuilt)
        if particles:
            summary[rel.as_posix()]["particles"] = particles
        dest = working / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(rebuilt)
        pending.extend({"file": rel.as_posix(), "key": row_id, "source": m.text}
                       for m, row_id in zip(english, ids)
                       if row_id in wanted and row_id not in dictionary and translatable(m.text))
    fonts = extend_fonts(out / "romfs", working)
    provenance = {}
    for (region, kind), root in roots.items():
        info = json.loads((root / "info.json").read_text("utf8"))
        provenance[f"{region}/{kind}"] = {k: info[k] for k in ("title_id", "title_version", "source_sha256")}
    for name, value in [("inventory", {"inputs": provenance, "modules": modules, "exchange": exchange, "fonts": fonts, "messages": summary}),
                        ("pending", pending)]:
        (out / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf8")
    if azahar_mod:
        update = provenance["kor/update"]["title_id"]
        # Azahar의 업데이트 모드 키는 업데이트 분류 비트를 제거한 NCCH ID다.
        mod_id = int(update, 16) & ~0x0000000E00000000
        dest = out / "azahar/load/mods" / f"{mod_id:016X}"
        shutil.copytree(out / "runtime-work", dest)
        shutil.copytree(out / "romfs", dest / "romfs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=BUILD / "plaza")
    parser.add_argument("--azahar-mod", action="store_true", help="Azahar의 load/mods 경로도 생성")
    args = parser.parse_args()
    target = args.out
    if target.exists():
        parser.error("이미 있는 작업 폴더입니다. --out으로 새 경로를 지정하세요.")
    from tempfile import TemporaryDirectory

    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "stage"
        build(stage, azahar_mod=args.azahar_mod)
        stage.rename(target)
    print(target)
