"""설명서 그림(bclim)의 일본어 글자를 한국어로 바꾼다. 처리 순서는 modules/<모듈>/manual/pictures.json에 적는다.

그림 하나의 항목:

    "cap_MEET_15": {
      "base": "jl",                       바탕 그림(묶음 이름 jl·kb·us 등 → 호출한 쪽이 넘긴 텍스처 묶음)
      "ops": [
        {"copy": "kb", "file": "cap_MEET_3", "box": [x0, y0, x1, y1], "to": [x, y]},
                                          다른 그림의 상자를 그대로 옮긴다(정발 한국어 글자 등). file이 없으면 같은 이름의 그림.
                                          묶음의 그림은 bclim 바이트 또는 PIL 그림(에뮬레이터 화면 등)
        {"erase": [x0, y0, x1, y1], "sample": [...], "avoid": [[...]], "order": 2},   바탕으로 지운다(k3ee.shotedit)
        {"text": "…", "at": [x, y], "cell": 11.25, "color": [r, g, b] | "dark" | "light",
         "align": "left|center|right", "weight": 1, "fit": 폭, "opacity": 1.0, "outline": [r, g, b]}
      ]
    }

        {"hand": "…", "at": [x, y], "height": 글자 높이, "width": 글자 칸(없으면 높이×0.92), "color": [r, g, b],
         "pen": 펜 굵기(화소), "seed": 0, "wobble": 0.5}
                                          손글씨(k3ee.handwriting의 정발 필체)로 한 줄을 쓴다. 일기 사진 속 손글씨용
        {"clear": true}                   그림을 모두 투명하게 비운다(투명 바탕 글자 그림을 새 글자로 바꿀 때)

"color"가 "dark"/"light"면 바로 앞의 erase가 지운 상자 안에서 가장 어두운/밝은 화소들의 평균색을 쓴다(원래 글자색).
"fit"을 주면 글자 폭이 그 값을 넘지 않을 때까지 cell을 줄인다.
설명서 그림은 2의 거듭제곱 크기 텍스처의 왼쪽 위에 놓이고 위아래가 뒤집혀 있지 않다. 고친 그림은 원래 형식(RGBA5551·ETC1 등)으로 다시 넣는다.
"""

from __future__ import annotations

from PIL import Image

from .ctrtex import BPP, bclim_info, decode, encode
from .shotedit import TextPainter, fill_background


def _padded(width: int, height: int) -> tuple[int, int]:
    pw = ph = 8
    while pw < width:
        pw *= 2
    while ph < height:
        ph *= 2
    return pw, ph


def load(blob: bytes) -> tuple[Image.Image, tuple]:
    """설명서 bclim → (보이는 부분의 그림, 정보)."""
    width, height, fmt, size = bclim_info(blob)
    pw, ph = _padded(width, height)
    if pw * ph * BPP[fmt] // 8 != size:
        raise ValueError(f"bclim 크기가 예상과 다르다: {width}x{height} {fmt} {size}")
    full = decode(blob[:size], pw, ph, fmt).transpose(Image.FLIP_TOP_BOTTOM)
    return full.crop((0, 0, width, height)), (width, height, fmt, size, pw, ph)


def store(blob: bytes, image: Image.Image) -> bytes:
    """고친 그림을 원래 bclim의 형식·크기로 다시 넣는다. 그림 밖(채움 부분)은 원래 화소를 둔다."""
    width, height, fmt, size = bclim_info(blob)
    pw, ph = _padded(width, height)
    if image.size != (width, height):
        raise ValueError("그림 크기가 원래와 다르다")
    full = decode(blob[:size], pw, ph, fmt).transpose(Image.FLIP_TOP_BOTTOM).convert("RGBA")
    full.paste(image.convert("RGBA"), (0, 0))
    original = blob[:size] if fmt in ("ETC1", "ETC1A4") else None
    raw = encode(full.transpose(Image.FLIP_TOP_BOTTOM), fmt, original)
    if len(raw) != size:
        raise ValueError("이미지 바이트 수가 다르다")
    return raw + blob[size:]


