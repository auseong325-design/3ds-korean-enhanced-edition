"""Build Badge Arcade localization for the owner's installed USA update."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import shutil
import struct
import tempfile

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
# 이 설치본을 쓰는 사람은 모두 BadgeCade를 쓰므로, 첫 튜토리얼 그림 하나를 영어로 두고 앱 문구를 지킨다(docs/TESTING.md T63 7번).
# 이름만 바꿔 따로 두는 방법은 쓰지 않는다: 순정 RomFS에 없는 새 파일은 실기 Luma LayeredFS에서 읽히지 않았다(docs/SHOP.md T13 2차).
BADGECADE_CLEANUP_TRIGGER = "region_USA/talkpic/intro01.sarc.szs"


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
    return code.encode("ascii")


def runtime_assembly() -> bytes:
    return (ROOT / "modules/badge-arcade-installed/patch/dialogue.s").read_bytes()


@lru_cache(maxsize=1)
def romfs_files(romfs: Path) -> dict[str, bytes]:
    """Reuse the trial CIA's localized graphics and keep the native USen fallback."""
    japanese = lookup("Nintendo Badge Arcade", "jpn", "eshop-app")
    japanese_update = lookup("Nintendo Badge Arcade", "jpn", "eshop-update")
    model = "romfs/region_common/model"
    shutter = find_extracted(japanese, 1040) / model / "CrSt.bch.szs"
    seals = find_extracted(japanese_update, 5200) / model
    spec = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        for region in ("region_USA", "region_common"):
            shutil.copytree(romfs / region, tree / region)
        region = tree / "region_USA"
        daily = daily_sticker_master(region)
        localize_region(region, daily)
        align_title_screen(tree)
        localize_models(region, shutter, seals, daily_sticker=daily)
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
