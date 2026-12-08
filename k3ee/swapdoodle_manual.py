"""일러스트 교환 일기(일본판 v4176) 한국어 전자 설명서.

설명서(콘텐츠 1의 Manual.bcma)에는 JPN_ja 한 언어와 그림 묶음뿐이다(13쪽, 큰 글자·작은 글자). 한국판이 없는 앱이라
짝지을 정발 쪽이 없으므로 일본어 쪽의 글을 그 자리에서 한국어로 바꾼다(쪽 수·조각 수·그림 자리는 원본과 같다).

언어 자리는 KOR_ko로 옮긴다: 한국 본체(Azahar 한국 NAND)는 언어가 JPN_ja 하나뿐인 설명서도 열지만 글꼴을 그 언어(일본어 공유 글꼴)로
골라 한글이 ｢?｣로 나온다. 레이아웃은 모두 같은 이름(cbf_std.bcfnt)을 가리키고 언어·지역은 BcmaInfo만 적으므로, 묶음 이름을
KOR_ko_*로 바꾸고 BcmaInfo는 정발 한국판 설명서(본체 설정 v7168, 어느새 교환 일기 v1056과 바이트가 같다)의 것을 그대로 쓴다.

글은 modules/swapdoodle/manual/pages.json, 사진 속 글자는 pictures.json(k3ee.manual_pics: 일본어를 지우고 앱의 한국어 문구를
본체 공유 글꼴로 얹거나, 손글씨 일기는 안내 편지와 같은 정발 필체로 다시 쓴다). 용어는 앱 한국어 문구(modules/swapdoodle/strings)와
정발 한국판 어느새 교환 일기 설명서(00040000000CC900 v1056)를 따른다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .bcma import BcmaError, Layout, build_bcma, check_bcma, read_bcma
from .manual import FontMetrics, Page, Row, check_page, fill_block, page_numbers, set_rows
from .manual_pics import build_pictures
from .paths import EXTRACTED, ROOT
from .titles import find, lookup

MODULE = ROOT / "modules" / "swapdoodle" / "manual"
NAME = "Swapdoodle (イラスト交換日記)"           # configs/titles.json의 이름(일본판)
TITLE = lookup(NAME, "jpn", "eshop-app")
VERSION = find(TITLE)["input_version"]
SOURCE = EXTRACTED / "jpn" / f"{TITLE}_v{VERSION}" / "content1" / "romfs" / "Manual.bcma"
PREFIX = "JPN_ja"
KOREAN = "KOR_ko"                                # 만든 설명서의 언어 자리(정발 한국판 단일 언어 설명서와 같다)
KOREAN_INFO = (lookup("System Settings (mset)", "kor", "app"), 7168, "content1/romfs/Manual.bcma")   # 정발 BcmaInfo를 빌릴 곳
_JAPANESE = re.compile("[ぁ-ゖァ-ヺー㐀-鿿ｦ-ﾝ]")   # 가나·장음·한자·반각 가나(｢｣・는 한국어에도 쓴다)


def leftover(text: str) -> list[str]:
    return sorted(set(_JAPANESE.findall(text)))


def _detach_dividers(block) -> None:
    """블록보다 넓은 그림(쪽 폭 구분선)이 글 줄과 같은 높이라 그 줄에 묶였으면 따로 그림만 있는 줄로 뗀다.
    그림만 있는 줄은 채우기·줄 정하기가 건드리지 않으므로 구분선이 옮겨지거나 숨겨지지 않는다(작은 글자 쪽에서 생긴다)."""
    extra = []
    for row in block.rows:
        wide = [p for p in row.pictures if p.width > block.width + 10]
        if wide and (row.texts or row.marker):
            row.pictures = [p for p in row.pictures if p not in wide]
            extra.append(Row(row.y, None, [], wide, []))
    if extra:
        block.rows = sorted(block.rows + extra, key=lambda r: r.y)


def _set_panes(block, rows: list[list[str]], font: FontMetrics) -> None:
    """글 상자의 자리는 그대로 두고 글자만 바꾼다(｢電 話 受 付 時 間｣처럼 한 글자씩 벌려 놓은 이름표용)."""
    text_rows = [row for row in block.rows if row.texts]
    if len(rows) > len(text_rows):
        raise BcmaError(f"{block.name}: 줄이 {len(rows)}개인데 원본 글 줄은 {len(text_rows)}개다")
    for row, panes in zip(text_rows, rows):
        if len(panes) != len(row.texts):
            raise BcmaError(f"{block.name}: {panes!r}의 칸 수가 그 줄의 글 상자 수 {len(row.texts)}와 다르다")
        for pane, text in zip(row.texts, panes):
            if font.missing(text):
                raise BcmaError(f"{block.name}: 본체 글꼴에 없는 글자 {font.missing(text)}")
            pane.text = text
    for row in text_rows[len(rows):]:
        for pane in row.texts:
            pane.text = ""


def _set_items(block, items: list[list[str]], font: FontMetrics, keep_words: bool) -> None:
    """앞머리 칸이 따로 있는 항목 목록(대시 목록의 ｢-｣, 단계 번호 ｢1｣·｢.｣, ｢※｣ 뒤의 빈 칸)을 원본 자리 그대로 채운다.

    글 상자가 둘 이상인 줄이 항목의 첫 줄이다. 그 줄에서 가장 넓은 글 상자가 본문 자리이고 나머지 상자에는 x 순서대로
    앞머리 글(항목의 마지막 앞 칸들)을 넣는다. 본문은 그 줄과 다음 첫 줄 전까지의 줄에 블록 폭대로 나눠 넣고 양쪽 맞춤한다.
    자동 채우기와 달리 내어 놓은 앞머리 칸을 옮기지 않는다."""
    from .manual import LINE_SLACK, _set_line, break_lines
    text_rows = [row for row in block.rows if row.texts]
    starts = [i for i, row in enumerate(text_rows) if len(row.texts) > 1]
    if len(starts) != len(items):
        raise BcmaError(f"{block.name}: 항목이 {len(items)}개인데 원본 항목 첫 줄은 {len(starts)}개다")
    for n, (start, item) in enumerate(zip(starts, items)):
        end = starts[n + 1] if n + 1 < len(starts) else len(text_rows)
        lead = text_rows[start]
        body_pane = max(lead.texts, key=lambda p: p.width)
        heads = [p for p in lead.texts if p is not body_pane]
        *prefix, body = item
        if len(prefix) != len(heads):
            raise BcmaError(f"{block.name}: {item[:-1]!r}의 앞머리 칸 수가 원본 {len(heads)}와 다르다")
        for pane, value in zip(heads, prefix):
            pane.text = value
        panes = [body_pane] + [row.texts[0] for row in text_rows[start + 1:end]]
        if font.missing(body):
            raise BcmaError(f"{block.name}: 본체 글꼴에 없는 글자 {font.missing(body)}")
        widths = [min(block.right + LINE_SLACK, p.x + p.width) - p.x - 1 for p in panes]
        lines: list[str] = []
        for piece in body.split("{/}"):                 # {/}: 다음 조각은 새 줄에서(한 글자만 넘어가는 것을 막을 때)
            lines += break_lines(piece.strip(), widths[len(lines):] or widths[-1:], body_pane.font_size, font, keep_words)
        if len(lines) > len(panes):
            raise BcmaError(f"{block.name}: 항목 {n + 1}의 줄이 모자란다({len(lines)}/{len(panes)})")
        for k, pane in enumerate(panes):
            line = lines[k] if k < len(lines) else ""
            _set_line(pane, line, None if k >= len(lines) - 1 else block.right - pane.x, font)


def _center(block, font: FontMetrics) -> None:
    """가운데 맞춘 제목(고리 달린 상자의 제목): 원본은 줄마다 글 상자 자리를 옮겨 가운데에 두었으므로 한국어 줄도 블록 가운데로 옮긴다."""
    for row in block.rows:
        if len(row.texts) != 1 or not row.texts[0].text.strip():
            continue
        pane = row.texts[0]
        text = pane.text.rstrip("\n")
        width = font.width(text, pane.font_size, pane.char_space)
        pane.tx = pane.tx + (block.x + (block.width - width) / 2 - pane.x)


def _fill(page: Page, name: str, text, font: FontMetrics, keep_words: bool) -> None:
    _detach_dividers(page.block(name))
    if isinstance(text, dict) and "panes" in text:
        _set_panes(page.block(name), text["panes"], font)
        return
    if isinstance(text, dict) and "items" in text:
        _set_items(page.block(name), text["items"], font, keep_words)
        return
    if isinstance(text, list):                  # 줄마다 직접 정한 글(아이콘이 낀 줄·번호 줄·낱말 사이로 나눌 제목)
        set_rows(page.block(name), text, font, unhang=True)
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


def _textures(arcs: dict) -> dict[str, bytes]:
    return {path.split("/")[-1]: blob for path, blob in arcs[f"{PREFIX}_texture.arc"].items()}


def build(font: FontMetrics, painter=None, source: bytes | None = None, module_dir: Path = MODULE) -> tuple[bytes, dict]:
    """(Manual.bcma, 보고). 채우지 못한 상자·남은 일본어·넘친 줄이 있으면 BcmaError. painter(TextPainter)가 있으면 그림도 바꾼다."""
    spec = json.loads((module_dir / "pages.json").read_text(encoding="utf-8"))
    arcs = read_bcma(source if source is not None else SOURCE.read_bytes())
    keep_words = bool(spec.get("keep_latin_words"))
    report: dict = {"problems": [], "filled": 0, "pictures": []}
    out = {name: dict(files) for name, files in arcs.items()}
    for size in ("large", "small"):
        files = dict(arcs[f"{PREFIX}_{size}.arc"])
        for number in page_numbers(files):
            key = f"{number:03d}"
            page = Page(files, number, size)
            for name, text in spec.get(key, {}).items():
                if isinstance(text, dict) and size in text:      # 글자 크기별로 다를 때
                    text = text[size]
                if isinstance(text, str):
                    text = re.sub(r"\{>\}[ \t]+", "{>}", text)      # 아이콘 뒤 공백은 줄 나누기와 맞지 않는다
                try:
                    _fill(page, name, text, font, keep_words)
                    report["filled"] += 1
                except (BcmaError, KeyError, ValueError) as exc:
                    report["problems"].append(f"{key}({size})/{name}: {exc}")
            for name in spec.get("center", {}).get(key, []):
                _center(page.block(name), font)
            report["problems"] += [f"{key}({size}) {p}" for p in check_page(page, font)]
            for layout in page.layouts.values():
                for pane in layout.panes:
                    if pane.kind == "txt1" and leftover(pane.text):
                        report["problems"].append(f"{key}({size})/{pane.name}: 옮기지 않은 글 {pane.text.strip()[:20]!r}")
            files.update(page.to_files())
        out[f"{PREFIX}_{size}.arc"] = files

    index = Layout(arcs[f"{PREFIX}_index.arc"]["blyt/Index.bclyt"])
    for name, text in spec.get("titles", {}).items():
        if font.missing(text):
            raise BcmaError(f"{name}: 본체 글꼴에 없는 글자 {font.missing(text)}")
        index.find(name).text = text
    for pane in index.panes:
        if pane.kind == "txt1" and leftover(pane.text):
            report["problems"].append(f"목차 {pane.name}: 옮기지 않은 글 {pane.text!r}")
    out[f"{PREFIX}_index.arc"] = {"blyt/Index.bclyt": index.to_bytes()}

    recipe_path = module_dir / "pictures.json"
    if painter is not None and recipe_path.exists():
        recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
        pictures = build_pictures(recipe, {"jp": _textures(arcs)}, painter)
        texture = dict(arcs[f"{PREFIX}_texture.arc"])
        for file, blob in pictures.items():
            path = next(p for p in texture if p.split("/")[-1] == file)
            texture[path] = blob
        out[f"{PREFIX}_texture.arc"] = texture
        report["pictures"] = sorted(pictures)

    if report["problems"]:
        raise BcmaError("설명서를 채우지 못했다:\n  " + "\n  ".join(report["problems"]))
    from .plaza_manual import _extracted
    korean_info = read_bcma(_extracted(*KOREAN_INFO))["BcmaInfo.arc"]
    if set(out) != {"BcmaInfo.arc"} | {f"{PREFIX}_{part}.arc" for part in ("index", "large", "small", "texture")}:
        raise BcmaError(f"묶음 짜임이 예상과 다르다: {sorted(out)}")
    out = {"BcmaInfo.arc": korean_info} | {f"{KOREAN}_{part}.arc": out[f"{PREFIX}_{part}.arc"]
                                            for part in ("index", "large", "small", "texture")}
    data = build_bcma(out)
    problems = check_bcma(data)
    if problems:
        raise BcmaError("다시 묶은 설명서에 문제가 있다: " + "; ".join(problems[:5]))
    return data, report


def build_default() -> tuple[bytes, dict]:
    """본체 공유 글꼴(한국)로 글과 그림을 모두 바꾼 설명서."""
    from .plaza_manual import korean_font
    from .shotedit import TextPainter
    font = korean_font()
    return build(FontMetrics(font), TextPainter(font))
