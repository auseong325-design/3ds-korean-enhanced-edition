"""닌텐도 애니메이션 채널(유럽판 0004000000141200 v16) 한국어화 — LayeredFS 교체 파일을 만든다(docs/ANIME_CHANNEL.md 7절).

- 문구: `bootapp/resources/strings/strings.json`. 엔진은 `strings/<LANGUAGE>_<COUNTRY>`, `<REGION>_<LANGUAGE>`, `<LANGUAGE>`
  폴더를 찾고 없으면 이 기본 파일(원래는 eur_en과 같은 영어)을 쓴다. 한국 본체에 맞는 폴더가 없으므로 기본 파일만 바꾼다.
- 글꼴: `fonts/nintendo_14`·`nintendo_18`(AngelCode BMFont, 본체 글꼴 NTLG-DB를 14·18 크기로 구운 것, 256×256 RGBA8 한 쪽,
  한글 없음). 번역에 쓴 글자 중 없는 것을 한국 본체 공유 글꼴(cbf_ko-Hang-KR, 같은 서체 계열)에서 그려 더한다.
  배율은 두 글꼴의 ｢H｣ 높이 비로 맞춘다. 쪽은 512×512로 넓히고 원래 글리프는 그 자리(왼쪽 위 256×256)에 그대로 둔다.
  화소는 원본과 같이 흰색을 알파로 곱한 값(R=G=B=A)이다.
- e숍 안내 띠: `sprites/atlas_3`의 `LearnMore_en`(한국 본체의 사용자 언어 ko에는 자기 띠가 없어 장면 기본값인 영어 띠가 쓰인다)을
  같은 크기의 한국어 띠로 바꾼다. ｢Nintendo eShop｣ 단추와 손 그림은 원본 그대로 옮긴다.
- 시작 로고(｢Nintendo Anime Channel｣)는 유럽 8개 언어판도 영어 로고 하나를 쓰므로 그대로 둔다.
- NNID 없음 에러 창: 앱은 서비스 토큰을 못 받으면 act 에러 번호를 시스템 에러 창으로 띄운 뒤 자기 문구(MSG_NNID_REQUIRED)를 낸다.
  본체에 NNID가 없을 때의 022-1021은 한국 본체 에러 문구 자료(0004009B00012502)에 ｢거주 중인 국가에서는 … 이용이 불가능합니다｣로
  적혀 있어(일본판은 ｢이 본체에는 NNID가 등록되어 있지 않습니다｣) 국가 차단처럼 보인다. `scripts/content/cataloghandler.lua`에서
  그 번호(221021) 하나만 시스템 에러 창을 띄우지 않게 해, 앱 자기 문구만 나오게 한다. 다른 에러 번호는 원래대로 띄운다.
"""
from __future__ import annotations

import io
import json
import math
from pathlib import Path

from PIL import Image

from . import bmfont
from .easter import KO_FONT, font as cfnt
from .paths import ROOT

MODULE = ROOT / "modules" / "anime-channel"
RES = "bootapp/resources"
STRINGS = f"{RES}/strings/strings.json"
FONTS = ("nintendo_14", "nintendo_18")
PAGE = (512, 512)
OVER = 8
ATLAS3 = f"{RES}/sprites/atlas_3"
CATALOG = f"{RES}/scripts/content/cataloghandler.lua"
NO_NNID = 221021                       # act: 이 본체에 NNID가 등록되어 있지 않음(022-1021)
_TOKEN_ERROR = (b"\t\tif ReedPlayer_isNetworkAvailable() then --If it is a communication error, somebody else will display it. "
                b"No need to display an 022-xxxx that is less precise.\r\n\t\t\tApplication_displayErrorFromCode(errorcode)\r\n")


