r"""배지 뽑기 센터 미국판 업데이트를 한국어판으로 다시 묶은 실기 설치용 CIA를 만든다.

    .venv\Scripts\python.exe scripts\build_badge_arcade_cia.py

왜 CIA인가(2026-11-28 T13 2차 실기): 이 앱은 문구를 업데이트 RomFS(`patch:`)에서 먼저 찾는데, 새 폴더 message/rom/KRko/를
Luma LayeredFS로 끼워 넣는 방식은 실기에서 읽히지 않아 문구 관리자가 만들어지지 않고 멈췄다(Azahar에서는 읽혔다).
그래서 modules/badge-arcade의 코드 패치와 한국어 SARC를 업데이트 NCCH 안에 직접 넣는다.
글자가 든 그림(region_USA의 레이아웃 텍스처·대화 그림·3D 모델 텍스처)도 여기서 한국어로 다시 그려 넣고(k3ee/badge_pics.py,
k3ee/badge_models.py, Noto Sans KR 필요), 경품·분류 이름과 게시물 예시도 한국어로 바꾼다(k3ee/badge_data.py).

입력: 풀어 둔 업데이트(workspace/extracted/usa/0004000E00153500_v5136)와 그 원본 CIA(받은 파일 폴더, 이름·해시는 info.json).
출력: workspace/build/badge-arcade/cia/badge-arcade-update-kor-v<VERSION>.cia(지금 v5136) — 서명이 맞지 않으므로 Luma 서명 패치가 켜진 본체에서만 설치된다.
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

from k3ee.badge_banner import korean_banner  # noqa: E402
from k3ee.badge_data import localize_posts, localize_prize_collection  # noqa: E402
from k3ee.badge_models import localize_models, localize_poster  # noqa: E402
from k3ee.badge_pics import align_title_screen, daily_sticker_master, localize_region  # noqa: E402
from k3ee.build import build_module  # noqa: E402
from k3ee.ips import apply_ips  # noqa: E402
from k3ee.paths import BUILD, EXTRACTED  # noqa: E402
from k3ee.titles import load_catalog  # noqa: E402
from k3ee.plaza_cia import (assemble_ncch, build_exefs, build_romfs, keep_contents, ncch_parts, read_cia,  # noqa: E402
                            retitle, set_content, source_cia, write_cia)

MODULE = ROOT / "modules" / "badge-arcade"
BADGE_TITLES = {(t["region"], t["kind"]): t for t in load_catalog()["titles"] if t["name"] == "Nintendo Badge Arcade"}
UPDATE_META = BADGE_TITLES["usa", "eshop-update"]
UPDATE = EXTRACTED / "usa" / f'{UPDATE_META["id"]}_v{UPDATE_META["latest"]}'
UPDATE_ID = int(UPDATE_META["id"], 16)
BASE_META = BADGE_TITLES["usa", "eshop-app"]
BASE = EXTRACTED / "usa" / f'{BASE_META["id"]}_v4096'      # 본편(배너 원본). 소유자가 설치한 미국판을 풀어 둔 것
VERSION = 5136                 # 5136(2026-12-01): 정발 미국판 업데이트와 같은 번호. 사용자가 따로 설치하는 BadgeCade는 게임 패치(프록시 없는 접속·충돌 방지 등)를 업데이트 v5136일 때만 올린다 — 5153이면 하나도 올리지 않아 접속이 022-2482로 끝났다(실기). 관리 앱은 설치된 크기로 정발과 가른다(features.json same_version_as_official). 이전: 5153: 타이틀 아래 화면의 저작권·시작 문구를 가운데로(badge_pics.PANE_SHIFTS, 실기 지적). 5152: HOME 배너 한국 칸(실기 HOME은 업데이트의 배너를 쓰지 않음 — 본편 CIA로 옮김). 5151: 타이틀 간판
# 원본 자리를 한국어로 바꾸는 파일: SpotPass 문구 뿌리는 서버 언어(USen)를 쓰므로(code.s A2b) 기본 문구 한국어판은 USen 자리에 둔다
REPLACED = ("message/boss_USA/USen/Center_DefaultRomfs.sarc",)
TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
OUT = BUILD / "badge-arcade"


def shutter_reference() -> Path | None:
    """일본판 셔터. 북미판 본편의 공통 셔터도 같은 순정 리소스다."""
    for region in ("jpn", "usa"):
        title_id = BADGE_TITLES[region, "eshop-app"]["id"]
        candidates = (EXTRACTED / region).glob(f"{title_id}_v*/romfs/region_common/model/CrSt.bch.szs")
        matches = sorted(candidates, key=lambda path: int(path.parents[3].name.rsplit("_v", 1)[1]), reverse=True)
        if matches:
            return matches[0]
    return None


def module_files(work: Path) -> tuple[bytes, Path]:
    """모듈을 빌드해 code.ips 내용과 RomFS 추가 파일 폴더를 돌려준다."""
    meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    build_module(MODULE, work)
    titles = work / "luma" / "titles" / meta["luma_title_id"]
    return (titles / "code.ips").read_bytes(), titles / "romfs"


def korean_smdh(smdh: bytes, title: str = "배지 뽑기 센터") -> bytes:
    """SMDH의 한국어 칸(언어 7)에 이름을 넣는다. 미국판은 이 칸이 비어 있어 한국어 본체의 HOME 메뉴에서
    소프트 이름이 빈칸으로 나온다(배지 장식 화면의 스패너 메뉴 맨 아래 줄 등, 2026-11-28 실기)."""
    if smdh[:4] != b"SMDH":
        raise ValueError("SMDH가 아님")
    out = bytearray(smdh)
    at = 8 + 7 * 0x200
    publisher = smdh[8 + 0x200 + 0x180:8 + 0x200 + 0x200]            # 영어 칸의 발매원 그대로
    out[at:at + 0x80] = title.encode("utf-16-le").ljust(0x80, b"\0")
    out[at + 0x80:at + 0x180] = title.encode("utf-16-le").ljust(0x100, b"\0")
    out[at + 0x180:at + 0x200] = publisher
    return bytes(out)


def build(out: Path = OUT, container: Path | None = None, badgecade_catalog: Path | None = None) -> dict:
    """container: 원본 업데이트 CIA 대신 그릇(인증서·티켓·TMD·NCCH 머리·확장 헤더)으로 쓸, 앞서 이 스크립트가 만든 CIA.
    코드와 RomFS는 어느 쪽이든 풀어 둔 원본(UPDATE)에서 새로 만든다."""
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        ips, extra_romfs = module_files(work / "module")
        certs, ticket, tmd, apps = read_cia(container or source_cia(UPDATE), work / "cia", {0})
        parts = ncch_parts(TOOL, apps[0], work / "parts")

        code = apply_ips((UPDATE / "exefs" / "code.bin").read_bytes(), ips)
        exheader = bytearray(parts["exh"].read_bytes())
        # 코드 배치 칸(텍스트·읽기 전용·데이터·BSS, 0x10–0x40)은 원본에서 다시 가져온다. 그릇이 번역표를 붙인 빌드면 데이터 칸이
        # 늘어나 있어서, 번역표 없는 코드와 짝지으면 선언한 크기와 실제 코드가 어긋난다(2026-12-07 재빌드 중 발견, 설치 전에 막음).
        exheader[0x10:0x40] = (UPDATE / "exheader.bin").read_bytes()[0x10:0x40]
        exheader[0x0D] &= ~0x01           # .code 압축 표시를 끈다(압축하지 않은 코드를 넣음)
        if badgecade_catalog is not None:
            from k3ee.badgecade_l10n import append_dialogue_table
            from k3ee.build import _code_includes, assemble

            meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
            code = assemble(UPDATE / "exefs/code.bin", MODULE / meta["code_patch"],
                            _code_includes(meta, MODULE, UPDATE), {"OPT_EXTENDED_BOSS": 1})
            spec = json.loads(badgecade_catalog.read_text(encoding="utf-8"))
            code, exheader = append_dialogue_table(code, exheader, spec)
        parts["exh"].write_bytes(exheader)
        icon = korean_smdh((UPDATE / "exefs" / "icon.bin").read_bytes())
        # HOME 배너: 본편 배너에는 한국 칸이 없어 한국어 본체에서 로고가 빠진다 → 한국 칸을 더한 배너를 업데이트에 싣는다
        banner = korean_banner((BASE / "exefs" / "banner.bin").read_bytes(),
                               (UPDATE / "romfs" / "region_USA" / "model" / "TitleSt.bch.szs").read_bytes())
        parts["exefs"].write_bytes(build_exefs([(".code", code), ("banner", banner), ("icon", icon)]))

        tree = work / "romfs"
        shutil.copytree(UPDATE / "romfs", tree)
        added, replaced = [], []
        for path in sorted(p for p in extra_romfs.rglob("*") if p.is_file()):
            rel = path.relative_to(extra_romfs)
            if (tree / rel).exists():
                if rel.as_posix() not in REPLACED:
                    raise FileExistsError(f"원본 업데이트에 이미 있는 파일: {rel}")
                replaced.append(rel.as_posix())
            else:
                added.append(rel.as_posix())
            (tree / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, tree / rel)
        if sorted(replaced) != sorted(REPLACED):
            raise FileNotFoundError(f"바꿀 파일이 원본에 없다: {sorted(set(REPLACED) - set(replaced))}")
        daily_sticker = daily_sticker_master(tree / "region_USA")
        pictures = localize_region(tree / "region_USA", daily_sticker)      # 글자가 든 그림을 한국어로(k3ee/badge_pics.py)
        pictures["aligned"] = align_title_screen(tree)       # 타이틀 아래 화면 가운데 맞춤(판 위치만)
        reference = shutter_reference()
        jp_update = BADGE_TITLES["jpn", "eshop-update"]
        seals = EXTRACTED / "jpn" / f'{jp_update["id"]}_v{jp_update["latest"]}' / "romfs/region_common/model"
        pictures["model"] = localize_models(tree / "region_USA", reference, seals, daily_sticker=daily_sticker)
        pictures["shutter_reference"] = reference.relative_to(EXTRACTED).as_posix() if reference else None
        pictures["names"] = localize_prize_collection(tree / "region_USA")  # 경품·분류 이름
        pictures["post"] = localize_posts(tree / "region_USA")              # 게시물 예시의 HOME 메뉴 단추 글자·올린 사람 이름
        pictures["poster"] = localize_poster(tree / "region_common")       # 홀 포스터(일본어 그대로 쓰던 공통 그림)
        build_romfs(TOOL, tree, parts["romfs"])

        program = work / "update.cxi"
        assemble_ncch(TOOL, "cxi", program, parts)
        tmd = keep_contents(tmd, {0})
        retitle(tmd, ticket, UPDATE_ID, VERSION)
        set_content(tmd, 0, program)
        destination = out / "cia" / f"badge-arcade-update-kor-v{VERSION}.cia"
        staged = work / destination.name
        report = write_cia(staged, certs, bytes(ticket), bytes(tmd), {0: program})
        destination.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(destination)
        report["path"] = str(destination)
    report["romfs_added"] = added
    report["romfs_replaced"] = replaced
    report["pictures"] = pictures
    report["code_patch_bytes"] = len(ips)
    return report


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-built", type=Path, help="원본 CIA가 없을 때 앞서 만든 CIA를 그릇으로 쓴다(코드·RomFS는 풀어 둔 원본에서 새로 만듦)")
    parser.add_argument("--badgecade-catalog", type=Path, help="SpotPass 한국어 문구 표를 포함한 실기 시험용 업데이트를 만든다")
    args = parser.parse_args()
    report = build(container=args.from_built, badgecade_catalog=args.badgecade_catalog)
    report["container"] = str(args.from_built) if args.from_built else "원본 CIA"
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
