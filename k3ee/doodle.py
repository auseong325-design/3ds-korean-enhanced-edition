"""일러스트 교환 일기의 필적(SHEET1)과 색 목록(COLSLT1). 일본판 v4176 자료에서 읽어 낸 형식이다.

SHEET1: 머리 0x40(+0 한 장의 최대 점 수 6000, +4 점 수), 이어서 점마다 32비트.
    비트 4~11  y(0~255)          비트 12~19 x(0~255)
    비트 21    굵은 펜             비트 22    획이 이어짐(획의 마지막 점은 0)
    비트 24~27 색 칸 번호(COLSLT1의 차례가 아니라 팔레트 칸. 0 = 기본 검정)
  점은 그린 순서대로 있고, 앱은 이 순서로 다시 그려 보여 준다(리플레이).
  비트 0~3이 0이 아닌 기록은 점이 아니라 표시다(안내 편지 쪽 머리의 0x9, 레슨의 단계 구분 0xF 등). 그대로 옮긴다.
COLSLT1: +0 색 수, +4 전체 크기, 0x10부터 색마다 0x4C(+0 ID, +4 RGBA4444, +0xC 이름 UTF-16).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

CAPACITY = 6000
CONTINUE = 1 << 22
THICK = 1 << 21
ATTR_MASK = 0xFFA00000            # 굵기·색 등 점의 성질(좌표·이어짐 빼고)


@dataclass
class Stroke:
    points: list[tuple[int, int]]          # (x, y)
    attr: int = 0                           # ATTR_MASK 안의 비트
    joined: bool = False                    # 마지막 점에도 ｢이어짐｣이 켜져 있다(획 중간에 성질이 바뀌는 드문 자료)
    raw: int | None = None                  # 점이 아닌 표시 기록(그대로 옮긴다). 이때 points는 비어 있다

    @property
    def thick(self) -> bool:
        return bool(self.attr & THICK)

    @property
    def color(self) -> int:
        return (self.attr >> 24) & 0xF

    @property
    def mark(self) -> bool:
        return self.raw is not None

    def bbox(self) -> tuple[int, int, int, int]:
        if not self.points:
            return (0, 0, 0, 0)
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        return min(xs), min(ys), max(xs), max(ys)


@dataclass
class Sheet:
    strokes: list[Stroke] = field(default_factory=list)
    head: bytes = bytes(0x40)

    def point_count(self) -> int:
        return sum(len(s.points) for s in self.strokes)


def read_sheet(data: bytes) -> Sheet:
    _capacity, count = struct.unpack_from("<II", data, 0)
    if 0x40 + count * 4 != len(data):
        raise ValueError("SHEET1 크기가 점 수와 맞지 않는다")
    strokes: list[Stroke] = []
    current: Stroke | None = None
    for (record,) in struct.iter_unpack("<I", data[0x40:]):
        if record & 0xF:
            if current is not None:
                current.joined = True
                current = None
            strokes.append(Stroke([], 0, raw=record))
            continue
        if record & 0x00100000:
            raise ValueError(f"SHEET1에 모르는 비트가 있다: {record:08X}")
        point = ((record >> 12) & 0xFF, (record >> 4) & 0xFF)
        attr = record & ATTR_MASK
        if current is None or current.attr != attr:
            if current is not None:
                current.joined = True
            current = Stroke([], attr)
            strokes.append(current)
        current.points.append(point)
        if not record & CONTINUE:
            current = None
    if current is not None:
        current.joined = True
    return Sheet(strokes, data[:0x40])


def write_sheet(sheet: Sheet) -> bytes:
    count = sheet.point_count() + sum(1 for s in sheet.strokes if s.mark)
    capacity = struct.unpack_from("<I", sheet.head, 0)[0] or CAPACITY
    if count > capacity:
        raise ValueError(f"점이 너무 많다: {count} > {capacity}")
    out = bytearray(sheet.head)
    struct.pack_into("<II", out, 0, capacity, count)
    for stroke in sheet.strokes:
        if stroke.mark:
            out += struct.pack("<I", stroke.raw)
            continue
        for i, (x, y) in enumerate(stroke.points):
            last = i == len(stroke.points) - 1
            out += struct.pack("<I", (y & 0xFF) << 4 | (x & 0xFF) << 12 | stroke.attr | (0 if last and not stroke.joined else CONTINUE))
    return bytes(out)


@dataclass
class Color:
    ident: int
    rgba4444: int
    name: str

    @property
    def rgb(self) -> tuple[int, int, int]:
        v = self.rgba4444
        return ((v >> 12 & 0xF) * 17, (v >> 8 & 0xF) * 17, (v >> 4 & 0xF) * 17)


def read_colors(data: bytes) -> list[Color]:
    count = struct.unpack_from("<I", data, 0)[0]
    out = []
    for i in range(count):
        at = 0x10 + i * 0x4C
        ident, rgba = struct.unpack_from("<II", data, at)
        name = data[at + 0xC:at + 0x4C].decode("utf-16-le").split("\0")[0]
        out.append(Color(ident, rgba & 0xFFFF, name))
    return out


def rename_colors(data: bytes, names: dict[str, str]) -> bytes:
    """색 이름을 바꾼다(자리 길이는 그대로, 이름 뒤는 0으로 채운다)."""
    out = bytearray(data)
    for i in range(struct.unpack_from("<I", data, 0)[0]):
        at = 0x10 + i * 0x4C + 0xC
        old = data[at:at + 0x40].decode("utf-16-le").split("\0")[0]
        if old in names:
            raw = names[old].encode("utf-16-le")
            if len(raw) > 0x3E:
                raise ValueError(f"색 이름이 길다: {names[old]}")
            out[at:at + 0x40] = raw + bytes(0x40 - len(raw))
    return bytes(out)


PALETTE = {0: (48, 48, 48), 1: (224, 0, 16), 9: (224, 0, 16)}


def render(sheet: Sheet, scale: int = 3, numbers: bool = False, palette: dict[int, tuple[int, int, int]] | None = None,
           upto: int | None = None) -> Image.Image:
    """필적을 그림으로(확인용). numbers면 획 번호를 획의 시작점에 적는다."""
    palette = palette or PALETTE
    img = Image.new("RGB", (256 * scale, 256 * scale), (250, 248, 240))
    draw = ImageDraw.Draw(img)
    for index, stroke in enumerate(sheet.strokes[:upto]):
        if stroke.mark:
            continue
        color = palette.get(stroke.color, (0, 90, 200))
        width = scale * (5 if stroke.thick else 2)
        pts = [(x * scale, y * scale) for x, y in stroke.points]
        if len(pts) == 1:
            r = width / 2
            draw.ellipse([pts[0][0] - r, pts[0][1] - r, pts[0][0] + r, pts[0][1] + r], fill=color)
        else:
            draw.line(pts, fill=color, width=width, joint="curve")
    if numbers:
        for index, stroke in enumerate(sheet.strokes[:upto]):
            if stroke.mark:
                continue
            x, y = stroke.points[0]
            draw.text((x * scale + 2, y * scale - 4), str(index), fill=(0, 120, 0))
    return img
