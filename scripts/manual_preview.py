r"""전자 설명서(Manual.bcma)의 쪽을 PC에서 그림으로 그려 본다(글 배치 확인용).

    .venv\Scripts\python.exe scripts\manual_preview.py <Manual.bcma> <출력 폴더> [--size large|small] [--pages 1 3 …]

본체의 설명서 보기와 똑같지는 않다: 글자는 한국 공유 글꼴(bcfnt)의 글리프를 글꼴 크기·자간대로 놓고, 그림은 묶음 안의 bclim을,
틀(wnd1)은 테두리만 그린다. 줄이 겹치거나 넘치는지, 글머리표와 글이 맞는지를 보는 데 쓴다.
긴 쪽은 화면 여러 장 높이라서 세로로 잘라 옆으로 늘어놓는다.
"""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee import bcfnt  # noqa: E402
from k3ee.bcma import Layout, read_bcma  # noqa: E402
from k3ee.ctrtex import bclim_info, decode  # noqa: E402
from k3ee.lz import decompress  # noqa: E402
from k3ee.manual import page_numbers  # noqa: E402
from k3ee.paths import EXTRACTED  # noqa: E402

SCALE = 2
BITS = {"RGBA8": 32, "RGB8": 24, "RGBA5551": 16, "RGB565": 16, "RGBA4": 16, "LA8": 16, "LA4": 8, "A8": 8, "L8": 8,
        "ETC1": 4, "ETC1A4": 8, "A4": 4, "L4": 4}


def bclim_image(blob: bytes) -> Image.Image:
    """설명서의 bclim: 2의 거듭제곱 크기로 저장된 텍스처의 왼쪽 위에 그림이 있다."""
    width, height, fmt, size = bclim_info(blob)
    padded_w = padded_h = 8
    while padded_w < width:
        padded_w *= 2
    while padded_h < height:
        padded_h *= 2
    if padded_w * padded_h * BITS[fmt] // 8 != size:
        raise ValueError(f"bclim 크기가 예상과 다르다: {width}x{height} {fmt} {size}")
    return decode(blob[:size], padded_w, padded_h, fmt).transpose(Image.FLIP_TOP_BOTTOM).crop((0, 0, width, height))


class Glyphs:
    def __init__(self, font):
        self.font = font
        self.cache: dict[int, Image.Image] = {}

    def image(self, index: int) -> Image.Image:
        if index not in self.cache:
            rows = self.font.glyph(index)
            img = Image.new("L", (len(rows[0]), len(rows)))
            img.putdata([alpha * 17 for row in rows for _, alpha in row])
            self.cache[index] = img
        return self.cache[index]


def material_texture(layout: Layout, material: int) -> str | None:
    names = layout.names("txl1")
    for magic, raw in layout.sections:
        if magic == "mat1":
            offset = struct.unpack_from("<I", raw, 12 + 4 * material)[0]
            flags = struct.unpack_from("<I", raw, offset + 0x30)[0]
            if flags & 3:
                index = struct.unpack_from("<H", raw, offset + 0x34)[0]
                return names[index] if index < len(names) else None
    return None


def render(files: dict[str, bytes], textures: dict[str, bytes], number: int, size: str, glyphs: Glyphs) -> Image.Image:
    prefix = f"blyt/Page_{number:03d}_{size}_"
    info = Layout(files[prefix + "info.bclyt"])
    height = int(info.size[1]) + 24
    canvas = Image.new("RGB", (320 * SCALE, height * SCALE), "white")
    draw = ImageDraw.Draw(canvas)
    font = glyphs.font
    names = sorted(name for name in files if name.startswith(prefix) and name[len(prefix):-6].isdigit())
    for name in names:
        layout = Layout(files[name])
        for pane in layout.panes:
            x, y = pane.x * SCALE, pane.y * SCALE
            if pane.kind == "wnd1":
                draw.rectangle([x, y, x + pane.width * SCALE, y + pane.height * SCALE], outline=(200, 170, 120))
            elif pane.kind == "pic1":
                material = struct.unpack_from("<H", layout.sections[pane.index][1], 0x5C)[0]
                texture = material_texture(layout, material)
                box = (int(pane.width * SCALE), int(pane.height * SCALE))
                try:
                    picture = bclim_image(textures[f"timg/{texture}"]).resize(box)
                    canvas.paste(picture, (int(x), int(y)), picture)
                except (KeyError, ValueError, TypeError):
                    draw.rectangle([x, y, x + box[0], y + box[1]], outline=(160, 160, 160), fill=(235, 235, 235))
            elif pane.kind == "txt1":
                scale = pane.font_size / font.finf["width"] * SCALE
                color = tuple(pane.color[:3])
                if min(color) > 230:            # 흰 글자는 색 띠(wnd1) 위에 놓인다. 미리보기는 띠를 칠하지 않으므로 진하게 그린다
                    color = (40, 90, 160)
                cursor_y = y
                for line in pane.text.split("\n"):
                    cursor = x
                    for ch in line:
                        index = font.cmap.get(ord(ch))
                        if index is None:
                            draw.rectangle([cursor, cursor_y, cursor + 8 * SCALE, cursor_y + 10 * SCALE], outline=(255, 0, 0))
                            cursor += 10 * SCALE
                            continue
                        left, glyph_width, advance = font.widths[index]
                        glyph = glyphs.image(index)
                        scaled = glyph.resize((max(1, round(glyph.width * scale)), max(1, round(glyph.height * scale))))
                        canvas.paste(Image.new("RGB", scaled.size, color), (round(cursor + left * scale), round(cursor_y)), scaled)
                        cursor += advance * scale + pane.char_space * SCALE
                    cursor_y += pane.line_height * SCALE
    return canvas


def columns(image: Image.Image, limit: int = 1400) -> Image.Image:
    """긴 그림을 세로로 잘라 옆으로 늘어놓는다."""
    if image.height <= limit:
        return image
    count = -(-image.height // limit)
    sheet = Image.new("RGB", (count * (image.width + 12), limit), (90, 90, 90))
    for i in range(count):
        sheet.paste(image.crop((0, i * limit, image.width, min(image.height, (i + 1) * limit))), (i * (image.width + 12), 0))
    return sheet


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("bcma", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--size", default="large", choices=("large", "small"))
    parser.add_argument("--pages", type=int, nargs="*")
    args = parser.parse_args()
    font_file = EXTRACTED / "common/0004009B00014202_v1024/romfs/cbf_ko-Hang-KR.bcfnt.lz"
    glyphs = Glyphs(bcfnt.parse(decompress(font_file.read_bytes())))
    arcs = read_bcma(args.bcma.read_bytes())
    files = next(v for k, v in arcs.items() if k.endswith(f"_{args.size}.arc"))
    textures = next(v for k, v in arcs.items() if k.endswith("_texture.arc"))
    args.out.mkdir(parents=True, exist_ok=True)
    for number in args.pages or page_numbers(files):
        image = columns(render(files, textures, number, args.size, glyphs))
        target = args.out / f"page{number:03d}_{args.size}.png"
        image.save(target)
        print(target, image.size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
