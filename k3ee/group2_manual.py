"""닌텐도 비디오·어느새 TV·애니메이션 채널 한국어 전자 설명서(콘텐츠 1의 Manual.bcma).

한국판이 없는 앱이라 짝지을 정발 쪽이 없으므로, 원본 한 언어(일본판 둘은 JPN_ja, 애니메이션 채널은 EUR_en)의 쪽에 한국어를
그 자리에서 채운다(쪽 수·조각 수·그림 자리는 원본과 같다 — 일러스트 교환 일기·마리오와 함께 사진 설명서와 같은 방법,
k3ee/swapdoodle_manual.py·k3ee/mario_photo_manual.py). 언어 자리는 KOR_ko로 옮기고 BcmaInfo는 정발 한국판 본체 설정 설명서(v7168)의
것을 그대로 쓴다. 그 BcmaInfo는 KOR_ko의 그림 묶음으로 KOR_ko_texture.arc 하나만 적으므로 원본의 공통 그림 묶음(애니메이션 채널의
Common_texture.arc·07_01.arc)은 KOR_ko_texture.arc에 합친다(이름이 겹치면 멈춘다).

글은 modules/<모듈>/manual/pages.json, 그림 속 글자는 pictures.json(k3ee.manual_pics). 그림 묶음 이름은 "src"(원본 언어 그림과 공통 그림)와
"app"(격리 Azahar에서 찍은 한국어 앱 화면을 그림 크기로 줄인 PNG, workspace/build/group2-manual/<모듈>/app-shots/)이다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .bcma import BcmaError, Layout, build_bcma, check_bcma, read_bcma
from .manual import FontMetrics, Page, check_page, page_numbers
from .manual_pics import build_pictures
from .paths import BUILD, EXTRACTED, ROOT
from .swapdoodle_manual import _center, _fill
from .titles import lookup

KOREAN = "KOR_ko"
KOREAN_INFO = (lookup("System Settings (mset)", "kor", "app"), 7168, "content1/romfs/Manual.bcma")
BADGE_USA = lookup("Nintendo Badge Arcade", "usa", "eshop-update")
BADGE_JPN = lookup("Nintendo Badge Arcade", "jpn", "eshop-update")
ANIMAL_PHOTO = lookup("Photos with Animal Crossing", "jpn", "eshop-app")
PIKMIN_PHOTO = lookup("Photos with Pikmin", "jpn", "eshop-app")
_JAPANESE = re.compile("[ぁ-ゖァ-ヺー㐀-鿿ｦ-ﾝ]")
_ENGLISH = re.compile(r"\b(?:the|and|you|your|this|that|with|to|of|is|are|can|will|for|be|on|in|or|from|Touch|Video|Videos|"
                      r"Back|Settings|Resume|Audio|Episode|Please|Select|Scroll|Play|Pause|Repeat|Open|Sleep|Mode|Online)\b")


@dataclass(frozen=True)
class Spec:
    module: str
    source: str                          # workspace/extracted 아래 Manual.bcma
    prefix: str                          # 채울 원본 언어 자리
    english: bool = False                # 원문이 영어(남은 영어 낱말로 확인)
    merge: tuple[str, ...] = ()          # KOR_ko_texture.arc에 합칠 공통 그림 묶음
    keep_english: frozenset = field(default_factory=frozenset)   # (쪽, 블록) 영어 그대로 두는 곳(라이선스 원문)
    fixed_pictures: bool = False        # 사진 옆 글을 바꿀 때 사진 좌표를 유지한다
    common_pages: str | None = None    # 목차와 같은 본문을 가진 앱의 모듈 이름

    @property
    def module_dir(self) -> Path:
        return ROOT / "modules" / self.module / "manual"

    @property
    def app_shots(self) -> Path:
        return BUILD / "group2-manual" / self.module / "app-shots"


SPECS = {
    "badge-arcade": Spec("badge-arcade", f"usa/{BADGE_USA}_v5136/content1/romfs/Manual.bcma", "USA_en",
                         english=True, merge=("Common_texture.arc",)),
    "badge-arcade-jpn": Spec("badge-arcade-jpn", f"jpn/{BADGE_JPN}_v5200/content1/romfs/Manual.bcma", "JPN_ja"),
    "animal-photo": Spec("animal-photo", f"jpn/{ANIMAL_PHOTO}_v0/content1/romfs/Manual.bcma", "JPN_ja", fixed_pictures=True),
    "pikmin-photo": Spec("pikmin-photo", f"jpn/{PIKMIN_PHOTO}_v0/content1/romfs/Manual.bcma", "JPN_ja",
                         fixed_pictures=True, common_pages="animal-photo"),
    "nintendo-video": Spec("nintendo-video", "jpn/000400000004A900_v3072/content1/romfs/Manual.bcma", "JPN_ja"),
    "itsunoma-tv": Spec("itsunoma-tv", "jpn/0004000000034700_v3072/content1/romfs/Manual.bcma", "JPN_ja"),
    "anime-channel": Spec("anime-channel", "eur/0004000000141200_v16/content1/romfs/Manual.bcma", "EUR_en", english=True,
                          merge=("Common_texture.arc", "07_01.arc"),
                          keep_english=frozenset({("009", "TextBox_02")})),
}


def leftover(spec: Spec, text: str) -> list[str]:
    """옮기지 않은 원문 글자·낱말(영어 원문은 흔한 낱말로 본다. URL·제품 코드·저작권 줄은 걸리지 않는다)."""
    if spec.english:
        return sorted(set(_ENGLISH.findall(text)))
    return sorted(set(_JAPANESE.findall(text)))


def _textures(arcs: dict, names) -> dict[str, bytes]:
    out = {}
    for name in names:
        for path, blob in arcs[name].items():
            file = path.split("/")[-1]
            if file in out:
                raise BcmaError(f"그림 이름이 겹친다: {file}")
            out[file] = blob
    return out


PICTURE_GAP = 4          # 글과 옆 그림 사이


def _big_pictures(page: Page, block) -> list:
    """블록의 글 줄과 같은 높이에 놓인 큰 그림(화면 사진 등, 가로세로 40 이상)."""
    pics = [p for row in block.rows for p in row.pictures if p.width >= 40 and p.height >= 40]
    pics += [p for p in page.unassigned if p.kind == "pic1" and p.width >= 40 and p.height >= 40
             and p.x < block.right and p.x + p.width > block.x and p.y < block.y + block.height and p.y + p.height > block.y]
    # 쪽 폭 전체를 덮는 원본 상단 바탕 위에는 본문이 놓인다.
    return [p for p in pics if not (p.x == 0 and p.y == 0 and p.width >= 320)]


def _row_widths(page: Page, block) -> list[float]:
    """글 줄마다 쓸 수 있는 폭: 오른쪽에 그림이 겹치는 줄은 그림 왼쪽까지."""
    pics = _big_pictures(page, block)
    widths = []
    for row in block.rows:
        if not row.texts:
            continue
        x0 = row.texts[0].x
        size = row.texts[0].font_size
        right = block.right
        for pic in pics:
            if pic.x > x0 + 20 and pic.y < row.y + size + 2 and row.y < pic.y + pic.height + 2:
                right = min(right, pic.x - PICTURE_GAP)
        widths.append(right - x0)
    return widths


def _fill_around_pictures(page: Page, name: str, text: str, font: FontMetrics) -> bool:
    """블록 안 글 줄 옆에 큰 그림이 있으면 그 줄을 그림 왼쪽까지만 채운다(줄마다 정해 set_rows로 넣는다).
    그런 그림이 없거나 글머리표·{>}가 있는 글이면 False(보통 채우기로)."""
    from .manual import JUMP, MARKERS, break_lines, set_rows
    block = page.block(name)
    if JUMP in text or any(line[:1] in MARKERS for line in text.split("\n")) or any(row.marker for row in block.rows):
        return False
    # 글 줄에 묶인 큰 그림(옆에 놓인 화면 사진)은 그림만 있는 줄로 떼어 제자리에 둔다(줄 채우기가 옮기지 않게)
    from .manual import Row
    extra = []
    for row in block.rows:
        big = [p for p in row.pictures if p.width >= 40 and p.height >= 40]
        if big and row.texts:
            row.pictures = [p for p in row.pictures if p not in big]
            extra.append(Row(row.y, None, [], big, []))
    if extra:
        block.rows = sorted(block.rows + extra, key=lambda r: r.y)
    widths = _row_widths(page, block)
    if not widths or all(abs(w - (block.right - row.texts[0].x)) < 0.5 for w, row in zip(widths, [r for r in block.rows if r.texts])):
        return False
    size = next(row.texts[0].font_size for row in block.rows if row.texts)
    lines: list[str] = []
    for item in text.split("\n"):
        lines += break_lines(item, widths[len(lines):] or widths[-1:], size, font, keep_words=True)
    set_rows(block, lines, font)
    return True


def overlaps(page: Page, font: FontMetrics, picture_labels: dict | None = None) -> list[str]:
    """글자가 큰 그림(화면 사진 등)에 걸치는지 본다."""
    problems = []
    for block in page.blocks:
        pics = _big_pictures(page, block)
        labels = (picture_labels or {}).get(block.name, ())
        for row in block.rows:
            for pane in row.texts:
                text = pane.text.replace("\n", "")
                if not text.strip() or font.missing(text):      # 글꼴에 없는 글자(옮기지 않은 원문)는 check_page가 잡는다
                    continue
                x0, y0 = pane.x, pane.y
                x1, y1 = x0 + font.width(text, pane.font_size, pane.char_space), y0 + pane.font_size
                for pic in pics:
                    if (pic.name not in labels and pic.layout is pane.layout and x0 < pic.x + pic.width - 2 and pic.x + 2 < x1
                            and y0 < pic.y + pic.height - 2 and pic.y + 2 < y1):
                        problems.append(f"{page.number:03d}/{block.name}: {text!r}가 그림 {pic.name}에 걸친다")
    return problems


def app_shots(spec: Spec) -> dict:
    from PIL import Image
    return {f"{p.stem}.bclim": Image.open(p).convert("RGBA") for p in sorted(spec.app_shots.glob("*.png"))}


def build(spec: Spec, font: FontMetrics, painter=None, source: bytes | None = None) -> tuple[bytes, dict]:
    """(Manual.bcma, 보고). 채우지 못한 상자·남은 원문·넘친 줄이 있으면 BcmaError. painter가 있으면 그림도 바꾼다."""
    pages = json.loads((spec.module_dir / "pages.json").read_text(encoding="utf-8"))
    if spec.common_pages:
        common = json.loads((ROOT / "modules" / spec.common_pages / "manual/pages.json").read_text(encoding="utf-8"))
        pages = {**common, **pages, "000": {**common["000"], **pages.get("000", {})}}
    arcs = read_bcma(source if source is not None else (EXTRACTED / spec.source).read_bytes())
    keep_words = pages.get("keep_latin_words", True)
    report: dict = {"problems": [], "filled": 0, "pictures": []}
    out = {name: dict(files) for name, files in arcs.items()}
    for size in ("large", "small"):
        files = dict(arcs[f"{spec.prefix}_{size}.arc"])
        for number in page_numbers(files):
            key = f"{number:03d}"
            page = Page(files, number, size)
            if spec.fixed_pictures:
                from .mario_photo_manual import _detach_pictures
                for block in page.blocks:
                    _detach_pictures(block)
            entries = dict(pages.get(key, {}))
            if painter is None:
                entries.update(pages.get("text_only", {}).get(key, {}))
            # 원문 그대로 두는 영문 블록(라이선스)이 한국 공유 글꼴의 넓은 라틴 글자로 넘치면 글자 크기만 줄인다
            for name, factor in pages.get("shrink", {}).get(key, {}).items():
                for row in page.block(name).rows:
                    for pane in row.texts:
                        pane.font_size = pane.font_size * factor
            for name, text in entries.items():
                if isinstance(text, dict) and size in text:
                    text = text[size]
                if isinstance(text, str):
                    text = re.sub(r"\{>\}[ \t]+", "{>}", text)
                try:
                    if not (isinstance(text, str) and _fill_around_pictures(page, name, text, font)):
                        _fill(page, name, text, font, keep_words)
                    report["filled"] += 1
                except (BcmaError, KeyError, ValueError) as exc:
                    report["problems"].append(f"{key}({size})/{name}: {exc}")
            for name in pages.get("center", {}).get(key, []):
                _center(page.block(name), font)
            report["problems"] += [f"{key}({size}) {p}" for p in check_page(page, font)]
            labels = pages.get("picture_labels", {}).get(key)
            report["problems"] += [f"({size}) {p}" for p in overlaps(page, font, labels)]
            keep = {name for (k, name) in spec.keep_english if k == key}
            for block in page.blocks:
                if block.name in keep:
                    continue
                for row in block.rows:
                    for pane in row.texts + ([row.marker] if row.marker else []):
                        if leftover(spec, pane.text):
                            report["problems"].append(f"{key}({size})/{block.name}: 옮기지 않은 글 {pane.text.strip()[:30]!r}")
            for pane in page.unassigned:
                if pane.kind == "txt1" and leftover(spec, pane.text):
                    report["problems"].append(f"{key}({size})/(블록 밖){pane.name}: 옮기지 않은 글 {pane.text.strip()[:30]!r}")
            files.update(page.to_files())
        out[f"{spec.prefix}_{size}.arc"] = files

    index = Layout(arcs[f"{spec.prefix}_index.arc"]["blyt/Index.bclyt"])
    for name, text in pages.get("titles", {}).items():
        if font.missing(text):
            raise BcmaError(f"{name}: 본체 글꼴에 없는 글자 {font.missing(text)}")
        index.find(name).text = text
    for pane in index.panes:
        if pane.kind == "txt1" and pane.name != "Category_000" and leftover(spec, pane.text):
            report["problems"].append(f"목차 {pane.name}: 옮기지 않은 글 {pane.text!r}")
    out[f"{spec.prefix}_index.arc"] = {"blyt/Index.bclyt": index.to_bytes()}

    localized_textures = f"{spec.prefix}_texture.arc"
    texture_arcs = list(spec.merge)
    if localized_textures in arcs:
        texture_arcs.insert(0, localized_textures)
    if not texture_arcs:
        raise BcmaError(f"{spec.module}: 원본 그림 묶음이 없다")
    recipe_path = spec.module_dir / "pictures.json"
    if painter is not None and recipe_path.exists():
        recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
        pictures = build_pictures(recipe, {"src": _textures(arcs, texture_arcs), "app": app_shots(spec)}, painter)
        for file, blob in pictures.items():
            for arc in texture_arcs:
                hit = [p for p in out[arc] if p.split("/")[-1] == file]
                if hit:
                    out[arc][hit[0]] = blob
                    break
            else:
                raise BcmaError(f"바꿀 그림이 묶음에 없다: {file}")
        report["pictures"] = sorted(pictures)

    if report["problems"]:
        raise BcmaError("설명서를 채우지 못했다:\n  " + "\n  ".join(report["problems"]))
    from .plaza_manual import _extracted
    korean_info = read_bcma(_extracted(*KOREAN_INFO))["BcmaInfo.arc"]
    texture: dict[str, bytes] = {}
    for arc in texture_arcs:
        for path, blob in out[arc].items():
            if path in texture:
                raise BcmaError(f"합친 그림 묶음에서 경로가 겹친다: {path}")
            texture[path] = blob
    result = {"BcmaInfo.arc": korean_info} | {f"{KOREAN}_{part}.arc": out[f"{spec.prefix}_{part}.arc"]
                                              for part in ("index", "large", "small")}
    result[f"{KOREAN}_texture.arc"] = dict(sorted(texture.items()))
    data = build_bcma(result)
    problems = check_bcma(data)
    if problems:
        raise BcmaError("다시 묶은 설명서에 문제가 있다: " + "; ".join(problems[:5]))
    return data, report


def build_default(module: str) -> tuple[bytes, dict]:
    """본체 공유 글꼴(한국)로 글과 그림을 모두 바꾼 설명서."""
    from .plaza_manual import korean_font
    from .shotedit import TextPainter
    font = korean_font()
    return build(SPECS[module], FontMetrics(font), TextPainter(font))
