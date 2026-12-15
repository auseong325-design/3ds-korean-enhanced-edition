"""배지 뽑기 센터(미국판)의 글자가 든 그림을 한국어로 다시 그린다.

레이아웃 텍스처(region_USA/layout/*.szs 안의 BFLIM)는 원본과 같은 크기의 판에 한글을 새로 그려 넣는다.
대화 그림과 레이아웃 텍스처는 순정 형식과 데이터 크기를 유지한다.
글꼴은 Jua·Do Hyeon·Black Han Sans·Noto Sans KR(OFL)을 쓴다. 그림은 빌드할 때 만들고 저장소에는 두지 않는다.
"""
from __future__ import annotations

import math
import os
from collections.abc import Callable
import struct
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from k3ee import flim, sarc
from .badge_type import fit_ink, lettering, place, striped_headline, wallet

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
        img = img.transform((w, h), Image.AFFINE, (1, shear, -shear * (h / 2 + offset[1] * SCALE), 0, 1, 0), Image.BICUBIC)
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

# 수치는 BFLIM 원본의 표시 좌표다. 애니메이션과 숫자 판은 그대로 둔다.
# 원본 BFLYT의 그림 판 (가로 배율 × 판 폭 / 텍스처 폭) ÷ 세로 배율.
# 가로와 세로가 함께 변하는 등장 효과는 그대로 둔다. 지역별로 판이 다른 그림과 구분한다.
DISPLAY_X = {
    **{("MgCrEftGetPrize", "MgCrGetPrize" + n): 310 / 256 for n in ("1", "2", "3", "4Over")},
    ("MgCrBonusResultTitle", "MgCrBonusTextResult"): 1.27,
    ("MgCrBonusStart", "MgCrBonusTextStart"): 322 / 256,
    ("MgCrStart", "MgCrTextStart"): 322 / 256,
    ("MgCrRsltSignD", "MgCrRsltBadgeTouch"): (280 / 256) / (42 / 32),
    ("MgPostPictureU", "CmnCrPicFrameNew"): 1.2,
    # GetGT의 높이는 Hit / HitSmall 애니메이션에서 각각 128 / 84로 지정된다.
    ("MgCrEftGetLotWin", "MgCrGetLotHit"): 114 / 128,
    ("MgCrEftGetLotWin", "MgCrGetLotHitSmall"): 64 / 84,
}

# (문구, 최대 폭, 최대 높이, 세로 중심, 색상, 활 모양의 높이 비율)
HEADLINES = {
    ("MgCrEftGetPrize", "MgCrGetPrize1"): [("1개 획득!", 160, 47, 65, "prize", .145)],
    ("MgCrEftGetPrize", "MgCrGetPrize2"): [("2개 획득!", 179, 51, 65, "prize", .145)],
    ("MgCrEftGetPrize", "MgCrGetPrize3"): [("3개 획득!", 209, 56, 62, "prize", .145)],
    ("MgCrEftGetPrize", "MgCrGetPrize4Over"): [("잔뜩 획득!", 236, 61, 66, "prize", .145)],
    ("MgCrBonusResultTitle", "MgCrBonusTextResult"): [("결과!", 188, 89, 65, "result", 0)],
    ("MgCrBonusStart", "MgCrBonusTextStart"): [
        ("연습", 141, 68, 36, "training", 0), ("시작!", 172, 70, 91, "training_bottom", 0)],
    ("MgCrStart", "MgCrTextStart"): [
        ("무료 플레이", 242, 62, 33, "start", 0), ("시작!", 175, 74, 89, "start_bottom", 0)],
    ("MgCrEftGetLotWin", "MgCrGetLotHit"): [
        ("슈퍼", 121, 47, 30, "red", .04), ("보너스", 180, 55, 82, "red", .09)],
    ("MgCrEftGetLotWin", "MgCrGetLotHitSmall"): [("보너스", 165, 50, 32, "blue", .05)],
    ("MgCrRsltSignD", "MgCrRsltBadgeTouch"): [("배지를 터치하세요!", 213, 25, 16, "white", 0)],
    ("MgCrBonusLot", "MgCrBonusLotUnit00"): [("획득", 54, 26, 16, "silver", 0)],
}

