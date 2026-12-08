"""일본판 배지 뽑기 센터(업데이트 v5200)에만 있는 그림·자료를 한국어로 바꾼다(2026-12-07 한글화 누락 점검).

미국판 한국어(badge_pics·badge_models·badge_data)는 region_USA의 그림을 기준으로 만든다. 일본판은 region_common과
region_JPN의 그림을 읽는데, 그 가운데 미국판과 순정이 다른 것을 여기서 다룬다.

- 대화 그림: 일본판과 미국판의 순정이 다른 28장은 미국판 한국어 그림(크기·형식이 같다)을 그대로 옮긴다.
  미국판 그림 위에 맞춘 그리기를 일본판 그림에 하면 일본어가 남았다(｢の種類｣, ｢コ｣, ｢1000種類｣ 따위).
  일본판에만 있던 표시(｢5プレイ 90円｣ 가격표, ｢当たりつき!｣, ｢でかバッジ｣, ｢テーマあり/なし｣)는 미국판 그림처럼 없어진다.
- 레이아웃: 일본판에만 있는 뽑기 기계 글자(｢Ⓐで｣·｢スタート｣·｢プレイ  円｣, ｢あと N プレイ｣, ｢ゲット! N枚め!｣)를 새로 그리고,
  크기가 달라 미국판 그리기가 맞지 않던 셔터·연습 시작은 일본판 자리에 맞춰 그린다. 게시 단추는 미국판 한국어 그림을 옮긴다.
- 3D 모델: 보너스 판 ｢また明日あそべます｣은 다시 그리고, 출구 간판 ｢バッジ でぐち｣은 공통판의 글자 없는 화살표 간판으로 바꾼다.
  홀 포스터(region_common, 미국판도 씀)는 badge_models가 한다.
- 효과(region_JPN/effect/effect_CTR.ptcl): 일본판에만 있는 금색 ｢ゲット!｣ 텍스처 한 장.
- 경품·분류 이름(region_JPN/sharc/pc.sarc): 미국판 한국어처럼 ｢<시리즈> 배지｣. 일본판은 배지마다 이름이 있지만(3,361개, 2,623종)
  미국판 기준을 따른다(docs/SHOP.md). 일본판에만 있는 세트·분류는 아래 표의 이름을 쓴다.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import struct
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from PIL import Image, ImageFilter

from . import bch, ctrtex, flim, sarc
from .badge_data import CATEGORY_NAMES_AT, PRIZE_NAMES_AT, _rename, _slot, category_name, prize_name
from .badge_pics import (BLACK, WHITE, _grow, _layer, _mask, _recompress, daily_sticker_master, localize_layout_archive,
                         localize_talkpics, replace_layout_textures, styled)

# ── 대화 그림 ────────────────────────────────────────────────────────────────
US_TALKPICS = (
    "TpOb_20PlayUnlock_320x240", "TpOb_Hallad_Maintenance_320x156", "TpOb_Intro01_Arrow00info_320x240",
    "TpOb_Intro01_Home00_320x240", "TpOb_Intro01_Price00_256x154", "TpOb_Intro01_Price01_256x154",
    "TpOb_Intro01_Price02_256x154", "TpOb_RetnHall_MyHMTutorial03_320x240", "TpOb_RetnHall_MyHMTutorial04_320x240",
    "TpOb_RetnHall_MyHMTutorial12_320x240", "TpOb_crbonus_Hit00_400x240", "TpOb_crover_Book_320x240",
    "TpOb_crover_CExporter00_256x192", "TpOb_crover_CExporter01_256x192", "TpOb_crover_CExporter02_256x192",
    "TpOb_crover_CExporter03_256x192", "TpOb_crover_CExporter04_256x192", "TpOb_crover_CExporter05_256x192",
    "TpOb_crover_CExporter05_320x240", "TpOb_crover_HMBadgeCase01_320x240", "TpOb_crover_HMBadgeCase02_320x240",
    "TpOb_crover_HMBadgeCase04_320x240", "TpOb_crover_Info01_256x192", "TpOb_crover_Info01_320x240",
    "TpOb_crover_MyHM_256x192", "TpOb_desk_Move00_320x240", "TpOb_gate_ThemeDifference00_256x192",
    "TpOb_prize_SplitBadge01_400x240",
)
_TALKPIC = re.compile(r"<TalkPic Key='([^']+)' Arc='([^']+)' Width='(\d+)' Height='(\d+)' Format='([^']+)'[^>]*Path='([^']+)'")


def _talkpic_index(region_dir: Path) -> dict[str, tuple[str, str, str]]:
    """대화 그림 키 → (묶음, (너비, 높이, 형식), 묶음 안 파일). 두 XML(TalkPic·TalkPic_Rom)을 모두 읽는다."""
    index = {}
    for xml in sorted((region_dir / "xml/talkpic").glob("*.xml")):
        for key, arc, w, h, fmt, member in _TALKPIC.findall(xml.read_text("utf8")):
            index[key] = (arc, (w, h, fmt), member)
    return index


def _talk_archive_path(region_dir: Path, arc: str) -> Path:
    path = region_dir / "talkpic" / f"{arc}.sarc.szs"
    return path if path.is_file() else region_dir.parent / "region_common" / "talkpic" / f"{arc}.sarc.szs"


def transplant_talkpics(jp_common: Path, us_romfs: Path) -> list[str]:
    """jp_common(일본판 region_common 사본, 대화 그림이 이미 한국어로 그려진 것)의 US_TALKPICS를 미국판 한국어 그림
    (미국판 빌드와 같은 방법으로 그린 것)으로 바꾼다."""
    with TemporaryDirectory() as temp:
        us = Path(temp)
        for region in ("region_USA", "region_common"):
            for directory in ("xml/talkpic", "talkpic"):
                if (us_romfs / region / directory).is_dir():
                    shutil.copytree(us_romfs / region / directory, us / region / directory)
        localize_talkpics(us / "region_USA", daily_sticker_master(us / "region_USA"))
        us_index = _talkpic_index(us / "region_USA")
        us_archives: dict[str, dict] = {}
        texels = {}
        for key in US_TALKPICS:
            arc, shape, member = us_index[key]
            if arc not in us_archives:
                us_archives[arc] = sarc.read(sarc.yaz0_decompress(_talk_archive_path(us / "region_USA", arc).read_bytes()))
            texels[key] = (shape, bytes(us_archives[arc][member]))
    jp_index = _talkpic_index(jp_common)
    by_arc: dict[str, dict[str, bytes]] = {}
    for key, (shape, data) in texels.items():
        arc, jp_shape, member = jp_index[key]
        if jp_shape != shape:
            raise ValueError(f"{key}: 일본판과 미국판 대화 그림의 크기·형식이 다르다")
        by_arc.setdefault(arc, {})[member] = data
    for arc, changes in by_arc.items():
        path = jp_common / "talkpic" / f"{arc}.sarc.szs"
        packed = path.read_bytes()
        raw = sarc.yaz0_decompress(packed)
        files = sarc.read(raw)
        for member, data in changes.items():
            if len(files[member]) != len(data):
                raise ValueError(f"{arc}/{member}: 대화 그림 크기가 다르다")
        path.write_bytes(_recompress(packed, sarc.replace(raw, changes)))
    return sorted(texels)


# ── 레이아웃 텍스처(일본판에만 있는 뽑기 기계 글자) ─────────────────────────────
def _glyph_box(img: Image.Image, box=None, threshold: int = 40):
    alpha = img.getchannel("A").point(lambda v: 255 if v >= threshold else 0)
    if box is not None:
        crop = Image.new("L", img.size, 0)
        crop.paste(alpha.crop(box), box[:2])
        alpha = crop
    return alpha.getbbox()


def _centered(size, lines, px, box, **style) -> Image.Image:
    """box(원래 글자 자리)의 가운데에 맞춘 글자 그림."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return styled(size, lines, px, offset=(cx - size[0] / 2, cy - size[1] / 2), **style)


