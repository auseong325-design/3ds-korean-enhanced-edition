"""기존 한국어판의 화면 자원을 해시로 확인하고 지역판 빌드에서 재사용한다."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .paths import CONFIGS, DUMPS, ensure_boot9

CONFIG = CONFIGS / "regional_reference.json"
CACHE = DUMPS / "regional-reference"


def _verified(data: bytes, expected: str, name: str) -> bytes:
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"기준 한국어판 자원의 해시가 다릅니다: {name}")
    return data


def reference_file(module: str, section: str, name: str) -> bytes:
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    path = CACHE / module / section / name
    if not path.is_file():
        raise FileNotFoundError(f"{path} 없음. scripts/build_regional_banners.py --import-only로 준비하세요.")
    return _verified(path.read_bytes(), config[module][section][name], f"{module}/{section}/{name}")


def home_banner(module: str) -> bytes:
    if module == "nintendo-zone-usa":
        # 두 지역 공통. 기존 한국어 CIA의 캐시에는 영문 로고에 흰 선이 남는다.
        from .build import find_extracted, module_meta
        from .paths import ROOT
        from .zone_cia import localize_banner

        meta = module_meta(ROOT / "modules/nintendo-zone")
        stock = find_extracted(meta["title_id"], meta["version"]) / "exefs/banner.bin"
        return localize_banner(stock.read_bytes())[0]
    return reference_file(module, "exefs", "banner")


def import_references(cia_dir: Path, config: dict) -> None:
    """소유자가 준비한 기존 한국어판 CIA에서 지정한 자원만 읽는다."""
    from pyctr.type.cia import CIAReader

    ensure_boot9()
    for module, entry in config.items():
        for section in ("exefs", "romfs"):
            if not entry[section]:
                continue
            source = entry.get("update", entry["base"]) if section == "romfs" else entry["base"]
            prefix = "/" if section == "romfs" else ""
            with CIAReader(cia_dir / source) as cia:
                files = getattr(cia.contents[0], section)
                for name, expected in entry[section].items():
                    with files.open(prefix + name) as stream:
                        data = _verified(stream.read(), expected, f"{source} {name}")
                    path = CACHE / module / section / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = path.with_suffix(path.suffix + ".tmp")
                    temporary.write_bytes(data)
                    temporary.replace(path)
