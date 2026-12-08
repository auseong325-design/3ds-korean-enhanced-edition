"""포켓몬 전국도감 Pro 설명서의 글을 바꾸고 순정 그림을 보존한다.

설명서 틀은 미국판 영어(KOR_en) 쪽이다. 블록마다 한국어 글을 줄에 흘려 넣는다(flow_block).
2026-12-07(docs/TESTING.md T67): 이 설명서의 글이 기계 번역이었고, 글 사이에 낀 버튼 그림이 한국어 글의 엉뚱한 자리에
남았다. 그래서 글을 다시 쓰고, 그림이 놓일 자리를 글 안에 {>}로 적어 그 자리에 그림을 옮기도록 바꿨다.

pages.json의 글: 줄바꿈은 항목을 가른다. 항목 첫 글자가 글머리표(●·❶…)면 글머리표 줄을 쓴다.
｢{|}｣는 한 줄에 글 상자가 여럿인 줄(번호 ①|제목, 1|.|단계, N|o|t|e|:|본문)의 칸을 가른다(항목 첫 줄만).
｢{>}｣는 그 자리에 블록의 그림(버튼 아이콘)을 원래 순서대로 놓는다. 그림이 든 줄은 모두 써야 한다.
"""

from __future__ import annotations

import json
import re

from .bcma import BcmaError, Layout, build_bcma, check_bcma, read_bcma
from .build import find_extracted
from .manual import (JUMP, LINE_SLACK, MARKERS, NO_LINE_END, NO_LINE_START, PANE_SLACK, Block, FontMetrics, Page, Row,
                     _set_line, break_lines, check_page, page_numbers)
from .paths import ROOT
from .titles import lookup

CELL = "{|}"
GAP = 1.0          # 글과 그림 사이(빈칸을 둘지는 글에 적는다)


def _first_line(text: str, width: float, size: float, font: FontMetrics) -> str:
    """text 앞에서 width 안에 드는 첫 줄(한 글자도 안 들어가면 빈 줄)."""
    text = text.strip()
    if not text or width <= 0:
        return ""
    try:
        return break_lines(text, [width - LINE_SLACK], size, font, keep_words=True)[0]
    except BcmaError:
        return ""


def _after(text: str, line: str) -> str:
    """text(앞 공백 무시)에서 첫 줄 line을 뗀 나머지."""
    rest = text.lstrip()
    if not rest.startswith(line):
        raise BcmaError(f"줄 나눔 내부 오류: {line!r}")
    return rest[len(line):].lstrip()


def _visible(text: str) -> int:
    return len(re.sub(r"[\s.,!?)｣」~]", "", text))


def _unwidow(line: str, text: str, width: float, size: float, font: FontMetrics) -> str:
    """line 다음 줄이 ｢다.｣·｢니다.｣처럼 한두 글자만 남으면 line 끝 몇 글자를 다음 줄로 내린다.

    다음 줄(그림 앞까지)이 한 줄에 들고 보이는 글자가 2개 이하일 때만, line이 6글자 이상일 때만 고친다.
    다음 줄이 3글자가 되게 글자를 내린다(글자 단위 줄 나눔과 같이). 내릴 글자 안에 빈칸이 있으면 거기서 끊는다."""
    rest = _after(text, line)
    nxt = rest.partition(JUMP)[0]
    if not nxt.strip() or JUMP in rest or _visible(nxt) > 2 or _visible(line) < 6:
        return line
    if font.width(nxt.strip(), size) > width:
        return line
    move = 3 - _visible(nxt)
    space = line.rfind(" ", max(0, len(line) - move - 1))
    if space > 0 and _visible(line[:space]) >= 4:
        return line[:space].rstrip()
    cut = len(line) - move
    while cut > 1 and (line[cut] in NO_LINE_START or line[cut - 1] in NO_LINE_END or line[cut] == " "):
        cut -= 1
    return line[:cut].rstrip() if _visible(line[:cut]) >= 4 else line


