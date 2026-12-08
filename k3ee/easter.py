"""닌텐도 비디오·어느새 TV(같은 ｢EASTER｣ 엔진) 한국어화 공용 도구.

- 두 앱 모두 글꼴을 RomFS에 두지 않고 본체 공유 글꼴로 그린다(레이아웃의 `font_24px.bcfnt`, 격리 Azahar에서 확인 —
  한국 본체에서 일본어 한자가 ｢?｣로 나온다). 그래서 한글은 그대로 나오지만, 한국 공유 글꼴(cbf_ko-Hang-KR)에는
  KS X 1001 완성형 2,350자만 있으므로 번역에 쓴 글자가 모두 있는지 확인한다.
- 어느 레이블이 어느 글 칸에 들어가는지는 코드가 정한다. 그래서 줄 폭은 (1) 원문(일본어)의 가장 넓은 줄, (2) 레이아웃의
  가장 좁은 글 칸 중 큰 쪽을 넘지 않게 한다(`check`). 글꼴 화소 → 레이아웃 폭은 글꼴 크기/25배다(공유 글꼴 폭 25).
  닌텐도 비디오 일본판 레이아웃(workspace/build/group2-survey/video_panes.txt)에서 여러 줄 본문 칸은 가장 좁은 것이
  대화 상자 260(크기 15.6)·위 화면 큰 글 300(크기 18) = 416, 한 줄 칸은 성별 단추 100(크기 19.2) = 130이다.
  제목처럼 그보다 넓은 칸에만 들어가는 한 줄 레이블은 JSON `_limits`에 근거와 함께 적는다.
  넓은 칸이라 줄을 더해도 되는 레이블은 `_extra_lines`에 적는다.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from . import bcfnt
from .lz import decompress
from .msbt import read_msbt
from .paths import EXTRACTED

JP_FONT = EXTRACTED / "common" / "0004009B00014002_v0" / "romfs" / "cbf_std.bcfnt.lz"
KO_FONT = EXTRACTED / "common" / "0004009B00014202_v1024" / "romfs" / "cbf_ko-Hang-KR.bcfnt.lz"


@lru_cache(maxsize=None)
def font(path: Path) -> bcfnt.Font:
    return bcfnt.parse(decompress(path.read_bytes()))


def line_px(f: bcfnt.Font, line: str) -> int:
    """한 줄의 폭(글꼴 화소, 글자 전진 폭의 합). 글꼴에 없는 글자는 그 글꼴의 대체 글자 폭으로 센다."""
    alter = f.widths[f.cmap[f.finf["alter"]]][2] if f.finf["alter"] in f.cmap else f.finf["width"]
    return sum(f.widths[f.cmap[ord(c)]][2] if ord(c) in f.cmap else alter for c in line)


def missing_glyphs(text: str, f: bcfnt.Font | None = None) -> list[str]:
    f = f or font(KO_FONT)
    return sorted({c for c in text if c != "\n" and ord(c) not in f.cmap})


def load_table(path: Path) -> tuple[dict[str, str], dict]:
    """번역 JSON → ({레이블: 문구}, 설정). `_`로 시작하는 키는 설정이다."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}, {k: v for k, v in data.items() if k.startswith("_")}


MULTI_LINE_FLOOR = 416
SINGLE_LINE_FLOOR = 130


def check(original: dict[str, str], table: dict[str, str], extra_lines: dict[str, int] | None = None,
          limits: dict[str, int] | None = None) -> list[str]:
    """번역표를 원문 MSBT와 견주어 문제 목록을 돌려준다(비면 통과)."""
    jp, ko = font(JP_FONT), font(KO_FONT)
    extra_lines = extra_lines or {}
    limits = {k: v for k, v in (limits or {}).items() if not k.startswith("_")}
    problems = []
    for label, text in table.items():
        if label not in original:
            problems.append(f"{label}: 원문에 없는 레이블")
            continue
        src = original[label]
        if not src.strip():
            problems.append(f"{label}: 원문이 비어 있다(순정에서 쓰이지 않는 문구는 두지 않는다)")
        miss = missing_glyphs(text, ko)
        if miss:
            problems.append(f"{label}: 한국 공유 글꼴에 없는 글자 {miss}")
        for icon in ("\ue073", "\ue000", "\ue001"):
            if src.count(icon) != text.count(icon):
                problems.append(f"{label}: 버튼 그림 글자 {icon!r} 수가 원문과 다르다")
        floor = MULTI_LINE_FLOOR if "\n" in src.strip("\n") else SINGLE_LINE_FLOOR
        limit = max([line_px(jp, line) for line in src.split("\n")] + [floor, limits.get(label, 0)])
        for line in text.split("\n"):
            width = line_px(ko, line)
            if width > limit:
                problems.append(f"{label}: 줄 폭 {width} > 원문 {limit}: {line!r}")
        if text.count("\n") > src.count("\n") + extra_lines.get(label, 0):
            problems.append(f"{label}: 줄 수 {text.count(chr(10)) + 1} > 원문 {src.count(chr(10)) + 1}")
    return problems


def wrap(paragraph: str, limit: int, f: bcfnt.Font | None = None) -> list[str]:
    """띄어쓰기 단위로 줄을 나눈다(긴 약관 문구용). 한 낱말이 limit보다 넓으면 그대로 둔다."""
    f = f or font(KO_FONT)
    lines, current = [], ""
    for word in paragraph.split(" "):
        candidate = f"{current} {word}" if current else word
        if current and line_px(f, candidate) > limit:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def msbt_table(path: Path) -> dict[str, str]:
    return read_msbt(path.read_bytes())
