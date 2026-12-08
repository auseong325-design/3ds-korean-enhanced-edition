"""배지 뽑기 센터: 실기 시험용 본편 CIA(scripts/build_badge_base_cia.py)와 타이틀 아래 화면 가운데 맞춤(k3ee/badge_pics.py).

HOME 메뉴는 본편의 아이콘·배너만 읽으므로(docs/SHOP.md) 한국어 이름·약관 판·배너 한국 칸을 본편 CIA에 넣는다.
원본을 풀어 두지 않았거나 CIA를 만들지 않았으면 건너뛴다.
"""
import hashlib
import json
import struct

import pytest

from k3ee.paths import BUILD, EXTRACTED

BASE = EXTRACTED / "usa" / "0004000000153500_v4096"
UPDATE = EXTRACTED / "usa" / "0004000E00153500_v5136"
CIA = BUILD / "badge-arcade" / "cia" / "badge-arcade-usa-kor-base-v4097.cia"
KOREAN_UPDATE = BUILD / "badge-arcade" / "cia" / "badge-arcade-update-kor-v5136.cia"


def _exefs(exefs: bytes) -> dict[str, bytes]:
    out = {}
    for i in range(10):
        name = exefs[i * 0x10:i * 0x10 + 8].rstrip(b"\0").decode("ascii")
        offset, size = struct.unpack_from("<II", exefs, i * 0x10 + 8)
        if name:
            out[name] = exefs[0x200 + offset:0x200 + offset + size]
    return out


def _parts(ncch: bytes, tmp, name):
    from k3ee.paths import ROOT
    from k3ee.plaza_cia import ncch_parts
    path = tmp / f"{name}.cxi"
    path.write_bytes(ncch)
    return ncch_parts(ROOT / "tools/3dstool/3dstool.exe", path, tmp / name)


@pytest.mark.skipif(not (CIA.exists() and (BASE / "info.json").exists()), reason="본편 CIA를 만들지 않았거나 원본을 풀어 두지 않음")
def test_base_cia_changes_only_icon_and_banner(tmp_path):
    from k3ee.paths import ensure_boot9
    from k3ee.plaza_cia import TMD_TITLE_ID, TMD_VERSION
    from k3ee.plaza_manual import read_plain_cia
    from k3ee.swapdoodle_banner import KOREA_SLOT, read_cbmd
    ensure_boot9()
    info = json.loads((BASE / "info.json").read_text(encoding="utf-8"))["contents"]["0"]["files"]
    _certs, _ticket, tmd, contents = read_plain_cia(CIA)
    assert sorted(contents) == [0, 1]
    assert struct.unpack_from(">Q", tmd, TMD_TITLE_ID)[0] == 0x0004000000153500
    assert struct.unpack_from(">H", tmd, TMD_VERSION)[0] == 4097            # HOME 아이콘 캐시가 새로 읽게 본편 버전을 올린다
    parts = _parts(contents[0], tmp_path, "new")
    files = _exefs(parts["exefs"].read_bytes())
    assert sorted(files) == [".code", "banner", "icon", "logo"] or sorted(files) == [".code", "banner", "icon"]
    old_icon, old_banner = (BASE / "exefs" / "icon.bin").read_bytes(), (BASE / "exefs" / "banner.bin").read_bytes()
    icon, banner = files["icon"], files["banner"]
    # 아이콘: 한국어 칸과 약관 판 두 바이트만 다르다
    at = 8 + 7 * 0x200
    assert icon[at:at + 0x80].decode("utf-16-le").rstrip("\0") == "배지 뽑기 센터"
    assert (old_icon[0x202D], old_icon[0x202C]) == (1, 3) and (icon[0x202D], icon[0x202C]) == (1, 0)
    assert icon[0x2028] == old_icon[0x2028] and icon[0x2028] & 0x08          # 약관 동의 요구 표시는 그대로
    same = bytearray(icon)
    same[at:at + 0x200] = old_icon[at:at + 0x200]
    same[0x202C:0x202E] = old_icon[0x202C:0x202E]
    assert bytes(same) == old_icon
    # 배너: 한국 칸이 생기고 그 앞은 원본과 같다
    old_offsets, old_cwav = read_cbmd(old_banner)
    offsets, _cwav = read_cbmd(banner)
    assert old_offsets[KOREA_SLOT] == 0 and offsets[KOREA_SLOT] and banner[0x88:old_cwav] == old_banner[0x88:old_cwav]
    # 실행 파일·확장 헤더·RomFS·설명서는 소유자 원본 CIA의 것과 바이트가 같다
    from k3ee.plaza_cia import read_cia, source_cia
    try:
        source = source_cia(BASE)
    except FileNotFoundError:
        pytest.skip("소유자 원본 CIA가 없음")
    _c, _t, _m, apps = read_cia(source, tmp_path / "source")
    old = _parts(apps[0].read_bytes(), tmp_path, "old")
    old_files = _exefs(old["exefs"].read_bytes())
    assert old_files["icon"] == old_icon and old_files["banner"] == old_banner
    assert {k: v for k, v in files.items() if k not in ("icon", "banner")} == {k: v for k, v in old_files.items() if k not in ("icon", "banner")}
    assert parts["exh"].read_bytes() == old["exh"].read_bytes() and parts["romfs"].read_bytes() == old["romfs"].read_bytes()
    assert contents[1] == apps[1].read_bytes()
    del info


