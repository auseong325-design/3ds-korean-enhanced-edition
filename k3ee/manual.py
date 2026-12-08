"""전자 설명서의 쪽을 한국어로 다시 채운다.

원본(일본판) 쪽의 틀을 그대로 두고, 글 상자(논리 블록)마다 한국어 글을 줄에 흘려 넣는다.
ManualEditor가 만든 쪽은 논리 블록 하나를 "한 줄 = txt1 하나"로 미리 쪼개 놓았고, 글머리표(●·※·❶)는 따로 작은 txt1로 둔다.
언어가 바뀌면 줄 수와 줄바꿈 자리가 달라지므로, 블록 안의 줄 팬을 종류별(글머리표 줄, 이어지는 줄, 그림이 낀 줄)로 모아 두었다가
한국어 줄에 차례로 배정하고 세로 자리만 다시 매긴다. 남는 팬은 비운다. 블록 밖의 것은 움직이지 않는다.
구획을 더하거나 빼지 않으므로(k3ee/bcma.py) 쪽의 구조는 원본과 같다.

글 폭은 본체 공유 글꼴의 글자 폭으로 잰다: 폭 = Σ글자 폭 × 글꼴 크기 ÷ 글꼴 기준 폭(FINF width) + 자간 × (글자 수 − 1).
정발 한국판 설명서의 양쪽 맞춤 줄로 확인한 식이다(tests/test_manual.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .bcma import BcmaError, Layout, Pane

MARKERS = set("●※❶❷❸❹❺❻❼❽❾")
NO_LINE_START = set(".,!?)]}｣」』、。・:;…%~-")       # 줄 첫머리에 오면 안 되는 글자
NO_LINE_END = set("([{｢「『")                          # 줄 끝에 남으면 안 되는 글자
JUMP = "{>}"                                           # 줄 안의 그림을 건너 다음 글 상자로
BREAK = "{/}"                                          # 강제 줄바꿈(제목 줄 다음의 설명을 새 줄에서)
LINE_SLACK = 2.0                                       # 줄이 블록 오른쪽을 이만큼 넘는 것은 받아 준다(쪽 여백은 8)
MAX_CHAR_SPACE = 2.4                                   # 양쪽 맞춤으로 벌리는 자간의 한계(원본 설명서의 최댓값 언저리)
MIN_CHAR_SPACE = -1.0                                  # 줄을 맞추려고 좁히는 자간의 한계(정발 HOME 메뉴 설명서의 최솟값)
MIN_FONT_SCALE = 0.85                                  # 한 줄 이름표를 맞추려고 줄이는 글자 크기의 한계


class FontMetrics:
    """본체 공유 글꼴(bcfnt)의 글자 폭."""

    def __init__(self, font):
        self.base = font.finf["width"]
        self.advance = {code: font.widths[glyph][2] for code, glyph in font.cmap.items()}

    def has(self, ch: str) -> bool:
        return ord(ch) in self.advance

    def missing(self, text: str) -> list[str]:
        return sorted({ch for ch in text if ch != "\n" and not self.has(ch)})

    def width(self, text: str, size: float, space: float = 0.0) -> float:
        if not text:
            return 0.0
        return sum(self.advance[ord(ch)] for ch in text) * size / self.base + space * (len(text) - 1)


@dataclass
class Row:
    """블록 안의 한 줄: 같은 높이에 놓인 팬들."""
    y: float
    marker: Pane | None
    texts: list[Pane]                    # 글 상자(왼쪽부터)
    pictures: list[Pane]
    others: list[Pane]                   # 글머리표 옆의 빈 칸 등: 줄과 함께 움직이기만 한다

    @property
    def panes(self) -> list[Pane]:
        return ([self.marker] if self.marker else []) + self.texts + self.pictures + self.others

    @property
    def indent(self) -> int:
        return round(self.texts[0].x) if self.texts else -1

    def move_to(self, y: float) -> None:
        delta = y - self.y
        if abs(delta) < 0.01:
            return
        for pane in self.panes:
            pane.ty = pane.ty - delta
        self.y = y


@dataclass
class Block:
    """논리 블록: _info의 IsLocationRect 하나."""
    name: str
    x: float
    y: float
    width: float
    height: float
    rows: list[Row] = field(default_factory=list)

    @property
    def right(self) -> float:
        return self.x + self.width

    def text(self) -> str:
        """원문(조사·대조용). 줄 사이를 잇고 글머리표 줄 앞에서 줄을 바꾼다."""
        out = ""
        for row in self.rows:
            if row.marker and row.marker.text.strip():
                out += ("\n" if out else "") + row.marker.text.strip()
            out += JUMP.join(pane.text.replace("\n", "") for pane in row.texts)
        return out


class Page:
    """한 쪽(크기 하나): 조각 파일들과 _info."""

    def __init__(self, files: dict[str, bytes], number: int, size: str):
        self.number, self.size = number, size
        prefix = f"blyt/Page_{number:03d}_{size}_"
        self.names = sorted(name for name in files if name.startswith(prefix) and name[len(prefix):-6].isdigit())
        if not self.names:
            raise BcmaError(f"{prefix}*: 조각 파일이 없다")
        self.layouts = {name: Layout(files[name]) for name in self.names}
        self.info_name = prefix + "info.bclyt"
        self.info = Layout(files[self.info_name])
        self.blocks = self._blocks()

    def _blocks(self) -> list[Block]:
        blocks = [Block(pane.name, pane.x, pane.y, pane.width, pane.height)
                  for pane in self.info.panes if self.info.user_data(pane).get("IsLocationRect") and pane.name != "__BGRECT__"]
        loose: dict[str, list[Pane]] = {block.name: [] for block in blocks}
        self.unassigned: list[Pane] = []
        for layout in self.layouts.values():
            for pane in layout.panes:
                if pane.kind not in ("txt1", "pic1"):
                    continue
                home = None
                for block in blocks:
                    inside_y = block.y - 3 <= pane.y < block.y + block.height - 3
                    overlap_x = pane.x < block.right - 2 and pane.x + pane.width > block.x + 2
                    if not (inside_y and overlap_x):
                        continue
                    # 왼쪽 끝이 블록 안에 드는 쪽을 먼저(표의 왼쪽 칸 글 상자는 폭이 넓어 오른쪽 칸 블록에도 걸친다), 다음으로 작은 블록
                    rank = (not block.x - 6 <= pane.x < block.right, block.width * block.height)
                    if home is None or rank < home_rank:
                        home, home_rank = block, rank
                if home is None:
                    self.unassigned.append(pane)
                else:
                    loose[home.name].append(pane)
        for block in blocks:
            by_row: dict[int, list[Pane]] = {}
            for pane in loose[block.name]:
                by_row.setdefault(round(pane.y), []).append(pane)
            # 한두 화소 어긋난 팬은 같은 줄로 본다
            keys = sorted(by_row)
            merged: list[list[Pane]] = []
            last_key = None
            for key in keys:
                if last_key is not None and key - last_key <= 3:
                    merged[-1] += by_row[key]
                else:
                    merged.append(list(by_row[key]))
                    last_key = key
            for panes in merged:
                panes.sort(key=lambda p: p.x)
                texts = [p for p in panes if p.kind == "txt1"]
                marker = next((p for p in texts if p.text.strip() and set(p.text.strip()) <= MARKERS), None)
                # 글머리표 바로 옆의 빈 칸(폭 30 이하, 빈 글자)은 글 상자로 쓰지 않는다
                spacers = [p for p in texts if p is not marker and not p.text and p.width <= 30]
                body = [p for p in texts if p is not marker and p not in spacers]
                rows_y = min(p.y for p in panes if p.kind == "txt1") if texts else min(p.y for p in panes)
                block.rows.append(Row(rows_y, marker, body, [p for p in panes if p.kind == "pic1"], spacers))
        return blocks

    def block(self, name: str) -> Block:
        for block in self.blocks:
            if block.name == name:
                return block
        raise KeyError(f"쪽 {self.number:03d}({self.size})에 블록 {name}이 없다")

    def to_files(self) -> dict[str, bytes]:
        return {name: layout.to_bytes() for name, layout in self.layouts.items()}


def _latin(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _joined(left: str, right: str, keep_words) -> bool:
    """두 글자 사이에서 줄을 나누면 안 되는가. keep_words가 "numbers"면 수(10,000·18~19)와 ｢8쪽｣도 떼지 않는다
    (Flipnote 설명서만 켠다. 이미 만든 다른 설명서의 결과를 바꾸지 않으려고 True와 따로 둔다)."""
    if _latin(left) and _latin(right):
        return True
    if keep_words == "numbers":
        return ((left.isdigit() and (right.isdigit() or right in ",~쪽")) or (left in ",~" and right.isdigit())
                or (left in "./" and _latin(right)) or (_latin(left) and right in "./")   # 주소(www.nintendo.com/…)
                or left in NO_LINE_END)                 # 수를 물리느라 여는 괄호가 줄 끝에 남지 않게
    return False


def break_lines(text: str, widths: list[float], size: float, font: FontMetrics, keep_words: bool = False) -> list[str]:
    """text를 줄 폭 목록(마지막 폭이 되풀이된다)에 맞춰 글자 단위로 나눈다. 줄 첫머리의 공백은 버린다.
    keep_words면 영문·숫자 낱말(HOME, amiibo 등)을 가운데서 자르지 않는다(낱말이 줄보다 길면 자른다)."""
    lines: list[str] = []
    rest = text.strip()
    while rest:
        limit = widths[min(len(lines), len(widths) - 1)] + LINE_SLACK
        count = 0
        while count < len(rest) and font.width(rest[:count + 1].rstrip(), size) <= limit:
            count += 1
        if count == 0:
            raise BcmaError(f"줄 폭 {limit:.0f}에 한 글자도 들어가지 않는다: {rest[:10]!r}")
        if count < len(rest):
            # 금칙: 다음 줄이 닫는 문장 부호로 시작하거나 이 줄이 여는 괄호로 끝나면 한 글자씩 물린다
            while count > 1 and (rest[count] in NO_LINE_START or rest[count - 1] in NO_LINE_END):
                count -= 1
            if keep_words:
                while count > 1 and rest[count - 1] in "→(" and font.width(rest[:count].rstrip(), size) > 0:
                    count -= 1                      # ｢(→10)｣의 화살표를 쪽 번호와 떼지 않는다
                word = count
                while word > 0 and _joined(rest[word - 1], rest[word], keep_words):
                    word -= 1
                if 0 < word < count:
                    count = word
        lines.append(rest[:count].rstrip())
        rest = rest[count:].lstrip()
    return lines


def _set_line(pane: Pane, text: str, justify_to: float | None, font: FontMetrics) -> None:
    pane.text = text
    space = 0.0
    if justify_to is not None and len(text) > 1:
        space = (justify_to - font.width(text, pane.font_size)) / (len(text) - 1)
        space = max(0.0, min(MAX_CHAR_SPACE, space))
    pane.char_space = space


def _unhang(block: Block) -> None:
    """줄 첫머리의 여는 괄호를 왼쪽으로 내어 단 줄(ManualEditor의 내어쓰기)을 블록의 기준 들여쓰기로 되돌린다.

    일본어 줄바꿈에 맞춘 자리라서 한국어 줄에는 맞지 않는다. 그림 옆에서 시작해 오른쪽으로 들어간 줄은 그대로 둔다."""
    panes = [row.texts[0] for row in block.rows if row.texts and not row.pictures]
    if len(panes) < 2:
        return
    xs = [pane.x for pane in panes]
    best = max(xs, key=lambda v: (sum(1 for x in xs if abs(x - v) <= 1.6), v))
    base = max(x for x in xs if abs(x - best) <= 1.6)
    for pane in panes:
        if base - 14 < pane.x < base - 0.05:
            pane.tx = pane.tx + (base - pane.x)


def fill_block(block: Block, korean: str, font: FontMetrics, keep_words: bool = False) -> None:
    """블록에 한국어 글을 넣는다. korean의 줄바꿈은 항목을 가르고, 글머리표로 시작하는 항목은 글머리표 줄을 쓴다."""
    missing = font.missing(korean.replace(JUMP, ""))
    if missing:
        raise BcmaError(f"{block.name}: 본체 글꼴에 없는 글자 {missing}")
    if not block.rows:
        raise BcmaError(f"{block.name}: 줄이 없다")
    first_y = block.rows[0].y
    gaps = sorted(b.y - a.y for a, b in zip(block.rows, block.rows[1:]))
    pitch = gaps[len(gaps) // 2] if gaps else block.rows[0].texts[0].line_height if block.rows[0].texts else 24.0
    _unhang(block)
    marker_rows = [row for row in block.rows if row.marker]
    plain_rows = [row for row in block.rows if not row.marker and row.texts]
    fixed_rows = [row for row in block.rows if not row.marker and not row.texts]     # 그림만 있는 줄: 그대로 둔다
    plan: list[tuple[Row, list[tuple[Pane, str]], bool, str]] = []          # (줄, [(글 상자, 글자)], 항목의 마지막 줄, 글머리표)

    def take(pool: list[Row], want_indent: int | None, need_jump: bool) -> Row | None:
        for row in pool:
            if need_jump != (len(row.texts) > 1):
                continue
            if want_indent is None or abs(row.indent - want_indent) <= 4:
                pool.remove(row)
                return row
        return None

    for item in korean.split("\n"):
        item = item.strip()
        if not item:
            continue
        mark = item[0] if item[0] in MARKERS else ""
        body = item[1:].strip() if mark else item
        pieces = [piece.strip() for piece in body.split(BREAK)]          # {/}: 다음 조각은 새 줄에서 시작한다
        head, _, tail = pieces[0].partition(JUMP)
        if mark:
            row = next((r for r in marker_rows if r.marker.text.strip() == mark), None)
            if row is None:
                raise BcmaError(f"{block.name}: 글머리표 {mark} 줄이 모자란다")
            marker_rows.remove(row)
        else:
            row = take(plain_rows, None, bool(tail))
            if row is None:
                raise BcmaError(f"{block.name}: 줄이 모자란다(항목 {item[:12]!r})")
        # 첫 줄
        if tail:
            if len(row.texts) < 2:
                raise BcmaError(f"{block.name}: {JUMP}를 쓸 수 있는 줄(글 + 그림 + 글, 또는 글 상자 둘)이 아니다")
            left, right = row.texts[0], row.texts[1]
            picture = next((p for p in row.pictures if p.x > left.x), None)
            left.width = max(left.width, font.width(head, left.font_size) + 1)
            if picture is not None:
                picture.tx = picture.tx + (left.x + font.width(head, left.font_size) + 2 - picture.x)
                right_edge = right.x + right.width    # 설명서 보기는 글 상자 폭을 넘는 글을 그 상자 안에서 줄바꿈한다: 오른쪽 끝을 지킨다
                right.tx = right.tx + (picture.x + picture.width + 2 - right.x)
                right.width = right_edge - right.x
            first = break_lines(tail, [block.right - right.x], right.font_size, font, keep_words)
            cells = [(left, head), (right, first[0])]
            remaining = tail[len(first[0]):].strip() if len(first) > 1 else ""
            if len(first) > 1 and not tail.startswith(first[0]):
                raise BcmaError(f"{block.name}: 줄 나눔 내부 오류")
        else:
            text_pane = row.texts[0]
            lines = break_lines(head, [block.right - text_pane.x], text_pane.font_size, font, keep_words)
            cells = [(text_pane, lines[0])]
            remaining = head[len(lines[0]):].strip() if len(lines) > 1 else ""
            for extra in row.texts[1:]:
                cells.append((extra, ""))
        queue = ([remaining] if remaining else []) + [piece for piece in pieces[1:] if piece]
        plan.append((row, cells, not remaining, mark))
        # 이어지는 줄: 글머리표 항목은 들여쓰기가 같은 글 줄(없으면 글머리표를 비운 글머리표 줄), 그 밖에는 다음 글 줄
        while queue:
            remaining = queue[0]
            follow = take(plain_rows, None, False)
            blank_marker = False
            if follow is None:
                follow = next((r for r in marker_rows if len(r.texts) == 1), None)
                if follow is None:
                    raise BcmaError(f"{block.name}: 이어지는 줄이 모자란다(남은 글 {remaining[:14]!r})")
                marker_rows.remove(follow)
                blank_marker = True
            pane = follow.texts[0]
            line = break_lines(remaining, [block.right - pane.x], pane.font_size, font, keep_words)[0]
            remaining = remaining[len(line):].strip()
            if remaining:
                queue[0] = remaining
            else:
                queue.pop(0)
            plan.append((follow, [(pane, line)] + [(p, "") for p in follow.texts[1:]], not remaining, "" if blank_marker else None))

    # 자리 매기기: 블록의 첫 줄 자리부터 원래 줄 간격으로
    y = first_y
    for row, cells, last, mark in plan:
        row.move_to(y)
        y += pitch
        if row.marker is not None:
            row.marker.text = mark if mark else ""
        for index, (pane, text) in enumerate(cells):
            final = index == len(cells) - 1
            _set_line(pane, text, None if last or not final else block.right - pane.x, font)
    for row in marker_rows + plain_rows:           # 남은 줄은 비우고, 줄 안의 그림(글 사이의 아이콘)은 숨긴다
        if row.marker is not None:
            row.marker.text = ""
        for pane in row.texts:
            pane.text = ""
        for pane in row.pictures:
            pane.visible = False
    if y - pitch > block.y + block.height + 1 and not fixed_rows:
        raise BcmaError(f"{block.name}: 글이 블록 높이를 넘는다")


PANE_SLACK = 20.0      # 원본의 줄 글 상자는 블록 오른쪽보다 20쯤 넓다(글 상자 안쪽 여백)


def _blank_row(row: Row) -> None:
    if row.marker is not None:
        row.marker.text = ""
    for pane in row.texts:
        pane.text = ""
    for pane in row.pictures:
        pane.visible = False


def _set_mixed_row(block: Block, row: Row, segments: list[str], font: FontMetrics) -> None:
    """글 상자 수만큼의 조각을 왼쪽부터 글 상자에 넣고, 그림은 원래 x 순서대로 그 사이에 이어 놓는다."""
    elements = sorted(row.texts + row.pictures, key=lambda p: p.x)
    texts = iter(segments)
    size = row.texts[0].font_size
    x = elements[0].x
    for index, element in enumerate(elements):
        if index == 1 and 0 < len(segments[0].strip()) <= 2:
            x = max(x, element.x)          # 글머리표(◆ 등) 다음의 들여쓰기는 원래대로
        if element in row.pictures:
            element.tx = element.tx + (x - element.x)
            element.visible = True
            x = element.x + element.width + 2
            continue
        segment = next(texts)
        element.tx = element.tx + (x - element.x)
        element.width = max(block.right + PANE_SLACK - element.x, font.width(segment, element.font_size) + 1)
        element.text = segment
        if segment:
            x = element.x + font.width(segment, size) + 2


def _indent_base(block: Block) -> float:
    """블록에서 내어 달지 않은 줄의 첫 글 상자 x 가운데 가장 흔한 것(없으면 블록 왼쪽)."""
    xs = [row.texts[0].x for row in block.rows if row.texts and row.texts[0].x >= block.x - 2]
    if not xs:
        return block.x
    best = max(xs, key=lambda v: (sum(1 for x in xs if abs(x - v) <= 1.6), -v))
    return min(x for x in xs if abs(x - best) <= 1.6)


def set_rows(block: Block, rows: list[str], font: FontMetrics, unhang: bool = False) -> None:
    """블록의 줄을 하나씩 정해 넣는다(글자 사이에 아이콘이 여럿 낀 문단용). rows[i]가 i번째 원본 줄이 된다.

    한 줄은 {>}로 나눈 조각들이고 {>} 자리에 그 줄의 그림이 왼쪽부터 차례로 놓인다. 조각 수는 그 줄의 글 상자 수와 같거나,
    맨 앞·맨 뒤 조각이 비어 있으면(그림으로 시작하거나 끝나는 줄)하나 더 많을 수 있다. 글머리표 줄은 글머리표 글자로 시작한다.
    남는 원본 줄은 비우고 그 줄의 그림은 숨긴다. 줄의 세로 자리는 원본 그대로다.
    unhang이면 일본어 여는 괄호 때문에 왼쪽으로 내어 단 원본 줄에 괄호로 시작하지 않는 글을 넣을 때 기준 들여쓰기로 옮긴다
    (pages.json의 "unhang_rows". 이미 만든 다른 설명서의 결과를 바꾸지 않으려고 켤 때만 쓴다)."""
    missing = font.missing("".join(rows).replace(JUMP, ""))
    if missing:
        raise BcmaError(f"{block.name}: 본체 글꼴에 없는 글자 {missing}")
    text_rows = [row for row in block.rows if row.texts or row.marker]       # 그림만 있는 줄은 그대로 둔다
    if len(rows) > len(text_rows):
        raise BcmaError(f"{block.name}: 줄이 {len(rows)}개인데 원본 글 줄은 {len(text_rows)}개다")
    for row, spec in zip(text_rows, rows):
        if row.marker is not None:
            mark = spec[0] if spec and spec[0] in MARKERS else ""
            row.marker.text = mark
            spec = spec[len(mark):]
        segments = spec.split(JUMP)
        pictures = sorted(row.pictures, key=lambda p: p.x)
        texts = list(row.texts)
        text_only = not pictures and len(segments) == len(texts)      # 그림 없이 글 상자 여럿(글자 칸)으로 된 줄
        if pictures and len(segments) == len(texts) and len(segments) - 1 != len(pictures):
            # 글 상자 사이 일부에만 그림이 낀 줄(예: ◆ | Tap | 그림 | to enter): 조각은 글 상자마다 하나, 그림은 원래 순서대로
            _set_mixed_row(block, row, segments, font)
            continue
        if len(segments) - 1 != len(pictures) and not text_only:
            raise BcmaError(f"{block.name}: {spec!r}의 {{>}} {len(segments) - 1}개가 그 줄의 그림 수 {len(pictures)}와 다르다")
        lead = len(segments) == len(texts) + 1 and segments[0] == ""
        trail = not lead and len(segments) == len(texts) + 1 and segments[-1] == ""
        if len(segments) != len(texts) + (1 if lead or trail else 0):
            raise BcmaError(f"{block.name}: {spec!r}의 조각 수가 그 줄의 글 상자 수 {len(texts)}와 맞지 않는다")
        start = block.x if lead or not texts else texts[0].x
        if unhang and not lead and texts and segments[0][:1] not in NO_LINE_END and block.x - 14 < start < _indent_base(block) - 4:
            # 일본어 여는 괄호를 왼쪽으로 내어 단 줄인데 한국어 줄은 괄호로 시작하지 않는다: 블록의 기준 들여쓰기로
            start = _indent_base(block)
        size = texts[0].font_size if texts else 0.0
        gap = 0 if text_only else 2

        def layout(space: float) -> float:
            x = start
            for index, segment in enumerate(segments):
                if segment:
                    x += font.width(segment, size, space) + gap
                if index < len(pictures):
                    x += pictures[index].width + 2
            return x

        # 넘치면 정발 설명서처럼 자간을 줄인다(MIN_CHAR_SPACE까지). 그래도 넘치는 줄은 check_page가 잡는다
        space, gaps = 0.0, sum(max(0, len(s) - 1) for s in segments)
        overflow = layout(0.0) - (block.right + LINE_SLACK)
        if overflow > 0 and gaps:
            space = max(MIN_CHAR_SPACE, -overflow / gaps)
            overflow = layout(space) - (block.right + LINE_SLACK)
        if overflow > 0 and texts and len(texts) == 1 and not pictures:
            # 한 줄짜리 이름표가 자간을 줄여도 넘치면 글자를 조금 줄인다(MIN_FONT_SCALE까지)
            natural = layout(space) - start
            scale = max(MIN_FONT_SCALE, (natural - overflow) / natural)
            texts[0].font_size = size * scale
            size = texts[0].font_size
        x = start
        for index, segment in enumerate(segments):
            has_pane = not (lead and index == 0) and not (trail and index == len(segments) - 1)
            if has_pane:
                pane = texts.pop(0)
                pane.tx = pane.tx + (x - pane.x)
                pane.width = max(block.right + PANE_SLACK - pane.x, font.width(segment, pane.font_size, space) + 1)
                pane.text = segment
                pane.char_space = space
                if segment:
                    x = pane.x + font.width(segment, pane.font_size, space) + gap
            if index < len(pictures):
                picture = pictures[index]
                picture.tx = picture.tx + (x - picture.x)
                picture.visible = True
                x = picture.x + picture.width + 2
    for row in text_rows[len(rows):]:
        _blank_row(row)


def copy_block(block: Block, source: Block) -> None:
    """같은 짜임(줄 수, 줄마다 글머리표·글 상자·그림 수)의 정발 블록을 줄 단위로 옮긴다(글자, 자간, 블록 기준 가로 자리, 폭)."""
    def shape(b: Block):
        return [(r.marker is not None, len(r.texts), len(r.pictures)) for r in b.rows]
    if shape(block) != shape(source):
        raise BcmaError(f"{block.name}: 정발 블록과 짜임이 다르다 {shape(block)} / {shape(source)}")
    sizes = {(a.font_size, b.font_size) for r, s in zip(block.rows, source.rows) for a, b in zip(r.texts, s.texts)}
    if any(abs(a - b) > 0.01 for a, b in sizes):
        raise BcmaError(f"{block.name}: 정발 블록과 글꼴 크기가 다르다")
    for row, src in zip(block.rows, source.rows):
        if row.marker is not None:
            row.marker.text = src.marker.text
        for pane, other in zip(row.texts, src.texts):
            pane.text = other.text
            pane.char_space = other.char_space
            pane.tx = pane.tx + ((other.x - source.x) - (pane.x - block.x))
            pane.width = other.width
        for pane, other in zip(sorted(row.pictures, key=lambda p: p.x), sorted(src.pictures, key=lambda p: p.x)):
            pane.tx = pane.tx + ((other.x - source.x) - (pane.x - block.x))


def check_page(page: Page, font: FontMetrics) -> list[str]:
    """채운 쪽에서 글자가 블록 오른쪽을 넘거나 글꼴에 없는 글자가 있는지 본다."""
    problems: list[str] = []
    for block in page.blocks:
        for row in block.rows:
            for pane in row.texts:
                text = pane.text.replace("\n", "")
                if font.missing(text):
                    problems.append(f"{page.number:03d}/{block.name}: 글꼴에 없는 글자 {font.missing(text)}")
                    continue
                width = font.width(text, pane.font_size, pane.char_space)
                right = pane.x + width
                if right > block.right + 4:           # 정발 설명서의 줄도 블록 오른쪽을 3쯤 넘는다
                    problems.append(f"{page.number:03d}/{block.name}: 줄이 블록을 {right - block.right:.0f}만큼 넘는다: {text}")
                if width > pane.width + 0.5:
                    # 본체의 설명서 보기는 상자 폭을 넘는 글을 상자 안에서 다시 줄바꿈해 다음 줄에 겹쳐 그린다(에뮬레이터에서 확인)
                    problems.append(f"{page.number:03d}/{block.name}: 글이 글 상자 폭({pane.width:.0f})을 넘는다: {text}")
    return problems


def describe(page: Page) -> str:
    """쪽의 블록과 원문을 보여 준다(번역 대조용)."""
    out = []
    for block in sorted(page.blocks, key=lambda b: (b.y, b.x)):
        kinds = "".join("M" if row.marker else ("J" if len(row.texts) > 1 else "T" if row.texts else "P") for row in block.rows)
        size = block.rows[0].texts[0].font_size if block.rows and block.rows[0].texts else 0
        out.append(f"[{block.name}] y={block.y:.0f} x={block.x:.0f} w={block.width:.0f} 줄={kinds} 글꼴={size:.0f}")
        for line in block.text().split("\n"):
            out.append(f"    {line}")
    if page.unassigned:
        out.append("(블록 밖) " + ", ".join(f"{p.name}:{p.text!r}" if p.kind == "txt1" else p.name for p in page.unassigned))
    return "\n".join(out)


_PAGE_FILE = re.compile(r"blyt/Page_(\d{3})_(large|small)_(\d+|bg|info)\.bclyt")


def page_numbers(files: dict[str, bytes]) -> list[int]:
    return sorted({int(m.group(1)) for name in files if (m := _PAGE_FILE.fullmatch(name))})


_FOREIGN = re.compile(r"[぀-ヺー-ヿ一-鿿]")   # 가나·한자: 한국어로 채운 쪽에 남으면 안 된다(가운뎃점 ・은 한국어 설명서도 쓴다)
_REF = re.compile(r"→(\d+)")


_REF_LIST = re.compile(r"→(\d+(?:, ?\d+)*)")


def renumber_refs(page: Page, numbers: dict[int, int], font: FontMetrics, widen: bool = False) -> list[str]:
    """쪽 안의 ｢(→N)｣ 쪽 번호를 numbers(옛 화면 번호 → 새 화면 번호)로 바꾼다. 줄 끝의 ｢(→｣ 다음 줄 첫머리 숫자도 본다.

    숫자 폭이 모두 같을 때만 쓴다. 기본은 자릿수가 같은 번호만 바꾼다(글 폭이 그대로라 줄 배치가 바뀌지 않는다).
    widen이면 ｢(→24, 25, 26페이지)｣처럼 나열한 번호도 모두 바꾸고, 자릿수가 늘어 줄이 넓어지는 것도 허락한다:
    그 줄이 글 상자 폭 안에 들면 그대로, 양쪽 맞춤 줄이면 자간을 줄여 상자 폭에 맞추고, 그래도 넘으면 BcmaError.
    바꾼 곳 목록을 돌려준다."""
    if len({font.advance[ord(d)] for d in "0123456789"}) != 1:
        raise BcmaError("글꼴의 숫자 폭이 같지 않아 쪽 번호를 바꿀 수 없다")
    changed: list[str] = []

    def value(old: int) -> int:
        new = numbers.get(old, old)
        if len(str(new)) != len(str(old)) and not widen:
            raise BcmaError(f"쪽 번호 {old} → {new}: 자릿수가 달라 줄 배치가 바뀐다")
        return new

    def swap(match: re.Match) -> str:
        if not widen:
            return f"→{value(int(match.group(1)))}"
        return "→" + re.sub(r"\d+", lambda m: str(value(int(m.group(0)))), match.group(1))

    pattern = _REF_LIST if widen else _REF
    for block in page.blocks:
        panes = [pane for row in sorted(block.rows, key=lambda r: r.y) for pane in row.texts]
        carry = False
        for pane in panes:
            text = pane.text
            new = pattern.sub(swap, text)
            if carry:
                head = re.match(r"\d+", new)
                if head:
                    new = str(value(int(head.group(0)))) + new[head.end():]
            carry = new.rstrip("\n").endswith("→")
            if new != text:
                if widen and len(new) != len(text):
                    plain = new.replace("\n", "")
                    natural = font.width(plain, pane.font_size)
                    if natural + pane.char_space * (len(plain) - 1) > pane.width + 0.5:
                        if natural > pane.width + 0.5 or len(plain) < 2:
                            raise BcmaError(f"쪽 번호를 바꾼 줄이 글 상자 폭({pane.width:.0f})을 넘는다: {plain}")
                        pane.char_space = max(0.0, (pane.width - natural) / (len(plain) - 1))
                pane.text = new
                changed.append(f"{text.strip()!r} → {new.strip()!r}")
    return changed


def build_korean_manual(donor: bytes, korean_base: bytes, spec: dict, font: FontMetrics,
                        pictures: dict[str, bytes] | None = None, donor_base: bytes | None = None,
                        *, text_only: bool = False) -> tuple[bytes, dict]:
    """다른 지역의 새 설명서(donor)와 정발 한국판 설명서(korean_base)로 한국어 설명서를 만든다.

    spec의 쪽 번호("001" 등)에 든 쪽은 donor의 틀에 한국어 글을 채우고, 나머지 쪽은 정발 한국판 쪽을 그대로 쓴다.
    쪽 수가 다르면 spec["page_map"]({donor 쪽: 정발 한국판 쪽})으로 짝을 적는다. 이때 정발 쪽은 새 번호로 옮기고
    쪽 안의 ｢(→N)｣도 새 화면 번호로 바꾸며, 목차는 donor의 것(쪽·분류 구성)에 정발 제목을 넣어 쓴다.
    짝이 없고 spec에도 없는 donor 쪽이 있으면 BcmaError.
    그림은 pictures({이름: bclim})에 있으면 그것을, 정발 한국판에 같은 이름이 있으면 그것을, 없으면 donor 것을 쓴다.
    donor_base(donor와 같은 지역의 옛 설명서)를 주면 그림이 새 판에서 바뀌었는지 본다: 바뀐 그림은 정발 한국판 것(옛 화면)을 쓸 수 없으므로
    pictures에 있어야 한다. donor에만 있는 그림은 spec["donor_pictures"]에 이름을 적어 글자가 없음을 밝혀야 쓴다
    (donor_base나 donor_pictures가 있을 때 검사한다).
    (Manual.bcma, 보고)를 돌려준다. 채운 쪽에 가나·한자가 남거나 줄이 블록을 넘으면 BcmaError.
    """
    from .bcma import build_bcma, check_bcma, read_bcma

    donor_arcs, base_arcs = read_bcma(donor), read_bcma(korean_base)

    def arc(arcs: dict, suffix: str) -> tuple[str, dict[str, bytes]]:
        names = [name for name in arcs if name.endswith(suffix)]
        if len(names) != 1:
            raise BcmaError(f"{suffix} 묶음이 하나가 아니다: {names}")
        return names[0], arcs[names[0]]

    base_prefix = arc(base_arcs, "_index.arc")[0][:-len("_index.arc")]
    out: dict[str, dict[str, bytes]] = {"BcmaInfo.arc": dict(base_arcs["BcmaInfo.arc"])}
    report = {"filled": {}, "kept": [], "problems": [], "textures": {}}
    used_textures: set[str] = set()
    donor_textures, base_textures = arc(donor_arcs, "_texture.arc")[1], arc(base_arcs, "_texture.arc")[1]
    donor_aliases: dict[str, str] = {}
    original_art: dict[str, bytes] = {}
    if text_only:
        # 같은 이름의 그림이 지역마다 다르면 참조 이름만 바꿔 두 원본을 모두 사용한다.
        for path in sorted(donor_textures.keys() & base_textures.keys()):
            if donor_textures[path] == base_textures[path]:
                continue
            name = f"k3ee-jp-{len(donor_aliases):03d}.bclim"
            if f"timg/{name}" in donor_textures or f"timg/{name}" in base_textures:
                raise BcmaError(f"원본 그림과 경로가 겹친다: {name}")
            donor_aliases[path.removeprefix("timg/")] = name
            original_art[name] = donor_textures[path]
    splits: dict[str, list[int]] = {}

    page_map = {int(k): int(v) for k, v in spec["page_map"].items()} if "page_map" in spec else None
    report["renumbered"] = []
    for size in ("large", "small"):
        donor_files, base_files = arc(donor_arcs, f"_{size}.arc")[1], arc(base_arcs, f"_{size}.arc")[1]
        numbers = page_numbers(donor_files)
        base_numbers = page_numbers(base_files)
        if page_map is None:
            if numbers != base_numbers:
                raise BcmaError("두 설명서의 쪽 수가 다르다(spec에 page_map이 필요하다)")
            mapping = {n: n for n in numbers}
        else:
            mapping = page_map
            if not set(mapping) <= set(numbers) or not set(mapping.values()) <= set(base_numbers):
                raise BcmaError("page_map에 없는 쪽이 있다")
            if len(set(mapping.values())) != len(mapping):
                raise BcmaError("page_map이 정발 쪽 하나를 두 번 쓴다")
        display = {base + 1: donor + 1 for donor, base in mapping.items()}       # 화면 번호(1부터)
        files: dict[str, bytes] = {}
        splits[size] = []
        for number in numbers:
            key = f"{number:03d}"
            prefix = f"blyt/Page_{key}_{size}_"
            if key in spec:
                source = donor_files
                page_files = {name: blob for name, blob in source.items() if name.startswith(prefix)}
            elif number in mapping:
                old_prefix = f"blyt/Page_{mapping[number]:03d}_{size}_"
                source = {prefix + name[len(old_prefix):]: blob for name, blob in base_files.items()
                          if name.startswith(old_prefix)}
                page_files = dict(source)
                if any(old != new for old, new in display.items()):
                    page = Page(source, number, size)
                    changes = renumber_refs(page, display, font, widen=bool(spec.get("renumber_widen")))
                    if changes:
                        page_files.update(page.to_files())
                        report["renumbered"] += [f"{key}({size}): {c}" for c in changes]
            else:
                raise BcmaError(f"쪽 {key}: 채울 글도 짝인 정발 쪽도 없다")
            if key in spec:
                page = Page(source, number, size)
                base_page = Page(base_files, mapping[number], size) if number in mapping else None
                # 단계 번호 칸(좁은 _info 블록)에 단계 제목 첫 줄이 걸린 원본 짜임: 그 블록은 글 상자 폭까지를 블록으로 본다
                for name in spec.get("wide_blocks", {}).get(key, []):
                    block = page.block(name)
                    block.width = max(p.x + p.width for row in block.rows for p in row.texts) - block.x
                for name, text in spec[key].items():
                    if isinstance(text, dict):              # 큰 글자·작은 글자 쪽을 따로 적은 것
                        text = text[size]
                    try:
                        if text == "=":             # 짝인 정발 쪽의 같은 이름 블록을 그대로
                            if base_page is None:
                                raise BcmaError(f"{name}: 짝인 정발 쪽이 없다")
                            copy_block(page.block(name), base_page.block(name))
                        elif isinstance(text, list):
                            set_rows(page.block(name), text, font, unhang=bool(spec.get("unhang_rows")))
                        elif spec.get("keep_latin_words"):
                            # 영문 낱말을 지키며 채워 보고, 줄이 모자라면 원래대로 돌려 글자 단위로 다시 채운다
                            saved = {n: [(m, bytes(raw)) for m, raw in layout.sections] for n, layout in page.layouts.items()}
                            try:
                                fill_block(page.block(name), text, font, keep_words=True)
                            except BcmaError:
                                for n, layout in page.layouts.items():
                                    layout.sections[:] = [(m, bytearray(raw)) for m, raw in saved[n]]
                                fill_block(page.block(name), text, font)
                        else:
                            fill_block(page.block(name), text, font)
                    except (BcmaError, KeyError) as exc:
                        report["problems"].append(f"{key}({size}): {exc}")
                page_files.update(page.to_files())
                report["problems"] += check_page(page, font)
                for layout in page.layouts.values():
                    for pane in layout.panes:
                        if pane.kind == "txt1" and _FOREIGN.search(pane.text):
                            report["problems"].append(f"{key}({size})/{pane.name}: 옮기지 않은 글이 남았다: {pane.text!r}")
                report["filled"].setdefault(key, len(spec[key]))
            elif key not in report["kept"]:
                report["kept"].append(key)
            for name, blob in page_files.items():
                layout = Layout(blob)
                page_textures = layout.names("txl1")
                if key in spec and donor_aliases.keys() & set(page_textures):
                    layout.rename_textures(donor_aliases)
                    page_files[name] = layout.to_bytes()
                    page_textures = layout.names("txl1")
                used_textures.update(page_textures)
            files.update(page_files)
            splits[size].append(sum(1 for name in page_files if name[len(prefix):-6].isdigit()))
        out[f"{base_prefix}_{size}.arc"] = files

    index_name, index_files = arc(base_arcs, "_index.arc")
    base_index = Layout(index_files["blyt/Index.bclyt"])
    if page_map is None:
        index = base_index
    else:
        # 쪽·분류 구성은 donor 목차를 쓰고, 짝인 정발 쪽의 제목과 같은 이름의 정발 분류 제목을 넣는다
        index = Layout(arc(donor_arcs, "_index.arc")[1]["blyt/Index.bclyt"])
        for pane in index.panes:
            if pane.kind != "txt1":
                continue
            if pane.name.startswith("PageTitle_") and int(pane.name[10:]) in page_map:
                pane.text = base_index.find(f"PageTitle_{page_map[int(pane.name[10:])]:03d}").text
            elif pane.name.startswith("Category_"):
                try:
                    pane.text = base_index.find(pane.name).text
                except KeyError:
                    pass
    for name, text in spec.get("titles", {}).items():
        if font.missing(text):
            raise BcmaError(f"{name}: 본체 글꼴에 없는 글자 {font.missing(text)}")
        index.find(name).text = text
    for pane in index.panes:
        if pane.kind == "txt1" and _FOREIGN.search(pane.text):
            report["problems"].append(f"목차 {pane.name}: 옮기지 않은 글이 남았다: {pane.text!r}")
    meta = index.find("MetaData")
    index.set_user_ints(meta, "SplitNumL", splits["large"])
    index.set_user_ints(meta, "SplitNumS", splits["small"])
    out[index_name] = {"blyt/Index.bclyt": index.to_bytes()}

    old_textures = arc(read_bcma(donor_base), "_texture.arc")[1] if donor_base else None
    allowed = set(spec.get("donor_pictures", []))
    textures: dict[str, bytes] = {}
    for name in sorted(used_textures):
        path = f"timg/{name}"
        changed = old_textures is not None and path in donor_textures and old_textures.get(path) != donor_textures[path]
        if text_only and name in original_art:
            textures[path], origin = original_art[name], "원본(일본판)"
        elif text_only and path in base_textures:
            textures[path], origin = base_textures[path], "정발 한국판"
        elif text_only and path in donor_textures:
            textures[path], origin = donor_textures[path], "원본(일본판)"
        elif pictures and name in pictures:
            textures[path], origin = pictures[name], "새 그림"
        elif changed and path in base_textures:
            report["problems"].append(f"그림 {name}: 새 판에서 화면이 바뀌어 정발 한국판 그림을 쓸 수 없다(한국어 그림이 필요하다)")
            continue
        elif path in base_textures:
            textures[path], origin = base_textures[path], "정발 한국판"
        elif path in donor_textures:
            if (old_textures is not None or "donor_pictures" in spec) and name[:-6] not in allowed:
                report["problems"].append(f"그림 {name}: 원본(일본판) 그림이다. 글자가 없으면 donor_pictures에 적는다")
                continue
            textures[path], origin = donor_textures[path], "원본(일본판)"
        else:
            raise BcmaError(f"그림 {name}이 어느 설명서에도 없다")
        report["textures"][name] = origin
    out[f"{base_prefix}_texture.arc"] = textures

    report["splits"] = splits
    if report["problems"]:
        raise BcmaError("설명서를 채우지 못했다:\n  " + "\n  ".join(report["problems"]))
    data = build_bcma(out)
    problems = check_bcma(data)
    if problems:
        raise BcmaError("다시 묶은 설명서에 문제가 있다: " + "; ".join(problems[:5]))
    return data, report