# LA8은 글자의 알파만 사용한다. 숫자 판의 세로 확대를 반영한 가로 기울기는 1/4.
COUNTERS = {
    ("MgCrBtnPlay", "MgCrPlayTextLeft"): (50.5, 21, [("남은", 29, 12, -7), ("횟수", 30, 12, 6.5)]),
    ("MgCrBtnSlotStart", "MgCrNoBaseText01"): (43, 48, [("회", 16, 14, 0)]),
    ("MgCrBtnSlotStart", "MgCrNoBaseTextStart"): (40.5, 67, [("시작", 32, 14, 0)]),
}
NEW_TAGS = {(name, "CmnCrPicFrameNew") for name in ("CmnBoardIcon", "MgPostPictureU", "MnHallNewNumber")}
TITLE = ("MnTitleStartD", "MnTitleGameStart")


def _counter(size, cx, cy, rows):
    mask = Image.new("L", tuple(n * SCALE for n in size))
    for text, width, height, dy in rows:
        line = _mask((96, 48), [text], 32, weight=800)
        line = fit_ink(line.crop(line.getbbox()), (width*SCALE, height*SCALE))
        mask.paste(line, (round(cx*SCALE - line.width/2), round((cy+dy)*SCALE - line.height/2)))
    mask = mask.transform(mask.size, Image.Transform.AFFINE, (1, .25, -.25*cy*SCALE, 0, 1, 0),
                          Image.Resampling.BICUBIC)
    return _layer(size, BLACK, mask.resize(size, Image.Resampling.LANCZOS))


def _title(original):
    """가운데 Ⓐ 판과 양쪽 글자 사이에 같은 여백을 둔다."""
    alpha = original.getchannel("A")
    cols = [x for x in range(alpha.width) if alpha.crop((x, 0, x+1, alpha.height)).getbbox()]
    left, right = max(zip(cols, cols[1:]), key=lambda pair: pair[1] - pair[0])
    result = Image.new("RGBA", original.size)
    before = lettering("시작은", (65, 23), "ink")
    after = lettering("버튼으로!", (92, 23), "ink")
    place(result, before, (left - 1 - before.width/2, alpha.height/2))
    place(result, after, (right + 1 + after.width/2, alpha.height/2))
    return result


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
def _period_fill(img: Image.Image, box, period: int, below: bool = False):
    """box의 각 줄을 세로 주기 period인 무늬의 깨끗한 띠(상자 바로 위, below면 바로 아래)에서 베낀다. 경계에도 옛 글자를 섞지 않는다."""
    x0, y0, x1, y1 = box
    base = y1 if below else y0 - period
    for y in range(y0, y1):
        src = base + (y - base) % period
        img.paste(img.crop((x0, src, x1, src + 1)), (x0, y))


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


def _post_button(original: Image.Image) -> Image.Image:
    img = original.copy()
    box = _white_text_box(img, margin=7)
    _period_fill(img, box, 10)                                        # 체크무늬 세로 주기 10
    place(img, lettering("Miiverse에 게시", (160, 26), "post"), (106, 49))
    return img


def _shutter(original: Image.Image) -> Image.Image:
    img = original.copy()
    # 글자 바깥의 흰 테와 그림자를 포함하고 토끼의 양옆은 그대로 둔다.
    _period_fill(img, (76, 170, 187, 198), 29, below=True)
    place(img, lettering("잠시만 기다려 주세요...", (173, 24), "wait"), (128, 182))
    return img


LAYOUT_BG = {
    ("MgPostBtnPost", "MnPostBtnPost00"): _post_button,
    ("MgPostBtnPost", "MnPostBtnPost01"): _post_button,
    ("MgCrShutter", "MgCrShutter00"): _shutter,
}
LAYOUT = {
    **{key: {"headlines": rows} for key, rows in HEADLINES.items()},
    **{key: {"counter": rows} for key, rows in COUNTERS.items()},
    **{key: {"draw": fn} for key, fn in LAYOUT_BG.items()},
    **{key: {"tag": True} for key in sorted(NEW_TAGS)},
    TITLE: {"draw": _title},
}


