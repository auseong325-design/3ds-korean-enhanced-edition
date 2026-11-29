"""관리 앱(apps/k3ee-manager)이 본체에서 읽는 패키지를 만든다.

패키지는 앱의 RomFS(`romfs:/pkg/`)에 들어간다:

    index.txt                    색인(아래 형식). 줄 단위, 칸은 공백 하나로 나누고 마지막 칸(이름·설명)은 줄 끝까지다
    files/<모듈>/<경로>          SD의 luma/titles/<Luma 폴더>/<경로>에 그대로 놓일 파일(RomFS 교체 파일)
    frags/<모듈>/<조각>.ips      코드 패치 조각. 관리 앱이 켠 기능의 조각만 합쳐 code.ips를 만든다

색인 줄:

    k3ee-pkg 1
    build <빌드 표식>
    T <타이틀 ID> <버전> <N|S> <전체 크기> <이름>          CDN에서 받아 설치하는 순정 타이틀
    t <tmd 크기> <tmd sha256> <cetk 크기> <cetk sha256>     └ CDN 파일(인증서가 붙은 그대로)의 크기·해시
    c <콘텐츠 ID> <index> <크기> <sha256>                   └ 암호화된 콘텐츠 파일(CDN 바이트)의 해시
    M <모듈> <Luma 폴더> <대상 타이틀 ID> <대상 버전> <N|S> <이름>
    F <크기> <sha256> <경로>                                 └ 모듈 파일
    G <조각> <크기> <sha256>                                 └ 코드 조각
    I <타이틀 ID>                                            └ 이 모듈이 필요로 하는 설치 타이틀
    E <기능 ID> <플래그> <이름>                              기능. 플래그: r 권장, n New 3DS 계열 전용, - 없음
    s <요약> / n <주의>                                      └ 설명
    P <모듈> <조각,조각… | * | ->                            └ 구성 요소(* 코드 전체 + 설치 타이틀, - 파일만)
    R <기능 ID>                                              └ 먼저 켜져 있어야 하는 기능
    U <타이틀 ID> <N|S>                                      └ 이 타이틀이 있을 때만 뜻이 있다(권장 설치 조건)
    A <기능 ID> <이름>                                       CIA 기능(SD의 CIA를 설치)
    s / n                                                    └ 설명
    W -                                                      └ New 3DS 계열 전용
    m <문구>                                                 └ 되돌리기 확인 문구(없으면 기본 문구)
    B <타이틀 ID> <N|S>                                      └ 바탕 타이틀(없으면 설치 불가)
    J <타이틀 ID> <N|S> <SD 폴더> <이름>                     └ 설치할 CIA(폴더에서 타이틀 ID로 찾는다)
    K <버전> <크기> <sha256>                                 └ 알려진 빌드(바로 앞 J의 것)
    L <타이틀 ID> <N|S> <버전> <SD 폴더> <이름>              └ 되돌리기 CIA
    D <타이틀 ID> <N|S> <이름>                               └ 되돌리기: 이 타이틀을 지운다(업데이트를 지우면 정발로 돌아갈 때)
    X <Luma 폴더>                                            └ 남아 있으면 안 되는 luma/titles 폴더
    O <경로(확장자 없이)> <이름>                              함께 쓰는 다른 프로젝트의 파일
    V <주>.<부>.<빌드>                                        실기에서 확인한 Luma3DS 버전(k3ee/luma_compat.TESTED)
"""

from __future__ import annotations

import hashlib
import json
import shutil
import struct
import tempfile
from datetime import datetime
from pathlib import Path

from .build import BuildError, build_fragments, build_module
from .cia import parse_tmd_chunks
from .paths import BUILD, CONFIGS, DUMPS, ROOT
from .titles import find as find_title

INDEX_VERSION = 1


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _media(name: str) -> str:
    return {"nand": "N", "sd": "S"}[name]


def _one_line(text: str) -> str:
    if "\n" in text or "\r" in text:
        raise BuildError(f"색인에 넣을 글에 줄바꿈이 있다: {text!r}")
    return text.strip()


