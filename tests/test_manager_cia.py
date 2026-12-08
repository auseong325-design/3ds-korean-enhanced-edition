"""관리 앱 설치형 CIA(k3ee/manager_cia.py, docs/MANAGER.md 10절).

타이틀 ID 대조, 아이콘·이름(SMDH), CIA 정리(무작위 값 고정)는 늘 시험한다. makerom·ctrtool과 빌드된 ELF가 있으면 두 번 빌드해
같은 바이트인지, 되읽어 제목·미디어·권한·TMD·콘텐츠 해시·RomFS가 맞는지 본다. 빌드해 둔 개발 빌드가 있으면 그것도 되읽는다.
"""
import hashlib
import json
import struct
from pathlib import Path

import pytest

from k3ee import manager_cia as m
from k3ee.paths import BUILD, ROOT

ELF = ROOT / "apps/k3ee-manager/k3ee.elf"
ROMFS = ROOT / "apps/k3ee-manager/romfs"
DEV = BUILD / "manager-20261130-cia"
TOOLS = m.MAKEROM.exists() and m.CTRTOOL.exists()
EXPECTED_SERVICES = ["APT:U", "cfg:u", "fs:USER", "gsp::Gpu", "hid:USER", "ptm:u", "am:app"]


def _font_ok() -> bool:
    try:
        from k3ee.badge_pics import font
        font(20)
        return True
    except (FileNotFoundError, OSError):
        return False


def test_title_id_comes_from_titles_json_and_is_clear():
    entry = m.title_entry()
    assert entry["id"] == "000400000FD3EE00" and entry["region"] == "common" and int(entry["unique_id"], 16) == 0xFD3EE
    result = m.check_title_id(entry["id"])
    assert result["unique_id"] == 0xFD3EE and result["checked"]["titles.json"] > 90
    # 고유 ID가 같으면(카테고리가 달라도) 거절, 구간 밖·응용 프로그램 아님·변형 비트도 거절
    for bad, known in [("000400000FD3EE00", {"x": {"0004000E0FD3EE00"}}), ("0004000000153500", {}),
                       ("0004001000027800", {}), ("000400000FD3EE01", {}), ("000400000FF40000", {}), ("000400002FD3EE00", {})]:
        with pytest.raises(ValueError):
            m.check_title_id(bad, known)
    assert m.check_title_id("000400000FD3EE00", {"x": {"0004000000153500"}})["unique_id"] == 0xFD3EE


def test_rsf_declares_only_standard_app_access():
    rsf = m.RSF.read_text(encoding="utf-8")
    services = rsf.split("ServiceAccessControl:", 1)[1].split("SystemControlInfo:", 1)[0]
    assert [line.strip()[2:] for line in services.splitlines() if line.strip().startswith("- ")] == EXPECTED_SERVICES
    for forbidden in ("am:net", "am:u", "am:sys", "http:C", "soc:U", "ac:u", "ns:s", "ptm:sysm", "SystemSaveData", "CategorySystemApplication"):
        assert forbidden not in rsf
    assert "UseOnSD                 : true" in rsf and "MemoryType              : Application" in rsf
    assert "Logo                    : None" in rsf and "UniqueId                : $(UNIQUE_ID)" in rsf


