"""개발 환경 점검: 도구, boot9.bin, 받아 둔 타이틀의 복호화 가능 여부.

    .venv\\Scripts\\python.exe scripts\\check_env.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# 콘솔 인코딩(cp949 등)으로 못 쓰는 글자가 있어도 죽지 않게 한다
for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from k3ee.paths import CONFIGS, DUMPS, EXTRACTED, ROOT, ensure_boot9  # noqa: E402


def _line(ok: bool | None, text: str) -> None:
    mark = {True: "[ OK ]", False: "[없음]", None: "[ -- ]"}[ok]
    print(f"{mark} {text}")


def main() -> int:
    problems = 0

    print("== PC 도구 (tools/) ==")
    lock = json.loads((CONFIGS / "tools.lock.json").read_text(encoding="utf-8"))
    for name, spec in lock["tools"].items():
        present = (ROOT / "tools" / name / spec["check"]).is_file()
        _line(present, f"{name} {spec['version']}: {spec['purpose']}")
        problems += not present

    print("\n== 키 ==")
    boot9 = ensure_boot9()
    if boot9 is None:
        _line(False, "boot9.bin: workspace/private/boot9.bin 에 두면 된다 (docs/DUMPING.md)")
        problems += 1
    else:
        size = boot9.stat().st_size
        _line(size in (0x10000, 0x8000), f"boot9.bin: {boot9} ({size:#x} 바이트)")

    print("\n== 받아 둔 타이틀 (workspace/dumps/nus) ==")
    nus = DUMPS / "nus"
    downloaded = sorted(p for p in nus.glob("*_v*") if (p / "tmd").is_file()) if nus.is_dir() else []
    _line(bool(downloaded), f"{len(downloaded)}개")

    if boot9 and downloaded:
        from pyctr.type.cdn import CDNReader

        sample = min(downloaded, key=lambda p: sum(f.stat().st_size for f in p.iterdir()))
        try:
            with CDNReader(sample / "tmd") as cdn:
                ncch = cdn.contents[0]
                _line(True, f"복호화 시험: {sample.name} → 제품 코드 {ncch.product_code}")
        except Exception as exc:
            _line(False, f"복호화 시험 실패 ({sample.name}): {type(exc).__name__}: {exc}")
            problems += 1

    extracted = sorted(EXTRACTED.glob("*/*/info.json")) if EXTRACTED.is_dir() else []
    print("\n== 풀어 둔 타이틀 (workspace/extracted) ==")
    _line(bool(extracted) or None, f"{len(extracted)}개")

    print("\n문제 없음" if not problems else f"\n확인할 항목 {problems}개")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
