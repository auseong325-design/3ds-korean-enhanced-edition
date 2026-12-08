"""프로젝트 경로와 키 파일 위치."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT / "workspace"
DUMPS = WORKSPACE / "dumps"
EXTRACTED = WORKSPACE / "extracted"
BUILD = WORKSPACE / "build"
PRIVATE = WORKSPACE / "private"
CONFIGS = ROOT / "configs"


def ensure_boot9() -> Path | None:
    """pyctr가 boot9.bin을 찾도록 BOOT9_PATH를 맞춘다.

    우선순위: 이미 설정된 BOOT9_PATH → workspace/private/boot9.bin →
    pyctr 기본 위치(%APPDATA%/3ds, ~/.3ds, ~/3ds).
    찾은 경로를 돌려주고, 없으면 None.
    workspace/private/seeddb.bin이 있으면 SEEDDB_PATH로 알려 준다(시드 암호화 e숍 타이틀을 풀 때).
    """
    seeddb = PRIVATE / "seeddb.bin"
    if seeddb.is_file() and not os.environ.get("SEEDDB_PATH"):
        os.environ["SEEDDB_PATH"] = str(seeddb)
    env = os.environ.get("BOOT9_PATH")
    if env and Path(env).is_file():
        _tell_pyctr(Path(env))
        return Path(env)

    candidates = [PRIVATE / "boot9.bin", PRIVATE / "boot9_prot.bin"]
    appdata = os.environ.get("APPDATA")
    home = Path.home()
    for base in filter(None, [Path(appdata) / "3ds" if appdata else None, home / ".3ds", home / "3ds"]):
        candidates += [base / "boot9.bin", base / "boot9_prot.bin"]

    for path in candidates:
        if path.is_file():
            _tell_pyctr(path)
            return path
    return None


def _tell_pyctr(path: Path) -> None:
    """pyctr는 import 시점에 BOOT9_PATH를 한 번만 읽는다. 이미 import된 뒤여도 통하게 한다."""
    os.environ["BOOT9_PATH"] = str(path)
    engine = sys.modules.get("pyctr.crypto.engine")
    if engine is not None and str(path) not in engine.b9_paths:
        engine.b9_paths.insert(0, str(path))
