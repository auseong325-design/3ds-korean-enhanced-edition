"""웹 본문 번역(k3ee.build.build_web): 태그 사이 글과 입력 칸의 guide 속성(소프트웨어 키보드 안내 글)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from k3ee.build import BuildError, build_web, module_meta
from k3ee.paths import EXTRACTED

ROOT = Path(__file__).resolve().parent.parent


def _tree(tmp_path: Path, html: str, table: dict[str, str]) -> tuple[dict, Path]:
    src = tmp_path / "src"
    src.mkdir()
    (src / "index.html").write_bytes(html.encode("utf-8"))  # 원본처럼 LF 줄바꿈(write_text는 Windows에서 CRLF로 바꾼다)
    module = tmp_path / "module"
    module.mkdir()
    (module / "html.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    return {"tree_from_extracted": str(src), "html": [{"file": "index.html", "source": "html.json"}]}, module


def test_text_and_guide_attribute(tmp_path):
    html = ('<p>Hello</p>\n<input class="a" type="password" guide="Use 6 to 16 characters." open="false">\n'
            '<input guide="Enter your password\nagain."><input guide="Keep me">')
    entry, module = _tree(tmp_path, html, {
        "Hello": "안녕",
        "Use 6 to 16 characters.": "6~16자로 입력해 주십시오.",
        "Enter your password\nagain.": "비밀번호를\n다시 입력해 주십시오.",
    })
    build_web(entry, module, tmp_path / "out")
    out = (tmp_path / "out" / "index.html").read_text(encoding="utf-8")
    assert "<p>안녕</p>" in out
    assert 'type="password" guide="6~16자로 입력해 주십시오." open="false"' in out
    assert 'guide="비밀번호를\n다시 입력해 주십시오."' in out
    assert 'guide="Keep me"' in out  # 표에 없는 것은 그대로


def test_unused_key_and_quote_are_errors(tmp_path):
    entry, module = _tree(tmp_path, "<p>Hello</p>", {"Hello": "안녕", "Missing": "없음"})
    with pytest.raises(BuildError, match="HTML에 없는 원문"):
        build_web(entry, module, tmp_path / "out")
    other = tmp_path / "quote"
    other.mkdir()
    entry, module = _tree(other, '<input guide="Hi">', {"Hi": 'a"b'})
    with pytest.raises(BuildError, match="큰따옴표"):
        build_web(entry, module, other / "out")


def test_nnid_settings_has_no_english_keyboard_hint(tmp_path):
    """NNID 설정의 모든 입력 칸 안내 글(키보드 빈 칸에 뜨는 글)이 한국어다(2026-12-07 촬영 때 영어로 떴다)."""
    module = ROOT / "modules" / "nnid-settings"
    entry = module_meta(module)["web"][0]
    if not (EXTRACTED / entry["tree_from_extracted"]).is_dir():
        pytest.skip("workspace(풀어 둔 원본) 없음")
    build_web(entry, module, tmp_path)
    html = (tmp_path / "index_US_English.html").read_text(encoding="utf-8-sig")
    guides = re.findall(r'\sguide="([^"]*)"', html)
    assert len(guides) >= 10
    assert not [g for g in guides if re.search(r"[A-Za-z]{2,}", g)]
