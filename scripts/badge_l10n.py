r"""배지 뽑기 센터 한국어화 작업 도구.

    .venv\Scripts\python.exe scripts\badge_l10n.py export            영어 원문을 workspace/build/badge-l10n/<묶음>/<경로>.txt로
    .venv\Scripts\python.exe scripts\badge_l10n.py import 묶음.txt   번역 묶음을 modules/badge-arcade/strings/ JSON으로
    .venv\Scripts\python.exe scripts\badge_l10n.py status            남은 문구 수

텍스트 형식: `### <묶음>/<SARC 안 경로(.msbt 뺌)>` 줄 뒤에 `@<레이블>` 줄과 문구 줄들. 문구는 다음 `@`·`###` 줄 전까지이고
여러 줄이면 그대로 줄바꿈이 된다. export도 같은 형식이다(첫 줄 `###` 없이 파일 하나에 한 MSBT).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee import sarc  # noqa: E402
from k3ee.msbt import read_msbt  # noqa: E402
from k3ee.paths import BUILD, EXTRACTED  # noqa: E402

MODULE = ROOT / "modules" / "badge-arcade"
MESSAGE = EXTRACTED / "usa/0004000E00153500_v5136/romfs/message"
GROUPS = {
    "rom": MESSAGE / "rom/USen/Center.sarc",
    "layout": MESSAGE / "rom/USen/LayoutMsg.sarc",
    "boss": MESSAGE / "boss_USA/USen/Center_DefaultRomfs.sarc",
}
TAG = re.compile(r"</?\d+\.\d+(?::[0-9A-F]*)?>")
PUA = re.compile("[-]")   # 버튼 그림 글자(A·B·십자 버튼 등)


def tags(text: str) -> list[str]:
    """비교할 제어 표시. 영어 단·복수형을 고르는 <3.1:…>는 한국어에서 뺄 수 있으므로 비교하지 않는다."""
    return sorted(t for t in TAG.findall(text) if not t.startswith("<3.1:"))


def sources() -> dict[str, dict[str, str]]:
    """'<묶음>/<경로>' → {레이블: 영어} (빈 문구 제외)."""
    out = {}
    for group, path in GROUPS.items():
        for name, data in sarc.read(path.read_bytes()).items():
            if data[:8] == b"MsgStdBn":
                rows = {k: v for k, v in read_msbt(data).items() if v.strip()}
                if rows:
                    out[f"{group}/{name[:-5]}"] = rows
    return out


def export() -> None:
    out = BUILD / "badge-l10n"
    for key, rows in sources().items():
        dest = out / f"{key}.txt"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("".join(f"@{k}\n{show(v)}\n" for k, v in rows.items()), encoding="utf-8")
    print(out)


def show(text: str) -> str:
    """버튼 그림 글자는 화면에 안 보이므로 {U+E000} 꼴로 적는다."""
    return PUA.sub(lambda m: f"{{U+{ord(m.group()):04X}}}", text)


def unshow(text: str) -> str:
    return re.sub(r"\{U\+([0-9A-F]{4})\}", lambda m: chr(int(m.group(1), 16)), text)


def parse(text: str, src: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    key = label = None
    lines: list[str] = []

    def flush():
        if key and label is not None:
            result.setdefault(key, {})[label] = "\n".join(lines)

    for line in unshow(text).split("\n"):
        if line.startswith("### "):
            flush()
            key, label, lines = line[4:].strip(), None, []
            if key not in src:
                raise SystemExit(f"원문에 없는 파일: {key}")
        elif line.startswith("@") and key and line[1:] in src[key]:
            flush()
            label, lines = line[1:], []
        elif label is not None:
            lines.append(line)
    flush()
    # 묶음 끝의 빈 줄은 다음 항목 구분용이므로 원문이 줄바꿈으로 끝나지 않으면 지운다
    for key, rows in result.items():
        for label, value in rows.items():
            original = src[key][label]
            while value.endswith("\n") and not original.endswith("\n" * (len(value) - len(value.rstrip("\n")))):
                value = value[:-1]
            rows[label] = value
    return result


def import_batch(path: Path) -> None:
    src = sources()
    batch = parse(path.read_text(encoding="utf-8"), src)
    problems = []
    for key, rows in batch.items():
        for label, value in rows.items():
            if tags(value) != tags(src[key][label]):
                problems.append(f"{key} {label}: 제어 표시가 원문과 다르다")
            if sorted(PUA.findall(value)) != sorted(PUA.findall(src[key][label])):
                problems.append(f"{key} {label}: 버튼 그림 글자가 원문과 다르다")
    if problems:
        raise SystemExit("\n".join(problems))
    for key, rows in batch.items():
        group, member = key.split("/", 1)
        dest = MODULE / "strings" / group / f"{member}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        current = json.loads(dest.read_text(encoding="utf-8")) if dest.exists() else {}
        current.update(rows)
        order = list(src[key])
        current = {k: current[k] for k in sorted(current, key=lambda k: order.index(k) if k in order else -1)}
        dest.write_text(json.dumps(current, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{sum(len(r) for r in batch.values())}개 문구, 파일 {len(batch)}개")


def status() -> None:
    src = sources()
    total = done = 0
    missing = []
    for key, rows in src.items():
        group, member = key.split("/", 1)
        path = MODULE / "strings" / group / f"{member}.json"
        have = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        total += len(rows)
        done += sum(1 for k in rows if k in have)
        left = [k for k in rows if k not in have]
        if left:
            missing.append((key, len(left)))
    print(f"번역 {done}/{total}")
    for key, n in missing:
        print(f"  {key}: {n}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    command = sys.argv[1] if len(sys.argv) > 1 else "status"
    if command == "export":
        export()
    elif command == "import":
        import_batch(Path(sys.argv[2]))
    else:
        status()
