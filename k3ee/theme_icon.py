"""한국판 HOME 메뉴가 테마 화면에서 찾는 아이콘과 이름."""
from struct import pack_into

from PIL import Image, ImageDraw

from . import ctrtex, lz
from .title_name import SMDH_SIZE, encode_field

THEME_ICON = "themeIcon/theme_JP_LZ.bin"


def _icon(size: int) -> bytes:
    image = Image.new("RGB", (48, 48), "#edf5f4")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((7, 9, 40, 38), radius=5, fill="#22435a")
    draw.rounded_rectangle((10, 12, 37, 34), radius=3, fill="#f8f6e9")
    for x, color in [(14, "#48ad9a"), (22, "#eea862"), (30, "#627eba")]:
        draw.rounded_rectangle((x, 17, x + 4, 29), radius=2, fill=color)
    image = image.resize((size, size), Image.Resampling.LANCZOS)
    return ctrtex.encode(image.transpose(Image.Transpose.FLIP_TOP_BOTTOM), "RGB565")


def romfs_files(_romfs) -> dict[str, bytes]:
    data = bytearray(SMDH_SIZE)
    data[:4] = b"SMDH"
    for slot in range(16):
        start = 8 + slot * 0x200
        short = "테마" if slot == 7 else "Themes"
        long = "HOME 메뉴 테마" if slot == 7 else "HOME Menu Themes"
        for offset, size, text in ((0, 0x80, short), (0x80, 0x100, long), (0x180, 0x80, "k3ee")):
            field = encode_field(text, size)
            data[start + offset:start + offset + len(field)] = field
    # 이 경로에서 HOME이 쓰는 지역 비트와 표시 설정, 기존 테마 숍 EULA 버전.
    data[0x2008] = 0x80
    pack_into("<I", data, 0x2018, 1)
    pack_into("<I", data, 0x2028, 0x184)
    pack_into("<H", data, 0x202C, 0x100)
    data[0x2040:0x24C0] = _icon(24)
    data[0x24C0:] = _icon(48)
    return {THEME_ICON: lz.compress(bytes(data))}