def cdn_title(title_id: str) -> tuple[int, list[str]]:
    """받아 둔 CDN 원본(workspace/dumps/nus)에서 타이틀의 버전과 색인 줄(T, t, c…)을 만든다."""
    title_id = title_id.upper()
    sources = sorted((DUMPS / "nus").glob(f"{title_id}_v*"))
    if not sources:
        raise BuildError(f"{title_id}: CDN에서 받아 둔 것이 없다(scripts/fetch_nus.py)")
    src = sources[-1]
    tmd = (src / "tmd").read_bytes()
    cetk = (src / "cetk").read_bytes()
    version = struct.unpack_from(">H", tmd, 0x1DC)[0]
    if tmd[0x18C:0x194].hex().upper() != title_id:
        raise BuildError(f"{src}: TMD의 타이틀 ID가 폴더 이름과 다르다")
    chunks = parse_tmd_chunks(tmd)
    total = sum(chunk["size"] for chunk in chunks)
    entry = find_title(title_id)
    name = entry["name"] if entry else title_id
    media = "S" if title_id[:8] in ("00040000", "0004000E", "0004008C") else "N"
    lines = [f"T {title_id} {version} {media} {total} {_one_line(name)}",
             f"t {len(tmd)} {_sha(tmd)} {len(cetk)} {_sha(cetk)}"]
    for chunk in chunks:
        path = src / f"{chunk['id']:08x}"
        if path.stat().st_size != chunk["size"]:
            raise BuildError(f"{path}: 크기가 TMD와 다르다")
        lines.append(f"c {chunk['id']:08x} {chunk['index']} {chunk['size']} {_sha_file(path)}")
    return version, lines


def cia_info(path: Path) -> tuple[str, int]:
    """CIA 파일의 (타이틀 ID, 버전)."""
    with path.open("rb") as handle:
        head = handle.read(0x20)
        hsize, _type, _ver, cert_len, tik_len, tmd_len, _meta, _content = struct.unpack_from("<IHHIIIIQ", head, 0)
        if hsize != 0x2020:
            raise BuildError(f"{path}: CIA 머리가 아니다")
        align = lambda n: (n + 63) & ~63  # noqa: E731
        handle.seek(align(hsize) + align(cert_len) + align(tik_len))
        tmd = handle.read(tmd_len)
    return tmd[0x18C:0x194].hex().upper(), struct.unpack_from(">H", tmd, 0x1DC)[0]


def _label(summary: str) -> str:
    import re

    return re.split(r"[(:：]", summary, maxsplit=1)[0].strip()


