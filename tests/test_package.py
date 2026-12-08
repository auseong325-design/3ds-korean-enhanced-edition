"""관리 앱 패키지(k3ee/package.py)와 코드 조각(k3ee/build.py build_fragments)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from k3ee.build import BuildError, _with_defines, build_fragments, find_extracted
from k3ee.ips import apply_ips, ips_ranges
from k3ee.package import build_package, cdn_title, cia_info
from k3ee.paths import CONFIGS, DUMPS, EXTRACTED

ROOT = Path(__file__).resolve().parent.parent
FEATURES = json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))

needs_workspace = pytest.mark.skipif(not EXTRACTED.is_dir() or not (DUMPS / "nus").is_dir(), reason="workspace 없음")


def test_define_switch_is_replaced_once_and_only_whole_names():
    source = "OPT_A equ 1 ; 설명\nOPT_AB equ 1\n.if OPT_A\n.endif\n"
    assert _with_defines(source, {"OPT_A": 0}) == "OPT_A equ 0 ; 설명\nOPT_AB equ 1\n.if OPT_A\n.endif\n"
    with pytest.raises(BuildError):
        _with_defines(source, {"OPT_MISSING": 0})


def test_features_reference_existing_modules_and_fragments():
    ids = [f["id"] for f in FEATURES["features"]]
    assert len(ids) == len(set(ids))
    for feature in FEATURES["features"]:
        assert set(feature.get("requires", [])) <= set(ids)
        for part in feature["parts"]:
            meta = json.loads((ROOT / "modules" / part["module"] / "module.json").read_text(encoding="utf-8"))
            assert set(part.get("fragments", [])) <= set(meta.get("fragments", {})), feature["id"]
        for text in (feature["label"], feature["summary"], feature.get("note", "")):
            assert "\n" not in text and "—" not in text      # 색인은 줄 단위이고, 긴 줄표는 본체 글꼴에 없을 수 있다


@needs_workspace
@pytest.mark.parametrize("name", ["home-menu", "mset"])
def test_fragments_are_disjoint_and_rebuild_the_full_patch(name):
    module = ROOT / "modules" / name
    meta = json.loads((module / "module.json").read_text(encoding="utf-8"))
    original = (find_extracted(meta["title_id"], meta["version"]) / "exefs" / "code.bin").read_bytes()
    fragments = build_fragments(module)                 # 겹치거나 합이 전체와 다르면 여기서 BuildError
    assert set(fragments) == set(meta["fragments"])
    seen: set[int] = set()
    for patch in fragments.values():
        applied = apply_ips(original, patch)
        for start, end in ips_ranges(patch):
            assert not seen & set(range(start, end))
            seen |= set(range(start, end))
            assert all(applied[i] != original[i] for i in range(start, end))    # 바뀐 바이트만 담는다


@needs_workspace
def test_home_menu_theme_fragment_alone_changes_only_theme_code():
    """기능을 따로 켰을 때 다른 기능의 코드(미버스 동굴 0x225688~, 미국 분기표)는 건드리지 않는다."""
    fragments = build_fragments(ROOT / "modules" / "home-menu")
    theme = {offset + 0x100000 for start, end in ips_ranges(fragments["theme"]) for offset in range(start, end)}
    assert theme and all(0x220944 <= address < 0x220994 or 0x280BD4 <= address < 0x280BD8 for address in theme)
    miiverse = {offset + 0x100000 for start, end in ips_ranges(fragments["miiverse"]) for offset in range(start, end)}
    assert any(0x225688 <= address < 0x22580C for address in miiverse)
    guard = {offset + 0x100000 for start, end in ips_ranges(fragments["guard"]) for offset in range(start, end)}
    assert guard and all(0x23313C <= address < 0x23313C + 48 for address in guard)


@needs_workspace
def test_package_index_pins_cdn_files_and_lists_every_file(stock_package):
    out, summary = stock_package                 # tests/conftest.py: build_package(stamp="test")를 실행마다 한 번
    lines = (out / "index.txt").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "k3ee-pkg 1" and lines[1] == "build test"
    assert all(line.isascii() or line[0] in "TMEsnAJjLODmHhYZz" for line in lines)

    module = None
    listed = 0
    for line in lines:
        kind, _, rest = line.partition(" ")
        if kind == "M":
            module = rest.split(" ")[0]
        elif kind == "F":
            size, digest, rel = rest.split(" ", 2)
            data = (out / "files" / module / rel).read_bytes()
            assert len(data) == int(size) and hashlib.sha256(data).hexdigest() == digest
            listed += 1
        elif kind == "G":
            name, size, digest = rest.split(" ")
            data = (out / "frags" / module / f"{name}.ips").read_bytes()
            assert len(data) == int(size) and hashlib.sha256(data).hexdigest() == digest
    assert listed == sum(1 for p in (out / "files").rglob("*") if p.is_file())
    assert summary["titles"] and {f"E {f['id']}" for f in FEATURES["features"]} <= {" ".join(line.split(" ")[:2]) for line in lines}

    # 순정 타이틀: 색인의 해시는 CDN에서 받은 파일 그대로의 것이다
    version, title_lines = cdn_title("000400300000F602")
    src = sorted((DUMPS / "nus").glob("000400300000F602_v*"))[-1]
    assert f"T 000400300000F602 {version} N" in title_lines[0]
    _, tmd_size, tmd_sha, cetk_size, cetk_sha = title_lines[1].split(" ")
    assert (int(tmd_size), tmd_sha) == ((src / "tmd").stat().st_size, hashlib.sha256((src / "tmd").read_bytes()).hexdigest())
    assert (int(cetk_size), cetk_sha) == ((src / "cetk").stat().st_size, hashlib.sha256((src / "cetk").read_bytes()).hexdigest())
    for line in title_lines[2:]:
        _, content_id, _index, size, digest = line.split(" ")
        assert hashlib.sha256((src / content_id).read_bytes()).hexdigest() == digest and (src / content_id).stat().st_size == int(size)
    for line in title_lines:
        assert line in lines

    # 본체에 원래 있는 타이틀(패치 대상)은 설치 목록에 들어가면 안 된다 — 관리 앱이 지울 수 있는 것은 설치 목록뿐이다
    installs = {line.split(" ")[1] for line in lines if line.startswith("T ")}
    assert not installs & {"000400300000A902", "0004001000027000", "0004001000027800"}


def test_cia_info_reads_title_id_and_version(tmp_path):
    import struct

    tmd = bytearray(0xB04 + 0x30)
    struct.pack_into(">I", tmd, 0, 0x00010004)
    tmd[0x18C:0x194] = bytes.fromhex("0004000E00027800")
    struct.pack_into(">H", tmd, 0x1DC, 14464)
    pad = lambda data: data + bytes(-len(data) % 64)  # noqa: E731
    header = struct.pack("<IHHIIIIQ", 0x2020, 0, 0, 0xA00, 0x350, len(tmd), 0, 4) + bytes(0x2000)
    path = tmp_path / "a.cia"
    path.write_bytes(pad(header) + pad(bytes(0xA00)) + pad(bytes(0x350)) + pad(bytes(tmd)) + b"data")
    assert cia_info(path) == ("0004000E00027800", 14464)
