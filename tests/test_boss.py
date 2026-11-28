"""k3ee.boss: 닌텐도 CDN에서 받아 둔 테마숍 자료를 풀어 본다(boot9.bin과 받은 파일이 있을 때만)."""
from pathlib import Path

import pytest

from k3ee.boss import decrypt

ROOT = Path(__file__).resolve().parents[1]
BOOT9 = ROOT / "workspace/private/boot9.bin"
TOP = ROOT / "workspace/dumps/themeshop-cdn/YapN7dMun6U6CVPx_thmtop_US_en_top"

pytestmark = pytest.mark.skipif(not (BOOT9.exists() and TOP.exists()), reason="boot9.bin 또는 받은 테마숍 자료 없음")


def test_theme_shop_top():
    payload = decrypt(TOP.read_bytes(), BOOT9)
    assert payload.program_id == 0x000400100002CD00
    assert payload.data[0x28:0x28 + 50].decode("utf-16-le") == "Welcome to the Theme Shop"
    assert payload.data[0x100:0x103] == b"\xff\xd8\xff"     # 배너 JPEG


def test_not_boss():
    with pytest.raises(ValueError):
        decrypt(b"nope" + bytes(0x40), BOOT9)
