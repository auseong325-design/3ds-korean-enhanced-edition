"""Build Badge Arcade localization for the owner's installed USA update."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import shutil
import struct
import tempfile

from PIL import Image

from . import badge_pics, ctrtex, sarc
from .badge_data import localize_posts, localize_prize_collection
from .badge_models import localize_models, localize_poster
from .badge_pics import align_title_screen, daily_sticker_master, localize_region
from .build import build_sarc_entry, find_extracted
from .msbt import encode_text
from .paths import ROOT
from .titles import lookup

MODULE = ROOT / "modules/badge-arcade"
CATALOG_FILE = "k3ee/badge-dialogue.bin"
# BadgeCade의 필수 고침 ｢Old Help Desk patch removed｣(old-helpdesk)는 SD에 이 파일이 있으면 자기의 옛 패치로 보고
# 이 파일과 message/rom/USen/Center.sarc(우리 한국어 앱 문구)를 지운다(사용자 SD의 3ds/BadgeCade/setup-saved.json, 2026-12-07).
# 첫 안내 그림 세 장은 이미 교체하는 hallad에 넣는다. intro01 자체는 SD에 두지 않는다.
# 이름만 바꿔 따로 두는 방법은 쓰지 않는다: 순정 RomFS에 없는 새 파일은 실기 Luma LayeredFS에서 읽히지 않았다(docs/SHOP.md T13 2차).
BADGECADE_CLEANUP_TRIGGER = "region_USA/talkpic/intro01.sarc.szs"

# 날짜마다 바뀌는 SpotPass 슬롯 번호 대신 공백·색상 태그를 뺀 본문 길이와 FNV-1a를 쓴다.
# 뒤의 표정·대기 명령은 실행 중에 원문에서 그대로 붙인다.
NOTICES = (
    (18, 0xBD4DF41C, "다시 만나서 반가워요!"),
    (37, 0x85476E20, "<0.3:FF0000FF>닌텐도 배지 뽑기 센터<0.3:000000FF>\n테마예요!"),
    (44, 0x1C6E433A, "<0.3:FF0000FF>매일 무료로 두 번<0.3:000000FF>씩\n플레이할 수 있어요! 멋지죠?"),
    (41, 0xCB5A7824, "우와, 배지가 정말 많네요!\n멋지게 꾸미셨군요!"),
    (48, 0x00B50D93, "배지가 부족하다면? 미버스와\n마이 HOME 메뉴에선 <0.3:FF0000FF>무제한<0.3:000000FF>!"),
)


def _route_intro_pictures(region: Path):
    """게임이 읽는 두 목록에서 한국어로 바꾼 그림만 옮긴다. 대사가 쓰는 Key는 그대로 둔다."""
    intro = badge_pics._talk_archive(region, "intro01")
    dest = region / "talkpic/hallad.sarc.szs"
    packed = dest.read_bytes()
    raw = sarc.yaz0_decompress(packed)
    files = sarc.read(raw)
    files["talkpic/hallad/k3free"] = ctrtex.encode(
        badge_pics.daily_giveaway().transpose(Image.Transpose.FLIP_TOP_BOTTOM), "ETC1A4")
    tables = {p: p.read_bytes() for p in (region / "xml/talkpic" / name
              for name in ("TalkPic.xml", "TalkPic_Rom.xml"))}
    for key in badge_pics.TALKPIC:
        if not key.startswith("TpOb_Intro01_"):
            continue
        src, dst = f"talkpic/intro01/{key}", f"talkpic/hallad/{key}"
        if dst in files:
            raise ValueError(f"안내 그림 이름 중복 {dst}")
        files[dst] = intro[src]
        start = f"<TalkPic Key='{key}' Arc='intro01'".encode()
        path = f"Path='{src}'".encode()
        for table, xml in tables.items():
            if xml.count(start) != 1 or xml.count(path) != 1:
                raise ValueError(f"안내 그림 경로 불일치 {table.name} {key}")
            tables[table] = xml.replace(start, start.replace(b"'intro01'", b"'hallad'")).replace(
                path, f"Path='{dst}'".encode())
    updated = sarc.write(files, **{**sarc.layout(raw), "align": 0x80, "data_align": 0x80})
    if any(pos % 0x80 for pos in sarc.file_starts(updated).values()) or sarc.read(updated) != files:
        raise ValueError("안내 그림 묶음의 정렬 또는 내용 불일치")
    dest.write_bytes(badge_pics._recompress(packed, updated))
    for table, xml in tables.items():
        table.write_bytes(xml)


@lru_cache(maxsize=1)
def dialogue_catalog() -> bytes:
    spec = json.loads((MODULE / "strings/badgecade-spotpass.json").read_text(encoding="utf-8"))
    rows: dict[int, tuple[int, bytes]] = {}
    for row in spec["rows"]:
        fingerprint = int(row["fingerprint"], 16)
        value = (row["size"], encode_text(row["ko"]))
        if fingerprint in rows and rows[fingerprint] != value:
            raise ValueError(f"SpotPass 원문 지문이 겹칩니다. {row['label']}")
        if not 2 <= value[0] <= 0x800 or not 2 <= len(value[1]) <= 0x800 or len(value[1]) % 2:
            raise ValueError(f"SpotPass 문구 길이가 범위를 벗어납니다. {row['label']}")
        rows[fingerprint] = value
    offset = 8 + len(rows) * 12
    index = bytearray(b"K3BC" + struct.pack("<I", len(rows)))
    strings = bytearray()
    for fingerprint, (size, encoded) in sorted(rows.items()):
        index += struct.pack("<III", fingerprint, size, offset + len(strings))
        strings += struct.pack("<H", len(encoded)) + encoded
    return bytes(index + strings)


def catalogue_assembly() -> bytes:
    base = lookup("Nintendo Badge Arcade", "usa", "eshop-app")
    catalog = dialogue_catalog()
    count = struct.unpack_from("<I", catalog, 4)[0]
    checksum = 0x811C9DC5
    for byte in catalog:
        checksum = ((checksum ^ byte) * 0x01000193) & 0xFFFFFFFF
    code = f'''CatalogBytes equ {len(catalog)}
CatalogEntries equ {count}
CatalogDataStart equ (8 + CatalogEntries * 12)
CatalogChecksum equ 0x{checksum:08X}
CatalogPath:
    .ascii "/luma/titles/{base}/romfs/{CATALOG_FILE}"
    .byte 0
CatalogPathEnd:
'''
    code += ".align 4\nNoticeTable:\n"
    for i, (length, key, text) in enumerate(NOTICES):
        data = encode_text(text)[:-2]
        if len(data) > 120 or i >= 5:
            raise ValueError("안내 문구가 고정 버퍼를 넘습니다")
        code += f"    .word 0x{key:08X}, {length}, Notice{i}, {len(data)}, 0x{0x456A00+i*0x100:X}\n"
    code += "    .word 0\n"
    for i, (_, _, text) in enumerate(NOTICES):
        code += f"Notice{i}:\n    .byte " + ",".join(map(str, encode_text(text)[:-2])) + "\n"
    # 마지막 256바이트는 게시자 이름을 원문에서 이어 붙이는 두 문장이 나눠 쓴다.
    for i, text in enumerate(("이 HOME 메뉴를 꾸민 분은\n", "올려 줘서 고마워요,\n")):
        data = encode_text(text)[:-2]
        if len(data) + 36 > 128:
            raise ValueError("게시자 안내가 고정 버퍼를 넘습니다")
        code += f".align 4\nPost{i}:\n    .word PostText{i}, {len(data)}, 0x{0x456F00+i*128:X}\n"
        code += f"PostText{i}:\n    .byte " + ",".join(map(str, data)) + "\n"
    return code.encode("ascii")


def runtime_assembly() -> bytes:
    return (ROOT / "modules/badge-arcade-installed/patch/dialogue.s").read_bytes()


@lru_cache(maxsize=1)
def romfs_files(romfs: Path) -> dict[str, bytes]:
    """Reuse the trial CIA's localized graphics and keep the native USen fallback."""
    japanese = lookup("Nintendo Badge Arcade", "jpn", "eshop-app")
    model = "romfs/region_common/model"
    shutter = find_extracted(japanese, 1040) / model / "CrSt.bch.szs"
    spec = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for region in ("region_USA", "region_common"):
            shutil.copytree(romfs / region, tree / region)
        region = tree / "region_USA"
        daily = daily_sticker_master(region)
        localize_region(region, daily)
        _route_intro_pictures(region)
        align_title_screen(tree)
        localize_models(region, shutter, daily_sticker=daily)
        localize_prize_collection(region)
        localize_posts(region)
        localize_poster(tree / "region_common")
        for entry in spec["sarc"]:
            stock_path = {**entry, "file": entry["file"].replace("/KRko/", "/USen/")}
            build_sarc_entry(stock_path, MODULE, tree)
        changed = {CATALOG_FILE: dialogue_catalog()}
        for path in sorted(tree.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(tree)
            data = path.read_bytes()
            if data != (romfs / rel).read_bytes() and rel.as_posix() != BADGECADE_CLEANUP_TRIGGER:
                changed[rel.as_posix()] = data
    return changed
