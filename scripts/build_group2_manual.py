r"""닌텐도 비디오·어느새 TV·애니메이션 채널 한국어 전자 설명서를 만든다(k3ee/group2_manual.py).

    .venv\Scripts\python.exe scripts\build_group2_manual.py nintendo-video [--no-pictures]

결과: workspace/build/group2-manual/<모듈>/Manual.bcma. 설명서는 콘텐츠 1이라 LayeredFS로 바꿀 수 없으므로
scripts\build_group2_cia.py가 본편 CIA의 콘텐츠 1에 넣는다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.bcma import BcmaError  # noqa: E402
from k3ee.group2_manual import SPECS, build  # noqa: E402
from k3ee.manual import FontMetrics  # noqa: E402
from k3ee.paths import BUILD  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("module", choices=sorted(SPECS))
    parser.add_argument("--no-pictures", action="store_true", help="그림은 바꾸지 않는다(글만 시험)")
    args = parser.parse_args()
    from k3ee.plaza_manual import korean_font
    from k3ee.shotedit import TextPainter
    font = korean_font()
    try:
        data, report = build(SPECS[args.module], FontMetrics(font), None if args.no_pictures else TextPainter(font))
    except BcmaError as exc:
        print(exc)
        return 1
    out = BUILD / "group2-manual" / args.module / "Manual.bcma"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    report.update(path=str(out), size=len(data), sha256=hashlib.sha256(data).hexdigest())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
