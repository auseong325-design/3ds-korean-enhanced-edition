r"""배지 뽑기 센터 미국판 업데이트를 한국어판으로 다시 묶은 실기 설치용 CIA를 만든다.

    .venv\Scripts\python.exe scripts\build_badge_arcade_cia.py

왜 CIA인가(2026-11-28 T13 2차 실기): 이 앱은 문구를 업데이트 RomFS(`patch:`)에서 먼저 찾는데, 새 폴더 message/rom/KRko/를
Luma LayeredFS로 끼워 넣는 방식은 실기에서 읽히지 않아 문구 관리자가 만들어지지 않고 멈췄다(Azahar에서는 읽혔다).
그래서 modules/badge-arcade의 코드 패치와 한국어 SARC를 업데이트 NCCH 안에 직접 넣는다.

입력: 풀어 둔 업데이트(workspace/extracted/usa/0004000E00153500_v5136)와 그 원본 CIA(받은 파일 폴더, 이름·해시는 info.json).
출력: workspace/build/badge-arcade/cia/badge-arcade-update-kor.cia — 서명이 맞지 않으므로 Luma 서명 패치가 켜진 본체에서만 설치된다.
닌텐도 파일이 들어 있으므로 배포물이 아니다(개발·실기 시험용).
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from k3ee.build import build_module  # noqa: E402
from k3ee.ips import apply_ips  # noqa: E402
from k3ee.paths import BUILD, EXTRACTED  # noqa: E402
from k3ee.plaza_cia import (assemble_ncch, build_exefs, build_romfs, keep_contents, ncch_parts, read_cia,  # noqa: E402
                            retitle, set_content, source_cia, write_cia)

MODULE = ROOT / "modules" / "badge-arcade"
UPDATE = EXTRACTED / "usa" / "0004000E00153500_v5136"
UPDATE_ID = 0x0004000E00153500
VERSION = 5137                    # 5.1.1 — 원본 v5136(5.1.0)보다 커서 업데이트로 설치된다
TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
OUT = BUILD / "badge-arcade"


def module_files(work: Path) -> tuple[bytes, Path]:
    """모듈을 빌드해 code.ips 내용과 RomFS 추가 파일 폴더를 돌려준다."""
    meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    build_module(MODULE, work)
    titles = work / "luma" / "titles" / meta["luma_title_id"]
    return (titles / "code.ips").read_bytes(), titles / "romfs"


def build(out: Path = OUT) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        ips, extra_romfs = module_files(work / "module")
        certs, ticket, tmd, apps = read_cia(source_cia(UPDATE), work / "cia", {0})
        parts = ncch_parts(TOOL, apps[0], work / "parts")

        code = apply_ips((UPDATE / "exefs" / "code.bin").read_bytes(), ips)
        exheader = bytearray(parts["exh"].read_bytes())
        exheader[0x0D] &= ~0x01           # .code 압축 표시를 끈다(압축하지 않은 코드를 넣음)
        parts["exh"].write_bytes(exheader)
        icon = (UPDATE / "exefs" / "icon.bin").read_bytes()
        parts["exefs"].write_bytes(build_exefs([(".code", code), ("icon", icon)]))

        tree = work / "romfs"
        shutil.copytree(UPDATE / "romfs", tree)
        added = []
        for path in sorted(p for p in extra_romfs.rglob("*") if p.is_file()):
            rel = path.relative_to(extra_romfs)
            if (tree / rel).exists():
                raise FileExistsError(f"원본 업데이트에 이미 있는 파일: {rel}")
            (tree / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, tree / rel)
            added.append(rel.as_posix())
        build_romfs(TOOL, tree, parts["romfs"])

        program = work / "update.cxi"
        assemble_ncch(TOOL, "cxi", program, parts)
        tmd = keep_contents(tmd, {0})
        retitle(tmd, ticket, UPDATE_ID, VERSION)
        set_content(tmd, 0, program)
        report = write_cia(out / "cia" / "badge-arcade-update-kor.cia", certs, bytes(ticket), bytes(tmd), {0: program})
    report["romfs_added"] = added
    report["code_patch_bytes"] = len(ips)
    return report


def main() -> int:
    report = build()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