def draw_layout(key, original, size, *, display_x=None):
    recipe = LAYOUT[key]
    if "draw" in recipe:
        return recipe["draw"](original)
    if "counter" in recipe:
        return _counter(size, *recipe["counter"])
    result = Image.new("RGBA", size)
    if display_x is None:
        display_x = DISPLAY_X.get(key, 1.0)
    if "tag" in recipe:
        x0, y0, x1, y1 = original.getchannel("A").getbbox()
        place(result, lettering("신규", (min(34, size[0]-4), 17), "white", display_x=display_x),
              (min(size[0]-19, (x0+x1)/2), (y0+y1)/2))
    elif "headlines" in recipe:
        if key[0] in ("MgCrStart", "MgCrBonusStart"):
            return striped_headline(size, recipe["headlines"], display_x)
        for text, w, h, y, palette, arch in recipe["headlines"]:
            place(result, lettering(text, (w, h), palette, arch=arch, display_x=display_x), (size[0]/2, y))
        if key[0] in ("MgCrEftGetPrize", "MgCrEftGetLotWin"):
            # 원판의 바깥빛(RGB 255,255,232)은 새 글자 윤곽 뒤에만 깐다.
            # 글자와 테는 선명하게 두고 게임에서 늘어날 가로 반경만 줄인다.
            prize = key[0] == "MgCrEftGetPrize"
            edge = result.getchannel("A").filter(ImageFilter.MaxFilter(7 if prize else 3))
            # 보너스는 상하 여백이 5픽셀뿐이라 빛이 판 끝에 닿지 않도록 한다.
            radius = 5 if prize else 1.8
            glow = edge.filter(ImageFilter.GaussianBlur((radius/display_x, radius)))
            light = _layer(size, (255, 255, 232), glow.point(lambda a: round(a * .50)))
            return Image.alpha_composite(light, result)
    else:
        return styled(size, **recipe)
    return result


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
    out.alpha_composite(icon, (110, 74))
    place(out, lettering("버튼을 누르면", (174, 33), "orange"), (261, 104))
    place(out, lettering("센터로 돌아옵니다.", (239, 34), "orange"), (238, 147))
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
                if draw is _free_today:
                    ref_texels = files["talkpic/intro01/TpOb_Intro01_Price01_256x154"]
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
def _ui_label(text, px, ink, weight, outline=(), max_width=None):
    # 넉넉한 판에서 먼저 그린 뒤 테까지 포함해 맞춘다. 왼쪽 정렬에서 테를 자르지 않는다.
    size = (int(px * (len(text) + 2)), int(px * 2.4))
    layer = styled(size, [text], px, fill=ink, weight=weight, outlines=outline)
    layer = layer.crop(layer.getchannel("A").point(lambda v: 255 if v >= 20 else 0).getbbox())
    if max_width and layer.width > max_width:
        layer = fit_ink(layer, (max_width, layer.height))
    return layer


def _text_left(img: Image.Image, pos, text, px, ink, weight=500, outline=None):
    label = _ui_label(text, px, ink, weight, outline or ())
    img.alpha_composite(label, (round(pos[0]), round(pos[1] - label.height / 2)))
    return pos[0] + label.width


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
    for i, (box, sample_x, text) in enumerate((((135, 17, 240, 41), 243, "배지 장식하기"),
                                               ((292, 17, 401, 41), 402, "컬렉션 보기"))):
        bright = sum(original.convert("RGB").getpixel((sample_x, 29))) > 450
        _row_fill(img, box, sample_x)
        layer = _ui_label(text, 15, inks[bright][i], 750, [(1, WHITE)] if bright else (),
                          box[2] - box[0] - 6)
        place(img, layer, ((box[0]+box[2])/2, 29))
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
    layer = _ui_label(text, px, ink, weight, max_width=box[2]-box[0]-2)
    x = min(min(xs), box[2]-1-layer.width) if align == "left" else max(box[0]+1, max(xs)+1-layer.width)
    y = max(box[1], min(round(cy-layer.height/2), box[3]-layer.height))
    img.alpha_composite(layer, (x, y))
    return ink


def _exporter_small(pill):
    """배지 상자 정리 화면(256×192판 6장): 아래의 ｢배지｣ ｢분류｣ 라벨과 Ⓐ 말풍선(넣기/빼기)."""
    def draw(original: Image.Image) -> Image.Image:
        img = original.copy()
        # 그림마다 위쪽 배지의 그림자가 다른 높이까지 내려온다. 글자와 빨간 막대 사이의
        # 고정된 10행을 기준으로 삼아 영문 g의 아래쪽까지 교체한다.
        ink = _relabel(img, (198, 178, 246, 188), 196, "분류", 8.5, align="right", weight=650)
        _relabel(img, (12, 178, 44, 188), 46, "배지", 8.5, ink=ink, weight=650)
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
    _period_fill(img, (205, 88, 288, 158), 10, below=True)
    place(img, lettering("배지", (54, 25), "orange"), (247, 105))
    place(img, lettering("1종", (61, 33), "orange"), (247, 136))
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


