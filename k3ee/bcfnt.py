"""CFNT(bcfnt) 3.0 글꼴 읽기·쓰기. 광장의 LA4 테두리 글꼴과 시스템 A4 글꼴을 다룬다.

글리프 그림은 (L, A) 4비트 값의 행 목록으로 다룬다. A4 글꼴은 L을 15로 둔다.
텍스처는 3DS의 8×8 타일 Z-순서(Morton) 배치다.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

LA4, A4 = 9, 11
_MORTON = [(sum(((i >> (2 * b)) & 1) << b for b in range(3)), sum(((i >> (2 * b + 1)) & 1) << b for b in range(3)))
           for i in range(64)]


@dataclass
class Font:
    finf: dict
    tglp: dict
    sheets: list[bytes]
    widths: list[tuple[int, int, int]]          # 글리프 번호 → (left, glyph width, char width)
    cmap: dict[int, int] = field(default_factory=dict)   # 문자 코드 → 글리프 번호

    @property
    def per_sheet(self) -> int:
        return self.tglp["row"] * self.tglp["line"]

    def glyph(self, index: int) -> list[list[tuple[int, int]]]:
        """셀 전체(cell_width × cell_height)의 (L, A) 화소."""
        t = self.tglp
        sheet = self.sheets[index // self.per_sheet]
        cell = index % self.per_sheet
        x0 = (cell % t["row"]) * (t["cell_width"] + 1) + 1
        y0 = (cell // t["row"]) * (t["cell_height"] + 1) + 1
        return [[_get(sheet, t["format"], t["sheet_width"], x0 + x, y0 + y) for x in range(t["cell_width"])]
                for y in range(t["cell_height"])]


def _offset(width: int, x: int, y: int) -> int:
    tile = (y // 8) * (width // 8) + x // 8
    return tile * 64 + _MORTON_INDEX[(x % 8, y % 8)]


_MORTON_INDEX = {xy: i for i, xy in enumerate(_MORTON)}


def _get(sheet: bytes, fmt: int, width: int, x: int, y: int) -> tuple[int, int]:
    n = _offset(width, x, y)
    if fmt == LA4:
        return sheet[n] >> 4, sheet[n] & 15
    return 15, (sheet[n // 2] >> (4 * (n & 1))) & 15


def parse(data: bytes) -> Font:
    if data[:4] != b"CFNT" or struct.unpack_from("<I", data, 8)[0] != 0x03000000:
        raise ValueError("CFNT 3.0이 아님")
    finf_at = struct.unpack_from("<H", data, 6)[0]
    if data[finf_at:finf_at + 4] != b"FINF":
        raise ValueError("FINF 없음")
    names = ("type", "linefeed", "alter", "left", "glyph_width", "char_width", "encoding")
    finf = dict(zip(names, struct.unpack_from("<BBHbBBB", data, finf_at + 8)))
    p_tglp, p_cwdh, p_cmap = struct.unpack_from("<3I", data, finf_at + 16)
    finf.update(zip(("height", "width", "ascent"), struct.unpack_from("<3B", data, finf_at + 28)))
    names = ("cell_width", "cell_height", "baseline", "max_width", "sheet_size", "sheets", "format",
             "row", "line", "sheet_width", "sheet_height")
    tglp = dict(zip(names, struct.unpack_from("<BBbBIHHHHHH", data, p_tglp)))
    if tglp["format"] not in (LA4, A4):
        raise ValueError(f"지원하지 않는 텍스처 형식: {tglp['format']}")
    image = struct.unpack_from("<I", data, p_tglp + 20)[0]
    sheets = [data[image + i * tglp["sheet_size"]:image + (i + 1) * tglp["sheet_size"]] for i in range(tglp["sheets"])]
    widths = []
    while p_cwdh:
        low, high, p_next = struct.unpack_from("<HHI", data, p_cwdh)
        if low != len(widths):
            raise ValueError("CWDH 구간이 이어지지 않음")
        widths += [struct.unpack_from("<bBB", data, p_cwdh + 8 + 3 * i) for i in range(high - low + 1)]
        p_cwdh = p_next
    cmap = {}
    while p_cmap:
        low, high, method, _, p_next = struct.unpack_from("<HHHHI", data, p_cmap)
        body = p_cmap + 12
        if method == 0:
            first = struct.unpack_from("<H", data, body)[0]
            cmap.update((low + i, first + i) for i in range(high - low + 1))
        elif method == 1:
            for i in range(high - low + 1):
                glyph = struct.unpack_from("<H", data, body + 2 * i)[0]
                if glyph != 0xFFFF:
                    cmap[low + i] = glyph
        else:
            for i in range(struct.unpack_from("<H", data, body)[0]):
                code, glyph = struct.unpack_from("<HH", data, body + 2 + 4 * i)
                if glyph != 0xFFFF:
                    cmap[code] = glyph
        p_cmap = p_next
    return Font(finf, tglp, sheets, widths, cmap)


def build(font: Font, glyphs: list[tuple[int, list[list[tuple[int, int]]], tuple[int, int, int]]]) -> bytes:
    """(문자 코드, 셀 그림, 너비 정보) 목록으로 같은 셀 규격의 CFNT를 새로 쓴다.

    글리프 번호는 주어진 순서대로 매기고 문자표는 코드순 스캔 표(방식 2) 하나로 쓴다.
    FINF의 대체 글리프는 원래 대체 글리프가 가리키던 문자를 따라간다.
    """
    t = font.tglp
    per_sheet = font.per_sheet
    count = -(-len(glyphs) // per_sheet)
    size = t["sheet_size"]
    sheets = [bytearray(size) for _ in range(count)]
    if t["format"] not in (LA4, A4):
        raise ValueError("LA4·A4 글꼴만 쓸 수 있음")
    for index, (_, image, _) in enumerate(glyphs):
        sheet = sheets[index // per_sheet]
        cell = index % per_sheet
        x0 = (cell % t["row"]) * (t["cell_width"] + 1) + 1
        y0 = (cell // t["row"]) * (t["cell_height"] + 1) + 1
        for y, line in enumerate(image):
            for x, (lum, alpha) in enumerate(line):
                n = _offset(t["sheet_width"], x0 + x, y0 + y)
                if t["format"] == LA4:
                    if lum or alpha:
                        sheet[n] = lum << 4 | alpha
                elif alpha:                                   # A4: 한 바이트에 두 화소, 짝수 번째가 아래 4비트
                    sheet[n // 2] |= alpha << (4 * (n & 1))
    codes = [code for code, _, _ in glyphs]
    if len(set(codes)) != len(codes):
        raise ValueError("문자 코드 중복")
    alter_code = next((code for code, glyph in font.cmap.items() if glyph == font.finf["alter"]), None)
    alter = codes.index(alter_code) if alter_code in codes else 0

    def pad(blob: bytes) -> bytes:
        return blob + bytes(-len(blob) % 4)

    header_size, finf_size = 0x14, 0x20
    tglp_at = header_size + finf_size
    image_at = 0x80                                   # 원본과 같은 정렬
    tglp_size = image_at - tglp_at + size * count
    cwdh_at = tglp_at + tglp_size
    cwdh_body = pad(b"".join(struct.pack("<bBB", *w) for _, _, w in glyphs))
    cwdh_size = 8 + 8 + len(cwdh_body)
    cmap_at = cwdh_at + cwdh_size
    pairs = sorted(zip(codes, range(len(codes))))
    cmap_body = pad(struct.pack("<H", len(pairs)) + b"".join(struct.pack("<HH", c, g) for c, g in pairs))
    cmap_size = 8 + 12 + len(cmap_body)
    total = cmap_at + cmap_size
    f = font.finf
    out = bytearray()
    out += struct.pack("<4sHHIIH2x", b"CFNT", 0xFEFF, header_size, 0x03000000, total, 4)
    out += struct.pack("<4sIBBHbBBB3I3Bx", b"FINF", finf_size, f["type"], f["linefeed"], alter, f["left"],
                       f["glyph_width"], f["char_width"], f["encoding"], tglp_at + 8, cwdh_at + 8, cmap_at + 8,
                       f["height"], f["width"], f["ascent"])
    out += struct.pack("<4sIBBbBIHHHHHHI", b"TGLP", tglp_size, t["cell_width"], t["cell_height"], t["baseline"],
                       t["max_width"], size, count, t["format"], t["row"], t["line"], t["sheet_width"],
                       t["sheet_height"], image_at)
    out += bytes(image_at - len(out))
    for sheet in sheets:
        out += sheet
    out += struct.pack("<4sIHHI", b"CWDH", cwdh_size, 0, len(glyphs) - 1, 0) + cwdh_body
    out += struct.pack("<4sIHHHHI", b"CMAP", cmap_size, 0, 0xFFFF, 2, 0, 0) + cmap_body
    if len(out) != total:
        raise ValueError("CFNT 크기 계산 오류")
    return bytes(out)
