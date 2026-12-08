"""마리오와 함께 사진(미국판 v0) 한국어 전자 설명서.

설명서(콘텐츠 1의 Manual.bcma)에는 USA_en·USA_fr·USA_es 세 언어와 공통 그림 묶음(Common_texture)이 있다(6쪽, 큰 글자·작은 글자).
한국판이 없는 앱이라 짝지을 정발 쪽이 없으므로 영어 쪽(USA_en)의 글을 그 자리에서 한국어로 바꾸고, 언어 자리는 KOR_ko 하나로 둔다
(일러스트 교환 일기 설명서와 같은 이유: 설명서 보기는 언어 묶음에 맞는 공유 글꼴을 고른다 — docs/SWAPDOODLE.md 13절).
BcmaInfo는 정발 한국판 설명서(본체 설정 v7168)의 것을 쓴다. 그 BcmaInfo는 언어 그림 묶음 하나만 적으므로 Common_texture의 그림은
KOR_ko_texture.arc에 합친다(그림 바이트는 원본 그대로).

글은 modules/mario-photo/manual/pages.json, 그림은 pictures.json(k3ee.manual_pics). 용어는 앱 한국어 문구(modules/mario-photo/strings:
잡기·놓기·촬영·타이머 촬영·닌텐도 3DS 카메라·안쪽/바깥쪽 카메라·그만두기·저장)와 정발 한국판 설명서(안전을 위한 주의사항, 본체 설정의
｢외부 카메라 오차 수정｣)를 따른다. 화면 사진 속 앱 문구는 한국어 LayeredFS를 올린 앱을 격리 Azahar에서 찍은 화면(app 그림 묶음)에서
옮기고, 에뮬레이터에서 띄울 수 없는 화면(카드 인식 뒤의 버튼)은 앱의 한국어 글꼴과 같은 방법(본체 공유 글꼴 + 굵게 + 테두리)으로 그린다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .bcma import BcmaError, Layout, build_bcma, check_bcma, read_bcma
from .manual import FontMetrics, Page, Row, check_page, page_numbers
from .manual_pics import build_pictures
from .paths import BUILD, EXTRACTED, ROOT
from .swapdoodle_manual import _center, _fill
from .titles import find, lookup

MODULE = ROOT / "modules" / "mario-photo" / "manual"
NAME = "Photos with Mario"                       # configs/titles.json의 이름(미국판)
TITLE = lookup(NAME, "usa", "eshop-app")
VERSION = find(TITLE)["input_version"]
SOURCE = EXTRACTED / "usa" / f"{TITLE}_v{VERSION}" / "content1" / "romfs" / "Manual.bcma"
JAPANESE_SOURCE = EXTRACTED / "jpn" / f"{lookup('Photos with Mario (いっしょにフォト スーパーマリオ)', 'jpn', 'eshop-app')}_v0" / "content1" / "romfs" / "Manual.bcma"
APP_SHOTS = BUILD / "mario-photo-manual" / "app-shots"   # 한국어 앱 화면(격리 Azahar, 아래 화면 320x240을 156x117로 줄인 것)
PREFIX = "USA_en"
KOREAN = "KOR_ko"
KOREAN_INFO = (lookup("System Settings (mset)", "kor", "app"), 7168, "content1/romfs/Manual.bcma")
_LATIN_WORDS = re.compile(r"\b(?:Please|the|and|you|your|with|card|Cards?|photo|press|Press|to|of|is|are|can)\b")
# 그림 위에 얹은 설명 글(원본도 그림 안에 둔다): 겹침 검사에서 뺀다
INSIDE_PICTURE = {("004", "TextBox_02")}
PICTURE_TOUCH = 2


def leftover(text: str) -> list[str]:
    """옮기지 않은 영어 낱말(SUPPORT.NINTENDO.COM·URL·제품 코드·HOME·AR·SD·3DS 같은 고유 표기는 남는다)."""
    return sorted(set(_LATIN_WORDS.findall(text)))


def _detach_pictures(block) -> None:
    """글 줄과 같은 높이라 그 줄에 묶인 큰 그림(화면 사진·그림, 가로세로 60 이상)을 그림만 있는 줄로 뗀다.
    그림만 있는 줄은 채우기·줄 정하기가 건드리지 않는다(글 줄의 아이콘처럼 옮겨지지 않게)."""
    extra = []
    for row in block.rows:
        big = [p for p in row.pictures if p.width >= 60 and p.height >= 60]
        if big and (row.texts or row.marker):
            row.pictures = [p for p in row.pictures if p not in big]
            extra.append(Row(row.y, None, [], big, []))
    if extra:
        block.rows = sorted(block.rows + extra, key=lambda r: r.y)


def _center_group(block, font: FontMetrics) -> None:
    """아이콘 + 글 한 줄(｢⚠ 안전을 위한 주의사항｣)을 아이콘째 블록 가운데로 옮긴다(원본도 둘을 묶어 가운데에 두었다)."""
    row = next(r for r in block.rows if r.texts)
    pane = row.texts[0]
    icons = sorted(row.pictures, key=lambda p: p.x)
    text = pane.text.rstrip("\n")
    gap = pane.x - (icons[-1].x + icons[-1].width) if icons else 0
    total = sum(p.width for p in icons) + gap + font.width(text, pane.font_size, pane.char_space)
    x = block.x + (block.width - total) / 2
    for icon in icons:
        icon.tx = icon.tx + (x - icon.x)
        x = icon.x + icon.width
    pane.tx = pane.tx + (x + gap - pane.x)


def overlaps(page: Page, font: FontMetrics, number: str) -> list[str]:
    """글 상자의 글자가 화면 사진·그림(가로세로 40 이상, 보이는 것)에 걸치는지."""
    panes = [p for layout in page.layouts.values() for p in layout.panes if p.visible]
    pictures = [p for p in panes if p.kind == "pic1" and p.width >= 40 and p.height >= 40]
    # 화면 사진의 흰 테두리는 사진 칸보다 몇 화소 큰 틀(wnd1)로 따로 그린다(격리 Azahar에서 글이 이 틀에 걸친 것을 봤다).
    # 글 상자를 담는 큰 틀(회색·파란 상자)은 빼려고, 면적의 절반 넘게 사진이 차지하는 틀만 넣는다.
    def framed(frame) -> bool:
        return any(pic.x < frame.x + frame.width and frame.x < pic.x + pic.width and pic.y < frame.y + frame.height
                   and frame.y < pic.y + pic.height and pic.width * pic.height > frame.width * frame.height / 2 for pic in pictures)
    pictures += [p for p in panes if p.kind == "wnd1" and framed(p)]
    problems = []
    for block in page.blocks:
        if (number, block.name) in INSIDE_PICTURE:
            continue
        for row in block.rows:
            for pane in row.texts + ([row.marker] if row.marker else []):
                text = pane.text.replace("\n", "")
                if not text.strip():
                    continue
                x0, y0 = pane.x, pane.y
                x1, y1 = x0 + font.width(text, pane.font_size, pane.char_space), y0 + pane.font_size
                for pic in pictures:
                    # 틀 가장자리(그림자)에 2화소까지 닿는 것은 받아 준다
                    m = -PICTURE_TOUCH
                    if x0 < pic.x + pic.width + m and pic.x - m < x1 and y0 < pic.y + pic.height + m and pic.y - m < y1:
                        problems.append(f"{number}/{block.name}: {text!r}가 그림 {pic.name}에 걸친다")
    return problems


def _textures(arcs: dict, prefix: str) -> dict[str, bytes]:
    return {path.split("/")[-1]: blob for path, blob in arcs[f"{prefix}_texture.arc"].items()}


def app_shots() -> dict:
    """pictures.json의 app 그림 묶음: 격리 Azahar에서 찍은 한국어 앱 아래 화면(156x117 PNG) → {이름.bclim: PIL 그림}."""
    from PIL import Image
    return {f"{path.stem}.bclim": Image.open(path).convert("RGBA") for path in sorted(APP_SHOTS.glob("*.png"))}


def build(font: FontMetrics, painter=None, source: bytes | None = None, module_dir: Path = MODULE) -> tuple[bytes, dict]:
    """(Manual.bcma, 보고). 채우지 못한 상자·남은 영어·넘친 줄·그림과 겹친 글이 있으면 BcmaError."""
    spec = json.loads((module_dir / "pages.json").read_text(encoding="utf-8"))
    arcs = read_bcma(source if source is not None else SOURCE.read_bytes())
    keep_words = spec.get("keep_latin_words", False)
    report: dict = {"problems": [], "filled": 0, "pictures": []}
    out = {name: dict(files) for name, files in arcs.items()}
    for size in ("large", "small"):
        files = dict(arcs[f"{PREFIX}_{size}.arc"])
        for number in page_numbers(files):
            key = f"{number:03d}"
            page = Page(files, number, size)
            for block in page.blocks:
                _detach_pictures(block)
            for name, text in spec.get(key, {}).items():
                if isinstance(text, dict) and size in text:      # 글자 크기별로 다를 때
                    text = text[size]
                if isinstance(text, str):
                    text = re.sub(r"\{>\}[ \t]+", "{>}", text)
                try:
                    _fill(page, name, text, font, keep_words)
                    report["filled"] += 1
                except (BcmaError, KeyError, ValueError) as exc:
                    report["problems"].append(f"{key}({size})/{name}: {exc}")
            for name in spec.get("center", {}).get(key, []):
                _center(page.block(name), font)
            for name in spec.get("center_group", {}).get(key, []):
                _center_group(page.block(name), font)
            report["problems"] += [f"{key}({size}) {p}" for p in check_page(page, font)]
            report["problems"] += [f"({size}) {p}" for p in overlaps(page, font, key)]
            for layout in page.layouts.values():
                for pane in layout.panes:
                    if pane.kind == "txt1" and leftover(pane.text):
                        report["problems"].append(f"{key}({size})/{pane.name}: 옮기지 않은 글 {pane.text.strip()[:24]!r}")
            files.update(page.to_files())
        out[f"{PREFIX}_{size}.arc"] = files

    index = Layout(arcs[f"{PREFIX}_index.arc"]["blyt/Index.bclyt"])
    for name, text in spec.get("titles", {}).items():
        if font.missing(text):
            raise BcmaError(f"{name}: 본체 글꼴에 없는 글자 {font.missing(text)}")
        index.find(name).text = text
    for pane in index.panes:
        if pane.kind == "txt1" and pane.name != "Category_000" and leftover(pane.text):
            report["problems"].append(f"목차 {pane.name}: 옮기지 않은 글 {pane.text!r}")
    out[f"{PREFIX}_index.arc"] = {"blyt/Index.bclyt": index.to_bytes()}

    recipe_path = module_dir / "pictures.json"
    if painter is not None and recipe_path.exists():
        recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
        groups = {"us": _textures(arcs, PREFIX), "app": app_shots()}
        if JAPANESE_SOURCE.exists():
            groups["jp"] = _textures(read_bcma(JAPANESE_SOURCE.read_bytes()), "JPN_ja")
        pictures = build_pictures(recipe, groups, painter)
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
    expected = {"BcmaInfo.arc", "Common_texture.arc"} | {f"USA_{lang}_{part}.arc" for lang in ("en", "fr", "es")
                                                        for part in ("index", "large", "small", "texture")}
    if set(out) != expected:
        raise BcmaError(f"묶음 짜임이 예상과 다르다: {sorted(out)}")
    # 정발 한국판 BcmaInfo는 KOR_ko의 그림 묶음으로 KOR_ko_texture.arc 하나만 적는다(미국판은 Common_texture.arc + USA_en_texture.arc).
    # 그대로 두면 공통 그림 33장이 뜨지 않으므로(격리 Azahar에서 확인) 공통 그림을 KOR_ko_texture.arc에 합친다. 이름(timg/…)은 겹치지 않는다.
    texture = dict(out[f"{PREFIX}_texture.arc"])
    if set(texture) & set(out["Common_texture.arc"]):
        raise BcmaError("공통 그림과 언어 그림의 이름이 겹친다")
    texture.update(out["Common_texture.arc"])
    out = {"BcmaInfo.arc": korean_info} | {f"{KOREAN}_{part}.arc": out[f"{PREFIX}_{part}.arc"] for part in ("index", "large", "small")}
    out[f"{KOREAN}_texture.arc"] = dict(sorted(texture.items()))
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
