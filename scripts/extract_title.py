"""CIA / CXI / .app 파일을 workspace/extracted 아래에 푼다.

사용 예::

    .venv\\Scripts\\python.exe scripts\\extract_title.py workspace\\dumps\\kor\\*.cia --region kor
    .venv\\Scripts\\python.exe scripts\\extract_title.py some.cxi --out workspace\\extracted\\tmp\\some

--out을 주지 않으면 workspace/extracted/<region>/<TitleID>_v<버전>/ 에 푼다.
"""

from __future__ import annotations

import argparse
import glob
import shutil
import sys
import tempfile
from pathlib import Path

# 콘솔 인코딩(cp949 등)으로 못 쓰는 글자가 있어도 죽지 않게 한다
for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from k3ee.extract import extract  # noqa: E402
from k3ee.paths import EXTRACTED, ensure_boot9  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("inputs", nargs="+", help="CIA/CXI/.app 파일 (와일드카드 가능)")
    parser.add_argument("--region", default="unknown", help="출력 하위 폴더 이름 (kor/jpn/usa/eur)")
    parser.add_argument("--out", type=Path, help="출력 폴더를 직접 지정 (입력이 하나일 때만)")
    parser.add_argument("--force", action="store_true", help="이미 있는 출력 폴더를 지우고 다시 푼다")
    args = parser.parse_args()

    ensure_boot9()

    files: list[Path] = []
    for pattern in args.inputs:
        matched = [Path(p) for p in glob.glob(pattern)]
        files += matched if matched else [Path(pattern)]
    if args.out and len(files) != 1:
        parser.error("--out은 입력이 하나일 때만 쓸 수 있다")

    failures = 0
    for path in files:
        if not path.is_file():
            print(f"[없음] {path}")
            failures += 1
            continue
        try:
            if args.out:
                target = args.out
                if target.exists() and args.force:
                    shutil.rmtree(target)
                info = extract(path, target)
            else:
                # 타이틀 ID·버전을 알아야 폴더 이름을 정할 수 있으므로 임시 폴더에 먼저 푼다
                parent = EXTRACTED / args.region
                parent.mkdir(parents=True, exist_ok=True)
                tmp = Path(tempfile.mkdtemp(prefix="_tmp_", dir=parent))
                try:
                    info = extract(path, tmp)
                    target = parent / _folder_name(info, path)
                    if target.exists():
                        if not args.force:
                            print(f"[건너뜀] {target} 이미 있음 (--force로 덮어쓰기)")
                            continue
                        shutil.rmtree(target)
                    tmp.rename(target)
                finally:
                    if tmp.exists():
                        shutil.rmtree(tmp, ignore_errors=True)
            print(f"[완료] {path.name} -> {target}")
        except Exception as exc:  # 한 파일이 실패해도 나머지는 계속
            print(f"[실패] {path.name}: {type(exc).__name__}: {exc}")
            failures += 1
    return 1 if failures else 0


def _folder_name(info: dict, path: Path) -> str:
    if info.get("container") == "cia":
        return f"{info['title_id'].upper()}_v{info['title_version']}"
    program_id = info.get("program_id", "").upper()
    return f"{program_id or path.stem}_ncch"


if __name__ == "__main__":
    raise SystemExit(main())
