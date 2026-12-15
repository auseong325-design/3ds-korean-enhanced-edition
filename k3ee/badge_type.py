"""배지 뽑기 센터의 효과 글자. 획·테두리·그림자를 모두 그린 뒤 표시 영역에 맞춘다."""
from __future__ import annotations

import math
import os
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageFont

from .paths import ROOT

JUA = Path(os.environ.get("K3EE_JUA_FONT", ROOT / "workspace/fonts/Jua-Regular.ttf"))

BLOCK = ROOT / "workspace/fonts/BlackHanSans-Regular.ttf"
PRIZE = ROOT / "workspace/fonts/DoHyeon-Regular.ttf"

# 위쪽 반사광, 빛 바로 아래, 중간, 아래, 사선, 바탕
STRIPES = {
    "start": ("#ffcd87", "#ff8012", "#ff4800", "#fd2900", "#92dc5f", "#56bd35"),
    "start_bottom": ("#ff9892", "#ff3306", "#ff1600", "#e30a02", "#92dc5f", "#56bd35"),
    "training": ("#91faff", "#13d7f0", "#00c7ec", "#00aefd", "#fff98b", "#f4df1c"),
    "training_bottom": ("#71dfff", "#079dff", "#0569ff", "#0f44dc", "#fff98b", "#f4df1c"),
    "result": ("#ff985a", "#fe5e00", "#ff2c00", "#e91a00", "#fff493", "#ffda23"),
}

# 윗빛, 빛의 경계 위·아래, 아랫빛, 안쪽 테, 바깥 테, 아래쪽 단차
COLORS = {
    "notice": ("#f34c49",)*2 + ("#e33937", "#c92c2c", "#ffffff", "#ffffff", "#ffffff"),
    "sign": ("#fff9e8",)*4 + ("#ac4300", "#ac4300", "#923a00"),
    "orange": ("#ffb238", "#ff7b00", "#fa5900", "#e83200", "#ffffff", "#ffffff", "#a54617"),
    "ocean": ("#5ae0ff", "#24baff", "#1199f6", "#115ae1", "#ffffff", "#ffffff", "#1545af"),
    "wait": ("#ffffff",)*4 + ("#1087ac", "#ffffff", "#237aa4"),
    "post": ("#ffffff",)*4 + ("#08741c", "#08741c", "#074b10"),
    "sticker": ("#fffeca", "#fffa83", "#ffea44", "#ffcf19", "#103877", "#103877", "#072f70"),
    "new": ("#fff87a",)*2 + ("#fff013", "#ffe508", "#00601b", "#00601b", "#004f15"),
    "last": ("#ffff83",)*2 + ("#ffef01", "#ffda18", "#990b00", "#990b00", "#bb1403"),
    "two": ("#ff4825",)*2 + ("#ec2510", "#ce1b09", "#fff8a5", "#fff8a5", "#ffa81e"),
    "white": ("#ffffff",)*4 + ("#303041", "#303041", "#212235"),
    "silver": ("#ffffff", "#f7faff", "#c2c9d3", "#909bae", "#131320", "#131320", "#11111a"),
    "ink": ("#161625",)*4 + ("#ffffff", "#ffffff", "#ffffff"),
}


def _glyphs(text, font, tracking, space, arch):
    """활 모양의 접선에 활자를 하나씩 얹는다. 글자 안의 평행선은 휘지 않는다."""
    x, glyphs = 0, []
    missing = bytes(font.getmask(chr(0xffff)))
    for ch in text:
        if ch == " ":
            x += space
            continue
        ink = font.getmask(ch)
        if not ink.getbbox() or bytes(ink) == missing:
            raise ValueError(f"{Path(font.path).name}에 글자가 없습니다 {ch!r} ({text})")
        l, _, r, _ = ink.getbbox()
        glyphs.append((ch, x+(r-l)/2, l+font.getbbox(ch)[0]+(r-l)/2))
        x += r-l+tracking
    width = x - tracking
    rise = round(arch * 160)
    canvas = (width + 120, 248 + rise)

    def mask(radius):
        layer = Image.new("L", canvas)
        for ch, cx, bearing in glyphs:
            t = 2*cx/width - 1
            angle = -math.degrees(math.atan(4*rise*t/width))
            letter = Image.new("L", (240, 240))
            ImageDraw.Draw(letter).text((120-bearing, 175), ch, font=font,
                                        fill=255, stroke_width=radius, anchor="ls")
            if angle:
                letter = letter.rotate(angle, Image.Resampling.BICUBIC)
            xy = (round(60+cx)-120, round(4+rise*t*t))
            box = (*xy, xy[0]+240, xy[1]+240)
            layer.paste(ImageChops.lighter(layer.crop(box), letter), xy)
        return layer
    return mask


