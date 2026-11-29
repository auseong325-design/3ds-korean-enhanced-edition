r"""닌텐도 존 뷰어 한국어 본편 CIA(배너 글자·HOME 이름·문구·그림)를 만든다(k3ee/zone_cia.py).

    .venv\Scripts\python.exe scripts\build_zone_cia.py            workspace/build/zone/cia/nintendo-zone-kor.cia
    .venv\Scripts\python.exe scripts\build_zone_cia.py --sd D:\   + SD의 cias/k3ee-zone/에 복사

바탕은 닌텐도 CDN의 일본판 v1034(workspace/dumps/nus에서 묶은 CIA). 같은 타이틀 ID·버전 1035로 다시 설치하는 꼴이다.
만든 뒤 다시 풀어 .code·확장 헤더가 원본과 같은지, 배너·SMDH·RomFS 교체 파일이 들어갔는지 확인한다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.build import build_module, find_extracted  # noqa: E402
from k3ee.cia import build_cia as cdn_cia  # noqa: E402
from k3ee.paths import BUILD, DUMPS  # noqa: E402
from k3ee.zone_cia import KOREAN_NAME, KOREAN_SLOT, REGION_KOREA, build_cia, read_cbmd, read_exefs  # noqa: E402

MODULE = ROOT / "modules" / "nintendo-zone"
OUT = BUILD / "zone" / "cia" / "nintendo-zone-kor.cia"


def module_romfs() -> dict[str, bytes]:
    meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        build_module(MODULE, Path(tmp))
        root = Path(tmp) / "luma" / "titles" / meta["title_id"].upper() / "romfs"
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sd", type=Path)
    args = parser.parse_args()
    meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    source = BUILD / "cia" / f"{meta['title_id']}_v{meta['version']}.cia"
    if not source.exists():
        cdn_cia(DUMPS / "nus" / f"{meta['title_id']}_v{meta['version']}", source)
    files = module_romfs()
    report = build_cia(source, files, OUT, BUILD / "zone" / "cia-work")
    print(json.dumps(report, ensure_ascii=False))

    # 다시 풀어 확인(NCCH 암호를 pyctr로 풀어서)
    from k3ee.plaza_cia import raw_ncch_header, read_cia as read_full
    tool = ROOT / "tools/3dstool/3dstool.exe"
    base = find_extracted(meta["title_id"], meta["version"])
    problems = []
    ours_header, source_header = raw_ncch_header(OUT), raw_ncch_header(source)
    if ours_header[0x188:0x190] != source_header[0x188:0x190] or ours_header[0x18F] & 0x4:
        problems.append(f"NCCH 암호 플래그가 원본과 다르다({ours_header[0x188:0x190].hex()})")
    if ours_header[:0x100] != source_header[:0x100]:
        problems.append("NCCH 서명(키Y)이 원본과 다르다")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        _, _, _, apps = read_full(OUT, work / "dec", {0})
        (work / "c.cxi").write_bytes(apps[0].read_bytes())
        subprocess.run([str(tool), "-xvtf", "cxi", str(work / "c.cxi"), "--exh", str(work / "exh.bin"),
                        "--exefs", str(work / "exefs.bin"), "--romfs", str(work / "romfs.bin")], check=True, capture_output=True)
        subprocess.run([str(tool), "-xvtf", "romfs", str(work / "romfs.bin"), "--romfs-dir", str(work / "tree")],
                       check=True, capture_output=True)
        exefs = dict(read_exefs((work / "exefs.bin").read_bytes()))
        if (work / "exh.bin").read_bytes()[:0x400] != (base / "exheader.bin").read_bytes()[:0x400]:
            problems.append("확장 헤더가 원본과 다르다")
        original_exefs = None
        with tempfile.TemporaryDirectory() as tmp2:
            from k3ee.plaza_cia import ncch_parts, read_cia
            _, _, _, apps = read_cia(source, Path(tmp2) / "a", {0})
            original_exefs = dict(read_exefs(ncch_parts(tool, apps[0], Path(tmp2) / "p")["exefs"].read_bytes()))
        if exefs[".code"] != original_exefs[".code"]:
            problems.append(".code가 원본과 다르다")
        if exefs.get("logo") != original_exefs.get("logo"):
            problems.append("logo가 원본과 다르다")
        read_cbmd(exefs["banner"])
        smdh = exefs["icon"]
        name = smdh[8 + KOREAN_SLOT * 0x200:8 + KOREAN_SLOT * 0x200 + 0x80].decode("utf-16-le").rstrip("\0")
        if name != KOREAN_NAME[0] or not int.from_bytes(smdh[0x2018:0x201C], "little") & REGION_KOREA:
            problems.append("SMDH 한국어 이름·지역이 들어가지 않았다")
        for rel, data in files.items():
            if (work / "tree" / rel).read_bytes() != data:
                problems.append(f"RomFS {rel}가 교체 파일과 다르다")
    if problems:
        print("[실패] " + "; ".join(problems))
        return 1
    print(f"확인: NCCH 암호 플래그·키Y 원본과 같음, .code·logo·확장 헤더 원본과 같음, 배너·SMDH(한국어 이름·지역) 바뀜, "
          f"RomFS 교체 파일 {len(files)}개 들어감")
    print(f"CIA: {OUT} ({OUT.stat().st_size:,}바이트, sha256 {hashlib.sha256(OUT.read_bytes()).hexdigest()[:16]})")
    if args.sd:
        dest = args.sd / "cias" / "k3ee-zone" / OUT.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(OUT, dest)
        if dest.read_bytes() != OUT.read_bytes():
            print("[실패] SD 복사본이 다르다")
            return 1
        print(f"SD: {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