@pytest.mark.skipif(not (UPDATE / "romfs" / "region_USA" / "layout" / "MnTitleStartD.szs").exists(), reason="업데이트 원본을 풀어 두지 않음")
def test_title_screen_panes_move_and_nothing_else_changes():
    from k3ee import sarc
    from k3ee.badge_pics import PANE_SHIFTS, pane_positions, shift_panes
    for (region, name), shifts in PANE_SHIFTS.items():
        original = (UPDATE / "romfs" / region / "layout" / f"{name}.szs").read_bytes()
        new = shift_panes(original, shifts)
        assert new[:16] == original[:16] or new[4:8] == original[4:8]         # Yaz0 머리의 풀린 크기 유지
        old_files, new_files = sarc.read(sarc.yaz0_decompress(original)), sarc.read(sarc.yaz0_decompress(new))
        assert list(old_files) == list(new_files)
        changed = [k for k in old_files if old_files[k] != new_files[k]]
        assert changed == [f"blyt/{name}.bflyt"]
        a, b = old_files[changed[0]], new_files[changed[0]]
        before, after = pane_positions(a), pane_positions(b)
        assert before.keys() == after.keys()
        spans = []
        for pane, (dx, dy) in shifts.items():
            at, x, y = before[pane]
            assert after[pane] == (at, x + dx, y + dy)
            spans.append((at, at + 8))
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        assert len(a) == len(b) and diff and all(any(lo <= i < hi for lo, hi in spans) for i in diff)
    # 가운데 맞춤 값: 실기에서 잰 줄의 좌우 끝(저작권 102–251, 시작 문구 71–239)이 화면 가운데 160에 오게
    assert abs((102 + 251) / 2 + PANE_SHIFTS["region_common", "MnTitleD"]["CT"][0] - 160) <= 0.5
    assert abs((71 + 239) / 2 + PANE_SHIFTS["region_USA", "MnTitleStartD"]["SignAllPos"][0] - 160) <= 0.5


@pytest.mark.skipif(not KOREAN_UPDATE.exists(), reason="업데이트 CIA v5136을 만들지 않음")
def test_update_cia_code_matches_the_declared_layout(tmp_path):
    """확장 헤더가 선언한 코드 배치(텍스트·읽기 전용·데이터 끝)가 ExeFS .code 길이와 맞는다. 번역표를 붙인 CIA를 그릇으로 쓰고
    번역표 없이 다시 빌드하면 늘어난 데이터 칸이 남아 어긋났다(2026-12-07)."""
    from k3ee.paths import ensure_boot9
    from k3ee.plaza_manual import read_plain_cia
    ensure_boot9()
    _c, _t, _tmd, contents = read_plain_cia(KOREAN_UPDATE)
    parts = _parts(contents[0], tmp_path, "upd")
    exh = parts["exh"].read_bytes()
    code = len(_exefs(parts["exefs"].read_bytes())[".code"])
    data_addr, data_pages, data_size, bss = struct.unpack_from("<4I", exh, 0x30)
    assert exh[0x0D] & 1 == 0                      # 압축하지 않은 코드
    assert data_addr + data_pages * 0x1000 == 0x100000 + code
    assert data_size <= data_pages * 0x1000
    original = (UPDATE / "exheader.bin").read_bytes()
    assert exh[0x10:0x30] == original[0x10:0x30]   # 텍스트·읽기 전용 칸은 원본 그대로
    o_addr, o_pages, _o_size, o_bss = struct.unpack_from("<4I", original, 0x30)
    # 데이터+BSS가 끝나는 자리는 원본과 같다(번역표를 붙이면 BSS를 데이터로 바꿔 그 뒤에 붙인다)
    assert data_addr == o_addr and data_addr + data_pages * 0x1000 + ((bss + 0xFFF) & ~0xFFF) >= o_addr + o_pages * 0x1000 + ((o_bss + 0xFFF) & ~0xFFF)


@pytest.mark.skipif(not KOREAN_UPDATE.exists(), reason="업데이트 CIA v5136을 만들지 않음")
def test_update_cia_carries_the_shifted_title_layouts(tmp_path):
    from k3ee import sarc
    from k3ee.badge_pics import PANE_SHIFTS, pane_positions
    from k3ee.paths import ROOT, ensure_boot9
    from k3ee.plaza_manual import read_plain_cia
    import subprocess
    ensure_boot9()
    _c, _t, _tmd, contents = read_plain_cia(KOREAN_UPDATE)
    parts = _parts(contents[0], tmp_path, "upd")
    out = tmp_path / "romfs"
    subprocess.run([str(ROOT / "tools/3dstool/3dstool.exe"), "-xvtf", "romfs", str(parts["romfs"]), "--romfs-dir", str(out)],
                   check=True, capture_output=True)
    for (region, name), shifts in PANE_SHIFTS.items():
        old = pane_positions(sarc.read(sarc.yaz0_decompress((UPDATE / "romfs" / region / "layout" / f"{name}.szs").read_bytes()))[f"blyt/{name}.bflyt"])
        new = pane_positions(sarc.read(sarc.yaz0_decompress((out / region / "layout" / f"{name}.szs").read_bytes()))[f"blyt/{name}.bflyt"])
        for pane, (dx, dy) in shifts.items():
            assert new[pane][1:] == (old[pane][1] + dx, old[pane][2] + dy)
        assert {k: v for k, v in new.items() if k not in shifts} == {k: v for k, v in old.items() if k not in shifts}
