"""관리 앱(apps/k3ee-manager)이 본체에서 읽는 패키지를 만든다.

패키지는 앱의 RomFS(`romfs:/pkg/`)에 들어간다:

    index.txt                    색인(아래 형식). 줄 단위, 칸은 공백 하나로 나누고 마지막 칸(이름·설명)은 줄 끝까지다
    files/<모듈>/<경로>          SD의 luma/titles/<Luma 폴더>/<경로>에 그대로 놓일 파일(RomFS 교체 파일)
    frags/<모듈>/<조각>.ips      코드 패치 조각. 관리 앱이 켠 기능의 조각만 합쳐 code.ips를 만든다
    frags/<모듈>/<조각>.span     그 조각이 쓰는 바이트 전체(본체 도구 패키지만, o 줄). SD에는 쓰지 않는다
    alt/<모듈>/<sha256>          공존 대상이 있을 때 바꿔 쓸 파일(본체 도구 패키지만, x·a 줄)

색인 줄:

    k3ee-pkg 1
    build <빌드 표식>
    T <타이틀 ID> <버전> <N|S> <전체 크기> <이름>          CDN에서 받아 설치하는 순정 타이틀
    t <tmd 크기> <tmd sha256> <cetk 크기> <cetk sha256>     └ CDN 파일(인증서가 붙은 그대로)의 크기·해시
    c <콘텐츠 ID> <index> <크기> <sha256>                   └ 암호화된 콘텐츠 파일(CDN 바이트)의 해시
    M <모듈> <Luma 폴더> <대상 타이틀 ID> <대상 버전> <N|S> <이름>
    v <검증된 추가 대상 버전>                              └ 같은 패치가 적용되는 추가 버전
    e <시드 확인값 8자>                                     └ 대상 앱이 시드 암호화(본체 도구 패키지만): 설치 전에 시드를 갖춘다
    l <지역 언어>                                          └ 그대로 쓸 수 있는 기존 Luma locale.txt의 값
    S -                                                      └ 시스템 모듈 IPS
    F <크기> <sha256> <경로>                                 └ 모듈 파일
    J <크기> <sha256> <경로>                                 └ 앞선 F와 바이트가 같은 별도 설치 경로(본체 도구만)
    D <결과 크기> <결과 sha256> <경로>                       └ 설치된 SD 업데이트에서 만드는 RomFS 파일. 변경 팩은 deltas/<모듈>/<경로>.k3k
    G <조각> <크기> <sha256>                                 └ 코드 조각
    o <조각> <크기> <sha256>                                 └ 그 조각이 쓰는 바이트 전체(순정과 값이 같은 바이트 포함)를 담은
                                                               `frags/<모듈>/<조각>.span`(본체 도구 패키지만): 다른 프로젝트의 패치와
                                                               겹치는지 볼 때만 쓴다. 조각과 같으면 줄이 없다
    r <조각>                                                 └ Luma가 romfs를 쓰려면 이 조각이 있어야 한다(본체 도구 패키지만)
    d <버전> <코드 크기> <sha256>                            └ 받아들이는 버전의 순정 코드(ExeFS .code를 푼 것, 본체 도구 패키지만).
                                                               설치된 코드가 이것과 다르면 같은 버전 번호의 고친 앱이라 코드 패치를 걸지 않는다
    b <크기> <sha256> <원본 코드 크기> <원본 코드 sha256>    └ 조각 전체를 담은 `frags/<모듈>/code.bps`(본체 도구 패키지만,
                                                               module.json "luma_code": "bps"). 설치된 코드가 원본과 같을 때만 쓴다
    f *                                                      └ 코드 조각이 이 모듈의 교체 파일을 읽는다(본체 도구 패키지만,
                                                               module.json "code_needs_files"): 켤 때 파일을 먼저, 끌 때 코드를 먼저
    g <경로>                                                 └ 설치된 소프트가 열리는 데 필요한 언어 파일(본체 도구 패키지만,
                                                               module.json "launch_files"): 끌 때도 소프트가 있는 동안 남긴다
    I <타이틀 ID>                                            └ 이 모듈이 필요로 하는 설치 타이틀
    x <감지 경로> <이름>                                     └ 공존 대상(본체 도구 패키지만): 사용자가 따로 설치하는 다른 프로젝트.
                                                               이 모듈 폴더에 <감지 경로>가 있으면 아래 a 줄의 파일을 쓴다
    a <그쪽 sha256 | -> <크기> <sha256> <경로>               └ 그때 <경로>(모듈 파일)에 쓸 파일 `alt/<모듈>/<sha256>`.
                                                               그쪽 sha256: 그쪽 파일이 그 경로에 그 내용으로 있을 때만(보관본으로 옮긴다), -: 언제나
    E <기능 ID> <플래그> <이름>                              기능. 플래그: r 권장, n New 3DS 계열 전용, - 없음
    s <요약> / n <주의>                                      └ 설명
    P <모듈> <조각,조각… | * | ->                            └ 구성 요소(* 코드 전체 + 설치 타이틀, - 파일만)
    R <기능 ID>                                              └ 먼저 켜져 있어야 하는 기능
    U <타이틀 ID> <N|S> [버전]                               └ 필요한 타이틀과 선택한 버전
    A <기능 ID> <이름>                                       CIA 기능(SD의 CIA를 설치)
    s / n                                                    └ 설명
    W -                                                      └ New 3DS 계열 전용
    Q -                                                      └ 알려진 CIA만 설치
    q <기능 ID>                                             └ 설치 뒤 적용할 Luma 기능
    m <문구>                                                 └ 되돌리기 확인 문구(없으면 기본 문구)
    B <타이틀 ID> <N|S>                                      └ 바탕 타이틀(없으면 설치 불가)
    J <타이틀 ID> <N|S> <SD 폴더> <이름>                     └ 설치할 CIA(폴더에서 타이틀 ID로 찾는다)
    j <타이틀 ID> <N|S> <SD 폴더> <이름>                     └ 알려진 버전이 설치돼 있으면 이 CIA는 건너뛴다
    K <버전> <크기> <sha256>                                 └ 알려진 빌드(바로 앞 J의 것)
    L <타이틀 ID> <N|S> <버전> <SD 폴더> <이름>              └ 되돌리기 CIA
    D <타이틀 ID> <N|S> <이름>                               └ 되돌리기: 이 타이틀을 지운다(업데이트를 지우면 정발로 돌아갈 때)
    X <Luma 폴더>                                            └ 남아 있으면 안 되는 luma/titles 폴더
    O <경로(확장자 없이)> <이름>                              함께 쓰는 다른 프로젝트의 파일
    Y <id> <타이틀> <시스템 세이브 ID> <확장 데이터 ID> <이름>  세이브 백업 대상(읽기만, docs/MANAGER.md 8절)
    Z <id> <SD 경로>[,<SD 경로>] <이름>                       함께 쓰는 별도 홈브류(찾기·안내만, 9절)
    z <SMDH 짧은 이름>                                        └ 이 이름이어야 그 앱으로 본다
    V <주>.<부>.<빌드>                                        실기에서 확인한 Luma3DS 버전(k3ee/luma_compat.TESTED)
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
import tempfile
from datetime import datetime
from pathlib import Path

from .build import BuildError, bps_patch, build_fragments, build_module, find_extracted, load_companion, module_meta, romfs_hook_fragments
from .cia import parse_tmd_chunks
from .ips import apply_ips, ips_ranges
from .pack import sarc_resource_pack
from .paths import BUILD, CONFIGS, DUMPS, ROOT
from .titles import find as find_title

INDEX_VERSION = 1


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _code_pin_lines(title_id: str, versions: list[int]) -> list[str]:
    """`d` 줄: 버전마다 풀어 둔 원본의 순정 코드(exefs/code.bin, 압축을 푼 것) 크기·SHA-256. 원본이 없거나 코드가 없는 버전은 뺀다."""
    lines = []
    for version in dict.fromkeys(versions):
        try:
            code = find_extracted(title_id, version) / "exefs" / "code.bin"
        except BuildError:
            continue
        if code.is_file():
            lines.append(f"d {version} {code.stat().st_size} {_sha_file(code)}")
    return lines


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


def cdn_title(title_id: str, *, installed_only: bool = False) -> tuple[int, list[str]]:
    """받아 둔 CDN 원본(workspace/dumps/nus)에서 타이틀의 버전과 색인 줄(T, t, c…)을 만든다."""
    title_id = title_id.upper()
    sources = sorted((DUMPS / "nus").glob(f"{title_id}_v*"))
    if not sources:
        raise BuildError(f"{title_id}: CDN에서 받아 둔 것이 없다(scripts/fetch_nus.py)")
    src = sources[-1]
    tmd = (src / "tmd").read_bytes()
    version = struct.unpack_from(">H", tmd, 0x1DC)[0]
    if tmd[0x18C:0x194].hex().upper() != title_id:
        raise BuildError(f"{src}: TMD의 타이틀 ID가 폴더 이름과 다르다")
    chunks = parse_tmd_chunks(tmd)
    total = sum(chunk["size"] for chunk in chunks)
    entry = find_title(title_id)
    name = entry["name"] if entry else title_id
    media = "S" if title_id[:8] in ("00040000", "0004000E", "0004008C") else "N"
    lines = [f"T {title_id} {version} {media} {total} {_one_line(name)}"]
    if installed_only:
        return version, lines
    cetk = (src / "cetk").read_bytes()
    lines.append(f"t {len(tmd)} {_sha(tmd)} {len(cetk)} {_sha(cetk)}")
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


def save_ids_from_exheader(exheader: bytes) -> tuple[int, int]:
    """확장 헤더 ACI(0x200)의 저장 정보(0x30): 확장 데이터 ID(0x230, u64), 시스템 세이브 ID 두 칸(0x238, u32×2). (시스템 세이브, 확장 데이터)"""
    extdata = struct.unpack_from("<Q", exheader, 0x230)[0]
    system_save = struct.unpack_from("<I", exheader, 0x238)[0]
    return system_save, extdata


def check_save_backup(save: dict) -> None:
    """세이브 백업 항목을 타이틀 목록·풀어 둔 한국판 확장 헤더와 대조한다(풀어 둔 것이 없으면 형식만 본다)."""
    import re
    if not re.fullmatch(r"[a-z0-9_-]+", save["id"]):
        raise BuildError(f"세이브 백업 이름이 잘못됐다: {save['id']}")
    entry = find_title(save["title_id"])
    if not entry or entry.get("kind") != "app" or entry.get("region") != "kor":
        raise BuildError(f"세이브 백업 {save['id']}: {save['title_id']}이 titles.json의 한국판 본편이 아니다")
    for key in ("system_save", "extdata"):
        if not re.fullmatch(r"[0-9A-Fa-f]{8}", save[key]):
            raise BuildError(f"세이브 백업 {save['id']}: {key}는 16진 8자리")
    from .build import find_extracted
    try:
        folder = find_extracted(save["title_id"], entry.get("latest"))
    except (BuildError, FileNotFoundError):
        return
    exheader = folder / "exheader.bin"
    if exheader.is_file():
        system_save, extdata = save_ids_from_exheader(exheader.read_bytes())
        if (system_save, extdata) != (int(save["system_save"], 16), int(save["extdata"], 16)):
            raise BuildError(f"세이브 백업 {save['id']}: 확장 헤더 저장 정보({system_save:08X}, {extdata:08X})와 다르다")


def makefile_value(makefile: Path, name: str) -> str:
    """devkitPro Makefile의 `이름 := 값` 한 줄."""
    import re
    found = re.findall(rf"(?m)^{name}[ \t]*:=[ \t]*(.+?)[ \t]*$", makefile.read_text(encoding="utf-8"))
    if len(found) != 1:
        raise BuildError(f"{makefile}: {name} 줄이 {len(found)}개다")
    return found[0].strip()


def check_companion(app: dict) -> str:
    """별도 홈브류 항목을 그 앱의 Makefile(TARGET·APP_TITLE)과 대조하고, SMDH 짧은 이름을 돌려준다."""
    import re
    if not re.fullmatch(r"[a-z0-9_-]+", app["id"]):
        raise BuildError(f"별도 앱 이름이 잘못됐다: {app['id']}")
    makefile = ROOT / app["app"] / "Makefile"
    target, title = makefile_value(makefile, "TARGET"), makefile_value(makefile, "APP_TITLE")
    if not app["paths"] or len(app["paths"]) > 2:
        raise BuildError(f"별도 앱 {app['id']}: 찾을 자리는 1~2개")
    for path in app["paths"]:
        if path.startswith("/") or ".." in path or " " in path or "," in path or len(path) >= 64 or not path.endswith(f"/{target}.3dsx"):
            raise BuildError(f"별도 앱 {app['id']}: 자리 {path}가 {target}.3dsx가 아니거나 쓸 수 없는 이름")
    return title


def _manual_progress(manual: dict, prefix: str) -> str:

    def page_count(names):
        return sum(sum(page.isdecimal() for page in json.loads(
            (ROOT / "modules" / name / "manual/pages.json").read_text(encoding="utf-8-sig")
        )) for name in names)

    system = page_count(manual["system"])
    all_done = system + page_count(manual["apps"])
    return f"{prefix} {system} {system} {all_done} {all_done}"


def _release_lines(config: dict) -> list[str]:
    release = config["release"]
    lines = [_manual_progress(release["manuals"], "!")]
    cia = {feature["id"]: feature for feature in config["cia_features"]}
    for entry in release["preparation"]:
        source = cia[entry["source"]]
        flags = "r" if entry.get("required") else "-"
        lines.extend((f"C {flags} {entry['source']} {_one_line(entry['label'])}", f"s {_one_line(entry['summary'])}"))
        if entry.get("check_setup"):
            base = source["base_title"]
            lines.append(f"B {base['id'].upper()} {_media(base['media'])}")
            lines += [f"X {tid.upper()}" for tid in source.get("stale_luma", [])]
        for item, versions in zip(source["install"], entry["versions"], strict=True):
            if not 1 <= len(versions) <= 2 or any(not 1 <= version <= 65535 for version in versions):
                raise BuildError(f"지원 버전 목록이 잘못되었습니다. {entry['source']}")
            version, alt = (versions + [0])[:2]
            lines.append(f"w {item['title_id'].upper()} {_media(item['media'])} {version} {alt} {_one_line(item['label'])}")
    return lines


def tool_forges(config: dict, dev: bool) -> list[dict]:
    """본체 도구에 넣을 ｢만들어 설치｣ 항목. `development_only`(실기 확인 전)는 개발용 빌드에만 넣는다."""
    return [forge for forge in config["release"]["forges"] if dev or not forge.get("development_only")]


def family_of(config: dict, known_ids: set[str]) -> dict[str, tuple[str, str]]:
    """기능 ID → (묶음 ID, 묶음 이름). 같은 앱의 지역판들을 한 묶음으로 적는다(release.families)."""
    out: dict[str, tuple[str, str]] = {}
    for family in config["release"].get("families", []):
        if len(family["features"]) < 2:
            raise BuildError(f"묶음 {family['id']}: 지역판이 둘 이상이어야 합니다.")
        for feature in family["features"]:
            if feature not in known_ids or feature in out:
                raise BuildError(f"묶음 {family['id']}: 기능 {feature}이(가) 없거나 다른 묶음에도 있습니다.")
            out[feature] = (family["id"], _one_line(family["label"]))
    return out


def _tool_lines(config: dict, dev: bool = False) -> list[str]:
    """본체 도구(apps/k3ee-rs)의 색인 끝부분: 설명서 진행도와 ｢만들어 설치｣ 항목(C·s·n·B·m·X·y·w·p·u 줄).

    `p <버전> …`은 바로 앞 w 항목에서 이전 판 도구가 설치하던 번호다(`older`). 설치된 것으로 받되,
    목표판이 있어야 하는 본체에서는 목표판으로 다시 만든다(docs/TESTING.md T112).
    """
    release = config["release"]
    lines = [_manual_progress(release["manuals"], "!")]
    save_ids = {save["id"] for save in config.get("save_backups", [])}
    for forge in tool_forges(config, dev):
        lines += [f"C {'r' if forge.get('required') else '-'} {forge['id']} {_one_line(forge['label'])}",
                  f"s {_one_line(forge['summary'])}"]
        if forge.get("note"):
            lines.append(f"n {_one_line(forge['note'])}")
        base = forge["base_title"]
        lines.append(f"B {base['id'].upper()} {_media(base['media'])}")
        lines += [f"m {entry['title_id'].upper()} {_one_line(entry['label'])}" for entry in forge.get("materials", [])]
        lines += [f"X {tid.upper()}" for tid in forge.get("stale_luma", [])]
        if "save" in forge:
            if forge["save"] not in save_ids:
                raise BuildError(f"{forge['id']}: 세이브 묶음 {forge['save']}이 save_backups에 없습니다.")
            lines.append(f"y {forge['save']}")
        for item in forge["items"]:
            version, alt = item["version"], item.get("alt", 0)
            if not 1 <= version <= 65535 or not 0 <= alt <= 65535 or not 0 <= item.get("official", 0) <= 65535:
                raise BuildError(f"{forge['id']}: 버전이 범위를 벗어났습니다.")
            lines.append(f"w {item['title_id'].upper()} {_media(item['media'])} {version} {alt} {_one_line(item['label'])}")
            older = item.get("older", [])
            if older:
                if any(not 1 <= old < version for old in older) or len(set(older)) != len(older) or alt in older:
                    raise BuildError(f"{forge['id']}: 이전 판 번호(older)는 목표 버전보다 작고 겹치지 않아야 합니다.")
                lines.append("p " + " ".join(str(old) for old in older))
            if "official" in item:            # 되돌릴 때 설치할 정발 버전(없으면 지우기만 한다)
                lines.append(f"u {item['official']}")
    return lines


def manager_limits() -> dict[str, int]:
    """관리 앱 소스(core/*.h)에 적힌 한도. 색인이 이 한도를 넘으면 앱이 색인을 읽지 못하고 시작 화면에서 멈춘다."""
    core = ROOT / "apps" / "k3ee-manager" / "source" / "core"
    found: dict[str, int] = {}
    for header in ("pkg.h", "ktypes.h", "manifest.h", "ips.h"):
        for name, value in re.findall(r"^#define\s+(K_[A-Z0-9_]+)\s+\(?([0-9* ]+)\)?", (core / header).read_text(encoding="utf-8"), re.M):
            number = 1
            for factor in value.split("*"):
                number *= int(factor)
            found[name] = number
    return found


def check_limits(lines: list[str], fragments: dict[str, dict[str, bytes]]) -> None:
    """만든 색인을 관리 앱의 한도(배열 크기·글 칸·경로 길이)와 견준다. 본체에서 드러나기 전에 빌드에서 멈춘다."""
    limit = manager_limits()
    name_cap, label_cap, text_cap, path_cap = limit["K_FRAG_NAME"], limit["K_LABEL"], limit["K_TEXT"], limit["K_PATH_MAX"]

    def fail(message: str) -> None:
        raise BuildError(f"관리 앱 한도 초과: {message}")

    def count(kind: str, number: int, cap: str) -> None:
        if number > limit[cap]:
            fail(f"{kind} {number}개 > {cap} {limit[cap]}")

    def text(value: str, cap: int, what: str) -> None:
        if len(value.encode()) >= cap:
            fail(f"{what}이 {cap - 1}바이트를 넘는다({len(value.encode())}): {value[:40]}…")

    totals = dict.fromkeys("TMEOVYZ", 0)
    cia_total = 0
    per: dict[str, int] = {}
    module = ""
    # 줄 종류 → (이름 칸 위치, 마지막 칸까지의 칸 수). 마지막 칸은 화면에 쓰는 이름이다
    labelled = {"T": (None, 5), "M": (0, 6), "E": (0, 3), "A": (0, 2), "C": (1, 3), "J": (None, 4), "j": (None, 4),
                "L": (None, 5), "D": (None, 3), "w": (None, 5), "O": (None, 2), "Y": (0, 5), "Z": (0, 3)}
    for line in lines[2:]:
        kind, _, rest = line.partition(" ")
        if kind in totals:
            totals[kind] += 1
        if kind in ("A", "C"):
            cia_total += 1
        if kind in ("T", "M", "E", "A", "C"):
            per = {}
        if kind in labelled:
            name_at, fields = labelled[kind]
            parts = rest.split(" ", fields - 1)
            if name_at is not None:
                text(parts[name_at], name_cap, f"{kind} 줄의 이름")
            text(parts[-1], label_cap, f"{kind} 줄의 표시 이름")
        if kind == "M":
            module = rest.split(" ", 1)[0]
        elif kind in ("s", "n", "h", "m"):
            text(rest, text_cap, f"{kind} 줄의 글")
        elif kind == "H":
            text(rest, label_cap, "보류 상태")
        elif kind == "z":
            text(rest, label_cap, "홈브류 이름")
        elif kind == "R":
            text(rest, name_cap, "필요한 기능 이름")
        elif kind == "F":
            rel = rest.split(" ", 2)[2]
            # 가장 긴 쓰임: sdmc:/k3ee/backup/<날짜-시각-번호>/luma/titles/<16자>/<경로>.before-k3ee 와 임시 이름(.k3tmp)
            longest = len("sdmc:/k3ee/backup/00000000-000000-999/luma/titles/0000000000000000/") + len(rel) + len(".before-k3ee")
            packaged = len(f"romfs:/pkg/files/{module}/{rel}")
            if max(longest, packaged) >= path_cap or any(len(part) >= 128 for part in rel.split("/")):
                fail(f"모듈 {module}의 파일 경로가 너무 길다: {rel}")
        elif kind == "G":
            text(rest.split(" ", 1)[0], name_cap, "조각 이름")
        for sub, cap in (("c", "K_MAX_CONTENTS"), ("G", "K_MAX_FRAGS"), ("I", "K_MAX_INSTALLS"), ("v", "K_MAX_TARGET_VERSIONS"),
                         ("P", "K_MAX_PARTS"), ("R", "K_MAX_REQUIRES"), ("X", "K_MAX_STALE")):
            if kind == sub:
                per[sub] = per.get(sub, 0) + 1
                count(f"한 항목의 {sub} 줄", per[sub], cap)
        if kind in ("J", "j", "L", "D", "w"):
            per["item"] = per.get("item", 0) + 1
            count("한 항목의 CIA", per["item"], "K_MAX_CIA_ITEMS")
    for kind, cap in (("T", "K_MAX_TITLES"), ("M", "K_MAX_MODULES"), ("E", "K_MAX_FEATURES"), ("O", "K_MAX_OTHERS"),
                      ("V", "K_MAX_LUMA"), ("Y", "K_MAX_SAVES"), ("Z", "K_MAX_COMPANIONS")):
        count(f"{kind} 줄", totals[kind], cap)
    count("CIA 기능", cia_total, "K_MAX_CIA_FEATURES")
    if limit["K_MAX_FEATURES"] > 64 or limit["K_MAX_FRAGS"] > 32:
        fail("기능은 64비트, 조각은 32비트 집합으로 다룬다")
    # 관리 앱은 조각을 합친 code.ips를 다음 점검 때 다시 읽는다. 합친 것이 한도를 넘으면 그 기능을 켠 뒤 점검이 실패한다.
    for name, parts in fragments.items():
        changed = sum(end - start for data in parts.values() for start, end in ips_ranges(data))
        if changed > limit["K_IPS_MAX_BYTES"]:
            fail(f"모듈 {name}의 코드 조각이 고치는 바이트 {changed} > K_IPS_MAX_BYTES {limit['K_IPS_MAX_BYTES']}")


def _companion_lines(name: str, meta: dict, built: Path, files: list[Path], out: Path) -> tuple[list[str], int]:
    """본체 도구용 x·h·a 줄: 사용자가 따로 설치하는 다른 프로젝트(module.json의 companions)가 SD에 있을 때 양보할 파일(h)과
    바꿔 쓸 파일(a).

    파일은 handler.alternates()가 이 프로젝트의 파일과 설정만으로 미리 만든 것이다(그쪽 파일은 넣지 않는다).
    """
    if len(meta["companions"]) != 1:
        raise BuildError(f"{name}: 본체 도구는 모듈마다 공존 대상 하나만 다룬다")
    comp = load_companion(meta["companions"][0]["handler"], find_extracted(meta["title_id"], meta["version"]) / "romfs")
    wanted = {p.relative_to(built).as_posix(): p.read_bytes() for p in files}
    detect = comp.cfg["detect"]
    if " " in detect or not detect.isascii() or ".." in detect or detect.startswith("/"):
        raise BuildError(f"{name}: 공존 대상의 감지 경로가 올바르지 않다: {detect}")
    lines, total, seen = [f"x {detect} {_one_line(comp.name)}"], 0, set()
    for rel in getattr(comp, "yields", ()):
        # 그쪽 파일이 있으면 그것을 쓰는 경로(h 줄)
        if rel not in wanted:
            raise BuildError(f"{name}: 공존 대상에 양보할 파일이 모듈에 없다: {rel}")
        lines.append(f"h {rel}")
    for rel, theirs, data in comp.alternates(wanted):
        if rel in getattr(comp, "yields", ()):
            raise BuildError(f"{name}: 양보하는 파일을 바꿔 쓸 수는 없다: {rel}")
        if rel not in wanted:
            raise BuildError(f"{name}: 공존 대상이 모듈에 없는 파일을 바꾼다: {rel}")
        if (rel, theirs) in seen or (theirs is not None and not re.fullmatch(r"[0-9a-f]{64}", theirs)):
            raise BuildError(f"{name}: 공존 대상의 바꿔 쓸 파일이 겹치거나 그쪽 해시가 올바르지 않다: {rel}")
        seen.add((rel, theirs))
        digest = _sha(data)
        target = out / "alt" / name / digest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        lines.append(f"a {theirs or '-'} {len(data)} {digest} {rel}")
        total += len(data)
    return lines, total


def _layeredfs_ready(meta: dict, fragments: dict[str, bytes]) -> bool:
    """RomFS 파일을 올리는 모듈: Luma가 (모든 조각을 건) 코드에서 LayeredFS 진입점을 찾는가. 시스템 모듈·원본이 없는 경우는 보지 않는다."""
    from .luma_loader import is_app_or_applet, layeredfs_possible, program_id

    title = meta.get("luma_title_id", meta["title_id"])
    if not is_app_or_applet(program_id(title)):
        return True
    try:
        extracted = find_extracted(meta["title_id"], meta["version"])
    except BuildError:
        return True
    code = (extracted / "exefs" / "code.bin").read_bytes()
    for patch in fragments.values():
        code = apply_ips(code, patch)
    return layeredfs_possible(title, (extracted / "exheader.bin").read_bytes(), code)


def build_package(out: Path, *, features_path: Path | None = None, stamp: str | None = None,
                  release: bool = False, tool: bool = False, dev: bool = False) -> dict:
    """패키지를 `out`(= …/romfs/pkg)에 만든다. 요약을 돌려준다.

    `tool`은 본체 도구(apps/k3ee-rs)용이다: 기능은 `release`와 같고, 필요한 타이틀에는 CDN 원본의 해시를 함께 적으며
    (사용자의 CIA를 내용으로 확인해 설치한다), 끝에 ｢만들어 설치｣ 항목을 적는다. 같은 앱의 지역판 기능에는 묶음(k 줄)을 적어
    도구가 설치된 지역판만 보여 주게 한다. `dev`는 실기 확인 전인 ｢만들어 설치｣ 항목까지 넣는다(배포용에는 넣지 않는다).
    """
    release = release or tool
    config = json.loads((features_path or CONFIGS / "features.json").read_text(encoding="utf-8"))
    features = config["features"]
    if release:
        features = [f for f in features if not f.get("development_only")] + config["release"]["features"]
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
    fragment_data: dict[str, dict[str, bytes]] = {}
    summary = {"modules": {}, "titles": [], "bytes": 0}

    originals: dict[str, Path] = {}
    for name in module_names:
        module_dir = ROOT / "modules" / name
        meta = module_meta(module_dir)
        target = config.get("module_targets", {}).get(name, {})
        luma = meta.get("luma_title_id", meta["title_id"]).upper()
        media = _media(target.get("media", "nand"))
        module_lines.append(f"M {name} {luma} {meta['title_id'].upper()} {meta['version']} {media} {_one_line(_label(meta['summary']))}")
        for version in target.get("versions", []):
            module_lines.append(f"v {version}")
        if tool:
            # 받아들이는 버전마다 순정 코드(푼 .code)의 크기·해시: 도구가 설치된 코드가 순정인지 본다(같은 버전 번호의 고친 앱이면
            # 코드 패치를 걸지 않는다, docs/TESTING.md T68). 원본을 풀어 두지 않은 버전은 줄이 없다(도구는 확인하지 않는다)
            module_lines += _code_pin_lines(meta["title_id"], [meta["version"], *target.get("versions", [])])
        if tool and (entry := find_title(meta["title_id"])) and entry.get("seed"):
            check = entry.get("seed_check", "")
            if not re.fullmatch(r"[0-9a-f]{8}", check):
                raise BuildError(f"{name}: 시드 암호화 앱 {meta['title_id']}의 seed_check가 titles.json에 없거나 형식이 틀렸다")
            module_lines.append(f"e {check}")
        if locale := meta.get("compatible_locale"):
            region, separator, language = locale.partition(" ")
            if not separator or len(region) != 3 or len(language) != 2 or any(
                not "A" <= letter <= "Z" for letter in region + language
            ):
                raise BuildError(f"{name}: 올바르지 않은 Luma 지역·언어 값")
            module_lines.append(f"l {locale}")
        if meta.get("luma_path"):
            if meta["luma_path"].upper() != f"luma/sysmodules/{luma}.ips".upper():
                raise BuildError(f"{name}: 예상과 다른 시스템 모듈 IPS 경로")
            module_lines.append("S -")
        with tempfile.TemporaryDirectory() as tmp:
            build_module(module_dir, Path(tmp))
            built = Path(tmp) / "luma" / "titles" / luma
            files = sorted(p for p in built.rglob("*") if p.is_file() and p.name != f"code.{meta.get('patch_format', 'bps')}")
            deltas = {f"romfs/{path}" for path in meta.get("romfs_delta", [])} if tool else set()
            for path in files:
                rel = path.relative_to(built).as_posix()
                if " " in rel or not rel.isascii():
                    raise BuildError(f"{name}: 경로에 공백이나 ASCII가 아닌 글자가 있다: {rel}")
                data = path.read_bytes()
                if rel in deltas:
                    if media != "S":
                        raise BuildError(f"{name}: RomFS 변경분은 SD 타이틀이어야 합니다")
                    deltas.remove(rel)
                    stock = (find_extracted(meta["title_id"], meta["version"]) / rel).read_bytes()
                    pack = sarc_resource_pack(stock, data, int(meta["title_id"], 16), meta["version"])
                    target = out / "deltas" / name / (rel + ".k3k")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(pack)
                    module_lines.append(f"D {len(data)} {_sha(data)} {rel}")
                    summary["bytes"] += len(pack)
                    continue
                digest = _sha(data)
                if tool:
                    # 같은 패키지의 읽기 전용 원본만 공유한다. SD 경로와 소유권 기록은 각각 유지한다.
                    if digest in originals:
                        if originals[digest].read_bytes() != data:
                            raise BuildError(f"{name}: 중복 판정한 파일의 내용이 다릅니다: {rel}")
                        module_lines.append(f"J {len(data)} {digest} {rel}")
                        continue
                    originals[digest] = out / "files" / name / rel
                target = out / "files" / name / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                module_lines.append(f"F {len(data)} {digest} {rel}")
                summary["bytes"] += len(data)
            if deltas:
                raise BuildError(f"{name}: 교체 파일이 없습니다: {sorted(deltas)}")
            if tool and meta.get("companions"):
                alt_lines, alt_bytes = _companion_lines(name, meta, built, files, out)
                module_lines += alt_lines
                summary["bytes"] += alt_bytes
        spans: dict[str, bytes] = {}
        fragments = build_fragments(module_dir, meta, spans=spans)
        if fragments and meta.get("patch_format") != "ips":
            raise BuildError(f"{name}: 관리 앱은 IPS 코드 패치만 다룬다")
        fragments_of[name] = list(fragments)
        fragment_data[name] = dict(fragments)
        for frag, data in fragments.items():
            target = out / "frags" / name / f"{frag}.ips"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            module_lines.append(f"G {frag} {len(data)} {_sha(data)}")
            summary["bytes"] += len(data)
            span = spans.get(frag)
            if tool and span is not None and span != data:
                # 이 조각이 쓰는 바이트 전체(순정과 같은 값 포함). 도구가 남의 패치와 겹치는지 볼 때만 쓴다(C 관리 앱은 모르는 줄을 거부한다)
                (out / "frags" / name / f"{frag}.span").write_bytes(span)
                module_lines.append(f"o {frag} {len(span)} {_sha(span)}")
                summary["bytes"] += len(span)
        hooks = romfs_hook_fragments(meta, fragments) if files else []
        if files and not hooks and not _layeredfs_ready(meta, fragments):
            raise BuildError(f"{name}: Luma가 이 타이틀에서 LayeredFS 진입점을 찾지 못해 올리는 RomFS 파일 때문에 로더가 멈춘다")
        if tool:
            # 이 조각이 있어야 Luma가 romfs를 쓸 수 있다: 도구가 조각을 먼저 넣고 romfs를 나중에, 뺄 때는 거꾸로 한다(C 관리 앱은 모르는 줄을 거부한다)
            module_lines += [f"r {frag}" for frag in hooks]
        if meta.get("luma_code", "ips") not in ("ips", "bps"):
            raise BuildError(f"{name}: luma_code는 ips 또는 bps다")
        if tool and meta.get("luma_code") == "bps":
            # 조각 전체를 code.bps로도 낸다: 다른 프로젝트가 code.ips를 바꿔도 빠지지 않는다(docs/TESTING.md T65)
            bps, code_size, code_sha = bps_patch({**meta, "name": name}, fragments)
            (out / "frags" / name / "code.bps").write_bytes(bps)
            module_lines.append(f"b {len(bps)} {_sha(bps)} {code_size} {code_sha}")
            summary["bytes"] += len(bps)
        if meta.get("code_needs_files"):
            if not files or not fragments or hooks:
                raise BuildError(f"{name}: code_needs_files는 교체 파일과 코드 조각이 함께 있고 romfs 진입 조각이 없는 모듈에만 쓴다")
            if tool:
                # 코드가 이 파일들을 읽는다: 도구가 파일을 먼저 올리고 코드를 나중에 넣는다(뺄 때는 코드를 먼저)
                module_lines.append("f *")
        launch = meta.get("launch_files", [])
        if launch:
            # 이 도구가 설치한 소프트가 한국 본체에서 열리자마자 치명 오류를 내지 않는 데 필요한 언어 파일: 기능을 꺼도
            # 소프트가 설치돼 있는 동안은 남긴다(도구는 설치한 소프트를 지우지 않는다)
            shipped = {path.relative_to(built).as_posix() for path in files}
            if meta.get("title_id", "").upper() not in [t.upper() for t in meta.get("installs", [])]:
                raise BuildError(f"{name}: launch_files는 이 도구가 대상 소프트를 설치하는 모듈에만 쓴다")
            for rel in launch:
                if f"romfs/{rel}" not in shipped:
                    raise BuildError(f"{name}: launch_files의 {rel}은(는) 올리는 파일이 아니다")
                if tool:
                    module_lines.append(f"g romfs/{rel}")
        if name in whole:
            for tid in meta.get("installs", []):
                module_lines.append(f"I {tid.upper()}")
                if tid.upper() not in title_ids:
                    title_ids.append(tid.upper())
        summary["modules"][name] = {"files": len(files), "fragments": list(fragments)}

    for tid in title_ids:
        version, title_lines = cdn_title(tid, installed_only=release and not tool)
        lines += title_lines
        summary["titles"].append(f"{tid} v{version}")
    lines += module_lines

    known_ids = {feature["id"] for feature in features}
    families = family_of(config, known_ids) if tool else {}
    for feature in features:
        flags = ("r" if feature.get("recommended") else "") + ("n" if feature.get("new3ds") else "")
        lines.append(f"E {feature['id']} {flags or '-'} {_one_line(feature['label'])}")
        if feature["id"] in families:
            lines.append("k {} {}".format(*families[feature["id"]]))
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
            from .titles import lookup

            title = feature["needs_title"]
            tid = lookup(*title["ref"]) if "ref" in title else title["id"]
            version = title.get("version")
            if version is not None and not 1 <= version <= 65535:
                raise BuildError(f"{feature['id']}: 필요한 타이틀 버전이 범위를 벗어났습니다.")
            lines.append(f"U {tid.upper()} {_media(title['media'])}" + (f" {version}" if version else ""))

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

    if tool:
        lines += _tool_lines(config, dev)
    elif release:
        lines += _release_lines(config)
    elif "manuals" in config.get("release", {}):
        lines.append(_manual_progress(config["release"]["manuals"], "d"))
    for feature in ([] if release else config.get("cia_features", [])):
        lines.append(f"A {feature['id']} {_one_line(feature['label'])}")
        lines.append(f"s {_one_line(feature['summary'])}")
        if feature.get("note"):
            lines.append(f"n {_one_line(feature['note'])}")
        if feature.get("new3ds"):
            lines.append("W -")
        if feature.get("pinned"):
            lines.append("Q -")
        if feature.get("patch_feature"):
            if feature["patch_feature"] not in known_ids:
                raise BuildError(f"{feature['id']}: 적용할 Luma 기능을 찾을 수 없다")
            lines.append(f"q {feature['patch_feature']}")
            if feature.get("patch_optional"):
                lines.append("o -")
        if feature.get("hold"):        # 설치 보류: 관리 앱은 설치를 막고 이미 설치된 것의 되돌리기만 둔다
            hold = feature["hold"]
            # 앱은 "<상태>: 시험 설치한 … 지우십시오. <근거>"를 까닭 칸(K_TEXT 400바이트)에 쓴다. 넘치면 글자가 중간에서 잘린다.
            if len(hold["status"].encode()) >= 96 or len(hold["status"].encode()) + len(hold["reason"].encode()) > 230:
                raise BuildError(f"{feature['id']}: 보류 상태·근거가 관리 앱 칸보다 길다")
            lines.append(f"H {_one_line(hold['status'])}")
            lines.append(f"h {_one_line(feature['hold']['reason'])}")
        if feature.get("rollback_note"):
            lines.append(f"m {_one_line(feature['rollback_note'])}")
        if "base_title" in feature:
            lines.append(f"B {feature['base_title']['id'].upper()} {_media(feature['base_title']['media'])}")
        for item in feature["install"]:
            kind = "j" if item.get("keep_current") else "J"
            lines.append(f"{kind} {item['title_id'].upper()} {_media(item['media'])} {item['sd_dir']} {_one_line(item['label'])}")
            _append_cia_pin(lines, item)
        for item in feature.get("rollback", []):
            if item.get("remove"):
                lines.append(f"D {item['title_id'].upper()} {_media(item['media'])} {_one_line(item['label'])}")
            else:
                lines.append(f"L {item['title_id'].upper()} {_media(item['media'])} {item['version']} {item['sd_dir']} {_one_line(item['label'])}")
                _append_cia_pin(lines, item)
        for tid in feature.get("stale_luma", []):
            lines.append(f"X {tid.upper()}")
        for tid in feature.get("stale_luma_ours", []):      # 우리 매니페스트가 있을 때만(다른 프로젝트가 같은 폴더를 쓴다)
            lines.append(f"X {tid.upper()} k3ee")

    for other in config.get("other_projects", []):
        lines.append(f"O {other['path']} {_one_line(other['label'])}")

    for save in config.get("save_backups", []):
        check_save_backup(save)
        lines.append(f"Y {save['id']} {save['title_id'].upper()} {save['system_save'].upper()} {save['extdata'].upper()} "
                     f"{_one_line(save['label'])}")

    for app in ([] if release else config.get("companion_apps", [])):
        title = check_companion(app)
        lines.append(f"Z {app['id']} {','.join(app['paths'])} {_one_line(app['label'])}")
        lines.append(f"z {_one_line(title)}")

    # 실기에서 확인한 Luma 버전(k3ee/luma_compat.TESTED) — 관리 앱이 지금 Luma와 견주어 처음 보는 버전이면 알린다
    from .luma_compat import TESTED
    for version in TESTED:
        parts = version.lstrip("v").split(".")
        lines.append("V " + ".".join((parts + ["0", "0"])[:3]))

    from .manager_icons import build_icons

    row_ids = {entry["id"] for entry in features}
    row_ids.update(entry["id"] for entry in config.get("save_backups", []))
    if tool:
        row_ids.update(entry["id"] for entry in tool_forges(config, dev))
    elif release:
        row_ids.update(entry["source"] for entry in config["release"]["preparation"])
    else:
        for section in ("cia_features", "companion_apps"):
            row_ids.update(entry["id"] for entry in config.get(section, []))
    summary["icons"] = build_icons(out, row_ids)

    if not tool:                      # C 관리 앱의 배열·글 칸 한도(본체 도구에는 고정 크기 표가 없다)
        check_limits(lines, fragment_data)
    (out / "index.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    summary["index_lines"] = len(lines)
    return summary


def _append_cia_pin(lines: list[str], item: dict) -> None:
    build_path = BUILD / item["build_path"] if item.get("build_path") else None
    if not build_path or not build_path.is_file():
        return
    tid, version = cia_info(build_path)
    if tid != item["title_id"].upper() or ("version" in item and version != item["version"]):
        raise BuildError(f"{build_path}: 타이틀 ID 또는 버전이 색인의 설정과 다르다")
    pin = f"K {version} {build_path.stat().st_size} {_sha_file(build_path)}"
    if item.get("same_version_as_official"):
        # 정발과 버전이 같은 빌드(다른 프로젝트가 정발 버전을 조건으로 삼는 경우): 관리 앱은 설치된 타이틀 크기(AM)로 정발과 가른다.
        # 넷째 칸 = CIA 머리의 콘텐츠 크기 합(Azahar AM GetTitleInfo의 size와 같은 값)
        with build_path.open("rb") as stream:
            head = stream.read(0x20)
        pin += f" {int.from_bytes(head[0x18:0x20], 'little')}"
    lines.append(pin)
