r"""엇갈림 Mii 광장의 ｢만들어 설치｣ 팩 넷을 만든다: 설치 팩 둘(원본은 일본판 후기 업데이트·추가 콘텐츠)과 정발 복원 팩 둘(원본 없음).

    .venv\Scripts\python.exe scripts\build_plaza_packs.py --out workspace\build\plaza-packs-<날짜> ^
        --update-target <목표 업데이트 CIA> --dlc-target <목표 추가 콘텐츠 CIA> ^
        --kor-update <정발 v9216 CIA(복호화)> --kor-dlc <정발 v0 CIA(복호화)> ^
        [--jpn-update <일본판 v14464 CIA(복호화)>] [--jpn-dlc <일본판 v32 CIA(복호화)>]

후기 게임의 자료는 팩에 싣지 않고 사용자의 일본판 타이틀에서 읽는다. 설치 팩에는 일본판에 없는 것(한국어 글·그림, 실행 코드, 정발 업데이트에서
가져오는 자료)이 실린다. 정발 복원 팩(`plaza-update-undo-v9216.k3k`, `plaza-dlc-undo-v0.k3k`)은 정발 CIA 전체를 싣는다: 설치된 정발판을
읽지 못하는 실기에서도 되돌리기용 정발 CIA를 만들 수 있어야 하기 때문이다(TESTING T109).

일본판 CIA 파일이 없으면 추출해 둔 트리(workspace/extracted/jpn)로 RomFS를 다시 만들어 원본으로 쓴다. 3dstool이 닌텐도의 RomFS를
바이트까지 재현하는지는 이 스크립트가 매번 대조한다: 정발 한국판 업데이트·추가 콘텐츠(진짜 CIA가 있다)를 같은 방법으로 다시 만들어 본다.
대조가 어긋나면 멈춘다. 그래도 일본판 진짜 CIA로 확인한 것은 아니므로, 결과 보고의 `jpn_from`이 `rebuilt`이면 그렇게 적는다.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.build import BuildError  # noqa: E402
from k3ee.pack import apply_pack, build_pack, open_cia, write_source_folder  # noqa: E402
from k3ee.paths import EXTRACTED  # noqa: E402

TOOL = ROOT / "tools/3dstool/3dstool.exe"
JPN_UPDATE, JPN_DLC = (0x0004000E00020800, 14464), (0x0004008C00020800, 32)
KOR_UPDATE, KOR_DLC = (0x0004000E00027800, 9216), (0x0004008C00027800, 0)


def tree_of(region: str, title: tuple[int, int], index: int) -> Path:
    root = EXTRACTED / region / f"{title[0]:016X}_v{title[1]}"
    return root / ("romfs" if index == 0 else f"content{index}/romfs")


def rebuild(tree: Path, out: Path) -> Path:
    subprocess.run([str(TOOL), "-ctf", "romfs", str(out), "--romfs-dir", str(tree)], check=True, capture_output=True)
    return out


def rebuilt_folder(work: Path, region: str, title: tuple[int, int], indices: list[int]) -> Path:
    """추출 트리로 RomFS를 다시 만들어 원본 폴더로 묶는다."""
    folder = work / f"{title[0]:016X}-v{title[1]}"
    images = work / f"{title[0]:016X}-images"
    images.mkdir(parents=True)
    with ThreadPoolExecutor(8) as pool:
        made = list(pool.map(lambda i: rebuild(tree_of(region, title, i), images / f"{i}.romfs"), indices))
    write_source_folder(folder, title[0], title[1], dict(zip(indices, made)))
    shutil.rmtree(images)
    return folder


def same_as_cia(folder: Path, cia_path: Path) -> list[int]:
    """다시 만든 원본 폴더의 콘텐츠가 진짜 CIA의 레벨 3과 같은지. 다른 콘텐츠 번호를 돌려준다."""
    with ExitStack() as stack:
        mine, real = open_cia(stack, folder), open_cia(stack, cia_path)
        truth = {c.index: real.data[c.level3[0]:c.level3[0] + c.level3[1]] for c in real.contents if c.level3}
        return [c.index for c in mine.contents if c.index in truth and mine.data[c.offset:c.offset + c.size] != truth[c.index]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    for name in ("update-target", "dlc-target", "kor-update", "kor-dlc"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--jpn-update", type=Path)
    parser.add_argument("--jpn-dlc", type=Path)
    args = parser.parse_args()
    try:
        if args.out.exists():
            raise BuildError(f"{args.out}: 이미 있습니다.")
        work = args.out / "sources"
        report: dict = {"jpn_from": {}}
        # 3dstool이 정발 RomFS를 바이트까지 재현하는지(진짜 CIA가 있는 한국판으로)
        with ExitStack() as stack:
            kor_dlc_indices = [c.index for c in open_cia(stack, args.kor_dlc).contents if c.level3]
        check = work / "check"
        wrong = same_as_cia(rebuilt_folder(check, "kor", KOR_UPDATE, [0]), args.kor_update)
        wrong += same_as_cia(rebuilt_folder(check, "kor", KOR_DLC, kor_dlc_indices), args.kor_dlc)
        if wrong:
            raise BuildError(f"3dstool로 다시 만든 정발 한국판 RomFS가 진짜와 다릅니다(콘텐츠 {wrong}). 이 방법으로 일본판 원본을 대신할 수 없습니다.")
        report["rebuild_check"] = f"정발 한국판 업데이트 1개·추가 콘텐츠 {len(kor_dlc_indices)}개의 RomFS를 추출 트리로 다시 만들어 진짜 CIA와 같음을 확인"
        shutil.rmtree(check)

        jpn = {}
        for key, title, given, indices in (("update", JPN_UPDATE, args.jpn_update, [0]), ("dlc", JPN_DLC, args.jpn_dlc, list(range(13)))):
            if given:
                jpn[key], report["jpn_from"][key] = given, "cia"
            else:
                jpn[key], report["jpn_from"][key] = rebuilt_folder(work, "jpn", title, indices), "rebuilt"

        # 설치된 정발판은 원본으로 삼지 않는다(RC7, TESTING T109): 실기 FS가 설치된 SD 타이틀의 RomFS를 열어 주지 않아(D9004676)
        # 정발판을 읽는 팩은 실기에서 만들 수 없었다. 업데이트는 정발 v9216에서 읽던 15 MB를 팩에 싣고(팩 +2.4 MB),
        # 추가 콘텐츠는 처음부터 일본판만 읽었다(정발 추가 콘텐츠를 더해도 팩이 70KB밖에 줄지 않는다, 2026-12-05 측정).
        # 되돌리기 팩은 정발 CIA 전체를 새 데이터로 싣는다(소유자 결정, 2026-12-18).
        jobs = (("update", args.update_target, [jpn["update"]], KOR_UPDATE[1], False),
                ("dlc", args.dlc_target, [jpn["dlc"]], KOR_DLC[1], False),
                ("update-undo", args.kor_update, [], None, True),
                ("dlc-undo", args.kor_dlc, [], None, True))
        for name, target, sources, official, undo in jobs:
            with ExitStack() as stack:
                goal = open_cia(stack, target)
                pack = args.out / f"plaza-{name}-v{goal.version}.k3k"
            made = build_pack(target, sources, pack, official=official, undo=undo)
            if apply_pack(pack, sources) != made["output_sha256"]:
                raise BuildError("만든 팩을 풀어 보니 목표와 다릅니다.")
            report[name] = made
        (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
        for name in ("update", "dlc", "update-undo", "dlc-undo"):
            made = report[name]
            needs = sorted({(s["title"], s["version"]) for s in made["sources"]})
            print(name, "pack", made["pack_bytes"], "new", made["new"], "copied", made["copied"], "sources", needs)
        print("jpn_from", report["jpn_from"])
        return 0
    except (BuildError, subprocess.CalledProcessError, OSError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