def spill_rows(page: Page) -> dict[str, list[float]]:
    """다른 블록 오른쪽 끝에 걸쳐 놓인, 이 블록 글의 다음 줄(006쪽 ｢진화｣ 칸의 설명 둘째 줄)의 y. 블록 이름별."""
    found: dict[str, list[float]] = {}
    for owner in page.blocks:
        for row in owner.rows:
            if not row.texts or row.texts[0].x < owner.right - 10:
                continue
            x = row.texts[0].x
            for block in page.blocks:
                ys = [r.y for r in block.rows if r.texts and r.texts[0].x < block.right - 10]
                if block is not owner and ys and block.x - 4 <= x <= block.right and 0 < row.y - max(ys) <= 30:
                    found.setdefault(block.name, []).append(row.y)
    return found


def flow_block(block: Block, text: str, font: FontMetrics, spill: list[float] | tuple = ()) -> None:
    if missing := font.missing(text.replace(JUMP, "").replace(CELL, "")):
        raise BcmaError(f"{block.name}: 본체 글꼴에 없는 글자 {missing}")
    rows = [row for row in block.rows if row.texts or row.marker]
    if not rows:
        raise BcmaError(f"{block.name}: 글 줄이 없다")
    gaps = sorted(b.y - a.y for a, b in zip(rows, rows[1:]) if b.y - a.y > 10)
    pitch = gaps[len(gaps) // 2] if gaps else 24.0
    text_rows = [row for row in rows if row.texts]
    center = block.x + block.width / 2
    # 표 칸처럼 줄마다 가운데 맞춘 블록(005쪽 능력치 이름, 019쪽 키워드 표 등): 줄마다 글 가운데가 블록 가운데에 있다.
    # 블록 오른쪽 끝에 걸친 줄(006쪽 ｢Evolution｣ 칸에 놓인 옆 칸 설명의 둘째 줄)은 따지지 않는다.
    own_rows = [row for row in text_rows if row.texts[0].x < block.right - 10]

    def centered_row(row: Row) -> str:
        """｢가운데｣, 블록을 다 채워 맞춤을 알 수 없는 줄은 ｢채움｣, 아니면 빈 문자열."""
        pane = row.texts[0]
        if row.marker or row.pictures or len(row.texts) != 1 or not pane.text.strip():
            return ""
        width = font.width(pane.text.strip(), pane.font_size)
        mid = pane.x + width / 2
        # 넓은 블록의 왼쪽 맞춤 한 줄이 우연히 가운데에 걸리는 것은 빼고, 좁은 칸은 칸을 거의 채운 글도 가운데로 본다
        if abs(mid - center) <= 4 and (pane.x - block.x > 2 or block.width <= 120):
            return "가운데"
        return "채움" if width >= block.width - 4 else ""
    try:
        kinds = [centered_row(row) for row in own_rows]
        centered = bool(kinds) and all(kinds) and "가운데" in kinds
    except KeyError:
        centered = False
    if len(text_rows) == 1 and len(text_rows[0].texts) == 1 and not text_rows[0].pictures and not text_rows[0].marker \
            and "\n" not in text and JUMP not in text and CELL not in text:
        # 한 줄짜리 표 칸(｢특수공격｣ 같은 앱 화면의 이름): 조금 넘치면 글자를 10%까지 줄여 한 줄에 둔다
        pane = text_rows[0].texts[0]
        need = font.width(text.strip(), pane.font_size)
        room = (block.width if centered else block.right - pane.x) - LINE_SLACK
        if room < need <= room / 0.9:
            pane.font_size *= room / need
    size = next(row.texts[0].font_size for row in rows if row.texts)
    plain_xs = [row.texts[0].x for row in rows if not row.marker and len(row.texts) == 1 and not row.pictures]
    base = max(plain_xs, key=lambda v: (sum(abs(x - v) <= 1.6 for x in plain_xs), -v)) if plain_xs else rows[0].texts[0].x
    if centered:
        base = block.x
    used: set[int] = set()
    original = {id(row): (row.y, tuple(p.text for p in row.texts)) for row in rows}
    icon_rows = [row for row in rows if not row.marker and row.texts and row.pictures]
    plan: list[tuple] = []                     # (줄, 종류, 자료, 시작 x, 항목의 마지막 줄)

    def take_plain(x0: float) -> Row:
        pool = [r for r in rows if id(r) not in used and not r.marker and len(r.texts) == 1 and not r.pictures]
        if not pool:
            raise BcmaError(f"{block.name}: 줄이 모자란다")
        row = min(pool, key=lambda r: (abs(r.texts[0].x - x0) > 4, r.y))
        used.add(id(row))
        return row

    def next_line(remaining: str, x0: float) -> tuple[Row, str, tuple, str]:
        """remaining의 다음 한 줄: (줄, 종류, 자료, 남은 글)."""
        head, jump, _ = remaining.partition(JUMP)
        avail = block.right - x0
        if jump:
            icon = next((r for r in icon_rows if id(r) not in used), None)
            if icon is None:
                raise BcmaError(f"{block.name}: {JUMP}가 그림이 든 줄보다 많다")
            count = len(icon.pictures)
            parts = remaining.split(JUMP, count)
            if len(parts) < count + 1:
                raise BcmaError(f"{block.name}: 그림 {count}개가 든 줄인데 남은 {JUMP}가 모자란다")
            mids, rest = parts[1:count], parts[count]
            pictures = sorted(icon.pictures, key=lambda p: p.x)
            fixed = (font.width(head, size) + sum(font.width(m, size) for m in mids)
                     + sum(p.width for p in pictures) + GAP * 2 * count)
            panes_needed = sum(1 for s in [head, *mids] if s.strip())
            # 그림 바로 뒤에 붙는 글(｢{>}을 터치｣의 조사)은 그림과 같은 줄에 둔다: 글 상자가 모자라면 앞 글을 윗줄로 보낸다
            attached = bool(rest.strip()) and rest[:1] != " "
            if fixed <= avail + LINE_SLACK and panes_needed <= len(icon.texts) and (
                    panes_needed < len(icon.texts) or not attached):
                lead = " " if rest[:1] == " " else ""
                room = avail - fixed - font.width(lead, size)
                # 꼬리 글은 다음 그림 앞까지만(다음 {>}를 글자로 먹지 않게)
                tail = _first_line(rest.partition(JUMP)[0], room, size, font) if panes_needed < len(icon.texts) else ""
                if tail:
                    tail = _unwidow(tail, rest, avail, size, font)
                if attached and not tail:
                    words = head.rstrip().rsplit(" ", 1)
                    if len(words) == 2 and words[0].strip():
                        # 앞 글의 마지막 낱말을 그림 줄로 내려 붙는 글이 들어갈 자리를 만든다
                        row = take_plain(x0)
                        return row, "plain", (words[0].rstrip(), True), _after(remaining, words[0].rstrip())
                    raise BcmaError(f"{block.name}: 그림 뒤에 붙는 글이 그 줄에 들어가지 않는다: {rest[:12]!r}")
                used.add(id(icon))
                return icon, "icon", (head, mids, lead + tail if tail else ""), _after(rest, tail) if tail else rest.lstrip()
            if not head.strip():
                raise BcmaError(f"{block.name}: 그림 줄에 글이 들어가지 않는다: {remaining[:20]!r}")
            line = _first_line(head, avail, size, font)
            if not line:
                raise BcmaError(f"{block.name}: 한 글자도 들어가지 않는다")
            row = take_plain(x0)
            after = _after(remaining, line)
            return row, "plain", (line, after.startswith(JUMP)), after
        row = take_plain(x0)
        line = _first_line(head, avail, size, font)
        if not line:
            raise BcmaError(f"{block.name}: 한 글자도 들어가지 않는다")
        line = _unwidow(line, remaining, avail, size, font)
        return row, "plain", (line, False), _after(remaining, line)

    def left_marker(row: Row) -> bool:
        """줄 왼쪽의 글머리표 줄(006쪽처럼 줄 가운데 놓인 ❷는 글자로 적고 그 줄은 쓰지 않는다)."""
        return row.marker is not None and (not row.texts or row.marker.x <= row.texts[0].x + 2)

    marks = {row.marker.text.strip() for row in rows if left_marker(row)}
    for item in text.split("\n"):
        item = item.strip()
        if not item:
            continue
        mark = item[0] if item[0] in MARKERS and item[0] in marks else ""
        body = item[len(mark):].strip()
        if CELL in body.partition(JUMP)[0]:
            cells = body.split(CELL)
            row = next((r for r in rows if id(r) not in used and not r.marker and len(r.texts) == len(cells)), None)
            if row is None:
                raise BcmaError(f"{block.name}: 칸 {len(cells)}개짜리 줄이 없다")
            used.add(id(row))
            last = row.texts[-1]
            x0 = last.x
            lead = " " if cells[-1][:1] == " " else ""          # ｢①｣ 다음 칸의 앞 빈칸(원문과 같이)
            line = _first_line(cells[-1], block.right - x0 - font.width(lead, size), size, font)
            if line:
                line = _unwidow(line, cells[-1], block.right - x0, size, font)
            remaining = _after(cells[-1], line) if line else cells[-1].strip()
            plan.append((row, "cells", (cells[:-1], lead + line), x0, not remaining))
        elif mark:
            row = next((r for r in rows if id(r) not in used and left_marker(r) and r.marker.text.strip() == mark), None)
            if row is None:
                raise BcmaError(f"{block.name}: 글머리표 {mark} 줄이 모자란다")
            used.add(id(row))
            x0 = row.texts[0].x
            line = _first_line(body.partition(JUMP)[0], block.right - x0, size, font)
            if not line:
                raise BcmaError(f"{block.name}: 글머리표 줄은 글로 시작해야 한다")
            line = _unwidow(line, body, block.right - x0, size, font)
            remaining = _after(body, line)
            plan.append((row, "marker", (line, remaining.startswith(JUMP)), x0, not remaining))
        else:
            x0 = base
            remaining = body
        while remaining:
            row, kind, data, remaining = next_line(remaining, x0)
            plan.append((row, kind, data, x0, not remaining))

    if left := [r for r in icon_rows if id(r) not in used]:
        raise BcmaError(f"{block.name}: 쓰지 않은 그림 줄 {len(left)}개({JUMP} 수가 모자람)")
    y = rows[0].y
    if centered and len(plan) < len(own_rows):
        y += (len(own_rows) - len(plan)) * pitch / 2        # 줄이 줄어든 표 칸은 위아래도 가운데로
    elif spill and len(plan) == 1 and plan[0][1] == "plain":
        y = (rows[0].y + max(spill)) / 2                   # 옆 블록에 걸친 둘째 줄까지 쓰던 설명이 한 줄이 되면 그 가운데로
    for row, kind, data, x0, last in plan:
        row.move_to(y)
        y += pitch
        if kind in ("plain", "marker"):
            pane = row.texts[0]
            if centered:
                x0 = center - font.width(data[0], pane.font_size) / 2
            pane.tx = pane.tx + (x0 - pane.x)
            pane.width = max(block.right + PANE_SLACK - x0, font.width(data[0], pane.font_size) + 1)
            # 항목의 마지막 줄과 그림 줄 바로 앞에서 끊은 줄, 가운데 맞춘 줄은 양쪽 맞춤하지 않는다
            _set_line(pane, data[0], None if last or data[1] or centered else block.right - x0, font)
            for extra in row.texts[1:]:
                extra.text = ""
        elif kind == "cells":
            cells, line = data
            for pane, cell in zip(row.texts, cells):
                pane.text = cell.strip()
                pane.char_space = 0
                pane.width = max(pane.width, font.width(pane.text, pane.font_size) + 1)
            row.texts[-1].width = max(block.right + PANE_SLACK - x0, font.width(line, row.texts[-1].font_size) + 1)
            _set_line(row.texts[-1], line, None if last else block.right - x0, font)
        else:
            head, mids, tail = data
            panes = sorted(row.texts, key=lambda p: p.x)
            pictures = sorted(row.pictures, key=lambda p: p.x)
            x = x0
            for index, segment in enumerate([head, *mids, tail]):
                if segment.strip():
                    pane = panes.pop(0)
                    x += font.width(segment[:len(segment) - len(segment.lstrip())], pane.font_size)
                    pane.tx = pane.tx + (x - pane.x)
                    pane.text = segment.strip()
                    pane.char_space = 0
                    pane.width = max(block.right + PANE_SLACK - x, font.width(pane.text, pane.font_size) + 1)
                    x += font.width(segment.lstrip(), pane.font_size)
                elif segment and index < len(pictures):
                    x += font.width(segment, size)
                if index < len(pictures):
                    picture = pictures[index]
                    x += GAP
                    picture.tx = picture.tx + (x - picture.x)
                    picture.visible = True
                    x += picture.width + GAP
            for pane in panes:
                pane.text = ""
    if plan and y - pitch > max([original[id(r)][0] for r in rows] + list(spill)) + 1:
        raise BcmaError(f"{block.name}: 글이 원문보다 길다({len(plan)}줄)")
    cell_rows = [row for row, kind, *_ in plan if kind == "cells"]
    for row in rows:
        if id(row) in used:
            continue
        # 원문에서 같은 글을 조금 어긋나게 두 번 놓은 칸 줄(004쪽 ① 제목)은 같은 글로 채우고 같은 만큼 옮긴다
        twin = next((r for r in cell_rows if original[id(r)][1] == original[id(row)][1]), None)
        if twin is not None:
            row.move_to(original[id(row)][0] + (twin.y - original[id(twin)][0]))
            for pane, other in zip(row.texts, twin.texts):
                pane.tx = pane.tx + (other.x - pane.x)
                pane.text, pane.char_space, pane.width = other.text, other.char_space, other.width
            continue
        if row.marker is not None:
            row.marker.text = ""
        for pane in row.texts:
            pane.text = ""
        for pane in row.pictures:
            pane.visible = False


def build(font: FontMetrics) -> tuple[bytes, dict]:
    from .group2_manual import KOREAN_INFO
    from .plaza_manual import _extracted

    tid = lookup("Pokédex 3D Pro", "jpn", "eshop-app")
    src = find_extracted(tid, 1040) / "content1/romfs/Manual.bcma"
    arcs = read_bcma(src.read_bytes())
    pages = json.loads((ROOT / "modules/pokedex/manual/pages.json").read_text(encoding="utf-8"))
    result = {"BcmaInfo.arc": read_bcma(_extracted(*KOREAN_INFO))["BcmaInfo.arc"]}
    problems = []
    filled = 0
    for size in ("large", "small"):
        files = dict(arcs[f"KOR_en_{size}.arc"])
        for number in page_numbers(files):
            page = Page(files, number, size)
            entries = pages[f"{number:03}"]
            spills = spill_rows(page)
            for block in page.blocks:
                if text := entries.get(block.name):
                    if isinstance(text, dict):
                        text = text[size]
                    if not text:
                        continue
                    try:
                        flow_block(block, text, font, spills.get(block.name, ()))
                        filled += 1
                    except BcmaError as exc:
                        problems.append(f"{number:03}({size}) {exc}")
            problems.extend(f"{number:03}({size}) {problem}" for problem in check_page(page, font))
            files.update(page.to_files())
        result[f"KOR_ko_{size}.arc"] = files
    if problems:
        raise BcmaError("포켓몬 설명서를 채우지 못했습니다.\n" + "\n".join(problems))

    index = Layout(arcs["KOR_en_index.arc"]["blyt/Index.bclyt"])
    for name, text in pages["titles"].items():
        pane = index.find(name)
        if missing := font.missing(text):
            raise BcmaError(f"{name}: 목차에 없는 글자 {missing}")
        if width := font.width(text, pane.font_size):
            pane.font_size *= min(1, pane.width / width)
        pane.text = text
    result["KOR_ko_index.arc"] = {"blyt/Index.bclyt": index.to_bytes()}
    pictures = {}
    for name, files in arcs.items():
        if name == "Common_texture.arc" or name[0].isdigit():
            if collisions := pictures.keys() & files.keys():
                raise BcmaError(f"포켓몬 설명서 그림 경로가 겹칩니다. {sorted(collisions)[:3]}")
            pictures.update(files)
    result["KOR_ko_texture.arc"] = pictures
    data = build_bcma(result)
    if problems := check_bcma(data):
        raise BcmaError("\n".join(problems))
    return data, {"filled": filled, "pages": 21, "pictures": len(pictures)}
