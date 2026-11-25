r"""modules/ 아래 모듈을 빌드해 SD 카드에 그대로 복사할 수 있는 폴더를 만든다.

    .venv\Scripts\python.exe scripts\build_modules.py            전부
    .venv\Scripts\python.exe scripts\build_modules.py mset       이름으로 고르기

결과는 workspace/build/dist/sd/ 아래에 SD 카드와 같은 경로(luma/titles/<TID>/...)로 나온다.
SD 카드에는 쓰지 않는다. 풀어 둔 원본(workspace/extracted)이 있어야 한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.build import BuildError, build_module  # noqa: E402
from k3ee.paths import BUILD  # noqa: E402


def main() -> int:
    wanted = sys.argv[1:]
    modules = sorted(p.parent for p in (ROOT / "modules").glob("*/module.json"))
    if wanted:
        modules = [m for m in modules if m.name in wanted]
    if not modules:
        print("빌드할 모듈이 없다")
        return 1
    out_root = BUILD / "dist" / "sd"
    failed = 0
    for module in modules:
        try:
            made = build_module(module, out_root)
        except (BuildError, KeyError, FileNotFoundError) as exc:
            print(f"[실패] {module.name}: {exc}")
            failed += 1
            continue
        print(f"[ OK ] {module.name}")
        for path in made:
            print(f"        {path.relative_to(out_root)}  ({path.stat().st_size} 바이트)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
