"""닌텐도 업데이트 CDN(NUS)에서 시스템 타이틀을 받아 workspace에 푼다.

시스템 타이틀은 본체가 시스템 업데이트 때 받는 것과 같은 서버에서 TMD·공용 티켓(cetk)·
콘텐츠를 그대로 내려받을 수 있다. 복호화에는 자기 본체에서 뽑은 boot9.bin이 필요하다
(docs/DUMPING.md).

사용 예::

    .venv\\Scripts\\python.exe scripts\\fetch_nus.py --group pnid          # configs/titles.json의 그룹
    .venv\\Scripts\\python.exe scripts\\fetch_nus.py 000400300000A902       # 타이틀 ID 직접
    .venv\\Scripts\\python.exe scripts\\fetch_nus.py 000400300000A902 --version 15361

받은 원본은 workspace/dumps/nus/<TitleID>_v<버전>/, 푼 결과는
workspace/extracted/<region>/<TitleID>_v<버전>/ 에 놓인다.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# 콘솔 인코딩(cp949 등)으로 못 쓰는 글자가 있어도 죽지 않게 한다
for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyctr.type.cdn import CDNReader  # noqa: E402
from pyctr.type.tmd import TitleMetadataReader  # noqa: E402

from k3ee.extract import extract_ncch  # noqa: E402
from k3ee.paths import CONFIGS, DUMPS, EXTRACTED, ensure_boot9  # noqa: E402
from k3ee.titles import load_catalog, region_of, version_str  # noqa: E402

CDN = "http://nus.cdn.c.shop.nintendowifi.net/ccs/download"
_UA = "k3ee-fetch/0.1"


def _download(url: str, dest: Path, *, retries: int = 3) -> bool:
    """url을 dest에 받는다. 404면 False."""
    if dest.is_file() and dest.stat().st_size > 0:
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(request, timeout=60) as response, open(part, "wb") as out:
                while chunk := response.read(1 << 20):
                    out.write(chunk)
            part.replace(dest)
            return True
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return False
            if attempt == retries:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries:
                raise
        time.sleep(2 * attempt)
    return False


def fetch(title_id: str, version: int | None, *, extract: bool, force: bool) -> bool:
    title_id = title_id.upper()
    staging = DUMPS / "nus" / f"{title_id}_staging"
    tmd_name = "tmd" if version is None else f"tmd.{version}"
    if force and staging.exists():
        for f in staging.iterdir():
            f.unlink()

    if not _download(f"{CDN}/{title_id}/{tmd_name}", staging / "tmd"):
        print(f"[없음] {title_id}: CDN에 TMD가 없다")
        return False
    tmd = TitleMetadataReader.from_file(staging / "tmd")
    actual_version = int(tmd.title_version)

    final = DUMPS / "nus" / f"{title_id}_v{actual_version}"
    if final.exists():
        for f in staging.iterdir():
            f.unlink()
        staging.rmdir()
    else:
        staging.rename(final)

    if not _download(f"{CDN}/{title_id}/cetk", final / "cetk"):
        print(f"[없음] {title_id}: 공용 티켓(cetk)이 없다 — 시스템 타이틀이 아닐 수 있다")
        return False
    for record in tmd.chunk_records:
        if not _download(f"{CDN}/{title_id}/{record.id}", final / record.id):
            print(f"[없음] {title_id}: 콘텐츠 {record.id}")
            return False
    print(f"[받음] {title_id} v{actual_version} ({version_str(actual_version)}) -> {final}")

    if not extract:
        return True
    if ensure_boot9() is None:
        print("        boot9.bin이 없어 풀지 않았다 (workspace/private/boot9.bin에 두면 된다)")
        return True

    out_dir = EXTRACTED / region_of(title_id) / f"{title_id}_v{actual_version}"
    if out_dir.exists() and not force:
        print(f"        이미 풀려 있음: {out_dir}")
        return True
    info: dict = {"container": "cdn", "title_id": title_id.lower(), "title_version": actual_version, "contents": {}}
    with CDNReader(final / "tmd") as cdn:
        for index, ncch in cdn.contents.items():
            target = out_dir if int(index) == 0 else out_dir / f"content{int(index)}"
            info["contents"][str(int(index))] = extract_ncch(ncch, target)
    (out_dir / "info.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"        풀림: {out_dir}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("title_ids", nargs="*", help="16자리 타이틀 ID")
    parser.add_argument("--group", action="append", default=[], help="configs/titles.json의 그룹 이름 (여러 번 가능)")
    parser.add_argument("--version", type=int, help="특정 타이틀 버전 (타이틀 ID 하나일 때만)")
    parser.add_argument("--no-extract", action="store_true", help="받기만 하고 풀지 않는다")
    parser.add_argument("--force", action="store_true", help="이미 받은/푼 것도 다시 처리한다")
    parser.add_argument("--list", action="store_true", help="그룹 목록만 보여준다")
    args = parser.parse_args()

    catalog = load_catalog(CONFIGS / "titles.json")
    if args.list:
        for name, group in catalog["groups"].items():
            print(f"{name}: {group['description']} ({len(group['titles'])}개)")
        return 0

    targets = [t.upper() for t in args.title_ids]
    for name in args.group:
        if name not in catalog["groups"]:
            parser.error(f"모르는 그룹: {name} (--list로 확인)")
        targets += [t.upper() for t in catalog["groups"][name]["titles"]]
    targets = list(dict.fromkeys(targets))
    if not targets:
        parser.error("타이틀 ID나 --group이 필요하다")
    if args.version is not None and len(targets) != 1:
        parser.error("--version은 타이틀 ID 하나일 때만 쓸 수 있다")

    ok = 0
    for title_id in targets:
        try:
            ok += fetch(title_id, args.version, extract=not args.no_extract, force=args.force)
        except Exception as exc:
            print(f"[실패] {title_id}: {type(exc).__name__}: {exc}")
    print(f"\n{ok}/{len(targets)} 완료")
    return 0 if ok == len(targets) else 1


if __name__ == "__main__":
    raise SystemExit(main())
