"""SD의 Luma3DS(boot.firm)와 이 프로젝트 파일의 호환 점검.

Luma 업데이트(예: Universal-Updater)는 이 프로젝트가 기대는 Luma 동작을 바꿀 수 있다. 실제로 v13.5(2026-11)는
IPS 해석을 엄격하게 바꿨다: EOF 뒤 꼬리는 0바이트(없음)나 3바이트(새 코드 크기)만 허용하고, 그 밖이면 패치 실패로
loader가 멈춘다(svcBreak). 이 모듈은 SD를 읽어
- boot.firm의 Luma 버전(문자열)과 내장 loader를 찾고,
- SD의 모든 IPS(`luma/titles/*/code.ips`, `luma/sysmodules/*.ips` — 다른 프로젝트 것 포함)를 v13.5 규칙으로 읽어 보고,
- 이 프로젝트가 켜 두어야 하는 config.ini 항목을 본다.
실기에서 확인한 Luma 버전은 TESTED에 적는다. 거기 없는 버전이면 알린다(막지는 않는다).
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

# 실기에서 이 프로젝트를 돌려 본 Luma 버전(docs/TESTING.md 시험 환경)
TESTED = ("v13.4", "v13.5")
REQUIRED_CONFIG = {"enable_game_patching": "1", "enable_external_firm_and_modules": "1"}


@dataclass
class Report:
    version: str | None = None
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [f"Luma3DS: {self.version or '알 수 없음'}"]
        out += [f"  [문제] {p}" for p in self.problems]
        out += [f"  [알림] {n}" for n in self.notes]
        return out


def firm_version(firm: bytes) -> str | None:
    """boot.firm 안의 ｢Luma3DS vX.Y[.Z] configuration｣ 문자열에서 버전을 읽는다."""
    m = re.search(rb"Luma3DS (v\d+\.\d+(?:\.\d+)?) configuration", firm)
    return m.group(1).decode() if m else None


def check_ips(data: bytes, max_size: int | None = None) -> str | None:
    """Luma v13.5 규칙으로 IPS를 읽어 본다. 문제가 없으면 None, 있으면 이유."""
    if data[:5] != b"PATCH":
        return "PATCH 머리가 없다"
    pos = 5
    while True:
        if pos + 3 > len(data):
            return "EOF 표시 없이 끝난다"
        if data[pos:pos + 3] == b"EOF":
            tail = len(data) - (pos + 3)
            if tail not in (0, 3):
                return f"EOF 뒤 꼬리가 {tail}바이트다(Luma v13.5는 0이나 3만 받는다)"
            if tail == 3 and max_size is not None and int.from_bytes(data[pos + 3:pos + 6], "big") > max_size:
                return "EOF 뒤 새 크기가 코드 영역보다 크다"
            return None
        offset = int.from_bytes(data[pos:pos + 3], "big")
        if pos + 5 > len(data):
            return "레코드 길이가 잘렸다"
        size = int.from_bytes(data[pos + 3:pos + 5], "big")
        pos += 5
        if size == 0:
            if pos + 3 > len(data):
                return "RLE 레코드가 잘렸다"
            size = int.from_bytes(data[pos:pos + 2], "big")
            pos += 3
        else:
            if pos + size > len(data):
                return "레코드 내용이 잘렸다"
            pos += size
        if max_size is not None and offset + size > max_size:
            return f"레코드(0x{offset:06X}+{size})가 코드 영역(0x{max_size:X}) 밖이다"


def read_config(sd: Path) -> dict[str, str]:
    path = sd / "luma" / "config.ini"
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\s*([a-z0-9_]+)\s*=\s*(\S+)", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def check_sd(sd: Path) -> Report:
    report = Report()
    firm = sd / "boot.firm"
    if not firm.exists():
        report.problems.append("SD에 boot.firm이 없다")
    else:
        report.version = firm_version(firm.read_bytes())
        if report.version is None:
            report.notes.append("boot.firm에서 Luma 버전 문자열을 찾지 못했다(Luma가 아니거나 형식이 바뀜)")
        elif report.version not in TESTED:
            report.notes.append(f"{report.version}는 이 프로젝트가 실기에서 돌려 보지 않은 버전이다(확인한 버전: {', '.join(TESTED)}). "
                                "올리기 전에 docs/TESTING.md 크래시 원인 점검표를 보고, 문제가 있으면 이전 boot.firm으로 되돌린다")
    config = read_config(sd)
    for key, want in REQUIRED_CONFIG.items():
        if config.get(key) not in (None, want):
            report.problems.append(f"config.ini {key} = {config.get(key)} (이 프로젝트는 {want}이 필요하다)")
    ips_files = sorted((sd / "luma" / "titles").glob("*/code.ips")) + sorted((sd / "luma" / "sysmodules").glob("*.ips"))
    for path in ips_files:
        why = check_ips(path.read_bytes())
        if why:
            report.problems.append(f"{path.relative_to(sd).as_posix()}: {why} — 이 타이틀을 띄울 때 Luma loader가 멈춘다")
    report.notes.append(f"IPS {len(ips_files)}개를 Luma v13.5 규칙으로 읽어 봤다")
    return report


def loader_from_firm(firm: bytes) -> bytes | None:
    """boot.firm에 들어 있는 loader 시스템 모듈(NCCH) — 크래시 덤프를 맞춰 볼 때 쓴다."""
    for m in re.finditer(rb"NCCH", firm):
        start = m.start() - 0x100
        if start >= 0 and firm[start + 0x200:start + 0x208].rstrip(b"\0") == b"loader":
            size = struct.unpack_from("<I", firm, start + 0x104)[0] * 0x200
            return firm[start:start + size]
    return None
