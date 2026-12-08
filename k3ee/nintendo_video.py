"""닌텐도 비디오 일본판(000400000004A900 v3072) 한국어화 — LayeredFS 교체 파일을 만든다.

- 문구: `message/JP/EasterWorld.msbt`(모듈 strings, k3ee.build가 만든다). 일본판은 본체 언어와 상관없이 이 파일 하나만 읽는다.
- 시작 로고: `logo.arc`의 `logo/timg/logo_jp.bclim`(일본판이 쓰는 레이아웃 `logo_jp`·`logo_upper_jp`의 그림)에서
  ｢Nintendo Video｣ 로고는 그대로 두고 아래 줄의 ｢ニンテンドービデオ｣만 ｢닌텐도 비디오｣로 바꾼다.
  글자는 한국 본체 공유 글꼴(앱 화면 글자와 같은 서체)로 그리고, 색·높이·왼쪽 끝은 원래 가타카나에 맞춘다.
- HOME 메뉴 배너: 일본 칸 모델(로고 텍스처 COMMON1 하나만 다른 작은 CGFX)을 본떠, 같은 방법으로 가타카나 줄만 ｢닌텐도 비디오｣로
  바꾼 한국 칸을 더한다(k3ee/cbmd.py). 배너 로고는 흰 테두리가 있어 한글에도 같은 굵기의 테두리를 두른다.
"""
from __future__ import annotations

import json
from pathlib import Path
from statistics import median

from PIL import Image, ImageFilter

from .darc import read_darc, replace_in_darc
from .easter import KO_FONT, font
from .manual_pics import load, store
from .msbt import patch_msbt
from .paths import ROOT
from .shotedit import TextPainter

LOGO_ARC = "logo.arc"
LOGO_JP = "logo/timg/logo_jp.bclim"
KANA_BOX = (0, 56, 176, 80)          # 가타카나 줄(그림 324×80 안, 위 ｢Nintendo Video｣는 53행에서 끝난다)
KOREAN_NAME = "닌텐도 비디오"
WEIGHT, SPACING = 3, 1.0               # 획 굵기·글자 사이(가타카나 획 굵기에 맞춤, workspace/build/group2-survey/logo_weights.png)


def _ink_box(img: Image.Image, box) -> tuple[int, int, int, int]:
    alpha = img.crop(box).getchannel("A")
    left, top, right, bottom = alpha.point(lambda v: 255 if v > 32 else 0).getbbox()
    return box[0] + left, box[1] + top, box[0] + right, box[1] + bottom


def korean_logo(original: Image.Image) -> Image.Image:
    """logo_jp 그림(RGBA) → 가타카나 줄만 한글로 바꾼 그림."""
    img = original.convert("RGBA")
    kana = _ink_box(img, KANA_BOX)
    solid = [p[:3] for p in img.crop(kana).getdata() if p[3] >= 250]
    color = tuple(int(median(c[i] for c in solid)) for i in range(3))
    cleared = img.copy()
    cleared.paste((0, 0, 0, 0), KANA_BOX)
    painter = TextPainter(font(KO_FONT))
    target_h = kana[3] - kana[1]
    # 글꼴 칸 높이를 바꿔 가며 한글 잉크 높이가 가타카나 높이와 같아지는 크기를 찾는다
    cell = float(target_h)
    for _ in range(8):
        mask, _ = painter.mask(KOREAN_NAME, cell, spacing=SPACING, weight=WEIGHT)
        ink = mask.point(lambda v: 255 if v > 32 else 0).getbbox()
        cell *= target_h / (ink[3] - ink[1])
    mask, _ = painter.mask(KOREAN_NAME, cell, spacing=SPACING, weight=WEIGHT)
    ink = mask.point(lambda v: 255 if v > 32 else 0).getbbox()
    layer = Image.new("RGBA", mask.size, (*color, 255))
    out = cleared.copy()
    out.paste(layer, (kana[0] - ink[0], kana[1] - ink[1]), mask)
    return out


def logo_arc(original: bytes) -> bytes:
    files = read_darc(original)
    image, _ = load(files[LOGO_JP])
    new = store(files[LOGO_JP], korean_logo(image))
    return replace_in_darc(original, {LOGO_JP: new})


def romfs_files(romfs: Path) -> dict[str, bytes]:
    """모듈 빌더(k3ee.build generated): RomFS 상대 경로 → 내용."""
    return {LOGO_ARC: logo_arc((romfs / LOGO_ARC).read_bytes())}


