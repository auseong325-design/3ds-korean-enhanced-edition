import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import build_plaza  # noqa: E402


def test_korean_styles_use_late_font_names_and_shared_font():
    data = (b"a\0\\font\\LA4\\KR_cbf_std_edge.bcfnt\0\0\0\0"
            b"b\0\\font\\A4\\cbf_ko-Hang-KR.bcfnt\0\0\0"
            b"c\0\\font\\LA4\\mgChf_telop_font_00.bcfnt\0"
            b"d\0\\font\\LA4\\KR_mgBtl_telop_font.bcfnt\0")
    out = build_plaza.korean_styles(data)
    assert b"KR_" not in out and b"cbf_ko" not in out
    assert out.count(b"\\font\\LA4\\cbf_std_edge.bcfnt\0") == 1
    assert out.count(b"\\font\\A4\\cbf_std.bcfnt\0") == 1
    assert out.count(b"\\font\\LA4\\mgChf_telop_font_00.bcfnt\0") == 1
    assert out.count(b"\\font\\LA4\\mgBtl_telop_font.bcfnt\0") == 1
    # 경로 뒤 필드의 4바이트 정렬이 그대로여야 한다.
    assert (len(data) - len(out)) % 4 == 0
    assert build_plaza.korean_styles(out) == out


def test_korean_font_base_by_purpose():
    assert build_plaza.korean_font_base("cbf_std_edge.bcfnt") == "KR_cbf_std_edge.bcfnt"
    assert build_plaza.korean_font_base("mgNja_cbf_std_edge.bcfnt") == "KR_cbf_std_edge.bcfnt"
    assert build_plaza.korean_font_base("mgChf_telop_font_00.bcfnt") == "KR_telop_font_00.bcfnt"
    assert build_plaza.korean_font_base("mgBtl_telop_font.bcfnt") == "KR_mgBtl_telop_font.bcfnt"
