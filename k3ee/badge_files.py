"""HOME 메뉴 배지 파일(BadgeData.dat, BadgeMngFile.dat) 만들기와 배지 뽑기 센터 경품 파일(PRBS) 읽기.

배지 파일 형식은 3dbrew "Home Menu badge SD ExtData" 기준이고 apps/k3ee-badge/source/badge.c와 같다(실기 T14 확인).
PRBS(sharc/pc.sarc 안 pc/rt/Pr/*.prb.szs, 2026-11-28 확인): +0x40 배지 ID, +0x44 이름, +0x74 세트 이름,
+0xE0 제목 16개 언어 × 0x100(UTF-16), +0x1100 64×64 RGB565 + A4(0x2800), +0x3900 32×32 RGB565 + A4(0xA00).
그림 저장 방식이 배지 파일과 같아 그대로 옮긴다.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

DATA_SIZE, MNG_SIZE = 0xF4DF80, 0xD4A8
TITLE = 0x8A
BD_SET_TITLES, BD_BADGE_TITLES, BD_SET_ICONS, BD_BADGE_ICONS, BD_BADGE_SMALL = 0x0, 0x35E80, 0x250F80, 0x318F80, 0xCDCF80
BM_USED_BADGES, BM_USED_SETS, BM_BADGE_INFO, BM_SET_INFO = 0x358, 0x3D8, 0x3E8, 0xA028


@dataclass
class Badge:
    badge_id: int
    title: str
    icon64: bytes      # RGB565 0x2000 + A4 0x800
    icon32: bytes      # RGB565 0x800 + A4 0x200
    quantity: int = 1


def read_prize(data: bytes) -> Badge:
    if data[:4] != b"PRBS":
        raise ValueError("PRBS가 아님")
    title = data[0xE0:0x1E0].decode("utf-16-le").split("\0", 1)[0]
    return Badge(struct.unpack_from("<I", data, 0x40)[0], title, data[0x1100:0x3900], data[0x3900:0x4300])


def _titles(text: str) -> bytes:
    raw = text.encode("utf-16-le")[:TITLE - 2].ljust(TITLE, b"\0")
    return raw * 16


def build(badges: list[Badge], set_id: int, set_title: str, principal_id: int = 0) -> tuple[bytes, bytes]:
    """세트 하나에 badges를 담은 (BadgeData.dat, BadgeMngFile.dat). 세트 그림은 첫 배지 그림을 쓴다."""
    data, mng = bytearray(DATA_SIZE), bytearray(MNG_SIZE)
    data[BD_SET_TITLES:BD_SET_TITLES + TITLE * 16] = _titles(set_title)
    data[BD_SET_ICONS:BD_SET_ICONS + 0x2000] = badges[0].icon64[:0x2000]
    for i, b in enumerate(badges):
        assert len(b.icon64) == 0x2800 and len(b.icon32) == 0xA00
        at = BD_BADGE_TITLES + i * 16 * TITLE
        data[at:at + 16 * TITLE] = _titles(b.title)
        data[BD_BADGE_ICONS + i * 0x2800:BD_BADGE_ICONS + (i + 1) * 0x2800] = b.icon64
        data[BD_BADGE_SMALL + i * 0xA00:BD_BADGE_SMALL + (i + 1) * 0xA00] = b.icon32
        info = BM_BADGE_INFO + i * 0x28
        struct.pack_into("<IIIHHHHI", mng, info, 0, b.badge_id, set_id, i, 0, 0, b.quantity, 0)
        mng[info + 0x18:info + 0x28] = b"\xff" * 16
        mng[BM_USED_BADGES + i // 8] |= 1 << (i % 8)
    total = sum(b.quantity for b in badges)
    struct.pack_into("<10I", mng, BM_SET_INFO, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0x2710, set_id, 0, 0xFFFFFFFF, len(badges), total, 0)
    mng[BM_USED_SETS] |= 1
    struct.pack_into("<8I", mng, 0, 0, 1, len(badges), 0, 0xFFFFFFFF, 0, total, principal_id)
    return bytes(data), bytes(mng)
