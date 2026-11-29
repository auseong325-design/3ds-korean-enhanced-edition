"""닌텐도 존 뷰어(일본판 0004001000020B00 v1034)의 한국어 본편 CIA.

LayeredFS로는 HOME 메뉴가 보는 ExeFS(배너·아이콘)를 못 바꾼다. 그래서 닌텐도 CDN 원본 CIA를 풀어
- 배너(CBMD)의 공통 모델 텍스처 `JPN_JP`(｢ニンテンドーゾーン｣ 글자, 256×32 ETC1A4)를 ｢닌텐도 존｣으로 다시 그리고,
- 아이콘(SMDH)의 한국어 칸(7)에 이름을 넣고 지역 비트에 한국(0x20)을 더하고,
- RomFS에 modules/nintendo-zone의 교체 파일(문구·그림)을 미리 넣어
같은 타이틀 ID의 자작 CIA(버전을 하나 올림)를 만든다. 실행 코드(.code)와 확장 헤더는 원본 바이트 그대로다.
NCCH는 원본처럼 암호화한다(NAND 타이틀의 NoCrypto NCCH는 Process9 버그로 ExeFS를 못 읽는다 — plaza_cia.encrypt_ncch_like).
닌텐도 파일이 들어 있으므로 배포물이 아니다(시험용, Flipnote 업데이트 CIA와 같은 처지). 배포는 LayeredFS 모듈이다.
"""

from __future__ import annotations

import shutil
import struct
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from .cgfx import textures
from .ctrtex import decode, encode
from .lz import compress, decompress
from .paths import ROOT

LOGO_TEXTURE = "JPN_JP"
KOREAN_NAME = ("닌텐도 존", "닌텐도 존", "Nintendo")         # 짧은 이름, 긴 이름, 발매원
SMDH_TITLE = 0x8
SMDH_REGION = 0x2018
KOREAN_SLOT = 7
REGION_KOREA = 0x20
# 1034 → 1036. 1035는 NCCH를 NoCrypto로 만들어 실기에서 배너가 안 뜨고 실행 때 loader가 멈춘 빌드(2026-11-29)다.
# 이미 그것을 설치한 본체에서 HOME 메뉴가 아이콘·배너를 다시 읽도록 버전을 하나 더 올린다.
VERSION_STEP = 2


# ── 배너 ──────────────────────────────────────────────────────────────

def read_cbmd(data: bytes) -> tuple[list[int], int]:
    """(CGFX 위치 14개: 공통 + 지역 13, CWAV 위치)."""
    if data[:4] != b"CBMD":
        raise ValueError("CBMD가 아니다")
    offsets = list(struct.unpack_from("<14I", data, 0x8))
    cwav = struct.unpack_from("<I", data, 0x84)[0]
    if data[cwav:cwav + 4] != b"CWAV":
        raise ValueError("CBMD의 CWAV 위치가 맞지 않는다")
    return offsets, cwav


def draw_logo(size: tuple[int, int], original: Image.Image) -> Image.Image:
    """원본처럼 회색 글자 + 흰 테두리로 ｢닌텐도 존｣(RGBA, 화면 방향)."""
    from .badge_pics import font

    w, h = size
    bbox = original.getchannel("A").getbbox() or (0, 0, w, h)
    scale = 4
    box_w, box_h = (bbox[2] - bbox[0]) * scale, (bbox[3] - bbox[1]) * scale
    stroke = 2 * scale
    f = font(int(box_h * 1.05), weight=700)
    probe = Image.new("L", (box_w * 3, box_h * 3), 0)
    ImageDraw.Draw(probe).text((stroke, stroke), KOREAN_NAME[0], font=f, fill=255)
    glyph = probe.crop(probe.getbbox())
    target_h = box_h - 2 * stroke
    glyph = glyph.resize((max(1, round(glyph.width * target_h / glyph.height)), target_h), Image.LANCZOS)
    if glyph.width > box_w - 2 * stroke:
        glyph = glyph.resize((box_w - 2 * stroke, target_h), Image.LANCZOS)
    fill = Image.new("L", (w * scale, h * scale), 0)
    x = bbox[0] * scale + (box_w - glyph.width) // 2
    y = bbox[1] * scale + (box_h - glyph.height) // 2
    fill.paste(glyph, (x, y))
    outline = fill.filter(ImageFilter.MaxFilter(2 * stroke + 1))
    gray = tuple(round(c) for c in _ink_color(original))
    big = Image.new("RGBA", fill.size, (255, 255, 255, 0))
    big.paste(Image.new("RGBA", fill.size, (255, 255, 255, 255)), (0, 0), outline)
    big.paste(Image.new("RGBA", fill.size, (*gray, 255)), (0, 0), fill)
    return big.resize(size, Image.LANCZOS)


def _ink_color(img: Image.Image) -> tuple[float, float, float]:
    """원본 글자색: 불투명하고 어두운 화소들의 평균."""
    px = [p for p in img.convert("RGBA").getdata() if p[3] > 200 and sum(p[:3]) < 450]
    if not px:
        return (80.0, 80.0, 80.0)
    return tuple(sum(p[i] for p in px) / len(px) for i in range(3))


