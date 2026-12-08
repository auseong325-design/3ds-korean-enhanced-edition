"""어느새 교환 일기(Swapnote) 안내 일기 `lang/<언어>/TL*.rldat.l` 읽기 — 필체 참고용(일러스트 교환 일기 한국어 손글씨를 맞출 때).

겉: 닌텐도 허프만 8비트 압축(k3ee/huffman.py). 속: 머리(…`TLRF`…), 편지지 이름(`PRESET_LP_…`), 쪽마다 미리 보기 JPEG(80×48),
그 뒤 LZ 묶음 하나에 쪽마다 [u16 기록 수 n, u16 점 수 m, u32 특수 기록 수 c(n = m + c)] + 특수 기록 c × 4바이트 + 점 m × 4바이트:
  32비트 리틀엔디언으로 비트 0–7 x, 비트 8–16 y(9비트), 비트 17 = 다음 점으로 이어짐, 비트 24–31 색 칸(0 = 검정, 1 = 둘째 색 …).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

from .huffman import decompress as unhuff
from .lz import decompress as unlz


@dataclass
class Stroke:
    points: list[tuple[int, int]] = field(default_factory=list)
    thick: bool = False
    color: int = 0


def read_letter(path: Path) -> list[list[Stroke]]:
    """쪽마다 획 목록."""
    data = path.read_bytes()
    raw = unhuff(data) if data[0] in (0x24, 0x28) else unlz(data)
    if raw[0x18:0x1C] != b"TLRF":
        raise ValueError("안내 일기(TLRF)가 아니다")
    body = _find_body(raw)
    pages, pos = [], 0
    while pos + 8 <= len(body):
        n, m, c = struct.unpack_from("<HHI", body, pos)
        if n == 0 or n != m + c:
            break
        strokes, cur = [], None
        start = pos + 8 + 4 * c
        for i in range(m):
            word = struct.unpack_from("<I", body, start + 4 * i)[0]
            x, y, color = word & 0xFF, (word >> 8) & 0x1FF, word >> 24
            if cur is None:
                cur = Stroke([], False, color)
            cur.points.append((x, y))
            if not word & 0x20000:
                strokes.append(cur)
                cur = None
        if cur:
            strokes.append(cur)
        pages.append(strokes)
        pos += 8 + 4 * n
    return pages


def _find_body(raw: bytes) -> bytes:
    """미리 보기 JPEG들 뒤의 LZ 묶음(획 자료). 위치를 적은 머리를 아직 몰라, 쪽 머리([n, m, c], n = m + c)로 시작하고
    쪽들을 다 읽으면 끝이 딱 맞는 첫 묶음을 찾는다."""
    first_jpeg = raw.find(b"\xff\xd8\xff")
    for p in range(max(first_jpeg, 0), len(raw) - 8):
        if raw[p] not in (0x10, 0x11):
            continue
        size = int.from_bytes(raw[p + 1:p + 4], "little")
        if not 64 <= size <= 0x40000:
            continue
        try:
            body = unlz(raw[p:])
        except Exception:
            continue
        pos = 0
        while pos + 8 <= len(body):
            n, m, c = struct.unpack_from("<HHI", body, pos)
            if n == 0 or n != m + c or c > 64:
                break
            pos += 8 + 4 * n
        # 사진이 붙은 일기는 쪽들 뒤에 0으로 된 끝 기록(8바이트)이 하나 더 있다
        if pos > 0 and (pos == len(body) or (len(body) - pos <= 8 and not any(body[pos:]))):
            return body
    raise ValueError("획 자료를 찾지 못했다")


def render_page(strokes: list[Stroke], scale: int = 2, width: int = 2):
    """쪽 그림. 원래 좌표는 세로로 긴 192×320 칸(x 0–191, y 0–319)이고 x·y를 바꿔(전치) 320×192 가로 쪽으로 보인다."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (192 * scale, 320 * scale), (250, 248, 240))
    draw = ImageDraw.Draw(img)
    colors = {0: (40, 40, 40), 1: (210, 30, 30), 2: (30, 80, 200), 3: (30, 150, 60)}
    for s in strokes:
        w = scale * width
        pts = [(x * scale, y * scale) for x, y in s.points]
        c = colors.get(s.color, (120, 120, 120))
        if len(pts) == 1:
            draw.ellipse([pts[0][0] - w / 2, pts[0][1] - w / 2, pts[0][0] + w / 2, pts[0][1] + w / 2], fill=c)
        else:
            draw.line(pts, fill=c, width=w, joint="curve")
    return img.transpose(Image.TRANSPOSE)
