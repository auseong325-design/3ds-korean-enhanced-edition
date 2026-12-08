"""Flipnote Studio 3D(미국판 v2128) 한국어 전자 설명서.

설명서(콘텐츠 1의 Manual.bcma)에는 USA_en·USA_es·USA_fr 세 언어와 공통 그림 묶음(Common_texture)이 있다.
USA_en 쪽의 글을 그 자리에서 한국어로 바꾼다. 글은 modules/flipnote/manual/pages.json, 채우기는 k3ee.manual.fill_block.

언어 자리(2026-11-30): 설명서 보기는 언어 묶음에 맞는 공유 글꼴을 고른다. 한국어를 USA_en 자리에 둔 채로는 Azahar 한국 HOME에서
목차 한글이 ｢?｣로 나왔다(workspace/build/flipnote-manual/azahar_before_usa_en_toc.jpg). 그래서 다 만든 뒤 korean_slot()으로
정발 한국판 단일 언어 설명서와 같은 짜임(BcmaInfo + KOR_ko_index·large·small·texture)으로 옮긴다: BcmaInfo는 정발 한국판 것
(본체 설정 v7168) 그대로, 그림 묶음은 정발 BcmaInfo가 KOR_ko_texture 하나만 가리키므로 Common_texture와 USA_en_texture를 합친다
(이름이 겹치지 않는다). 한국 본체에서 고를 수 없는 프랑스어·스페인어 묶음은 뺀다.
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


def _bullet_panes(page: Page, name: str) -> list[tuple[object, float]]:
    """줄 첫 글 상자가 글머리표 한 글자(•·◆·①…)이고 뒤에 글 상자가 더 있는 줄의 그 글머리표 상자와 원래 자리(tx)."""
    out = []
    for row in page.block(name).rows:
        if len(row.texts) > 1 and 0 < len(row.texts[0].text.strip()) <= 2:
            out.append((row.texts[0], row.texts[0].tx))
    return out


def _fill(page: Page, name: str, text, font: FontMetrics, keep_words) -> None:
    if isinstance(text, list):                  # 줄마다 직접 정한 글(한 줄에 글 상자가 여럿인 상자)
        block = page.block(name)
        starts = {id(row): min(p.x for p in row.texts + row.pictures) for row in block.rows if row.pictures}
        numbered = {id(row): [p.x for p in row.texts] for row in block.rows
                    if len(row.texts) > 1 and not row.pictures and 0 < len(row.texts[0].text.strip()) <= 2}
        set_rows(block, text, font)
        # 번호·글머리표 줄(｢1｣｢.｣｢본문｣처럼 글 상자가 나뉜 줄)은 set_rows가 글 상자를 붙여 놓아 본문 들여쓰기가 원본보다 좁아지고
        # 다음 줄과 어긋난다. 번호가 그대로 짧으면 뒤 글 상자를 원래 자리로 돌린다(20쪽에서 확인).
        for row in block.rows:
            xs = numbered.get(id(row))
            if xs is None or not 0 < len(row.texts[0].text.strip()) <= 2:
                continue
            for before, pane, x in zip(row.texts, row.texts[1:], xs[1:]):
                end = before.x + font.width(before.text, before.font_size, before.char_space)
                if x > pane.x + 0.5 and end + 1 <= x:
                    right = pane.x + pane.width
                    pane.tx = pane.tx + (x - pane.x)
                    pane.width = max(right - pane.x, font.width(pane.text, pane.font_size, pane.char_space) + 1)
        # set_rows는 그림으로 시작하는 줄을 블록 왼쪽 끝(글머리표 칸)에서 시작한다. 원본 줄은 본문 들여쓰기에서 시작하므로
        # 그 줄만 원래 시작 자리로 민다(Azahar 12쪽 ｢칠 무늬로 설정｣ 마지막 줄에서 확인. 다른 설명서 결과는 그대로 두려고 여기서 고친다).
        for row in block.rows:
            if id(row) not in starts:
                continue
            shown = [p for p in row.texts if p.text] + [p for p in row.pictures if p.visible]
            first = min(shown, key=lambda p: p.x, default=None)
            delta = starts[id(row)] - first.x if first is not None and first in row.pictures else 0.0
            if delta > 0.5:
                for pane in row.texts + row.pictures:
                    pane.tx = pane.tx + delta
                for pane in row.texts:
                    pane.width = max(pane.width - delta, font.width(pane.text, pane.font_size, pane.char_space) + 1)
        return
    bullets = _bullet_panes(page, name)
    _fill_text(page, name, text, font, keep_words)
    # k3ee.manual의 내어쓰기 되돌리기(_unhang)는 줄이 둘 이상인 글머리표 상자에서 글머리표(x 8)를 본문 들여쓰기(x 19)로 옮겨
    # 본문 첫 글자와 겹치게 한다(Azahar 3·4쪽에서 확인). 다른 설명서의 결과를 바꾸지 않도록 여기서 글머리표만 원래 자리로 되돌린다.
    for pane, tx in bullets:
        if 0 < len(pane.text.strip()) <= 2:
            pane.tx = tx


def center_rows(page: Page, name: str, font: FontMetrics) -> None:
    """줄마다 글 상자 자리를 옮겨 글을 블록 가운데에 놓는다(원본 고객 지원 상자는 줄마다 가운데 맞춘 자리다)."""
    block = page.block(name)
    middle = (block.x + block.right) / 2
    for row in block.rows:
        for pane in row.texts:
            text = pane.text.rstrip("\n")
            if not text:
                continue
            right = pane.x + pane.width
            pane.tx = pane.tx + (middle - font.width(text, pane.font_size, pane.char_space) / 2 - pane.x)
            pane.width = right - pane.x


ICON_MAX = 32.0          # 글 줄 안의 아이콘 폭(이보다 넓은 그림은 화면 사진)
PARTICLES = ("을", "를", "이", "가", "은", "는", "의", "에", "로", "으로", "와", "과")


def carry_icons(page: Page, font: FontMetrics) -> int:
    """줄 끝 아이콘 뒤의 조사가 다음 줄 첫머리에 오면(｢…[아이콘] / 을 터치하면｣) 그 아이콘을 다음 줄 첫머리로 옮기고
    그 줄의 글을 아이콘 폭만큼 민다. 원본 줄 구조(그림이 그 줄 끝에 있는 팬)는 그대로 두고 자리만 바꾼다. 옮긴 수."""
    moved = 0
    for block in page.blocks:
        rows = [r for r in block.rows if any(p.text.strip() for p in r.texts)]       # 그림만 있는 줄(화면 사진)은 빼고
        for row, nxt in zip(rows, rows[1:]):
            shown = [p for p in row.texts if p.text.strip()] + [p for p in row.pictures if p.visible]
            texts = sorted((p for p in nxt.texts if p.text.strip()), key=lambda p: p.x)
            if not shown or not texts or nxt.marker is not None and nxt.marker.text.strip():
                continue
            icon = max(shown, key=lambda p: p.x)
            first = texts[0]
            if icon not in row.pictures or icon.width > ICON_MAX or not first.text.strip().startswith(PARTICLES):
                continue
            shift = icon.width + 2
            line_end = max(p.x + font.width(p.text, p.font_size, p.char_space) for p in texts) + shift
            if line_end > block.right + 2:          # 다음 줄에 들어가지 않으면 그대로 둔다
                continue
            start = first.x
            icon.ty = icon.ty - (nxt.y - row.y)
            icon.tx = icon.tx + (start - icon.x)
            for pane in nxt.texts + [p for p in nxt.pictures if p.visible]:
                if pane.x >= start - 0.5:
                    right = pane.x + pane.width
                    pane.tx = pane.tx + shift
                    if pane in nxt.texts:
                        pane.width = max(right - pane.x, font.width(pane.text, pane.font_size, pane.char_space) + 1)
            moved += 1
    return moved


def overlaps(page: Page, font: FontMetrics) -> list[str]:
    """한 줄 안에서 앞 글 상자의 글이 다음 글 상자 자리를 넘어가는 곳, 남은 {>}·{/} 표시."""
    problems = []
    for block in page.blocks:
        for row in block.rows:
            texts = sorted((p for p in row.texts if p.text), key=lambda p: p.x)
            for a, b in zip(texts, texts[1:]):
                end = a.x + font.width(a.text.rstrip("\n"), a.font_size, a.char_space)
                if end > b.x + 0.5:
                    problems.append(f"{block.name}: {a.text!r}의 끝({end:.1f})이 다음 글 {b.text[:6]!r}({b.x:.1f})과 겹친다")
            for p in row.texts:
                if "{>}" in p.text or "{/}" in p.text:
                    problems.append(f"{block.name}: 표시가 글로 남았다 {p.text[:20]!r}")
    return problems


def _fill_text(page: Page, name: str, text, font: FontMetrics, keep_words) -> None:
    if not keep_words:
        fill_block(page.block(name), text, font)
        return
    saved = {n: [(m, bytes(raw)) for m, raw in layout.sections] for n, layout in page.layouts.items()}
    try:
        fill_block(page.block(name), text, font, keep_words=keep_words)
    except BcmaError:
        for n, layout in page.layouts.items():
            layout.sections[:] = [(m, bytearray(raw)) for m, raw in saved[n]]
        fill_block(page.block(name), text, font)


def korean_slot(arcs: dict[str, dict[str, bytes]]) -> dict[str, dict[str, bytes]]:
    """USA_en 자리에 한국어를 넣은 묶음들 → 정발 한국판 단일 언어 설명서 짜임(BcmaInfo는 정발 한국판 것, 그림은 한 묶음)."""
    from .plaza_manual import _extracted
    from .titles import lookup
    korean_info = read_bcma(_extracted(lookup("System Settings (mset)", "kor", "app"), 7168,
                                       "content1/romfs/Manual.bcma"))["BcmaInfo.arc"]
    common, own = arcs["Common_texture.arc"], arcs[f"{PREFIX}_texture.arc"]
    if set(common) & set(own):
        raise BcmaError(f"그림 이름이 겹친다: {sorted(set(common) & set(own))[:5]}")
    return {"BcmaInfo.arc": korean_info,
            "KOR_ko_index.arc": arcs[f"{PREFIX}_index.arc"],
            "KOR_ko_large.arc": arcs[f"{PREFIX}_large.arc"],
            "KOR_ko_small.arc": arcs[f"{PREFIX}_small.arc"],
            "KOR_ko_texture.arc": {**common, **own}}


def build(font: FontMetrics, source: bytes | None = None, module_dir: Path = MODULE) -> tuple[bytes, dict]:
    """(Manual.bcma, 보고). 채우지 못한 상자·남은 영어·넘친 줄이 있으면 BcmaError."""
    spec = json.loads((module_dir / "pages.json").read_text(encoding="utf-8"))
    arcs = read_bcma(source if source is not None else SOURCE.read_bytes())
    keep_words = "numbers" if spec.get("keep_numbers") else bool(spec.get("keep_latin_words"))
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
                    if {f"{key}/{name}", f"{key}/{name}@{size}"} & set(spec.get("centered_blocks", [])):
                        center_rows(page, name, font)
                    report["filled"] += 1
                except (BcmaError, KeyError) as exc:
                    report["problems"].append(f"{key}({size})/{name}: {exc}")
            report["carried_icons"] = report.get("carried_icons", 0) + carry_icons(page, font)
            report["problems"] += check_page(page, font)
            report["problems"] += [f"{key}({size})/{p}" for p in overlaps(page, font)]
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
    data = build_bcma(korean_slot(out))
    problems = check_bcma(data)
    if problems:
        raise BcmaError("다시 묶은 설명서에 문제가 있다: " + "; ".join(problems[:5]))
    return data, report
