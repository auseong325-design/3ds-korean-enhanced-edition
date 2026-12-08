"""일러스트 교환 일기: 니키의 안내 편지에 붙은 화면 사진(PHOTO1, JPEG)의 글자를 한국어로 다시 그린다.

사진은 앱 아래 화면(320×240)을 256×192로 줄여 찍은 것이라 단추·이름표의 일본어가 그대로 보인다.
바탕은 그대로 두고 글자 자리만 지운 뒤(같은 줄의 양옆 색을 이어서 메운다) 이 모듈의 번역과 같은 말을 쓴다.
바꿀 자리는 modules/swapdoodle/tutorial/photos.json에 사진마다 적는다:
  box     지울 자리 [x0, y0, x1, y1]. 새 글자는 그 가운데에 쓴다(cx·cy로 옮길 수 있다)
  t       쓸 글(줄 바꿈 \\n). 색·크기가 바뀌는 글은 [[글, {"ink": …, "px": …}], …]
  px      글자 크기,  weight  굵기(보통 500, 굵게 700)
  ink     글자 색 [r, g, b]. 없으면 지우기 전 그 자리의 글자 색을 잰다
  edge    메울 때 쓸 옆 색: both(기본) | left | right.  fill  한 가지 색 [r, g, b]로 메울 때
글꼴은 Noto Sans KR(k3ee.badge_pics.font)을 쓴다. 사진은 빌드할 때 만들고 저장소에는 두지 않는다.
"""
from __future__ import annotations

import io
import json

from PIL import Image, ImageDraw, ImageFilter

from .badge_pics import font
from .paths import ROOT

PHOTOS = ROOT / "modules" / "swapdoodle" / "tutorial" / "photos.json"
SCALE = 4
QUALITY = 92
MAX_BYTES = 20000


def photo_specs() -> dict[str, list[dict]]:
    if not PHOTOS.exists():
        return {}
    return {k: v for k, v in json.loads(PHOTOS.read_text(encoding="utf-8")).items() if not k.startswith("_")}


def _ink(img: Image.Image, box) -> tuple[int, int, int]:
    """box 안에서 바탕과 가장 다른 화소들의 평균색(= 원래 글자 색)."""
    x0, y0, x1, y1 = box
    px = img.load()
    scored = []
    for y in range(max(0, y0), min(img.height, y1)):
        left, right = px[max(0, x0 - 1), y], px[min(img.width - 1, x1), y]
        for x in range(max(0, x0), min(img.width, x1)):
            t = (x - x0) / max(1, x1 - x0)
            base = [a + (b - a) * t for a, b in zip(left, right)]
            scored.append((sum(abs(c - b) for c, b in zip(px[x, y], base)), px[x, y]))
    scored.sort(reverse=True)
    top = [c for _, c in scored[:max(4, len(scored) // 25)]]
    return tuple(round(sum(c[i] for c in top) / len(top)) for i in range(3))


def _clear(img: Image.Image, box, edge: str = "both", fill=None) -> None:
    """box를 줄마다 양옆(바로 바깥 화소) 색을 이어서 메운다. edge가 left·right면 그쪽 색만, fill이 있으면 그 색으로."""
    x0, y0, x1, y1 = box
    px = img.load()
    for y in range(max(0, y0), min(img.height, y1)):
        left, right = px[max(0, x0 - 1), y], px[min(img.width - 1, x1), y]
        if fill:
            left = right = tuple(fill)
        elif edge != "both":
            left = right = left if edge == "left" else right
        for x in range(max(0, x0), min(img.width, x1)):
            t = (x - x0 + 0.5) / max(1, x1 - x0)
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(left, right))


def _runs(text, px: float, weight: int, ink) -> list[list[tuple[str, float, int, tuple]]]:
    """글을 줄마다 (글, 크기, 굵기, 색) 조각으로."""
    parts = [(text, {})] if isinstance(text, str) else [(t, o) for t, o in text]
    lines: list[list] = [[]]
    for chunk, options in parts:
        pieces = chunk.split("\n")
        for i, piece in enumerate(pieces):
            if i:
                lines.append([])
            if piece:
                lines[-1].append((piece, options.get("px", px), options.get("weight", weight), tuple(options.get("ink", ink))))
    return lines


def _draw_text(img: Image.Image, center, text, px: float, weight: int, ink, gap: float = 1.22) -> tuple[float, float]:
    """center(가로·세로 가운데)에 글을 쓴다. 쓴 글의 (왼쪽 끝, 오른쪽 끝) x를 돌려준다."""
    lines = _runs(text, px, weight, ink)
    layer = Image.new("RGBA", (img.width * SCALE, img.height * SCALE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    pitch = px * gap * SCALE
    top = center[1] * SCALE - pitch * (len(lines) - 1) / 2
    span = [float(img.width), 0.0]
    for n, line in enumerate(lines):
        fonts = [font(int(size * SCALE), w) for _, size, w, _ in line]
        widths = [draw.textlength(t, font=f) for (t, *_), f in zip(line, fonts)]
        x = center[0] * SCALE - sum(widths) / 2
        span = [min(span[0], x / SCALE), max(span[1], (x + sum(widths)) / SCALE)]
        base_px = max(size for _, size, _, _ in line)
        baseline = top + n * pitch + base_px * SCALE * 0.33          # 글자 가운데가 줄 가운데에 오게
        for (t, _, _, color), f, width in zip(line, fonts, widths):
            draw.text((x, baseline), t, font=f, fill=color + (255,), anchor="ls")
            x += width
    small = layer.resize(img.size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(0.35))    # 사진의 무른 정도에 맞춘다
    img.paste(small, (0, 0), small)
    return span[0], span[1]


def korean_photo(raw: bytes, ops: list[dict]) -> bytes:
    """사진 한 장(JPEG)의 글자를 한국어로 바꾼 JPEG."""
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    for op in ops:
        box = op["box"]
        ink = tuple(op["ink"]) if "ink" in op else _ink(img, box)
        _clear(img, box, op.get("edge", "both"), op.get("fill"))
        if op.get("t"):
            center = (op.get("cx", (box[0] + box[2]) / 2), op.get("cy", (box[1] + box[3]) / 2))
            left, right = _draw_text(img, center, op["t"], op["px"], op.get("weight", 500), ink)
            if op.get("fit", True) and (left < box[0] - 0.5 or right > box[2] + 0.5) and "cx" not in op:
                raise ValueError(f"글이 지운 자리보다 넓다: {op['t']} {left:.0f}~{right:.0f} / {box}")
    for quality in range(QUALITY, 60, -4):          # 원본 사진은 20KB를 넘지 않는다. 그 안에 들게 한다
        out = io.BytesIO()
        img.save(out, "JPEG", quality=quality)
        if out.tell() <= MAX_BYTES:
            return out.getvalue()
    raise ValueError("사진이 너무 크다")
