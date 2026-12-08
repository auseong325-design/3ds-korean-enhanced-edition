"""본체 설정(mset) 전자 설명서의 한국어 완전판(Manual.bcma)과 설명서 업데이트 CIA.

정발 한국판(0004001000027000 v7168)의 설명서는 28쪽으로, 일본판(0004001000020000 v12289, 32쪽)에 있는
｢닌텐도 네트워크 ID란?｣·｢ID를 등록하기｣·｢ID 설정을 변경하기｣·｢PC에서의 microSD 카드 관리｣ 4쪽이 없고, 개요 쪽
(본체 설정에 대하여, 데이터 관리란?)에서도 두 기능이 빠져 있다. 이 프로젝트가 두 기능을 되살렸으므로(modules/mset의
NNID·mcopy 패치) HOME 메뉴 설명서 완전판(k3ee/home_manual.py)과 같은 방법으로 일본판 틀에 정발 쪽을 짝지어 넣는다.
빠진 쪽과 개요, 라쿠라쿠 무선 스타트 설정 순서와 Miiverse 제한 목록을 한국어로 채운다.
본문은 modules/mset/manual/pages.json, 새 그림은 pictures.json.

｢PC에서의 microSD 카드 관리｣ 쪽은 일본판(구형·New 공통 설명서)처럼 모든 기종에 두고 첫 줄에 New 3DS 계열 전용이라고 적는다.
기능 자체는 본체 설정이 New 3DS에서만 버튼을 보여 준다(mset의 순정 검사 0x194C24, modules/mset는 지역 검사만 푼다).
"""

from __future__ import annotations

import json
from pathlib import Path

from .home_manual import _textures, build_manual_update_cia
from .manual import FontMetrics, build_korean_manual
from .manual_pics import build_pictures
from .paths import ROOT
from .plaza_manual import _extracted, korean_font
from .shotedit import TextPainter
from .titles import lookup

MODULE = ROOT / "modules" / "mset" / "manual"
NAME = "System Settings (mset)"
BASE_TITLE = int(lookup(NAME, "kor", "app"), 16)
UPDATE_TITLE = int(lookup(NAME, "kor", "update"), 16)
SOURCES = {
    "donor": (lookup(NAME, "jpn", "app"), 12289, "content1/romfs/Manual.bcma"),       # 일본판 본체 설정 설명서(32쪽)
    "korean_base": (lookup(NAME, "kor", "app"), 7168, "content1/romfs/Manual.bcma"),   # 정발 한국판(28쪽)
}
UPDATE_VERSION = 1024          # 1.0.0. 업데이트 타이틀 버전(본편 v7168과 따로 센다)
NEW_PAGES = ("002", "003", "004", "022")        # 정발 한국판에 없던 쪽(일본판 파일 번호)
CHANGED_PAGES = ("001", "007", "016", "019")    # 개요, 라쿠라쿠 설정 순서, 청소년 보호 제한 목록


def build(module_dir: Path = MODULE, *, text_only: bool = False) -> tuple[bytes, dict]:
    """(Manual.bcma, 보고)."""
    data = {key: _extracted(*src) for key, src in SOURCES.items()}
    font = korean_font()
    spec = {k: v for k, v in json.loads((module_dir / "pages.json").read_text(encoding="utf-8")).items() if not k.startswith("_")}
    if text_only:
        return build_korean_manual(data["donor"], data["korean_base"], spec, FontMetrics(font), text_only=True)
    recipe = json.loads((module_dir / "pictures.json").read_text(encoding="utf-8"))
    pictures = build_pictures(recipe, {"jp": _textures(data["donor"]), "kr": _textures(data["korean_base"])}, TextPainter(font))
    manual, report = build_korean_manual(data["donor"], data["korean_base"], spec, FontMetrics(font), pictures=pictures)
    report["pictures"] = sorted(pictures)
    return manual, report


def build_update_cia(manual: bytes, out: Path, work: Path) -> dict:
    """정발 본편(v7168, 닌텐도 CDN 원본)으로 설명서만 바꾼 업데이트 타이틀 0004000E00027000의 CIA를 만든다."""
    return build_manual_update_cia(manual, out, work, BASE_TITLE, SOURCES["korean_base"][1], UPDATE_TITLE, UPDATE_VERSION)
