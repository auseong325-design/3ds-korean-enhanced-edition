"""작게 줄인 화면 사진(설명서의 bclim 등) 속 글자를 한국어로 바꾸는 도구.

1. 지우기: 글자 상자 둘레의 바탕 화소로 매끈한 면(x·y의 2차식, 채널별)을 맞추고 상자를 그 값으로 채운다.
   바탕이 단색이거나 완만한 그러데이션인 곳(메뉴 판, 제목 띠, 정보 칸)에 쓴다. 맞추기 전에 글자로 보이는 화소(잔차가 큰 것)는 빼고 다시 맞춘다.
2. 쓰기: 본체 공유 글꼴(bcfnt)의 글리프를 4배 크기로 놓은 뒤 줄여 바탕에 얹는다. 실제 화면에서 같은 글꼴로 그린 것을
   사진으로 줄인 것과 같은 과정이라 정발 한국판 사진의 글자와 모양이 비슷하다(에뮬레이터 화면에서 정발 사진 옆에 놓고 맞췄다).
"""

from __future__ import annotations

from PIL import Image, ImageFilter

OVERSAMPLE = 4


def _terms(x: float, y: float, order: int) -> list[float]:
    out = [1.0]
    if order >= 1:
        out += [x, y]
    if order >= 2:
        out += [x * x, x * y, y * y]
    return out


def _solve(rows: list[list[float]], values: list[float]) -> list[float]:
    """최소제곱(정규방정식 + 가우스 소거). 항이 6개 이하라 순수 파이썬으로 충분하다."""
    n = len(rows[0])
    a = [[0.0] * n for _ in range(n)]
    b = [0.0] * n
    for row, value in zip(rows, values):
        for i in range(n):
            b[i] += row[i] * value
            for j in range(n):
                a[i][j] += row[i] * row[j]
    for i in range(n):
        a[i][i] += 1e-9
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        a[col], a[pivot] = a[pivot], a[col]
        b[col], b[pivot] = b[pivot], b[col]
        for r in range(n):
            if r != col and a[col][col]:
                f = a[r][col] / a[col][col]
                for c in range(col, n):
                    a[r][c] -= f * a[col][c]
                b[r] -= f * b[col]
    return [b[i] / a[i][i] if a[i][i] else 0.0 for i in range(n)]


def fill_background(img: Image.Image, box: tuple[int, int, int, int], margin: int = 3, order: int = 2,
                    sample: tuple[int, int, int, int] | None = None, avoid: list[tuple[int, int, int, int]] = ()) -> Image.Image:
    """box(왼, 위, 오른, 아래 — 오른·아래는 포함하지 않음)를 둘레 바탕으로 맞춘 면으로 채운 새 그림.

    sample을 주면 그 상자 안의 화소로 맞추고(box와 avoid의 화소는 뺀다), 주지 않으면 box 둘레 margin 화소의 띠로 맞춘다."""
    out = img.convert("RGBA").copy()
    px = out.load()
    width, height = out.size
    left, top, right, bottom = box
    sx0, sy0, sx1, sy1 = sample or (left - margin, top - margin, right + margin, bottom + margin)
    sx0, sy0, sx1, sy1 = max(0, sx0), max(0, sy0), min(width, sx1), min(height, sy1)
    cx, cy, scale = (left + right) / 2, (top + bottom) / 2, max(right - left, bottom - top, 1)
    points = []
    for y in range(sy0, sy1):
        for x in range(sx0, sx1):
            if any(ax0 <= x < ax1 and ay0 <= y < ay1 for ax0, ay0, ax1, ay1 in [box, *avoid]):
                continue
            points.append((_terms((x - cx) / scale, (y - cy) / scale, order), px[x, y]))
    if len(points) < 12:
        raise ValueError(f"바탕을 맞출 화소가 모자란다: {box}")
    use = [True] * len(points)
    for _ in range(3):                                  # 글자처럼 튀는 화소를 빼고 다시 맞춘다
        rows = [t for (t, _), u in zip(points, use) if u]
        coefs = [_solve(rows, [v[c] for (_, v), u in zip(points, use) if u]) for c in range(4)]
        residual = [max(abs(sum(a * b for a, b in zip(t, coefs[c])) - v[c]) for c in range(4)) for t, v in points]
        kept = sorted(r for r, u in zip(residual, use) if u)
        limit = max(6.0, kept[int(len(kept) * 0.7)] * 2.5)
        new_use = [r <= limit for r in residual]
        if sum(new_use) < 18 or new_use == use:
            break
        use = new_use
    for y in range(top, bottom):
        for x in range(left, right):
            t = _terms((x - cx) / scale, (y - cy) / scale, order)
            px[x, y] = tuple(max(0, min(255, round(sum(a * b for a, b in zip(t, coefs[c]))))) for c in range(4))
    return out


