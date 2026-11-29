"""모듈(modules/<이름>/) → SD에 올릴 Luma 패치 파일.

module.json 형식:
  title_id      대상 타이틀 ID (Luma 경로 이름이 된다)
  version       대상 타이틀 버전. 풀어 둔 원본 폴더 이름(<TID>_v<version>)을 찾는 데 쓴다
  code_sha256   원본 code.bin(압축 해제본)의 SHA-256. 다르면 빌드를 멈춘다
  code_patch    (선택) armips 소스 경로. `.open "code.bin","patched_code.bin",0x00100000`으로 시작해야 한다
  code_includes (선택) [{name, msbt_from, source}] — 번역을 입힌 MSBT를 만들어 armips가 .incbin으로 읽게 한다
                (LayeredFS를 쓸 수 없는 타이틀의 문자열을 코드에 넣을 때)
  fragments     (선택) {조각 이름: [armips 소스의 `이름 equ 값` 스위치, …]} — 기능별로 따로 켤 수 있는 코드 패치 조각.
                조각마다 자기 스위치만 남기고 다른 조각의 스위치를 0으로 바꿔 조립한다(build_fragments).
                조각을 모두 합치면 전체 패치와 같아야 하고 조각끼리 겹치면 안 된다. 관리 앱 패키지가 쓴다
  patch_format  (선택) "bps"(기본) 또는 "ips". Luma가 자체 패치를 먼저 거는 타이틀(본체 설정, HOME 메뉴, NS 등)은
                BPS의 원본 체크섬이 어긋나 Luma 로더가 멈추므로(실기 확인, docs/TESTING.md) 반드시 "ips"로 낸다
  files         (선택) [{file, from_build | from_extracted}] — workspace/build/ 또는 workspace/extracted/ 아래 파일을
                RomFS의 `file`로 그대로 넣는다(예: 대체 글꼴)
  darc          (선택) [{file, members}] — 다른 타이틀의 darc에서 꺼낸 파일로 새 darc를 만든다(build_darc_entry 참고)
  web           (선택) [{tree_from_extracted, html, json}] — 웹 본문 묶음을 RomFS로 복사하고 번역을 입힌다(build_web 참고)
  sarc          (선택) [{file, from_extracted, strings_dir}] — 다른 언어의 SARC(MSBT 묶음)에 번역을 입혀 RomFS의
                `file`로 넣는다(build_sarc_entry 참고). 배지 뽑기 센터처럼 새 언어 폴더를 만들 때 쓴다
  strings       (선택) [{file, darc_path?, source}] — RomFS의 `file`(LZ 압축 MSBT, 또는 MSBT를 담은 LZ 압축 darc)에
                `source`(JSON: 레이블 → 문자열)를 적용한다. `new_from`이 있으면 그 원본 파일을 바탕으로 `file`을 새로 만든다
  generated     (선택) [{builder}] — `모듈:함수`(k3ee 안). 함수(원본 RomFS 폴더) → {RomFS 상대 경로: 내용}.
                다시 그린 그림처럼 코드로 만드는 교체 파일에 쓴다(예: k3ee.zone_pics:romfs_files)
  companions    (선택) [{handler, config?, note?}] — 사용자가 따로 설치하는 다른 프로젝트와의 공존. 빌드에는 영향이 없고,
                배포(scripts/deploy_sd.py → k3ee/deploy.py)가 SD에서 그 프로젝트를 찾으면 handler(`k3ee.모듈:클래스`)가
                바꿔 쓸 파일을 만든다(예: k3ee.zone_compat:SatellaZone)

산출물: <out>/luma/titles/<TID>/code.bps, <out>/luma/titles/<TID>/romfs/<file>
"""

from __future__ import annotations

import codecs
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .darc import build_darc, read_darc, replace_in_darc
from .ips import make_ips
from .lz import compress, decompress
from .msbt import patch_msbt
from .paths import BUILD, EXTRACTED, ROOT