def _black_label(lines, px, *, shear=0.18, weight=900):
    """검은 글자(LA8, 재질 색을 입힌다): 원래 글자 자리 가운데에 다시 쓴다."""
    def draw(original: Image.Image) -> Image.Image:
        return _centered(original.size, lines, px, _glyph_box(original), fill=BLACK, shear=shear, weight=weight)
    return draw


def _erase(img: Image.Image, box) -> Image.Image:
    out = img.copy()
    out.paste((0, 0, 0, 0), box)
    return out


def _slot_particle(original: Image.Image) -> Image.Image:
    """｢Ⓐで｣ → ｢Ⓐ로｣: 동그라미와 두 줄은 두고 ｢で｣ 자리(동그라미 오른쪽 아래)만 바꾼다."""
    box = (57, 57, 82, 71)
    old = _glyph_box(original, box)
    out = _erase(original, box)
    out.alpha_composite(_centered(original.size, ["로"], 13.5, old, fill=BLACK, shear=0.18))
    return out


def _slot_start(original: Image.Image) -> Image.Image:
    """｢スタート｣ → ｢시작｣: 위아래 두 줄은 두고 그 사이 글자만 바꾼다."""
    box = (0, 14, original.width, 68)
    old = _glyph_box(original, box)
    out = _erase(original, box)
    out.alpha_composite(_centered(original.size, ["시작"], 30, old, fill=BLACK, shear=0.18))
    return out


