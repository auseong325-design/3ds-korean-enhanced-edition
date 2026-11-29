"""시스템 모듈 패치(modules/ns, modules/act 등): 만들기, SD의 luma/sysmodules에 올리기·내리기.

시스템 모듈 패치는 본체 시동이나 계정에 쓰이는 모듈을 고치므로 관리 앱에 넣지 않고 PC에서 고른 것만 올린다
(scripts/build_sysmodule_patch.py). 다른 프로젝트(Nimbus·NetPass 등)의 같은 파일이 있으면 `<파일>.before-k3ee`로 보관하고
병합한다. 같은 바이트를 다르게 고치면 ValueError로 멈춘다. `<파일>.k3ee`에 이 프로젝트가 쓴 파일의 sha256을 적어,
그 뒤 다른 프로젝트가 파일을 덮어썼는지 알아본다(덮어썼으면 그것을 새 보관본으로 삼아 다시 병합한다).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .build import BuildError, assemble, find_extracted
from .ips import make_ips, merge_ips
from .paths import ROOT

MODULES = ROOT / "modules"
BASE_SUFFIX = ".before-k3ee"
MARK_SUFFIX = ".k3ee"


def module_meta(name: str) -> dict:
    meta = json.loads((MODULES / name / "module.json").read_text(encoding="utf-8"))
    if not meta.get("luma_path", "").startswith("luma/sysmodules/"):
        raise BuildError(f"{name}: 시스템 모듈 패치가 아니다(luma_path)")
    return meta


def build(name: str) -> tuple[bytes, bytes, dict]:
    """(원본 code.bin, IPS, module.json)."""
    meta = module_meta(name)
    code_path = find_extracted(meta["title_id"], meta["version"]) / "exefs" / "code.bin"
    original = code_path.read_bytes()
    if hashlib.sha256(original).hexdigest() != meta["code_sha256"]:
        raise BuildError(f"{name}: code.bin이 module.json의 해시와 다르다(다른 버전)")
    patched = assemble(code_path, MODULES / name / meta["code_patch"])
    if patched == original:
        raise BuildError(f"{name}: 패치가 아무것도 바꾸지 않았다")
    return original, make_ips(original, patched, merge_gap=0), meta


def _paths(sd: Path, rel: str) -> tuple[Path, Path, Path]:
    target = sd / rel
    return target, target.with_name(target.name + BASE_SUFFIX), target.with_name(target.name + MARK_SUFFIX)


def deploy(sd: Path, original: bytes, ours: bytes, rel: str) -> str:
    target, base, mark = _paths(sd, rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        current = target.read_bytes()
        mine = mark.exists() and mark.read_text().strip() == hashlib.sha256(current).hexdigest()
        if not mine:                                  # 다른 프로젝트의 파일(또는 그쪽이 새로 덮어쓴 것): 보관하고 병합
            base.write_bytes(current)
    foreign = base.read_bytes() if base.exists() else None
    result = merge_ips(original, foreign, ours) if foreign else ours
    target.write_bytes(result)
    if target.read_bytes() != result:
        raise BuildError(f"{target}: 쓴 내용이 다르다")
    mark.write_text(hashlib.sha256(result).hexdigest())
    return "다른 프로젝트의 파일과 병합" if foreign else "새로 올림"


def remove(sd: Path, rel: str) -> str:
    target, base, mark = _paths(sd, rel)
    if not mark.exists():
        return "이 프로젝트가 올린 파일이 없다"
    mine = target.exists() and mark.read_text().strip() == hashlib.sha256(target.read_bytes()).hexdigest()
    if mine:
        if base.exists():
            target.write_bytes(base.read_bytes())
        else:
            target.unlink()
    if base.exists():
        base.unlink()
    mark.unlink()
    return "내림" if mine else "다른 프로젝트가 파일을 바꿔 그대로 두고 표시만 지움"


def state(sd: Path, rel: str) -> str:
    target, base, mark = _paths(sd, rel)
    if not mark.exists():
        return "다른 프로젝트의 파일만 있음" if target.exists() else "없음"
    if not target.exists():
        return "이 프로젝트 표시만 남음(파일이 지워짐)"
    mine = mark.read_text().strip() == hashlib.sha256(target.read_bytes()).hexdigest()
    if not mine:
        return "다른 프로젝트가 덮어씀(다시 올리면 병합)"
    return "올라가 있음(병합)" if base.exists() else "올라가 있음"
