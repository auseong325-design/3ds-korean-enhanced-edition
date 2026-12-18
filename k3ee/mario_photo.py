"""마리오와 함께 사진(Photos with Mario) 미국판 v0 한국어화: 한국 본체가 읽는 `LocalizedData/UsEnglish`의 세 묶음을 만든다.

- 한국 본체(언어 7)에서 미국판은 빌드에 박힌 지역 ｢Us｣와 본체 언어로 폴더를 고르고, 언어 1·2·5가 아니면 UsEnglish(코드 0x21)를 쓴다
  (0x100C38, 언어는 본체 설정 블록 0xA0002 — docs/MARIO_PHOTO.md 3절). 그래서 코드 패치 없이 그 자리의 파일만 바꾼다.
- 묶음은 Yaz0로 압축한 NARC(`k3ee/narc.py`). 문구는 MSBT, 글꼴은 문구에 쓰인 글자만 담은 부분 글꼴(bcfnt) 셋이다.
- 한글 글리프는 한국 본체의 공유 글꼴(cbf_ko-Hang-KR, 닌텐도 CDN 0004009B00014202)을 키워 만든다. 원래 글리프는 그대로 둔다.
  MessageFont14·18(A4)은 공유 글꼴과 같은 서체라 라틴 대문자 높이로 배율을 재고, MarioFont32(LA4: 흰 획 L + 검은 테두리 A)는
  획을 1화소 굵게 하고 원래 글자와 같은 두께의 테두리를 두른다.
"""
from __future__ import annotations

import json
from pathlib import Path
from statistics import median

from PIL import Image, ImageFilter

from . import bcfnt, narc
from .lz import decompress as unlz
from .msbt import patch_msbt
from .paths import EXTRACTED, ROOT
from .sarc import yaz0_compress, yaz0_decompress

MODULE = ROOT / "modules" / "mario-photo"
LANG_DIR = "LocalizedData/UsEnglish"
SYSTEM_FONT = EXTRACTED / "common" / "0004009B00014202_v1024" / "romfs" / "cbf_ko-Hang-KR.bcfnt.lz"

# 레이블이 어느 글꼴로 그려지는가(레이아웃 LayoutData/*.szs의 글 칸 → 글꼴, workspace/build/mario-photo/clyt_panes.py로 확인).
# SD 카드 오류 문구(SDCard_*)는 그려지는 자리를 찾지 못해 두 문구 글꼴에 다 넣는다.
FONT_OF = {
    "MarioFont32.bcfnt": ["CameraMenu_Button1", "CameraMenu_Button2", "CameraMenu_Guide1", "TitleLogo_Start",
                          "WindowCountdown_Time", "CameraMenu_Hold", "CameraMenu_Release"],
    "MessageFont14.bcfnt": ["CameraMenu_Guidance", "CameraMenu_Home", "GuideCamera_OutCam", "GuideCamera_InCam",
                            "TitleLogo_Nintendo", "TitleStart_Home", "WindowConfirm_Message", "SDCard_03", "SDCard_04", "SDCard_06"],
    "MessageFont18.bcfnt": ["GuideDistance_Guide", "GuidePlay_Guide", "WindowConfirm_ButtonL", "WindowConfirm_ButtonR",
                            "WindowCountdown_Button", "WindowRestBreak_Button", "WindowRestBreak_Message",
                            "SDCard_03", "SDCard_04", "SDCard_06"],
}
CAPS = "ABCDEGHKMNOPRST"          # 배율을 잴 라틴 대문자(있는 것만 쓴다)