def _maintenance(original: Image.Image) -> Image.Image:
    """토끼 그림에서 떨어진 왼쪽 띠에서 같은 위상의 대각선 무늬를 빌린다."""
    img = original.copy()
    px, dst = original.load(), img.load()
    for y in range(64, 117):
        for x in range(113, 399):
            sx = 112 + (x + 128 - y - 112) % 34
            dst[x, y] = px[sx, 128]
    place(img, lettering("지금은 점검 중입니다.", (235, 22), "white"), (256, 79))
    place(img, lettering("나중에 다시 와 주세요!", (238, 22), "white"), (256, 105))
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


def _case_slogan(box, noun, count, unit, palette, cy):
    donor_name = "TpOb_Intro01_HMNormal01_320x240"

    def draw(original: Image.Image, donors) -> Image.Image:
        img = original.copy()
        donor = donors[donor_name]
        patch = donor.convert("RGB").crop(box)
        bands = [band.point(lambda v, a=a, b=b: max(0, min(255, round(a*v+b))))
                 for band, (a, b) in zip(patch.split(), _fit_dim(donor, original, (100, 188, 410, 240)))]
        img.paste(Image.merge("RGB", bands), box[:2])
        if noun == "배지":
            # 화살표의 꼬리까지 남긴다. 글자 시작 높이는 화살표 바로 아래다.
            img.paste(original.crop((235, 87, 278, 128)), (235, 87))
        pieces = [lettering(noun, (56, 29), palette),
                  lettering(count, (113 if count == "1,000" else 82, 44), palette),
                  lettering(unit, (29, 29), palette)]
        x = (img.width - sum(p.width for p in pieces) - 10) // 2
        for piece in pieces:
            img.alpha_composite(piece, (x, cy+22-piece.height))
            x += piece.width + 5
        return img
    draw.needs = [donor_name]
    return draw


TALKPIC.update({
    "TpOb_Hallad_Maintenance_320x156": _maintenance,
    "TpOb_crover_HMBadgeCase01_320x240": _case_slogan((100, 116, 360, 184), "배지", "1,000", "종", "orange", 153),
    "TpOb_crover_HMBadgeCase04_320x240": _case_slogan((118, 102, 356, 170), "분류", "100", "개", "ocean", 133),
})


def _paste_rotated(img: Image.Image, layer: Image.Image, center, angle: float):
    """작은 글자 그림을 제 가운데를 축으로 돌려 center에 얹는다."""
    turned = layer.rotate(angle, resample=Image.BICUBIC, expand=True)
    img.alpha_composite(turned, (int(center[0] - turned.width / 2), int(center[1] - turned.height / 2)))


DAILY_STICKER = "TpOb_crbonus_Day00_400x240"


