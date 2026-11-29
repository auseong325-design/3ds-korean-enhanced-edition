r"""빌드한 모듈을 SD 카드에 올리거나 되돌린다. 지금까지 손으로 하던 복사·병합·백업을 한 번에 한다.

    .venv\Scripts\python.exe scripts\deploy_sd.py D:\ --dry-run        무엇이 바뀌는지만 보기
    .venv\Scripts\python.exe scripts\deploy_sd.py D:\                  전체 빌드 후 올리기
    .venv\Scripts\python.exe scripts\deploy_sd.py D:\ mset home-menu   일부 모듈만
    .venv\Scripts\python.exe scripts\deploy_sd.py D:\ --remove         이 프로젝트가 올린 파일 전부 되돌리기

- 먼저 scripts/build_modules.py와 같은 빌드를 하고, 모듈의 installs에 적힌 타이틀은 CIA를 만들어 SD의 cias/k3ee/에 둔다.
- 모듈의 companions에 적힌 다른 프로젝트(예: 닌텐도 존의 SatellaZone)가 SD에 있으면 그에 맞춘 파일로 바꿔 쓴다.
  그러므로 그 프로젝트를 설치·업데이트·제거한 뒤에는 이 스크립트를 다시 돌린다.
- 다른 프로젝트의 code.ips는 보관(code.ips.before-k3ee)한 뒤 병합한다. 바뀌거나 지워지는 SD 파일은 모두
  workspace/private/sd-backup/<시각>/ 에 같은 경로로 복사된다. 자세한 규칙은 k3ee/deploy.py.
- 닌텐도 타이틀(CIA) 설치는 본체에서 FBI로 한다. 이 스크립트는 NAND에 아무것도 쓰지 않는다.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from k3ee.build import BuildError, build_module, find_extracted  # noqa: E402
from k3ee.cia import build_cia, verify_cia  # noqa: E402
from k3ee.deploy import Deployer  # noqa: E402
from k3ee.paths import BUILD, DUMPS, PRIVATE, ensure_boot9  # noqa: E402


def load_companion(handler: str, original_romfs: Path):
    """module.json의 companions[].handler(`k3ee.모듈:클래스`) → 공존 대상 객체(k3ee/deploy.py 참고)."""
    import importlib

    module_name, cls = handler.split(":")
    if not module_name.startswith("k3ee."):
        raise BuildError(f"companions는 k3ee 안의 클래스만 쓴다 ({handler})")
    return getattr(importlib.import_module(module_name), cls)(original_romfs)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sd", type=Path, help="SD 카드 루트 (예: D:\\)")
    parser.add_argument("modules", nargs="*", help="모듈 이름 (생략하면 전부)")
    parser.add_argument("--dry-run", action="store_true", help="바꾸지 않고 무엇이 바뀌는지만 본다")
    parser.add_argument("--remove", action="store_true", help="이 프로젝트가 올린 파일을 지우고 원래 code.ips를 되돌린다")
    parser.add_argument("--force", action="store_true", help="우리 것이 아닌 RomFS 파일과 겹치면 백업 후 덮어쓴다")
    parser.add_argument("--no-cia", action="store_true", help="CIA를 만들거나 복사하지 않는다")
    args = parser.parse_args()

    sd_titles = args.sd / "luma" / "titles"
    if not (args.sd / "luma").is_dir():
        print(f"{args.sd}에 luma 폴더가 없다 — SD 카드 루트를 지정했는지 확인")
        return 2

    # Luma 버전·IPS 규칙·config.ini 점검(막지는 않고 알린다 — scripts/check_luma.py)
    from k3ee.luma_compat import check_sd
    for line in check_sd(args.sd).lines():
        print(line)

    modules = sorted(p.parent for p in (ROOT / "modules").glob("*/module.json"))
    if args.modules:
        modules = [m for m in modules if m.name in args.modules]
    metas = {m.name: json.loads((m / "module.json").read_text(encoding="utf-8")) for m in modules}

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dist = BUILD / "dist" / "sd"
    originals: dict[str, Path] = {}
    companions: dict[str, list] = {}
    tids: list[str] = []
    for name, meta in metas.items():
        tid = meta.get("luma_title_id", meta["title_id"]).upper()
        extracted = find_extracted(meta["title_id"], meta["version"])
        originals[tid] = extracted / "exefs" / "code.bin"
        companions[tid] = [load_companion(c["handler"], extracted / "romfs") for c in meta.get("companions", [])]
        tids.append(tid)

    if not args.remove:
        if (dist / "luma" / "titles").exists():
            for tid in tids:
                shutil.rmtree(dist / "luma" / "titles" / tid, ignore_errors=True)
        for module in modules:
            try:
                build_module(module, dist)
            except (BuildError, KeyError, FileNotFoundError) as exc:
                print(f"[빌드 실패] {module.name}: {exc}")
                return 1
        print(f"빌드: {len(modules)}개 모듈")

    dep = Deployer(dist / "luma" / "titles", sd_titles, PRIVATE / "sd-backup" / stamp, originals,
                   dry_run=args.dry_run, force=args.force, companions=companions)
    for name, meta in metas.items():
        tid = meta.get("luma_title_id", meta["title_id"]).upper()
        if args.remove:
            dep.remove_title(tid)
        else:
            dep.deploy_title(tid)

    if not args.remove and not args.no_cia:
        if ensure_boot9() is None:
            print("boot9.bin이 없어 CIA를 검증할 수 없어 건너뛴다")
        else:
            cia_dir = args.sd / "cias" / "k3ee"
            for meta in metas.values():
                for tid in meta.get("installs", []):
                    srcs = sorted((DUMPS / "nus").glob(f"{tid.upper()}_v*"))
                    if not srcs:
                        dep.report.conflicts.append(f"CIA {tid} — CDN에서 받아 둔 것이 없다(scripts/fetch_nus.py)")
                        continue
                    cia = BUILD / "cia" / f"{srcs[-1].name}.cia"
                    if not cia.exists():
                        build_cia(srcs[-1], cia)
                        if verify_cia(cia):
                            dep.report.conflicts.append(f"CIA {cia.name} — 검증 실패")
                            continue
                    target = cia_dir / cia.name
                    if target.exists() and target.stat().st_size == cia.stat().st_size and target.read_bytes() == cia.read_bytes():
                        dep.report.unchanged.append(f"cias/k3ee/{cia.name}")
                    else:
                        if not args.dry_run:
                            cia_dir.mkdir(parents=True, exist_ok=True)
                            shutil.copyfile(cia, target)
                        dep.report.written.append(f"cias/k3ee/{cia.name}")

    print(("[미리보기] " if args.dry_run else "") + ("되돌리기" if args.remove else "올리기") + f" — 백업: {PRIVATE / 'sd-backup' / stamp}")
    for line in dep.report.lines():
        print(line)
    return 1 if dep.report.conflicts else 0


if __name__ == "__main__":
    raise SystemExit(main())