def _play_price(original: Image.Image) -> Image.Image:
    """가격표 ｢プレイ      円｣ → ｢플레이      엔｣(흰 글자, 검은 테). 숫자는 다른 판이 그 사이에 놓는다."""
    out = Image.new("RGBA", original.size, (0, 0, 0, 0))
    style = dict(fill=WHITE, outlines=[(1.6, BLACK)])
    left = _glyph_box(original, (0, 0, 70, original.height))
    right = _glyph_box(original, (100, 0, original.width, original.height))
    word = styled(original.size, ["플레이"], 16, align="left", **style)
    box = word.getchannel("A").getbbox()
    out.alpha_composite(word, (left[0] - box[0], 0))
    out.alpha_composite(_centered(original.size, ["엔"], 16, right, **style))
    return out


UNIT_EXCLAIM_X = 64                          # ｢枚め!｣의 ｢!｣는 x 64부터(그 왼쪽이 ｢まい 枚め｣)


def _unit_label(original: Image.Image) -> Image.Image:
    """｢まい 枚め!｣(86×52) → ｢개째!｣. ｢!｣는 원래 화소를 두고, 글자 칠은 원본처럼 텍스처 행마다 정해진 세로 그러데이션
    (위 흰색 → 31행부터 검정, ｢!｣의 행별 밝기를 그대로 쓴다)에 검은 번짐 테를 두른다. 후리가나 ｢まい｣는 없앤다."""
    w, h = original.size
    src = original.convert("LA").load()
    shade = {}
    for y in range(h):
        solid = [src[x, y][0] for x in range(UNIT_EXCLAIM_X, w) if src[x, y][1] > 230]
        if solid:
            shade[y] = round(median(solid))
    top, bottom = min(shade), max(shade)
    ramp = [shade.get(y, 255 if y < top else 0 if y > bottom else None) for y in range(h)]
    for y in range(h):                          # ｢!｣의 점과 막대 사이처럼 빈 행은 위아래에서 잇는다
        if ramp[y] is None:
            ramp[y] = ramp[y - 1]
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    left = UNIT_EXCLAIM_X - 3                   # ｢!｣의 왼쪽 번짐까지 원래 화소
    out.paste(original.crop((left, 0, w, h)), (left, 0))

    size = (left, h)
    big = (size[0] * 4, size[1] * 4)
    mask = _mask(size, ["개째"], 29, shear=0.12, offset=(33 - left / 2, 31.5 - h / 2))
    halo = _grow(mask, 1.7).filter(ImageFilter.GaussianBlur(4)).point(lambda v: min(190, v))
    paint = Image.new("L", (1, h))
    paint.putdata(ramp)
    fill = Image.merge("RGBA", [paint.resize(big)] * 3 + [mask])
    layer = _layer(big, (0, 0, 0), halo)
    layer.alpha_composite(fill)
    out.alpha_composite(layer.resize(size, Image.LANCZOS), (0, 0))
    return out


def _training_line(original: Image.Image) -> Image.Image:
    """｢れんしゅう 練習スタート!!｣(256×106, 한 줄) → ｢연습 시작!!｣ 한 줄. 칠·테는 미국판 ｢연습 시작｣과 같다."""
    w, h = original.size
    style = dict(fill=((47, 225, 255), (0, 96, 236)), outlines=[(2.7, WHITE), (3.5, (250, 228, 40))],
                 shine=((219, 255, 255), 0.66))
    return styled((w, h), ["연습 시작!!"], 50, **style)


SHUTTER_TEXT = (57, 156, 202, 188)             # 셔터 글자와 테(원본 62–197, 157–181), 아래 그림자(182–186). 위는 토끼 둥근 테
SHUTTER_RABBIT = (92, 172)                      # 한 주기 위(127–154행)에 토끼가 있는 열


