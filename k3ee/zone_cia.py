"""닌텐도 존 뷰어(일본판 0004001000020B00 v1034)의 한국어 본편 CIA.

LayeredFS로는 HOME 메뉴가 보는 ExeFS(배너·아이콘)를 못 바꾼다. 그래서 닌텐도 CDN 원본 CIA를 풀어
- 배너(CBMD)의 공통 모델 텍스처 `JPN_JP`(｢ニンテンドーゾーン｣ 글자, 256×32 ETC1A4)를 ｢닌텐도 존｣으로 다시 그리고 자막의 UV를 맞추고,
- 아이콘(SMDH)의 한국어 칸(7)에 이름을 넣고 지역 비트에 한국(0x20)을 더하고,
- RomFS에 modules/nintendo-zone의 교체 파일(문구·그림)을 미리 넣어
같은 타이틀 ID로 버전을 올린 자작 CIA를 만든다. 실행 코드(.code)와 확장 헤더는 원본 바이트 그대로다.
NCCH는 원본처럼 암호화한다(NAND 타이틀의 NoCrypto NCCH는 Process9 버그로 ExeFS를 못 읽는다 — plaza_cia.encrypt_ncch_like).
닌텐도 파일이 들어 있으므로 배포물이 아니다(시험용, Flipnote 업데이트 CIA와 같은 처지). 배포는 LayeredFS 모듈이다.
"""

from __future__ import annotations

import shutil
import struct
from pathlib import Path

from PIL import Image, ImageFilter

from .cgfx import textures
from .ctrtex import decode, encode
from .lz import compress, decompress
from .paths import ROOT
from .zone_logo import LOGO_TEXT, wordmark_mask

LOGO_TEXTURE = "JPN_JP"
# v1034 공통 CGFX의 JPN_JP1 메쉬. 붉은 정점 세 개는 자막에만 쓰이고,
# 다른 색의 정점은 JPN_JP 텍스처 오른쪽 끝도 참조해 영문 로고를 그린다.
WORDMARK_VERTICES = (0x30F84, 0x30FAC, 0x30FD4)
# 영문 로고가 함께 읽는 마지막 타일 열은 원본 그대로 둔다. 자막 삼각형의
# 최대 U는 약 1.244라서 8화소만 옮기면 원래 일본어 획까지 화면에 들어온다.
SHARED_EDGE = 8
WORDMARK_GUARD = 96
KOREAN_NAME = (LOGO_TEXT, LOGO_TEXT, "Nintendo")         # 짧은 이름, 긴 이름, 발매원
SMDH_TITLE = 0x8
SMDH_REGION = 0x2018
KOREAN_SLOT = 7
REGION_KOREA = 0x20
# 시험용 본편을 설치한 HOME 메뉴가 배너를 다시 읽도록 한다.
VERSION_STEP = 4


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
    """원본 글자의 오른쪽 끝과 아래쪽에 회색 글자와 흰 테두리를 그린다."""
    _, _, right, bottom = original.getchannel("A").getbbox()
    # HOME 모델의 축소율에 맞춰 24화소로 그리면 앱의 34화소 글자와 화면에서 높이가 같다.
    fill = wordmark_mask(size, height=24, right=right - WORDMARK_GUARD - 2, bottom=bottom - 3)
    outline = Image.new("RGBA", size, (255, 255, 255))
    outline.putalpha(fill.filter(ImageFilter.MaxFilter(5)))
    gray = tuple(round(c) for c in _ink_color(original))
    ink = Image.new("RGBA", size, gray)
    ink.putalpha(fill)
    logo = Image.alpha_composite(outline, ink)
    logo.paste((0, 0, 0, 0), mask=logo.getchannel("A").point(lambda a: 255 if a == 0 else 0))
    return logo


def _ink_color(img: Image.Image) -> tuple[float, float, float]:
    """원본 글자색: 불투명하고 어두운 화소들의 평균."""
    rgb = img.convert("RGBA")
    pixels = rgb.get_flattened_data() if hasattr(rgb, "get_flattened_data") else rgb.getdata()
    px = [p for p in pixels if p[3] > 200 and sum(p[:3]) < 450]
    if not px:
        return (80.0, 80.0, 80.0)
    return tuple(sum(p[i] for p in px) / len(px) for i in range(3))


def localize_banner(data: bytes) -> tuple[bytes, Image.Image, Image.Image]:
    """(새 CBMD, 원본 로고, 새 로고). 공통 모델의 자막 그림과 위치를 바꾼다."""
    offsets, cwav = read_cbmd(data)
    common_end = min(o for o in offsets[1:] if o) if any(offsets[1:]) else cwav
    common = decompress(data[offsets[0]:common_end])
    width, height, fmt, at, size = textures(common)[LOGO_TEXTURE]
    if (width, height, fmt, size) != (256, 32, "ETC1A4", 8192):
        raise ValueError("닌텐도 존 배너의 공통 텍스처 형식이 예상과 다르다")
    original = decode(common[at:at + size], width, height, fmt).transpose(Image.FLIP_TOP_BOTTOM)
    logo = draw_logo((width, height), original)
    raw = encode(logo.transpose(Image.FLIP_TOP_BOTTOM), fmt)
    if len(raw) != size:
        raise ValueError("로고 텍스처 크기가 다르다")
    new_common = bytearray(common)
    new_common[at:at + size] = raw
    # ETC1A4는 8×8 타일당 64바이트. RGB와 알파를 모두 원본으로 유지한다.
    for row in range(0, height, SHARED_EDGE):
        end = at + (row + SHARED_EDGE) * width
        new_common[end - 64:end] = common[end - 64:end]
    for vertex in WORDMARK_VERTICES:
        if new_common[vertex + 12:vertex + 16] != b"\xff\x00\x00\xff":
            raise ValueError("닌텐도 존 배너의 자막 정점이 예상과 다르다")
        uv = vertex + 16
        u, = struct.unpack_from("<f", new_common, uv)
        shifted = u - WORDMARK_GUARD / width
        if shifted * width >= width - SHARED_EDGE - 1:
            raise ValueError("닌텐도 존 자막이 영문 로고용 타일과 겹친다")
        struct.pack_into("<f", new_common, uv, shifted)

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
