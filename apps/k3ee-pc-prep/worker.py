"""Prepare the files consumed by the 3DS manager, without touching its build tree."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from k3ee import paths
from k3ee.cia import build_cia, parse_tmd_chunks, verify_cia
from k3ee.titles import load_catalog

BUILD = paths.BUILD
WORK = BUILD / "k3ee-pc-prep"
REGIONS = {"kor": "한국", "jpn": "일본", "usa": "미국", "eur": "유럽"}
KEY = "workspace/private/boot9.bin"
CDN_OPTIONS = {
    "account": ("닌텐도 네트워크 ID 설정", ("nnid-settings",)),
    "miiverse": ("미버스", ("olv", "memolib", "solv3")),
    "mcopy": ("microSD 관리", ("mcopy",)),
    "zone": ("닌텐도 존", ("nintendo-zone",)),
}


@dataclass(frozen=True)
class Export:
    source: Path
    folder: str
    label: str
    title: str
    version: int
    sha256: str


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identify(path: Path, *, verify_plain: bool = False) -> tuple[str, int]:
    """Read CIA identity. Use full, streaming content verification for install builds."""
    try:
        with path.open("rb") as stream:
            size, fmt, _, cert, ticket, tmd_size, meta, payload = struct.unpack("<IHHIIIIQ", stream.read(32))
            if size != 0x2020 or fmt or not 0xB04 <= tmd_size <= 0xB04 + 0x30 * 65535:
                raise ValueError
            bitmap = stream.read(0x2000)
            align = lambda n: (n + 63) & ~63
            ticket_offset = align(size) + align(cert)
            tmd_offset = ticket_offset + align(ticket)
            first_content = tmd_offset + align(tmd_size)
            end = first_content + (align(payload) if meta else payload) + meta
            actual_size = os.fstat(stream.fileno()).st_size
            if len(bitmap) != 0x2000 or actual_size < end:
                raise ValueError
            stream.seek(ticket_offset + 0x1DC)
            ticket_id = stream.read(8)
            stream.seek(tmd_offset)
            tmd = stream.read(tmd_size)
            title = tmd[0x18C:0x194]
            if len(tmd) != tmd_size or ticket < 0x1E4 or title != ticket_id:
                raise ValueError
            chunks = parse_tmd_chunks(tmd)
            present = [item for item in chunks if bitmap[item["index"] // 8] & (0x80 >> (item["index"] % 8))]
            if not present or len(present) != len({item["index"] for item in present}):
                raise ValueError
            if verify_plain:
                if (len(present) != len(chunks) or sum(c["size"] for c in chunks) != payload
                        or end != actual_size or sum(byte.bit_count() for byte in bitmap) != len(chunks)):
                    raise ValueError
                stream.seek(first_content)
                for item in present:
                    if item["type"] & 1:
                        raise ValueError
                    remaining = item["size"]
                    hashed = hashlib.sha256()
                    while remaining:
                        data = stream.read(min(remaining, 1 << 20))
                        if not data:
                            raise ValueError
                        hashed.update(data)
                        remaining -= len(data)
                    if hashed.digest() != item["sha256"]:
                        raise ValueError
            return title.hex().upper(), struct.unpack_from(">H", tmd, 0x1DC)[0]
    except (ValueError, struct.error) as exc:
        raise ValueError(f"CIA 구조 또는 콘텐츠 해시를 확인할 수 없습니다. {path.name}") from exc


def feature(mode: str) -> dict:
    config = read_json(paths.CONFIGS / "features.json")
    return next(item for item in config["cia_features"] if item["id"] == mode)


def need_key() -> None:
    if paths.ensure_boot9() is None:
        raise ValueError(f"원본을 처리하려면 본체에서 덤프한 키가 필요합니다. {KEY}")


def known_builds(spec: dict, generated: dict[str, Path] | None = None) -> list[Export]:
    exports = []
    for entry in spec["install"]:
        reference = BUILD / entry["build_path"]
        source = reference if generated is None else generated[entry["title_id"]]
        if not source.is_file():
            raise ValueError(f"현재 작업본의 {entry['label']} CIA가 없습니다. {source.name}")
        title, version = identify(source, verify_plain=True)
        if title != entry["title_id"]:
            raise ValueError(f"{entry['label']} 타이틀 ID가 관리 앱 설정과 다릅니다.")
        sha = digest(source)
        if generated is not None and reference.is_file():
            _, known_version = identify(reference)
            if version != known_version or sha != digest(reference):
                raise ValueError(f"{entry['label']} 재생성 결과가 관리 앱의 등록 빌드와 다릅니다. "
                                 f"빌드 입력과 도구를 확인하거나 ‘현재 빌드 사용’을 선택하세요.\n생성본: {source}")
        elif generated is not None:
            print(f"등록 빌드 없음  {entry['label']} · 현재 관리 앱에 담긴 전체 파일 해시와는 대조하지 못했습니다.")
        print(f"확인 완료  {entry['label']} · v{version}\n  SHA-256 {sha}")
        exports.append(Export(source, entry["sd_dir"], entry["label"], title, version, sha))
    return exports


def cia_inputs(folder: Path, required: list[tuple[str, int, str]], optional_title: str | None = None) -> dict[tuple[str, int], Path]:
    if not folder.is_dir():
        raise ValueError("원본 CIA가 담긴 폴더를 선택하세요.")
    expected = {(title, version): label for title, version, label in required}
    found = {}
    for path in sorted(folder.glob("*.cia")):
        if not path.is_file():
            continue
        try:
            key = identify(path)
        except ValueError:
            continue
        if key in expected or key[0] == optional_title:
            if key in found and digest(found[key]) != digest(path):
                raise ValueError(f"같은 버전의 입력이 두 개 있습니다. {expected.get(key, key[0])} v{key[1]}")
            found[key] = path
    missing = [f"  {label} · {title} v{version}" for (title, version), label in expected.items() if (title, version) not in found]
    if missing:
        raise ValueError("원본 폴더에서 다음 파일을 찾지 못했습니다.\n" + "\n".join(missing))
    return found


def source_requirements(mode: str) -> tuple[list[tuple[str, int, str]], str | None]:
    catalog = load_catalog()["titles"]
    if mode == "plaza":
        entries = [t for t in catalog if t["name"] == "StreetPass Mii Plaza" and t["kind"] in {"update", "dlc"}]
        return [(t["id"], t["input_version"], f"{REGIONS[t['region']]}판 {'업데이트' if t['kind'] == 'update' else 'DLC'}")
                for t in entries], None
    entries = [t for t in catalog if t["name"] == "Nintendo Badge Arcade" and t["region"] == "usa"]
    update = next(t for t in entries if t["kind"] == "eshop-update")
    base = next(t for t in entries if t["kind"] == "eshop-app")
    configured = read_json(ROOT / "modules/badge-arcade/module.json")
    return [(update["id"], configured["version"], "미국판 업데이트")], base["id"]


def shutter_sources(extracted: Path) -> list[Path]:
    return [source for item in load_catalog()["titles"]
            if item["name"] == "Nintendo Badge Arcade" and item["kind"] == "eshop-app" and item["region"] in {"jpn", "usa"}
            for source in (extracted / item["region"]).glob(f"{item['id']}_v*/romfs/region_common/model/CrSt.bch.szs")]


def cdn_selection(options: list[str]) -> dict[str, list[str]]:
    ids = {}
    for option in options:
        label, names = CDN_OPTIONS[option]
        for name in names:
            module = read_json(ROOT / "modules" / name / "module.json")
            for title in module.get("installs", []):
                if label not in ids.setdefault(title.upper(), []):
                    ids[title.upper()].append(label)
    return ids


def cdn_cache(root: Path, title: str, wanted_version: int | None) -> tuple[Path, int] | None:
    candidates = []
    for folder in (root / "nus").glob(f"{title}_v*"):
        version = folder.name.rsplit("_v", 1)[1]
        if not version.isdigit() or (wanted_version is not None and int(version) != wanted_version):
            continue
        try:
            raw = (folder / "tmd").read_bytes()
            chunks = parse_tmd_chunks(raw)
            if (raw[0x18C:0x194].hex().upper() != title or struct.unpack_from(">H", raw, 0x1DC)[0] != int(version)
                    or not (folder / "cetk").is_file() or not chunks
                    or any((folder / f"{c['id']:08x}").stat().st_size != c["size"] for c in chunks)):
                continue
            candidates.append((int(version), folder))
        except (OSError, struct.error):
            continue
    if not candidates:
        return None
    version, folder = max(candidates)
    return folder, version


def manager_cdn_index() -> dict[str, tuple[int, dict[str, tuple[int, str]]]]:
    index = ROOT / "apps/k3ee-manager/romfs/pkg/index.txt"
    if not index.is_file():
        return {}
    titles = {}
    files = None
    for row in index.read_text(encoding="utf-8").splitlines():
        columns = row.split()
        if not columns:
            continue
        if columns[0] == "T" and len(columns) >= 5:
            files = {}
            titles[columns[1]] = int(columns[2]), files
        elif files is not None and columns[0] == "t" and len(columns) == 5:
            files["tmd"] = int(columns[1]), columns[2]
            files["cetk"] = int(columns[3]), columns[4]
        elif files is not None and columns[0] == "c" and len(columns) == 5:
            files[columns[1]] = int(columns[3]), columns[4]
        else:
            files = None
    return titles


def official_sources(run: Path, options: list[str], download: bool) -> dict[str, tuple[Path, int]]:
    ids = cdn_selection(options)
    versions = {title: version for title, (version, _) in manager_cdn_index().items()}
    result = {}
    missing = []
    for title in ids:
        version = versions.get(title)
        available = cdn_cache(paths.DUMPS, title, version)
        if available is None and download:
            from scripts import fetch_nus

            # The canonical tool downloads into this job only. Leave the shared cache alone.
            fetch_nus.DUMPS = run / "download"
            print(f"닌텐도 CDN에서 받는 중  {', '.join(ids[title])} · {title}")
            if fetch_nus.fetch(title, version, extract=False, force=False):
                available = cdn_cache(fetch_nus.DUMPS, title, version)
        if available is not None:
            result[title] = available
        else:
            missing.append(f"  {title} · {', '.join(ids[title])}")
    if missing:
        raise ValueError("다음 닌텐도 CDN 원본을 준비하지 못했습니다.\n" + "\n".join(missing))
    return result


def official_build(run: Path, options: list[str] | None = None, download: bool = False) -> list[Export]:
    need_key()
    sources = official_sources(run, options or list(CDN_OPTIONS), download)
    known = manager_cdn_index()
    exports = []
    for title, (origin, version) in sources.items():
        if title in known:
            expected_version, files = known[title]
            if (version != expected_version or any((origin / name).stat().st_size != size
                    or digest(origin / name) != sha for name, (size, sha) in files.items())):
                raise ValueError(f"관리 앱이 기대하는 CDN 원본과 다릅니다. {title} v{version}")
        destination = run / f"{title}_v{version}.cia"
        build_cia(origin, destination)
        problems = verify_cia(destination)
        if identify(destination) != (title, version) or problems:
            raise ValueError(f"CDN 원본 검증 실패 · {title} v{version}\n" + "\n".join(problems))
        print(f"확인 완료  {title} v{version} · CDN 콘텐츠 해시 일치")
        exports.append(Export(destination, "cias/k3ee", "순정 타이틀", title, version, digest(destination)))
    return exports


def reject_link(path: Path) -> None:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError(f"링크로 연결된 위치입니다. 실제 SD 또는 일반 폴더를 선택하세요. {path}")


def export_files(root: Path, exports: list[Export]) -> int:
    """Preflight the folders the manager scans and publish verified copies without overwrites."""
    if not root.is_dir():
        raise ValueError("내보낼 위치에 이미 있는 폴더나 SD 드라이브를 선택하세요.")
    for ancestor in (*reversed(root.parents), root):
        reject_link(ancestor)
    root = root.resolve(strict=True)
    if root.is_relative_to(paths.PRIVATE.resolve()):
        raise ValueError("키와 본체 고유 자료 폴더는 출력 위치로 쓸 수 없습니다.")
    pending = []
    scanned = {}
    for item in exports:
        rel = Path(item.folder)
        if rel.is_absolute() or rel.drive or not rel.parts or rel.parts[0] != "cias" or ".." in rel.parts:
            raise ValueError(f"관리 앱에 등록된 SD 경로를 확인하세요. {item.folder}")
        folder = root
        for part in rel.parts:
            folder /= part
            if os.path.lexists(folder):
                reject_link(folder)
                if not folder.is_dir():
                    raise ValueError(f"폴더가 필요한 위치에 파일이 있습니다. {folder}")
        destination = folder / item.source.name
        if folder not in scanned:
            scanned[folder] = []
            for other in sorted(folder.glob("*.cia")):
                reject_link(other)
                if other.is_file():
                    try:
                        found_title, _ = identify(other)
                    except ValueError:
                        found_title = None
                    scanned[folder].append((other, found_title))
        matches = [p for p, title in scanned[folder] if title == item.title or p == destination]
        if matches:
            if len(matches) != 1 or digest(matches[0]) != item.sha256:
                raise ValueError(f"같은 타이틀 또는 이름의 CIA가 이미 있습니다.\n  {matches[0]}\n"
                                 "기존 파일을 따로 보관한 뒤 다시 시도하세요.")
            print(f"이미 준비됨  {matches[0].relative_to(root)}")
        else:
            pending.append((item, destination))
    required_bytes = sum(item.source.stat().st_size for item, _ in pending)
    if required_bytes > shutil.disk_usage(root).free:
        raise ValueError(f"내보낼 공간이 부족합니다. 필요한 용량 {required_bytes / (1024 ** 2):,.1f} MiB")
    if not pending:
        return 0
    published = []
    try:
        with tempfile.TemporaryDirectory(prefix=".k3ee-prep-", dir=root) as tmp:
            staging = Path(tmp)
            for i, (item, _) in enumerate(pending):
                copied = staging / str(i)
                shutil.copyfile(item.source, copied)
                if digest(copied) != item.sha256:
                    raise OSError(f"복사한 파일의 SHA-256이 다릅니다. {item.source.name}")
            for i, (_, destination) in enumerate(pending):
                destination.parent.mkdir(parents=True, exist_ok=True)
                source = staging / str(i)
                if os.name == "nt":
                    source.rename(destination)  # Windows rename refuses to replace a destination.
                else:
                    os.link(source, destination)
                published.append(destination)
                print(f"준비 완료  {destination.relative_to(root)}")
    except Exception:
        for destination in reversed(published):
            destination.unlink(missing_ok=True)
        raise
    return len(pending)


def rollback_files(spec: dict, originals: Path) -> list[Export]:
    entries = spec.get("rollback", [])
    required = [(item["title_id"], item["version"], item["label"]) for item in entries]
    inputs = cia_inputs(originals, required)
    exports = []
    for item in entries:
        title, version = item["title_id"], item["version"]
        source = inputs[title, version]
        reference = paths.EXTRACTED / "kor" / f"{title}_v{version}" / "info.json"
        sha = digest(source)
        if reference.is_file() and read_json(reference).get("source_sha256") == sha:
            print(f"원복 파일 확인  {item['label']} · v{version} · 원본 해시 일치")
        else:
            need_key()
            failures = verify_cia(source)
            if failures:
                raise ValueError(f"원복 파일 검증 실패 · {item['label']}\n" + "\n".join(failures))
            print(f"원복 파일 확인  {item['label']} · v{version} · 콘텐츠 해시 일치")
        exports.append(Export(source, item["sd_dir"], item["label"], title, version, sha))
    return exports


def rebuild(mode: str, spec: dict, folder: Path, run: Path) -> list[Export]:
    need_key()
    catalog = load_catalog()["titles"]
    required, optional_title = source_requirements(mode)
    if mode == "plaza":
        entries = [t for t in catalog if t["name"] == "StreetPass Mii Plaza" and t["kind"] in {"update", "dlc"}]
        tools = (ROOT / "tools/3dstool/3dstool.exe",)
    else:
        entries = [t for t in catalog if t["name"] == "Nintendo Badge Arcade" and t["region"] == "usa"]
        base = next(t for t in entries if t["kind"] == "eshop-app")
        tools = (ROOT / "tools/3dstool/3dstool.exe", ROOT / "tools/armips/armips.exe")
    for tool in tools:
        if not tool.is_file():
            raise ValueError(f"빌드 도구가 없습니다. {tool.name} · scripts/setup_tools.py로 준비하세요.")
    inputs = cia_inputs(folder, required, optional_title)
    source_extracted = paths.EXTRACTED
    extractions = run / "extracted"
    paths.EXTRACTED = extractions
    paths.BUILD = run / "build"
    os.environ["PLAZA_CIA_DIR"] = str(folder)
    os.environ["K3EE_CIA_DIR"] = str(folder)
    from k3ee.extract import extract

    for title, version, label in required:
        region = next(t["region"] for t in entries if t["id"] == title)
        print(f"원본 풀기  {label} · v{version}")
        info = extract(inputs[title, version], extractions / region / f"{title}_v{version}")
        if (info["title_id"].upper(), info["title_version"]) != (title, version):
            raise ValueError(f"압축 해제 결과가 입력과 다릅니다. {label}")

    if mode == "plaza":
        from k3ee.plaza_manual import KOREAN_FONT, SOURCES

        for title, version, rel in (SOURCES["donor_base"], SOURCES["korean_base"], KOREAN_FONT):
            region = next(t["region"] for t in catalog if t["id"] == title)
            name = f"{title}_v{version}"
            origin = source_extracted / region / name / rel
            target = extractions / region / name / rel
            if not origin.is_file():
                donor = paths.DUMPS / "nus" / name
                if not donor.is_dir():
                    raise ValueError(f"설명서에 필요한 CDN 원본이 없습니다. {name} · scripts/fetch_nus.py로 준비하세요.")
                cia = run / f"{name}.cia"
                build_cia(donor, cia)
                if identify(cia) != (title, version) or verify_cia(cia):
                    raise ValueError(f"설명서에 필요한 CDN 원본 검증 실패 · {name}")
                extract(cia, extractions / region / name)
                if not target.is_file():
                    raise ValueError(f"설명서 빌드에 필요한 순정 리소스가 없습니다. {name}/{rel}")
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(origin, target)
        from scripts import build_plaza, build_plaza_manual

        compiled = paths.BUILD / "plaza"
        print("후기 버전 빌드 중 · 업데이트와 추가 콘텐츠를 재구성합니다.")
        build_plaza.build(compiled, cia=True)
        update_path = compiled / "cia/plaza-update-kor.cia"
        sys.argv = ["build_plaza_manual.py", "--cia", "--update", str(update_path)]
        if build_plaza_manual.main():
            raise ValueError("광장 전자 설명서 검증에 실패했습니다.")
        results = [build_plaza_manual.OUT / "cia/plaza-update-kor.cia", compiled / "cia/plaza-dlc-kor.cia"]
    else:
        supplied = [(version, path) for (title, version), path in inputs.items() if title == base["id"]]
        if supplied:
            version, path = max(supplied)
            print(f"원본 풀기  미국판 본편 · v{version}")
            extract(path, extractions / "usa" / f"{base['id']}_v{version}")
        else:
            # Preserve the vendor builder's reference order for existing workspaces.
            for origin in shutter_sources(source_extracted):
                target = extractions / origin.relative_to(source_extracted)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(origin, target)
        from scripts import build_badge_arcade_cia

        if build_badge_arcade_cia.shutter_reference() is None:
            raise ValueError("풀어 둔 미국판 또는 일본판 본편의 셔터 리소스가 필요합니다. CrSt.bch.szs")
        print("배지 뽑기 센터 빌드 중 · 한국어 문구와 그림을 재구성합니다.")
        results = [Path(build_badge_arcade_cia.build()["path"])]
    return known_builds(spec, {identify(path)[0]: path for path in results})


def stage_inputs(listing: Path, run: Path) -> Path:
    originals = run / "originals"
    originals.mkdir()
    for index, name in enumerate(json.loads(listing.read_text(encoding="utf-8"))):
        source = Path(name)
        target = originals / f"input-{index}.cia"
        reject_link(source)
        try:
            os.link(source, target)
        except OSError:
            shutil.copyfile(source, target)
    return originals


def main() -> int:
    parser = argparse.ArgumentParser(description="3DS 한국판 설치 파일 준비")
    parser.add_argument("task", choices=("plaza", "badge-arcade", "system"))
    parser.add_argument("--mode", choices=("known", "rebuild"), default="known")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--source", type=Path)
    group.add_argument("--inputs", type=Path, help="선택한 원본 CIA들의 JSON 경로 목록")
    parser.add_argument("--system-option", action="append", choices=tuple(CDN_OPTIONS))
    parser.add_argument("--download", action="store_true", help="누락된 순정 파일을 닌텐도 CDN에서 받는다")
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if not args.output.is_dir():
            raise ValueError("내보낼 폴더나 SD 드라이브를 선택하세요.")
        if (args.mode == "rebuild" or args.rollback) and args.source is None and args.inputs is None:
            raise ValueError("원본 CIA가 담긴 폴더를 선택하세요.")
        if args.rollback and args.task != "plaza":
            raise ValueError("정발 원복 CIA 준비는 광장에서만 지원합니다.")
        WORK.mkdir(parents=True, exist_ok=True)
        if args.task == "system":
            with tempfile.TemporaryDirectory(prefix="system-", dir=WORK) as tmp:
                count = export_files(args.output.absolute(), official_build(Path(tmp), args.system_option, args.download))
        else:
            spec = feature(args.task)
            if args.mode == "rebuild":
                run = Path(tempfile.mkdtemp(prefix=f"{args.task}-", dir=WORK))
                print(f"별도 빌드 폴더  {run}")
                source = stage_inputs(args.inputs, run) if args.inputs else args.source.resolve(strict=True)
                restore = rollback_files(spec, source) if args.rollback else []
                count = export_files(args.output.absolute(), rebuild(args.task, spec, source, run) + restore)
            else:
                with tempfile.TemporaryDirectory(prefix="known-", dir=WORK) as tmp:
                    source = stage_inputs(args.inputs, Path(tmp)) if args.inputs else args.source
                    restore = rollback_files(spec, source) if args.rollback else []
                    count = export_files(args.output.absolute(), known_builds(spec) + restore)
        print(f"파일 준비 완료 · 새 파일 {count}개\n내보낸 위치  {args.output.absolute()}")
        return 0
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"준비 중단 · {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001 - 빌드 단계의 오류(BuildError 등)도 한 줄로 알리고 끝낸다
        import traceback

        print(f"준비 중단 · {type(exc).__name__}: {exc}")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    raise SystemExit(main())
