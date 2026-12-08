"""플랜 B 보관본: 본체 도구가 닌텐도 업데이트 서버(NUS)에서 받는 시스템 타이틀의 원본을 모아 둔다.

닌텐도가 서버를 닫으면 이 보관본으로 같은 파일을 내놓는다(낼지, 어떻게 낼지는 그때 소유자가 정한다).
받는 타이틀과 그 해시는 본체 도구의 패치 묶음 색인(T·t·c 줄)이 정한다. 이 스크립트는 그 해시와 바이트까지 같은 것만 모은다.
보관본은 Git 밖 `workspace/planb/`에 둔다(닌텐도 파일이다. 저장소에 넣지 않는다):

  nus/ccs/download/<타이틀 ID>/tmd.<버전>, cetk, <콘텐츠 ID>   서버와 같은 경로. 그대로 웹 서버로 내놓으면 도구가 받는 주소가 된다
  cia/<타이틀 ID>-v<버전>.cia                                  도구가 받아 묶는 것과 바이트까지 같은 CIA.
                                                              SD의 cias 폴더에 넣으면 도구가 ｢닌텐도 원본과 같음｣으로 확인하고 설치한다
  manifest.json                                               파일마다 크기·SHA-256, 기준으로 삼은 패치 묶음의 빌드

  .venv\\Scripts\\python.exe scripts\\planb_archive.py collect [--pkg <패치 묶음 폴더>]
      받아 둔 CDN 원본(workspace/dumps/nus, scripts/fetch_nus.py)에서 모으고 해시를 대조한다. 서버에 붙지 않는다.
  .venv\\Scripts\\python.exe scripts\\planb_archive.py check [--pkg <패치 묶음 폴더>]
      보관본이 패치 묶음의 해시와 같은지 본다(파일을 모두 다시 읽는다).
  .venv\\Scripts\\python.exe scripts\\planb_archive.py serve [--port 8580]
      에뮬레이터 시험용: nus/를 이 PC의 웹 서버로 내놓는다(시험용 빌드가 닌텐도 서버 대신 여기서 받는다).

--pkg를 주지 않으면 workspace/build 아래에서 가장 최근에 만든 본체 도구의 패치 묶음(romfs/pkg)을 쓴다.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import http.server
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from k3ee.cia import build_cia  # noqa: E402
from k3ee.paths import BUILD, DUMPS, WORKSPACE  # noqa: E402

PLANB = WORKSPACE / "planb"
MIRROR = PLANB / "nus" / "ccs" / "download"


def sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def newest_package() -> Path:
    found = sorted(BUILD.glob("tool*/romfs/pkg/index.txt"), key=lambda p: p.stat().st_mtime)
    if not found:
        raise SystemExit("본체 도구의 패치 묶음이 없습니다. scripts/build_tool.py로 먼저 만드십시오.")
    return found[-1].parent


def pinned_titles(package: Path) -> tuple[str, list[dict]]:
    """패치 묶음 색인에서 받는 타이틀(T 줄 + 해시 t·c 줄)."""
    lines = (package / "index.txt").read_text(encoding="utf-8").splitlines()
    build = next((line.removeprefix("build ") for line in lines if line.startswith("build ")), "?")
    titles: list[dict] = []
    for line in lines:
        kind, _, rest = line.partition(" ")
        if kind == "T":
            tid, version, media, _total, name = rest.split(" ", 4)
            titles.append({"tid": tid, "version": int(version), "media": media, "name": name, "tmd": None, "cetk": None, "contents": []})
        elif kind == "t" and titles:
            tmd_size, tmd_sha, cetk_size, cetk_sha = rest.split(" ")
            titles[-1]["tmd"] = (int(tmd_size), tmd_sha)
            titles[-1]["cetk"] = (int(cetk_size), cetk_sha)
        elif kind == "c" and titles:
            cid, index, size, sha = rest.split(" ")
            titles[-1]["contents"].append({"id": cid, "index": int(index), "size": int(size), "sha": sha})
    pinned = [t for t in titles if t["tmd"] is not None]
    if not pinned:
        raise SystemExit(f"{package}: 닌텐도 원본 해시(t·c 줄)가 있는 타이틀이 없습니다")
    return build, pinned


def expected(title: dict) -> dict[str, tuple[int, str]]:
    """서버 경로의 파일 이름 → (크기, SHA-256)."""
    files = {f"tmd.{title['version']}": title["tmd"], "cetk": title["cetk"]}
    for content in title["contents"]:
        files[content["id"]] = (content["size"], content["sha"])
    return files


def matches(path: Path, size: int, sha: str) -> bool:
    return path.is_file() and path.stat().st_size == size and sha_file(path) == sha


def collect(package: Path) -> int:
    build, titles = pinned_titles(package)
    entries = []
    for title in titles:
        tid, version = title["tid"], title["version"]
        source = DUMPS / "nus" / f"{tid}_v{version}"
        target = MIRROR / tid
        target.mkdir(parents=True, exist_ok=True)
        files = {}
        for name, (size, sha) in expected(title).items():
            out = target / name
            if not matches(out, size, sha):
                origin = source / ("tmd" if name.startswith("tmd.") else name)
                if not matches(origin, size, sha):
                    print(f"[없음] {tid} v{version} {name}: {origin}에 해시가 맞는 파일이 없습니다(scripts/fetch_nus.py {tid} --version {version})")
                    return 1
                part = out.with_name(out.name + ".part")
                shutil.copyfile(origin, part)
                if not matches(part, size, sha):
                    part.unlink()
                    print(f"[실패] {out}: 복사한 파일의 해시가 다릅니다")
                    return 1
                part.replace(out)
            files[name] = {"size": size, "sha256": sha}
        # 도구가 받아 묶는 것과 같은 CIA(k3ee.cia.build_cia는 Rust의 cdn::fetch_cia와 바이트까지 같다 — tests/test_tool_rs.py)
        cia = PLANB / "cia" / f"{tid}-v{version}.cia"
        cia.parent.mkdir(parents=True, exist_ok=True)
        if not cia.is_file():
            part = cia.with_name(cia.name + ".part")
            build_cia(source, part)
            part.replace(cia)
        entries.append({"tid": tid, "version": version, "media": title["media"], "name": title["name"], "files": files,
                        "cia": {"path": f"cia/{cia.name}", "size": cia.stat().st_size, "sha256": sha_file(cia)}})
        print(f"[모음] {tid} v{version} {title['name']}: 파일 {len(files)}개, CIA {cia.stat().st_size:,}바이트")
    manifest = {"about": "본체 도구가 닌텐도 업데이트 서버에서 받는 시스템 타이틀의 원본(플랜 B). scripts/planb_archive.py",
                "package_build": build, "server_path": "nus/ccs/download/<타이틀 ID>/<파일>", "titles": entries}
    (PLANB / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    total = sum(e["cia"]["size"] for e in entries)
    print(f"타이틀 {len(entries)}개, CIA 합계 {total / 1048576:.1f} MiB → {PLANB}")
    return check(package)


def check(package: Path) -> int:
    build, titles = pinned_titles(package)
    manifest_path = PLANB / "manifest.json"
    if not manifest_path.is_file():
        print(f"보관본이 없습니다: {PLANB} (collect를 먼저 하십시오)")
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    recorded = {(e["tid"], e["version"]): e for e in manifest["titles"]}
    bad = 0
    for title in titles:
        key = (title["tid"], title["version"])
        entry = recorded.get(key)
        if entry is None:
            print(f"[빠짐] {key[0]} v{key[1]}: 보관본에 없습니다")
            bad += 1
            continue
        for name, (size, sha) in expected(title).items():
            if not matches(MIRROR / key[0] / name, size, sha):
                print(f"[다름] {key[0]}/{name}")
                bad += 1
        cia = PLANB / entry["cia"]["path"]
        if not matches(cia, entry["cia"]["size"], entry["cia"]["sha256"]):
            print(f"[다름] {cia}")
            bad += 1
    extra = sorted(set(recorded) - {(t["tid"], t["version"]) for t in titles})
    for tid, version in extra:
        print(f"[참고] {tid} v{version}: 지금 패치 묶음({build})은 받지 않는 타이틀이다(보관본에는 남겨 둔다)")
    print(f"패치 묶음 {build}: 타이틀 {len(titles)}개 대조, 문제 {bad}개")
    return 1 if bad else 0


def serve(port: int) -> int:
    root = PLANB / "nus"
    if not root.is_dir():
        print(f"보관본이 없습니다: {root}")
        return 1
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"http://127.0.0.1:{port}/ccs/download 에서 {root}를 내놓는 중(Ctrl+C로 끝냄)")
        server.serve_forever()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["collect", "check", "serve"])
    parser.add_argument("--pkg", type=Path, help="본체 도구의 패치 묶음 폴더(index.txt가 있는 곳)")
    parser.add_argument("--port", type=int, default=8580)
    args = parser.parse_args()
    if args.action == "serve":
        return serve(args.port)
    package = args.pkg or newest_package()
    print(f"기준 패치 묶음: {package}")
    return collect(package) if args.action == "collect" else check(package)


if __name__ == "__main__":
    raise SystemExit(main())