def translations() -> dict[str, dict[str, dict[str, str]]]:
    data = json.loads((MODULE / "strings" / "messages.json").read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def all_labels(table=None) -> dict[str, str]:
    table = table or translations()
    return {label: text for bundle in table.values() for msbt in bundle.values() for label, text in msbt.items()}


def _bundle(path: Path) -> dict[str, bytes]:
    return narc.read(yaz0_decompress(path.read_bytes()))


def _pack(files: dict[str, bytes]) -> bytes:
    return yaz0_compress(narc.write(files))


# 글꼴 ---------------------------------------------------------------------------------------------------------

def _plane(font: bcfnt.Font, code: int, channel: int) -> Image.Image:
    image = Image.new("L", (font.tglp["cell_width"], font.tglp["cell_height"]))
    image.putdata([pixel[channel] * 17 for row in font.glyph(font.cmap[code]) for pixel in row])
    return image


def _cap_scale(font: bcfnt.Font, system: bcfnt.Font, channel: int) -> float:
    for sample in (CAPS, "日田口日本語写真本文"):
        ratios = []
        for code in map(ord, sample):
            if code in font.cmap and code in system.cmap:
                a, b = _plane(font, code, channel).getbbox(), _plane(system, code, 1).getbbox()
                if a and b:
                    ratios.append((a[3] - a[1]) / (b[3] - b[1]))
        if len(ratios) >= 3:
            return median(ratios)
    # 일본판의 일부 글꼴은 일본어 기호만 담으므로 셀 높이 비율을 쓴다.
    return font.tglp["cell_height"] / system.tglp["cell_height"]


def _outline_radius(font: bcfnt.Font) -> int:
    for sample in (CAPS, "日田口日本語写真本文"):
        radii = []
        for code in map(ord, sample):
            if code in font.cmap:
                fill, edge = _plane(font, code, 0).getbbox(), _plane(font, code, 1).getbbox()
                if fill and edge:
                    radii.append(fill[0] - edge[0])
        if radii:
            return round(median(radii))
    # 테두리 글꼴에 기호만 있을 때는 실제 글리프의 두 채널을 비교한다.
    radii = []
    for code in font.cmap:
        fill, edge = _plane(font, code, 0).getbbox(), _plane(font, code, 1).getbbox()
        if fill and edge:
            radii.append(fill[0] - edge[0])
    return round(median(radii)) if radii else 0


def _grow(image: Image.Image, radius: int) -> Image.Image:
    return image.filter(ImageFilter.MaxFilter(2 * radius + 1)) if radius > 0 else image


def synthesize(font: bcfnt.Font, system: bcfnt.Font, code: int, scale: float, radius: int, bold: int):
    """공유 글꼴 글리프를 scale배 해 셀에 놓는다(기준선을 맞춘다). LA4면 L = 획(굵게 bold), A = 획을 radius만큼 부풀린 테두리."""
    t, s = font.tglp, system.tglp
    source = _plane(system, code, 1)
    size = (max(1, round(source.width * scale)), max(1, round(source.height * scale)))
    big = source.resize((size[0] * 4, size[1] * 4), Image.BICUBIC).point(lambda v: max(0, min(255, (v - 128) * 3 + 128)))
    scaled = big.resize(size, Image.LANCZOS)
    pad = radius + bold
    top = round(t["baseline"] - s["baseline"] * scale)
    box = source.getbbox()
    if box:                                          # 셀 아래로 넘치면 넘친 만큼 올린다(기준선 아래 셀이 3화소뿐인 MarioFont32)
        top -= max(0, top + round(box[3] * scale) + pad - t["cell_height"])
    fill = Image.new("L", (t["cell_width"], t["cell_height"]))
    fill.paste(scaled, (pad, top))
    fill = _grow(fill, bold)
    left, glyph, char = system.widths[system.cmap[code]]
    if t["format"] == bcfnt.LA4:
        edge = _grow(fill, radius)
        lum, alpha = fill.tobytes(), edge.tobytes()
        image = [[((lum[y * fill.width + x] + 8) // 17, (alpha[y * fill.width + x] + 8) // 17) for x in range(fill.width)]
                 for y in range(fill.height)]
    else:
        alpha = fill.tobytes()
        image = [[(15, (alpha[y * fill.width + x] + 8) // 17) for x in range(fill.width)] for y in range(fill.height)]
    glyph_width = min(t["cell_width"], round(glyph * scale) + 2 * pad)
    metrics = (round(left * scale) - pad, glyph_width, round(char * scale) + bold)
    return image, metrics


def fit_scale(font: bcfnt.Font, system: bcfnt.Font, scale: float, pad: int, codes) -> float:
    """만들 글자가 셀(위·아래·옆)을 넘지 않는 가장 큰 배율(scale 이하)."""
    t, s = font.tglp, system.tglp
    best = scale
    for code in codes:
        box = _plane(system, code, 1).getbbox()
        if not box:
            continue
        x0, y0, x1, y1 = box
        best = min(best, (t["cell_height"] - 2 * pad) / (y1 - y0))       # 높이: 글자 + 위아래 테두리 ≤ 셀 높이
        if y0 < s["baseline"]:                                           # 위: 기준선에 맞춰 놓았을 때 셀 위로 나가지 않게
            best = min(best, (t["baseline"] - pad) / (s["baseline"] - y0))
        best = min(best, (t["cell_width"] - 2 * pad) / x1)               # 옆: pad + x1·k + pad ≤ 셀 폭
    return best


def extend_font(data: bytes, system: bcfnt.Font, wanted: set[int]) -> tuple[bytes, dict]:
    font = bcfnt.parse(data)
    missing = sorted(c for c in wanted if c not in font.cmap)
    unavailable = [c for c in missing if c not in system.cmap]
    make = [c for c in missing if c in system.cmap]
    glyphs = [(code, font.glyph(index), font.widths[index]) for code, index in sorted(font.cmap.items(), key=lambda kv: kv[1])]
    outlined = font.tglp["format"] == bcfnt.LA4
    channel = 0 if outlined else 1
    radius = _outline_radius(font) if outlined else 0
    bold = 1 if outlined else 0
    scale = fit_scale(font, system, _cap_scale(font, system, channel), radius + bold, make)
    for code in make:
        glyphs.append((code, *synthesize(font, system, code, scale, radius, bold)))
    report = {"original": len(font.cmap), "added": len(make), "unavailable": "".join(map(chr, unavailable)),
              "scale": round(scale, 3), "radius": radius}
    return bcfnt.build(font, glyphs), report


def system_font() -> bcfnt.Font:
    return bcfnt.parse(unlz(SYSTEM_FONT.read_bytes()))


def font_bundle(original: bytes, table=None, font_of=None) -> tuple[bytes, dict]:
    """font_of: 글꼴 → 그 글꼴로 그리는 레이블(기본은 미국판 레이아웃의 FONT_OF)."""
    labels = all_labels(table)
    files = narc.read(yaz0_decompress(original))
    system = system_font()
    report = {}
    for name, members in (font_of or FONT_OF).items():
        wanted = {ord(ch) for label in members for ch in labels[label] if ch not in "\n"}
        files[name], report[name] = extend_font(files[name], system, wanted)
    return _pack(files), report


# 문구 ---------------------------------------------------------------------------------------------------------

def message_bundle(original: bytes, changes: dict[str, dict[str, str]]) -> bytes:
    files = narc.read(yaz0_decompress(original))
    unknown = sorted(set(changes) - set(files))
    if unknown:
        raise KeyError(f"묶음에 없는 MSBT: {unknown}")
    for name, labels in changes.items():
        files[name] = patch_msbt(files[name], labels)
    return _pack(files)


def _localized_files(romfs: Path, language: str, *, font: bytes | None = None) -> dict[str, bytes]:
    table = translations()
    base = romfs / language
    out = {f"{language}/MessageData/{bundle}.szs": message_bundle((base / "MessageData" / f"{bundle}.szs").read_bytes(), changes)
           for bundle, changes in table.items()}
    if font is None:
        font, _ = font_bundle((base / "LayoutData" / "Font.szs").read_bytes(), table)
    out[f"{language}/LayoutData/Font.szs"] = font
    return out


def romfs_files(romfs: Path) -> dict[str, bytes]:
    """미국판 RomFS 교체 파일."""
    out = _localized_files(romfs, LANG_DIR)
    # 시작 화면 제목 그림(공용 레이아웃 묶음, Im_Title 한 장만 한국어 — k3ee/mario_photo_title.py, docs/MARIO_PHOTO.md 8절)
    from .mario_photo_title import title_logo_szs
    out["LayoutData/TitleLogo.szs"] = title_logo_szs((romfs / "LayoutData" / "TitleLogo.szs").read_bytes())
    return out


def romfs_files_jpn(romfs: Path) -> dict[str, bytes]:
    """일본판의 언어 폴더와 타이틀 레이아웃에 한국어를 넣는다."""
    from .build import find_extracted, module_meta

    meta = module_meta(MODULE)
    us = find_extracted(meta["title_id"], meta["version"]) / "romfs"
    reference = romfs_files(us)
    path = "LayoutData/TitleLogo.szs"
    # 번역으로 모두 덮는 메시지의 글꼴과 타이틀 애니메이션을 기존 한국어판과 맞춘다.
    # 다만 같은 글 칸의 글꼴이 판마다 다르다: 일본판 레이아웃은 저장 확인 문구와 안쪽·바깥쪽 카메라 안내를 MessageFont18로 그린다
    # (미국판은 MessageFont14). 미국판 글꼴을 그대로 넣으면 그 글자가 빠져 ｢DS 카 에 / 저장 습니｣로 나온다(docs/TESTING.md T107).
    # 그래서 미국판의 글자에, 이 판이 실제로 쓰는 레이아웃(제목 화면은 위에서 바꾼 것)에서 읽은 글꼴별 글자를 더한다.
    placed = fonts_by_layout(lambda name: reference[path] if name == "TitleLogo" else (romfs / "LayoutData" / f"{name}.szs").read_bytes())
    if set(placed) - set(FONT_OF):
        raise ValueError(f"일본판 레이아웃이 모르는 글꼴을 쓴다: {sorted(set(placed) - set(FONT_OF))}")
    font_of = {name: sorted(set(labels) | set(placed.get(name, ()))) for name, labels in FONT_OF.items()}
    font, _ = font_bundle((us / LANG_DIR / "LayoutData" / "Font.szs").read_bytes(), font_of=font_of)
    out = {}
    for language in ("LocalizedData/JpJapanese", LANG_DIR):
        out.update(_localized_files(romfs, language, font=font))
    out[path] = reference[path]
    return out


# 글 칸 ----------------------------------------------------------------------------------------------------------
# 레이블 → (레이아웃 묶음, 글 칸). 같은 칸에 번갈아 들어가는 문구(잡기/놓기)도 적는다.
PANE_OF = {
    "CameraMenu_Button1": ("CameraMenu", "MsgButton1"), "CameraMenu_Hold": ("CameraMenu", "MsgButton1"),
    "CameraMenu_Release": ("CameraMenu", "MsgButton1"), "CameraMenu_Button2": ("CameraMenu", "MsgButton2"),
    "CameraMenu_Guide1": ("CameraMenu", "TxtGuide"), "CameraMenu_Guidance": ("CameraMenu", "TxtGuidance"),
    "CameraMenu_Home": ("CameraMenu", "TxtHomeButton"), "GuideCamera_InCam": ("GuideCamera", "TxtInCamera"),
    "GuideCamera_OutCam": ("GuideCamera", "TxtOutCamera"), "GuideDistance_Guide": ("GuideDistance", "TxtGuide"),
    "GuidePlay_Guide": ("GuidePlay", "TxtGuide"), "TitleLogo_Start": ("TitleLogo", "TxtStartR"),
    "TitleLogo_Nintendo": ("TitleLogo", "TxtNintendo"), "TitleStart_Home": ("TitleStart", "TxtHomeButton"),
    "WindowConfirm_Message": ("WindowConfirm", "TxtMessage"), "WindowConfirm_ButtonL": ("WindowConfirm", "MsgButtonL"),
    "WindowConfirm_ButtonR": ("WindowConfirm", "MsgButtonR"), "WindowCountdown_Time": ("WindowCountdown", "TxtTime"),
    "WindowCountdown_Button": ("WindowCountdown", "MsgButton"), "WindowRestBreak_Message": ("WindowRestBreak", "TxtMessage"),
    "WindowRestBreak_Button": ("WindowRestBreak", "MsgButton"),
}


def text_boxes(layout_szs: bytes) -> dict[str, dict]:
    """레이아웃 묶음의 글 칸(txt1): 이름 → {w, h, font, fsize, ls}. CLYT 판 머리는 0x0C 이름, 0x44 크기, txt1은 0x52 글꼴 번호,
    0x64 글꼴 크기 xy, 0x70 줄 간격."""
    import struct

    out = {}
    for name, blob in narc.read(yaz0_decompress(layout_szs)).items():
        if not name.endswith(".bclyt"):
            continue
        pos, fonts = struct.unpack_from("<H", blob, 6)[0], []
        for _ in range(struct.unpack_from("<H", blob, 0x10)[0]):
            magic, size = struct.unpack_from("<4sI", blob, pos)
            raw = blob[pos:pos + size]
            if magic == b"fnl1":
                for i in range(struct.unpack_from("<I", raw, 8)[0]):
                    off = struct.unpack_from("<I", raw, 12 + 4 * i)[0]
                    fonts.append(raw[12 + off:].split(b"\0")[0].decode())
            elif magic == b"txt1":
                pane = raw[0x0C:0x1C].split(b"\0")[0].decode("latin1")
                w, h = struct.unpack_from("<ff", raw, 0x44)
                fw, fh = struct.unpack_from("<ff", raw, 0x64)
                out[pane] = {"w": w, "h": h, "font": fonts[struct.unpack_from("<H", raw, 0x52)[0]], "fsize": (fw, fh),
                             "ls": struct.unpack_from("<f", raw, 0x70)[0]}
            pos += size
    return out


def fonts_by_layout(read_layout) -> dict[str, list[str]]:
    """글꼴 → 그 글꼴로 그리는 레이블. 그 판의 레이아웃 글 칸에서 읽는다(read_layout(이름) = LayoutData/<이름>.szs의 내용).
    그려지는 자리를 모르는 레이블(SDCard_*)은 들어 있지 않다."""
    boxes, out = {}, {}
    for label, (layout, pane) in PANE_OF.items():
        if layout not in boxes:
            boxes[layout] = text_boxes(read_layout(layout))
        out.setdefault(boxes[layout][pane]["font"], []).append(label)
    return out


def line_width(font: bcfnt.Font, line: str, fsize_w: float, system: bcfnt.Font | None = None) -> float:
    """한 줄의 폭(레이아웃 단위). 글꼴에 없는 글자(버튼 그림 등)는 공유 글꼴 폭을 같은 배율로 쓴다."""
    scale = fsize_w / font.finf["width"]
    total = 0
    for ch in line:
        code = ord(ch)
        if code in font.cmap:
            total += font.widths[font.cmap[code]][2]
        elif system is not None and code in system.cmap:
            total += system.widths[system.cmap[code]][2] * font.finf["height"] / system.finf["height"]
    return total * scale
