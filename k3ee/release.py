"""공개용 묶음: SD 카드 맨 위에 그대로 풀면 되는 폴더와 같은 내용의 zip.

    3ds/k3ee.3dsx             본체 도구(패치 자료 포함). scripts/build_tool.py의 결과를 그대로 쓴다
    k3ee/packs/*.k3k          ｢만들어 설치｣ 팩. 배포용 항목(release.forges 가운데 development_only가 아닌 것)의
                              목표 팩과 되돌리기 팩만 넣는다
    k3ee-안내서.txt            release/안내서.txt에 기능표를 채운 것. 기능표는 도구의 패키지 색인·features.json·모듈에서 만든다
    k3ee/LICENSE.txt          GPL-3.0
    k3ee/제3자-고지.txt        release/제3자-고지.txt + SIL OFL 1.1 전문
    k3ee/SHA256SUMS.txt       위 파일들의 SHA-256

설치형 ZIP은 3ds/k3ee.3dsx 대신 k3ee/installer/k3ee-<빌드>.cia 한 개만 담고, 해시 목록을
k3ee/SHA256SUMS-CIA.txt로 따로 만든다. sd 폴더는 일반 ZIP과 같은 3DSX용이다.
복원 팩 ZIP(k3ee-<빌드>-restore.zip)은 선택 묶음이다: 설치된 정발판을 읽지 않는 광장 팩을 k3ee/packs/restore-*.k3k로 담는다
(본체가 설치본의 내용을 내주지 않을 때만 필요하다, TESTING T109·T110). 해시 목록은 k3ee/SHA256SUMS-restore.txt다.
패치 대상의 완성 CIA·키·본체 고유 파일은 넣지 않는다(PLAN 8절). 도구 빌드가 배포용인지(개발용 ｢만들어 설치｣ 항목·시험용 주소가 없는지),
팩이 빠지지 않았는지 확인하고 아니면 BuildError를 낸다.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path

from .build import BuildError
from .pack import PackInfo, read_pack
from .package import tool_forges
from .paths import CONFIGS, ROOT
from .theme_icon import THEME_ICON, romfs_files as theme_icon_files
from .titles import load_catalog, lookup

NUS_URL = b"http://nus.cdn.c.shop.nintendowifi.net/ccs/download"
SEED_URL = b"https://kagiya-ctr.cdn.nintendo.net"
REGIONS = {"jpn": "일본판", "usa": "미국판", "eur": "유럽판", "kor": "한국판"}
GUIDE = "k3ee-안내서.txt"
NOTICES = "k3ee/제3자-고지.txt"
PackKey = tuple[str, int, bool]                 # (타이틀 ID, 버전, 되돌리기 팩인지)


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _modules() -> dict[str, dict]:
    return {d.name: json.loads((d / "module.json").read_text(encoding="utf-8"))
            for d in sorted((ROOT / "modules").iterdir()) if (d / "module.json").is_file()}


def _korean_names() -> dict[str, str]:
    """타이틀 ID → 한국어 이름(configs/title_names.json의 ko)."""
    names = json.loads((CONFIGS / "title_names.json").read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for entry in names.values():
        if not isinstance(entry, dict) or "ref" not in entry or "ko" not in entry:
            continue
        try:
            tid = lookup(*entry["ref"])
        except ValueError:
            continue
        out.setdefault(tid, entry["ko"])
    return out


def _stock(title: dict) -> bool:
    """한국판 본체에 처음부터 있는 타이틀(한국판 시스템 소프트·공용 시스템 모듈)."""
    return not title.get("missing_in_kor") and title.get("region") in ("kor", "common")


def release_features(config: dict) -> list[dict]:
    return [f for f in config["features"] if not f.get("development_only")] + config["release"]["features"]


def index_titles(index: str) -> dict[str, int]:
    """패키지 색인의 T 줄: 도구가 닌텐도 서버에서 받는 타이틀 → 버전."""
    out = {}
    for line in index.splitlines():
        if line.startswith("T "):
            _, tid, version, *_ = line.split(" ")
            out[tid.upper()] = int(version)
    return out


def feature_table(config: dict, index: str, packs: dict[PackKey, PackInfo]) -> str:
    """안내서 4절: 배포 기능과 ｢만들어 설치｣ 항목마다 필요한 소프트.

    도구가 확인하는 것과 같은 자료에서 만든다: 모듈이 고치는 타이틀(한국판 본체에 처음부터 있는 것은 빼고)과 그 버전,
    모듈이 설치하는 시스템 타이틀(도구가 받는다. 버전은 색인의 T 줄), 기능의 needs_title, 팩이 원본으로 읽는 재료."""
    catalog = {t["id"].upper(): t for t in load_catalog()["titles"]}
    korean = _korean_names()
    modules = _modules()
    fetched = index_titles(index)
    features = release_features(config)
    labels = {f["id"]: f["label"] for f in features}

    def text(tid: str, version: int | None, name: str | None = None) -> str:
        title = catalog.get(tid, {})
        if name is None:
            if title.get("kind", "").endswith("update"):         # 업데이트는 본편의 이름으로
                name = (korean.get("00040000" + tid[8:]) or title.get("name", tid)) + " 업데이트"
            else:
                name = korean.get(tid) or title.get("name", tid)
            edition = title.get("edition") or (REGIONS.get(title.get("region", "")) if title.get("region") != "kor" else None)
            if edition:
                name += f" ({edition})"
        return f"{name} {tid}" + (f" v{version}" if version is not None else "")

    def add(items: list[str], item: str) -> None:
        if item not in items:
            items.append(item)

    blocks = []
    for feature in features:
        tags = [tag for flag, tag in (("recommended", "권장"), ("new3ds", "New 3DS 계열 전용")) if feature.get(flag)]
        lines = [f"■ {feature['label']}" + (" [" + ", ".join(tags) + "]" if tags else ""), f"  {feature['summary']}"]
        fetch: list[str] = []
        supply: list[str] = []
        if "needs_title" in feature:
            need = feature["needs_title"]
            tid = (lookup(*need["ref"]) if "ref" in need else need["id"]).upper()
            if not _stock(catalog.get(tid, {})):
                add(supply, text(tid, need.get("version")))
        for part in feature["parts"]:
            meta = modules[part["module"]]
            if "fragments" not in part:
                for got in meta.get("installs", []):
                    if got.upper() not in fetched:
                        raise BuildError(f"{part['module']}: 설치하는 타이틀 {got}이 패키지 색인에 없습니다.")
                    add(fetch, text(got.upper(), fetched[got.upper()]))
            tid = (lookup(*meta["title_ref"]) if "title_ref" in meta else meta["title_id"]).upper()
            if not _stock(catalog.get(tid, {})) and tid not in fetched:
                add(supply, text(tid, meta["version"]))
        if fetch:
            lines.append("  도구가 받음: " + " / ".join(fetch))
        if supply:
            lines.append("  직접 준비: " + " / ".join(supply))
        if not fetch and not supply:
            lines.append("  필요한 소프트: 없음(한국판 본체에 있는 소프트를 고칩니다)")
        if feature.get("requires"):
            lines.append("  함께 켜짐: " + ", ".join(f"｢{labels[r]}｣" for r in feature["requires"]))
        if feature.get("note"):
            lines.append(f"  참고: {feature['note']}")
        blocks.append("\n".join(lines))

    for forge in tool_forges(config, dev=False):
        lines = [f"■ {forge['label']} [만들어 설치]", f"  {forge['summary']}"]
        made = [text(item["title_id"].upper(), item["version"], item["label"])
                + (f"(기존 정발 v{item['official']} 지원)" if "official" in item else "") for item in forge["items"]]
        lines.append("  설치하는 것: " + " / ".join(made))
        sources = {f"{s[0]:016X}": s[1] for item in forge["items"]
                   for s in packs[(item["title_id"].upper(), item["version"], False)].sources}
        materials = []
        for material in forge.get("materials", []):
            tid = material["title_id"].upper()
            if tid not in sources:
                raise BuildError(f"{forge['label']}: 재료 {tid}를 읽는 팩이 없습니다.")
            materials.append(text(tid, sources[tid], material["label"]))
        installed = [text(item["title_id"].upper(), sources[item["title_id"].upper()], "한국판 " + item["label"])
                     for item in forge["items"] if item["title_id"].upper() in sources]
        lines.append("  되돌릴 때는 설치 전에 있던 버전을 복원하고 없던 항목은 제거합니다.")
        if materials:
            lines.append("  직접 준비: " + " / ".join(materials))
        if installed:
            lines.append("  설치된 것을 읽음: " + " / ".join(installed))
            lines.append("  (본체가 설치본을 내주지 않으면 도구가 알립니다. 그때는 ｢광장 복원 팩｣ ZIP을 더 받으세요.)")
        lines.append("  팩: 묶음의 k3ee/packs에 들어 있습니다. 만든 결과가 확인된 빌드와 바이트까지 같을 때만 설치합니다.")
        if forge.get("note"):
            lines.append(f"  참고: {forge['note']}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def select_packs(config: dict, pack_dir: Path) -> dict[PackKey, tuple[Path, PackInfo]]:
    """배포 ｢만들어 설치｣ 항목의 목표 팩과 되돌리기 팩을 고른다. 빠진 팩이 있으면 BuildError."""
    found: dict[PackKey, tuple[Path, PackInfo]] = {}
    for path in sorted(pack_dir.glob("*.k3k")):
        info = read_pack(path.read_bytes())
        key = (f"{info.tid:016X}", info.version, info.undo)
        if key in found:
            raise BuildError(f"같은 팩이 둘 있습니다: {found[key][0].name}, {path.name}")
        found[key] = (path, info)
    chosen: dict[PackKey, tuple[Path, PackInfo]] = {}
    for forge in tool_forges(config, dev=False):
        for item in forge["items"]:
            tid = item["title_id"].upper()
            wanted = [(tid, item["version"], False)]
            if "official" in item:              # 정발 버전 0(처음 나온 추가 콘텐츠)도 되돌릴 버전이다(색인의 u 줄과 같다)
                wanted.append((tid, item["official"], True))
            for key in wanted:
                if key not in found:
                    kind = "되돌리기 팩" if key[2] else "팩"
                    raise BuildError(f"{forge['label']} {item['label']}: {kind}이 없습니다({key[0]} v{key[1]}, {pack_dir})")
                chosen[key] = found[key]
    return chosen


RESTORE_PREFIX = "restore-"
RESTORE_SUMS = "k3ee/SHA256SUMS-restore.txt"


def select_restore_packs(config: dict, pack_dir: Path, restore_dir: Path) -> dict[str, tuple[Path, PackInfo]]:
    """복원 팩 묶음에 넣을 팩: 기본 팩과 같은 것을 만들되 설치된 정발판을 읽지 않는 팩(TESTING T109).

    실기 FS가 설치된 SD 타이틀의 RomFS를 내주지 않는 본체에서 쓴다. 기본 팩과 같은 폴더(k3ee/packs)에 다른 이름으로 놓이고,
    도구는 같은 목표의 팩이 둘이면 설치본을 읽지 않는 쪽을 먼저 쓴다. 돌려주는 것은 묶음 안 이름 → (원본 파일, 정보)다.
    기본 팩과 바이트가 같은 팩은 넣지 않는다."""
    basic = select_packs(config, pack_dir)
    restore = select_packs(config, restore_dir)
    items = {int(item["title_id"], 16) for forge in tool_forges(config, dev=False) for item in forge["items"]}
    out: dict[str, tuple[Path, PackInfo]] = {}
    for key, (path, info) in sorted(restore.items()):
        base_path, base = basic[key]
        if path.read_bytes() == base_path.read_bytes():
            continue
        if (info.output_size, info.output_sha) != (base.output_size, base.output_sha):
            raise BuildError(f"복원 팩이 만드는 파일이 기본 팩과 다릅니다: {path.name}")
        if {source[0] for source in info.sources} & items:
            raise BuildError(f"복원 팩이 설치된 정발판을 읽습니다: {path.name}")
        if info.undo and info.sources:
            raise BuildError(f"복원 팩의 되돌리기 팩은 원본 없이 만들어야 합니다: {path.name}")
        name = f"k3ee/packs/{RESTORE_PREFIX}{path.name}"
        if any(name == f"k3ee/packs/{other.name}" for other, _ in basic.values()):
            raise BuildError(f"복원 팩 이름이 기본 팩과 겹칩니다: {name}")
        out[name] = (path, info)
    if not out:
        raise BuildError("복원 팩 묶음에 넣을 팩이 없습니다(기본 팩과 모두 같습니다).")
    return out


def build_restore_release(summary: dict, pack_dir: Path, restore_dir: Path) -> Path:
    """`k3ee-<빌드>-restore.zip`: SD 맨 위에 풀면 k3ee/packs에 복원 팩이 기본 팩 옆에 놓인다."""
    config = json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))
    chosen = select_restore_packs(config, pack_dir, restore_dir)
    archive = summary["zip"].with_name(f"k3ee-{summary['build']}-restore.zip")
    digests = {name: _sha_file(path) for name, (path, _info) in chosen.items()}
    sums = "".join(f"{digest} *{name}\r\n" for name, digest in sorted(digests.items())).encode()
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name, (path, _info) in sorted(chosen.items()):
            zf.write(path, name)
        zf.writestr(RESTORE_SUMS, sums)
    with zipfile.ZipFile(archive) as zf:
        if (zf.read(RESTORE_SUMS) != sums or len(zf.namelist()) != len(digests) + 1
                or any(hashlib.sha256(zf.read(name)).hexdigest() != digest for name, digest in digests.items())):
            raise BuildError("복원 팩 ZIP 대조 실패")
    summary.update(restore_zip=archive, restore_zip_sha256=_sha_file(archive),
                   restore_files={name: (path.stat().st_size, digests[name]) for name, (path, _info) in chosen.items()})
    return archive


def _check_resources(package: Path, lines: list[str], artifact: bytes) -> None:
    module = ""
    files = {}
    originals = set()
    for line in lines:
        if line.startswith("M "):
            module = line.split()[1]
        elif line.startswith(("D ", "F ", "J ")):
            tag, size, sha, rel = line.split(" ", 3)
            if tag == "F":
                originals.add((size, sha))
            if tag == "J" and (size, sha) not in originals:
                raise BuildError(f"{module}: 공유할 원본이 없습니다: {rel}")
            files[module, rel] = (tag, int(size), sha)
    expected = {(name, f"romfs/{rel}") for name, meta in _modules().items() for rel in meta.get("romfs_delta", [])}
    if {key for key, (tag, _, _) in files.items() if tag == "D"} != expected:
        raise BuildError("배포용 RomFS 변경 팩 목록이 맞지 않습니다. 본체 도구를 새로 빌드하십시오.")
    for name, rel in sorted(expected):
        _, size, sha = files[name, rel]
        path = package / "deltas" / name / (rel + ".k3k")
        if (package / "files" / name / rel).exists() or not path.is_file():
            raise BuildError(f"{name}: 교체 파일은 RomFS 변경 팩으로만 포함해야 합니다: {rel}")
        blob = path.read_bytes()
        pack = read_pack(blob)
        if pack.output_size != size or pack.output_sha.hex() != sha or blob not in artifact:
            raise BuildError(f"{name}: 3dsx의 RomFS 변경 팩이 색인과 다릅니다: {rel}")
    icon = theme_icon_files(None)[THEME_ICON]
    if (files.get(("home-menu", f"romfs/{THEME_ICON}")) != ("F", len(icon), hashlib.sha256(icon).hexdigest())
            or icon not in artifact):
        raise BuildError("3dsx에 배포용 HOME 테마 아이콘이 없습니다.")


def check_tool(tool_dir: Path, config: dict) -> str:
    """도구 빌드가 배포용인지 확인하고 패키지 색인을 돌려준다."""
    index_path = tool_dir / "romfs" / "pkg" / "index.txt"
    artifact = tool_dir / "k3ee.3dsx"
    if not index_path.is_file() or not artifact.is_file():
        raise BuildError(f"{tool_dir}에 k3ee.3dsx와 romfs/pkg/index.txt가 없습니다(scripts/build_tool.py로 빌드).")
    index = index_path.read_bytes()
    data = artifact.read_bytes()
    if index not in data:
        raise BuildError("k3ee.3dsx에 든 패키지 색인이 romfs/pkg/index.txt와 다릅니다.")
    lines = index.decode("utf-8").splitlines()
    released = {forge["id"] for forge in tool_forges(config, dev=False)}
    forges = {line.split(" ")[2] for line in lines if line.startswith("C ")}
    if forges != released:
        raise BuildError(f"｢만들어 설치｣ 항목이 배포용과 다릅니다(개발용 빌드?): {sorted(forges ^ released)}")
    features = {line.split(" ")[1] for line in lines if line.startswith("E ")}
    expected = {f["id"] for f in release_features(config)}
    if features != expected:
        raise BuildError(f"기능 목록이 배포용과 다릅니다: {sorted(features ^ expected)}")
    if data.count(NUS_URL) != 1:
        raise BuildError("닌텐도 업데이트 서버 주소가 도구에 한 번 들어 있지 않습니다(시험용 빌드?).")
    if data.count(SEED_URL) != 1 or b"sdmc:/k3ee-test" in data or "시험: 주 스레드에서 멈춤".encode() in data:
        raise BuildError("시드 서버 또는 티켓·강제 종료 시험 설정이 배포용과 다릅니다.")
    _check_resources(index_path.parent, lines, data)
    return index.decode("utf-8")


def build_release(tool_dir: Path, pack_dir: Path, out: Path) -> dict:
    """묶음 폴더 `out/sd`와 `out/k3ee-<빌드>.zip`을 만든다. 요약을 돌려준다."""
    config = json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))
    index = check_tool(tool_dir, config)
    stamp = index.splitlines()[1].removeprefix("build ")
    packs = select_packs(config, pack_dir)
    guide = (ROOT / "release" / "안내서.txt").read_text(encoding="utf-8")
    table = feature_table(config, index, {key: info for key, (_, info) in packs.items()})
    guide = guide.replace("{build}", stamp).replace("{features}", table)
    if "{" in guide:
        raise BuildError("안내서에 채우지 않은 자리가 남았습니다.")
    notices = (ROOT / "release" / "제3자-고지.txt").read_text(encoding="utf-8")
    notices += ("-" * 71 + "\nSIL Open Font License 1.1 (Noto Sans KR, Black Han Sans, Do Hyeon, Jua, Gamja Flower)\n"
                + "-" * 71 + "\n\n" + (ROOT / "release" / "OFL-1.1.txt").read_text(encoding="utf-8"))

    if out.exists():
        shutil.rmtree(out)
    sd = out / "sd"
    (sd / "3ds").mkdir(parents=True)
    (sd / "k3ee" / "packs").mkdir(parents=True)
    shutil.copyfile(tool_dir / "k3ee.3dsx", sd / "3ds" / "k3ee.3dsx")
    for path, _info in packs.values():
        shutil.copyfile(path, sd / "k3ee" / "packs" / path.name)
    # 메모장에서 바로 읽히게 BOM·CRLF로 쓴다
    (sd / GUIDE).write_text(guide, encoding="utf-8-sig", newline="\r\n")
    (sd / NOTICES).write_text(notices, encoding="utf-8-sig", newline="\r\n")
    (sd / "k3ee" / "LICENSE.txt").write_text((ROOT / "LICENSE").read_text(encoding="utf-8"), encoding="utf-8", newline="\r\n")
    files = sorted(p for p in sd.rglob("*") if p.is_file())
    sums = [f"{_sha_file(p)} *{p.relative_to(sd).as_posix()}" for p in files]
    (sd / "k3ee" / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8", newline="\r\n")

    archive = out / f"k3ee-{stamp}.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(p for p in sd.rglob("*") if p.is_file()):
            zf.write(path, path.relative_to(sd).as_posix())
    with zipfile.ZipFile(archive) as zf:            # 다시 읽어 묶음 폴더와 대조
        for path in sorted(p for p in sd.rglob("*") if p.is_file()):
            if hashlib.sha256(zf.read(path.relative_to(sd).as_posix())).hexdigest() != _sha_file(path):
                raise BuildError(f"zip 안의 {path.name}이 묶음 폴더와 다릅니다.")
    return {"build": stamp, "zip": archive, "zip_sha256": _sha_file(archive), "sd": sd,
            "files": {p.relative_to(sd).as_posix(): (p.stat().st_size, _sha_file(p)) for p in sorted(sd.rglob("*")) if p.is_file()}}


def cia_path(stamp: str) -> str:
    return f"k3ee/installer/k3ee-{stamp}.cia"


def build_cia_release(summary: dict, tool_dir: Path) -> Path:
    """3DSX 공개 묶음의 공용 파일만 재사용하고, 설치형 전용 검증 목록을 새로 쓴다."""
    from .tool_cia import verified_cia

    stamp = summary["build"]
    name = cia_path(stamp)
    try:
        cia = verified_cia(tool_dir, summary["files"]["3ds/k3ee.3dsx"][1])
    except ValueError as error:
        raise BuildError(str(error)) from error
    archive = summary["zip"].with_name(f"k3ee-{stamp}-cia.zip")
    if _sha_file(summary["zip"]) != summary["zip_sha256"]:
        raise BuildError("공개용 ZIP이 바뀌었습니다.")
    digests = {name: hashlib.sha256(cia).hexdigest()}
    with zipfile.ZipFile(summary["zip"]) as src, zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(name, cia)
        for item, (_, digest) in summary["files"].items():
            if item in ("3ds/k3ee.3dsx", "k3ee/SHA256SUMS.txt"):
                continue
            zf.writestr(item, src.read(item))
            digests[item] = digest
        sums = "".join(f"{digest} *{item}\r\n" for item, digest in sorted(digests.items())).encode()
        zf.writestr("k3ee/SHA256SUMS-CIA.txt", sums)
    with zipfile.ZipFile(archive) as zf:
        if (zf.read("k3ee/SHA256SUMS-CIA.txt") != sums or len(zf.namelist()) != len(digests)+1
                or any(hashlib.sha256(zf.read(item)).hexdigest() != digest for item, digest in digests.items())):
            raise BuildError("설치형 ZIP 대조 실패")
    summary.update(cia_zip=archive, cia_zip_sha256=_sha_file(archive))
    return archive
