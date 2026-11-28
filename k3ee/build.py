"""모듈(modules/<이름>/) → SD에 올릴 Luma 패치 파일.

module.json 형식:
  title_id      대상 타이틀 ID (Luma 경로 이름이 된다)
  version       대상 타이틀 버전. 풀어 둔 원본 폴더 이름(<TID>_v<version>)을 찾는 데 쓴다
  code_sha256   원본 code.bin(압축 해제본)의 SHA-256. 다르면 빌드를 멈춘다
  code_patch    (선택) armips 소스 경로. `.open "code.bin","patched_code.bin",0x00100000`으로 시작해야 한다
  code_includes (선택) [{name, msbt_from, source}] — 번역을 입힌 MSBT를 만들어 armips가 .incbin으로 읽게 한다
                (LayeredFS를 쓸 수 없는 타이틀의 문자열을 코드에 넣을 때)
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

산출물: <out>/luma/titles/<TID>/code.bps, <out>/luma/titles/<TID>/romfs/<file>
"""

from __future__ import annotations

import codecs
import hashlib
import json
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


def build_code_patch(original: Path, source: Path, out_bps: Path, includes: dict[str, bytes] | None = None) -> None:
    """armips로 고친 code.bin과 원본의 차이를 패치로 쓴다. includes는 armips가 .incbin으로 읽을 파일 {이름: 내용}."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copyfile(original, work / "code.bin")
        shutil.copyfile(source, work / "patch.s")
        for name, data in (includes or {}).items():
            (work / name).write_bytes(data)
        res = subprocess.run([str(TOOLS / "armips" / "armips.exe"), "patch.s"], cwd=work, capture_output=True, text=True, errors="replace")
        if res.returncode != 0 or not (work / "patched_code.bin").exists():
            raise BuildError(f"armips 실패 ({source}):\n{res.stdout}{res.stderr}")
        if (work / "patched_code.bin").read_bytes() == original.read_bytes():
            raise BuildError(f"패치가 아무것도 바꾸지 않았다: {source}")
        out_bps.parent.mkdir(parents=True, exist_ok=True)
        if out_bps.suffix == ".ips":
            out_bps.write_bytes(make_ips(original.read_bytes(), (work / "patched_code.bin").read_bytes()))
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
        includes: dict[str, bytes] = {}
        for inc in meta.get("code_includes", []):
            table = json.loads((module_dir / inc["source"]).read_text(encoding="utf-8"))
            base = (extracted / "romfs" / inc["msbt_from"]).read_bytes()
            includes[inc["name"]] = patch_msbt(base, {k: v for k, v in table.items() if not k.startswith("_")})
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
    return made
