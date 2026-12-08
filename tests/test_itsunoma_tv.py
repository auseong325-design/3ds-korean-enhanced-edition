"""어느새 TV(いつの間にテレビ, 0004000000034700 v3072) 보류 판정의 근거 고정(docs/ITSUNOMA_TV.md).

소유자 CIA를 풀어 둔 것이 없으면 건너뛴다.
"""
import hashlib
import re
import struct

import pytest

from k3ee.paths import EXTRACTED

ROOT = EXTRACTED / "jpn" / "0004000000034700_v3072"
pytestmark = pytest.mark.skipif(not (ROOT / "exefs" / "code.bin").exists(), reason="어느새 TV 원본을 풀어 두지 않음")
BASE = 0x100000
DAMMY_SHA = "0af6083e93952ed9e3fa2744567d6d8296a3793567b0c639a514dbea4774afc6"


def _code():
    return (ROOT / "exefs" / "code.bin").read_bytes()


def test_only_video_in_the_app_is_the_placeholder():
    """RomFS·설명서에서 MobiClip 자료는 dammy.moflex 하나(400×240, 60fps 머리)."""
    holders = []
    for path in sorted([*ROOT.joinpath("romfs").rglob("*"), ROOT / "content1" / "romfs" / "Manual.bcma"]):
        if path.is_file() and b"L2\xaa\xab" in path.read_bytes():
            holders.append(path.relative_to(ROOT).as_posix())
    assert holders == ["romfs/dammy.moflex"]
    data = (ROOT / "romfs" / "dammy.moflex").read_bytes()
    assert hashlib.sha256(data).hexdigest() == DAMMY_SHA and len(data) == 539016
    assert data[:4] == b"L2\xaa\xab"
    assert struct.unpack_from(">HH", data, 0x12)[0] == 0x3C                    # 60fps
    assert struct.unpack_from(">HH", data, 0x16) == (400, 240)


def test_placeholder_is_opened_only_for_a_slot_without_source():
    """0x1A5DF0: 칸 원본([+0x5D8])이 비었을 때만 0x1A5E04에서 ｢rom:/dammy.moflex｣를 경로로 연다(0x123F80). 그렇지 않으면 0x124218(받은 영상)."""
    import capstone
    code = _code()
    assert code[0x1A6088 - BASE:0x1A6088 - BASE + 18] == b"rom:/dammy.moflex\0"
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
    text = {i.address: f"{i.mnemonic} {i.op_str}" for i in md.disasm(code[0x1A5DF0 - BASE:0x1A5E60 - BASE], 0x1A5DF0)}
    assert text[0x1A5DF0] == "ldr r1, [sb, #0x5d8]" and text[0x1A5DF4] == "cmp r1, #0" and text[0x1A5DF8] == "bne #0x1a5e28"
    assert text[0x1A5E04] == "add r1, pc, #0x27c" and 0x1A5E04 + 8 + 0x27C == 0x1A6088
    assert text[0x1A5E14] == "bl #0x123f80" and text[0x1A5E5C] == "bl #0x124218"
    # 이 문자열을 PC 상대로 가리키는 곳은 이 한 곳뿐
    refs = []
    md.skipdata = True
    for i in md.disasm(code[:0xFE9C8], BASE):
        m = re.match(r"\w+, pc, #(0x[0-9a-f]+|\d+)$", i.op_str)
        if i.mnemonic == "add" and m and i.address + 8 + int(m.group(1), 0) == 0x1A6088:
            refs.append(i.address)
    assert refs == [0x1A5E04]


def test_storage_spotpass_message_and_region_facts():
    code = _code()
    exheader = (ROOT / "exheader.bin").read_bytes()
    assert struct.unpack_from("<I", exheader, 0x230)[0] == 0x347                # 확장 데이터 ID
    assert b"%s/ESTSaveData\0" in code and b"est:\0" in code
    assert b"npdl.c.app.nintendowifi.net/p01/nsa/\0task1/AX1\0" in code and b"\0G0VUurQf4EVYe37v\0" in code
    assert code.count(b"rom:/message/") == 1 and b"rom:/message/JP/JapanOnly.msbt\0" in code   # 언어와 상관없이 일본어 하나
    icon = (ROOT / "exefs" / "icon.bin").read_bytes()
    assert struct.unpack_from("<I", icon, 0x2018)[0] == 0x1                     # 일본 전용
    assert icon[8 + 7 * 0x200:8 + 7 * 0x200 + 0x80].strip(b"\0") == b""       # 한국어 이름 칸 빈칸
