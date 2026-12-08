"""어느새 TV(いつの間にテレビ, 일본판 0004000000034700 v3072) 한국어화 — LayeredFS 교체 파일을 만든다.

- 문구: `message/JP/JapanOnly.msbt`(모듈 strings, k3ee.build가 만든다). 이 판은 본체 언어와 상관없이 이 파일 하나만 읽는다.
- 시작 로고: `logo.arc`의 `logo/timg/logo.bclim`(이 판이 쓰는 레이아웃 `logo`·`logo_upper`의 그림, 324×68).
  원래 로고는 둥근 고딕 ｢いつの間にテレビ｣의 ｢レ｣ 세로획이 위로 솟아 초록 안테나 전파가 나오는 모양이다.
  한국어 로고는 ｢어느새 TV｣를 둥근 글꼴(Jua, SIL OFL 1.1 — workspace/fonts, Git 밖)로 원래 글자 색·높이에 맞춰 쓰고,
  ｢새｣의 오른쪽 세로획을 위로 늘려(획 자체를 늘려 이음새가 없게) 원래 안테나 전파 그림(바이트 그대로 옮김)을 얹는다. ™도 원래 그림을 옮긴다.
- HOME 메뉴 배너: 배너에는 공통 모델(로고 COMMON1 512×128, 흰 테두리)만 있어 한국 본체도 일본어 로고를 본다. 공통 모델을 그대로
  복사해 로고 텍스처만 같은 방법(BANNER 자리값, 흰 테두리)으로 바꾼 것을 한국 칸으로 더한다(k3ee/cbmd.py).
"""
from __future__ import annotations

import os
from pathlib import Path
from statistics import median

from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .darc import read_darc, replace_in_darc
from .manual_pics import load, store
from .paths import ROOT

LOGO_ARC = "logo.arc"
LOGO = "logo/timg/logo.bclim"
TITLE_FONT = Path(os.environ.get("K3EE_ITSUNOMA_FONT", ROOT / "workspace" / "fonts" / "Jua-Regular.ttf"))
KOREAN_TITLE = "어느새 TV"

@dataclass(frozen=True)
class Geometry:
    """로고 그림 안의 자리(원본에서 잰 값)."""
    waves_box: tuple[int, int, int, int]   # 안테나 전파 상자
    mast: tuple[int, int]                  # 원본 기둥(｢レ｣ 세로획이 위로 솟은 것)의 열
    mast_top: int                          # 기둥 윗끝(둥글다)
    letters: tuple[int, int]               # 글자 줄(행, 테두리 빼고)
    stroke: int                            # 글자 획 굵기(화소)
    tm_box: tuple[int, int, int, int]      # ™(테두리 포함)
    outline: int = 0                       # 흰 테두리 굵기(앱 로고는 없음, HOME 배너는 있음)


# 시작 로고(logo.arc의 logo.bclim, 324×68): 전파는 초록 화소만 옮긴다
APP = Geometry((212, 0, 266, 24), (236, 242), 12, (27, 61), 5, (304, 50, 324, 62))
# HOME 메뉴 배너(공통 모델 COMMON1, 512×128 RGBA4): 글자·전파·™에 흰 테두리가 있다
BANNER = Geometry((340, 14, 410, 52), (371, 380), 31, (56, 106), 8, (478, 88, 508, 108), 3)


def _gray(img: Image.Image, geo: Geometry) -> tuple[int, int, int]:
    solid = [p[:3] for p in img.crop((0, geo.letters[0], img.width - 24, geo.letters[1])).getdata()
             if p[3] >= 250 and max(p[:3]) < 200]
    return tuple(int(median(c[i] for c in solid)) for i in range(3))


OVER = 4


def _stroke_px(mask: Image.Image) -> float:
    """가장 흔한 가로 방향 칠한 길이(획 굵기 어림)."""
    px = mask.load()
    runs: dict[int, int] = {}
    for y in range(mask.height):
        run = 0
        for x in range(mask.width + 1):
            if x < mask.width and px[x, y] > 128:
                run += 1
            elif run:
                runs[run] = runs.get(run, 0) + 1
                run = 0
    return max(runs, key=runs.get)


def _text_mask(height: int, stroke: int) -> Image.Image:
    """｢어느새 TV｣ 알파 그림(4배, 잉크에 딱 맞게). 잉크 높이가 height, 획 굵기가 stroke가 되게 맞춘다."""
    size = height
    for _ in range(6):
        f = ImageFont.truetype(str(TITLE_FONT), size * OVER)
        box = f.getbbox(KOREAN_TITLE)
        size = max(1, round(size * height / ((box[3] - box[1]) / OVER)))
    f = ImageFont.truetype(str(TITLE_FONT), size * OVER)
    box = f.getbbox(KOREAN_TITLE)
    pad = 8 * OVER
    big = Image.new("L", (box[2] - box[0] + 2 * pad, box[3] - box[1] + 2 * pad), 0)
    ImageDraw.Draw(big).text((pad - box[0], pad - box[1]), KOREAN_TITLE, font=f, fill=255)
    grow = max(0, round((stroke * OVER - _stroke_px(big)) / 2))
    if grow:
        big = big.filter(ImageFilter.MaxFilter(2 * grow + 1))
    return big.crop(big.getbbox())


def _bar_columns(alpha: Image.Image, x0: int, x1: int) -> tuple[int, int]:
    """x0..x1 사이의 가장 긴 세로획들 중 가장 오른쪽 것(｢새｣의 ㅐ 오른쪽 획)의 열 범위."""
    px = alpha.load()
    runs = [sum(1 for y in range(alpha.height) if px[x, y] > 128) for x in range(x0, x1)]
    best = max(runs)
    cols = [x0 + i for i, r in enumerate(runs) if r >= best * 0.9]
    end = cols[-1]
    start = end
    while start - 1 in cols:
        start -= 1
    return start, end + 1


