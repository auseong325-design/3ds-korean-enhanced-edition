"""조각이 쓰는 바이트 전체(span, docs/TESTING.md T66).

코드 조각(IPS)은 순정과 다른 바이트만 담는다. 그래서 우리 코드가 기대는 0바이트(문자열 끝, 빈 표, 낱말의 윗바이트)와 일부만 바꾼
명령의 나머지 바이트는 우리 자리로 잡히지 않아, 다른 프로젝트가 그 자리를 고쳐도 병합이 알아채지 못했다.
빌드는 armips가 쓴 바이트 전체를 구해(k3ee.build.written_span) 구획·Luma 자리 검사에 쓰고, 본체 도구 패키지에 `o` 줄로 넣는다.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from k3ee.build import BuildError, assemble, build_fragments, find_extracted, module_meta, written_span
from k3ee.ips import apply_ips, ips_ranges, make_ips
from k3ee.paths import ROOT

MODULES = ROOT / "modules"


def _source(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "patch.s"
    path.write_text(f'.nds\n.open "code.bin","patched_code.bin",0x100000\n{body}\n.close\n', encoding="utf-8")
    return path


def test_written_span_claims_every_byte_armips_writes(tmp_path):
    original = bytearray(0x100)
    original[0x20:0x24] = bytes.fromhex("0000a0e3")                 # mov r0, #0
    code = tmp_path / "code.bin"
    code.write_bytes(original)
    source = _source(tmp_path, ".org 0x100010\n.word 1\n.org 0x100020\nmov r0, #1\n.org 0x100030\n.ascii \"ab\"\n.byte 0")
    patched = assemble(code, source)
    diff = make_ips(bytes(original), patched, merge_gap=0)
    span = written_span(code, source, None, None, patched)
    # 바뀐 바이트: 낱말의 01, 명령의 첫 바이트, 글자 둘. 쓴 바이트: 낱말 4, 명령 4, 글자 둘 + 끝의 0
    assert ips_ranges(diff) == [(0x10, 0x11), (0x20, 0x21), (0x30, 0x32)]
    assert ips_ranges(span) == [(0x10, 0x14), (0x20, 0x24), (0x30, 0x33)]
    assert apply_ips(bytes(original), span) == patched


def test_written_span_refuses_a_patch_whose_result_depends_on_the_input(tmp_path):
    code = tmp_path / "code.bin"
    code.write_bytes(bytes(0x40))
    source = _source(tmp_path, ".org 0x100010\n.word 1")
    patched = assemble(code, source) + b"\x00"                       # 입력에 따라 길이가 다른 결과를 흉내 낸다
    with pytest.raises(BuildError, match="길이가 다르다"):
        written_span(code, source, None, None, patched)


def _need(module: str) -> dict:
    meta = module_meta(MODULES / module)
    try:
        find_extracted(meta["title_id"], meta["version"])
    except BuildError:
        pytest.skip("풀어 둔 원본이 없다")
    return meta


def test_module_spans_hold_their_fragment_and_only_add_original_bytes():
    meta = _need("mset")
    spans: dict[str, bytes] = {}
    frags = build_fragments(MODULES / "mset", meta, spans=spans)
    original = (find_extracted(meta["title_id"], meta["version"]) / "exefs" / "code.bin").read_bytes()
    assert set(spans) == set(frags)
    for name, frag in frags.items():
        patched, full = apply_ips(original, frag), apply_ips(original, spans[name])
        assert patched == full, name                                 # span을 걸어도 결과가 같다
        claimed = {o for a, b in ips_ranges(spans[name]) for o in range(a, b)}
        assert {o for a, b in ips_ranges(frag) for o in range(a, b)} <= claimed, name


def test_tool_package_span_lines(tool_package, release_package):
    lines = (tool_package / "index.txt").read_text(encoding="utf-8").splitlines()
    module, seen = None, 0
    for line in lines:
        kind, _, rest = line.partition(" ")
        if kind == "M":
            module = rest.split(" ")[0]
        elif kind == "o":
            frag, size, sha = rest.split(" ")
            span = (tool_package / "frags" / module / f"{frag}.span").read_bytes()
            assert len(span) == int(size) and hashlib.sha256(span).hexdigest() == sha
            ips = (tool_package / "frags" / module / f"{frag}.ips").read_bytes()
            meta = module_meta(MODULES / module)
            original = (find_extracted(meta["title_id"], meta["version"]) / "exefs" / "code.bin").read_bytes()
            assert apply_ips(original, span) == apply_ips(original, ips), f"{module}/{frag}"
            assert span != ips
            seen += 1
    assert seen >= 20                                                  # 코드 조각이 있는 모듈 거의 모두(T66: 22개)
    # C 관리 앱이 읽는 설치본 패키지에는 o 줄도 span 파일도 없다(C 앱은 모르는 줄을 거부한다)
    release = (release_package / "index.txt").read_text(encoding="utf-8").splitlines()
    assert not any(line.startswith("o ") for line in release)
    assert not list(release_package.rglob("*.span"))
