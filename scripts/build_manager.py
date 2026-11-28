r"""홈브류 앱(apps/k3ee-manager, apps/k3ee-badge)을 빌드한다.

    .venv\Scripts\python.exe scripts\build_manager.py

modules/*/module.json에서 모듈 목록 헤더(k3ee-manager/source/modules_gen.h)를 만들고, WSL Ubuntu의 devkitPro로
make 해서 workspace/build/manager/에 k3ee.3dsx(설치 상태 보기, 읽기 전용)와 k3ee-badge.3dsx(배지 시험)를 만든다.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.paths import BUILD  # noqa: E402

APP = ROOT / "apps" / "k3ee-manager"


def label(summary: str) -> str:
    """module.json의 summary 앞부분(첫 괄호·쌍점 앞)을 목록 이름으로 쓴다."""
    return re.split(r"[(:：]", summary, maxsplit=1)[0].strip()


def c_string(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def generate_header() -> str:
    lines = ["// scripts/build_manager.py가 modules/*/module.json에서 만든다. 고치지 말 것.", ""]
    entries = []
    for path in sorted((ROOT / "modules").glob("*/module.json")):
        meta = json.loads(path.read_text(encoding="utf-8"))
        name = meta["name"]
        ident = re.sub(r"\W", "_", name)
        installs = [int(t, 16) for t in meta.get("installs", [])]
        user = [int(t, 16) for t in meta.get("user_installs", [])]   # 소유자가 직접 설치하는 타이틀(SD)
        if len(installs) + len(user) > 8:
            raise SystemExit(f"{name}: 설치 타이틀이 8개를 넘는다")
        lines.append(f"static const u64 INSTALLS_{ident}[] = {{"
                     + ", ".join(f"0x{t:016X}ULL" for t in installs + user or [0]) + "};")
        luma = int(meta.get("luma_title_id", meta["title_id"]), 16)
        new3ds = any((t >> 28) & 0xF == 2 for t in installs)   # 타이틀 ID 하위 32비트가 0x2xxxxxxx면 New 3DS 전용
        entries.append(f"    {{{c_string(name)}, {c_string(label(meta['summary']))}, 0x{luma:016X}ULL, "
                       f"INSTALLS_{ident}, {len(installs)}, {len(user)}, {'true' if new3ds else 'false'}}},")
    lines += ["", "static const K3eeModule K3EE_MODULES[] = {", *entries, "};",
              f"#define K3EE_MODULE_COUNT {len(entries)}", ""]
    return "\n".join(lines)


def wsl_path(path: Path) -> str:
    resolved = str(path.resolve()).replace("\\", "/")
    return f"/mnt/{resolved[0].lower()}{resolved[2:]}"


APPS = {APP: "k3ee", ROOT / "apps" / "k3ee-badge": "k3ee-badge"}   # 앱 폴더 → Makefile의 TARGET


def make(app: Path) -> bool:
    script = f"set -e; source /etc/profile.d/devkit-env.sh 2>/dev/null || true; " \
             f"export DEVKITPRO=/opt/devkitpro DEVKITARM=/opt/devkitpro/devkitARM; cd '{wsl_path(app)}'; make -j4"
    result = subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-lc", script], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if result.returncode != 0:
        print(app.name, result.stdout[-4000:], result.stderr[-4000:])
    return result.returncode == 0


def main() -> int:
    (APP / "source" / "modules_gen.h").write_text(generate_header(), encoding="utf-8")
    out = BUILD / "manager"
    out.mkdir(parents=True, exist_ok=True)
    for app, target in APPS.items():
        if not make(app):
            return 1
        shutil.copyfile(app / f"{target}.3dsx", out / f"{target}.3dsx")
        print(out / f"{target}.3dsx", (out / f"{target}.3dsx").stat().st_size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