@pytest.mark.skipif(not _font_ok(), reason="Noto Sans KR 글꼴 없음")
def test_smdh_names_and_icons():
    large, small = m.icon_images()
    assert large.size == (48, 48) and small.size == (24, 24)
    data = m.smdh(large, small)
    assert len(data) == 0x36C0 and data[:4] == b"SMDH"

    def name(lang: int, offset: int, cap: int) -> str:
        raw = data[0x8 + lang * 0x200 + offset: 0x8 + lang * 0x200 + offset + cap]
        return raw.decode("utf-16-le").split("\0", 1)[0]

    assert name(7, 0, 0x80) == "k3ee 관리" and name(7, 0x80, 0x100) == "3DS 한국판 기능 복원 관리 (설치형)"
    assert name(7, 0x180, 0x80) == "3DS Korean Enhanced Edition" and name(1, 0, 0x80) == "k3ee manager"
    assert struct.unpack_from("<I", data, 0x2028)[0] == 1 and struct.unpack_from("<I", data, 0x2018)[0] == 0x7FFFFFFF
    # 타일 배치를 되돌려 원래 그림과 같은지(RGB565로 줄인 값)
    tiled = data[0x24C0:0x24C0 + 0x1200]
    px = large.load()
    for y in range(48):
        for x in range(48):
            at = (((y // 8) * 6 + x // 8) * 64 + m._morton(x % 8, y % 8)) * 2
            r, g, b = px[x, y]
            assert struct.unpack_from("<H", tiled, at)[0] == (r >> 3) << 11 | (g >> 2) << 5 | b >> 3
    assert m.smdh(*m.icon_images()) == data                                   # 다시 그려도 같은 바이트


def _fake_cia(seed: int) -> bytes:
    """makerom이 만드는 꼴의 CIA: 무작위 칸만 seed로 다르다."""
    import random
    rng = random.Random(seed)
    cert = bytes(0xA00)
    ticket = bytearray(0x350)
    struct.pack_into(">I", ticket, 0, 0x10004)
    ticket[4:0x104] = bytes(rng.randrange(256) for _ in range(0x100))
    ticket[0x1BF:0x1CF] = bytes(rng.randrange(256) for _ in range(16))
    ticket[0x1D0:0x1D8] = bytes(rng.randrange(256) for _ in range(8))
    ticket[0x1DC:0x1E4] = bytes.fromhex("000400000FD3EE00")
    content = bytes(range(256)) * 40
    tmd = bytearray(0xB04 + 0x30)
    struct.pack_into(">I", tmd, 0, 0x10004)
    tmd[4:0x104] = bytes(rng.randrange(256) for _ in range(0x100))
    tmd[0x18C:0x194] = bytes.fromhex("000400000FD3EE00")
    struct.pack_into(">H", tmd, 0x1DE, 1)
    struct.pack_into(">IHHQ", tmd, 0xB04, rng.randrange(1 << 32), 0, 0, len(content))
    tmd[0xB14:0xB34] = hashlib.sha256(content).digest()
    header = struct.pack("<IHHIIIIQ", 0x2020, 0, 0, len(cert), len(ticket), len(tmd), 0, len(content)) + bytes(0x2000)
    out = bytearray()
    for part in (header, cert, bytes(ticket), bytes(tmd)):
        out += part + bytes(m._align64(len(part)) - len(part))
    return bytes(out + content)


needs_dump = pytest.mark.skipif(not (ROOT / "workspace/dumps/nus").is_dir() or not (ROOT / "workspace/private/boot9.bin").exists(),
                                reason="CDN 덤프·boot9 없음")


@needs_dump
def test_logo_is_the_korean_system_settings_logo_unchanged():
    """HOME 메뉴는 로고 내용을 확인한다(바꾸면 PANIC, MANAGER.md 10절). 한국판 본체 설정 CDN 원본의 로고를 바이트 그대로 쓴다."""
    from k3ee import lz
    logo = m.korean_logo_source()
    assert len(logo) == 0x2000 and logo[0] == 0x11 and lz.decompress(logo)[:4] == b"darc"
    assert m.korean_logo_source() == logo


def test_normalize_removes_makerom_randomness():
    a, b = m.normalize_cia(_fake_cia(1)), m.normalize_cia(_fake_cia(2))
    assert a == b
    read = m.read_cia(a)
    assert read["problems"] == [] and read["title_id"] == "000400000FD3EE00" and read["chunks"][0]["id"] == 0
    assert m.normalize_cia(a) == a                                             # 두 번 해도 같다


needs_build = pytest.mark.skipif(not (TOOLS and ELF.exists() and (ROMFS / "pkg" / "index.txt").exists() and _font_ok()
                                     and (ROOT / "workspace/private/boot9.bin").exists()),
                                 reason="makerom·ctrtool·빌드된 ELF·패키지·글꼴 중 없는 것이 있음")


def _check_built(folder: Path, work: Path) -> dict:
    """빌드 결과를 되읽어 확인한다. ctrtool로 푼 것을 돌려준다."""
    cia = (folder / "k3ee-manager.cia").read_bytes()
    cxi = (folder / "k3ee-manager.cxi").read_bytes()
    read = m.read_cia(cia)
    assert read["problems"] == [] and read["title_id"] == "000400000FD3EE00" and read["version"] == 0
    assert len(read["chunks"]) == 1 and read["chunks"][0]["type"] == 0 and read["ncch"] == cxi
    s = m.cia_sections(cia)
    assert cia[s["ticket"][0] + 0x1BF: s["ticket"][0] + 0x1D8] == bytes(0x19)   # 타이틀 키·티켓 ID 0
    (work / "app.cxi").write_bytes(cxi)
    info = m.ctrtool_info(work / "app.cxi")
    assert m.field(info, "Title id") == "000400000fd3ee00" and m.field(info, "Program id").startswith("000400000fd3ee00")
    assert m.field(info, "Product code") == m.PRODUCT_CODE and m.field(info, "Name") == "k3ee"
    assert "[sd app]" in m.field(info, "Flags") or "[sd app]" in info
    assert "Crypto Key           None" in info
    assert m.services(info) == EXPECTED_SERVICES
    assert m.fs_access(info) == ["Direct SDMC", "Direct SDMC (Write Only)"]
    assert m.field(info, "Ext savedata id") == "0x0000000000000000" and m.field(info, "Accessible Savedata Ids") == "None"
    assert "APPLICATION" in m.field(info, " > Memory Type") or "Memory Type:         APPLICATION" in info
    parts = m.ctrtool_extract(work / "app.cxi", work / "x")
    assert (parts["exefs"] / "icon.bin").read_bytes() == (folder / "k3ee-manager.smdh").read_bytes() == read["meta_icon"]
    assert not (parts["exefs"] / "banner.bin").exists()
    head = cxi[:0x200]
    offset, size = (v * 0x200 for v in struct.unpack_from("<II", head, 0x198))
    assert cxi[offset:offset + size] == (folder / "k3ee-manager.logo").read_bytes()   # NCCH 로고 영역 = 투명 로고
    assert hashlib.sha256(cxi[offset:offset + size]).digest() == head[0x130:0x150]
    return parts


@needs_build
def test_build_twice_is_identical_and_reads_back(tmp_path):
    first = m.build_cia(ELF, ROMFS, tmp_path / "a")
    second = m.build_cia(ELF, ROMFS, tmp_path / "b")
    assert first == second
    for name in ("k3ee-manager.cia", "k3ee-manager.cxi", "k3ee-manager.smdh"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name
    parts = _check_built(tmp_path / "a", tmp_path)
    got = {p.relative_to(parts["romfs"]).as_posix(): p.read_bytes() for p in parts["romfs"].rglob("*") if p.is_file()}
    want = {p.relative_to(ROMFS).as_posix(): p.read_bytes() for p in ROMFS.rglob("*") if p.is_file()}
    assert got == want                                                        # RomFS = 3dsx와 같은 패키지
    code = (parts["exefs"] / "code.bin").read_bytes()
    assert len(code) > 0x40000                                                # 같은 ELF의 코드(압축 풀림)


@pytest.mark.skipif(not (TOOLS and (DEV / "cia-build.json").exists()), reason="설치형 개발 빌드를 만들지 않음")
def test_dev_build_folder_reads_back(tmp_path):
    summary = json.loads((DEV / "cia-build.json").read_text(encoding="utf-8"))
    cia = (DEV / "k3ee-manager.cia").read_bytes()
    assert hashlib.sha256(cia).hexdigest() == summary["cia"] and len(cia) == summary["cia_size"]
    assert hashlib.sha256((DEV / "k3ee-manager.cxi").read_bytes()).hexdigest() == summary["cxi"]
    parts = _check_built(DEV, tmp_path)
    index = (parts["romfs"] / "pkg" / "index.txt").read_text(encoding="utf-8").splitlines()
    assert index[1] == summary["package_build"]
    assert summary["package_build"].encode() in (DEV / "k3ee.3dsx").read_bytes()       # 옆의 3dsx와 같은 패키지