# 문구 --------------------------------------------------------------------------------------------------------------
def translations() -> dict:
    data = json.loads((MODULE / "strings" / "strings.json").read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def korean_strings(original: bytes, table: dict | None = None) -> bytes:
    """원본 strings.json의 짜임(strings·modifiers·exploded_strings)을 두고 값만 바꾼다. 번역이 없는 키는 원문 그대로."""
    table = table or translations()
    data = json.loads(original.decode("utf-8"))
    unknown = sorted(set(table["strings"]) - set(data["strings"]))
    if unknown:
        raise KeyError(f"원본에 없는 키: {unknown}")
    data["strings"].update(table["strings"])
    for key, parts in table.get("exploded_strings", {}).items():
        if key not in data["exploded_strings"]:
            raise KeyError(f"원본 exploded_strings에 없는 키: {key}")
        data["exploded_strings"][key] = parts
    return (json.dumps(data, ensure_ascii=False, indent="\t") + "\n").encode("utf-8")


def used_text(table: dict | None = None) -> str:
    table = table or translations()
    parts = list(table["strings"].values())
    for chunks in table.get("exploded_strings", {}).values():
        parts += [c.get("value", "") for c in chunks]
    return "".join(parts)


# 글꼴 --------------------------------------------------------------------------------------------------------------
def _ink_height(img: Image.Image) -> int:
    box = img.point(lambda v: 255 if v > 96 else 0).getbbox()
    return box[3] - box[1]


def _cfnt_glyph(code: int) -> tuple[Image.Image, int, int]:
    """한국 공유 글꼴 글리프 → (셀 알파 그림, 왼쪽 여백, 전진 폭)."""
    f = cfnt(KO_FONT)
    index = f.cmap[code]
    rows = f.glyph(index)
    img = Image.new("L", (len(rows[0]), len(rows)))
    img.putdata([a * 17 for row in rows for _, a in row])
    left, _, advance = f.widths[index]
    return img, left, advance


def _bm_glyph_image(tex: Image.Image, g: bmfont.Glyph) -> Image.Image:
    return tex.crop((g.x, g.y, g.x + g.width, g.y + g.height)).getchannel("A")


def glyph_scale(font: bmfont.BMFont, tex: Image.Image) -> float:
    """BMFont 글꼴 크기 ÷ 공유 글꼴 크기(｢H｣ 높이 비)."""
    bm = _ink_height(_bm_glyph_image(tex, font.chars[ord("H")]))
    ko = _ink_height(_cfnt_glyph(ord("H"))[0])
    return bm / ko


def render_glyph(code: int, scale: float, base: int) -> tuple[Image.Image, int, int, int]:
    """한글 등 한 글자 → (알파 그림(1화소 여백 포함), xoffset, yoffset, xadvance). base는 BMFont 기준선(줄 위에서)."""
    cell, left, advance = _cfnt_glyph(code)
    baseline = cfnt(KO_FONT).tglp["baseline"]
    ox, oy = left * scale, base - baseline * scale
    ix, iy = math.floor(ox), math.floor(oy)
    fx, fy = ox - ix, oy - iy
    w = math.ceil(cell.width * scale + fx) + 2
    h = math.ceil(cell.height * scale + fy) + 2
    big = Image.new("L", (w * OVER, h * OVER), 0)
    scaled = cell.resize((max(1, round(cell.width * scale * OVER)), max(1, round(cell.height * scale * OVER))), Image.BICUBIC)
    big.paste(scaled, (round(fx * OVER), round(fy * OVER)))
    small = big.resize((w, h), Image.BOX)
    box = small.point(lambda v: 255 if v > 8 else 0).getbbox()
    if box is None:      # 띄어쓰기처럼 그림이 없는 글자
        return Image.new("L", (1, 1), 0), 0, 0, round(advance * scale)
    ink = small.crop(box)
    padded = Image.new("L", (ink.width + 2, ink.height + 2), 0)
    padded.paste(ink, (1, 1))
    return padded, ix + box[0] - 1, iy + box[1] - 1, round(advance * scale)


def extend_font(fnt: bytes, tex: bytes, text: str) -> tuple[bytes, bytes, Image.Image, list[str]]:
    """BMFont(.fnt)와 쪽 텍스처(.3dst)에 text의 없는 글자를 더한다 → (.fnt, .3dst, 쪽 그림, 더한 글자)."""
    font = bmfont.parse(fnt)
    page = bmfont.read_tex(tex).convert("RGBA")
    scale = glyph_scale(font, page)
    ko = cfnt(KO_FONT)
    wanted = sorted({ord(c) for c in text if c not in "\n\t" and ord(c) not in font.chars})
    missing = [chr(c) for c in wanted if c not in ko.cmap]
    if missing:
        raise ValueError(f"한국 공유 글꼴에도 없는 글자: {missing}")
    out = Image.new("RGBA", PAGE, (0, 0, 0, 0))
    out.paste(page, (0, 0))
    old_w, old_h = font.scale
    # 오른쪽 띠(x ≥ 256, 위 256행) → 아래 띠(y ≥ 256, 전체 폭) 순서로 채운다
    regions = [(old_w, 0, PAGE[0], old_h), (0, old_h, PAGE[0], PAGE[1])]
    region, x, y, shelf = 0, regions[0][0], regions[0][1], 0
    added = []
    for code in wanted:
        img, xoff, yoff, adv = render_glyph(code, scale, font.base)
        w, h = img.size
        while True:
            x0, y0, x1, y1 = regions[region]
            if x + w > x1:
                x, y, shelf = x0, y + shelf + 1, 0
            if y + h <= y1:
                break
            region += 1
            if region == len(regions):
                raise ValueError("글리프가 쪽에 다 들어가지 않는다")
            x, y, shelf = regions[region][0], regions[region][1], 0
        layer = Image.merge("RGBA", (img, img, img, img))      # 흰색 × 알파(원본과 같은 미리 곱한 꼴)
        out.paste(layer, (x, y))
        font.chars[code] = bmfont.Glyph(code, x, y, w, h, xoff, yoff, adv, 0, 15)
        added.append(chr(code))
        x += w + 1
        shelf = max(shelf, h)
    font.scale = PAGE
    return bmfont.write(font), bmfont.write_tex(out, tex), out, added


def text_width(font: bmfont.BMFont, line: str) -> int:
    return sum(font.chars[ord(c)].xadvance for c in line if ord(c) in font.chars)


# e숍 안내 띠 ---------------------------------------------------------------------------------------------------------
LEARN_MORE_TEXT = "이 게임의 자세한 정보는"


def learn_more_strip(atlas: Image.Image, frame: list[int], f14: tuple[bytes, Image.Image]) -> Image.Image:
    """LearnMore_en 띠(304×20) → 왼쪽 영어 글을 한국어로. 오른쪽의 ｢Nintendo eShop｣ 단추와 손 그림은 그대로."""
    x, y, w, h = frame
    strip = atlas.crop((x, y, x + w, y + h))
    alpha = strip.getchannel("A")
    # 단추(주황 테두리)가 시작하는 열: 왼쪽에서 처음으로 세로로 길게 칠해진 열
    cols = [sum(1 for yy in range(h) if alpha.getpixel((xx, yy)) > 128) for xx in range(w)]
    button = next(xx for xx in range(w) if cols[xx] >= h - 4)
    text_color = _dominant_dark(strip.crop((0, 0, button, h)))
    font = bmfont.parse(f14[0])
    page = f14[1]
    line = Image.new("RGBA", (button, h), (0, 0, 0, 0))
    cursor = 0
    widths = text_width(font, LEARN_MORE_TEXT)
    cursor = max(0, button - 4 - widths)      # 단추 바로 왼쪽에 붙인다(원본처럼 오른쪽 맞춤)
    for ch in LEARN_MORE_TEXT:
        g = font.chars[ord(ch)]
        a = page.crop((g.x, g.y, g.x + g.width, g.y + g.height)).getchannel("A")
        glyph = Image.new("RGBA", a.size, (*text_color, 255))
        glyph.putalpha(a)
        line.alpha_composite(glyph, (cursor + g.xoffset, g.yoffset + (h - font.line_height) // 2))
        cursor += g.xadvance
    out = strip.copy()
    out.paste((0, 0, 0, 0), (0, 0, button, h))
    out.alpha_composite(line, (0, 0))
    return out


def _dominant_dark(img: Image.Image) -> tuple[int, int, int]:
    """원래 글자의 색(불투명한 화소 중 가장 어두운 쪽, 가장자리 반투명 화소는 뺀다)."""
    px = [p[:3] for p in img.getdata() if p[3] >= 250]
    px.sort(key=sum)
    return px[len(px) // 20] if px else (0, 0, 0)


def atlas3_files(romfs: Path, f14: tuple[bytes, Image.Image]) -> dict[str, bytes]:
    meta = json.loads((romfs / f"{ATLAS3}.json").read_text(encoding="utf-8"))
    frame = meta["sprites"]["LearnMore_en.png"]["textureFrame"]
    tex = (romfs / f"{ATLAS3}.3dst").read_bytes()
    atlas = bmfont.read_tex(tex).convert("RGBA")
    strip = learn_more_strip(atlas, frame, f14)
    atlas.paste(strip, (frame[0], frame[1]))
    return {f"{ATLAS3}.3dst": bmfont.write_tex(atlas, tex), f"{ATLAS3}.png": _png(atlas)}


def catalog_handler(original: bytes) -> bytes:
    """서비스 토큰 에러가 NNID 없음(221021)이면 시스템 에러 창을 건너뛴다(앱의 MSG_NNID_REQUIRED는 그대로 나온다)."""
    if original.count(_TOKEN_ERROR) != 1:
        raise ValueError("cataloghandler.lua의 서비스 토큰 에러 처리 자리가 원본과 다르다")
    new = _TOKEN_ERROR.replace(b"ReedPlayer_isNetworkAvailable() then",
                               b"ReedPlayer_isNetworkAvailable() and errorcode ~= %d then" % NO_NNID, 1)
    return original.replace(_TOKEN_ERROR, new)


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False, compress_level=9)
    return buf.getvalue()


def romfs_files(romfs: Path) -> dict[str, bytes]:
    """모듈 빌더(k3ee.build generated): RomFS 상대 경로 → 내용."""
    table = translations()
    text = used_text(table) + LEARN_MORE_TEXT
    out = {STRINGS: korean_strings((romfs / STRINGS).read_bytes(), table),
           CATALOG: catalog_handler((romfs / CATALOG).read_bytes())}
    made = {}
    for name in FONTS:
        fnt_path = f"{RES}/fonts/{name}.fnt"
        tex_path = f"{RES}/fonts/{name}_0.3dst"
        fnt, tex, page, _ = extend_font((romfs / fnt_path).read_bytes(), (romfs / tex_path).read_bytes(), text)
        out[fnt_path], out[tex_path] = fnt, tex
        out[f"{RES}/fonts/{name}_0.png"] = _png(page)
        made[name] = (fnt, page)
    out.update(atlas3_files(romfs, made["nintendo_14"]))
    return out
