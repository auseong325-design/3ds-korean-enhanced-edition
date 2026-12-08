"""플랜 B 보관본(scripts/planb_archive.py): 본체 도구가 닌텐도 서버에서 받는 시스템 타이틀의 원본을 모아 둔 것.

- 패치 묶음 색인의 해시 줄(T·t·c)을 바르게 읽는다(해시가 없는 타이틀은 받지 않으므로 빼고).
- 보관본(workspace/planb, Git 밖)이 있으면, 지금 만드는 본체 도구 패치 묶음의 해시와 파일 하나까지 맞는다.
  맞지 않으면 패치 묶음이 받는 타이틀·버전이 바뀐 것이다 → `planb_archive.py collect`로 다시 모은다.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("planb_archive", ROOT / "scripts" / "planb_archive.py")
planb = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(planb)


def test_index_pins_are_read_and_unpinned_titles_left_out(tmp_path):
    sha = "ab" * 32
    (tmp_path / "index.txt").write_text(
        "k3ee-pkg 1\nbuild 20261206-000000\n"
        "T 000400100002C000 3072 N 5001216 Nintendo Network ID Settings (act)\n"
        f"t 4660 {sha} 2640 {sha}\n"
        f"c 00000009 0 5001216 {sha}\n"
        "T 0004001000027000 7168 N 100 본체 설정\n"                     # 해시가 없다: 이 도구가 받지 않는 타이틀
        "T 0004001B00018202 2050 N 11980800 WebKit CROs (olv / NNID Settings)\n"
        f"t 4708 {sha} 2640 {sha}\n"
        f"c 00000005 0 1000 {sha}\nc 00000006 1 2000 {sha}\n",
        encoding="utf-8")
    build, titles = planb.pinned_titles(tmp_path)
    assert build == "20261206-000000"
    assert [(t["tid"], t["version"], t["name"]) for t in titles] == [
        ("000400100002C000", 3072, "Nintendo Network ID Settings (act)"),
        ("0004001B00018202", 2050, "WebKit CROs (olv / NNID Settings)")]
    files = planb.expected(titles[1])
    assert files == {"tmd.2050": (4708, sha), "cetk": (2640, sha), "00000005": (1000, sha), "00000006": (2000, sha)}


def test_archive_matches_the_tool_package(tool_package, capsys):
    if not (planb.PLANB / "manifest.json").is_file():
        pytest.skip("플랜 B 보관본 없음(scripts/planb_archive.py collect)")
    result = planb.check(tool_package)
    out = capsys.readouterr().out
    assert result == 0, out
    manifest = json.loads((planb.PLANB / "manifest.json").read_text(encoding="utf-8"))
    _build, titles = planb.pinned_titles(tool_package)
    assert {(t["tid"], t["version"]) for t in titles} <= {(e["tid"], e["version"]) for e in manifest["titles"]}