def romfs_files_usa(romfs: Path) -> dict[str, bytes]:
    """미국판과 일본어 레이아웃 경로에서 같은 한국어 시작 로고를 표시한다."""
    from .build import find_extracted, module_meta

    original = (romfs / LOGO_ARC).read_bytes()
    modules = ROOT / "modules"
    meta = module_meta(modules / "nintendo-video")
    stock = find_extracted(meta["title_id"], meta["version"]) / "romfs" / LOGO_ARC
    reference = read_darc(logo_arc(stock.read_bytes()))
    logo_changes = {LOGO_JP: reference[LOGO_JP]}
    for folder, extension in (("anim", "bclan"), ("blyt", "bclyt")):
        for screen in ("logo", "logo_upper"):
            data = reference[f"logo/{folder}/{screen}_jp.{extension}"]
            logo_changes[f"logo/{folder}/{screen}.{extension}"] = data
            logo_changes[f"logo/{folder}/{screen}_jp.{extension}"] = data
    original_table = json.loads((modules / "nintendo-video/strings/EasterWorld.json").read_text(encoding="utf-8"))
    extra = json.loads((modules / "nintendo-video-usa/strings.json").read_text(encoding="utf-8"))
    changes = {k: v for k, v in (original_table | extra).items() if not k.startswith("_")}
    out = {LOGO_ARC: replace_in_darc(original, logo_changes)}
    for path in ("message/US/EasterWorld.msbt", "message/US/US_English/EasterWorld.msbt"):
        out[path] = patch_msbt((romfs / path).read_bytes(), changes)
    return out


# HOME 메뉴 배너 ----------------------------------------------------------------------------------------------------
BANNER_KANA_BOX = (0, 88, 512, 128)   # 일본 칸 로고(512×128) 가타카나 줄(위 ｢Nintendo Video｣의 테두리는 85행에서 끝난다)
BANNER_OUTLINE = 3                    # 원래 글자의 흰 테두리 굵기
BANNER_WEIGHT = 4


def korean_banner_logo(original: Image.Image) -> Image.Image:
    """일본 칸 로고 텍스처 → 가타카나 줄만 한글(진한 회색 + 흰 테두리)로 바꾼 것."""
    img = original.convert("RGBA")
    dark = [p for p in img.crop(BANNER_KANA_BOX).getdata() if p[3] >= 250 and max(p[:3]) < 150]
    color = tuple(int(median(c[i] for c in dark)) for i in range(3))
    ink = Image.new("L", img.size, 0)
    ink.putdata([255 if a > 100 and max(r, g, b) < 150 else 0 for r, g, b, a in img.getdata()])
    x0, y0, x1, y1 = ink.crop(BANNER_KANA_BOX).getbbox()
    kana = (BANNER_KANA_BOX[0] + x0, BANNER_KANA_BOX[1] + y0, BANNER_KANA_BOX[0] + x1, BANNER_KANA_BOX[1] + y1)
    target_h = kana[3] - kana[1]
    painter = TextPainter(font(KO_FONT))
    cell = float(target_h)
    for _ in range(8):
        mask, _ = painter.mask(KOREAN_NAME, cell, spacing=SPACING, weight=BANNER_WEIGHT)
        box = mask.point(lambda v: 255 if v > 32 else 0).getbbox()
        cell *= target_h / (box[3] - box[1])
    mask, _ = painter.mask(KOREAN_NAME, cell, spacing=SPACING, weight=BANNER_WEIGHT)
    box = mask.point(lambda v: 255 if v > 32 else 0).getbbox()
    fill = Image.new("L", img.size, 0)
    fill.paste(mask, (kana[0] - box[0], kana[1] - box[1]))
    ring = fill.filter(ImageFilter.MaxFilter(2 * BANNER_OUTLINE + 1))
    out = img.copy()
    out.paste((0, 0, 0, 0), BANNER_KANA_BOX)
    white = Image.new("RGBA", img.size, (255, 255, 255, 255))
    white.putalpha(ring)
    out.alpha_composite(white)
    text = Image.new("RGBA", img.size, (*color, 255))
    text.putalpha(fill)
    out.alpha_composite(text)
    return out


def korean_banner(banner: bytes) -> bytes:
    """원본 배너 + 한국 칸(일본 칸 모델에 한글 로고)."""
    from .cbmd import JPN_SLOT, add_korean_slot, model, texture, with_texture
    jp = model(banner, JPN_SLOT)
    return add_korean_slot(banner, with_texture(jp, "COMMON1", korean_banner_logo(texture(jp, "COMMON1"))))
