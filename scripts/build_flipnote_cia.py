r"""Flipnote Studio 3D(미국판) 한국어 업데이트 CIA를 만든다(실기 설치용, 개발·시험 전용 — 닌텐도 파일이 들어 있어 배포물이 아니다).

    .venv\Scripts\python.exe scripts\build_flipnote_cia.py [--sd D:\]
    .venv\Scripts\python.exe scripts\build_flipnote_cia.py --from-cia workspace\build\flipnote\cia\flipnote-update-kor-v16.cia

왜 업데이트인가: 전자 설명서는 타이틀의 콘텐츠 1이라 Luma LayeredFS로 바꿀 수 없다. 이 앱에는 공식 업데이트가 없어(e숍 앱 업데이트는
CDN에서 503) 본편을 바탕으로 업데이트 타이틀 0004000E000C6600을 새로 만든다. 배지 뽑기 센터 때 실기 확인한 방식대로
코드 패치(modules/flipnote/patch/code.s)와 한국어 문구를 업데이트 NCCH 안에 직접 넣고(LayeredFS 없이도 한국어),
콘텐츠 1에 한국어 설명서(k3ee/flipnote_manual.py)를 넣는다. HOME 메뉴 이름(SMDH 한국어 칸)도 채운다.

입력: 소유자 SD의 설치본(--sd, movable.sed로 읽기만), 틀로 쓸 공식 업데이트 CIA(광장 일본판 v14464 — TMD·티켓 구조만 쓴다).
출력: workspace/build/flipnote/cia/flipnote-update-kor-v<버전>.cia. 서명이 맞지 않아 서명 패치가 있는 본체에서만 설치된다.

--from-cia: 이미 만든 업데이트 CIA에서 콘텐츠 0(실행 파일·HOME 이름·문구)은 바이트 그대로 두고 콘텐츠 1의 설명서만 다시 넣는다
(SD를 읽지 않는다). v17(2026-11-30)은 v16에서 이렇게 만들었다: 설명서를 한국어 자리(KOR_ko)로 옮긴 것만 다르다(v16·v17 모두 실기 미검증).

--bump: 이미 만든 업데이트 CIA(기본 v17)의 버전만 올린다(k3ee.update_version). 순정 NS는 확장 헤더 remaster 버전이 본편보다 높은 업데이트만 쓰는데
v16·v17은 본편 v2128과 같은 remaster 2라 쓰이지 않는다(docs/FLIPNOTE.md 7절). v3073(3.0.1, remaster 3)로 만든다(앱의 업데이트 버전 상한 패치 포함, 8절): 설명서(콘텐츠 1)는 바이트 그대로,
콘텐츠 0은 remaster 2바이트와 NCCH 확장 헤더 해시만 바뀐다.
"""
from __future__ import annotations

import argparse
import json
import shutil
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from k3ee.build import build_module  # noqa: E402
from k3ee.ips import apply_ips  # noqa: E402
from k3ee.paths import BUILD, EXTRACTED, ensure_boot9  # noqa: E402
from k3ee.plaza_cia import (assemble_ncch, build_exefs, build_romfs, keep_contents, ncch_parts, read_cia,  # noqa: E402
                            retitle, set_content, set_ncch_identity, source_cia, write_cia)

BASE_ID = 0x00040000000C6600
UPDATE_ID = 0x0004000E000C6600
VERSION = 17          # 16: 설명서 USA_en 자리, 17: 설명서 KOR_ko 자리(k3ee.flipnote_manual.korean_slot). 둘 다 실기 미검증
BUMP_VERSION = 3073   # 3.0.1: 본편 v2128(2.5.0, remaster 2)보다 높고 remaster 3 > 2라 순정 NS가 업데이트를 쓴다(--bump).
                      # v3072(3.0.0)는 앱의 업데이트 버전 검사에 걸려 ｢업데이트 데이터가 손상｣(009-8401)이 난다 → 아래 패치를 넣은 v3073


def version_check_patches(version: int) -> list[tuple[int, bytes, bytes]]:
    """앱이 받아들이는 업데이트 주 버전의 상한(2)을 새 버전의 주 버전으로 올리는 코드 패치(docs/FLIPNOTE.md 8절).

    0x224B50은 AM으로 업데이트 타이틀(0004000E…)의 TMD 버전을 읽어 `버전 >> 10 > 상한`이면 결과 0xC8A13B01·에러 코드 98401을 돌려준다.
    상한은 호출부 두 곳의 `mov r1, #2`(0x17E9E4)·`mov r2, #2`(0x17DBC4)다. 공식 업데이트라면 새 코드에 새 상한이 들어 있었을 자리다."""
    major = version >> 10
    if not 2 < major < 256:
        raise ValueError(f"주 버전 {major}에는 쓸 수 없다")
    return [(0x0017E9E4, bytes.fromhex("0210a0e3"), bytes([major, 0x10, 0xA0, 0xE3])),
            (0x0017DBC4, bytes.fromhex("0220a0e3"), bytes([major, 0x20, 0xA0, 0xE3]))]
