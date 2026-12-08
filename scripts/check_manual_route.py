r"""전자 설명서가 어느 타이틀의 설명서를 여는지 PC에서 재현한다(k3ee.manual_route). 결과는 화면과 JSON으로 남긴다.

    .venv\Scripts\python.exe scripts\check_manual_route.py [--out workspace\build\home-manual-route\route.json]

설명서 업데이트 CIA(이 프로젝트의 HOME 메뉴·본체 설정·광장·Flipnote·일러스트 교환 일기)의 TMD·티켓·NCCH·확장 헤더 ID도 함께 읽어 대조한다.
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

from k3ee import manual_route as mr  # noqa: E402
from k3ee.paths import BUILD  # noqa: E402
from k3ee.plaza_cia import TICKET_TITLE_ID, TICKET_VERSION, TMD_TITLE_ID, TMD_VERSION, tmd_chunks  # noqa: E402
from k3ee.plaza_manual import read_plain_cia  # noqa: E402

TITLES = {
    "HOME 메뉴 설명서(New, 한국)": 0x000400102002D700,
    "HOME 메뉴 설명서(구형에서 만들어지는 ID)": 0x000400100002D700,
    "본체 설정(한국)": 0x0004001000027000,
    "엇갈림 Mii 광장(한국, T17 실기 확인)": 0x0004001000027800,
    "Flipnote Studio 3D(미국)": 0x00040000000C6600,
    "일러스트 교환 일기(일본)": 0x00040000001A2C00,
    "보통 게임(마리오 카트 7 한국)": 0x0004000000055D00,
}
CIAS = {
    "HOME 메뉴 설명서 v1024(앞 시험물)": BUILD / "home-manual/cia/home-manual-kor.cia",
    "HOME 메뉴 설명서 v1025(이번)": BUILD / "home-manual/v1025/cia/home-manual-kor-v1025.cia",
    "본체 설정 설명서": BUILD / "mset-manual/cia/mset-manual-kor.cia",
    "광장 v14465(실기 확인)": BUILD / "plaza-manual/cia/plaza-update-kor.cia",
}


def cia_ids(path: Path) -> dict:
    certs, ticket, tmd, contents = read_plain_cia(path)
    out = {"tmd": f"{struct.unpack_from('>Q', tmd, TMD_TITLE_ID)[0]:016X} v{struct.unpack_from('>H', tmd, TMD_VERSION)[0]}",
           "ticket": f"{struct.unpack_from('>Q', ticket, TICKET_TITLE_ID)[0]:016X} v{struct.unpack_from('>H', ticket, TICKET_VERSION)[0]}",
           "contents": []}
    for chunk in tmd_chunks(tmd):
        data = contents[chunk["index"]]
        head = data[0x100:0x200]
        entry = {"index": chunk["index"], "partition": f"{struct.unpack_from('<Q', head, 0x08)[0]:016X}",
                 "program": f"{struct.unpack_from('<Q', head, 0x18)[0]:016X}"}
        if struct.unpack_from("<I", head, 0x80)[0]:                       # 확장 헤더가 있다(CXI)
            exh = data[0x200:0x600]
            entry["exheader_jump_id"] = f"{struct.unpack_from('<Q', exh, 0x1C8)[0]:016X}"
            entry["exheader_program_id"] = f"{struct.unpack_from('<Q', exh, 0x200)[0]:016X}"
        out["contents"].append(entry)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=BUILD / "home-manual-route" / "route.json")
    args = parser.parse_args()
    if not mr.available():
        print("[멈춤] HOME 메뉴·NS·설명서 보기 원본(workspace/extracted)이 없다")
        return 1
    report: dict = {"home_menu": {}, "viewer": mr.viewer_has_update_logic(), "ns": {}, "cias": {}}
    for is_new in (False, True):
        tid, media = mr.home_manual_launch_title(is_new)
        report["home_menu"]["New 3DS" if is_new else "구형 3DS"] = {
            "settings_manual_title": f"{tid:016X}", "media": "nand" if media == 0 else media,
            "passes_update_formula": False,
            "icon_update_formula_would_give": f"{mr.home_update_formula(tid):016X}"}
    report["home_menu"]["system_app_index_0x1B_unique_id"] = hex(mr.home_system_app_id(mr.HOME_MANUAL_INDEX))
    for name, tid in TITLES.items():
        report["ns"][name] = {"title": f"{tid:016X}", "ns_update_formula": f"{mr.ns_update_formula(tid):016X}",
                              **mr.ns_lock_uses_update(tid)}
    for name, path in CIAS.items():
        report["cias"][name] = cia_ids(path) if path.exists() else "없음"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