TOOLS = ROOT / "tools"


class BuildError(Exception):
    pass


def find_extracted(title_id: str, version: int) -> Path:
    matches = list(EXTRACTED.glob(f"*/{title_id.upper()}_v{version}")) + list(EXTRACTED.glob(f"*/{title_id.lower()}_v{version}"))
    if not matches:
        raise BuildError(f"풀어 둔 원본이 없다: {title_id} v{version} (scripts/fetch_nus.py로 받는다)")
    return matches[0]


def _with_defines(text: str, defines: dict[str, int]) -> str:
    """armips 소스의 `이름 equ 값` 줄에서 값을 바꾼다. 그런 줄이 정확히 하나 있어야 한다."""
    for name, value in defines.items():
        text, count = re.subn(rf"(?m)^({re.escape(name)}[ \t]+equ[ \t]+)\S+", rf"\g<1>{value}", text)
        if count != 1:
            raise BuildError(f"스위치 `{name} equ …` 줄이 {count}개다(하나여야 한다)")
    return text


def assemble(original: Path, source: Path, includes: dict[str, bytes] | None = None,
             defines: dict[str, int] | None = None) -> bytes:
    """armips로 고친 code.bin을 돌려준다. includes는 .incbin으로 읽을 파일, defines는 바꿀 `이름 equ 값` 스위치."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copyfile(original, work / "code.bin")
        text = _with_defines(source.read_text(encoding="utf-8"), defines or {})
        (work / "patch.s").write_text(text, encoding="utf-8", newline="\n")
        for name, data in (includes or {}).items():
            (work / name).write_bytes(data)
        res = subprocess.run([str(TOOLS / "armips" / "armips.exe"), "patch.s"], cwd=work, capture_output=True, text=True,
                             errors="replace", stdin=subprocess.DEVNULL)
        if res.returncode != 0 or not (work / "patched_code.bin").exists():
            raise BuildError(f"armips 실패 ({source}):\n{res.stdout}{res.stderr}")
        return (work / "patched_code.bin").read_bytes()


def _code_includes(meta: dict, module_dir: Path, extracted: Path) -> dict[str, bytes]:
    includes: dict[str, bytes] = {}
    for inc in meta.get("code_includes", []):
        table = json.loads((module_dir / inc["source"]).read_text(encoding="utf-8"))
        base = (extracted / "romfs" / inc["msbt_from"]).read_bytes()
        includes[inc["name"]] = patch_msbt(base, {k: v for k, v in table.items() if not k.startswith("_")})
    return includes


def build_fragments(module_dir: Path, meta: dict | None = None) -> dict[str, bytes]:
    """모듈의 코드 패치를 기능 조각별 IPS로 만든다({조각 이름: IPS}). fragments가 없으면 {"all": 전체 IPS}.

    조각을 모두 합친 결과가 전체 패치와 같고 조각끼리 같은 바이트를 건드리지 않는지 확인한다(아니면 BuildError).
    """
    from .ips import apply_ips, ips_ranges

    meta = meta or json.loads((module_dir / "module.json").read_text(encoding="utf-8"))
    if not meta.get("code_patch"):
        return {}
    extracted = find_extracted(meta["title_id"], meta["version"])
    code = extracted / "exefs" / "code.bin"
    original = code.read_bytes()
    includes = _code_includes(meta, module_dir, extracted)
    source = module_dir / meta["code_patch"]
    full = assemble(code, source, includes)
    groups: dict[str, list[str]] = meta.get("fragments") or {}
    if not groups:
        return {"all": make_ips(original, full, merge_gap=0)}
    switches = sorted({name for names in groups.values() for name in names})
    out: dict[str, bytes] = {}
    for frag, names in groups.items():
        part = assemble(code, source, includes, {name: 0 for name in switches if name not in names})
        if part == original:
            raise BuildError(f"{module_dir.name}: 조각 {frag}이 아무것도 바꾸지 않는다")
        out[frag] = make_ips(original, part, merge_gap=0)
    combined = bytearray(original)
    claimed: dict[int, str] = {}
    for frag, patch in out.items():
        applied = apply_ips(original, patch)
        for start, end in ips_ranges(patch):
            for offset in range(start, end):
                if offset in claimed:
                    raise BuildError(f"{module_dir.name}: 조각 {claimed[offset]}와 {frag}이 {offset:#x}에서 겹친다")
                claimed[offset] = frag
            if len(combined) < end:
                combined.extend(bytes(end - len(combined)))
            combined[start:end] = applied[start:end]
    if bytes(combined) != full:
        raise BuildError(f"{module_dir.name}: 조각을 모두 합친 결과가 전체 패치와 다르다(스위치끼리 얽혀 있다)")
    return out


def build_code_patch(original: Path, source: Path, out_bps: Path, includes: dict[str, bytes] | None = None) -> None:
    """armips로 고친 code.bin과 원본의 차이를 패치로 쓴다. includes는 armips가 .incbin으로 읽을 파일 {이름: 내용}."""
    patched = assemble(original, source, includes)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copyfile(original, work / "code.bin")
        (work / "patched_code.bin").write_bytes(patched)
        if patched == original.read_bytes():
            raise BuildError(f"패치가 아무것도 바꾸지 않았다: {source}")
        out_bps.parent.mkdir(parents=True, exist_ok=True)
        if out_bps.suffix == ".ips":
            # 바뀐 바이트만 적는다(merge_gap=0): 사이의 원본 바이트까지 적으면 다른 프로젝트의 패치와 합칠 때
            # 그 바이트가 "남의 패치를 원본으로 되돌리는" 것으로 읽힌다. 관리 앱이 쓰는 code.ips와도 같은 꼴이 된다
            out_bps.write_bytes(make_ips(original.read_bytes(), (work / "patched_code.bin").read_bytes(), merge_gap=0))
            return
        res = subprocess.run(
            [str(TOOLS / "flips" / "flips.exe"), "--create", "--bps", "code.bin", "patched_code.bin", str(out_bps.resolve())],
            cwd=work, capture_output=True, text=True, errors="replace",
        )
        if res.returncode != 0 or not out_bps.exists():
            raise BuildError(f"flips 실패:\n{res.stdout}{res.stderr}")


def build_strings(romfs: Path, entry: dict, module_dir: Path, out_romfs: Path) -> int:
    """문자열 교체 파일 하나를 만든다. 바꾼 레이블 수를 돌려준다."""
    changes: dict[str, str] = json.loads((module_dir / entry["source"]).read_text(encoding="utf-8"))
    changes = {k: v for k, v in changes.items() if not k.startswith("_")}
    base = romfs / entry.get("new_from", entry["file"])
    raw = base.read_bytes()
    packed = raw[:4] != b"darc" and raw[:8] != b"MsgStdBn"  # 맨 파일이 아니면 LZ 압축본
    data = decompress(raw) if packed else raw
    if "darc_path" in entry:
        msbt = read_darc(data)[entry["darc_path"]]
        data = replace_in_darc(data, {entry["darc_path"]: patch_msbt(msbt, changes)})
    else:
        data = patch_msbt(data, changes)
    target = out_romfs / entry["file"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(compress(data) if packed else data)
    return len(changes)


def _darc_member(spec: str) -> bytes:
    """`<추출 경로>::<darc 안 경로>` → 그 파일의 내용(LZ 압축 darc에서 꺼낸다)."""
    archive, inner = spec.split("::")
    return read_darc(decompress((EXTRACTED / archive).read_bytes()))[inner]


def build_darc_entry(entry: dict, module_dir: Path, out_romfs: Path) -> Path:
    """다른 타이틀의 darc에서 꺼낸 파일들로 새 darc를 만든다(LZ11 압축).

    entry: {file, members: {새 경로: {from, strings?}}} — from은 `<추출 경로>::<darc 안 경로>`,
    strings가 있으면 그 MSBT에 번역(JSON: 레이블 → 문자열)을 입힌다.
    """
    files: dict[str, bytes] = {}
    for path, member in entry["members"].items():
        data = _darc_member(member["from"])
        if "strings" in member:
            table = json.loads((module_dir / member["strings"]).read_text(encoding="utf-8"))
            data = patch_msbt(data, {k: v for k, v in table.items() if not k.startswith("_")})
        files[path] = data
    target = out_romfs / entry["file"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(compress(build_darc(files)))
    return target


def build_web(entry: dict, module_dir: Path, out_romfs: Path) -> list[Path]:
    """웹 본문(HTML·JSON·CSS·JS·이미지) 묶음을 RomFS로 옮기고 번역을 입힌다.

    entry: {tree_from_extracted, to?, html?: [{file, source}], json?: [{file, source}]}
    html source는 {원문 텍스트: 번역} — 태그 사이의 텍스트 조각이 원문과 같으면(앞뒤 공백 무시) 바꾼다.
    json source는 {키: 번역} — 최상위 키의 문자열 값을 바꾼다.
    """
    import re

    src_root = EXTRACTED / entry["tree_from_extracted"]
    dst_root = out_romfs / entry.get("to", "")
    made = []
    for src in sorted(src_root.rglob("*")):
        if src.is_file():
            dst = dst_root / src.relative_to(src_root)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            made.append(dst)

    def _load(rel: str) -> dict[str, str]:
        data = json.loads((module_dir / rel).read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if not k.startswith("_")}

    for item in entry.get("html", []):
        table = _load(item["source"])
        path = dst_root / item["file"]
        raw = path.read_bytes()
        bom = raw[:3] == codecs.BOM_UTF8
        text = raw.decode("utf-8-sig")
        used: set[str] = set()

        def repl(m: "re.Match[str]") -> str:
            inner = m.group(1)
            key = inner.strip()
            if key in table:
                used.add(key)
                lead = inner[: len(inner) - len(inner.lstrip())]
                trail = inner[len(inner.rstrip()) :]
                return ">" + lead + table[key] + trail + "<"
            return m.group(0)

        text = re.sub(r">([^<>]+)<", repl, text)
        unused = sorted(set(table) - used)
        if unused:
            raise BuildError(f"{item['source']}: HTML에 없는 원문 {unused[:3]}")
        path.write_bytes((codecs.BOM_UTF8 if bom else b"") + text.encode("utf-8"))

    for item in entry.get("json", []):
        table = _load(item["source"])
        path = dst_root / item["file"]
        raw = path.read_bytes()
        bom = raw[:3] == codecs.BOM_UTF8
        data = json.loads(raw.decode("utf-8-sig"))
        unknown = sorted(set(table) - set(data))
        if unknown:
            raise BuildError(f"{item['source']}: JSON에 없는 키 {unknown[:3]}")
        data.update(table)
        path.write_bytes((codecs.BOM_UTF8 if bom else b"") + json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return made


def build_sarc_entry(entry: dict, module_dir: Path, out_romfs: Path) -> tuple[Path, int]:
    """다른 언어의 SARC(MSBT 묶음)를 바탕으로 번역을 입힌 SARC를 만든다.

    entry: {file, from_extracted, strings_dir} — SARC 안 `<경로>.msbt`의 번역은 `strings_dir/<경로>.json`
    (레이블 → 문자열). 번역 파일이 없는 MSBT와 MSBT가 아닌 파일은 원본 그대로 둔다. 바꾼 레이블 수를 돌려준다.
    """
    from . import sarc
    from .msbt import read_msbt

    source = (EXTRACTED / entry["from_extracted"]).read_bytes()
    files = sarc.read(source)
    strings = module_dir / entry["strings_dir"]
    changes: dict[str, bytes] = {}
    count = 0
    for path in sorted(strings.rglob("*.json")):
        member = path.relative_to(strings).with_suffix(".msbt").as_posix()
        if member not in files:
            raise BuildError(f"{path}: SARC에 {member}가 없다")
        table = json.loads(path.read_text(encoding="utf-8"))
        table = {k: v for k, v in table.items() if not k.startswith("_")}
        original = read_msbt(files[member])
        for label, text in table.items():
            if label in original and _tags(text) != _tags(original[label]):
                raise BuildError(f"{member} {label}: 제어 표시가 원문과 다르다")
        changes[member] = patch_msbt(files[member], table)
        count += len(table)
    target = out_romfs / entry["file"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(sarc.replace(source, changes))
    return target, count


def _tags(text: str) -> list[str]:
    """문구 안의 제어 표시 목록(순서 무관 비교를 위해 정렬). 글자색 같은 꾸밈은 번역에서 자리가 바뀔 수 있다.
    영어 단·복수형을 고르는 표시(<3.1:…>)는 한국어에서 뺄 수 있으므로 비교에서 제외한다."""
    import re

    return sorted(t for t in re.findall(r"</?\d+\.\d+(?::[0-9A-F]*)?>", text) if not t.startswith("<3.1:"))


def build_module(module_dir: Path, out_root: Path) -> list[Path]:
    """모듈 하나를 빌드하고 만든 파일 목록을 돌려준다."""
    meta = json.loads((module_dir / "module.json").read_text(encoding="utf-8"))
    title_id = meta["title_id"].upper()
    extracted = find_extracted(title_id, meta["version"])
    code = extracted / "exefs" / "code.bin"
    digest = hashlib.sha256(code.read_bytes()).hexdigest()
    if meta.get("code_sha256") and digest != meta["code_sha256"]:
        raise BuildError(f"{module_dir.name}: code.bin 해시가 다르다 ({digest})")

    # Luma는 exheader의 프로그램 ID로 폴더를 찾는다. New 3DS 전용 타이틀은 타이틀 ID(…2xxxxxxx)와 다르다.
    out_dir = out_root / "luma" / "titles" / meta.get("luma_title_id", title_id).upper()
    made: list[Path] = []
    if meta.get("code_patch"):
        patch = out_dir / f"code.{meta.get('patch_format', 'bps')}"
        includes = _code_includes(meta, module_dir, extracted)
        build_code_patch(code, module_dir / meta["code_patch"], patch, includes)
        made.append(patch)
    for entry in meta.get("files", []):
        src = EXTRACTED / entry["from_extracted"] if "from_extracted" in entry else BUILD / entry["from_build"]
        if not src.is_file():
            raise BuildError(f"{module_dir.name}: {src}가 없다 (먼저 만들어야 한다)")
        dst = out_dir / "romfs" / entry["file"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        made.append(dst)
    for entry in meta.get("darc", []):
        made.append(build_darc_entry(entry, module_dir, out_dir / "romfs"))
    for entry in meta.get("web", []):
        made += build_web(entry, module_dir, out_dir / "romfs")
    for entry in meta.get("sarc", []):
        made.append(build_sarc_entry(entry, module_dir, out_dir / "romfs")[0])
    for entry in meta.get("strings", []):
        build_strings(extracted / "romfs", entry, module_dir, out_dir / "romfs")
        made.append(out_dir / "romfs" / entry["file"])
    for entry in meta.get("generated", []):
        import importlib

        module_name, func = entry["builder"].split(":")
        if not module_name.startswith("k3ee."):
            raise BuildError(f"{module_dir.name}: generated는 k3ee 안의 함수만 쓴다 ({entry['builder']})")
        files = getattr(importlib.import_module(module_name), func)(extracted / "romfs")
        for rel, data in sorted(files.items()):
            dst = out_dir / "romfs" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
            made.append(dst)
    return made