BUMP_SOURCE = BUILD / "flipnote" / "cia" / "flipnote-update-kor-v17.cia"
BASE = EXTRACTED / "usa" / "00040000000C6600_v2128"
TEMPLATE = EXTRACTED / "jpn" / "0004000E00020800_v14464"       # 콘텐츠 0·1을 가진 공식 업데이트(구조만 쓴다)
MODULE = ROOT / "modules" / "flipnote"
TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
OUT = BUILD / "flipnote"
MOVABLE = ROOT / "workspace" / "private" / "sdprobe" / "movable.sed"
MANUAL_PARTITION = 0x000400000FF3FF00
KOREAN_NAME = "플립노트 스튜디오 3D"


def korean_smdh(smdh: bytes, title: str = KOREAN_NAME) -> bytes:
    """SMDH의 한국어 칸(언어 7)에 이름을 넣는다(비어 있으면 한국 본체 HOME 메뉴에서 이름이 빈칸)."""
    if smdh[:4] != b"SMDH":
        raise ValueError("SMDH가 아님")
    out = bytearray(smdh)
    at = 8 + 7 * 0x200
    publisher = smdh[8 + 0x200 + 0x180:8 + 0x200 + 0x200]
    out[at:at + 0x80] = title.encode("utf-16-le").ljust(0x80, b"\0")
    out[at + 0x80:at + 0x180] = title.encode("utf-16-le").ljust(0x100, b"\0")
    out[at + 0x180:at + 0x200] = publisher
    return bytes(out)


