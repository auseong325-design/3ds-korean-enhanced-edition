r"""Ghidra headless 래퍼: 추출한 타이틀을 한 번 분석해 두고, 주소로 디컴파일을 뽑는다.

    .venv\Scripts\python.exe scripts\analysis\gh.py import <추출 폴더>
    .venv\Scripts\python.exe scripts\analysis\gh.py decomp <추출 폴더> <주소> [주소...] [x:<주소>...]

프로젝트는 workspace/build/ghidra/<폴더 이름>/ 에 둔다. import는 타이틀당 몇 분 걸리고 한 번만 하면 된다.
decomp의 `x:<주소>`는 그 주소를 참조하는 곳 목록을 낸다.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.code2elf import convert  # noqa: E402
from k3ee.paths import BUILD  # noqa: E402

for _s in (sys.stdout, sys.stderr):
    _s.reconfigure(errors="replace")

HEADLESS = next((ROOT / "tools" / "ghidra").glob("ghidra_*/support/analyzeHeadless.bat"))
SCRIPTS = Path(__file__).resolve().parent / "ghidra"

# Ghidra 설정·OSGi 캐시를 프로젝트 안에 둔다. 기본 위치(%APPDATA%\ghidra)에서는 JDK 25에서
# Felix가 "The data file must be inside the data dir"로 죽는다.
ENV = dict(os.environ, XDG_CONFIG_HOME=str(BUILD / "ghidra" / "_cfg"))


def _project(folder: Path) -> tuple[Path, str]:
    name = f"{folder.parent.name}_{folder.name}"
    return BUILD / "ghidra" / name, name


def do_import(folder: Path) -> int:
    proj_dir, name = _project(folder)
    if (proj_dir / f"{name}.gpr").exists():
        print(f"이미 있음: {proj_dir}")
        return 0
    proj_dir.mkdir(parents=True, exist_ok=True)
    elf = convert(folder)
    cmd = [str(HEADLESS), str(proj_dir), name, "-import", str(elf), "-processor", "ARM:LE:32:v6",
           "-cspec", "default", "-analysisTimeoutPerFile", "3600"]
    log = proj_dir / "import.log"
    with log.open("w", encoding="utf-8", errors="replace") as fh:
        # stdin을 닫아 둔다: 실패하면 .bat이 pause로 멈춘다
        rc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=ENV).returncode
    print(f"{name}: rc={rc} (로그 {log})")
    return rc


def do_decomp(folder: Path, addrs: list[str]) -> int:
    proj_dir, name = _project(folder)
    elf_name = next(folder.glob("*.elf")).name
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.txt"
        cmd = [str(HEADLESS), str(proj_dir), name, "-process", elf_name, "-noanalysis", "-readOnly",
               "-scriptPath", str(SCRIPTS), "-postScript", "K3Decomp.java", str(out), *addrs]
        res = subprocess.run(cmd, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, env=ENV)
        if not out.exists():
            print(res.stdout[-3000:], res.stderr[-2000:])
            return 1
        print(out.read_text(encoding="utf-8"))
    return 0


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[1] not in ("import", "decomp"):
        print(__doc__)
        return 2
    if sys.argv[1] == "import":
        (BUILD / "ghidra" / "_cfg").mkdir(parents=True, exist_ok=True)
        folders = [Path(a).resolve() for a in sys.argv[2:]]
        with ThreadPoolExecutor(max_workers=4) as pool:
            return max(pool.map(do_import, folders))
    return do_decomp(Path(sys.argv[2]).resolve(), sys.argv[3:])


if __name__ == "__main__":
    raise SystemExit(main())
