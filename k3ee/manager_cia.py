"""통합 관리 앱의 설치형(CIA) 개발 빌드 (docs/MANAGER.md 10절).

3dsx와 **같은 ELF·같은 RomFS(패키지)**를 makerom(configs/tools.lock.json)으로 SD 응용 프로그램 NCCH에 담고, CIA로 묶는다.

- 타이틀 ID는 configs/titles.json의 `kind: homebrew` 항목에서만 읽는다(check_title_id가 겹침을 대조).
- 선언하는 것은 보통 응용 프로그램의 서비스와 SD 직접 접근뿐이다(apps/k3ee-manager/cia/k3ee.rsf). 타이틀 설치·삭제(am:net),
  네트워크(http·soc·ac), 다른 타이틀의 세이브 접근은 선언하지 않고, 앱이 설치형으로 실행되면 그 기능을 스스로 막는다(plat_3ds.c).
- 아이콘·이름(SMDH)은 이 모듈이 직접 그리고 쓴다. 배너는 없다(HOME 위 화면이 비어 보임).
- 로고는 HOME 메뉴가 실행 때 읽고 내용까지 확인하므로, makerom 내장 로고 대신 한국판 본체 설정(CDN 원본)의 로고를 그대로 쓴다(아래 로고 절).
- makerom의 CIA는 티켓 타이틀 키·티켓 ID·콘텐츠 ID를 무작위로 넣어 빌드마다 바이트가 달라진다. 콘텐츠(NCCH)는 그대로 두고
  이 세 값을 0으로, 서명 칸을 0으로 맞추고 TMD 해시를 다시 계산해 **같은 입력이면 같은 CIA**가 나오게 한다(normalize_cia).
  콘텐츠는 암호화하지 않으므로 타이틀 키는 쓰이지 않는다. 서명은 원래도 시험 키라 유효하지 않다(Luma의 서명 패치가 있는 본체용).
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
import subprocess
import tempfile
from pathlib import Path

from .paths import BUILD, CONFIGS, EXTRACTED, ROOT

APP = ROOT / "apps" / "k3ee-manager"
RSF = APP / "cia" / "k3ee.rsf"
MAKEROM = ROOT / "tools" / "makerom" / "makerom.exe"
CTRTOOL = ROOT / "tools" / "ctrtool" / "ctrtool.exe"
PRODUCT_CODE = "CTR-H-K3EE"

# 순정 NS(0x111454, docs/MANUAL.md)가 소매용 판단에서 빼는 고유 ID 구간. 소매 타이틀은 이 구간을 쓰지 않는다.
NON_RETAIL_UNIQUE = (0xF8000, 0xFEFFF)

SHORT_NAME = "k3ee 관리"                                  # 3dsx(Makefile APP_TITLE)와 같은 이름
LONG_NAME = "3DS 한국판 기능 복원 관리 (설치형)"            # HOME 위 화면 한 줄에 들어가는 길이(2026-11-30 화면 확인)
PUBLISHER = "3DS Korean Enhanced Edition"
ENGLISH_SHORT, ENGLISH_LONG = "k3ee manager", "3DS Korean Enhanced Edition manager (installed dev build)"
KOREAN_SLOT = 7                                            # SMDH 언어 칸: 0 일본어, 1 영어, …, 7 한국어
SMDH_FLAGS = 0x0001                                        # HOME 메뉴에 보임(다른 표시는 쓰지 않음)
SMDH_REGION_ALL = 0x7FFFFFFF


# ── 타이틀 ID ───────────────────────────────────────────────────────────

def title_entry() -> dict:
    catalog = json.loads((CONFIGS / "titles.json").read_text(encoding="utf-8"))
    found = [t for t in catalog["titles"] if t.get("kind") == "homebrew" and t["name"].startswith("k3ee manager")]
    if len(found) != 1:
        raise ValueError(f"titles.json에 관리 앱 설치형 항목이 {len(found)}개다")
    return found[0]


def unique_id(title_id: str) -> int:
    return (int(title_id[8:], 16) >> 8) & 0xFFFFF


def known_title_ids() -> dict[str, set[str]]:
    """이 PC에서 대조할 수 있는 타이틀 ID: titles.json, 소유자 NAND 사본·격리 에뮬레이터의 타이틀 폴더, 풀어 둔 원본·CDN 덤프."""
    catalog = json.loads((CONFIGS / "titles.json").read_text(encoding="utf-8"))
    out: dict[str, set[str]] = {"titles.json": {t["id"].upper() for t in catalog["titles"] if t.get("kind") != "homebrew"}}
    folders: set[str] = set()
    for root in (ROOT / "workspace/private/home-azahar/user", BUILD / "manager-azahar/user", BUILD / "plaza-azahar/user"):
        for title in root.rglob("title") if root.exists() else []:
            if not title.is_dir():
                continue
            for high in title.iterdir():
                for low in high.iterdir() if high.is_dir() else []:
                    if re.fullmatch(r"[0-9a-fA-F]{8}", high.name) and re.fullmatch(r"[0-9a-fA-F]{8}", low.name):
                        folders.add((high.name + low.name).upper())
    out["NAND·SD 사본"] = folders
    dumps: set[str] = set()
    for base in (EXTRACTED, ROOT / "workspace/dumps"):
        for path in base.rglob("*") if base.exists() else []:
            match = re.match(r"([0-9A-Fa-f]{16})", path.name)
            if match and path.is_dir():
                dumps.add(match.group(1).upper())
    out["풀어 둔 원본·덤프"] = dumps
    return out


def check_title_id(title_id: str, known: dict[str, set[str]] | None = None) -> dict:
    """응용 프로그램(00040000)·변형 0·고유 ID가 비소매 구간이고, 알려진 어느 타이틀과도 고유 ID가 겹치지 않는지. 문제가 있으면 ValueError."""
    title_id = title_id.upper()
    if len(title_id) != 16 or title_id[:8] != "00040000":
        raise ValueError(f"{title_id}: 응용 프로그램(00040000) 타이틀 ID가 아니다")
    low = int(title_id[8:], 16)
    uid = unique_id(title_id)
    if low & 0xF00000FF:
        raise ValueError(f"{title_id}: 변형·New 3DS 표시 비트가 0이 아니다")
    if not NON_RETAIL_UNIQUE[0] <= uid <= NON_RETAIL_UNIQUE[1]:
        raise ValueError(f"{title_id}: 고유 ID {uid:#x}가 비소매 구간 {NON_RETAIL_UNIQUE[0]:#x}~{NON_RETAIL_UNIQUE[1]:#x} 밖이다")
    known = known if known is not None else known_title_ids()
    for source, ids in known.items():
        # 같은 ID 자체(격리 에뮬레이터에 설치해 둔 이 앱)는 겹침이 아니다. 고유 ID가 같은 **다른** 타이틀만 본다
        clash = sorted(t for t in ids if t != title_id and unique_id(t) == uid)
        if clash:
            raise ValueError(f"{title_id}: {source}의 {clash}와 고유 ID가 겹친다")
    return {"unique_id": uid, "checked": {k: len(v) for k, v in known.items()}}


# ── 아이콘·SMDH ─────────────────────────────────────────────────────────

def icon_images():
    """48×48·24×24 아이콘: 파란 둥근 사각형에 흰 ｢한｣, 아래에 ｢k3ee｣. 이 프로젝트가 직접 그린다(Noto Sans KR)."""
    from PIL import Image, ImageDraw

    from .badge_pics import font

    def draw(size: int):
        scale = 4
        big = size * scale
        img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((0, 0, big - 1, big - 1), radius=big // 5, fill=(0x1C, 0x5C, 0xB8, 255))
        glyph = font(int(big * (0.62 if size >= 48 else 0.74)))
        box = d.textbbox((0, 0), "한", font=glyph)
        x = (big - (box[2] - box[0])) / 2 - box[0]
        y = (big * (0.40 if size >= 48 else 0.50)) - (box[3] + box[1]) / 2
        d.text((x, y), "한", font=glyph, fill=(255, 255, 255, 255))
        if size >= 48:
            small = font(int(big * 0.22), weight=700)
            box = d.textbbox((0, 0), "k3ee", font=small)
            d.text(((big - (box[2] - box[0])) / 2 - box[0], big * 0.88 - box[3]), "k3ee", font=small, fill=(0xFF, 0xE0, 0x6A, 255))
        out = img.resize((size, size), Image.LANCZOS)
        back = Image.new("RGBA", (size, size), (255, 255, 255, 255))   # HOME 아이콘은 알파가 없다: 흰 바탕에 합친다
        back.alpha_composite(out)
        return back.convert("RGB")

    return draw(48), draw(24)


def _morton(x: int, y: int) -> int:
    out = 0
    for bit in range(3):
        out |= ((x >> bit) & 1) << (2 * bit) | ((y >> bit) & 1) << (2 * bit + 1)
    return out


def rgb565_tiled(img) -> bytes:
    """8×8 타일(가로 순서), 타일 안은 Z 순서, RGB565 리틀 엔디언."""
    width, height = img.size
    px = img.load()
    out = bytearray(width * height * 2)
    for y in range(height):
        for x in range(width):
            r, g, b = px[x, y][:3]
            tile = (y // 8) * (width // 8) + x // 8
            at = (tile * 64 + _morton(x % 8, y % 8)) * 2
            struct.pack_into("<H", out, at, (r >> 3) << 11 | (g >> 2) << 5 | b >> 3)
    return bytes(out)


def smdh(large, small) -> bytes:
    out = bytearray(0x36C0)
    out[:4] = b"SMDH"
    for lang in range(16):
        short, long_, publisher = (SHORT_NAME, LONG_NAME, PUBLISHER) if lang == KOREAN_SLOT else (ENGLISH_SHORT, ENGLISH_LONG, PUBLISHER)
        at = 0x8 + lang * 0x200
        for text, offset, cap in ((short, 0, 0x80), (long_, 0x80, 0x100), (publisher, 0x180, 0x80)):
            raw = text.encode("utf-16-le")
            if len(raw) > cap - 2:
                raise ValueError(f"SMDH 글자가 길다: {text}")
            out[at + offset: at + offset + len(raw)] = raw
    struct.pack_into("<I", out, 0x2018, SMDH_REGION_ALL)
    struct.pack_into("<I", out, 0x2028, SMDH_FLAGS)
    out[0x2040:0x2040 + 0x480] = rgb565_tiled(small)
    out[0x24C0:0x24C0 + 0x1200] = rgb565_tiled(large)
    return bytes(out)


# ── 로고 ────────────────────────────────────────────────────────────────
# HOME 메뉴는 소프트를 켤 때 NCCH 로고를 읽고, 그 **내용**을 확인한다(격리 Azahar의 한국판 HOME v15361, 2026-11-30):
#  - 로고 없음 → HOME 메뉴 치명 오류(ERR CardRemoved, PID 0x10)
#  - 한국판 본체 설정 로고의 그림을 투명하게 바꾼 것, 픽셀 하나(A4 알파 1단계)만 바꾼 것 → HOME 메뉴 PANIC(svcBreak, LR 0x299F20)
#  - 같은 내용을 LZ11로 다시 압축만 한 것 → 정상 실행(압축 바이트가 아니라 풀린 내용을 본다)
# 그래서 이 프로젝트가 만든 로고는 순정 HOME에서 쓸 수 없고, 개발 빌드는 한국판 본체 설정(CDN 원본)의 로고를 바이트 그대로 쓴다.
# 이 로고는 모든 소매 소프트가 켜질 때 보이는 표준 시작 로고다. 그래서 설치형은 개발용으로만 두고 배포하지 않는다(소유자 결정, 2026-11-30, docs/MANAGER.md 10절).

def _mset_entry() -> dict:
    catalog = json.loads((CONFIGS / "titles.json").read_text(encoding="utf-8"))
    return next(t for t in catalog["titles"] if t["region"] == "kor" and t["name"] == "System Settings (mset)")


def korean_logo_source() -> bytes:
    """한국판 본체 설정 CDN 원본(workspace/dumps/nus)의 NCCH 로고 영역. 콘텐츠를 타이틀 키로 앞부분만 풀어 읽는다(boot9 필요)."""
    from pyctr.crypto import CryptoEngine, Keyslot

    from .cia import parse_tmd_chunks
    from .paths import ensure_boot9
    entry = _mset_entry()
    folder = ROOT / "workspace/dumps/nus" / f"{entry['id']}_v{entry['latest']}"
    tmd = (folder / "tmd").read_bytes()
    chunk = next(c for c in parse_tmd_chunks(tmd) if c["index"] == 0)
    ensure_boot9()
    crypto = CryptoEngine()
    crypto.load_from_ticket((folder / "cetk").read_bytes()[:0x350])
    raw = (folder / f"{chunk['id']:08x}").read_bytes()
    head = crypto.create_cbc_cipher(Keyslot.DecryptedTitlekey, bytes(16)).decrypt(raw[:0x200])
    if head[0x100:0x104] != b"NCCH":
        raise ValueError("본체 설정 콘텐츠 0을 풀지 못했다")
    offset, size = (v * 0x200 for v in struct.unpack_from("<II", head, 0x198))
    plain = crypto.create_cbc_cipher(Keyslot.DecryptedTitlekey, bytes(16)).decrypt(raw[:offset + size])
    logo = plain[offset:offset + size]
    if hashlib.sha256(logo).digest() != plain[0x100 + 0x30: 0x100 + 0x50]:
        raise ValueError("본체 설정 로고의 해시가 NCCH 머리와 다르다")
    return logo


# ── CIA 정리 ────────────────────────────────────────────────────────────

def _align64(n: int) -> int:
    return (n + 63) & ~63


def cia_sections(data: bytes) -> dict:
    hsize, _type, _ver, cert_len, tik_len, tmd_len, meta_len, content_len = struct.unpack_from("<IHHIIIIQ", data, 0)
    pos = _align64(hsize)
    cert, pos = pos, _align64(pos + cert_len)
    tik, pos = pos, _align64(pos + tik_len)
    tmd, pos = pos, _align64(pos + tmd_len)
    return {"cert": (cert, cert_len), "ticket": (tik, tik_len), "tmd": (tmd, tmd_len), "content": (pos, content_len),
            "meta_len": meta_len}


def normalize_cia(data: bytes) -> bytes:
    """makerom이 무작위로 넣는 값(티켓 타이틀 키·티켓 ID, 콘텐츠 ID)과 서명을 0으로 맞추고 TMD 해시를 다시 계산한다."""
    out = bytearray(data)
    s = cia_sections(data)
    tik, _ = s["ticket"]
    tmd, tmd_len = s["tmd"]
    if struct.unpack_from(">I", out, tik)[0] != 0x10004 or struct.unpack_from(">I", out, tmd)[0] != 0x10004:
        raise ValueError("티켓·TMD 서명 형식이 RSA-2048(0x10004)이 아니다")
    out[tik + 4: tik + 0x104] = bytes(0x100)                  # 서명
    out[tik + 0x140 + 0x7F: tik + 0x140 + 0x8F] = bytes(16)   # 암호화된 타이틀 키(콘텐츠는 암호화하지 않으므로 쓰이지 않음)
    out[tik + 0x140 + 0x90: tik + 0x140 + 0x98] = bytes(8)    # 티켓 ID
    out[tmd + 4: tmd + 0x104] = bytes(0x100)
    count = struct.unpack_from(">H", out, tmd + 0x140 + 0x9E)[0]
    chunks = tmd + 0xB04
    for i in range(count):
        struct.pack_into(">I", out, chunks + 0x30 * i, i)     # 콘텐츠 ID = 인덱스(0부터)
    struct.pack_into(">HH", out, tmd + 0x204, 0, count)       # 콘텐츠 정보 0번이 모든 청크를 덮는다
    out[tmd + 0x208: tmd + 0x228] = hashlib.sha256(out[chunks: chunks + 0x30 * count]).digest()
    for i in range(1, 64):
        out[tmd + 0x204 + 0x24 * i: tmd + 0x204 + 0x24 * (i + 1)] = bytes(0x24)
    out[tmd + 0x1E4: tmd + 0x204] = hashlib.sha256(out[tmd + 0x204: tmd + 0x204 + 0x24 * 64]).digest()
    if tmd + 0xB04 + 0x30 * count > tmd + tmd_len:
        raise ValueError("TMD 길이가 청크 수와 맞지 않는다")
    return bytes(out)


# ── 빌드 ────────────────────────────────────────────────────────────────

def _run(args: list[str], cwd: Path) -> None:
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode != 0 or "[RESULT] Failed" in done.stdout:
        raise RuntimeError(f"{Path(args[0]).name} 실패:\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}")


def build_cia(elf: Path, romfs_dir: Path, out_dir: Path, version: int = 0) -> dict:
    """`elf`와 `romfs_dir`로 CXI·CIA를 `out_dir`에 만든다(k3ee-manager.cxi, k3ee-manager.cia, k3ee-manager.smdh). 요약을 돌려준다."""
    entry = title_entry()
    check = check_title_id(entry["id"])
    out_dir.mkdir(parents=True, exist_ok=True)
    large, small = icon_images()
    icon = smdh(large, small)
    (out_dir / "k3ee-manager.smdh").write_bytes(icon)
    logo = korean_logo_source()
    (out_dir / "k3ee-manager.logo").write_bytes(logo)
    large.save(out_dir / "icon48.png")
    small.save(out_dir / "icon24.png")
    defines = [f"-DUNIQUE_ID={check['unique_id']:#07x}", f"-DROMFS={romfs_dir.resolve()}"]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "icon.smdh").write_bytes(icon)
        (work / "logo.bin").write_bytes(logo)
        common = ["-rsf", str(RSF), "-target", "t", "-elf", str(elf.resolve()), "-icon", "icon.smdh", "-logo", "logo.bin", *defines]
        _run([str(MAKEROM), "-f", "ncch", "-o", "app.cxi", *common], work)
        _run([str(MAKEROM), "-f", "cia", "-o", "raw.cia", "-ver", str(version), *common], work)
        cxi = (work / "app.cxi").read_bytes()
        raw = (work / "raw.cia").read_bytes()
    start, length = cia_sections(raw)["content"]
    if raw[start:start + length] != cxi:
        raise RuntimeError("makerom CIA의 콘텐츠가 같은 설정의 CXI와 다르다")
    cia = normalize_cia(raw)
    (out_dir / "k3ee-manager.cxi").write_bytes(cxi)
    (out_dir / "k3ee-manager.cia").write_bytes(cia)
    return {"title_id": entry["id"], "unique_id": f"{check['unique_id']:#x}", "checked": check["checked"], "version": version,
            "cia": hashlib.sha256(cia).hexdigest(), "cia_size": len(cia), "cxi": hashlib.sha256(cxi).hexdigest(),
            "smdh": hashlib.sha256(icon).hexdigest(), "logo": hashlib.sha256(logo).hexdigest()}


# ── 되읽기 ──────────────────────────────────────────────────────────────

def read_cia(data: bytes) -> dict:
    """CIA를 다시 읽어 타이틀·버전·콘텐츠 해시·TMD 해시 사슬을 확인한다. 문제는 problems에 쌓는다."""
    s = cia_sections(data)
    tik, _ = s["ticket"]
    tmd, _ = s["tmd"]
    start, length = s["content"]
    problems = []
    title = data[tmd + 0x18C: tmd + 0x194].hex().upper()
    if data[tik + 0x1DC: tik + 0x1E4].hex().upper() != title:
        problems.append("티켓과 TMD의 타이틀 ID가 다르다")
    count = struct.unpack_from(">H", data, tmd + 0x140 + 0x9E)[0]
    chunks = []
    pos = start
    for i in range(count):
        cid, index, ctype, size = struct.unpack_from(">IHHQ", data, tmd + 0xB04 + 0x30 * i)
        digest = data[tmd + 0xB04 + 0x30 * i + 0x10: tmd + 0xB04 + 0x30 * i + 0x30]
        body = data[pos:pos + size]
        pos += size
        if ctype & 1:
            problems.append(f"콘텐츠 {i}가 암호화돼 있다")
        if hashlib.sha256(body).digest() != digest:
            problems.append(f"콘텐츠 {i}의 SHA-256이 TMD와 다르다")
        chunks.append({"id": cid, "index": index, "type": ctype, "size": size, "sha256": digest.hex()})
    meta_len = s["meta_len"]
    meta_at = _align64(start + length)
    if pos != start + length or (meta_at + meta_len if meta_len else start + length) != len(data):
        problems.append("콘텐츠·메타 길이가 CIA 크기와 맞지 않는다")
    meta = data[meta_at:meta_at + meta_len] if meta_len else b""
    if meta and (len(meta) != 0x3AC0 or meta[0x400:0x404] != b"SMDH"):
        problems.append("CIA 메타(의존 목록·아이콘)가 예상과 다르다")
    info = data[tmd + 0x204: tmd + 0x204 + 0x24 * 64]
    if hashlib.sha256(info).digest() != data[tmd + 0x1E4: tmd + 0x204]:
        problems.append("TMD 콘텐츠 정보 해시가 맞지 않는다")
    if hashlib.sha256(data[tmd + 0xB04: tmd + 0xB04 + 0x30 * count]).digest() != data[tmd + 0x208: tmd + 0x228]:
        problems.append("TMD 청크 목록 해시가 맞지 않는다")
    ncch = data[start:start + length] if count else b""
    return {"title_id": title, "version": struct.unpack_from(">H", data, tmd + 0x1DC)[0], "chunks": chunks,
            "ncch": ncch, "meta_icon": meta[0x400:0x400 + 0x36C0] if meta else b"", "problems": problems}


def ctrtool_info(cxi: Path) -> str:
    done = subprocess.run([str(CTRTOOL), "-i", str(cxi)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return done.stdout


def ctrtool_extract(cxi: Path, out: Path) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(CTRTOOL), f"--exefsdir={out / 'exefs'}", f"--romfsdir={out / 'romfs'}", f"--exheader={out / 'exheader.bin'}",
                    str(cxi)], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    return {"exefs": out / "exefs", "romfs": out / "romfs", "exheader": out / "exheader.bin"}


def services(info: str) -> list[str]:
    block = info.split("Service access:", 1)[1].split("Reslimit category", 1)[0]
    return [line.strip()[2:].strip() for line in block.splitlines() if line.strip().startswith(">")]


def fs_access(info: str) -> list[str]:
    block = info.split("FS access:", 1)[1].split("Service access:", 1)[0]
    return [line.strip()[2:].strip() for line in block.splitlines() if line.strip().startswith(">")]


def field(info: str, name: str) -> str:
    match = re.search(rf"(?m)^{re.escape(name)}:\s+(.+?)\s*$", info)
    return match.group(1) if match else ""