def decrypt_sd_contents(sd: Path, work: Path) -> dict[int, Path]:
    """소유자 SD의 본편 콘텐츠를 복호화한 NCCH 파일로(읽기만)."""
    ensure_boot9()
    from pyctr.type.ncch import NCCHSection
    from pyctr.type.sd import SDFilesystem
    from pyctr.type.sdtitle import SDTitleReader

    sdfs = SDFilesystem(sd / "Nintendo 3DS", sd_key_file=str(MOVABLE))
    path = f"/title/{BASE_ID >> 32:08x}/{BASE_ID & 0xFFFFFFFF:08x}/content"
    # ID1(SD 카드마다 다른 폴더 이름)은 저장소에 적지 않고 SD에서 찾는다: 이 타이틀이 들어 있는 것
    id1 = None
    for candidate in sdfs.id1s:
        try:
            names = sdfs.listdir(path, id1=candidate)
        except OSError:
            continue
        if any(n.endswith(".tmd") for n in names):
            id1 = candidate
            break
    if id1 is None:
        raise FileNotFoundError(f"SD에 설치된 본편({BASE_ID:016X})을 찾지 못했다")
    tmd = next(n for n in sdfs.listdir(path, id1=id1) if n.endswith(".tmd"))
    reader = SDTitleReader(f"{path}/{tmd}", sdfs=sdfs, sd_id1=id1)
    if int(reader.tmd.title_version) != 2128:
        raise ValueError(f"본편 버전이 2128이 아니다: {reader.tmd.title_version}")
    out = {}
    for index, ncch in reader.contents.items():
        out[int(index)] = work / f"{int(index):04x}.app"
        with ncch.open_raw_section(NCCHSection.FullDecrypted) as src, out[int(index)].open("wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 22)
    return out


def exefs_files(exefs: bytes) -> dict[str, bytes]:
    """ExeFS 머리 순서대로 {이름: 내용}."""
    files = {}
    for i in range(10):
        name = exefs[i * 0x10:i * 0x10 + 8].rstrip(b"\0").decode("ascii")
        offset, size = struct.unpack_from("<II", exefs, i * 0x10 + 8)
        if name:
            files[name] = exefs[0x200 + offset:0x200 + offset + size]
    return files


def build(sd: Path, out: Path = OUT) -> dict:
    from k3ee.manual import FontMetrics
    from k3ee.flipnote_manual import build as build_manual
    from k3ee.plaza_manual import korean_font

    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        build_module(MODULE, work / "module")
        titles = work / "module" / "luma" / "titles" / f"{BASE_ID:016X}"
        ips = (titles / "code.ips").read_bytes()
        apps = decrypt_sd_contents(sd, work)
        if sorted(apps) != [0, 1]:
            raise ValueError(f"본편 콘텐츠가 0·1이 아니다: {sorted(apps)}")

        # 콘텐츠 0: 실행 파일(코드 패치·한국어 문구·한국어 이름)
        parts = ncch_parts(TOOL, apps[0], work / "program")
        exheader = bytearray(parts["exh"].read_bytes())
        exheader[0x0D] &= ~0x01                       # .code 압축 표시를 끈다(압축하지 않은 코드를 넣음)
        parts["exh"].write_bytes(exheader)
        files = exefs_files(parts["exefs"].read_bytes())
        if files["icon"] != (BASE / "exefs" / "icon.bin").read_bytes():
            raise ValueError("SD의 아이콘이 풀어 둔 본편과 다르다")
        files[".code"] = apply_ips((BASE / "exefs" / "code.bin").read_bytes(), ips)
        files["icon"] = korean_smdh(files["icon"])
        parts["exefs"].write_bytes(build_exefs(list(files.items())))
        tree = work / "romfs"
        shutil.copytree(BASE / "romfs", tree)
        replaced = []
        for path in sorted(p for p in (titles / "romfs").rglob("*") if p.is_file()):
            rel = path.relative_to(titles / "romfs")
            if not (tree / rel).exists():
                raise FileNotFoundError(f"본편에 없는 파일: {rel}")
            shutil.copyfile(path, tree / rel)
            replaced.append(rel.as_posix())
        build_romfs(TOOL, tree, parts["romfs"])
        program = work / "program.cxi"
        assemble_ncch(TOOL, "cxi", program, parts)
        set_ncch_identity(program, UPDATE_ID)

        # 콘텐츠 1: 한국어 전자 설명서
        manual, manual_report = build_manual(FontMetrics(korean_font()))
        cfa = manual_cfa(apps[1], manual, work)

        certs, ticket, tmd = cia_frame(work)
        retitle(tmd, ticket, UPDATE_ID, VERSION)
        set_content(tmd, 0, program)
        set_content(tmd, 1, cfa)
        destination = out / "cia" / f"flipnote-update-kor-v{VERSION}.cia"
        staged = work / destination.name
        report = write_cia(staged, certs, bytes(ticket), bytes(tmd), {0: program, 1: cfa})
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(destination)
        (out / "manual").mkdir(exist_ok=True)
        (out / "manual" / "Manual.bcma").write_bytes(manual)
    report.update(path=str(destination), replaced=replaced, code_patch_bytes=len(ips),
                  manual_boxes=manual_report["filled"])
    return report


def cia_frame(work: Path) -> tuple[bytes, bytearray, bytearray]:
    """CIA의 틀(인증서, 티켓, 콘텐츠 0·1짜리 TMD). 공식 업데이트 CIA(TEMPLATE)가 있으면 그것에서, 없으면 전에 만든 우리 업데이트 CIA에서 꺼낸다.

    틀에서 쓰는 것은 구조뿐이다(타이틀 ID·버전·콘텐츠 크기와 해시는 모두 다시 채운다). 우리 CIA의 틀도 처음에 그 공식 CIA에서 온 것이다."""
    try:
        certs, ticket, tmd, _ = read_cia(source_cia(TEMPLATE), work / "template", set())
        return certs, bytearray(ticket), keep_contents(tmd, {0, 1})
    except FileNotFoundError:
        from k3ee.plaza_manual import read_plain_cia

        if not BUMP_SOURCE.exists():
            raise
        certs, ticket, tmd, contents = read_plain_cia(BUMP_SOURCE)
        if sorted(contents) != [0, 1]:
            raise ValueError(f"{BUMP_SOURCE}: 콘텐츠 0·1짜리 CIA가 아니다")
        return certs, bytearray(ticket), bytearray(tmd)


def manual_cfa(old_cfa: Path, manual: bytes, work: Path) -> Path:
    """설명서 CFA(복호화된 NCCH)의 RomFS를 Manual.bcma 하나로 다시 만들고 프로그램 ID를 업데이트 ID로 둔다."""
    mparts = ncch_parts(TOOL, old_cfa, work / "manual")
    mtree = work / "manual-tree"
    mtree.mkdir()
    (mtree / "Manual.bcma").write_bytes(manual)
    build_romfs(TOOL, mtree, mparts["romfs"])
    cfa = work / "manual.cfa"
    assemble_ncch(TOOL, "cfa", cfa, {k: v for k, v in mparts.items() if k in ("header", "romfs")})
    with cfa.open("r+b") as stream:
        header = stream.read(0x200)
        # 이 앱의 설명서 파티션 ID는 옛 방식(00050000_<본편 하위>)이다. 원본 값을 그대로 둔다
        if header[0x100:0x104] != b"NCCH" or struct.unpack_from("<Q", header, 0x108)[0] not in (
                MANUAL_PARTITION, 0x0005000000000000 | (BASE_ID & 0xFFFFFFFF)):
            raise ValueError("설명서 CFA 머리가 예상과 다르다")
        stream.seek(0x118)
        stream.write(struct.pack("<Q", UPDATE_ID))
    return cfa


def rebuild_manual(source: Path, out: Path = OUT, version: int = VERSION) -> dict:
    """이미 만든 업데이트 CIA → 설명서만 바꾼 새 버전 CIA. 콘텐츠 0·인증서·티켓 짜임은 그대로 둔다(SD를 읽지 않는다)."""
    from k3ee.manual import FontMetrics
    from k3ee.flipnote_manual import build as build_manual
    from k3ee.plaza_cia import TMD_TITLE_ID, TMD_VERSION, tmd_chunks
    from k3ee.plaza_manual import korean_font, read_plain_cia

    certs, ticket, tmd, contents = read_plain_cia(source)
    if struct.unpack_from(">Q", tmd, TMD_TITLE_ID)[0] != UPDATE_ID or sorted(contents) != [0, 1]:
        raise ValueError(f"{source}: Flipnote 업데이트(콘텐츠 0·1) CIA가 아니다")
    old_version = struct.unpack_from(">H", tmd, TMD_VERSION)[0]
    if version <= old_version:
        raise ValueError(f"새 버전({version})이 원본 버전({old_version})보다 커야 한다")
    destination = out / "cia" / f"flipnote-update-kor-v{version}.cia"
    if destination.exists():
        raise FileExistsError(f"{destination}: 이미 있다(덮어쓰지 않는다)")
    old_ids = [c["id"] for c in tmd_chunks(tmd)]
    manual, manual_report = build_manual(FontMetrics(korean_font()))
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        program, old_cfa = work / "program.cxi", work / "old-manual.cfa"
        program.write_bytes(contents[0])
        old_cfa.write_bytes(contents[1])
        cfa = manual_cfa(old_cfa, manual, work)
        tmd, ticket = bytearray(tmd), bytearray(ticket)
        retitle(tmd, ticket, UPDATE_ID, version)
        set_content(tmd, 0, program)
        set_content(tmd, 1, cfa)
        if [c["id"] for c in tmd_chunks(tmd)] != old_ids:
            raise ValueError("콘텐츠 ID가 바뀌었다")
        staged = work / destination.name
        report = write_cia(staged, certs, bytes(ticket), bytes(tmd), {0: program, 1: cfa})
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(destination)
    (out / "manual").mkdir(exist_ok=True)
    (out / "manual" / f"Manual-v{version}.bcma").write_bytes(manual)
    report.update(path=str(destination), source=str(source), source_version=old_version,
                  manual_boxes=manual_report["filled"])
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sd", type=Path, default=Path("D:/"), help="소유자 SD 카드 루트(읽기만)")
    parser.add_argument("--from-cia", type=Path, help="이미 만든 업데이트 CIA(콘텐츠 0은 그대로, 설명서만 바꾼다)")
    parser.add_argument("--version", type=int, help="--from-cia·--bump로 만들 새 버전(기본 17·3073)")
    parser.add_argument("--bump", action="store_true", help="--from-cia(기본 v17)의 버전만 올린다(설명서·실행 내용 그대로)")
    args = parser.parse_args()
    if args.bump:
        from k3ee.update_version import bump_update_cia
        source, version = args.from_cia or BUMP_SOURCE, args.version or BUMP_VERSION
        destination = OUT / "cia" / f"flipnote-update-kor-v{version}.cia"
        with tempfile.TemporaryDirectory(dir=OUT) as tmp:
            report = bump_update_cia(source, destination, UPDATE_ID, version, Path(tmp), version_check_patches(version))
        report.update(path=str(destination))
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.from_cia:
        print(json.dumps(rebuild_manual(args.from_cia, version=args.version or VERSION), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(build(args.sd), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
