"""배지 뽑기 센터(미국판)의 글자가 든 그림을 한국어로 다시 그린다.

레이아웃 텍스처(region_USA/layout/*.szs 안의 BFLIM)는 원본과 같은 크기의 판에 한글을 새로 그려 넣는다.
대화 그림과 레이아웃 텍스처는 순정 형식과 데이터 크기를 유지한다.
글꼴은 Noto Sans KR(OFL, 가변 글꼴의 굵기 900)을 쓴다. 그림은 빌드할 때 만들고 저장소에는 두지 않는다.
"""
from __future__ import annotations

import math
import os
from statistics import median
from collections.abc import Callable
import struct
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from k3ee import flim, sarc

SCALE = 4     # 크게 그린 뒤 줄여 가장자리를 부드럽게 한다
FONT_CANDIDATES = [os.environ.get("K3EE_KR_FONT", ""), r"C:\Windows\Fonts\NotoSansKR-VF.ttf",
                   "/usr/share/fonts/truetype/noto/NotoSansKR-VF.ttf"]


def font(size: int, weight: int = 900) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if path and Path(path).exists():
            f = ImageFont.truetype(path, size)
            try:
                f.set_variation_by_axes([weight])
            except OSError:
                pass
            return f
    raise FileNotFoundError("Noto Sans KR 가변 글꼴이 없다(K3EE_KR_FONT로 경로를 줄 수 있다)")