class TextPainter:
    """본체 공유 글꼴(k3ee.bcfnt.Font)로 작은 글자를 그린다."""

    def __init__(self, font):
        self.font = font
        self._cache: dict[int, Image.Image] = {}

    def _glyph(self, index: int) -> Image.Image:
        if index not in self._cache:
            rows = self.font.glyph(index)
            img = Image.new("L", (len(rows[0]), len(rows)))
            img.putdata([alpha * 17 for row in rows for _, alpha in row])
            self._cache[index] = img
        return self._cache[index]

    def missing(self, text: str) -> list[str]:
        return sorted({ch for ch in text if ord(ch) not in self.font.cmap})

    def mask(self, text: str, cell: float, spacing: float = 0.0, weight: int = 0) -> tuple[Image.Image, float]:
        """글자의 알파 그림과 왼쪽 끝에서 잰 폭. cell은 글꼴 칸 높이(화소, 소수 가능), spacing은 글자 사이 화소.
        weight는 획을 굵게 하는 정도(4배 그림에서 넓히는 화소 수). 줄인 사진 속 글자는 원래 글꼴보다 굵어 보인다."""
        if self.missing(text):
            raise ValueError(f"글꼴에 없는 글자: {self.missing(text)}")
        tglp = self.font.tglp
        scale = cell / tglp["cell_height"] * OVERSAMPLE
        advance_total = sum(self.font.widths[self.font.cmap[ord(ch)]][2] for ch in text) * scale / OVERSAMPLE
        width = advance_total + spacing * max(0, len(text) - 1)
        canvas = Image.new("L", (int(width * OVERSAMPLE + 0.999) + OVERSAMPLE * 4, int(cell * OVERSAMPLE + 0.999) + OVERSAMPLE))
        cursor = 0.0
        for ch in text:
            index = self.font.cmap[ord(ch)]
            left, _glyph_width, advance = self.font.widths[index]
            glyph = self._glyph(index)
            size = (max(1, round(glyph.width * scale)), max(1, round(glyph.height * scale)))
            scaled = glyph.resize(size, Image.BILINEAR)
            canvas.paste(scaled, (round(cursor + left * scale), 0), scaled)
            cursor += advance * scale + spacing * OVERSAMPLE
        for _ in range(weight):
            canvas = canvas.filter(ImageFilter.MaxFilter(3))
        small = canvas.resize((canvas.width // OVERSAMPLE, canvas.height // OVERSAMPLE), Image.BOX)
        return small, width

    def draw(self, img: Image.Image, xy: tuple[float, float], text: str, cell: float, color: tuple[int, int, int],
             spacing: float = 0.0, align: str = "left", opacity: float = 1.0, weight: int = 0) -> Image.Image:
        """img(RGBA)에 글자를 얹은 새 그림. xy는 글꼴 칸의 왼쪽 위(align이 center면 가운데, right면 오른쪽 위)."""
        mask, width = self.mask(text, cell, spacing, weight)
        x, y = xy
        if align == "center":
            x -= width / 2
        elif align == "right":
            x -= width
        # 소수 자리는 4배 그림에서 미리 밀어 두는 대신, 화소 단위로만 놓는다(작은 그림에서 0.5화소 차이는 보이지 않는다)
        layer = Image.new("RGBA", mask.size, (*color, 255))
        if opacity < 1:
            mask = mask.point(lambda v: round(v * opacity))
        out = img.convert("RGBA").copy()
        out.paste(layer, (round(x), round(y)), mask)
        return out
