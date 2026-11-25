r"""CDN에서 받아 둔 타이틀(workspace/dumps/nus/<TID>_v<버전>)을 설치용 CIA로 묶는다.

    .venv\Scripts\python.exe scripts\make_cia.py 000400100002C000 0004001B00018002
    .venv\Scripts\python.exe scripts\make_cia.py --module nnid-settings      모듈의 installs 목록

티켓·TMD·콘텐츠는 닌텐도 CDN의 바이트 그대로다(서명 유지). 결과는 workspace/build/cia/ 에 나오고,
만든 뒤 다시 읽어 콘텐츠 SHA-256을 TMD와 대조한다. 본체에서는 FBI로 설치한다.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.cia import build_cia, verify_cia  # noqa: E402
from k3ee.paths import BUILD, DUMPS, ensure_boot9  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("title_ids", nargs="*")
    parser.add_argument("--module", action="append", default=[], help="modules/<이름>/module.json의 installs를 더한다")
    args = parser.parse_args()

    wanted = [t.upper() for t in args.title_ids]
    for name in args.module:
        meta = json.loads((ROOT / "modules" / name / "module.json").read_text(encoding="utf-8"))
        wanted += [t.upper() for t in meta.get("installs", [])]
    wanted = list(dict.fromkeys(wanted))
    if not wanted:
        parser.print_help()
        return 2
    if ensure_boot9() is None:
        print("boot9.bin이 없어 검증할 수 없다 (workspace/private/boot9.bin)")
        return 1

    failed = 0
    for title_id in wanted:
        sources = sorted((DUMPS / "nus").glob(f"{title_id}_v*"))
        if not sources:
            print(f"[실패] {title_id}: 받아 둔 것이 없다 (scripts/fetch_nus.py)")
            failed += 1
            continue
        src = sources[-1]
        out = BUILD / "cia" / f"{src.name}.cia"
        info = build_cia(src, out)
        problems = verify_cia(out)
        if problems:
            failed += 1
            print(f"[실패] {out.name}: {'; '.join(problems)}")
        else:
            print(f"[ OK ] {out.name}  {info['title_id']} v{info['version']}  콘텐츠 {info['contents']}개  {info['size']:,} 바이트")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
