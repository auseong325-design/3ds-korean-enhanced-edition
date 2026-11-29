r"""배지 뽑기 센터 자료(소유자가 설치한 것을 푼 RomFS)의 배지를 HOME 메뉴 배지 파일로 만든다(개발·실기 시험용).

    .venv\Scripts\python.exe scripts\badge_from_prize.py MroSMB_Obj_Hatenablock [이름 ...] --out D:\3ds\k3ee\badge-export

만든 두 파일은 배지 시험 앱(k3ee-badge)의 Y(가져오기)로 넣는다. 배지가 이미 있으면 먼저 B로 되돌리고 본체를 다시 켠다.
닌텐도 배지 그림이 들어가므로 배포물이 아니다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from k3ee import sarc  # noqa: E402
from k3ee.badge_files import build, read_prize  # noqa: E402
from k3ee.paths import EXTRACTED  # noqa: E402

PC = EXTRACTED / "usa/0004000E00153500_v5136/romfs/region_USA/sharc/pc.sarc"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="+", help="경품 이름(Pr_ 뒤, 예: MroSMB_Obj_Hatenablock)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--set-title", default="슈퍼 마리오브라더스")
    parser.add_argument("--title", help="배지 이름(주지 않으면 자료의 영어 이름)")
    parser.add_argument("--quantity", type=int, default=1)
    args = parser.parse_args()
    files = sarc.read(PC.read_bytes())
    badges = []
    for name in args.names:
        badge = read_prize(sarc.yaz0_decompress(files[f"pc/rt/Pr/Pr_{name}.prb.szs"]))
        badge.quantity = args.quantity
        if args.title:
            badge.title = args.title
        badges.append(badge)
        print(f"{name}: ID {badge.badge_id:08X} {badge.title}")
    data, mng = build(badges, 0x6B330002, args.set_title)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "BadgeData.dat").write_bytes(data)
    (args.out / "BadgeMngFile.dat").write_bytes(mng)
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
