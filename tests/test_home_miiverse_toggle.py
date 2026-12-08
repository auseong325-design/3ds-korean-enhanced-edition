"""HOME 메뉴 미버스 칸(H1·H1b): 위쪽 막대와 새 알림 창의 MvsToggle 프레임이 같아야 한다.

한국판은 지역이 5(한국)이면 두 곳 모두 `moveq r1, #0`이다. H1만 바꾸면 위쪽 막대는 미버스가 있는 배치가 되고
새 알림 창의 화살표·빛은 미버스가 없는 배치(알림 아이콘이 24만큼 오른쪽)에 남아 브라우저 아이콘을 가리켰다(2026-12-06 촬영 중 발견).
"""
import struct
from pathlib import Path

import pytest

from k3ee.build import build_fragments, module_meta
from k3ee.darc import read_darc
from k3ee.ips import apply_ips
from k3ee.lz import decompress
from k3ee.paths import EXTRACTED

ROOT = Path(__file__).resolve().parents[1]
HOME = EXTRACTED / "kor/000400300000A902_v15361"
MODULE = ROOT / "modules/home-menu"
BASE = 0x100000
REGION_FN = 0x2320BC
MOVEQ_R1_0, MOVEQ_R1_1, MOVNE_R1_1 = bytes.fromhex("0010a003"), bytes.fromhex("0110a003"), bytes.fromhex("0110a013")
# (지역 비교 뒤 movne 자리, 그 다음 moveq 자리, 레이아웃 묶음, 애니메이션)
TOGGLES = [
    (0x2B12F0, 0x2B12F4, "launcher_LZ.bin", "anim/LncBase_D_01_MvsToggle.bclan"),
    (0x2BB1BC, 0x2BB1C0, "news_LZ.bin", "anim/DlgN_Base_D_00_MvsToggle.bclan"),
]

pytestmark = pytest.mark.skipif(not (HOME / "exefs/code.bin").exists(), reason="한국판 HOME 메뉴 원본을 풀어 두지 않음")


def word(code: bytes, va: int) -> bytes:
    return code[va - BASE:va - BASE + 4]


def test_both_toggles_compare_the_region_the_same_way():
    code = (HOME / "exefs/code.bin").read_bytes()
    for movne, moveq, _arc, _anim in TOGGLES:
        assert word(code, movne) == MOVNE_R1_1
        assert word(code, moveq) == MOVEQ_R1_0
    # 지역 비교로 프레임을 고르는 MvsToggle은 이 둘뿐이다(다른 묶음에는 MvsToggle 애니메이션이 없다)
    found = []
    for path in sorted((HOME / "romfs").glob("*_LZ.bin")):
        data = decompress(path.read_bytes())
        if data[:4] == b"darc":
            found += [(path.name, name) for name in read_darc(data) if name.endswith("_MvsToggle.bclan")]
    assert sorted(found) == sorted((arc, anim) for _a, _b, arc, anim in TOGGLES)


def test_miiverse_fragment_sets_both_toggles_to_the_miiverse_frame():
    code = (HOME / "exefs/code.bin").read_bytes()
    patched = apply_ips(code, build_fragments(MODULE, module_meta(MODULE))["miiverse"])
    for _movne, moveq, _arc, _anim in TOGGLES:
        assert word(patched, moveq) == MOVEQ_R1_1


def _pane_x_keys(anim: bytes, pane: str) -> bytes:
    """애니메이션에서 판 이름 뒤 CLPA 블록(머리 0xC + 곡선 머리 0xC + 키 3개 × 0xC = 0x3C바이트)."""
    at = anim.index(pane.encode() + b"\0")
    clpa = anim.index(b"CLPA", at)
    return anim[clpa:clpa + 0x3C]


def test_the_dialog_pointer_moves_with_the_notification_icon():
    def anim(arc, name):
        return read_darc(decompress((HOME / "romfs" / arc).read_bytes()))[name]

    launcher = anim(*TOGGLES[0][2:])
    dialog = anim(*TOGGLES[1][2:])
    # 알림 칸의 커서 자리는 두 애니메이션에서 같은 값(프레임 0: 0, 프레임 1: 24)으로 움직인다
    assert _pane_x_keys(launcher, "N_CPos_News_00") == _pane_x_keys(dialog, "N_CPos_News_00")
    keys = _pane_x_keys(dialog, "N_CPos_News_00")
    assert struct.pack("<f", 24.0) in keys
