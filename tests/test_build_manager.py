import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_manager  # noqa: E402


def test_label_takes_text_before_parenthesis_or_colon():
    assert build_manager.label("microSD 관리(New 3DS 전용, …): 설명") == "microSD 관리"
    assert build_manager.label("본체 설정: 닌텐도 네트워크 ID 설정 진입") == "본체 설정"


def test_header_lists_every_module_with_luma_folder_and_installs():
    header = build_manager.generate_header()
    modules = sorted((ROOT / "modules").glob("*/module.json"))
    assert f"#define K3EE_MODULE_COUNT {len(modules)}" in header
    for path in modules:
        meta = json.loads(path.read_text(encoding="utf-8"))
        luma = meta.get("luma_title_id", meta["title_id"]).upper()
        row = next(line for line in header.splitlines() if line.strip().startswith(f'{{"{meta["name"]}"'))
        assert f"0x{luma}ULL" in row
        assert row.rstrip(" ,}").endswith("true" if any(t[8] == "2" for t in meta.get("installs", [])) else "false")
        counts = f", {len(meta.get('installs', []))}, {len(meta.get('user_installs', []))}, "
        assert re.search(re.escape(counts) + r"(true|false)\}", row)
