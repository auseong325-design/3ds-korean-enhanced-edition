"""Rust 도구 설치형. C 관리 앱의 구성 파일이나 빌드 산출물을 사용하지 않는다."""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

from . import manager_cia as ctr
from .paths import CONFIGS, ROOT
from .tool_banner import build_banner

RSF = ROOT / "apps/k3ee-rs/cia/k3ee.rsf"


def tool_id() -> str:
    titles = json.loads((CONFIGS / "titles.json").read_text(encoding="utf-8"))["titles"]
    entry, = [t for t in titles if t["kind"] == "homebrew" and t["name"] == "k3ee Rust tool"]
    tid = entry["id"]
    if sum(ctr.unique_id(t["id"]) == ctr.unique_id(tid) for t in titles) != 1:
        raise ValueError("Rust 도구의 고유 ID가 다른 항목과 겹칩니다.")
    return tid


def build_installed(tool: Path, version: int) -> Path:
    if not 1 <= version <= 65535:
        raise ValueError("CIA 버전은 1~65535 범위여야 합니다.")
    tid = tool_id()
    uid = ctr.check_title_id(tid)["unique_id"]
    icon = (tool / "k3ee.smdh").read_bytes()
    index = (tool / "romfs/pkg/index.txt").read_bytes()
    binary = (tool / "k3ee.3dsx").read_bytes()
    if not index or index not in binary or icon not in binary or icon[:4] != b"SMDH":
        raise ValueError("3DSX의 패키지 또는 아이콘과 일치하지 않습니다.")
    out = tool / "cia"
    out.mkdir(exist_ok=True)
    dest = out / "k3ee.cia"
    if dest.exists():
        raise FileExistsError(dest)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        logo = ctr.korean_logo_source()
        (work / "start.bin").write_bytes(logo)
        banner = build_banner()
        (work / "banner.bnr").write_bytes(banner)
        ctr._run([str(ctr.MAKEROM), "-f", "cia", "-o", "app.cia", "-ver", str(version),
                  "-rsf", str(RSF), "-target", "t", "-elf", str((tool / "k3ee.elf").resolve()),
                  "-icon", str((tool / "k3ee.smdh").resolve()), "-logo", "start.bin", "-banner", "banner.bnr",
                  f"-DUNIQUE_ID={uid:#07x}", f"-DROMFS={(tool / 'romfs').resolve()}"], work)
        # ELF로 만든 자체 앱에서 makerom은 -ver의 하위 4비트만 남긴다.
        # 서명을 비우기 전에 자체 티켓과 TMD 양쪽에 전체 버전을 기록한다.
        raw = bytearray((work / "app.cia").read_bytes())
        sections = ctr.cia_sections(raw)
        for section, offset in (("ticket", 0x1E6), ("tmd", 0x1DC)):
            start, length = sections[section]
            if length < offset + 2 or raw[start:start+4] != b"\x00\x01\x00\x04":
                raise ValueError("설치형 버전 필드 형식이 다릅니다.")
            raw[start + offset:start + offset + 2] = version.to_bytes(2, "big")
        data = ctr.normalize_cia(bytes(raw))
        check = ctr.read_cia(data)
        if check["problems"] or check["title_id"] != tid or check["version"] != version or len(check["chunks"]) != 1:
            raise ValueError(f"CIA 되읽기 실패 {check['problems']}")
        cxi = work / "app.cxi"
        cxi.write_bytes(check["ncch"])
        ncch = check["ncch"]
        if ncch[0x118:0x120][::-1].hex().upper() != tid:
            raise ValueError("실행 타이틀 ID가 다릅니다.")
        start = int.from_bytes(ncch[0x198:0x19C], "little") * 512
        size = int.from_bytes(ncch[0x19C:0x1A0], "little") * 512
        if ncch[start:start + size] != logo or ncch[0x130:0x150] != hashlib.sha256(logo).digest():
            raise ValueError("설치형 시작 로고가 다릅니다.")
        contents = ctr.ctrtool_extract(cxi, work / "readback")
        if (contents["exefs"] / "banner.bin").read_bytes() != banner:
            raise ValueError("설치형 HOME 배너가 다릅니다.")
        if (contents["exefs"] / "icon.bin").read_bytes() != icon or check["meta_icon"] != icon:
            raise ValueError("설치형 아이콘이 다릅니다.")

        def tree(folder: Path) -> dict:
            return {f.relative_to(folder): hashlib.sha256(f.read_bytes()).digest()
                    for f in folder.rglob("*") if f.is_file()}

        if tree(contents["romfs"]) != tree(tool / "romfs"):
            raise ValueError("설치형의 패치 자료가 다릅니다.")
        info = ctr.ctrtool_info(cxi)
        services = {"APT:U", "cfg:u", "fs:USER", "gsp::Gpu", "hid:USER", "ptm:u", "ptm:sysm", "csnd:SND", "am:net", "am:app",
                    "am:u", "ac:u", "soc:U", "ssl:C", "frd:u", "act:u"}
        if not services.issubset(ctr.services(info)):
            raise ValueError("필수 서비스가 없습니다.")
        if set(ctr.fs_access(info)) != {"Category File System Tool", "Direct SDMC", "CTR NAND RO",
                                        "Direct SDMC (Write Only)", "External Seed (Seed DB)"}:
            raise ValueError("설치형의 파일 시스템 권한이 다릅니다.")
        (out / "header.txt").write_text(info, encoding="utf-8")
    with dest.open("xb") as stream:
        stream.write(data)
    if dest.read_bytes() != data:
        raise OSError("CIA 기록 후 대조 실패")
    receipt = {"version": version, "cia": hashlib.sha256(data).hexdigest(),
               "3dsx": hashlib.sha256(binary).hexdigest(), "banner": hashlib.sha256(banner).hexdigest()}
    (out / "verified.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return dest


def verified_cia(tool: Path, binary_hash: str) -> bytes:
    """되읽기까지 마친 동일 빌드만 허용한다. 구형 로컬 시험용과 섞지 않는다."""
    folder = tool / "cia"
    receipt = json.loads((folder / "verified.json").read_text(encoding="utf-8"))
    data = (folder / "k3ee.cia").read_bytes()
    if receipt.get("3dsx") != binary_hash or receipt.get("cia") != hashlib.sha256(data).hexdigest():
        raise ValueError("CIA와 3DSX의 빌드가 다릅니다.")
    check = ctr.read_cia(data)
    if (check["title_id"] != tool_id() or check["problems"] or check["version"] != receipt.get("version")
            or len(check["chunks"]) != 1 or check["meta_icon"] != (tool / "k3ee.smdh").read_bytes()):
        raise ValueError("설치형 검증 실패")
    banner = build_banner()
    if hashlib.sha256(banner).hexdigest() != receipt.get("banner") or banner not in check["ncch"]:
        raise ValueError("HOME 배너가 현재 모델과 다릅니다.")
    return data
