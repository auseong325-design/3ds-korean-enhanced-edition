"""Luma 호환 점검(k3ee/luma_compat.py): v13.5의 IPS 규칙, boot.firm 버전 읽기, SD 점검."""
from pathlib import Path

from k3ee.ips import make_ips
from k3ee.luma_compat import TESTED, check_ips, check_sd, firm_version


def test_ips_rules_of_luma_13_5():
    body = b"PATCH" + bytes([0, 0, 0x10, 0, 2]) + b"AB"
    assert check_ips(body + b"EOF") is None
    assert check_ips(body + b"EOF" + bytes([0, 0x20, 0])) is None              # 새 코드 크기(3바이트)는 된다
    for tail in (1, 2, 4, 7):
        assert "꼬리" in check_ips(body + b"EOF" + bytes(tail))                 # 그 밖의 꼬리는 loader가 멈춘다
    assert "EOF" in check_ips(body)
    assert check_ips(b"PATCH" + bytes([0, 0, 0x10, 0, 0, 0, 4, 0xFF]) + b"EOF") is None   # RLE
    assert "밖" in check_ips(body + b"EOF", max_size=0x11)
    assert "머리" in check_ips(b"PATCX" + b"EOF")


def test_our_ips_writer_passes():
    original = bytes(0x100)
    changed = bytearray(original)
    changed[0x10:0x14] = b"K3EE"
    changed[0x80:0xC0] = b"\x01" * 0x40
    assert check_ips(make_ips(original, bytes(changed)), max_size=0x100) is None


def test_firm_version():
    assert firm_version(b"xx\0CTRNAND\0Luma3DS v13.5 configuration\0") == "v13.5"
    assert firm_version(b"Luma3DS v13.3.3 configuration") == "v13.3.3"
    assert firm_version(b"no luma here") is None


def _sd(tmp_path: Path, version: str, ips: bytes, config: str) -> Path:
    (tmp_path / "luma" / "titles" / "0004000000ABCD00").mkdir(parents=True)
    (tmp_path / "luma" / "sysmodules").mkdir(parents=True)
    (tmp_path / "boot.firm").write_bytes(b"FIRM....Luma3DS " + version.encode() + b" configuration\0")
    (tmp_path / "luma" / "titles" / "0004000000ABCD00" / "code.ips").write_bytes(ips)
    (tmp_path / "luma" / "config.ini").write_text(config, encoding="utf-8")
    return tmp_path


def test_check_sd_reports_bad_ips_config_and_unknown_version(tmp_path):
    sd = _sd(tmp_path, "v99.0", b"PATCH" + b"EOF" + b"\0", "enable_game_patching = 0\nenable_external_firm_and_modules = 1\n")
    report = check_sd(sd)
    assert report.version == "v99.0"
    assert any("code.ips" in p and "꼬리" in p for p in report.problems)
    assert any("enable_game_patching" in p for p in report.problems)
    assert any("v99.0" in n for n in report.notes)


def test_check_sd_clean(tmp_path):
    sd = _sd(tmp_path, TESTED[-1], b"PATCH" + b"EOF", "enable_game_patching = 1\nenable_external_firm_and_modules = 1\n")
    report = check_sd(sd)
    assert report.problems == [] and report.version == TESTED[-1]
