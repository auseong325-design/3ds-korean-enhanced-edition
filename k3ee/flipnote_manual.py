"""Flipnote Studio 3D(미국판 v2128) 한국어 전자 설명서.

설명서(콘텐츠 1의 Manual.bcma)에는 USA_en·USA_es·USA_fr 세 언어와 공통 그림 묶음(Common_texture)이 있다.
한국 본체가 어느 언어를 여는지는 정해 두지 않으므로(한국어가 없으면 영어로 볼 것으로 본다 — 실기 미검증) USA_en 자리의
글을 한국어로 바꾸고 나머지 묶음은 그대로 둔다. 글은 modules/flipnote/manual/pages.json, 채우기는 k3ee.manual.fill_block.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .bcma import BcmaError, Layout, build_bcma, check_bcma, read_bcma
from .manual import FontMetrics, Page, check_page, fill_block, page_numbers, set_rows
from .paths import EXTRACTED, ROOT

MODULE = ROOT / "modules" / "flipnote" / "manual"
SOURCE = EXTRACTED / "usa" / "00040000000C6600_v2128" / "content1" / "romfs" / "Manual.bcma"
PREFIX = "USA_en"
# 한국어로 옮긴 뒤에도 남아도 되는 라틴 낱말(제품·형식·회사 이름, 주소, 단추 이름)
LATIN_OK = {"Nintendo", "NINTENDO", "Mii", "UGC", "GIF", "AVI", "JPEG", "SD", "HOME", "DSi", "DS", "OK", "XL", "CTR", "JKZE",
            "www", "nintendo", "com", "ippolicy", "SUPPORT", "COM", "EU", "A", "B", "C", "N"}
_LATIN = re.compile(r"[A-Za-z]{2,}")


def _leftover(text: str) -> list[str]:
    return sorted({w for w in _LATIN.findall(text) if w not in LATIN_OK})


def _fill(page: Page, name: str, text, font: FontMetrics, keep_words: bool) -> None:
    if isinstance(text, list):                  # 줄마다 직접 정한 글(한 줄에 글 상자가 여럿인 상자)
        set_rows(page.block(name), text, font)
        return
    if not keep_words:
        fill_block(page.block(name), text, font)
        return
    saved = {n: [(m, bytes(raw)) for m, raw in layout.sections] for n, layout in page.layouts.items()}
    try:
        fill_block(page.block(name), text, font, keep_words=True)
    except BcmaError:
        for n, layout in page.layouts.items():
            layout.sections[:] = [(m, bytearray(raw)) for m, raw in saved[n]]
        fill_block(page.block(name), text, font)


def build(font: FontMetrics, source: bytes | None = None, module_dir: Path = MODULE) -> tuple[bytes, dict]:
    """(Manual.bcma, 보고). 채우지 못한 상자·남은 영어·넘친 줄이 있으면 BcmaError."""
    spec = json.loads((module_dir / "pages.json").read_text(encoding="utf-8"))
    arcs = read_bcma(source if source is not None else SOURCE.read_bytes())
    keep_words = bool(spec.get("keep_latin_words"))
    report: dict = {"problems": [], "filled": 0}
    out = {name: dict(files) for name, files in arcs.items()}
    for size in ("large", "small"):
        files = dict(arcs[f"{PREFIX}_{size}.arc"])
        for number in page_numbers(files):
            key = f"{number:03d}"
            page = Page(files, number, size)
            for name, text in spec.get(key, {}).items():
                if isinstance(text, dict):
                    text = text[size]
                if isinstance(text, str):
                    text = re.sub(r"\{>\}[ \t]+", "{>}", text)      # 아이콘 뒤 공백은 줄 나누기와 맞지 않는다
                try:
                    _fill(page, name, text, font, keep_words)
                    report["filled"] += 1
                except (BcmaError, KeyError) as exc:
                    report["problems"].append(f"{key}({size})/{name}: {exc}")
            report["problems"] += check_page(page, font)
            for layout in page.layouts.values():
                for pane in layout.panes:
                    if pane.kind == "txt1" and _leftover(pane.text):
                        report["problems"].append(f"{key}({size})/{pane.name}: 옮기지 않은 글 {_leftover(pane.text)}")
            files.update(page.to_files())
        out[f"{PREFIX}_{size}.arc"] = files

    index = Layout(arcs[f"{PREFIX}_index.arc"]["blyt/Index.bclyt"])
    for name, text in spec.get("titles", {}).items():
        if font.missing(text):
            raise BcmaError(f"{name}: 본체 글꼴에 없는 글자 {font.missing(text)}")
        index.find(name).text = text
    for pane in index.panes:
        if pane.kind == "txt1" and pane.name != "Category_000" and _leftover(pane.text):
            report["problems"].append(f"목차 {pane.name}: 옮기지 않은 글 {pane.text!r}")
    out[f"{PREFIX}_index.arc"] = {"blyt/Index.bclyt": index.to_bytes()}

    if report["problems"]:
        raise BcmaError("설명서를 채우지 못했다:\n  " + "\n  ".join(report["problems"]))
    data = build_bcma(out)
    problems = check_bcma(data)
    if problems:
        raise BcmaError("다시 묶은 설명서에 문제가 있다: " + "; ".join(problems[:5]))
    return data, report
