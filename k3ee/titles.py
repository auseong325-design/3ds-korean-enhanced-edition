"""configs/titles.json 읽기."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from k3ee.paths import CONFIGS


@lru_cache(maxsize=None)
def load_catalog(path: Path | None = None) -> dict:
    path = Path(path) if path else CONFIGS / "titles.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    known = {t["id"].upper() for t in catalog["titles"]}
    for name, group in catalog["groups"].items():
        missing = [t for t in group["titles"] if t.upper() not in known]
        if missing:
            raise ValueError(f"titles.json: 그룹 {name}에 titles 목록에 없는 ID가 있다: {missing}")
    return catalog


def find(title_id: str) -> dict | None:
    title_id = title_id.upper()
    for entry in load_catalog()["titles"]:
        if entry["id"].upper() == title_id:
            return entry
    return None


def region_of(title_id: str) -> str:
    """추출 폴더를 나눌 지역 이름. 목록에 없으면 'other'."""
    entry = find(title_id)
    return entry["region"] if entry else "other"


def version_str(version: int) -> str:
    """TMD 타이틀 버전(u16)을 major.minor.micro로."""
    return f"{version >> 10}.{(version >> 4) & 0x3F}.{version & 0xF}"


def lookup(name: str, region: str, kind: str) -> str:
    """이름·지역·종류로 타이틀 ID를 찾는다(코드에 ID를 적지 않으려고). 없거나 여럿이면 ValueError."""
    found = [t["id"].upper() for t in load_catalog()["titles"]
             if t["name"] == name and t["region"] == region and t["kind"] == kind]
    if len(found) != 1:
        raise ValueError(f"titles.json: {name}/{region}/{kind}가 {len(found)}개다")
    return found[0]
