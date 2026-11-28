"""apps/k3ee-badge의 시험 배지 만들기(badge.c)를 PC에서 돌려 배지 파일 형식을 확인한다.

WSL Ubuntu의 gcc로 badge.c를 3ds.h 대용 헤더와 함께 빌드해 두 파일을 만든 뒤, 3dbrew 형식대로 읽어 본다.
WSL이나 gcc가 없으면 건너뛴다.
"""

from __future__ import annotations

import shutil
import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "apps" / "k3ee-badge" / "source"

DATA_SIZE, MNG_SIZE = 0xF4DF80, 0xD4A8
TITLE = 0x8A

STUB = """#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64; typedef int32_t Result;
"""

HARNESS = """#include <stdio.h>
#include <stdlib.h>
#include "badge.h"
int main(int argc, char **argv) {
    u8 *data = calloc(1, BADGE_DATA_SIZE), *mng = calloc(1, BADGE_MNG_SIZE);
    for (int i = 0; i < 360; i++) mng[BM_LAYOUT + i * 0x18] = 0xAB;   /* HOME 메뉴가 둔 배치 칸 흉내 */
    badge_make_test_set(data, mng, 0x12345678);
    if (badge_principal(mng) != 0x12345678 || badge_count(mng) != 6) return 2;
    badge_set_principal(mng, 0x87654321);
    FILE *f = fopen(argv[1], "wb"); fwrite(data, 1, BADGE_DATA_SIZE, f); fclose(f);
    f = fopen(argv[2], "wb"); fwrite(mng, 1, BADGE_MNG_SIZE, f); fclose(f);
    return 0;
}
"""


def wsl_path(path: Path) -> str:
    resolved = str(path.resolve()).replace("\\", "/")
    return f"/mnt/{resolved[0].lower()}{resolved[2:]}"


@pytest.fixture(scope="module")
def badge_files(tmp_path_factory) -> tuple[bytes, bytes]:
    if shutil.which("wsl") is None:
        pytest.skip("WSL 없음")
    work = tmp_path_factory.mktemp("badge")
    (work / "3ds.h").write_text(STUB, encoding="utf-8")
    (work / "harness.c").write_text(HARNESS, encoding="utf-8")
    script = (f"cd '{wsl_path(work)}' && gcc -std=gnu11 -O1 -I. -I'{wsl_path(SOURCE)}' "
              f"harness.c '{wsl_path(SOURCE / 'badge.c')}' -o harness -lm && ./harness data.bin mng.bin")
    try:
        result = subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-lc", script], capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        pytest.skip(f"WSL 실행 실패: {exc}")
    if "gcc: not found" in result.stderr or "command not found" in result.stderr:
        pytest.skip("WSL gcc 없음")
    assert result.returncode == 0, result.stdout + result.stderr
    return (work / "data.bin").read_bytes(), (work / "mng.bin").read_bytes()


def u32(buf: bytes, at: int) -> int:
    return struct.unpack_from("<I", buf, at)[0]


def title(buf: bytes, at: int, lang: int = 0) -> str:
    raw = buf[at + lang * TITLE: at + (lang + 1) * TITLE]
    return raw.decode("utf-16-le").split("\0", 1)[0]


def test_sizes(badge_files):
    data, mng = badge_files
    assert len(data) == DATA_SIZE
    assert len(mng) == MNG_SIZE


def test_header_counts(badge_files):
    _, mng = badge_files
    assert u32(mng, 0x0) == 0
    assert u32(mng, 0x4) == 1            # 세트 수
    assert u32(mng, 0x8) == 6            # 배지 종류
    assert u32(mng, 0xC) == 0            # 장식한 배지
    assert u32(mng, 0x10) == 0xFFFFFFFF  # 고른 세트: 전체
    assert u32(mng, 0x18) == 6           # 전체 개수
    assert u32(mng, 0x1C) == 0x87654321  # badge_set_principal이 바꾼 NNID 번호


def test_used_bits(badge_files):
    _, mng = badge_files
    assert mng[0x358] == 0x3F and not any(mng[0x359:0x3D8])
    assert mng[0x3D8] == 0x01 and not any(mng[0x3D9:0x3E8])


def test_badge_and_set_info(badge_files):
    _, mng = badge_files
    for i in range(6):
        at = 0x3E8 + i * 0x28
        _, badge_id, set_id, index, sub = struct.unpack_from("<IIIHH", mng, at)
        placed, quantity = struct.unpack_from("<HH", mng, at + 0x10)
        assert (index, sub, placed, quantity) == (i, 0, 0, 1)
        assert set_id == 0x6B330001 and badge_id == 0x6B330100 + i
        assert mng[at + 0x18: at + 0x28] == b"\xff" * 16
    assert not any(mng[0x3E8 + 6 * 0x28: 0xA028])
    s = struct.unpack_from("<10I", mng, 0xA028)
    assert s == (0xFFFFFFFF, 0xFFFFFFFF, 0, 0x2710, 0x6B330001, 0, 0xFFFFFFFF, 6, 6, 0)
    assert not any(mng[0xA028 + 0x30: 0xB2E8])


def test_layout_kept(badge_files):
    _, mng = badge_files
    assert all(mng[0xB2E8 + i * 0x18] == 0xAB for i in range(360))


def test_titles(badge_files):
    data, _ = badge_files
    for lang in range(16):
        assert title(data, 0x0, lang) == "한국판 기능 복원 시험"
        for i in range(6):
            assert title(data, 0x35E80 + i * 16 * TITLE, lang) == f"시험 배지 {i + 1}"
    assert not any(data[0x35E80 + 6 * 16 * TITLE: 0x250F80])


def test_icons(badge_files):
    data, _ = badge_files
    for i in range(6):
        big = data[0x318F80 + i * 0x2800: 0x318F80 + (i + 1) * 0x2800]
        alpha = big[0x2000:]
        # 타일 0(왼쪽 위 8x8)은 동그라미 밖이라 투명, 가운데 타일들은 불투명
        assert alpha[0] == 0
        assert sum(b == 0xFF for b in alpha) > 600
        small = data[0xCDCF80 + i * 0xA00: 0xCDCF80 + (i + 1) * 0xA00]
        assert any(small[0x800:])
    assert not any(data[0x318F80 + 6 * 0x2800: 0xCDCF80])
    assert any(data[0x250F80: 0x250F80 + 0x2000])        # 세트 그림
    assert not any(data[0x250F80 + 0x2000: 0x318F80])