def _extreme_color(img: Image.Image, box, dark: bool) -> tuple[int, int, int]:
    pixels = [img.getpixel((x, y))[:3] for x in range(box[0], box[2]) for y in range(box[1], box[3])]
    pixels.sort(key=lambda p: p[0] * 299 + p[1] * 587 + p[2] * 114, reverse=not dark)
    top = pixels[:max(1, len(pixels) // 12)]
    return tuple(round(sum(p[c] for p in top) / len(top)) for c in range(3))


def _handwrite(img: Image.Image, op: dict, scale: int = 4) -> Image.Image:
    """정발 필체 손글씨 한 줄을 펜 굵기 op["pen"]으로 그린다(크게 그려 줄여 가장자리를 부드럽게)."""
    from PIL import ImageDraw

    from .handwriting import line_strokes
    x, y = op["at"]
    strokes = line_strokes(op["hand"], x, y, op["height"], op.get("width"), seed=op.get("seed", 0),
                           wobble=op.get("wobble", 0.5), step=0.5)
    mask = Image.new("L", (img.width * scale, img.height * scale), 0)
    draw = ImageDraw.Draw(mask)
    pen = op.get("pen", 1.0) * scale
    for stroke in strokes:
        pts = [(px * scale, py * scale) for px, py in stroke]
        if len(pts) > 1:
            draw.line(pts, fill=255, width=max(1, round(pen)), joint="curve")
        for px, py in pts[:1] + pts[-1:]:
            draw.ellipse((px - pen / 2, py - pen / 2, px + pen / 2, py + pen / 2), fill=255)
    mask = mask.resize(img.size, Image.LANCZOS)
    ink = Image.new("RGBA", img.size, tuple(op["color"]) + (255,))
    out = img.copy()
    out.paste(ink, (0, 0), mask)
    return out


def apply(ops: list[dict], base: Image.Image, source, painter: TextPainter) -> Image.Image:
    """source(묶음 이름, 그림 이름) → 그 그림. copy가 쓴다."""
    img = base.convert("RGBA")
    last_erase = None
    original = img.copy()
    for op in ops:
        if "copy" in op:
            x0, y0, x1, y1 = op["box"]
            piece = source(op["copy"], op.get("file")).convert("RGBA").crop((x0, y0, x1, y1))
            img.paste(piece, tuple(op.get("to", (x0, y0))))
        elif "erase" in op:
            box = tuple(op["erase"])
            img = fill_background(img, box, margin=op.get("margin", 3), order=op.get("order", 2),
                                  sample=tuple(op["sample"]) if "sample" in op else None,
                                  avoid=[tuple(a) for a in op.get("avoid", [])])
            last_erase = box
        elif "text" in op:
            color = op["color"]
            if color in ("dark", "light"):
                if last_erase is None:
                    raise ValueError("글자색을 정할 지운 상자가 없다")
                color = _extreme_color(original, last_erase, color == "dark")
            cell, spacing, weight = op["cell"], op.get("spacing", 0.0), op.get("weight", 1)
            if "fit" in op:
                while painter.mask(op["text"], cell, spacing, weight)[1] > op["fit"] and cell > 5:
                    cell -= 0.25
            if "outline" in op:                     # 테두리 글자(밝은 글자 둘레의 진한 빛): 굵게 한 번 그리고 그 위에 글자
                img = painter.draw(img, tuple(op["at"]), op["text"], cell, tuple(op["outline"]), spacing=spacing,
                                   align=op.get("align", "left"), opacity=op.get("outline_opacity", 0.8),
                                   weight=weight + op.get("outline_width", 3))
            img = painter.draw(img, tuple(op["at"]), op["text"], cell, tuple(color), spacing=spacing,
                               align=op.get("align", "left"), opacity=op.get("opacity", 1.0), weight=weight)
        elif "hand" in op:
            img = _handwrite(img, op)
        elif op.get("clear"):                       # 투명 바탕의 글자 그림(로고 글자 등)을 통째로 비운다
            img = Image.new("RGBA", img.size, (0, 0, 0, 0))
        else:
            raise ValueError(f"모르는 처리: {op}")
    return img


def build_pictures(recipe: dict, textures: dict[str, dict[str, bytes]], painter: TextPainter) -> dict[str, bytes]:
    """recipe(pictures.json) → {그림 이름(.bclim): 새 bclim}. textures는 {묶음 이름: {그림 이름(.bclim): bclim}}."""
    out: dict[str, bytes] = {}
    for name, item in recipe.items():
        if name.startswith("_"):
            continue
        file = f"{name}.bclim"
        base_blob = textures[item["base"]][file]
        base, _ = load(base_blob)
        def source(group: str, other: str | None, _file=file) -> Image.Image:
            item = textures[group][f"{other}.bclim" if other else _file]
            return item if isinstance(item, Image.Image) else load(item)[0]   # 묶음에 PNG 그림(PIL)도 넣을 수 있다
        edited = apply(item["ops"], base, source, painter)
        out[file] = store(base_blob, edited)
    return out
