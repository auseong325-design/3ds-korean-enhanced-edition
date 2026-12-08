"""Single-screen front end's job boundary. Reuses the original CIA worker."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ENGINE = ROOT / "apps/k3ee-pc-prep"
PORTABLE = (ROOT / "portable.json").is_file()
sys.path.insert(0, str(ENGINE))
import worker

PROFILES = ("plaza", "badge-arcade")
INDEX = ROOT / "apps/k3ee-manager/romfs/pkg/index.txt"
ROLLBACK_INDEX = ROOT / "configs/pc-rollback.json"
WORK = worker.BUILD / "k3ee-prep-screen"


@dataclass(frozen=True)
class Known:
    title: str
    version: int
    size: int
    sha: str


def known_builds() -> dict[str, Known]:
    builds = {}
    title = None
    if INDEX.is_file():
        for line in INDEX.read_text(encoding="utf-8").splitlines():
            fields = line.split()
            if len(fields) >= 5 and fields[0] == "J":
                title = fields[1]
            elif title and len(fields) == 4 and fields[0] == "K":
                builds[title] = Known(title, int(fields[1]), int(fields[2]), fields[3])
                title = None
            else:
                title = None
    return builds


def console_python() -> str:
    exe = Path(sys.executable)
    return str(exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe)


def installed_exports(profile: str, files: dict[str, Path], run: Path | None = None) -> list[worker.Export]:
    """Export only the exact prepared builds named in the manager manifest."""
    known = known_builds()
    exports = []
    for item in worker.feature(profile)["install"]:
        title = item["title_id"]
        source = files.get(title)
        build = known.get(title)
        if source is None or build is None:
            raise ValueError(f"{item['label']} 설치 파일이 필요합니다.")
        identity = worker.identify(source, verify_plain=True)
        if (identity != (title, build.version) or source.stat().st_size != build.size
                or worker.digest(source) != build.sha):
            raise ValueError(f"{item['label']} 파일이 관리 앱 확인본과 다릅니다. v{build.version} 확인본을 선택하세요.")
        if run is not None and source.name != Path(item["build_path"]).name:
            worker.reject_link(source)
            stage = run / Path(item["build_path"]).name
            try:
                os.link(source, stage)
            except OSError:
                shutil.copyfile(source, stage)
            source = stage
        exports.append(worker.Export(source, item["sd_dir"], item["label"], title, build.version, build.sha))
        print(f"확인 완료 · {item['label']} v{build.version}")
    return exports


def rollback_exports(profile: str, supplied: list[Path], run: Path) -> list[worker.Export]:
    if not supplied:
        return []
    listing = run / "inputs.json"
    listing.write_text(json.dumps([str(p) for p in supplied]), encoding="utf-8")
    staged = worker.stage_inputs(listing, run)
    spec = worker.feature(profile)
    if not PORTABLE:
        exports = worker.rollback_files(spec, staged)
    else:
        exports = portable_rollback_exports(spec, staged)
    named = []
    for item in exports:
        source = item.source.with_name(f"{item.title}_v{item.version}.cia")
        item.source.rename(source)
        named.append(replace(item, source=source))
    return named


def portable_rollback_exports(spec: dict, staged: Path) -> list[worker.Export]:
    pinned = worker.read_json(ROLLBACK_INDEX)
    entries = spec["rollback"]
    inputs = worker.cia_inputs(staged, [(it["title_id"], it["version"], it["label"]) for it in entries])
    exports = []
    for item in entries:
        title, version = item["title_id"], item["version"]
        source = inputs[title, version]
        sha = worker.digest(source)
        if sha != pinned.get(f"{title}_v{version}"):
            worker.need_key()
            failures = worker.verify_cia(source)
            if failures:
                raise ValueError(f"원복 파일 검증 실패 · {item['label']}\n" + "\n".join(failures))
        print(f"원복 파일 확인 · {item['label']} v{version}")
        exports.append(worker.Export(source, item["sd_dir"], item["label"], title, version, sha))
    return exports


def run_job(job: dict, output: Path, run: Path) -> int:
    profile, mode = job["profile"], job["mode"]
    if profile == "system":
        options = job["options"]
        if not options or any(option not in worker.CDN_OPTIONS for option in options):
            raise ValueError("준비할 순정 앱을 선택하세요.")
        exports = worker.official_build(run, options, download=True)
    elif profile in PROFILES and mode == "prepared":
        exports = installed_exports(profile, {title: Path(file) for title, file in job["files"].items()}, run)
        if profile == "plaza":
            exports += rollback_exports(profile, [Path(file) for file in job.get("rollback", [])], run)
    elif profile in PROFILES and mode == "rebuild" and not PORTABLE:
        listing = run / "inputs.json"
        listing.write_text(json.dumps(job["files"]), encoding="utf-8")
        command = [console_python(), "-u", str(ENGINE / "worker.py"), profile, "--mode", "rebuild",
                   "--inputs", str(listing), "--output", str(output)]
        if profile == "plaza" and job.get("rollback"):
            command.append("--rollback")
        return subprocess.run(command, cwd=ROOT, check=False).returncode
    else:
        raise ValueError("이 구성에서는 이 작업을 준비할 수 없습니다.")
    count = worker.export_files(output.absolute(), exports)
    print(f"준비 완료 · 새 파일 {count}개")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("job", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        job = json.loads(args.job.read_text(encoding="utf-8"))
        WORK.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="job-", dir=WORK) as tmp:
            return run_job(job, args.output, Path(tmp))
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"준비 중단 · {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001 - 예상하지 못한 오류도 한 줄로 알리고 끝낸다
        import traceback

        print(f"준비 중단 · {type(exc).__name__}: {exc}")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    raise SystemExit(main())