def _gradient(size, y0, y1, stops):
    line = Image.new("RGBA", (1, size[1]))
    colors = [(at, ImageColor.getrgb(c)) for at, c in stops]
    for y in range(size[1]):
        t = max(0, min(1, (y-y0)/(y1-y0)))
        for (start, a), (end, b) in zip(colors, colors[1:]):
            if t <= end:
                fraction = (t-start)/(end-start)
                line.putpixel((0, y), tuple(round(i+(j-i)*fraction) for i, j in zip(a, b)) + (255,))
                break
    return line.resize(size, Image.Resampling.NEAREST)


def _offset(mask, dx, dy):
    moved = Image.new("L", mask.size)
    moved.paste(mask, (dx, dy))
    return moved


def _relief(surface, face, depth, light, shade):
    """안쪽의 빗면만 밝힌다. 가로획과 세로획의 반사 폭을 다르게 둔다."""
    for dx, dy, color in [(-depth//2, -depth, shade), (depth//2, depth, light)]:
        edge = ImageChops.subtract(face, _offset(face, dx, dy))
        surface.paste(color, (0, 0, *face.size), edge)


def _free_mask(radius):
    """지갑 전용 굵은 각자. 축소한 뒤에도 ㅁ 속과 ㄹ의 세 가로획 사이가 열린다."""
    layer = Image.new("L", (412, 232))
    pen = ImageDraw.Draw(layer)

    def bar(x, y, right, bottom):
        pen.rounded_rectangle((56+x-radius, 50+y-radius, 56+right+radius, 50+bottom+radius),
                              radius=radius+2, fill=255)

    # 무
    bar(8, 0, 132, 64)
    if radius < 12:
        pen.rectangle((56+32+radius, 50+20+radius, 56+108-radius, 50+44-radius), fill=0)
    bar(0, 78, 140, 100)
    bar(57, 94, 83, 130)
    # 료
    bar(168, 0, 289, 18)
    bar(265, 13, 289, 48)
    bar(168, 30, 289, 48)
    bar(168, 42, 191, 76)
    bar(168, 60, 290, 78)
    bar(185, 75, 208, 111)
    bar(249, 75, 272, 111)
    bar(158, 108, 298, 130)
    return layer


def _gold(mask, wallet):
    face = mask(0)
    _, top, _, bottom = face.getbbox()
    im = Image.new("RGBA", face.size)
    box = (0, 0, *face.size)
    if wallet:
        # Free는 갈색 바깥 단차, 얇은 노란 띠, 아래가 주황색인 깊은 테를 쓴다.
        im.paste("#b05004", box, mask(28))
        im.paste("#ffed69", box, mask(24))
        rim = ((0, "#5a1c00"), (.46, "#873000"), (1, "#ff7000"))
        body = ((0, "#ef7c00"), (.42, "#f7a521"), (1, "#ffe364"))
        ring, lip, depth = 18, 2, 5
    else:
        im.paste("#fff2a5", box, _offset(mask(22), 3, 4))
        im.paste("#ffea58", box, mask(21))
        rim = ((0, "#893e01"), (.55, "#bc6800"), (1, "#f29400"))
        body = ((0, "#e37500"), (.38, "#f2a431"), (1, "#ffdf64"))
        ring, lip, depth = 12, 1, 4
    im.paste(_gradient(face.size, top, bottom, rim), box, mask(ring))
    im.paste("#fff8bd", box, mask(lip))
    metal = _gradient(face.size, top, bottom, body)
    _relief(metal, face, depth, "#fffaa4", "#ffec84")
    # 가장자리의 가는 반사광과 주황색 음영을 따로 찍는다.
    metal.paste("#fffde2", box, ImageChops.subtract(face, _offset(face, 1, 2)))
    im.paste(metal, box, face)
    return im


def _today(mask):
    # 파란 보너스 글자와 달리 흰 외곽선이 없다. 짙은 남색을 아래로 밀어 입체감을 준다.
    face = mask(1)
    _, top, _, bottom = face.getbbox()
    box = (0, 0, *face.size)
    im = Image.new("RGBA", face.size)
    im.paste("#0c004e", box, _offset(mask(17), -2, 12))
    im.paste("#100877", box, mask(16))
    ink = _gradient(face.size, top, bottom,
                    ((0, "#ffffb4"), (.22, "#fff952"), (.62, "#fff200"), (1, "#efb900")))
    _relief(ink, face, 4, "#ffff91", "#f5be00")
    im.paste(ink, box, face)
    return im


def fit_ink(image, bounds, *, display_x=1.0):
    """표시 좌표에서 등비로 맞춘다. display_x는 게임에서 적용하는 가로/세로 확대율의 비다."""
    w, h = bounds
    scale = min(w * display_x / image.width, h / image.height)
    target = (max(1, round(image.width * scale / display_x)), max(1, round(image.height * scale)))
    return image.resize(target, Image.Resampling.LANCZOS)


def lettering(text, size, palette, *, arch=0, tilt=0, display_x=1.0):
    """입체 효과와 기울기를 완성한 뒤 화면 좌표에서 등비로 맞춘다."""
    if palette == "wallet":
        if text != "무료":
            raise ValueError("지갑 각자는 무료에만 쓸 수 있습니다")
        im = _gold(_free_mask, True)
    else:
        fontfile = BLOCK if palette in STRIPES or palette in ("blue", "red", "giveaway") else JUA
        f = ImageFont.truetype(str(PRIZE if palette == "prize" else fontfile), 144)
        tracking, space = {"prize": (23, 31), "today": (20, 0), "giveaway": (22, 32)}.get(palette, (12, 26))
        mask = _glyphs(text, f, tracking, space, arch)
        im = _paint(mask, palette)
    im = im.crop(im.getbbox())
    if tilt:
        im = im.rotate(tilt, Image.Resampling.BICUBIC, expand=True)
    return fit_ink(im.crop(im.getbbox()), size, display_x=display_x)


def _striped_layers(mask, palette):
    face = mask(0)
    _, y0, _, y1 = face.getbbox()
    top, high, low, bottom, _, _ = STRIPES[palette]
    ink = _gradient(face.size, y0, y1, ((0, top), (.14, high), (.70, low), (1, bottom)))
    _relief(ink, face, 4, "#fffcf1", bottom)
    ink.putalpha(face)
    return mask(30), mask(16), ink


def _striped(layers, palette):
    """두 줄을 한 판에서 그려 줄 사이에 사선이나 그림자가 끼지 않게 한다."""
    outer, white, ink = layers
    _, _, _, _, stripe, ground = STRIPES[palette]
    cloth = Image.new("RGBA", outer.size, ground)
    pen = ImageDraw.Draw(cloth)
    for x in range(-outer.height, outer.width, 17):
        pen.line((x, 0, x+outer.height//2, outer.height), fill=stripe, width=5)
    cloth.putalpha(outer)
    box = (0, 0, *outer.size)
    cloth.paste("#e4e1d7", box, _offset(white, 0, 4))
    cloth.paste("#ffffff", box, white)
    cloth.alpha_composite(ink)
    return cloth


def striped_headline(size, rows, display_x):
    canvas = (round(size[0]*display_x*3), size[1]*3)
    outer = Image.new("L", canvas)
    white = Image.new("L", canvas)
    ink = Image.new("RGBA", canvas)
    f = ImageFont.truetype(str(BLOCK), 144)
    for row, (text, w, h, y, palette, arch) in enumerate(rows):
        layers = _striped_layers(_glyphs(text, f, 12, 26, arch), palette)
        box = layers[0].getbbox()
        for layer, dest in zip(layers, (outer, white, ink)):
            piece = fit_ink(layer.crop(box), (round(w*display_x*3), h*3))
            x0 = (canvas[0]-piece.width)//2
            # 일본판은 폭 제한에 먼저 닿는다. 위·아래 줄의 안쪽 가장자리를 고정한다.
            y0 = round(3*(y+h/2))-piece.height if row == 0 else round(3*(y-h/2))
            if dest is ink:
                ink.alpha_composite(piece, (x0, y0))
            else:
                rect = (x0, y0, x0+piece.width, y0+piece.height)
                dest.paste(ImageChops.lighter(dest.crop(rect), piece), rect)
    combined = _striped((outer, white, ink), rows[0][4])
    return combined.resize(size, Image.Resampling.LANCZOS)


def _bonus(mask, palette):
    face = mask(0)
    _, y0, _, y1 = face.getbbox()
    box = (0, 0, *face.size)
    im = Image.new("RGBA", face.size)
    im.paste("#fffff6", box, mask(13))
    im.paste("#ff1406" if palette == "red" else "#0b21eb", box, mask(7))
    ink = _gradient(face.size, y0, y1,
                    ((0, "#fffedc"), (.23, "#fffca4"), (.5, "#fab800"), (1, "#ffea16")))
    _relief(ink, face, 7, "#ffff95", "#ffed20")
    im.paste(ink, box, face)
    return im


def _paint(mask, palette):
    if palette == "giveaway":
        # 작은 크기에서 ㅍ·ㄹ의 획이 붙지 않도록 안쪽을 열고 단차와 투영을 따로 그린다.
        face = mask(0).filter(ImageFilter.MinFilter(3))
        _, top, _, bottom = face.getbbox()
        im = Image.new("RGBA", face.size)
        box = (0, 0, *face.size)
        edge = mask(10)
        shadow = _offset(edge, 2, 30).filter(ImageFilter.GaussianBlur(6))
        im.paste((40, 0, 28, 192), box, shadow)
        for dy in range(23, 0, -2):
            im.paste("#070009", box, _offset(edge, -2, dy))
        im.paste("#3a1832", box, edge)
        im.paste("#0c0406", box, mask(6))
        ink = _gradient(face.size, top, bottom, ((0, "#ffff86"), (.45, "#fffd4b"), (1, "#fffb4f")))
        _relief(ink, face, 5, "#ffffae", "#d1b925")
        im.paste(ink, box, face)
        return im
    if palette == "prize":
        return _gold(mask, False)
    if palette == "today":
        return _today(mask)
    if palette in STRIPES:
        return _striped(_striped_layers(mask, palette), palette)
    if palette in ("blue", "red"):
        return _bonus(mask, palette)
    top, high, low, bottom, inner, outer, shadow = COLORS[palette]
    face = mask(0)
    _, y0, _, y1 = face.getbbox()
    im = Image.new("RGBA", face.size)
    box = (0, 0, *face.size)
    rim = 13 if inner == outer else 19
    im.paste(shadow, box, _offset(mask(rim), 0, 7))
    im.paste(outer, box, mask(rim))
    if inner != outer:
        im.paste(inner, box, mask(12))
    surface = _gradient(face.size, y0, y1, ((0, top), (.44, high), (.56, low), (1, bottom)))
    im.paste(surface, box, face)
    return im


def place(img, label, center):
    x, y = (round(c - n / 2) for c, n in zip(center, label.size))
    if x < 0 or y < 0 or x + label.width > img.width or y + label.height > img.height:
        raise ValueError(f"글자 영역 초과 {img.size} {label.size} {center}")
    img.alpha_composite(label, (x, y))


def wallet(plate):
    """같은 지갑의 깨끗한 판 위에 말풍선·금박·별을 새로 찍는다. 표시 창은 y=51..204."""
    result = plate.copy()
    bubble = Image.new("RGBA", (456, 192))
    pen = ImageDraw.Draw(bubble)
    for dy, color in ((18, "#130e10"), (6, "#c5bbb3"), (0, "#f4eee7")):
        pen.polygon([(72, 100+dy), (114, 172+dy), (122, 110+dy)], fill=color)
        for x, y, r in [(67, 78, 66), (144, 75, 73), (227, 76, 72),
                        (309, 75, 72), (387, 77, 68)]:
            pen.ellipse((x-r, y-r+dy, x+r, y+r+dy), fill=color)
    place(bubble, lettering("오늘만!", (382, 111), "today"), (228, 76))
    bubble = bubble.rotate(13, Image.Resampling.BICUBIC, expand=True)
    place(result, fit_ink(bubble, (126, 73)), (71, 85))
    place(result, lettering("무료", (127, 74), "wallet", tilt=8), (133, 141))
    for cx, cy, r in [(58, 127, 8), (199, 150, 10), (206, 138, 5), (69, 169, 5)]:
        star = Image.new("RGBA", (8*r, 8*r))
        for a, color in ((4*r, "#ffa413"), (3*r, "white")):
            b = a / 4
            ImageDraw.Draw(star).polygon([(4*r+dx, 4*r+dy) for dx, dy in (
                (0,-a), (b,-b), (.6*a,0), (b,b), (0,a), (-b,b), (-.6*a,0), (-b,-b))], fill=color)
        place(result, star.resize((2*r, 2*r), Image.Resampling.LANCZOS), (cx, cy))
    return result