def _mask(size, lines, px, *, spacing=0.0, shear=0.0, offset=(0, 0), align="center", weight=900, squeeze=1.0):
    """글자 모양(L). size는 최종 크기, 그리기는 SCALE배."""
    w, h = size[0] * SCALE, size[1] * SCALE
    f = font(int(px * SCALE), weight)
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)
    boxes = [d.textbbox((0, 0), t, font=f) for t in lines]
    line_h = max(b[3] - b[1] for b in boxes) * (1 + spacing)
    total = line_h * len(lines) - max(b[3] - b[1] for b in boxes) * spacing
    y = (h - total) / 2 + offset[1] * SCALE
    for t, b in zip(lines, boxes):
        tw = b[2] - b[0]
        x = {"center": (w - tw) / 2, "left": 0, "right": w - tw}[align] + offset[0] * SCALE
        d.text((x - b[0], y - b[1]), t, font=f, fill=255)
        y += line_h
    if squeeze != 1.0:
        sq = img.resize((int(w * squeeze), h), Image.LANCZOS)
        img = Image.new("L", (w, h), 0)
        img.paste(sq, ((w - sq.width) // 2 + int(offset[0] * SCALE * (1 - squeeze)), 0))
    if shear:
        img = img.transform((w, h), Image.AFFINE, (1, shear, -shear * h / 2, 0, 1, 0), Image.BICUBIC)
    return img


def _grow(mask: Image.Image, radius: float) -> Image.Image:
    r = int(round(radius * SCALE))
    if r <= 0:
        return mask
    # 둥근 확장: 흐린 뒤 문턱값
    blurred = mask.filter(ImageFilter.GaussianBlur(r * 0.6))
    return blurred.point(lambda v: 255 if v > 24 else 0).filter(ImageFilter.GaussianBlur(SCALE * 0.4))


def _gradient(size, top, bottom, y0=0.0, y1=1.0):
    w, h = size
    col = Image.new("RGB", (1, h))
    for y in range(h):
        t = min(1.0, max(0.0, (y / h - y0) / max(1e-6, y1 - y0)))
        col.putpixel((0, y), tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    return col.resize((w, h))


def styled(size, lines, px, *, fill, outlines=(), glow=None, shine=None, **text):
    """글자 그림(RGBA). fill = 색 또는 (위 색, 아래 색). outlines = 안쪽부터 (두께, 색)."""
    mask = _mask(size, lines, px, **text)
    big = (size[0] * SCALE, size[1] * SCALE)
    out = Image.new("RGBA", big, (0, 0, 0, 0))
    box = mask.getbbox() or (0, 0, big[0], big[1])
    if glow:
        radius, color, alpha = glow
        total = sum(o[0] for o in outlines)
        g = _grow(mask, total).filter(ImageFilter.GaussianBlur(radius * SCALE))
        g = g.point(lambda v: min(255, int(v * 1.6 * alpha)))
        out = Image.composite(Image.new("RGBA", big, color + (255,)), out, g)
        out.putalpha(g)
    grown = 0.0
    layers = []
    for width, color in outlines:
        grown += width
        layers.append((_grow(mask, grown), color))
    for m, color in reversed(layers):
        out.alpha_composite(_layer(big, color, m))
    if isinstance(fill[0], tuple):
        paint = _gradient(big, fill[0], fill[1], box[1] / big[1], box[3] / big[1]).convert("RGBA")
    else:
        paint = Image.new("RGBA", big, fill + (255,))
    paint.putalpha(mask)
    out.alpha_composite(paint)
    if shine:                                   # 글자 위쪽의 밝은 띠
        color, alpha = shine
        band = Image.new("L", big, 0)
        ImageDraw.Draw(band).rectangle((0, box[1], big[0], box[1] + (box[3] - box[1]) * 0.42), fill=int(255 * alpha))
        inner = ImageChops.multiply(band, mask.filter(ImageFilter.MinFilter(SCALE * 2 + 1)))
        out.alpha_composite(_layer(big, color, inner.filter(ImageFilter.GaussianBlur(SCALE * 0.6))))
    return out.resize(size, Image.LANCZOS)


def _layer(size, color, mask):
    layer = Image.new("RGBA", size, color + (255,))
    layer.putalpha(mask)
    return layer


WHITE, BLACK = (255, 255, 255), (0, 0, 0)
YELLOW = (250, 228, 40)

# 레이아웃 텍스처: (묶음, 텍스처) → 그리는 법. size는 원본의 실제 크기와 같아야 한다.
LAYOUT = {
    ("MgCrBonusResultTitle", "MgCrBonusTextResult"): dict(
        lines=["결과"], px=78, fill=((255, 140, 0), (238, 40, 0)), outlines=[(3, WHITE), (5, YELLOW)],
        shine=((255, 200, 120), 0.35)),
    ("MgCrBonusStart", "MgCrBonusTextStart"): dict(training=True),
    ("MgCrEftGetLotWin", "MgCrGetLotHit"): dict(
        lines=["슈퍼", "보너스"], px=42, spacing=0.1, fill=((255, 246, 90), (246, 176, 0)),
        outlines=[(3.2, (235, 20, 10))], glow=(3, WHITE, 0.9), shine=((255, 255, 200), 0.4)),
    ("MgCrEftGetLotWin", "MgCrGetLotHitSmall"): dict(
        lines=["보너스"], px=42, fill=((255, 240, 70), (246, 180, 0)), outlines=[(2.6, (20, 60, 220)), (1.2, WHITE)],
        shine=((255, 255, 200), 0.4)),
    ("MgCrEftGetPrize", "MgCrGetPrize1"): dict(prize="1개 획득!", px=40),
    ("MgCrEftGetPrize", "MgCrGetPrize2"): dict(prize="2개 획득!", px=40),
    ("MgCrEftGetPrize", "MgCrGetPrize3"): dict(prize="3개 획득!", px=40),
    ("MgCrEftGetPrize", "MgCrGetPrize4Over"): dict(prize="잔뜩 획득!", px=46),
    ("MgCrStart", "MgCrTextStart"): dict(
        lines=["무료 플레이", "시작"], px=44, spacing=0.12, fill=((255, 150, 0), (240, 40, 0)),
        outlines=[(3, WHITE), (4.5, (60, 200, 40))], shine=((255, 210, 130), 0.3)),
    ("MgCrRsltSignD", "MgCrRsltBadgeTouch"): dict(
        lines=["배지를 터치하세요!"], px=23, fill=WHITE, outlines=[(1.6, (70, 70, 70))], glow=(1.2, (70, 70, 70), 0.8)),
    ("MgCrBtnPlay", "MgCrPlayTextLeft"): dict(lines=["남은", "횟수"], px=19, fill=BLACK, shear=0.18, spacing=0.02,
                                              keep_box=True),
    ("MgCrBtnSlotStart", "MgCrNoBaseText01"): dict(lines=["회"], px=24, fill=BLACK, shear=0.18, keep_box=True),
    ("MgCrBtnSlotStart", "MgCrNoBaseTextStart"): dict(lines=["시작"], px=24, fill=BLACK, shear=0.18, keep_box=True),
    ("MgCrBonusLot", "MgCrBonusLotUnit00"): dict(
        lines=["획득"], px=24, fill=((235, 235, 235), (120, 120, 120)), outlines=[(1.8, BLACK)], glow=(1, BLACK, 0.5)),
    ("MnTitleStartD", "MnTitleGameStart"): dict(title=("시작은", "버튼으로!"), px=19),
    # 뽑기 기계 그림·게시물 위에 붙는 ｢New｣ 꼬리표(흰 글자, 검은 테). 3D 딱지와 같은 말로 쓴다.
    ("CmnBoardIcon", "CmnCrPicFrameNew"): dict(lines=["신규"], px=14.5, fill=WHITE, outlines=[(1.7, BLACK)], keep_box=True),
    ("MgPostPictureU", "CmnCrPicFrameNew"): dict(lines=["신규"], px=14.5, fill=WHITE, outlines=[(1.7, BLACK)], keep_box=True),
    # 홀의 컬렉션 책 새 배지 수 위 꼬리표(같은 그림, 2026-12-07 점검에서 빠진 것을 찾음)
    ("MnHallNewNumber", "CmnCrPicFrameNew"): dict(lines=["신규"], px=14.5, fill=WHITE, outlines=[(1.7, BLACK)], keep_box=True),
}


def _prize(size, text, px):
    label = styled(size, [text], px, fill=((255, 245, 119), (246, 166, 0)),
                   outlines=[(1.5, (213, 110, 0)), (1.6, (255, 241, 162))],
                   glow=(4.4, (255, 222, 110), 0.75), shine=((255, 255, 225), 0.45))
    curved = Image.new("RGBA", size)
    for x in range(size[0]):
        u = 2 * x / (size[0] - 1) - 1
        curved.paste(label.crop((x, 0, x + 1, size[1])), (x, round(7 * u * u - 3 * u)))
    return curved


def _training(size):
    out = Image.new("RGBA", size)
    style = dict(fill=((47, 225, 255), (0, 96, 236)), outlines=[(2.7, WHITE), (3.5, YELLOW)],
                 shine=((219, 255, 255), 0.66))
    upper = styled((180, 66), ["연습"], 48, **style)
    lower = styled((215, 70), ["시작"], 52, squeeze=1.22, **style)
    _paste_rotated(out, upper, (size[0] // 2 - 1, 37), 2)
    _paste_rotated(out, lower, (size[0] // 2 + 2, 89), 0)
    return out


def _box_of(img: Image.Image):
    return img.getchannel("A").getbbox()


def draw_layout(key, original: Image.Image, size) -> Image.Image:
    """original = 원본의 실제 크기 그림(RGBA). 같은 크기의 한국어 그림을 돌려준다."""
    recipe = dict(LAYOUT[key])
    if "prize" in recipe:
        return _prize(size, recipe["prize"], recipe["px"])
    if "training" in recipe:
        return _training(size)
    if "title" in recipe:
        return _title(original, recipe["title"], recipe["px"])
    keep = recipe.pop("keep_box", False)
    if keep:                                    # 원본 글자가 있던 자리(가운데)에 맞춘다
        box = _box_of(original)
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        recipe["offset"] = (cx - size[0] / 2, cy - size[1] / 2)
    return styled(size, **recipe)


def _title(original: Image.Image, words, px):
    """｢Press Ⓐ to begin!｣: 가운데 빈칸(Ⓐ 버튼 그림 자리)을 그대로 두고 양쪽에 글자를 놓는다."""
    alpha = original.getchannel("A")
    w, h = original.size
    cols = [x for x in range(w) if alpha.crop((x, 0, x + 1, h)).getbbox()]
    gaps = [(cols[i], cols[i + 1]) for i in range(len(cols) - 1) if cols[i + 1] - cols[i] > 12]
    gap = max(gaps, key=lambda g: g[1] - g[0])
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    style = dict(fill=BLACK, outlines=[(1.5, WHITE)])
    left = styled((gap[0] + 4, h), [words[0]], px, align="right", offset=(-6, 0), **style)
    right = styled((w - gap[1] + 4, h), [words[1]], px, align="left", offset=(6, 0), **style)
    out.alpha_composite(left, (0, 0))
    out.alpha_composite(right, (gap[1] - 4, 0))
    return out


def check_texture_alignment(raw: bytes):
    """SARC 안의 BFLIM이 모두 자기 머리에 적힌 정렬(보통 0x80) 자리에 놓였는지 확인한다."""
    starts = sarc.file_starts(raw)
    for name, data in sarc.read(raw).items():
        if name.endswith(".bflim"):
            align = struct.unpack_from("<H", data, len(data) - flim.FOOTER + 0x20)[0]
            if align and starts[name] % align:
                raise ValueError(f"텍스처 정렬이 어긋남: {name} @ {starts[name]:#x} (정렬 {align:#x})")


def _recompress(original: bytes, raw: bytes) -> bytes:
    """원본과 같은 정렬 값으로 Yaz0 압축한다. Yaz0 머리 +8의 정렬(원본은 모두 0x80)은 푼 자료를 올릴 메모리 정렬이고,
    텍스처가 그 정렬에 기대므로 0으로 쓰면 실기에서 GPU가 멈춘다(2026-11-28 T13 5차: 로딩에서 정지, Rosalina도 안 뜸)."""
    if original[:4] != b"Yaz0":
        raise ValueError("Yaz0가 아님")
    return sarc.yaz0_compress(raw, alignment=struct.unpack_from(">I", original, 8)[0])


def localize_layout_archive(name: str, data: bytes, *, render=None) -> tuple[bytes, list[str]]:
    """region_USA/layout/<name>.szs(Yaz0 SARC)의 그림을 바꾼 새 파일과 바꾼 텍스처 이름들."""
    keys = [k for k in LAYOUT if k[0] == name]
    if not keys:
        return data, []
    render = render or draw_layout
    draws = {tex: (lambda original, key=(name, tex): render(key, original, original.size)) for _, tex in keys}
    return replace_layout_textures(data, draws), [t for _, t in keys]


def replace_layout_textures(data: bytes, draws: dict[str, Callable[[Image.Image], Image.Image]]) -> bytes:
    """레이아웃 묶음(Yaz0 SARC)의 텍스처 timg/<이름>.bflim을 draws[이름](원본의 실제 크기 그림)이 돌려준 같은 크기 그림으로 바꾼다."""
    raw = sarc.yaz0_decompress(data)
    files = sarc.read(raw)
    changes = {}
    for tex, draw in draws.items():
        member = f"timg/{tex}.bflim"
        src = files[member]
        i = flim.info(src)
        canvas = flim.decode(src).convert("RGBA")
        size = (i["width"], i["height"])
        new = draw(canvas.crop((0, 0) + size))
        if new.size != size:
            raise ValueError(f"{tex}: 그림 크기가 바뀌었습니다")
        canvas.paste(new, (0, 0))
        # 2의 거듭제곱으로 채운 바깥쪽은 원본처럼 그림의 마지막 열·행을 늘려 채운다(옛 그림의 가장자리가 남지 않게)
        if canvas.width > size[0]:
            edge = canvas.crop((size[0] - 1, 0, size[0], size[1]))
            canvas.paste(edge.resize((canvas.width - size[0], size[1])), (size[0], 0))
        if canvas.height > size[1]:
            edge = canvas.crop((0, size[1] - 1, canvas.width, size[1]))
            canvas.paste(edge.resize((canvas.width, canvas.height - size[1])), (0, size[1]))
        changes[member] = flim.encode(src, canvas)
    packed = sarc.replace(raw, changes)
    check_texture_alignment(packed)
    return _recompress(data, packed)


# ── 배경이 있는 레이아웃 텍스처: 글자 자리를 무늬 주기만큼 떨어진 곳에서 베껴 지운 뒤 새로 쓴다 ──
def _period_fill(img: Image.Image, box, period: int, below: bool = False, feather: float = 2.0):
    """box의 각 줄을 세로 주기 period인 무늬의 깨끗한 띠(상자 바로 위, below면 바로 아래)에서 베낀다. 가장자리는 부드럽게 섞는다."""
    x0, y0, x1, y1 = box
    base = y1 if below else y0 - period
    filled = img.copy()
    for y in range(y0, y1):
        src = base + (y - base) % period
        filled.paste(img.crop((x0, src, x1, src + 1)), (x0, y))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rectangle((x0 + 1, y0 + 1, x1 - 2, y1 - 2), fill=255)
    img.paste(filled, (0, 0), mask.filter(ImageFilter.GaussianBlur(feather)))


def _white_text_box(img: Image.Image, margin=4):
    """밝은(흰) 글자 덩어리의 범위. 테두리 쪽 8픽셀은 보지 않는다."""
    w, h = img.size
    px = img.convert("RGB").load()
    xs, ys = [], []
    for y in range(8, h - 8):
        for x in range(8, w - 8):
            r, g, b = px[x, y]
            if min(r, g, b) > 215:
                xs.append(x)
                ys.append(y)
    return (min(xs) - margin, min(ys) - margin, max(xs) + margin + 1, max(ys) + margin + 1)


def _paste_text(img: Image.Image, box, lines, px, **style):
    size = (box[2] - box[0] + 40, box[3] - box[1] + 40)
    text = styled(size, lines, px, **style)
    img.alpha_composite(text, (box[0] - 20, box[1] - 20))


def _post_button(original: Image.Image) -> Image.Image:
    img = original.copy()
    box = _white_text_box(img, margin=7)
    _period_fill(img, box, 10)                                        # 체크무늬 세로 주기 10
    _paste_text(img, box, ["Miiverse에 게시"], 21, fill=WHITE, outlines=[(1.6, (0, 110, 0))])
    return img


def _shutter(original: Image.Image) -> Image.Image:
    img = original.copy()
    box = (70, 172, 198, 201)
    _period_fill(img, box, 29, below=True, feather=3)                 # 별무늬 세로 주기 29
    _paste_text(img, box, ["잠시만 기다려 주세요…"], 13.5, fill=(250, 255, 240), outlines=[(1.8, (20, 150, 190))])
    return img


LAYOUT_BG = {
    ("MgPostBtnPost", "MnPostBtnPost00"): _post_button,
    ("MgPostBtnPost", "MnPostBtnPost01"): _post_button,
    ("MgCrShutter", "MgCrShutter00"): _shutter,
}
_draw_plain = draw_layout


def draw_layout(key, original, size):  # noqa: F811 — 배경이 있는 것은 따로 그린다
    if key in LAYOUT_BG:
        return LAYOUT_BG[key](original)
    return _draw_plain(key, original, size)


LAYOUT.update({k: {} for k in LAYOUT_BG})


# ── 대화 그림(region_USA/talkpic/*.sarc.szs): 머리 없는 텍스처, 크기·형식은 TalkPic.xml에 있다 ──
import re  # noqa: E402

from k3ee import ctrtex  # noqa: E402

TALK_FORMATS = {"Etc1": "ETC1", "Etc1_a4": "ETC1A4", "Rgb565": "RGB565", "Rgba4": "RGBA4"}


def _home_button_guide(img: Image.Image) -> Image.Image:
    """｢Press the [HOME] to return to the arcade.｣ → ｢[HOME] 버튼을 누르면 / 센터로 돌아옵니다.｣"""
    icon = img.crop((258, 68, 313, 122))
    # 순정 말풍선 꼬리 끝은 지붕 왼쪽의 빈 공간까지 내려온다.
    icon.paste((0, 0, 0, 0), (0, 0, 12, 9))
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    orange = dict(fill=((255, 150, 0), (240, 60, 0)), outlines=[(2, WHITE)], glow=(1.2, (230, 150, 90), 0.5))
    out.alpha_composite(icon, (110, 74))
    out.alpha_composite(styled((200, 60), ["버튼을 누르면"], 27, align="left", **orange), (168, 76))
    out.alpha_composite(styled((260, 50), ["센터로 돌아옵니다."], 24, **orange), (102, 128))
    # 말풍선 이름표
    d = ImageDraw.Draw(out)
    d.rounded_rectangle((96, 46, 180, 66), radius=9, fill=(255, 255, 255, 255))
    d.polygon([(132, 64), (144, 64), (138, 74)], fill=(255, 255, 255, 255))
    out.alpha_composite(styled((84, 20), ["HOME 버튼"], 13, fill=(240, 110, 0), weight=700), (96, 46))
    return out


# 키 → 그리는 함수
TALKPIC = {
    "TpOb_Intro01_Home00_320x240": _home_button_guide,
}


def _decode_talkpic(xml: str, files: dict, key: str) -> Image.Image:
    m = re.search(rf"<TalkPic Key='{key}' Arc='[^']+' Width='(\d+)' Height='(\d+)' Format='([^']+)'[^>]*Path='([^']+)'", xml)
    img = ctrtex.decode(files[m.group(4)], int(m.group(1)), int(m.group(2)), TALK_FORMATS[m.group(3)])
    return img.transpose(Image.FLIP_TOP_BOTTOM).convert("RGBA")


def _talk_archive(region_dir: Path, arc: str) -> dict:
    path = region_dir / "talkpic" / f"{arc}.sarc.szs"
    return sarc.read(sarc.yaz0_decompress(path.read_bytes()))


def _donor(region_dir: Path, xml: str, arc: str, files: dict, key: str) -> Image.Image:
    """바탕으로 빌려 쓸 순정 대화 그림."""
    donor_arc = re.search(rf"<TalkPic Key='{key}' Arc='([^']+)'", xml).group(1)
    if donor_arc != arc:
        if key in TALKPIC:
            raise ValueError(f"바탕 그림 {key}도 고치는 그림이라 순서에 따라 결과가 달라진다")
        files = _talk_archive(region_dir, donor_arc)
    return _decode_talkpic(xml, files, key)


def localize_talkpics(region_dir: Path, daily_sticker: Image.Image | None = None) -> list[str]:
    """대화 그림의 픽셀만 교체한다. 두 XML과 GPU에 넘기는 데이터 크기는 유지한다."""
    xml = (region_dir / "xml/talkpic/TalkPic.xml").read_text("utf8")
    common = region_dir.parent / "region_common"
    done = []
    by_arc: dict[str, list[str]] = {}
    for key in TALKPIC:
        m = re.search(rf"<TalkPic Key='{key}' Arc='([^']+)' Width='(\d+)' Height='(\d+)' Format='([^']+)'[^>]*Path='([^']+)'", xml)
        if not m:
            raise KeyError(key)
        by_arc.setdefault(m.group(1), []).append(key)
    for arc, keys in by_arc.items():
        path = region_dir / "talkpic" / f"{arc}.sarc.szs"
        raw = sarc.yaz0_decompress(path.read_bytes())
        files = sarc.read(raw)
        changes = {}
        for key in keys:
            m = re.search(rf"<TalkPic Key='{key}' Arc='[^']+' Width='(\d+)' Height='(\d+)' Format='([^']+)'[^>]*Path='([^']+)'", xml)
            width, height, fmt, member = m.groups()
            original = files[member]
            texture_format = TALK_FORMATS[fmt]
            draw = TALKPIC[key]
            img = ctrtex.decode(original, int(width), int(height), texture_format).transpose(Image.FLIP_TOP_BOTTOM)
            ref_texels = None
            if key == DAILY_STICKER:
                ref_texels = _talk_archive(common, arc)[member]
                new = draw(img.convert("RGBA"), daily_sticker if daily_sticker is not None
                           else daily_sticker_master(region_dir))
            elif getattr(draw, "needs", None):       # 같은 묶음의 다른 그림(원본)을 바탕으로 빌려 쓰는 그림
                donors = {name: _donor(region_dir, xml, arc, files, name) for name in draw.needs}
                new = draw(img.convert("RGBA"), donors)
            else:
                new = draw(img.convert("RGBA"))
            encoded = ctrtex.encode(new.transpose(Image.FLIP_TOP_BOTTOM), texture_format,
                                    original=original, reference=ref_texels)
            if new.size != img.size or len(encoded) != len(original):
                raise ValueError(f"{key}: 대화 그림 크기가 바뀌었습니다")
            changes[member] = encoded
            done.append(key)
        packed = sarc.replace(raw, changes)
        path.write_bytes(_recompress(path.read_bytes(), packed))
    return done


# ── 타이틀 아래 화면의 가운데 맞춤(2026-11-30 실기 지적: 세 줄의 가운데가 서로 어긋나 보인다) ──
# 화면 가운데는 x 160. 실기 화면에서 잰 줄의 좌우 끝: 저작권 102–251(가운데 176.5), 시작 문구 71–239(155), HOME 안내 83–235(159).
# - 저작권 줄(region_common/MnTitleD): ｢©｣ 판 CT와 글 판 NintendoT(왼쪽 맞춤)가 일본판의 ｢2014 Nintendo｣에 맞춘 자리에 있어,
#   미국판 문자열 ｢2014-2015 Nintendo｣에서는 오른쪽으로 16.5만큼 쏠린다(미국판 원본도 같은 구조). 두 판을 함께 16 옮긴다.
# - 시작 문구(region_USA/MnTitleStartD): 영어 ｢Press Ⓐ to begin!｣은 57–263으로 가운데 160이다. Ⓐ 판은 x −16에 고정이고
#   한국어는 왼쪽 낱말이 짧아 5만큼 왼쪽으로 쏠렸다. Ⓐ와 글 그림을 함께 든 부모 판 SignAllPos를 5 옮긴다
#   (애니메이션 On·LoopAnim은 이 판의 세로 위치·세로 배율만 움직인다).
PANE_SHIFTS = {
    ("region_common", "MnTitleD"): {"CT": (-16.0, 0.0), "NintendoT": (-16.0, 0.0)},
    ("region_USA", "MnTitleStartD"): {"SignAllPos": (5.0, 0.0)},
}
_PANE_KINDS = (b"pan1", b"pic1", b"txt1", b"bnd1", b"wnd1", b"prt1")
_PANE_NAME, _PANE_TRANSLATE = 0x0C, 0x2C      # 판 구획 안: 이름(0x18바이트), 위치 x·y·z(float)


def pane_positions(layout: bytes) -> dict[str, tuple[int, float, float]]:
    """BFLYT의 판 이름 → (위치 값이 놓인 파일 안 자리, x, y)."""
    if layout[:4] != b"FLYT":
        raise ValueError("BFLYT가 아님")
    out = {}
    off = struct.unpack_from("<H", layout, 6)[0]
    while off < len(layout):
        magic, size = layout[off:off + 4], struct.unpack_from("<I", layout, off + 4)[0]
        if size < 8:
            raise ValueError("BFLYT 구획 크기가 이상함")
        if magic in _PANE_KINDS:
            name = layout[off + _PANE_NAME:off + _PANE_NAME + 0x18].split(b"\0")[0].decode("ascii")
            x, y = struct.unpack_from("<2f", layout, off + _PANE_TRANSLATE)
            if name in out:
                raise ValueError(f"판 이름이 겹침: {name}")
            out[name] = (off + _PANE_TRANSLATE, x, y)
        off += size
    return out


def shift_panes(data: bytes, shifts: dict[str, tuple[float, float]]) -> bytes:
    """레이아웃 묶음(Yaz0 SARC) 안 BFLYT의 판 위치만 옮긴 새 묶음. 다른 바이트는 그대로다."""
    raw = sarc.yaz0_decompress(data)
    files = sarc.read(raw)
    layouts = [n for n in files if n.endswith(".bflyt")]
    if len(layouts) != 1:
        raise ValueError(f"BFLYT가 하나가 아님: {layouts}")
    layout = bytearray(files[layouts[0]])
    positions = pane_positions(bytes(layout))
    for name, (dx, dy) in shifts.items():
        at, x, y = positions[name]
        struct.pack_into("<2f", layout, at, x + dx, y + dy)
    packed = sarc.replace(raw, {layouts[0]: bytes(layout)})
    check_texture_alignment(packed)
    return _recompress(data, packed)


def align_title_screen(romfs: Path) -> list[str]:
    """풀어 둔 RomFS 사본에서 타이틀 아래 화면의 줄들을 가운데로 옮긴다(PANE_SHIFTS)."""
    done = []
    for (region, name), shifts in PANE_SHIFTS.items():
        path = romfs / region / "layout" / f"{name}.szs"
        path.write_bytes(shift_panes(path.read_bytes(), shifts))
        done += [f"{region}/{name}/{pane} {dx:+g},{dy:+g}" for pane, (dx, dy) in shifts.items()]
    return done


def localize_region(region_dir: Path, daily_sticker: Image.Image | None = None) -> dict:
    """풀어 둔 region_USA 폴더를 그 자리에서 한국어 그림으로 바꾼다."""
    report = {"layout": [], "talkpic": []}
    for name in sorted({k[0] for k in LAYOUT}):
        path = region_dir / "layout" / f"{name}.szs"
        data, changed = localize_layout_archive(name, path.read_bytes())
        path.write_bytes(data)
        report["layout"] += [f"{name}/{t}" for t in changed]
    report["talkpic"] = localize_talkpics(region_dir, daily_sticker)
    return report


# ── 본체 화면을 찍은 대화 그림: 한국판 화면 사진(modules/badge-arcade/pics/)으로 바꾼다 ──
PICS = Path(__file__).resolve().parents[1] / "modules" / "badge-arcade" / "pics"
SCREEN_X, SCREEN_Y = 96, 8    # 512×256 판 안에서 320×240 화면이 놓이는 자리(가운데)
DIM = (120, 108, 48)          # 원본이 화면을 어둡게 덮는 색(올리브)


def _arrow_mask(original: Image.Image, box) -> Image.Image:
    """원본의 노란 화살표(파란 테두리)만 골라낸 마스크."""
    mask = Image.new("L", original.size, 0)
    src = original.convert("RGB").load()
    out = mask.load()
    for y in range(box[1], box[3]):
        for x in range(box[0], box[2]):
            r, g, b = src[x, y]
            yellow = r > 200 and g > 170 and b < 150
            blue = b > 130 and b > r + 50
            if yellow or blue:
                out[x, y] = 255
    return mask.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(0.6))


def _screen_guide(original: Image.Image, shot_name: str, highlight, arrow_box, radius=14, sample=(4, 60),
                  inner=None, glow=13) -> Image.Image:
    """화면 사진을 원본처럼 어둡게 덮고 highlight(화면 좌표의 둥근 사각형) 버튼만 밝게 남긴 뒤 원본의 화살표를 얹는다.

    밝기는 원본에서 잰다: 바탕은 sample 점, 버튼 안은 inner 점(글자·그림이 없는 자리)의 원본/사진 비율.
    버튼 둘레의 빛 번짐(glow 픽셀)은 원본의 그 자리를 그대로 쓴다(글자가 없는 곳이다)."""
    shot = Image.open(PICS / shot_name).convert("RGB")
    base = original.convert("RGB").crop((SCREEN_X, SCREEN_Y, SCREEN_X + 320, SCREEN_Y + 240))

    def match(point):
        want, have = base.getpixel(point), shot.getpixel(point)
        return Image.merge("RGB", [band.point(lambda v, w=w, h=h: min(255, int(v * w / max(1, h))))
                                   for band, w, h in zip(shot.split(), want, have)])

    keep = Image.new("L", shot.size, 0)
    ImageDraw.Draw(keep).rounded_rectangle(highlight, radius=radius, fill=255)
    ring = keep.filter(ImageFilter.MaxFilter(2 * glow + 1)).filter(ImageFilter.GaussianBlur(2))
    screen = match(sample)
    screen.paste(base, (0, 0), ring)                                   # 원본의 빛 번짐
    screen.paste(match(inner) if inner else shot, (0, 0), keep.filter(ImageFilter.GaussianBlur(0.8)))
    out = original.convert("RGB")
    out.paste(screen, (SCREEN_X, SCREEN_Y))
    out.paste(original.convert("RGB"), (0, 0), _arrow_mask(original, arrow_box))
    return out.convert("RGBA")


def _nnid_settings(original: Image.Image) -> Image.Image:
    return _screen_guide(original, "kr_settings_main.png", (9, -20, 310, 31), (215, 36, 300, 136), inner=(296, 10))


TALKPIC["TpOb_nnid_Home01_320x240"] = _nnid_settings


# ── HOME 메뉴 화면을 찍은 대화 그림: 원본 그림(테마·배지 배치 그대로)에서 영어 글자만 지우고 한국판 HOME 문구를 쓴다 ──
UI_INK = (40, 40, 40)


def _row_fill(img: Image.Image, box, sample_x: int, protect: Image.Image | None = None):
    """box의 각 줄을 같은 줄의 sample_x 색으로 칠한다(가로로 고른 바탕용). protect(L)가 밝은 곳은 그대로 둔다."""
    px = img.load()
    keep = protect.load() if protect else None
    for y in range(box[1], box[3]):
        color = px[sample_x, y]
        for x in range(box[0], box[2]):
            if keep is None or keep[x, y] < 40:
                px[x, y] = color


def _ui_text(img: Image.Image, center, lines, px, protect: Image.Image | None = None, ink=UI_INK, spacing=0.12):
    """본체 메뉴 글자(가운데 맞춤, 굵기 보통). protect가 밝은 곳(화살표)은 덮지 않는다."""
    size = (240, 80)
    text = styled(size, lines, px, fill=ink, weight=500, spacing=spacing)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    layer.alpha_composite(text, (int(center[0] - size[0] / 2), int(center[1] - size[1] / 2)))
    if protect:
        alpha = ImageChops.multiply(layer.getchannel("A"), protect.point(lambda v: 255 - v))
        layer.putalpha(alpha)
    img.alpha_composite(layer)


def _shot(name: str) -> Image.Image:
    """한국판 화면 사진을 512×256 판의 화면 자리에 놓은 것(나머지는 투명)."""
    canvas = Image.new("RGBA", (512, 256), (0, 0, 0, 0))
    canvas.paste(Image.open(PICS / name).convert("RGBA"), (SCREEN_X, SCREEN_Y))
    return canvas


def _paste_matched(img: Image.Image, shot: Image.Image, box, sample, protect=None, boost=1.0):
    """box(판 좌표)를 한국판 사진의 같은 자리로 바꾼다. 원본이 어둡게 덮인 곳이면 sample 점의 밝기 비율만큼 같이 어둡게 한다.
    boost > 1이면 먼저 글자를 진하게 한다(한국판 사진에서 흐리게 꺼져 있던 항목용)."""
    patch = shot.crop(box).convert("RGB")
    if boost != 1.0:
        patch = patch.point(lambda v: max(0, int(255 - (255 - v) * boost)))
    want, have = img.convert("RGB").getpixel(sample), shot.convert("RGB").getpixel(sample)
    bands = [band.point(lambda v, w=w, h=h: min(255, int(v * w / max(1, h)))) for band, w, h in zip(patch.split(), want, have)]
    patch = Image.merge("RGB", bands).convert("RGBA")
    mask = Image.new("L", patch.size, 255)
    if protect:
        mask = protect.crop(box).point(lambda v: 255 - v)
    img.paste(patch, box[:2], mask)


def _palette_menu(original: Image.Image) -> Image.Image:
    """배지 장식 화면의 스패너 메뉴(MyHMTutorial03): 원본(테마·화살표·어두운 덮개)에 한국판 화면 사진의 글자 줄을 옮긴다."""
    img = original.copy()
    shot = _shot("kr_palette_menu.png")
    X, Y = SCREEN_X, SCREEN_Y
    arrow = _arrow_mask(original, (X + 130, 70, X + 205, 139)).filter(ImageFilter.MaxFilter(3))
    for (y0, y1), boost in (((12, 48), 1.0), ((74, 100), 4.0), ((123, 150), 1.0), ((162, 189), 1.0)):
        box = (X + 101, Y + y0, X + 256, Y + y1)
        _paste_matched(img, shot, box, (X + 99, Y + (y0 + y1) // 2), arrow, boost)
    return img


def _folder_guide(original: Image.Image) -> Image.Image:
    """｢배지를 폴더 위에 놓으면 장식됩니다｣ 말풍선(MyHMTutorial04): 한국판 화면 사진의 말풍선 안쪽을 옮긴다."""
    img = original.copy()
    shot = _shot("kr_folder_guide.png")
    box = (SCREEN_X + 62, SCREEN_Y + 2, SCREEN_X + 258, SCREEN_Y + 64)
    img.paste(shot.crop(box), box[:2])
    return img


def _system_transfer(original: Image.Image) -> Image.Image:
    """본체 설정 → 기타 설정의 ｢소프트웨어와 데이터 이사｣(desk_Move00)."""
    return _screen_guide(original, "kr_settings_other4.png", (37, 148, 283, 186), (225, 70, 296, 156), radius=19, sample=(160, 225), inner=(100, 152))


TALKPIC["TpOb_RetnHall_MyHMTutorial03_320x240"] = _palette_menu
TALKPIC["TpOb_RetnHall_MyHMTutorial04_320x240"] = _folder_guide
TALKPIC["TpOb_desk_Move00_320x240"] = _system_transfer


# ── 앱 화면을 찍은 대화 그림: 바탕은 그대로 두고 글자만 한국어(이 모듈의 번역과 같은 말)로 바꾼다 ──
def _text_left(img: Image.Image, pos, text, px, ink, weight=500, outline=None):
    """(x, 세로 가운데 y)에서 왼쪽 맞춤으로 쓴다. 쓴 글자의 오른쪽 끝 x를 돌려준다."""
    size = (int(px * (len(text) + 2)), int(px * 2.4))
    layer = styled(size, [text], px, fill=ink, weight=weight, align="left", outlines=outline or ())
    box = layer.getchannel("A").getbbox()
    img.alpha_composite(layer, (int(pos[0] - box[0]), int(pos[1] - size[1] / 2)))
    return pos[0] + box[2] - box[0]


def _darkest(img: Image.Image, box):
    """box 안에서 가장 어두운 색(원래 글자 색을 알아낼 때)."""
    pixels = list(img.crop(box).convert("RGB").getdata())
    return min(pixels, key=sum)


def _info_menu(dx: int, dy: int):
    """안내 창구의 선택지 말풍선. 320×240판 좌표 기준이고 256×192판은 (dx, dy)만큼 옮겨져 있다."""
    def draw(original: Image.Image) -> Image.Image:
        img = original.copy()
        white = img.getpixel((326 + dx, 37 + dy))
        right = min(339 + dx, img.width - 8)
        pill = img.getpixel((262 + dx, 51 + dy))
        ImageDraw.Draw(img).rectangle((203 + dx, 30 + dy, right, 103 + dy), fill=white)
        lines = ["자세히 알고 싶어요!", "제 배지 상자요.", "다른 설정이요.", "홀로 갈게요."]
        for i, line in enumerate(lines):
            cy = 37 + dy + i * 19
            if i == 1:
                probe = Image.new("RGBA", img.size, (0, 0, 0, 0))
                end = _text_left(probe, (214 + dx, cy), line, 12, UI_INK)
                ImageDraw.Draw(img).rounded_rectangle((208 + dx, cy - 9, end + 6, cy + 9), radius=9, fill=pill)
                ImageDraw.Draw(img).polygon([(204 + dx, cy - 3), (207 + dx, cy - 3), (207 + dx, cy - 5), (211 + dx, cy),
                                             (207 + dx, cy + 5), (207 + dx, cy + 3), (204 + dx, cy + 3)], fill=(0, 0, 0, 255))
            _text_left(img, (214 + dx, cy), line, 12, UI_INK)
        return img
    return draw


def _hall_buttons(original: Image.Image) -> Image.Image:
    """홀 아래 화면의 ｢Ⓨ 배지 장식하기｣ ｢Ⓧ 컬렉션 보기｣ 버튼(둘 중 하나가 밝게 켜진 그림 두 장)."""
    img = original.copy()
    inks = {False: ((32, 28, 100), (100, 20, 28)), True: ((20, 40, 215), (222, 28, 28))}
    for i, (box, sample_x, text) in enumerate((((138, 16, 240, 43), 243, "배지 장식하기"), ((290, 16, 405, 43), 407, "컬렉션 보기"))):
        bright = sum(original.convert("RGB").getpixel((sample_x, 29))) > 450
        _row_fill(img, box, sample_x)
        _text_left(img, (box[0] + 3, 29), text, 14.5, inks[bright][i], weight=700, outline=[(1.0, WHITE)] if bright else None)
    return img


TALKPIC.update({
    "TpOb_crover_Info01_320x240": _info_menu(0, 0),
    "TpOb_crover_Info01_256x192": _info_menu(-90, 22),
    "TpOb_crover_Book_320x240": _hall_buttons,
    "TpOb_Intro01_Arrow00info_320x240": _hall_buttons,
})


def _relabel(img: Image.Image, box, sample_x, text: str, px: float, *, align="left", weight=500, ink=None, fill=None):
    """작은 라벨 바꾸기: box 안에서 바탕과 다른 화소를 원래 글자로 보고 그 자리·세로 가운데·색을 잰 뒤,
    지우고 같은 자리에 새 글자를 쓴다. 바탕은 같은 줄의 sample_x 색이고, fill을 주면 그 한 가지 색이다."""
    px_map = img.convert("RGB").load()
    found = []
    for y in range(box[1], box[3]):
        base = fill or px_map[sample_x, y]
        for x in range(box[0], box[2]):
            c = px_map[x, y]
            d = sum(abs(a - b) for a, b in zip(c, base))
            if d > 90:
                found.append((d, x, y, c))
    if not found:
        raise ValueError(f"라벨을 찾지 못함: {text} {box}")
    ys, xs = [f[2] for f in found], [f[1] for f in found]
    cy = (min(ys) + max(ys) + 1) / 2
    ink = ink or max(found)[3]                   # 바탕과 가장 다른 색 = 글자 색
    if fill:
        ImageDraw.Draw(img).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=fill)
    else:
        _row_fill(img, box, sample_x)
    if align == "left":
        _text_left(img, (min(xs), cy), text, px, ink, weight=weight)
    else:
        probe = Image.new("RGBA", img.size, (0, 0, 0, 0))
        width = _text_left(probe, (0, cy), text, px, ink, weight=weight)
        _text_left(img, (max(xs) + 1 - width, cy), text, px, ink, weight=weight)
    return ink


def _label_top(img: Image.Image, x: int) -> int:
    """아래쪽 라벨 줄(｢Badges｣)의 첫 글자 줄: x열을 172부터 내려가며 바탕(46열)과 달라지는 첫 y."""
    px_map = img.convert("RGB").load()
    for y in range(172, 196):
        if sum(abs(a - b) for a, b in zip(px_map[x, y], px_map[46, y])) > 60 or                 sum(abs(a - b) for a, b in zip(px_map[x - 6, y], px_map[46, y])) > 60:
            return y
    raise ValueError("라벨 줄을 찾지 못함")


def _exporter_small(pill):
    """배지 상자 정리 화면(256×192판 6장): 아래의 ｢배지｣ ｢분류｣ 라벨과 Ⓐ 말풍선(넣기/빼기)."""
    def draw(original: Image.Image) -> Image.Image:
        img = original.copy()
        top = _label_top(img, 20)                      # 라벨 줄은 그림마다 몇 픽셀씩 다르다
        slate = (98, 108, 150)
        ink = _relabel(img, (198, top - 1, 246, top + 11), 196, "분류", 8.5, align="right")
        _relabel(img, (12, top - 1, 44, top + 11), 46, "배지", 8.5, ink=ink)
        box, sample_x, text, fill = pill
        _relabel(img, box, sample_x, text, 8.5, ink=(30, 30, 30), fill=fill)
        return img
    return draw


def _exporter_confirm(original: Image.Image) -> Image.Image:
    """배지 상자 정리의 확인 화면(320×240판): 세트 이름, ｢배지｣, ｢돌아가기｣, ｢Ⓧ 확정｣."""
    img = original.copy()
    _row_fill(img, (165, 16, 346, 44), 160)
    _ui_text(img, (256, 30), ["슈퍼 마리오브라더스"], 15, ink=(24, 24, 130))
    _relabel(img, (193, 56, 256, 73), 262, "배지", 11)
    _relabel(img, (113, 221, 160, 246), 108, "돌아가기", 13)
    _relabel(img, (270, 219, 352, 247), 356, "확정", 18, weight=700)
    return img


def _my_home_buttons(original: Image.Image) -> Image.Image:
    """마이 HOME 메뉴 그림 아래의 ｢Ⓨ 불러오기｣ ｢Ⓧ 덮어쓰기｣."""
    img = original.copy()
    _relabel(img, (80, 193, 108, 210), 112, "불러오기", 8.5)
    _relabel(img, (151, 192, 204, 211), 205, "덮어쓰기", 8.5)
    return img


def _one_badge(original: Image.Image) -> Image.Image:
    """같은 배지를 여러 개 모아도 한 종류로 집계됨을 보여준다."""
    img = original.copy()
    _period_fill(img, (203, 88, 289, 158), 10, below=True)
    red = dict(fill=((255, 96, 20), (240, 40, 0)), outlines=[(2.4, WHITE)], glow=(1.2, (150, 130, 20), 0.35))
    img.alpha_composite(styled((96, 34), ["배지"], 24, **red), (200, 86))
    img.alpha_composite(styled((96, 46), ["1종"], 36, **red), (200, 114))
    return img


TALKPIC.update({
    "TpOb_crover_CExporter00_256x192": _exporter_small(((42, 134, 73, 145), None, "빼기", (198, 240, 252))),
    "TpOb_crover_CExporter01_256x192": _exporter_small(((42, 134, 73, 145), None, "빼기", (198, 240, 252))),
    **{f"TpOb_crover_CExporter0{n}_256x192": _exporter_small(((29, 93, 50, 104), 51, "넣기", None)) for n in (2, 3, 4, 5)},
    "TpOb_crover_CExporter05_320x240": _exporter_confirm,
    "TpOb_crover_MyHM_256x192": _my_home_buttons,
    "TpOb_crover_HMBadgeCase02_320x240": _one_badge,
})


# ── 큰 글자가 그림 위에 얹힌 대화 그림 ──
def _pattern_repair(original: Image.Image, mask: Image.Image, bounds: tuple[int, int, int, int],
                    offsets: list[tuple[int, int]], *, reference: Image.Image | None = None,
                    reference_mask: Image.Image | None = None,
                    valid: Callable[[tuple[int, ...]], bool] | None = None) -> Image.Image:
    """빈 곳은 원본/참조 그림의 같은 위상에서 가까운 깨끗한 화소를 골라 메운다."""
    img = original.copy()
    dst, src, remove = img.load(), original.load(), mask.load()
    alt = reference.load() if reference is not None else None
    blocked = reference_mask.load() if reference_mask is not None else None
    left, top, right, bottom = bounds

    for y in range(top, bottom):
        for x in range(left, right):
            if not remove[x, y]:
                continue
            if alt is not None and not blocked[x, y] and (valid is None or valid(alt[x, y])):
                dst[x, y] = (*alt[x, y][:3], src[x, y][3])
                continue
            for dx, dy in offsets:
                sx, sy = x + dx, y + dy
                if not (left <= sx < right and top <= sy < bottom):
                    continue
                if not remove[sx, sy] and (valid is None or valid(src[sx, sy])):
                    dst[x, y] = (*src[sx, sy][:3], src[x, y][3])
                    break
                if alt is not None and not blocked[sx, sy] and (valid is None or valid(alt[sx, sy])):
                    dst[x, y] = (*alt[sx, sy][:3], src[x, y][3])
                    break
    return img


def _color_mask(img: Image.Image, box: tuple[int, int, int, int],
                ink: Callable[[tuple[int, ...]], bool], grow: int = 1) -> Image.Image:
    """글자색과 테두리의 압축 번짐을 포함한 마스크."""
    mask = Image.new("L", img.size)
    px, mark = img.load(), mask.load()
    for y in range(box[1], box[3]):
        for x in range(box[0], box[2]):
            if ink(px[x, y]):
                mark[x, y] = 255
    return mask.filter(ImageFilter.MaxFilter(grow * 2 + 1))


def _restore_stripes(original, mask, box, *, slope, period, clean, reference=None, reference_mask=None,
                     stripe_color=None):
    """순정 바탕에서 빗금의 위상별 색을 읽어, 글자로 가려진 자리에도 같은 빗금을 잇는다."""
    left, top, right, bottom = box
    bins = max(12, round(period * 2))

    def phase(x, y):
        return round((x - slope * y) * bins / period) % bins

    buckets = [[] for _ in range(bins)]
    src, blocked = original.load(), mask.load()
    alt = reference.load() if reference is not None else None
    alt_blocked = reference_mask.load() if reference_mask is not None else None
    for y in range(top, bottom):
        for x in range(left, right):
            px = src[x, y]
            if not blocked[x, y] and clean(px):
                buckets[phase(x, y)].append(px[:3])
            if alt is not None and not alt_blocked[x, y] and clean(alt[x, y]):
                buckets[phase(x, y)].append(alt[x, y][:3])
    if not any(buckets):
        return original.copy()
    profile = []
    for i in range(bins):
        samples = buckets[i] or next(buckets[(i + step) % bins] for step in range(1, bins) if buckets[(i + step) % bins])
        profile.append(tuple(round(median(band)) for band in zip(*samples)))

    out = original.copy()
    pixels = out.load()
    for y in range(top, bottom):
        for x in range(left, right):
            if blocked[x, y]:
                if alt is not None and not alt_blocked[x, y] and clean(alt[x, y]):
                    rgb = alt[x, y][:3]
                elif stripe_color is not None:
                    rgb = stripe_color((x - slope * y) % period)
                else:
                    rgb = profile[phase(x, y)]
                pixels[x, y] = (*rgb, src[x, y][3])
    return out


def _line(parts, height: int, gap: int = 0) -> Image.Image:
    """크기가 다른 글자 조각((글자, 크기, styled 옵션) …)을 아랫선에 맞춰 한 줄로 잇는다."""
    pieces = []
    for text, px, style in parts:
        im = styled((int(px * (len(text) + 1.5)), height), [text], px, **style)
        box = im.getchannel("A").getbbox()
        pieces.append(im.crop((box[0], 0, box[2], height)).crop((0, 0, box[2] - box[0], height)) if box else im)
        pieces[-1].info["bottom"] = box[3]
    width = sum(p.width for p in pieces) + gap * (len(pieces) - 1)
    out = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    base = max(p.info["bottom"] for p in pieces)
    x = 0
    for piece in pieces:
        out.alpha_composite(piece, (x, base - piece.info["bottom"]))
        x += piece.width + gap
    return out


def _maintenance(original: Image.Image) -> Image.Image:
    """토끼 그림에서 떨어진 왼쪽 띠에서 같은 위상의 대각선 무늬를 빌린다."""
    img = original.copy()
    px, dst = original.load(), img.load()
    for y in range(64, 117):
        for x in range(113, 399):
            sx = 112 + (x + 128 - y - 112) % 34
            dst[x, y] = px[sx, 128]
    cream = dict(fill=(248, 242, 226), outlines=[(1.6, (58, 48, 44))])
    gold = dict(fill=(255, 224, 150), outlines=[(1.6, (58, 48, 44))])
    # 두 색을 쓰되 하나의 문장으로 보이도록 '중입니다'의 간격을 붙인다.
    line = _line([("지금은", 21, cream), ("점검 중입니다.", 21, gold)], 33, gap=5)
    img.alpha_composite(line, (256 - line.width // 2, 56))
    second = styled((300, 34), ["나중에 다시 와 주세요!"], 21, **cream)
    img.alpha_composite(second, (106, 85))
    return img


def _fit_dim(bright: Image.Image, dim: Image.Image, box):
    """dim ≈ a·bright + b (색마다)를 box에서 최소제곱으로 맞춘다."""
    result = []
    for b_band, d_band in zip(bright.convert("RGB").crop(box).split(), dim.convert("RGB").crop(box).split()):
        xs, ys = list(b_band.getdata()), list(d_band.getdata())
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        var = sum((x - mx) ** 2 for x in xs) or 1
        a = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var
        result.append((a, my - a * mx))
    return result


def _case_slogan(donor_name: str, box, fit_box, parts, top):
    """배지 케이스 그림 위의 큰 글자(｢1,000 Badges｣ 등). 글자 밑의 바탕은 같은 화면의 글자 없는 그림(donor)을
    이 그림의 어두운 정도에 맞춰 가져온다."""
    def draw(original: Image.Image, donors) -> Image.Image:
        img = original.copy()
        donor = donors[donor_name]
        patch = donor.convert("RGB").crop(box)
        bands = [band.point(lambda v, a=a, b=b: max(0, min(255, int(a * v + b))))
                 for band, (a, b) in zip(patch.split(), _fit_dim(donor, original, fit_box))]
        img.paste(Image.merge("RGB", bands), box[:2])
        line = _line(parts, 60, gap=2)
        at = ((img.width - line.width) // 2, top)
        opacity = line.getchannel("A").filter(ImageFilter.GaussianBlur(1)).point(lambda v: v * 2 // 3)
        img.alpha_composite(_layer(line.size, (42, 25, 18), opacity), (at[0] + 1, at[1] + 2))
        img.alpha_composite(line, at)
        return img
    draw.needs = [donor_name]
    return draw


_RED = dict(fill=((255, 150, 30), (240, 30, 0)), outlines=[(2.6, WHITE)], shine=((255, 220, 150), 0.3))
_BLUE = dict(fill=((40, 200, 255), (0, 70, 225)), outlines=[(2.6, WHITE)], shine=((200, 240, 255), 0.3))

TALKPIC.update({
    "TpOb_Hallad_Maintenance_320x156": _maintenance,
    "TpOb_crover_HMBadgeCase01_320x240": _case_slogan(
        "TpOb_Intro01_HMNormal01_320x240", (100, 116, 360, 184), (100, 188, 410, 240),
        [("배지", 27, _RED), ("1,000", 45, _RED), ("종", 27, _RED)], 112),
    "TpOb_crover_HMBadgeCase04_320x240": _case_slogan(
        "TpOb_Intro01_HMNormal01_320x240", (118, 100, 356, 170), (100, 188, 410, 240),
        [("분류", 27, _BLUE), ("100", 45, _BLUE), ("개", 27, _BLUE)], 104),
})


def _paste_rotated(img: Image.Image, layer: Image.Image, center, angle: float):
    """작은 글자 그림을 제 가운데를 축으로 돌려 center에 얹는다."""
    turned = layer.rotate(angle, resample=Image.BICUBIC, expand=True)
    img.alpha_composite(turned, (int(center[0] - turned.width / 2), int(center[1] - turned.height / 2)))


DAILY_STICKER = "TpOb_crbonus_Day00_400x240"
DAILY_STICKER_BOX = (110, 65, 278, 202)


def daily_sticker_master(region_dir: Path) -> Image.Image:
    """일본판 공통 대화 그림으로 양쪽에서 함께 쓸 스티커 원본을 만든다."""
    common = region_dir.parent / "region_common"
    xml = (common / "xml/talkpic/TalkPic.xml").read_text("utf8")
    reference = _decode_talkpic(xml, _talk_archive(common, "crbonus"), DAILY_STICKER)
    return _draw_daily_sticker(reference.crop(DAILY_STICKER_BOX))


def _draw_daily_sticker(plate: Image.Image) -> Image.Image:
    """순정의 노란 윤곽과 얇은 파란 테를 기준으로 전체 그림을 한 번 그린다."""
    box = (0, 0, *plate.size)
    blue = _color_mask(plate, box, lambda c: c[3] >= 204 and c[2] > c[1] + 35
                       and c[2] > c[0] + 60, grow=0)
    blue = blue.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
    ImageDraw.floodfill(blue, (0, 0), 128)
    face = blue.point(lambda v: 0 if v == 128 else 255)
    fade = face.filter(ImageFilter.MinFilter(7)).filter(ImageFilter.GaussianBlur(0.9))
    img = plate.copy()
    pixels, active, relief = img.load(), face.load(), fade.load()
    rim, floor, stripe = (3, 67, 160), (4, 111, 219), (53, 174, 252)
    for y in range(img.height):
        for x in range(img.width):
            if active[x, y]:
                inner = relief[x, y] / 255
                light = max(0, math.cos((x - 0.71 * y) * math.tau / 10.7))
                rgb = tuple(round(edge + (base - edge + (high - base) * light) * inner)
                            for edge, base, high in zip(rim, floor, stripe))
                pixels[x, y] = (*rgb, pixels[x, y][3])

    label = styled((110, 93), ["하루", "한 번"], 29, spacing=0.08,
                   fill=((255, 255, 160), (255, 229, 82)),
                   outlines=[(2.9, (17, 69, 153)), (0.95, (9, 48, 124))],
                   shine=((255, 255, 207), 0.38))
    turned = label.rotate(12, resample=Image.Resampling.BICUBIC, expand=True)
    left, top, right, bottom = turned.getchannel("A").getbbox()
    img.alpha_composite(turned, (round((img.width - left - right) / 2),
                                 round((img.height - top - bottom) / 2)))
    return img


def _once_a_day(original: Image.Image, sticker: Image.Image) -> Image.Image:
    """공유 원본을 대화 그림의 기존 자리에 넣는다."""
    out = original.copy()
    out.paste(sticker, DAILY_STICKER_BOX[:2])
    return out


def _free_today(original: Image.Image, donors) -> Image.Image:
    """｢Today Only!｣ 말풍선과 ｢Free｣. 글자 밑 바탕은 글자 없는 같은 그림(Price01)에서 가져온다."""
    img = original.copy()
    donor = donors["TpOb_Intro01_Price01_256x154"]
    box = (56, 104, 208, 178)
    img.paste(donor.crop(box), box[:2])
    gold = dict(fill=((255, 246, 171), (255, 188, 45)),
                outlines=[(1.0, (255, 245, 160)), (3.6, (150, 54, 0)), (2.1, (255, 217, 62))],
                shine=((255, 252, 211), 0.48))
    _paste_rotated(img, styled((158, 78), ["무료"], 52, **gold), (133, 138), 7)
    # 말풍선 안쪽을 정리하고 바깥 윤곽과 그림자를 보존한다.
    bubble = Image.new("L", img.size)
    ImageDraw.Draw(bubble).polygon(
        [(18, 81), (22, 74), (35, 71), (53, 64), (78, 62), (93, 58),
         (110, 54), (118, 54), (123, 61), (124, 69), (120, 80), (104, 88),
         (87, 92), (67, 96), (43, 102), (29, 100), (21, 94)], fill=255,
    )
    def bubble_fill(color):
        r, g, b, a = color
        return a > 240 and r > 200 and g > 196 and b > 165 and r - b < 40

    ink = _color_mask(original, (20, 53, 125, 97), lambda c: not bubble_fill(c), grow=1)
    ink = ImageChops.multiply(ink, bubble)
    offsets = [(dx * step, dy * step) for step in range(1, 28) for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0))]
    img = _pattern_repair(img, ink, (17, 52, 125, 103), offsets, valid=bubble_fill)
    note = styled((106, 38), ["오늘만!"], 23, fill=(255, 236, 18),
                  outlines=[(2.6, (5, 19, 102)), (0.6, (35, 66, 159))])
    _paste_rotated(img, note, (71, 76), 12)
    return img


_free_today.needs = ["TpOb_Intro01_Price01_256x154"]
TALKPIC.update({
    DAILY_STICKER: _once_a_day,
    "TpOb_Intro01_Price02_256x154": _free_today,
})
