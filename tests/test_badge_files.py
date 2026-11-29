"""k3ee.badge_files: PC에서 만드는 배지 파일이 badge.c(실기 확인)와 같은 자리를 쓰는지."""
import struct

from k3ee.badge_files import DATA_SIZE, MNG_SIZE, Badge, build, read_prize


def test_build_single_badge():
    badge = Badge(0xA0D13FBD, "? 블록", bytes(range(256)) * 0x28, b"\x11" * 0xA00, quantity=2)
    data, mng = build([badge], 0x6B330002, "세트", principal_id=0x1234)
    assert (len(data), len(mng)) == (DATA_SIZE, MNG_SIZE)
    assert struct.unpack_from("<8I", mng, 0) == (0, 1, 1, 0, 0xFFFFFFFF, 0, 2, 0x1234)
    assert struct.unpack_from("<IIIHHHH", mng, 0x3E8) == (0, 0xA0D13FBD, 0x6B330002, 0, 0, 0, 2)
    assert mng[0x3E8 + 0x18:0x3E8 + 0x28] == b"\xff" * 16
    assert mng[0x358] == 1 and mng[0x3D8] == 1
    assert struct.unpack_from("<10I", mng, 0xA028) == (0xFFFFFFFF, 0xFFFFFFFF, 0, 0x2710, 0x6B330002, 0, 0xFFFFFFFF, 1, 2, 0)
    assert data[0x35E80:0x35E80 + 8].decode("utf-16-le") == "? 블록"
    assert data[0x318F80:0x318F80 + 0x2800] == badge.icon64 and data[0xCDCF80:0xCDCF80 + 0xA00] == badge.icon32
    assert data[0x250F80:0x250F80 + 0x2000] == badge.icon64[:0x2000]


def test_read_prize():
    raw = bytearray(0x4300)
    raw[:4] = b"PRBS"
    struct.pack_into("<I", raw, 0x40, 0xA0D13FBD)
    raw[0xE0:0xE0 + 8] = "Name".encode("utf-16-le")
    raw[0x1100] = 7
    raw[0x3900] = 9
    badge = read_prize(bytes(raw))
    assert (badge.badge_id, badge.title, badge.icon64[0], badge.icon32[0]) == (0xA0D13FBD, "Name", 7, 9)
    assert (len(badge.icon64), len(badge.icon32)) == (0x2800, 0xA00)
