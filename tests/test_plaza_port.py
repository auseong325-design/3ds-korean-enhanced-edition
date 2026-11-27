import struct

import pytest

from k3ee.plaza_port import KOREAN_UNIQUE_ID, korean_exheader, patch_code, skip_meet3_patch_prompt


def mov(reg, value):
    """`mov rReg, #value` (조건 AL). 시험용으로 회전 즉값만 다룬다."""
    for rotate in range(16):
        imm8 = ((value << (2 * rotate)) | (value >> (32 - 2 * rotate))) & 0xFFFFFFFF
        if imm8 < 0x100:
            return 0xE3A00000 | (reg << 12) | (rotate << 8) | imm8
    raise ValueError(value)


def code(unique, key, extra=b""):
    words = [0xE12FFF1E, mov(0, unique), 0xE12FFF1E] * 6 + [0x20000 | unique, 0]
    body = struct.pack(f"<{len(words)}I", *words)
    body += b"\xc0\x4f\x0b\x01" + key + b"\0\0" + b"\xc0\x4f\x0b\x01" + key + b"\0\0"
    return body + extra + bytes(-len(body + extra) % 4)


def test_patch_code_replaces_only_region_values():
    japanese = code(0x208, b"2394025433")
    american = code(0x218, b"1190080703")
    korean = b"\0" * 8 + struct.pack("<I", 0x20278) + b"\xaa\xaa\xaa\xaa1143920531\0\0"
    patched, report = patch_code(japanese, american, korean)
    assert patched == code(KOREAN_UNIQUE_ID, b"1143920531")
    assert report["donor_unique_id"] == "0x208" and len(report["mov_sites"]) == 6
    with pytest.raises(ValueError):
        patch_code(japanese, japanese, korean)      # 지역 차이를 못 찾으면 멈춘다


def test_skip_meet3_patch_prompt_clears_only_the_condition():
    # ldrsb r0,[r4,#0x24] / ands r0,r0,r6 / strb r0,[r4,#0x24] / beq / ... / mov r1,#0x1b / bl
    words = [0xE12FFF1E, 0xE1D402D4, 0xE0100006, 0xE5C40024, 0x0A000009, 0xE2840078,
             0xEBFDD8B2, 0xE3A03000, 0xE5940068, 0xE1A02003, 0xE3A0101B, 0xEBFFFFFE]
    original = struct.pack(f"<{len(words)}I", *words)
    patched, report = skip_meet3_patch_prompt(original)
    expected = list(words)
    expected[2] = 0xE3B00000                        # movs r0, #0
    assert patched == struct.pack(f"<{len(words)}I", *expected)
    assert report == {"meet3_patch_prompt": f"{0x100008:#x}"}
    with pytest.raises(ValueError):
        skip_meet3_patch_prompt(original * 2)       # 두 곳이면 멈춘다
    with pytest.raises(ValueError):
        skip_meet3_patch_prompt(original[:-8])      # 대화 27번 호출이 없으면 멈춘다


def test_korean_exheader_keeps_layout_and_swaps_ids():
    donor = bytearray(0x800)
    donor[:8] = b"MEET\0\0\0\0"
    donor[0x10:0x40] = b"\x11" * 0x30
    korean = bytearray(donor)
    korean[0x10:0x40] = b"\x22" * 0x30
    for start in (0x1C8, 0x200, 0x230, 0x238, 0x600):
        korean[start:start + 8] = b"\x78\x02\x00\x00\x10\x00\x04\x00"
    result = korean_exheader(bytes(donor), bytes(korean))
    assert result[0x10:0x40] == donor[0x10:0x40]
    for start in (0x1C8, 0x200, 0x230, 0x238, 0x600):
        assert result[start:start + 8] == korean[start:start + 8]