def _shutter_jpn(original: Image.Image) -> Image.Image:
    """｢しばらくおまちください｣(일본판 셔터 256×240): 글자 줄(토끼 둥근 테 아래)을 아래쪽 같은 위상의 별무늬로 지우고,
    원본처럼 크림색 글자에 파란 테·흰 바깥 테로 쓴다. 문구는 미국판 셔터와 같다."""
    img = original.copy()
    x0, y0, x1, y1 = SHUTTER_TEXT
    period = 29                                                       # 별무늬 세로 주기
    src = original.load()
    filled = original.copy()
    out = filled.load()
    for y in range(y0, y1):
        # 셔터는 아래로 갈수록 밝아진다: 위·아래 한 주기 떨어진 행의 평균을 쓰고, 위쪽이 토끼인 열은 아래 행에 그 차이의 반을 더한다
        half = [median((src[x, y - period][c] - src[x, y + period][c]) / 2 for x in range(x0, x1)
                       if not SHUTTER_RABBIT[0] <= x < SHUTTER_RABBIT[1]) for c in range(3)]
        for x in range(x0, x1):
            down = src[x, y + period]
            if SHUTTER_RABBIT[0] <= x < SHUTTER_RABBIT[1]:
                rgb = [down[c] + half[c] for c in range(3)]
            else:
                rgb = [(down[c] + src[x, y - period][c]) / 2 for c in range(3)]
            out[x, y] = (*(max(0, min(255, round(v))) for v in rgb), src[x, y][3])
    soft = Image.new("L", img.size, 0)
    soft.paste(255, (x0 + 1, y0 + 1, x1 - 1, y1 - 1))
    img.paste(filled, (0, 0), soft.filter(ImageFilter.GaussianBlur(1.5)))
    # 원본 글자 줄과 같은 높이(테 포함 157–181행)로, 위 테가 토끼 둥근 테의 아랫단(지운 경계)을 덮는다. 폭은 원본보다 넓다(셔터 바탕 위)
    text = styled((220, 40), ["잠시만 기다려 주세요…"], 16.5, fill=(252, 252, 236),
                  outlines=[(2.0, (28, 150, 205)), (1.4, WHITE)])
    img.alpha_composite(text, (128 - 110, 167 - 20))
    return img


# 묶음 → {텍스처: 그리는 법}. 경로는 일본판이 읽는 자리.
LAYOUTS = {
    "region_JPN/layout/MgCrBtnSlot.szs": {
        "MgCrNoBaseText00": _slot_particle, "MgCrNoBaseText01": _slot_start, "MgCrSlotTextPlayPrice": _play_price},
    "region_common/layout/MgCrBtnPlay.szs": {
        "MgCrPlayTextRest": _black_label(["남은"], 12), "MgCrPlayTextUnit": _black_label(["회"], 13)},
    "region_common/layout/MgCrBonusLot.szs": {
        "MgCrBonusLotGet": _black_label(["획득!"], 12.5), "MgCrBonusLotUnit": _unit_label},
    "region_common/layout/MgCrBonusStart.szs": {"MgCrBonusTextStart": _training_line},
    "region_common/layout/MgCrShutter.szs": {"MgCrShutter00": _shutter_jpn},
}
# 판 크기·텍스처가 미국판과 같아 미국판 한국어 텍스처를 그대로 옮기는 묶음(일본판 그림에 미국판 지우기를 하면 줄무늬가 남는다)
US_LAYOUT_TEXTURES = {"MgPostBtnPost": ("MnPostBtnPost00", "MnPostBtnPost01")}


def layout_files(jp_romfs: Path, us_romfs: Path) -> dict[str, bytes]:
    files = {}
    for rel, draws in LAYOUTS.items():
        files[rel] = replace_layout_textures((jp_romfs / rel).read_bytes(), draws)
    for name, textures in US_LAYOUT_TEXTURES.items():
        us_data, _ = localize_layout_archive(name, (us_romfs / "region_USA/layout" / f"{name}.szs").read_bytes())
        us_files = sarc.read(sarc.yaz0_decompress(us_data))
        rel = f"region_common/layout/{name}.szs"
        packed = (jp_romfs / rel).read_bytes()
        raw = sarc.yaz0_decompress(packed)
        jp_files = sarc.read(raw)
        changes = {}
        for tex in textures:
            member = f"timg/{tex}.bflim"
            if flim.info(jp_files[member]) != flim.info(us_files[member]):
                raise ValueError(f"{name}/{tex}: 일본판과 미국판 텍스처 모양이 다르다")
            changes[member] = bytes(us_files[member])
        files[rel] = _recompress(packed, sarc.replace(raw, changes))
    return files


