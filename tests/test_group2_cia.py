"""닌텐도 비디오·어느새 TV·애니메이션 채널 한국어 본편 CIA(scripts/build_group2_cia.py): HOME 이름(SMDH 한국어 칸)·배너 한국 칸·
한국어 전자 설명서(k3ee/group2_manual.py). 원본·앱 화면(app-shots)·소유자 CIA가 없으면 그것이 필요한 시험은 건너뛴다."""
from __future__ import annotations

import importlib
import importlib.util
import json
import struct

import pytest

from k3ee.bcma import Layout, check_bcma, read_bcma
from k3ee.paths import EXTRACTED, ROOT

spec = importlib.util.spec_from_file_location("build_group2_cia", ROOT / "scripts" / "build_group2_cia.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)

MODULES = sorted(builder.APPS)
KOR_INFO = EXTRACTED / "kor" / "0004001000027000_v7168" / "content1" / "romfs" / "Manual.bcma"
BANNERS = {  # 모듈: (본뜬 칸, 바꾼 텍스처)
    "nintendo-video": (9, "COMMON1"),
    "itsunoma-tv": (0, "COMMON1"),
}


def _base(module):
    base = EXTRACTED / builder.APPS[module][0]
    if not (base / "exefs" / "icon.bin").exists():
        pytest.skip("원본을 풀어 두지 않음")
    return base


def _manual_spec(module):
    from k3ee.group2_manual import SPECS
    spec = SPECS[module]
    if not ((EXTRACTED / spec.source).exists() and KOR_INFO.exists() and list(spec.app_shots.glob("*.png"))):
        pytest.skip("설명서 원본·앱 화면을 풀어 두지 않음")
    return spec


@pytest.fixture(scope="module")
def manuals():
    from k3ee.group2_manual import build_default
    cache = {}

    def get(module):
        _manual_spec(module)
        if module not in cache:
            cache[module] = build_default(module)
        return cache[module]
    return get


@pytest.mark.parametrize("module", MODULES)
def test_smdh_only_korean_slot_changes(module):
    icon = (_base(module) / "exefs" / "icon.bin").read_bytes()
    name = builder.APPS[module][3]
    new = builder.korean_smdh(icon, name)
    at = 8 + 7 * 0x200
    assert len(new) == len(icon)
    assert new[:at] == icon[:at] and new[at + 0x200:] == icon[at + 0x200:]
    assert not icon[at:at + 0x200].strip(b"\0")                      # 원본 한국어 칸은 비어 있다
    assert new[at:at + 0x80].decode("utf-16-le").rstrip("\0") == name
    assert new[at + 0x80:at + 0x180].decode("utf-16-le").rstrip("\0") == name
    assert new[at + 0x180:at + 0x200].decode("utf-16-le").rstrip("\0") == "Nintendo"


@pytest.mark.parametrize("module", sorted(BANNERS))
def test_banner_adds_only_korean_slot(module):
    from k3ee.cbmd import model
    from k3ee.cgfx import textures
    from k3ee.swapdoodle_banner import KOREA_SLOT, _model, read_cbmd

    original = (_base(module) / "exefs" / "banner.bin").read_bytes()
    mod, fn = builder.APPS[module][4].split(":")
    new = getattr(importlib.import_module(mod), fn)(original)
    old_offsets, old_cwav = read_cbmd(original)
    offsets, cwav = read_cbmd(new)
    assert not old_offsets[KOREA_SLOT] and offsets[KOREA_SLOT]
    assert [o for i, o in enumerate(offsets) if i != KOREA_SLOT] == [o for i, o in enumerate(old_offsets) if i != KOREA_SLOT]
    head, old_head = bytearray(new[:old_cwav]), bytearray(original[:old_cwav])
    for at in (0x08 + 4 * KOREA_SLOT, 0x84):                              # 머리에서는 한국 칸·CWAV 위치만 바뀐다
        head[at:at + 4] = old_head[at:at + 4] = bytes(4)
    assert head == old_head
    assert new[cwav:] == original[old_cwav:]                             # 소리 그대로
    slot, name = BANNERS[module]
    base_model, korean = model(original, slot), _model(new, offsets, cwav, KOREA_SLOT)
    assert len(korean) == len(base_model)
    old_tex, new_tex = textures(base_model), textures(korean)
    assert old_tex == new_tex
    _, _, _, at, size = new_tex[name]
    assert korean[at:at + size] != base_model[at:at + size]
    assert korean[:at] == base_model[:at] and korean[at + size:] == base_model[at + size:]   # 로고 텍스처만 다르다


@pytest.mark.parametrize("module", MODULES)
def test_manual_korean_slot_official_bcmainfo_and_listed_pictures(module, manuals):
    spec = _manual_spec(module)
    manual, report = manuals(module)
    assert report["problems"] == []
    arcs = read_bcma(manual)
    original = read_bcma((EXTRACTED / spec.source).read_bytes())
    assert list(arcs) == ["BcmaInfo.arc", "KOR_ko_index.arc", "KOR_ko_large.arc", "KOR_ko_small.arc", "KOR_ko_texture.arc"]
    assert arcs["BcmaInfo.arc"] == read_bcma(KOR_INFO.read_bytes())["BcmaInfo.arc"]
    assert check_bcma(manual) == []
    for part in ("large", "small"):
        assert sorted(arcs[f"KOR_ko_{part}.arc"]) == sorted(original[f"{spec.prefix}_{part}.arc"])
    merged = {}
    for arc in (f"{spec.prefix}_texture.arc", *spec.merge):
        merged.update(original[arc])
    texture = arcs["KOR_ko_texture.arc"]
    assert set(texture) == set(merged)
    changed = sorted(p.split("/")[-1][:-6] for p in merged if texture[p] != merged[p])
    recipe = json.loads((spec.module_dir / "pictures.json").read_text(encoding="utf-8"))
    assert changed == sorted(k for k in recipe if not k.startswith("_"))
    pages = json.loads((spec.module_dir / "pages.json").read_text(encoding="utf-8"))
    index = Layout(arcs["KOR_ko_index.arc"]["blyt/Index.bclyt"])
    for name, text in pages["titles"].items():
        assert index.find(name).text == text


def _ncch_region(ncch: bytes, at: int) -> bytes:
    offset, size = struct.unpack_from("<II", ncch, at)
    return ncch[offset * 0x200:(offset + size) * 0x200]


@pytest.mark.parametrize("module", MODULES)
def test_cia_changes_only_icon_banner_and_manual(module, manuals, tmp_path):
    from k3ee.plaza_cia import read_cia, source_cia, tmd_chunks
    from k3ee.plaza_manual import read_plain_cia

    base = _base(module)
    try:
        source = source_cia(base)
    except (FileNotFoundError, ValueError):
        pytest.skip("소유자 원본 CIA 없음")
    manual, _ = manuals(module)
    _, title_id, version, name, banner_fn = builder.APPS[module]
    info = builder.build(module, out=tmp_path, manual=manual)
    _, _, tmd, contents = read_plain_cia(info["path"])
    _, _, _, old_apps = read_cia(source, tmp_path / "source")             # 원본은 CIA 콘텐츠 암호(타이틀 키) 안에 평문 NCCH
    old_contents = {i: p.read_bytes() for i, p in old_apps.items()}
    assert struct.unpack_from(">Q", tmd, 0x18C)[0] == title_id and struct.unpack_from(">H", tmd, 0x1DC)[0] == version
    assert [c["index"] for c in tmd_chunks(tmd)] == [0, 1] and all(not c["type"] & 1 for c in tmd_chunks(tmd))
    program, old_program = contents[0], old_contents[0]
    assert program[0x200:0xA00] == old_program[0x200:0xA00]                       # 확장 헤더 그대로
    assert _ncch_region(program, 0x1B0) == _ncch_region(old_program, 0x1B0)      # RomFS 그대로
    new_files, old_files = (dict(builder.exefs_files(_ncch_region(n, 0x1A0))) for n in (program, old_program))
    assert sorted(new_files) == sorted(old_files)
    for key in old_files:
        if key == "icon":
            assert new_files[key] == builder.korean_smdh(old_files[key], name)
        elif key == "banner" and banner_fn:
            mod, fn = banner_fn.split(":")
            assert new_files[key] == getattr(importlib.import_module(mod), fn)(old_files[key])
        else:
            assert new_files[key] == old_files[key], key                       # .code·logo 그대로
    assert manual in contents[1]