def build_package(out: Path, *, features_path: Path | None = None, stamp: str | None = None) -> dict:
    """패키지를 `out`(= …/romfs/pkg)에 만든다. 요약을 돌려준다."""
    config = json.loads((features_path or CONFIGS / "features.json").read_text(encoding="utf-8"))
    features = config["features"]
    module_names: list[str] = []
    whole: set[str] = set()                       # 코드 전체·설치 타이틀까지 쓰는 모듈
    for feature in features:
        for part in feature["parts"]:
            if part["module"] not in module_names:
                module_names.append(part["module"])
            if "fragments" not in part:
                whole.add(part["module"])

    if out.exists():
        shutil.rmtree(out)
    (out / "files").mkdir(parents=True)
    (out / "frags").mkdir()

    lines = [f"k3ee-pkg {INDEX_VERSION}", f"build {stamp or datetime.now().strftime('%Y%m%d-%H%M%S')}"]
    title_ids: list[str] = []
    module_lines: list[str] = []
    fragments_of: dict[str, list[str]] = {}
    summary = {"modules": {}, "titles": [], "bytes": 0}

    for name in module_names:
        module_dir = ROOT / "modules" / name
        meta = json.loads((module_dir / "module.json").read_text(encoding="utf-8"))
        luma = meta.get("luma_title_id", meta["title_id"]).upper()
        module_lines.append(f"M {name} {luma} {meta['title_id'].upper()} {meta['version']} N {_one_line(_label(meta['summary']))}")
        with tempfile.TemporaryDirectory() as tmp:
            build_module(module_dir, Path(tmp))
            built = Path(tmp) / "luma" / "titles" / luma
            files = sorted(p for p in built.rglob("*") if p.is_file() and p.name != f"code.{meta.get('patch_format', 'bps')}")
            for path in files:
                rel = path.relative_to(built).as_posix()
                if " " in rel or not rel.isascii():
                    raise BuildError(f"{name}: 경로에 공백이나 ASCII가 아닌 글자가 있다: {rel}")
                data = path.read_bytes()
                target = out / "files" / name / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                module_lines.append(f"F {len(data)} {_sha(data)} {rel}")
                summary["bytes"] += len(data)
        fragments = build_fragments(module_dir, meta)
        if fragments and meta.get("patch_format") != "ips":
            raise BuildError(f"{name}: 관리 앱은 IPS 코드 패치만 다룬다")
        fragments_of[name] = list(fragments)
        for frag, data in fragments.items():
            target = out / "frags" / name / f"{frag}.ips"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            module_lines.append(f"G {frag} {len(data)} {_sha(data)}")
            summary["bytes"] += len(data)
        if name in whole:
            for tid in meta.get("installs", []):
                module_lines.append(f"I {tid.upper()}")
                if tid.upper() not in title_ids:
                    title_ids.append(tid.upper())
        summary["modules"][name] = {"files": len(files), "fragments": list(fragments)}

    for tid in title_ids:
        version, title_lines = cdn_title(tid)
        lines += title_lines
        summary["titles"].append(f"{tid} v{version}")
    lines += module_lines

    known_ids = {feature["id"] for feature in features}
    for feature in features:
        flags = ("r" if feature.get("recommended") else "") + ("n" if feature.get("new3ds") else "")
        lines.append(f"E {feature['id']} {flags or '-'} {_one_line(feature['label'])}")
        lines.append(f"s {_one_line(feature['summary'])}")
        if feature.get("note"):
            lines.append(f"n {_one_line(feature['note'])}")
        for part in feature["parts"]:
            name = part["module"]
            if "fragments" in part:
                missing = [f for f in part["fragments"] if f not in fragments_of[name]]
                if missing:
                    raise BuildError(f"기능 {feature['id']}: 모듈 {name}에 조각 {missing}이 없다")
                spec = ",".join(part["fragments"]) or "-"
            else:
                spec = "*" if fragments_of[name] else "-"
            lines.append(f"P {name} {spec}")
        for required in feature.get("requires", []):
            if required not in known_ids:
                raise BuildError(f"기능 {feature['id']}: 모르는 기능 {required}에 기댄다")
            lines.append(f"R {required}")
        if "needs_title" in feature:
            lines.append(f"U {feature['needs_title']['id'].upper()} {_media(feature['needs_title']['media'])}")

    # 조각이 어느 기능에도 속하지 않으면 켤 방법이 없다 — 빠뜨린 것으로 본다
    for name, frags in fragments_of.items():
        used = set()
        for feature in features:
            for part in feature["parts"]:
                if part["module"] == name:
                    used |= set(part.get("fragments", frags))
        unused = [f for f in frags if f not in used]
        if unused:
            raise BuildError(f"모듈 {name}의 조각 {unused}이 어느 기능에도 없다")

    for feature in config.get("cia_features", []):
        lines.append(f"A {feature['id']} {_one_line(feature['label'])}")
        lines.append(f"s {_one_line(feature['summary'])}")
        if feature.get("note"):
            lines.append(f"n {_one_line(feature['note'])}")
        if feature.get("new3ds"):
            lines.append("W -")
        if feature.get("rollback_note"):
            lines.append(f"m {_one_line(feature['rollback_note'])}")
        if "base_title" in feature:
            lines.append(f"B {feature['base_title']['id'].upper()} {_media(feature['base_title']['media'])}")
        for item in feature["install"]:
            lines.append(f"J {item['title_id'].upper()} {_media(item['media'])} {item['sd_dir']} {_one_line(item['label'])}")
            build_path = BUILD / item["build_path"] if item.get("build_path") else None
            if build_path and build_path.is_file():
                tid, version = cia_info(build_path)
                if tid != item["title_id"].upper():
                    raise BuildError(f"{build_path}: 타이틀 ID가 {item['title_id']}가 아니다")
                lines.append(f"K {version} {build_path.stat().st_size} {_sha_file(build_path)}")
        for item in feature.get("rollback", []):
            if item.get("remove"):
                lines.append(f"D {item['title_id'].upper()} {_media(item['media'])} {_one_line(item['label'])}")
            else:
                lines.append(f"L {item['title_id'].upper()} {_media(item['media'])} {item['version']} {item['sd_dir']} {_one_line(item['label'])}")
        for tid in feature.get("stale_luma", []):
            lines.append(f"X {tid.upper()}")

    for other in config.get("other_projects", []):
        lines.append(f"O {other['path']} {_one_line(other['label'])}")

    # 실기에서 확인한 Luma 버전(k3ee/luma_compat.TESTED) — 관리 앱이 지금 Luma와 견주어 처음 보는 버전이면 알린다
    from .luma_compat import TESTED
    for version in TESTED:
        parts = version.lstrip("v").split(".")
        lines.append("V " + ".".join((parts + ["0", "0"])[:3]))

    (out / "index.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    summary["index_lines"] = len(lines)
    return summary
