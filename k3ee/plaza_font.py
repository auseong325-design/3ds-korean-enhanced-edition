"""광장의 한글 테두리 글꼴(LA4)에 빠진 글자를 한국 시스템 글꼴에서 만들어 채운다.

정발판의 KR_*.bcfnt는 v9.0 문구에 나오는 글자만 담은 부분 글꼴이다(한글 121~440자).
세 글꼴 모두 시스템 글꼴 cbf_ko-Hang-KR과 같은 서체를 키운 것으로, L 채널이 획이고
A 채널은 획을 반지름만큼 부풀린 테두리다. 두 글꼴에 함께 있는 한글로 배율·위치·테두리
두께를 재서 같은 방식으로 새 글리프를 만든다. 원래 있던 글리프는 그대로 둔다.
"""
from __future__ import annotations

from collections import Counter
from statistics import median

from PIL import Image, ImageChops

from k3ee import bcfnt

HANGUL = range(0xAC00, 0xD7A4)


def _channel(font: bcfnt.Font, code: int, channel: int) -> Image.Image:
    image = Image.new("L", (font.tglp["cell_width"], font.tglp["cell_height"]))
    image.putdata([pixel[channel] * 17 for row in font.glyph(font.cmap[code]) for pixel in row])
    return image


def calibrate(font: bcfnt.Font, system: bcfnt.Font) -> dict:
    """함께 있는 한글의 외곽 상자로 배율, 세로 위치, 테두리 반지름, 한글 너비를 구한다."""
    pairs = []
    radii = []
    for code in font.cmap:
        if code in HANGUL and code in system.cmap:
            fill, edge, source = (_channel(font, code, 0).getbbox(), _channel(font, code, 1).getbbox(),
                                  _channel(system, code, 1).getbbox())
            if fill and edge and source:
                pairs.append((fill, source))
                radii.append(fill[0] - edge[0])
    if len(pairs) < 50:
        raise ValueError("배율을 잴 공통 한글이 부족함")
    scale = (median((a[2] - a[0]) / (b[2] - b[0]) for a, b in pairs)
             + median((a[3] - a[1]) / (b[3] - b[1]) for a, b in pairs)) / 2
    top = (median(a[1] - b[1] * scale for a, b in pairs) + median(a[3] - b[3] * scale for a, b in pairs)) / 2
    left = median(a[0] - b[0] * scale for a, b in pairs)
    widths = Counter(font.widths[font.cmap[code]] for code in font.cmap if code in HANGUL)
    return {"scale": scale, "left": round(left), "top": round(top), "radius": round(median(radii)),
            "hangul_width": widths.most_common(1)[0][0]}


def synthesize(font: bcfnt.Font, system: bcfnt.Font, code: int, cal: dict):
    """시스템 글꼴의 글리프를 키워 획(L)을 만들고 원형으로 부풀려 테두리(A)를 만든다."""
    source = _channel(system, code, 1)
    scale, radius = cal["scale"], cal["radius"]
    size = (round(source.width * scale), round(source.height * scale))
    # 4배로 키운 뒤 경계를 가파르게 해서 줄이면 획이 흐려지지 않는다.
    big = source.resize((size[0] * 4, size[1] * 4), Image.BICUBIC)
    big = big.point(lambda v: max(0, min(255, (v - 128) * 3 + 128)))
    fill = Image.new("L", (font.tglp["cell_width"], font.tglp["cell_height"]))
    fill.paste(big.resize(size, Image.LANCZOS), (cal["left"], cal["top"]))
    edge = fill.copy()
    for dx in range(-radius, radius + 1):
        for dy in range(-radius, radius + 1):
            if (dx or dy) and dx * dx + dy * dy <= radius * radius + 1:
                edge = ImageChops.lighter(edge, _shift(fill, dx, dy))
    width = fill.width
    lum, alpha = fill.tobytes(), edge.tobytes()
    image = [[((lum[y * width + x] + 8) // 17, (alpha[y * width + x] + 8) // 17) for x in range(width)]
             for y in range(fill.height)]
    if code in HANGUL:
        metrics = cal["hangul_width"]
    else:
        left, glyph, char = system.widths[system.cmap[code]]
        metrics = (round(left * scale) - radius,
                   min(font.tglp["cell_width"], round(glyph * scale) + 2 * radius), round(char * scale))
    return image, metrics


def _shift(image: Image.Image, dx: int, dy: int) -> Image.Image:
    moved = Image.new("L", image.size)
    moved.paste(image, (dx, dy))
    return moved


def extend(data: bytes, system: bcfnt.Font, wanted: set[int]) -> tuple[bytes, dict]:
    """wanted 가운데 글꼴에 없는 글자를 덧붙인 CFNT와 처리 내역을 돌려준다."""
    font = bcfnt.parse(data)
    missing = sorted(code for code in wanted if code not in font.cmap)
    unavailable = [code for code in missing if code not in system.cmap]
    glyphs = [(code, font.glyph(index), font.widths[index])
              for code, index in sorted(font.cmap.items(), key=lambda item: item[1])]
    cal = calibrate(font, system)
    for code in missing:
        if code in system.cmap:
            glyphs.append((code, *synthesize(font, system, code, cal)))
    report = {"original": len(font.cmap), "added": len(glyphs) - len(font.cmap),
              "unavailable": "".join(map(chr, unavailable)),
              "scale": round(cal["scale"], 3), "radius": cal["radius"]}
    return bcfnt.build(font, glyphs), report