def localize_banner(data: bytes) -> tuple[bytes, Image.Image, Image.Image]:
    """(새 CBMD, 원본 로고, 새 로고). 공통 모델의 텍스처만 바꾸고, 지역 모델·CWAV는 그대로 옮긴다."""
    offsets, cwav = read_cbmd(data)
    common_end = min(o for o in offsets[1:] if o) if any(offsets[1:]) else cwav
    common = decompress(data[offsets[0]:common_end])
    width, height, fmt, at, size = textures(common)[LOGO_TEXTURE]
    original = decode(common[at:at + size], width, height, fmt).transpose(Image.FLIP_TOP_BOTTOM)
    logo = draw_logo((width, height), original)
    raw = encode(logo.transpose(Image.FLIP_TOP_BOTTOM), fmt)
    if len(raw) != size:
        raise ValueError("로고 텍스처 크기가 다르다")
    new_common = bytearray(common)
    new_common[at:at + size] = raw
    packed = compress(bytes(new_common))

    head = bytearray(data[:offsets[0]])
    body = bytearray(packed)
    shift = len(packed) - (common_end - offsets[0])
    new_offsets = [offsets[0]] + [o + shift if o else 0 for o in offsets[1:]]
    body += data[common_end:cwav]                                # 지역 모델들(상대 배치 그대로)
    out = head + body
    pad = (-len(out)) % 0x20                                     # 원본 CWAV는 0x20 정렬 자리에 있다
    out += bytes(pad)
    new_cwav = len(out)
    out += data[cwav:]
    struct.pack_into("<14I", out, 0x8, *new_offsets)
    struct.pack_into("<I", out, 0x84, new_cwav)
    read_cbmd(bytes(out))
    return bytes(out), original, logo


# ── 아이콘(SMDH) ──────────────────────────────────────────────────────

def localize_smdh(data: bytes) -> bytes:
    if data[:4] != b"SMDH":
        raise ValueError("SMDH가 아니다")
    out = bytearray(data)
    at = SMDH_TITLE + KOREAN_SLOT * 0x200
    for value, offset, length in ((KOREAN_NAME[0], 0, 0x80), (KOREAN_NAME[1], 0x80, 0x100), (KOREAN_NAME[2], 0x180, 0x80)):
        raw = value.encode("utf-16-le")
        if len(raw) >= length:
            raise ValueError(f"SMDH 글자가 길다: {value}")
        out[at + offset:at + offset + length] = raw + bytes(length - len(raw))
    region = struct.unpack_from("<I", out, SMDH_REGION)[0]
    struct.pack_into("<I", out, SMDH_REGION, region | REGION_KOREA)
    return bytes(out)


# ── ExeFS ─────────────────────────────────────────────────────────────

def read_exefs(data: bytes) -> list[tuple[str, bytes]]:
    files = []
    for i in range(10):
        name, offset, size = struct.unpack_from("<8sII", data, i * 0x10)
        name = name.rstrip(b"\0").decode("ascii")
        if name:
            files.append((name, data[0x200 + offset:0x200 + offset + size]))
    return files


# ── CIA ───────────────────────────────────────────────────────────────

def build_cia(source_cia: Path, romfs_files: dict[str, bytes], out: Path, work: Path) -> dict:
    """닌텐도 CDN 원본 CIA → 한국어 자작 CIA."""
    import subprocess

    from .plaza_cia import (TMD_VERSION, assemble_ncch, build_exefs, build_romfs, encrypt_ncch_like, ncch_parts,
                            raw_ncch_header, read_cia, retitle, set_content, tmd_chunks, write_cia)

    tool = ROOT / "tools/3dstool/3dstool.exe"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    certs, ticket, tmd, apps = read_cia(source_cia, work / "apps")
    if sorted(apps) != [0]:
        raise ValueError(f"콘텐츠가 0번 하나가 아니다: {sorted(apps)}")
    parts = ncch_parts(tool, apps[0], work / "parts")

    exefs = read_exefs(parts["exefs"].read_bytes())
    names = [n for n, _ in exefs]
    if not {"banner", "icon", ".code"} <= set(names):
        raise ValueError(f"ExeFS 파일이 예상과 다르다: {names}")
    changed = {}
    new_files = []
    for name, data in exefs:
        if name == "banner":
            data, original_logo, new_logo = localize_banner(data)
            changed["banner"] = len(data)
        elif name == "icon":
            data = localize_smdh(data)
            changed["icon"] = len(data)
        new_files.append((name, data))
    parts["exefs"].write_bytes(build_exefs(new_files))

    tree = work / "romfs"
    subprocess.run([str(tool), "-xvtf", "romfs", str(parts["romfs"]), "--romfs-dir", str(tree)], check=True, capture_output=True)
    for rel, data in romfs_files.items():
        path = tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    build_romfs(tool, tree, parts["romfs"])

    program = work / "program.cxi"
    assemble_ncch(tool, "cxi", program, parts)
    # NAND에 설치되는 타이틀이라 NoCrypto로 두면 Process9이 ExeFS 파일을 못 읽는다(배너 안 뜸, loader 멈춤 — 실기 2026-11-29).
    # 원본과 같은 플래그·키Y·카운터로 다시 암호화한다(plaza_cia.encrypt_ncch_like).
    program.write_bytes(encrypt_ncch_like(program.read_bytes(), raw_ncch_header(source_cia)))
    version = struct.unpack_from(">H", tmd, TMD_VERSION)[0] + VERSION_STEP
    title_id = struct.unpack_from(">Q", tmd, 0x18C)[0]
    retitle(tmd, ticket, title_id, version)
    set_content(tmd, 0, program)
    report = write_cia(out, certs, bytes(ticket), bytes(tmd), {0: program})
    report.update({"exefs": changed, "romfs_files": len(romfs_files), "contents": [c["index"] for c in tmd_chunks(tmd)]})
    original_logo.save(out.with_name("logo-original.png"))
    new_logo.save(out.with_name("logo-korean.png"))
    shutil.rmtree(work)
    return report
