"""닌텐도 비디오(2군 후보 3) 조사 결과를 고정한다: 영상은 앱에 없고 SpotPass로 확장 데이터에 받는다. docs/NINTENDO_VIDEO.md."""
from __future__ import annotations

import json
import struct

import pytest

from k3ee.paths import EXTRACTED

VERSIONS = {  # 지역: (타이틀 ID, 버전, 확장 데이터 ID, SpotPass 앱 ID, 설정 작업)
    "jpn": ("000400000004A900", 3072, 0x4A9, "aOJyK9TocYWjxMRR", "ESJ_CNF/WORLD-CFG"),
    "usa": ("000400000004AA00", 0, 0x4AA, "lhz3HfuATBPF4EdY", "ESE_CNF/WORLD-CFG"),
    "eur": ("000400000004AB00", 3072, 0x4AB, "vlru9ZBRLJNiPwcm", "ESP_CNF/WORLD-CFG"),
}


def _base(region):
    tid, ver, *_ = VERSIONS[region]
    base = EXTRACTED / region / f"{tid}_v{ver}"
    if not (base / "exefs" / "code.bin").exists():
        pytest.skip(f"{region} 판을 풀어 두지 않음")
    return base


@pytest.mark.parametrize("region", sorted(VERSIONS))
def test_videos_come_only_from_spotpass(region):
    base = _base(region)
    tid, ver, extdata, nsa, config = VERSIONS[region]
    info = json.loads((base / "info.json").read_text(encoding="utf-8"))
    assert info["title_version"] == ver and info["contents"]["0"]["product_code"].startswith("CTR-N-JES")
    exheader = (base / "exheader.bin").read_bytes()
    assert struct.unpack_from("<Q", exheader, 0x230)[0] == extdata          # 영상이 쌓이는 확장 데이터
    files = [p.relative_to(base / "romfs").as_posix() for p in (base / "romfs").rglob("*") if p.is_file()]
    assert not [f for f in files if f.endswith((".moflex", ".mvd", ".mp4", ".avi"))]   # 앱에 든 영상·인트로 없음
    code = (base / "exefs" / "code.bin").read_bytes()
    assert b"rom:/dammy.moflex\0" in code and "dammy.moflex" not in files            # 코드가 가리키는 빈 영상도 RomFS에 없다
    assert nsa.encode() + b"\0" in code and config.encode() + b"\0" in code
    for n in range(1, 5):
        assert f"task1/WORLD-{n}".encode() + b"\0" in code
    assert b"npdl.c.app.nintendowifi.net/p01/nsa" in code


def test_us_build_marks_korean_as_unsupported_language():
    """미국판 v0: 언어 0–5는 그대로, 6–10(중국어·한국어·네덜란드어·포르투갈어·러시아어)은 ‘지원 밖’ 표시(+0x1031)를 켜고, 11 이상은 영어로."""
    base = _base("usa")
    code = (base / "exefs" / "code.bin").read_bytes()
    table = [struct.unpack_from("<I", code, 0x1ABF34 - 0x100000 + 4 * i)[0] for i in range(11)]
    assert table[:6] == [0x1ABF78] * 6 and table[6:] == [0x1ABF60] * 5
    assert struct.unpack_from("<I", code, 0x1ABF2C - 0x100000)[0] == 0x37 << 24 | 0x9FF100     # ldrlo pc, [pc, r0, lsl #2]