def daily_giveaway() -> Image.Image:
    """256×192 배포 안내판. 원본의 4×4 압축 블록보다 작은 장식은 4배로 그린 뒤 줄인다."""
    im = Image.new("RGBA", (1024, 1024))

    def rectangle(box, radius):
        m = Image.new("L", im.size)
        ImageDraw.Draw(m).rounded_rectangle(tuple(x * 4 for x in box), radius * 4, 255)
        return m

    def fill(mask, color, at=(0, 0)):
        im.paste(color, (*at, at[0]+1024, at[1]+1024), mask)

    # 바깥 테와 빗금이 든 연분홍 프레임. 아래쪽 반투명 그림자와 위쪽 안그림자는 별개다.
    rim = rectangle((11.75, 47.5, 240.25, 221.75), 11)
    fill(rim.filter(ImageFilter.GaussianBlur(5)), (0, 0, 0, 85), (0, 12))
    fill(rim, "#ff91e4")
    inner = rectangle((13.25, 49.25, 238.5, 220), 9)
    fill(inner, "#ff6bce")
    field = rectangle((19, 54, 233, 216), 7)
    fill(field, "#ff4ba5")
    lines = Image.new("L", im.size)
    pen = ImageDraw.Draw(lines)
    for i in range(-35, 48):
        x = round(4*(30.35 + i*6.1 - 84*.78))
        pen.line((x, 0, x+800, 1024), 255, 7)
    lines = lines.filter(ImageFilter.GaussianBlur(1.35))
    fill(ImageChops.multiply(inner, lines), "#ee43ac")
    fill(ImageChops.multiply(field, lines), "#f51177")

    # 별무늬는 빗금을 가리지 않게 농도를 달리해 인쇄한다.
    stars = Image.new("L", im.size)
    pen = ImageDraw.Draw(stars)
    for x, y, r, angle, alpha in (
        (28,72,12,14,80),(77,62,13,-16,72),(167,66,13,18,65),(222,58,9,14,42),
        (53,96,15,24,70),(202,86,16,-14,94),(234,108,15,12,65),
        (39,129,16,-20,93),(95,118,17,3,66),(152,106,14,-13,54),(181,117,15,16,76),
        (214,140,17,5,111),(25,162,13,-14,65),(101,167,14,22,60),(162,158,15,-25,74),
        (33,212,16,15,87),(86,204,15,-20,73),(145,195,16,28,65),(179,213,14,6,73),
        (232,194,18,-15,98),
    ):
        points = []
        for i in range(10):
            a = math.radians(i*36 + angle - 90)
            length = r if i%2 == 0 else r*.49
            points.append((4*(x+length*math.cos(a)), 4*(y+length*math.sin(a))))
        pen.polygon(points, alpha)
    fill(ImageChops.multiply(field, stars), "#fff5fa")
    shade = ImageChops.subtract(field, ImageChops.offset(field, 0, 15).filter(ImageFilter.GaussianBlur(7)))
    fill(shade.point(lambda x: x*.42), "#3c0023")
    edge = ImageChops.subtract(field, rectangle((20,55,232,215), 6))
    fill(edge, "#ff8fce")

    burst = [(60,90),(72,80),(68,68),(85,69),(90,58),(107,64),(117,51),(128,60),
             (143,50),(151,59),(166,55),(165,66),(179,74),(165,84),(167,95),
             (143,94),(137,105),(120,98),(108,109),(99,98),(78,107),(78,94)]
    shape = Image.new("L", im.size)
    ImageDraw.Draw(shape).polygon([(4*x,4*y) for x,y in burst], 255)
    outline = shape.filter(ImageFilter.MaxFilter(13))
    fill(outline.filter(ImageFilter.GaussianBlur(5)).point(lambda x: x*.59), "#30051f", (1,32))
    for dy in range(19, 0, -1):
        fill(outline, "#009ae0", (0,dy))
    fill(outline, "#17bcff")
    fill(shape, "white")
    for text, x, y, width, height in (("매일!", 120, 80, 75, 35), ("무료 플레이", 113, 141, 171, 58),
                                      ("선물 이벤트!", 131, 178, 196, 61)):
        place(im, lettering(text, (4*width, 4*height), "giveaway", tilt=7.5, display_x=.93), (4*x, 4*y))
    final = im.resize((256, 256), Image.Resampling.LANCZOS)
    drop = rim.filter(ImageFilter.GaussianBlur(5)).point(lambda a: a//3)
    alpha = ImageChops.lighter(rim, ImageChops.offset(drop, 0, 12))
    final.putalpha(alpha.resize(final.size, Image.Resampling.BOX).point(lambda a: 0 if a < 21 else a))
    return final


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

    label = Image.new("RGBA", (196, 158))
    place(label, lettering("하루", (154, 73), "sticker"), (98, 40))
    place(label, lettering("한 번", (179, 73), "sticker"), (98, 116))
    turned = label.rotate(10, resample=Image.Resampling.BICUBIC, expand=True)
    place(img, fit_ink(turned, (112, 95)), (84, 66))
    return img


def _once_a_day(original: Image.Image, sticker: Image.Image) -> Image.Image:
    """공유 원본을 대화 그림의 기존 자리에 넣는다."""
    out = original.copy()
    out.paste(sticker, DAILY_STICKER_BOX[:2])
    return out


def _free_today(original: Image.Image, donors) -> Image.Image:
    return wallet(donors["TpOb_Intro01_Price01_256x154"])


_free_today.needs = ["TpOb_Intro01_Price01_256x154"]
TALKPIC.update({
    DAILY_STICKER: _once_a_day,
    "TpOb_Intro01_Price02_256x154": _free_today,
})