def _raise_bar(big: Image.Image, extra: int) -> tuple[Image.Image, float]:
    """4배 글자 마스크에서 ｢새｣의 ㅐ 오른쪽 세로획을 extra(4배 화소)만큼 위로 늘린 마스크와 그 획의 가운데 열.

    따로 그린 기둥을 붙이면 둥근 획 끝과 만나는 곳에 이음새가 보이므로, 획 자체를 늘린다: 획의 곧은 부분 한 줄을 위로 채우고
    원래 둥근 윗끝은 그대로 새 윗끝으로 옮긴다. 줄이기 전(4배)에 하므로 가장자리 부드러움도 글자와 같다."""
    bx0, bx1 = _bar_columns(big, round(big.width * 0.36), round(big.width * 0.62))
    width = bx1 - bx0
    px = big.load()
    bar_top = next(y for y in range(big.height) if any(px[x, y] > 128 for x in range(bx0, bx1)))
    side = width // 3                                   # 획 둘레 부드러운 가장자리까지(옆 획은 이보다 멀다)
    x0, x1 = bx0 - side, bx1 + side
    straight = bar_top + width                          # 둥근 끝(반지름 ≈ 획 폭 절반)보다 충분히 아래
    out = Image.new("L", (big.width, big.height + extra), 0)
    out.paste(big, (0, extra))
    cap = big.crop((x0, bar_top, x1, straight))
    row = big.crop((x0, straight, x1, straight + 1))
    column = Image.new("L", (x1 - x0, extra + 1), 0)
    for y in range(column.height):
        column.paste(row, (0, y))
    stem = Image.new("L", (x1 - x0, extra + straight - bar_top), 0)
    stem.paste(column, (0, cap.height))
    stem.paste(cap, (0, 0))
    region = (x0, bar_top, x1, bar_top + stem.height)
    out.paste(ImageChops.lighter(out.crop(region), stem), region[:2])
    return out, (bx0 + bx1) / 2


def korean_logo(original: Image.Image, geo: Geometry = APP) -> Image.Image:
    img = original.convert("RGBA")
    color = _gray(img, geo)
    top, bottom = geo.letters
    big = _text_mask(bottom - top, geo.stroke)
    scale = (bottom - top) / big.height                  # 4배 마스크 → 그림 화소
    raised, bar_center = _raise_bar(big, round((top - geo.mast_top) / scale))
    alpha = raised.resize((round(big.width * scale), bottom - geo.mast_top), Image.LANCZOS)
    tm = img.crop(geo.tm_box)
    gap = 2 + geo.outline
    total = alpha.width + gap + tm.width
    left = (img.width - total) // 2
    # 글자 채움 마스크(그림 전체 크기): 위로 늘린 세로획(기둥)까지 한 덩어리
    fill = Image.new("L", img.size, 0)
    fill.paste(alpha, (left, geo.mast_top))
    bar_x = left + bar_center * alpha.width / raised.width
    # 전파: 원본 상자를 옮기되 가운데 회색 기둥(과 그 테두리)은 빼고 새 기둥을 그린다
    waves = img.crop(geo.waves_box)
    mast_center = (geo.mast[0] + geo.mast[1]) / 2 - geo.waves_box[0]
    if geo.outline:
        cut = (geo.mast[0] - geo.waves_box[0] - geo.outline - 1, geo.mast_top - geo.outline - 3 - geo.waves_box[1],
               geo.mast[1] - geo.waves_box[0] + geo.outline + 1, waves.height)
        waves.paste((0, 0, 0, 0), cut)
    else:
        waves.putdata([p if p[1] > p[0] + 20 else (0, 0, 0, 0) for p in waves.getdata()])
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    tm_at = (left + alpha.width + gap, geo.tm_box[1])
    if geo.outline:
        # ™도 글자처럼 회색 획만 옮기고 테두리는 새로 두른다(원래 테두리는 옆 글자와 붙어 있어 잘라 오면 조각이 남는다)
        tm_fill = Image.new("L", tm.size, 0)
        tm_fill.putdata([255 if a > 128 and max(r, g, b) < 200 else 0 for r, g, b, a in tm.getdata()])
        fill.paste(tm_fill, tm_at, tm_fill)
        ring = fill.filter(ImageFilter.MaxFilter(2 * geo.outline + 1))
        white = Image.new("RGBA", img.size, (255, 255, 255, 255))
        white.putalpha(ring)
        out.alpha_composite(white)
    out.alpha_composite(waves, (round(bar_x - mast_center), geo.waves_box[1]))
    if not geo.outline:
        out.alpha_composite(tm, tm_at)
    text = Image.new("RGBA", img.size, (*color, 255))
    text.putalpha(fill)
    out.alpha_composite(text)
    return out


def logo_arc(original: bytes) -> bytes:
    files = read_darc(original)
    image, _ = load(files[LOGO])
    return replace_in_darc(original, {LOGO: store(files[LOGO], korean_logo(image))})


def romfs_files(romfs: Path) -> dict[str, bytes]:
    """모듈 빌더(k3ee.build generated): RomFS 상대 경로 → 내용."""
    return {LOGO_ARC: logo_arc((romfs / LOGO_ARC).read_bytes())}


def korean_banner(banner: bytes) -> bytes:
    """원본 배너 + 한국 칸(공통 모델에 ｢어느새 TV｣ 로고)."""
    from .cbmd import COMMON, add_korean_slot, model, texture, with_texture
    common = model(banner, COMMON)
    return add_korean_slot(banner, with_texture(common, "COMMON1", korean_logo(texture(common, "COMMON1"), BANNER)))
