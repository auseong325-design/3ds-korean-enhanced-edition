"""미버스 애플릿 패치(modules/olv): 여는 화면의 일본어 읽기를 해외판처럼 감추는 O4."""
import struct

import pytest

from k3ee.build import BuildError, build_fragments, find_extracted, module_meta
from k3ee.ips import apply_ips
from k3ee.paths import ROOT

MODULE = ROOT / "modules" / "olv"
BASE = 0x100000
CHECK = 0x1607E0          # 빌드마다 정해진 값을 돌려주는 함수(일본판 0, 미국판 1)
OPENING = 0x1D1240        # 여는 화면 준비: 위 값이 1이면 Rubi 판을 숨긴다
MOV_R0_0, MOV_R0_1, BX_LR = bytes.fromhex("0000a0e3"), bytes.fromhex("0100a0e3"), bytes.fromhex("1eff2fe1")


def _code(region: str, tid: str) -> bytes:
    try:
        return (find_extracted(tid, 4096) / "exefs" / "code.bin").read_bytes()
    except BuildError:
        pytest.skip(f"{region} 미버스 원본을 풀어 두지 않았다")


def _callers(code: bytes, target: int) -> list[int]:
    found = []
    for off in range(0, len(code) - 4, 4):
        ins = struct.unpack_from("<I", code, off)[0]
        if (ins & 0x0F000000) != 0x0B000000 or ins >> 28 == 0xF:       # BL만
            continue
        imm = ins & 0xFFFFFF
        imm -= 0x1000000 if imm & 0x800000 else 0
        if off + BASE + 8 + imm * 4 == target:
            found.append(off + BASE)
    return found


def test_the_check_is_the_only_difference_the_opening_routine_sees():
    japanese = _code("일본판", module_meta(MODULE)["title_id"])
    american = _code("미국판", "000400300000BD02")
    at = CHECK - BASE
    assert japanese[at:at + 8] == MOV_R0_0 + BX_LR
    assert american[at:at + 8] == MOV_R0_1 + BX_LR
    # 부르는 곳은 여는 화면 준비 한 곳뿐(두 판 모두): 다른 동작은 바뀌지 않는다
    assert _callers(japanese, CHECK) == [OPENING + 0x10] == _callers(american, CHECK)
    # 그 준비 함수는 두 판이 같다(값만 다르다)
    assert japanese[OPENING - BASE:OPENING - BASE + 0xA4] == american[OPENING - BASE:OPENING - BASE + 0xA4]


def test_patched_check_matches_the_american_build():
    japanese = _code("일본판", module_meta(MODULE)["title_id"])
    american = _code("미국판", "000400300000BD02")
    patched = apply_ips(japanese, build_fragments(MODULE, module_meta(MODULE))["all"])
    at = CHECK - BASE
    assert patched[at:at + 8] == american[at:at + 8]