# ── 3D 모델 ─────────────────────────────────────────────────────────────────
def _bonus_tomorrow_jpn(original: Image.Image) -> Image.Image:
    """｢また明日 / あそべます｣(128×128, 판은 y 48부터). 14픽셀 체크무늬는 한 칸 줄 안에서 모든 행이 같으므로
    판 안의 깨끗한 행(같은 칸 줄 홀짝)을 통째로 베껴 글자를 지운다. 칸 경계는 y = 6 + 14k.
    문구는 미국판 한국어 판(badge_models.bonus_tomorrow)과 같고, 두 줄의 자리는 원본 두 줄(65–84, 95–112)에 맞춘다."""
    img = original.copy()
    px = img.load()
    rows = {1: 55, 0: 123}                       # 판 안에서 글자 없는 칸 줄의 가운데 행(홀·짝)
    for y in range(60, 119):
        src = rows[((y - 6) // 14) % 2]
        for x in range(4, 124):
            px[x, y] = px[x, src]
    red = dict(fill=(221, 51, 59), outlines=[(1.7, WHITE)], weight=900)
    img.alpha_composite(styled((128, 34), ["내일 다시"], 21, **red), (0, 74 - 17))
    img.alpha_composite(styled((128, 34), ["플레이할 수 있어요."], 14.5, **red), (0, 103 - 17))
    return img


MODELS = {
    "region_JPN/model/CcObBonusOff.bch.szs": [(128, 128, "ETC1", 0, _bonus_tomorrow_jpn)],
}
# 일본판에만 있는 글자 간판을 공통판(같은 romfs의 region_common, 미국판 한국어판이 쓰는 것) 모델로 바꾼다.
# 출구 간판 ｢バッジ でぐち｣: 공통판은 글자 없는 둥근 창에 ↓ 화살표다. 재질·애니메이션·뼈 이름이 같고(메시 이름 하나만 다르다)
# 일본판에 region_JPN 파일이 없을 때 읽는 것과 같은 파일이다. 직사각형 창의 체크무늬 위에 다시 그리면 광택 이음매가 남았다(2026-12-07).
COMMON_MODEL_SUBSTITUTES = {"region_JPN/model/CgSt.bch.szs": "region_common/model/CgSt.bch.szs"}


def model_files(jp_romfs: Path) -> dict[str, bytes]:
    files = {}
    for rel, items in MODELS.items():
        packed = (jp_romfs / rel).read_bytes()
        data = sarc.yaz0_decompress(packed)
        for width, height, fmt, addr, draw in items:
            tex = bch.find(data, width, height, fmt, addr)
            new = draw(bch.decode(data, tex).convert("RGBA"))
            if fmt in ("RGB565", "ETC1"):
                new = Image.alpha_composite(Image.new("RGBA", new.size, (0, 0, 0, 255)), new)
            data = bch.replace(data, tex, new)
        files[rel] = _recompress(packed, data)
    for target, source in COMMON_MODEL_SUBSTITUTES.items():
        if not (jp_romfs / target).is_file():
            raise FileNotFoundError(jp_romfs / target)
        files[target] = (jp_romfs / source).read_bytes()
    return files


# ── 효과의 ｢ゲット!｣ ─────────────────────────────────────────────────────────
EFFECT = "region_JPN/effect/effect_CTR.ptcl"
GET_RECORD = 0x24D2C                    # 텍스처 기록: +0 너비·높이(u16), +0x70 크기, +0x74 자리(텍스처 구역 기준)
GET_SHA256 = "487e0b70faec74310d8bee938837a0c32d9246e1631b48853c755e3e8c2be9d8"   # 순정 텍스처(RGBA4 128×64, 0x4000바이트)


def _get_label(size) -> Image.Image:
    """금색 ｢획득!｣(미국판 경품 획득 ｢○개 획득!｣과 같은 칠)."""
    label = styled(size, ["획득!"], 46, fill=((255, 245, 119), (246, 166, 0)), shear=0.14,
                   outlines=[(1.6, (213, 110, 0)), (1.7, (255, 241, 162))],
                   glow=(4.0, (255, 222, 110), 0.75), shine=((255, 255, 225), 0.45))
    return label


def effect_file(jp_romfs: Path) -> bytes:
    data = bytearray((jp_romfs / EFFECT).read_bytes())
    tex_base = struct.unpack_from("<I", data, 0x14)[0]
    w, h = struct.unpack_from("<HH", data, GET_RECORD)
    size, off = struct.unpack_from("<II", data, GET_RECORD + 0x70)
    if (w, h, size) != (128, 64, 128 * 64 * 2):
        raise ValueError("효과 파일의 ｢ゲット!｣ 텍스처 기록이 예상과 다르다")
    start = tex_base + off
    stock = bytes(data[start:start + size])
    if hashlib.sha256(stock).hexdigest() != GET_SHA256:
        raise ValueError("효과 파일의 ｢ゲット!｣ 텍스처가 순정과 다르다")
    new = _get_label((w, h))
    data[start:start + size] = ctrtex.encode(new.transpose(Image.FLIP_TOP_BOTTOM), "RGBA4")
    return bytes(data)


# ── 경품·분류 이름 ───────────────────────────────────────────────────────────
PRIZE_COLLECTION = "region_JPN/sharc/pc.sarc"
PRIZE_SET_AT, CATEGORY_SET_AT = 0x74, 0x2C
# 일본판에만 있는 세트의 경품 이름(미국판처럼 시리즈 이름 + 배지)과 분류 이름
JPN_PRIZE_SERIES = {
    "AnimalItem2": "튀어나와요 동물의 숲 아이템", "DotHard2": "도트 컬렉션", "DotHard3": "도트 컬렉션", "KirbyKey3": "별의 커비",
    "PokeExt": "포켓몬스터", "BandBro": "대합주! 밴드 브라더스", "DalSp": "다루메시 스포츠점", "Lawson": "로손&폰타",
    "MH": "몬스터 헌터", "Sanrio": "산리오캐릭터즈",
}
JPN_CATEGORIES = {
    "BandBro": "대합주! 밴드 브라더스", "DalSp": "다루메시 스포츠점", "Lawson": "로손&폰타", "MH": "몬스터 헌터",
    "PokeExt": "포켓몬스터\r\n스페셜 셀렉션", "Sanrio": "산리오캐릭터즈",
}


def _cstr(data: bytes, at: int) -> str:
    return data[at:at + 0x30].split(b"\0")[0].decode("ascii")


def prize_names(jp_romfs: Path, us_romfs: Path) -> dict[str, str]:
    """세트 이름 → 한국어 경품 이름. 미국판에 있는 세트는 미국판 영어 이름(세트마다 하나)을 옮긴 것."""
    us = sarc.read((us_romfs / "region_USA/sharc/pc.sarc").read_bytes())
    names: dict[str, str] = {}
    for name, packed in us.items():
        if name.endswith(".prb.szs"):
            head = sarc.yaz0_decompress(bytes(packed))
            ko = prize_name(_slot(head, PRIZE_NAMES_AT, 0))
            if names.setdefault(_cstr(head, PRIZE_SET_AT), ko) != ko:
                raise ValueError("미국판 한 세트에 경품 이름이 여럿이다")
    for key, series in JPN_PRIZE_SERIES.items():
        if key in names:
            raise ValueError(f"{key}: 미국판에도 있는 세트")
        names[key] = f"{series} 배지"
    return names


def localize_prize_collection_jpn(jp_romfs: Path, us_romfs: Path) -> tuple[bytes, dict]:
    """region_JPN/sharc/pc.sarc의 경품·분류 이름 칸 16개를 한국어로. 일본판 묶음 배치 규칙 그대로 다시 쓴다."""
    names = prize_names(jp_romfs, us_romfs)
    us = sarc.read((us_romfs / "region_USA/sharc/pc.sarc").read_bytes())
    raw = (jp_romfs / "region_JPN/sharc/pc.sarc").read_bytes()
    files, count = sarc.read(raw), {"prize": 0, "category": 0}
    for name, packed in list(files.items()):
        if name.endswith(".prb.szs"):
            ko = names[_cstr(sarc.yaz0_decompress(bytes(packed)), PRIZE_SET_AT)]
            files[name] = _rename(bytes(packed), PRIZE_NAMES_AT, lambda _old, ko=ko: ko)
            count["prize"] += 1
        elif name.endswith(".cab.szs"):
            key = _cstr(sarc.yaz0_decompress(bytes(packed)), CATEGORY_SET_AT)
            if name in us:
                ko = category_name(_slot(sarc.yaz0_decompress(bytes(us[name])), CATEGORY_NAMES_AT, 0))
            else:
                ko = JPN_CATEGORIES[key]
            files[name] = _rename(bytes(packed), CATEGORY_NAMES_AT, lambda _old, ko=ko: ko)
            count["category"] += 1
    return sarc.write(files, **sarc.layout(raw)), count
