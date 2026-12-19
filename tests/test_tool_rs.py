"""본체 도구(apps/k3ee-rs, Rust)를 PC에서 확인한다.

- WSL Ubuntu의 cargo로 핵심 로직의 단위·통합 시험(cargo test)을 돌린다.
- 차이 팩(k3ee/pack.py)을 합성 CIA로 만들고 풀어 보며, 같은 팩을 Rust 쪽이 풀어 설치한 결과와 대조한다.
- 설치본 패치 묶음으로 모든 기능을 켰을 때 SD에 쓰는 파일이, 실기에서 써 온 C 관리 앱(apps/k3ee-manager)이 쓰는 것과
  바이트 단위로 같은지 본다(다른 프로젝트의 파일이 먼저 있던 경우 포함).

WSL·cargo·gcc나 풀어 둔 원본(workspace/)이 없으면 그 시험은 건너뛴다.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import struct
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from k3ee.build import BuildError, find_extracted, module_meta
from k3ee.ips import make_ips
from k3ee.pack import TARGET, apply_pack, build_pack, read_pack, write_source_folder
from k3ee.package import build_package, tool_forges
from k3ee.paths import DUMPS, EXTRACTED, WORKSPACE
from k3ee.ticketdb import read_tickets, signed, ticket_head, xs_modulus

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "apps" / "k3ee-rs"
C_APP = ROOT / "apps" / "k3ee-manager"
BASE, UPDATE, DLC = 0x0004001000027800, 0x0004000E00027800, 0x0004008C00027800


def wsl(path: Path | str) -> str:
    resolved = str(Path(path).resolve()).replace("\\", "/")
    return f"/mnt/{resolved[0].lower()}{resolved[2:]}"


def bash(script: str, timeout: int = 1800) -> subprocess.CompletedProcess:
    """스크립트를 파일로 써서 WSL의 bash로 돌린다(명령줄로 넘기면 따옴표·$가 wsl.exe를 지나며 망가진다)."""
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False, encoding="utf-8", newline="\n") as handle:
        handle.write(script + "\n")
    try:
        return subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", wsl(handle.name)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    finally:
        Path(handle.name).unlink(missing_ok=True)


CARGO = f"source ~/.cargo/env 2>/dev/null; command -v cargo >/dev/null || exit 97; cd '{wsl(APP)}'; export CARGO_TARGET_DIR=$HOME/k3ee-target; "


def cargo(command: str) -> subprocess.CompletedProcess:
    if shutil.which("wsl") is None:
        pytest.skip("WSL 없음")
    try:
        result = bash(CARGO + command + " 2>&1")
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("WSL 실행 실패")
    if result.returncode == 97:
        pytest.skip("WSL에 cargo 없음(scripts/setup_tools.py rust-3ds)")
    return result


@pytest.fixture(scope="session")
def rust_host() -> str:
    result = cargo("cargo build --release")
    assert result.returncode == 0, result.stdout[-4000:]
    return "$HOME/k3ee-target/release/k3ee"


def test_cargo_tests():
    result = cargo("cargo test --release")
    assert result.returncode == 0 and "test result: ok" in result.stdout, result.stdout[-6000:]
    assert " 0 failed" in result.stdout


def test_cdn_download_matches_the_pc_cia(rust_host, tool_package, tmp_path):
    """닌텐도 서버에서 받기(src/core/cdn.rs, 2026-12-06 소유자 결정: 배포판에 넣는다).

    받아 둔 NUS 원본을 서버 대신 써서 Rust가 묶은 CIA가 PC의 `k3ee/cia.py` build_cia(= 플랜 B 보관본의 CIA)와
    바이트까지 같고, 받은 것이 원본과 다르면 파일을 남기지 않는지 본다. 배포 빌드는 진짜 서버 주소를 쓰고,
    시험용 서버 주소(K3EE_TEST_NUS)는 넣지 않는다.
    """
    from k3ee.cia import build_cia

    build_script = (ROOT / "scripts" / "build_tool.py").read_text(encoding="utf-8")
    assert "K3EE_TEST_NUS" not in build_script and "K3EE_TEST_SEED" not in build_script and "--features" not in build_script
    source = (APP / "src" / "core" / "cdn.rs").read_text(encoding="utf-8")
    assert 'option_env!("K3EE_TEST_NUS").unwrap_or(NUS)' in source
    assert 'NUS: &str = "http://nus.cdn.c.shop.nintendowifi.net/ccs/download"' in source
    # 시드 암호화 앱의 시드(src/core/seed.rs): 배포 빌드는 닌텐도 시드 서버에 https로 묻는다
    seed = (APP / "src" / "core" / "seed.rs").read_text(encoding="utf-8")
    assert 'option_env!("K3EE_TEST_SEED").unwrap_or(SERVER)' in seed
    assert 'SERVER: &str = "https://kagiya-ctr.cdn.nintendo.net"' in seed
    # 본체는 http:C를 쓰지 않고 소켓으로 받는다: Nimbus의 http 모듈 패치가 PNID 상태에서 주소를 pretendo.cc로 바꾸기 때문(TOOL.md 2절)
    shim = (APP / "shim" / "shim.c").read_text(encoding="utf-8")
    assert "httpc" not in shim and "socInit" in shim
    assert "httpc" not in (APP / "src" / "n3ds" / "plat.rs").read_text(encoding="utf-8")

    host = rust_host
    titles = [line.split()[1:3] for line in (tool_package / "index.txt").read_text(encoding="utf-8").splitlines() if line.startswith("T ")]
    checked = []
    for tid, version in titles:
        folder = DUMPS / "nus" / f"{tid}_v{version}"
        if not (folder / "tmd").is_file():
            continue
        out = tmp_path / f"{tid}.cia"
        done = bash(f"{host} cdn-cia '{wsl(tool_package)}' {tid} '{wsl(folder)}' '{wsl(out)}'")
        assert done.returncode == 0 and f"cdn-cia {tid} " in done.stdout, done.stdout[-2000:] + done.stderr[-2000:]
        build_cia(folder, tmp_path / "pc.cia")
        assert hashlib.sha256(out.read_bytes()).digest() == hashlib.sha256((tmp_path / "pc.cia").read_bytes()).digest(), tid
        out.unlink()
        checked.append((folder, tid))
    if not checked:
        pytest.skip("받아 둔 NUS 원본 없음(scripts/fetch_nus.py)")

    folder, tid = min(checked, key=lambda item: sum(f.stat().st_size for f in item[0].iterdir()))
    broken = tmp_path / "broken"
    shutil.copytree(folder, broken)
    content = next(f for f in broken.iterdir() if f.name not in ("tmd", "cetk"))
    data = bytearray(content.read_bytes())
    data[len(data) // 2] ^= 1
    content.write_bytes(data)
    out = tmp_path / "broken.cia"
    done = bash(f"{host} cdn-cia '{wsl(tool_package)}' {tid} '{wsl(broken)}' '{wsl(out)}'")
    assert done.returncode != 0 and "닌텐도 원본과 다릅니다" in done.stdout + done.stderr
    assert not out.exists() and not out.with_name(out.name + ".part").exists()


def real_compressed_codes(out: Path) -> list[tuple[str, Path, int, str]]:
    """닌텐도가 압축한 실제 .code(ExeFS 그대로): 받아 둔 NUS 원본(본체 저장 메모리의 시스템 타이틀)과 뜬 CIA(SD의 앱·업데이트).
    (이름, 압축된 .code를 쓴 파일, pyctr가 푼 크기, 푼 것의 SHA-256). 본체 FS가 도구에 주는 것이 이 바이트다(TOOL.md 2절)."""
    from k3ee.paths import ensure_boot9

    if ensure_boot9() is None:
        return []
    from pyctr.type.cdn import CDNReader
    from pyctr.type.cia import CIAReader
    from pyctr.type.exefs import CODE_DECOMPRESSED_NAME

    containers = [(f"nus/{p.name}", CDNReader, p / "tmd") for p in sorted((DUMPS / "nus").glob("*_v*")) if (p / "tmd").is_file()]
    containers += [(p.relative_to(DUMPS).as_posix(), CIAReader, p) for p in sorted(DUMPS.rglob("*.cia")) if "private" not in p.parts]
    samples = []
    for name, reader, path in containers:
        try:
            with reader(path) as title:
                exefs = title.contents[0].exefs
                if exefs is None or ".code" not in exefs.entries:
                    continue
                with exefs.open(".code") as handle:
                    raw = handle.read()
                if not exefs.decompress_code():
                    continue                                  # 압축하지 않은 코드(풀 것이 없다)
                with exefs.open(CODE_DECOMPRESSED_NAME) as handle:
                    plain = handle.read()
        except Exception:                                     # 암호화된 덤프 등 이 PC에서 열 수 없는 것
            continue
        file = out / f"{len(samples)}.code"
        file.write_bytes(raw)
        samples.append((name, file, len(plain), hashlib.sha256(plain).hexdigest()))
    return samples


def test_rust_decompresses_real_nintendo_code_like_pyctr(rust_host, tool_package, tmp_path):
    """본체 도구가 설치된 코드를 순정 값(패키지 `d`·`b` 줄)과 견줄 때 쓰는 코드 압축 풀기(src/core/blz.rs)를 실제 닌텐도 압축본 전부로 본다.
    풀기가 틀리면 순정 앱을 ｢고친 판｣으로 보아 켜기를 막는다(T68): 하나라도 다르면 안 된다. 압축본은 본체 FS가 주는 바이트와 같다."""
    samples = real_compressed_codes(tmp_path)
    if not samples:
        pytest.skip("받아 둔 NUS 원본·CIA나 boot9.bin 없음")
    script = "\n".join(f"echo '== {i}'; {rust_host} blz '{wsl(file)}' {size} 2>&1" for i, (_, file, size, _) in enumerate(samples))
    done = bash(script)
    outputs = re.split(r"^== (\d+)\n", done.stdout, flags=re.M)[1:]
    got = {int(outputs[k]): outputs[k + 1].strip() for k in range(0, len(outputs), 2)}
    wrong = [(name, got.get(i)) for i, (name, _, size, sha) in enumerate(samples) if got.get(i) != f"blz {size} {sha}"]
    assert not wrong, wrong[:5]
    assert len(samples) >= 20, len(samples)                   # 시스템 타이틀과 SD 앱이 두루 들어야 뜻이 있다

    # 패키지의 순정 코드 값(`d` 줄)은 풀어 둔 원본에서 왔다: 받아 둔 원본이 있는 대상은 위와 같은 값이어야 한다
    pins = {}
    module = None
    for line in (tool_package / "index.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("M "):
            module = line.split()[3]                          # 대상 타이틀 ID
        elif line.startswith("d ") and module:
            _, version, size, sha = line.split()
            pins[(module.lower(), int(version))] = (int(size), sha)
    assert pins, "본체 도구 패키지에 d 줄이 없다"
    seen = {}
    for name, _, size, sha in samples:
        match = re.search(r"([0-9A-Fa-f]{16})_v(\d+)$", name)
        if match:
            seen[(match.group(1).lower(), int(match.group(2)))] = (size, sha)
    shared = [key for key in pins if key in seen]
    assert shared, "받아 둔 원본과 겹치는 대상이 없다"
    assert all(pins[key] == seen[key] for key in shared), [key for key in shared if pins[key] != seen[key]]


NUS_HOST = "nus.cdn.c.shop.nintendowifi.net"


def serve_nus(world: World, package: Path, tids: list[str]) -> None:
    """흉내 본체의 http/ 폴더에 받아 둔 NUS 원본을 서버 주소 그대로 놓는다(시험은 닌텐도 서버에 붙지 않는다)."""
    versions = {line.split()[1]: line.split()[2] for line in (package / "index.txt").read_text(encoding="utf-8").splitlines() if line.startswith("T ")}
    for tid in tids:
        source = DUMPS / "nus" / f"{tid}_v{versions[tid]}"
        if not (source / "tmd").is_file():
            pytest.skip(f"받아 둔 NUS 원본 없음: {source}")
        target = world.console / "http" / NUS_HOST / "ccs" / "download" / tid
        target.mkdir(parents=True, exist_ok=True)
        for file in source.iterdir():
            shutil.copyfile(file, target / (f"tmd.{versions[tid]}" if file.name == "tmd" else file.name))


def test_prepare_downloads_real_nus_files_then_installs(rust_host, tool_package, tmp_path):
    """｢준비하기｣가 SD에 없는 시스템 타이틀을 서버에서 받아(여기서는 흉내 서버에 둔 실제 NUS 원본) 확인한 뒤 설치한다.
    받기를 모두 마치고 통신을 닫은 뒤에야 설치를 시작하고, 받은 CIA는 설치 뒤 지운다. 서버가 실패하면 본체는 그대로다."""
    names = ["000400100002C000", "0004001B00018002", "0004001B00018202"]
    world = World(rust_host, tmp_path / "world", tool_package)
    titles, _features = index_titles(tool_package)
    for tid, version, media in titles:
        if tid not in names:
            world.set_title(tid, version, media)
    serve_nus(world, tool_package, names)
    log = world.console / "http-log.txt"

    # 서버 오류: 한 번 묻고 멈춘다. 아무것도 설치하지 않고, 받던 것도 남기지 않는다
    log.write_text("")
    (world.console / "http-status").write_text("503")
    failed = world.run("prepare", "nnid", check=False)
    assert failed.returncode != 0 and "HTTP 503" in failed.stderr
    assert sum(line.startswith("fetch ") for line in failed.stdout.splitlines()) == 3
    words = log.read_text().split()
    assert len(words) == 3 and words[0] == "GET" and "/tmd." in words[1] and words[2] == "CLOSE", words
    assert all(world.version(int(tid, 16), "N") is None for tid in names)
    assert not (world.sd / "k3ee" / "downloads").exists()
    (world.console / "http-status").unlink()

    log.write_text("")
    done = world.run("prepare", "nnid")
    lines = log.read_text().splitlines()
    gets, close = [line for line in lines if line.startswith("GET ")], lines.index("CLOSE")
    assert len(gets) == 9 and all(lines.index(get) < close for get in gets)       # 파일마다 한 번씩, 모두 받은 뒤 닫는다
    assert sorted(lines[close + 1:]) == sorted(f"INSTALL {tid}" for tid in names)
    installed = [line for line in done.stdout.splitlines() if line.startswith("log 설치: ")]
    assert len(installed) == 3 and all("닌텐도 원본과 같음" in line for line in installed)
    assert all(world.version(int(tid, 16), "N") is not None for tid in names)
    assert not (world.sd / "k3ee" / "downloads").exists()                          # 설치한 뒤 지웠다
    assert "feature nnid off" in world.run("status").stdout


def test_batch_of_recommended_features_downloads_first_then_goes_feature_by_feature(rust_host, tool_package, tmp_path):
    """한꺼번에 켜기(2026-12-06 소유자 요청: 골라서·권장 기능을 한 번에, 구형에서도 부담 없이). 실제 패치 묶음과 실제 NUS 원본으로
    ｢권장 기능 모두 표시｣를 켜면: 받기를 모두 마치고 통신을 닫은 뒤에야 설치하고, 설치·켜기는 기능 하나씩 차례로 한다
    (기능마다 그 소프트를 설치하고 켠 뒤 다음 기능). 받은 CIA는 남기지 않는다."""
    index = (tool_package / "index.txt").read_text(encoding="utf-8").splitlines()
    served = [line.split()[1] for line in index if line.startswith("T ")]
    world = World(rust_host, tmp_path / "world", tool_package)
    titles, _features = index_titles(tool_package)
    for tid, version, media in titles:
        if tid not in served:
            world.set_title(tid, version, media)
    serve_nus(world, tool_package, served)
    log = world.console / "http-log.txt"
    log.write_text("")

    done = world.run("batch", "recommended")
    out = done.stdout.splitlines()
    marked = [line.split()[2] for line in out if line.startswith("batch feature ")]
    assert marked == ["nnid", "miiverse", "theme", "mcopy", "raku-raku"], out
    assert not any(line.startswith("batch skip ") for line in out), out
    fetched = [line.split()[2] for line in out if line.startswith("batch fetch ")]
    assert len(fetched) == 8 and set(fetched) < set(served)                         # 닌텐도 존은 권장이 아니다

    lines = log.read_text().splitlines()
    close = lines.index("CLOSE")
    assert all(line.startswith("GET ") for line in lines[:close]) and len(lines[:close]) >= 3 * len(fetched)
    installs = [line.split()[1] for line in lines[close + 1:]]
    assert sorted(installs) == sorted(fetched) and "CLOSE" not in lines[close + 1:]
    # 기능 차례: 기능마다 ｢(n/5) 이름｣ 다음에 그 기능의 설치·켜기가 오고, 다음 기능으로 넘어간다
    steps = [i for i, line in enumerate(out) if re.match(r"log \(\d/5\) ", line)]
    assert len(steps) == 5
    installed_at = [i for i, line in enumerate(out) if line.startswith("log 설치: ")]
    assert len(installed_at) == 8 and all("닌텐도 원본과 같음" in out[i] for i in installed_at)
    per_step = [sum(steps[k] < i < (steps[k + 1] if k + 1 < 5 else len(out)) for i in installed_at) for k in range(5)]
    assert per_step == [3, 4, 0, 1, 0], per_step                                   # NNID 설정 3, 미버스 4, 테마 0, microSD 관리 1, 라쿠라쿠 0
    assert not (world.sd / "k3ee" / "downloads").exists()
    status = world.run("status").stdout
    assert all(f"feature {feature} on" in status for feature in marked), status


# ── 합성 CIA ─────────────────────────────────────────────────────────────
def ncch(level3: bytes, code: bytes = b"") -> bytes:
    """평문 NCCH 흉내: 머리 0x200 + ExeFS 자리 + RomFS(IVFC 머리 0x1000 + 레벨 3)."""
    exefs = code + bytes(-len(code) % 0x200)
    ivfc = bytearray(0x1000)
    ivfc[:4] = b"IVFC"
    struct.pack_into("<II", ivfc, 4, 0x10000, 0x20)
    struct.pack_into("<Q", ivfc, 0x44, len(level3))
    struct.pack_into("<I", ivfc, 0x4C, 12)
    body = bytes(ivfc) + level3
    body += bytes(-len(body) % 0x200)
    head = bytearray(0x200)
    head[0x100:0x104] = b"NCCH"
    head[0x18F] = 4
    struct.pack_into("<II", head, 0x1B0, (0x200 + len(exefs)) // 0x200, len(body) // 0x200)
    return bytes(head) + exefs + body


def loose_ticket(tid: int, ticket_id: int = 0, fill: int = 0x71, console: int = 0) -> bytes:
    """서명 없는 티켓(직접 만든 CIA에 든 모양): 서명 종류·티켓 ID·본체 ID·타이틀 ID만 제자리에 있다."""
    ticket = bytearray([fill]) * 0x350
    ticket[:4] = b"\0\1\0\4"
    struct.pack_into(">QIQ", ticket, 0x1D0, ticket_id, console, tid)
    return bytes(ticket)


def plain_cia(tid: int, version: int, contents: dict[int, bytes]) -> bytes:
    align = lambda n: (n + 63) & ~63  # noqa: E731
    tmd = bytearray(0xB04 + 0x30 * len(contents))
    tmd[:4] = b"\0\1\0\4"
    struct.pack_into(">Q", tmd, 0x18C, tid)
    struct.pack_into(">HH", tmd, 0x1DC, version, len(contents))
    bitmap = bytearray(0x2000)
    for i, (index, data) in enumerate(contents.items()):
        struct.pack_into(">IHHQ", tmd, 0xB04 + 0x30 * i, index, index, 0, len(data))
        tmd[0xB04 + 0x30 * i + 0x10:0xB04 + 0x30 * (i + 1)] = hashlib.sha256(data).digest()
        bitmap[index // 8] |= 0x80 >> (index % 8)
    cert, ticket = bytes([0xCE]) * 0xA00, loose_ticket(tid)
    out = bytearray(struct.pack("<IHHIIIIQ", 0x2020, 0, 0, len(cert), len(ticket), len(tmd), 0, sum(map(len, contents.values()))) + bitmap)
    for part in (cert, ticket, bytes(tmd)):
        out += bytes(align(len(out)) - len(out)) + part
    out += bytes(align(len(out)) - len(out))
    for data in contents.values():
        out += data
    return bytes(out)


def level3_of(content: bytes) -> bytes:
    romfs = struct.unpack_from("<I", content, 0x1B0)[0] * 0x200
    size, = struct.unpack_from("<Q", content, romfs + 0x44)
    return content[romfs + 0x1000:romfs + 0x1000 + size]


@pytest.fixture
def sample(tmp_path):
    """정발 CIA(콘텐츠 0·3)와 그것을 고친 목표 CIA(콘텐츠 0·1). 번호가 이어지지 않는 추가 콘텐츠를 흉내 낸다."""
    rng = random.Random(7)
    a, b = rng.randbytes(300_000), rng.randbytes(90_000)
    # RomFS의 파일 자료처럼 16바이트 경계에 맞춘다(팩은 그 경계에서만 같은 자리를 찾는다)
    new_a = a[:120_000] + rng.randbytes(4_992) + bytes(4_000) + a[150_000:290_000] + b"new tail " * 300
    new_b = rng.randbytes(704) + b[10_000:80_000] + bytes(64)
    files = {"official": tmp_path / "official.cia", "target": tmp_path / "target.cia", "pack": tmp_path / "demo.k3k"}
    files["official"].write_bytes(plain_cia(DLC, 3, {0: ncch(a), 3: ncch(b)}))
    files["target"].write_bytes(plain_cia(DLC, 3, {0: ncch(new_a, rng.randbytes(3000)), 1: ncch(new_b)}))
    files["new"] = {0: new_a, 1: new_b}
    files["old"] = {0: a, 3: b}
    return files


def test_pack_rebuilds_the_target_from_installed_contents(sample):
    report = build_pack(sample["target"], [sample["official"]], sample["pack"], official=3)
    target = sample["target"].read_bytes()
    assert report["output_sha256"] == hashlib.sha256(target).hexdigest()
    assert apply_pack(sample["pack"], [sample["official"]]) == report["output_sha256"]
    assert report["copied"] >= 330_000 and report["zeros"] >= 4_000 and report["pack_bytes"] < len(target) // 3
    info = read_pack(sample["pack"].read_bytes())
    assert (info.tid, info.version, info.media, info.official, info.output_size) == (DLC, 3, "S", 3, len(target))
    assert sorted(s[2] for s in info.sources) == [0, 3] and all(s[:2] == (DLC, 3) for s in info.sources)
    # 버전이 정발과 같아도 설치된 것이 목표인지 가릴 표본이 있고, 그 자리는 정발과 다르다
    probes = [p for p in info.probes if p[0] == TARGET]
    assert probes and {p[1] for p in probes} <= {0, 1}
    for _source, index, length, offset, sha in probes:
        assert hashlib.sha256(sample["new"][index][offset:offset + length]).digest() == sha
        if index in sample["old"]:
            assert hashlib.sha256(sample["old"][index][offset:offset + length]).digest() != sha


def test_pack_borrows_from_another_title_given_as_a_source_folder(sample, tmp_path):
    """다른 타이틀(해외판)을 원본으로 더하면 그 자료는 팩에 싣지 않는다. CIA 파일이 없는 원본은 RomFS 이미지 폴더로 준다."""
    rng = random.Random(11)
    foreign = rng.randbytes(200_000)
    image = bytearray(0x1000)
    image[:4] = b"IVFC"
    struct.pack_into("<II", image, 4, 0x10000, 0x20)
    struct.pack_into("<Q", image, 0x44, len(foreign))
    struct.pack_into("<I", image, 0x4C, 12)
    (tmp_path / "0.romfs").write_bytes(bytes(image) + foreign)
    other = 0x0004008C00020800
    write_source_folder(tmp_path / "foreign", other, 32, {0: tmp_path / "0.romfs"})
    target = tmp_path / "target2.cia"
    new = sample["old"][0][:100_000] + foreign[16_000:176_000] + b"korean " * 500
    target.write_bytes(plain_cia(DLC, 3, {0: ncch(new)}))
    alone = build_pack(target, [sample["official"]], tmp_path / "alone.k3k")
    both = build_pack(target, [tmp_path / "foreign", sample["official"]], tmp_path / "both.k3k")
    assert alone["new"] > 160_000 and both["new"] < alone["new"] - 150_000      # 빌려 온 16만 바이트는 팩에 없다
    assert {(s["title"], s["version"]) for s in both["sources"]} == {(f"{other:016X}", 32), (f"{DLC:016X}", 3)}
    assert apply_pack(tmp_path / "both.k3k", [tmp_path / "foreign", sample["official"]]) == both["output_sha256"]
    with pytest.raises(BuildError, match="원본이 없습니다"):
        apply_pack(tmp_path / "both.k3k", [sample["official"]])


@pytest.mark.parametrize("source", [0x0004001000027800, 0x000400300000BC02])
def test_pack_never_reads_romfs_the_console_refuses(sample, tmp_path, source):
    """본체 저장 메모리의 시스템 앱·애플릿 RomFS는 실기 FS가 열어 주지 않는다(D9004676, T68 실기 보고서). Azahar는 열어 주므로 빌드에서 막는다."""
    image = bytearray(0x1000)
    image[:4] = b"IVFC"
    struct.pack_into("<II", image, 4, 0x10000, 0x20)
    struct.pack_into("<Q", image, 0x44, 4096)
    struct.pack_into("<I", image, 0x4C, 12)
    (tmp_path / "0.romfs").write_bytes(bytes(image) + bytes(range(256)) * 16)
    write_source_folder(tmp_path / "nand", source, 0, {0: tmp_path / "0.romfs"})
    with pytest.raises(BuildError, match="D9004676"):
        build_pack(sample["target"], [tmp_path / "nand", sample["official"]], tmp_path / "nand.k3k")
    assert not (tmp_path / "nand.k3k").exists()


def test_pack_damage_and_wrong_source_are_refused(sample, tmp_path):
    build_pack(sample["target"], [sample["official"]], sample["pack"])
    good = sample["pack"].read_bytes()
    assert read_pack(good).official is None
    table = bytearray(good)
    table[0x80 + 9] ^= 1
    with pytest.raises(BuildError):
        read_pack(bytes(table))
    damaged = bytearray(good)
    damaged[-3] ^= 1
    sample["pack"].write_bytes(damaged)
    with pytest.raises((BuildError, Exception)):
        apply_pack(sample["pack"], [sample["official"]])
    sample["pack"].write_bytes(good)
    other = tmp_path / "other.cia"
    changed = bytearray(sample["old"][0])
    changed[200_000] ^= 0x40
    other.write_bytes(plain_cia(DLC, 3, {0: ncch(bytes(changed)), 3: ncch(sample["old"][3])}))
    with pytest.raises(BuildError):
        apply_pack(sample["pack"], [other])
    with pytest.raises(BuildError):                       # 이미 있는 팩은 덮어쓰지 않는다
        build_pack(sample["target"], [sample["official"]], sample["pack"])


class World:
    """임시 폴더로 흉내 낸 본체(Rust 쪽 시험용 플랫폼의 폴더 약속: titles/<N|S>/<TID>/version, romfs/<번호>.bin)."""

    def __init__(self, host: str, root: Path, package: Path):
        self.host, self.root, self.package = host, root, package
        self.sd, self.console = root / "sd", root / "console"
        self.sd.mkdir(parents=True)
        self.console.mkdir()

    def set_title(self, tid: int | str, version: int, media: str = "N") -> None:
        tid = tid if isinstance(tid, str) else f"{tid:016X}"
        folder = self.console / "titles" / media / tid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "version").write_text(str(version))

    def version(self, tid: int, media: str = "S") -> int | None:
        path = self.console / "titles" / media / f"{tid:016X}" / "version"
        return int(path.read_text()) if path.exists() else None

    def romfs(self, tid: int, index: int) -> bytes:
        return (self.console / "titles" / "S" / f"{tid:016X}" / "romfs" / f"{index}.bin").read_bytes()

    def run(self, *args: str, options: tuple[str, ...] = ("--stamp", "test"), check: bool = True) -> subprocess.CompletedProcess:
        command = " ".join([self.host, f"'{wsl(self.sd)}'", f"'{wsl(self.package)}'", f"'{wsl(self.console)}'", *options, *args])
        done = bash(command)
        if check:
            assert done.returncode == 0, f"{args}: {done.stdout[-3000:]}\n{done.stderr[-3000:]}"
        return done

    def tree(self) -> dict[str, str]:
        return {p.relative_to(self.sd).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.sd.rglob("*")) if p.is_file() and "luma" in p.relative_to(self.sd).parts}


def forge_line(done: subprocess.CompletedProcess, name: str) -> str:
    return next(line.split(" ")[2] for line in done.stdout.splitlines() if line.startswith(f"forge {name} "))


def test_rust_installs_what_python_packed(rust_host, sample, tmp_path):
    """PC가 만든 팩으로 Rust 쪽이 목표를 다시 만들어 설치한다: 사용자의 CIA는 이름과 상관없이 내용으로 찾는다."""
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "index.txt").write_text(
        "k3ee-pkg 1\nbuild test\n! 1 1 1 1\n"
        f"C - demo 시험 추가 콘텐츠\ns 설명\nB {BASE:016X} N\nw {DLC:016X} S 3 0 추가 콘텐츠\nu 3\n", encoding="utf-8", newline="\n")
    build_pack(sample["target"], [sample["official"]], sample["pack"], official=3)
    world = World(rust_host, tmp_path / "world", package)
    world.set_title(BASE, 1024)
    (world.sd / "k3ee" / "packs").mkdir(parents=True)
    shutil.copyfile(sample["pack"], world.sd / "k3ee" / "packs" / "anything.k3k")
    assert forge_line(world.run("status"), "demo") == "ready"
    problem = world.run("forge-plan", "demo").stdout
    assert "problem " in problem and "cias 폴더" in problem                  # 정발 원본도 그 CIA도 없다
    (world.sd / "cias").mkdir()
    shutil.copyfile(sample["official"], world.sd / "cias" / "내가 가진 것 (1).cia")

    done = world.run("forge-install", "demo")
    assert forge_line(done, "demo") == "done", done.stdout
    assert world.version(DLC) == 3
    assert world.romfs(DLC, 0) == sample["new"][0] and world.romfs(DLC, 1) == sample["new"][1]
    assert not (world.sd / "k3ee" / "work").exists()                          # 만든 임시 CIA는 남기지 않는다

    # 원본은 SD에서만 읽었으므로 되돌리면 타이틀도 없어야 한다.
    assert forge_line(world.run("forge-rollback", "demo"), "demo") == "ready"
    assert world.version(DLC) is None

    # 손상된 팩은 목록에서 빠진다(준비 필요)
    data = bytearray(sample["pack"].read_bytes())
    data[0x80 + 5] ^= 0xFF
    (world.sd / "k3ee" / "packs" / "anything.k3k").write_bytes(data)
    assert forge_line(world.run("status"), "demo") == "nopack"


def test_real_swapdoodle_pack_matches_the_verified_cia(tmp_path):
    """실기 준비 때 만든 일러스트 교환 일기 일본판 추가 콘텐츠(콘텐츠 42개, 번호가 이어지지 않음)를 팩으로 다시 만든다."""
    folder = WORKSPACE / "private" / "kor-plaza-prep-20261203" / "swapdoodle-jpn-dlc"
    target, official = folder / "0004008C001A2C00-v48.cia", folder / "input1.cia"
    if not target.is_file() or not official.is_file():
        pytest.skip("준비해 둔 CIA 없음(workspace/private)")
    report = build_pack(target, [official], tmp_path / "swap.k3k", official=48)
    assert report["output_sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert apply_pack(tmp_path / "swap.k3k", [official]) == report["output_sha256"]
    assert report["pack_bytes"] < target.stat().st_size // 2 and report["operations"] < 4096


# ── C 관리 앱과의 대조 ───────────────────────────────────────────────────
# release_package·tool_package는 tests/conftest.py에 있다(병렬 작업자가 함께 한 번만 만든다)
@pytest.fixture(scope="session")
def c_host(once) -> str:
    if shutil.which("wsl") is None:
        pytest.skip("WSL 없음")

    def make(folder: Path) -> None:
        result = bash(f"cd '{wsl(C_APP)}' && gcc -std=gnu11 -O1 -DK3EE_RELEASE -Wno-format-truncation "
                      f"host/host_main.c source/core/*.c -lz -o '{wsl(folder)}/host'")
        if result.returncode != 0:
            if "not found" in result.stderr[:300]:
                pytest.skip("WSL에 gcc 없음")
            pytest.fail(f"C 관리 앱의 시험용 빌드 실패:\n{result.stderr[-3000:]}")

    folder, _ = once("c-host", make)
    return f"'{wsl(folder)}/host'"


def index_titles(package: Path) -> tuple[list[tuple[str, int, str]], list[str]]:
    """색인에서 (설치돼 있어야 하는 타이틀, 기능 ID)."""
    titles, features = [], []
    for line in (package / "index.txt").read_text(encoding="utf-8").splitlines():
        kind, _, rest = line.partition(" ")
        f = rest.split(" ")
        if kind == "T":
            titles.append((f[0], int(f[1]), f[2]))
        elif kind == "M":
            titles.append((f[2], int(f[3]), f[4]))
        elif kind == "U":
            titles.append((f[0], int(f[2]) if len(f) > 2 else 1, f[1]))
        elif kind == "E":
            features.append(f[0])
    return titles, features


def foreign_ips(seed: int) -> bytes:
    """다른 프로젝트의 패치 흉내: 우리 조각이 건드리지 않을 높은 주소의 바이트 몇 개."""
    rng = random.Random(seed)
    old = bytes(0x700000)
    new = bytearray(old)
    for at in (0x6F0000, 0x6F4000, 0x6FF000):
        new[at:at + 6] = rng.randbytes(6)
    return make_ips(old, bytes(new))


def test_miiverse_gallery_repair(rust_host, tool_package, tmp_path):
    """켜짐·모호한 설정은 보호하고, 끄다 남은 주소와 보관본만 복원한다."""
    meta = module_meta(ROOT / "modules/olv")
    tid = meta["title_id"]
    code = (find_extracted(tid, meta["version"]) / "exefs/code.bin").read_bytes()
    stock = b"https://discovery.olv.nintendo.net/v1/endpoint\0"
    assert code.count(stock) == 1
    offset = code.index(stock)
    assert offset == 0x5748C
    gallery = b"https://olv.badgecade.com/v1/endpoint".ljust(len(stock), b"\0")
    normal = b"https://discovery.olv.pretendo.cc/v1/endpoint".ljust(len(stock), b"\0")

    def patch(url, *, restored=False):
        # 다른 패치의 레코드를 앞뒤에 둔다. 실제 외부 패치를 가져오지 않는다.
        first = b"\x00\x01\x00\x00\x01A"
        last = b"\x00\x02\x00\x00\x01B"
        record = offset.to_bytes(3, "big") + len(url).to_bytes(2, "big") + url
        return b"PATCH" + first + (last + record if restored else record + last) + b"EOF"

    w = World(rust_host, tmp_path, tool_package)
    for entry in index_titles(tool_package)[0]:
        w.set_title(*entry)
    path = w.sd / "luma/titles" / tid / "code.ips"
    base = path.with_suffix(".ips.before-k3ee")
    path.parent.mkdir(parents=True)
    path.write_bytes(patch(gallery))
    w.run("enable", "miiverse")
    merged = path.read_bytes()
    assert merged.endswith(patch(gallery)[5:])
    folder = w.sd / "3ds/BadgeCade"
    folder.mkdir(parents=True)
    (folder / "proxyless-off").touch()
    state = folder / "state.json"
    state.write_text(json.dumps(dict(proxyless_optin=False, setup_done=True, fixes={})))
    setup = folder / "setup-saved.json"
    target = "/" + path.relative_to(w.sd).as_posix()
    ops = [dict(type=op, path=target, records=[dict(addr=offset, data=data.hex())])
           for op, data in [("ips_remove", gallery), ("ips_add", normal)]]

    def save():
        setup.write_text(json.dumps(dict(fixes=[dict(id="proxyless-miiverse", remove=ops)])))

    save()
    unchanged = w.tree()
    active = folder / "proxyless"
    active.touch()
    w.run("repair")
    assert w.tree() == unchanged
    active.unlink()
    ops[1]["records"][0]["addr"] = offset - 1
    save()
    w.run("repair")
    assert w.tree() == unchanged
    ops[1]["records"][0]["addr"] = offset
    save()
    w.run("repair", options=("--stamp", "fix"))
    assert (w.sd / "k3ee/backup/fix" / path.relative_to(w.sd)).read_bytes() == merged
    # 철회 자료는 주소 끝에 추가되므로 앞뒤의 외부 레코드는 원래 순서로 남는다.
    expected = patch(normal, restored=True)
    assert base.read_bytes() == expected
    assert path.read_bytes() == merged.removesuffix(patch(gallery)[5:]) + expected[5:]
    fixed = w.tree()
    base.write_bytes(patch(gallery))
    w.run("repair", options=("--stamp", "base"))
    after = w.tree()
    # World.tree에는 백업의 luma 폴더도 들어간다. 새 백업 세 파일만 더 생겨야 한다.
    backup = w.sd / "k3ee/backup/base"
    assert after.keys() - fixed.keys() == {
        (backup / p.relative_to(w.sd)).relative_to(w.sd).as_posix()
        for p in (path, base, path.parent / ".k3ee-manifest.json")
    }
    assert (backup / base.relative_to(w.sd)).read_bytes() == patch(gallery)
    assert all(after[name] == digest for name, digest in fixed.items())
    w.run("repair", options=("--stamp", "again"))
    assert w.tree() == after
    w.run("disable", "miiverse")
    assert path.read_bytes() == expected


def test_same_files_as_the_c_manager(rust_host, c_host, release_package, tmp_path):
    """설치본 패치 묶음의 기능을 모두 켜고·하나 끄고·모두 껐을 때, SD의 luma 폴더가 C 관리 앱이 만든 것과 파일 하나까지 같다."""
    titles, features = index_titles(release_package)
    rust = World(rust_host, tmp_path / "rust", release_package)
    c_root = tmp_path / "c"
    c_sd, c_db = c_root / "sd", c_root / "titledb"
    for media in "NS":
        (c_db / media).mkdir(parents=True)
    for tid, version, media in titles:
        rust.set_title(tid, version, media)
        (c_db / media / f"{tid}.ver").write_text(str(version))

    def c_run(*args: str) -> subprocess.CompletedProcess:
        return bash(" ".join([c_host, f"'{wsl(c_sd)}'", f"'{wsl(release_package)}'", f"'{wsl(c_db)}'", "--new3ds", "1", *args]))

    def c_tree() -> dict[str, str]:
        return {p.relative_to(c_sd).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(c_sd.rglob("*")) if p.is_file() and "luma" in p.relative_to(c_sd).parts}

    # 다른 프로젝트가 먼저 놓아 둔 것: HOME 메뉴의 code.ips와 RomFS 파일 하나, 시스템 모듈의 IPS 하나
    home = next(tid for tid, _version, _media in titles if tid == "000400300000A902")
    for sd in (rust.sd, c_sd):
        (sd / "luma" / "titles" / home / "romfs" / "theirs").mkdir(parents=True)
        (sd / "luma" / "titles" / home / "code.ips").write_bytes(foreign_ips(1))
        (sd / "luma" / "titles" / home / "romfs" / "theirs" / "file.bin").write_bytes(b"other project")
        (sd / "luma" / "sysmodules").mkdir(parents=True)
        (sd / "luma" / "sysmodules" / "0004013000003202.ips").write_bytes(foreign_ips(2))
    before = rust.tree()
    assert before == c_tree() and len(before) == 3

    def both(*args: str) -> tuple[subprocess.CompletedProcess, subprocess.CompletedProcess]:
        """두 호스트를 동시에 돌린다(서로 다른 SD라 섞이지 않는다. WSL에서 /mnt/c에 쓰는 것이 느려 한 번에 수 초씩 걸린다)."""
        with ThreadPoolExecutor(2) as pool:
            theirs = pool.submit(c_run, *args)
            return rust.run(*args, check=False), theirs.result()

    for feature in features:
        ours, theirs = both("enable", feature)
        assert (ours.returncode == 0) == (theirs.returncode == 0), f"{feature}: {ours.stdout[-800:]} / {theirs.stdout[-800:]}"
    enabled = rust.tree()
    assert len(enabled) > 300
    assert enabled == c_tree()

    # 시작 때 읽기를 폴더 목록으로 하는 것(읽기 캐시)이 파일마다 묻는 것과 같은 판정을 낸다
    def judged(*args: str) -> tuple[list[str], str]:
        text = rust.run(*args).stdout
        return [line for line in text.splitlines() if not line.startswith(("log ", "step "))], text
    for verb in ("status", "rows"):
        (cached, cached_text), (plain, plain_text) = judged(verb), judged("--no-read-cache", verb)
        assert cached == plain, verb
        assert "폴더 0개를 읽음" in plain_text and re.search(r"폴더 [1-9][0-9]*개를 읽음", cached_text), verb

    for verb in (("disable", "theme"), ("repair",), ("disable", "nnid"), ("remove-all",)):
        ours, theirs = both(*verb)
        assert (ours.returncode == 0) == (theirs.returncode == 0), verb
        assert rust.tree() == c_tree(), verb
    assert rust.tree() == before                          # 다른 프로젝트의 파일은 처음 그대로 돌아온다


def files_of(package: Path) -> dict[str, str]:
    return {p.relative_to(package).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(package.rglob("*")) if p.is_file() and p.name != "index.txt"}


@pytest.mark.parametrize(("module", "feature"), [
    ("badge-arcade-installed", "badge-usa-patch"),
    ("badge-arcade-jpn", "badge-jpn-text"),
])
def test_badge_patch_reconstructs_only_from_verified_installed_data(rust_host, tool_package, tmp_path, module, feature):
    meta = module_meta(ROOT / "modules" / module)
    rel, = meta["romfs_delta"]
    delta = read_pack((tool_package / "deltas" / module / f"romfs/{rel}.k3k").read_bytes())
    stock = (find_extracted(meta["title_id"], meta["version"]) / "romfs" / rel).read_bytes()
    world = World(rust_host, tmp_path / "world", tool_package)
    for name in ("home-menu", "mset", "activity-log", module):
        item = module_meta(ROOT / "modules" / name)
        world.set_title(item["title_id"], item["version"], "S" if name == module else "N")
    world.set_title(meta["luma_title_id"], 0, "S")
    world.run("enable", "title-media")
    before = world.tree()
    assert world.run("enable", feature, check=False).returncode != 0
    assert world.tree() == before

    source = world.console / "titles" / "S" / meta["title_id"] / "files" / rel
    source.parent.mkdir(parents=True)
    _, _, _, offset = next(op for op in delta.ops if op[0] == 0)
    source.write_bytes(stock[:offset] + bytes([stock[offset] ^ 1]) + stock[offset + 1:])
    assert world.run("enable", feature, check=False).returncode != 0
    assert world.tree() == before

    source.write_bytes(stock)
    world.run("enable", feature)
    dst = world.sd / "luma" / "titles" / meta["luma_title_id"] / "romfs" / rel
    assert hashlib.sha256(dst.read_bytes()).digest() == delta.output_sha
    assert not (world.sd / "k3ee" / "work" / "resources").exists()
    world.run("disable", feature)
    assert not dst.exists() and source.read_bytes() == stock

    cached = world.sd / "k3ee" / "cache" / module / delta.output_sha.hex()
    assert hashlib.sha256(cached.read_bytes()).digest() == delta.output_sha
    cached.unlink()

    # 설치본을 열 수 없는 구형 실기 상황. 실제 경로와 같은 단일 파일 RomFS를 만든다.
    source.unlink()
    names = [part.encode("utf-16le") for part in rel.split("/")]
    dirs = bytearray()
    parent = 0
    for i, name in enumerate([b""] + names[:-1]):
        here = len(dirs)
        last = i == len(names) - 1
        nxt = here + 24 + len(name) + (-len(name) % 4)
        dirs += struct.pack("<6I", parent, 0xffffffff, 0xffffffff if last else nxt,
                            0 if last else 0xffffffff, 0xffffffff, len(name)) + name + bytes(-len(name) % 4)
        parent = here
    files = struct.pack("<IIQQII", parent, 0xffffffff, 0, len(stock), 0xffffffff, len(names[-1])) + names[-1]
    head = struct.pack("<10I", 40, 0, 0, 40, len(dirs), 0, 0, 40 + len(dirs), len(files), 40 + len(dirs) + len(files))
    archive = plain_cia(int(meta["title_id"], 16), meta["version"], {0: ncch(head + dirs + files + stock)})
    path = world.sd / "cias" / "k3ee-resources" / "아무 이름.CiA"
    path.parent.mkdir(parents=True)
    path.write_bytes(archive[:-1] + bytes([archive[-1] ^ 1]))
    before = world.tree()
    assert world.run("enable", feature, check=False).returncode != 0
    assert world.tree() == before
    path.write_bytes(archive)
    world.run("enable", feature)
    assert hashlib.sha256(dst.read_bytes()).digest() == delta.output_sha
    localized = dst.read_bytes()
    assert path.read_bytes() == archive and not source.exists()
    world.run("disable", feature)
    assert not dst.exists()

    path.unlink()
    assert cached.read_bytes() == localized
    cached.write_bytes(bytes(len(localized)))
    assert world.run("enable", feature, check=False).returncode != 0
    assert not dst.exists()
    cached.write_bytes(localized)
    assert "한글 자료 재사용" in world.run("enable", feature).stdout
    assert dst.read_bytes() == localized
    world.run("disable", feature)
    assert not dst.exists() and cached.read_bytes() == localized


def test_tool_package_adds_pins_and_forges_to_the_same_patches(rust_host, tool_package, release_package, tmp_path):
    """본체 도구의 패치 묶음: 패치 자료는 설치본 패치 묶음과 같고, 색인에 CDN 해시와 만들어 설치 항목이 더 있다."""
    ours, theirs = files_of(tool_package), files_of(release_package)
    extra = sorted(set(ours) - set(theirs))
    tool = (tool_package / "index.txt").read_text(encoding="utf-8").splitlines()
    # 공존 대상(SatellaZone)에 맞춘 파일: `a` 줄이 가리키는 alt/<모듈>/<sha>만, 이름이 곧 내용의 해시
    # 코드 조각 전체를 담은 code.bps(`b` 줄, T65): frags/<모듈>/code.bps, 색인의 해시와 같다
    # 조각이 쓰는 바이트 전체(`o` 줄, T66): frags/<모듈>/<조각>.span, 색인의 해시와 같다(내용 검사는 tests/test_spans.py)
    module, alts, bps, spans, deltas = None, set(), {}, {}, {}
    originals = {}
    shared = {}
    for line in tool:
        if line.startswith(("F ", "J ")):
            kind, size, sha, rel = line.split(" ", 3)
            name = f"files/{module}/{rel}"
            if kind == "F":
                assert sha not in originals and ours[name] == sha
                originals[sha] = name
            else:
                assert name not in ours and theirs[name] == sha
                src = tool_package / originals[sha]
                assert src.stat().st_size == int(size)
                assert src.read_bytes() == (release_package / name).read_bytes()
                shared[name] = sha
        if line.startswith("o "):
            spans[f"frags/{module}/{line.split(' ')[1]}.span"] = line.split(" ")[3]
        if line.startswith("M "):
            module = line.split(" ")[1]
        elif line.startswith("a "):
            alts.add(f"alt/{module}/{line.split(' ')[3]}")
        elif line.startswith("b "):
            bps[f"frags/{module}/code.bps"] = line.split(" ")[2]
        elif line.startswith("D "):
            _, size, sha, rel = line.split(" ", 3)
            name = f"deltas/{module}/{rel}.k3k"
            delta = read_pack((tool_package / name).read_bytes())
            assert (delta.output_size, delta.output_sha.hex()) == (int(size), sha)
            deltas[name] = f"files/{module}/{rel}"
            assert theirs[deltas[name]] == sha
    alt_files = [name for name in extra if name.startswith("alt/")]
    assert alts and set(alt_files) == alts and all(ours[name] == name.rsplit("/", 1)[1] for name in alt_files)
    assert bps and {name: ours.get(name) for name in bps} == bps and set(bps) <= set(extra)
    assert spans and {name: ours.get(name) for name in spans} == spans and set(spans) <= set(extra)
    assert deltas and set(deltas) <= set(extra)
    icons = [name for name in extra if name not in alts and name not in bps and name not in spans and name not in deltas]
    assert all(name.startswith("icons/") for name in icons) and len(icons) <= 2     # 만들어 설치 줄의 아이콘뿐
    assert shared
    assert {name: sha for name, sha in ours.items() if name not in extra} | shared == {name: sha for name, sha in theirs.items() if name not in deltas.values()}
    release = (release_package / "index.txt").read_text(encoding="utf-8").splitlines()
    kept = lambda lines: ["F" + line[1:] if line.startswith(("D ", "J ")) else line for line in lines if line[:2] in ("T ", "M ", "F ", "J ", "D ", "G ", "I ", "E ", "P ", "R ", "U ", "v ")]  # noqa: E731
    assert kept(tool) == kept(release)
    assert any(line.startswith("t ") for line in tool) and any(line.startswith("c ") for line in tool)
    forges = [line.split(" ")[2] for line in tool if line.startswith("C ")]
    assert forges == ["plaza"]                                        # 실기 확인 전 항목은 배포용 묶음에 없다
    config = json.loads((ROOT / "configs" / "features.json").read_text(encoding="utf-8"))
    assert [forge["id"] for forge in tool_forges(config, dev=True)] == ["plaza", "swapdoodle-jpn-dlc"]
    assert [forge["id"] for forge in tool_forges(config, dev=False)] == forges
    families = [line.split(" ")[1] for line in tool if line.startswith("k ")]
    assert families and set(families) == {family["id"] for family in config["release"]["families"]}
    assert "u 9216" in tool and "y plaza" in tool
    # 목표는 v14466, 이전 판이 설치하던 14464·14465는 그대로 받는다(p 줄, T112)
    at = tool.index(f"w {UPDATE:016X} S 14466 0 업데이트")
    assert tool[at + 1:at + 3] == ["p 14464 14465", "u 9216"]
    # 재료로 쓰는 일본판 타이틀은 이름을 적어 둔다(도구가 무엇을 준비할지 지역·종류로 알린다)
    assert "m 0004000E00020800 일본판 광장 업데이트" in tool and "m 0004008C00020800 일본판 광장 추가 콘텐츠" in tool

    world = World(rust_host, tmp_path / "world", tool_package)
    titles, features = index_titles(tool_package)
    done = world.run("status")
    listed = [line.split(" ")[1] for line in done.stdout.splitlines() if line.startswith("feature ")]
    assert listed == features
    assert forge_line(done, "plaza") == "blocked"                     # 광장 본편이 없는 본체
    # 한국판에 없는 다른 지역판 시스템 앱은 사용자의 CIA로 설치할 수 있다(준비 필요). 시스템 모듈은 아니다
    words = {line.split(" ")[1]: line.split(" ")[2] for line in done.stdout.splitlines() if line.startswith("feature ")}
    assert words["zone-usa-patch"] == "prepare" and words["act-language"] == "blocked"
    for tid, version, media in titles:
        world.set_title(tid, version, media)
    world.set_title(BASE, 1024)
    assert forge_line(world.run("status"), "plaza") == "nopack"       # 본편은 있고 팩이 아직 없다


def test_cdn_cias_are_recognised_and_damage_is_caught(rust_host, tool_package, tmp_path):
    """닌텐도 CDN 형태(암호화된) CIA: 이름·폴더와 상관없이 찾고, 색인의 해시로 원본임을 확인한 뒤 설치한다.
    TMD는 원본인데 콘텐츠가 한 바이트 다른 파일은 설치 창구를 열기 전에 거부한다."""
    names = {"000400100002C000": "000400100002C000_v3072.cia", "0004001B00018002": "0004001B00018002_v9216.cia",
             "0004001B00018202": "0004001B00018202_v2050.cia"}
    cias = WORKSPACE / "build" / "cia"
    if not all((cias / name).is_file() for name in names.values()):
        pytest.skip("CDN 원본으로 묶어 둔 CIA 없음(workspace/build/cia)")
    world = World(rust_host, tmp_path / "world", tool_package)
    titles, _features = index_titles(tool_package)
    for tid, version, media in titles:
        if tid not in names:
            world.set_title(tid, version, media)
    # SD에 CIA가 없으면 서버에서 받으려 한다(이 흉내 본체의 서버에는 파일이 없다: 404). 본체는 그대로다
    missing = world.run("prepare", "nnid", check=False)
    assert missing.returncode != 0 and sum(line.startswith("fetch ") for line in missing.stdout.splitlines()) == 3
    assert "HTTP 404" in missing.stderr and all(world.version(int(tid, 16), "N") is None for tid in names)

    spots = [world.sd / "cias" / "받은 것" / "nnid (2).cia", world.sd / "cias" / "a.cia", world.sd / "b.cia"]
    for spot, name in zip(spots, names.values()):
        spot.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cias / name, spot)
    good = spots[2].read_bytes()
    damaged = bytearray(good)
    damaged[-5000] ^= 1
    spots[2].write_bytes(damaged)

    failed = world.run("prepare", "nnid", check=False)
    assert failed.returncode != 0 and "WebKit" in failed.stderr and "손상" in failed.stderr
    assert world.version(0x0004001B00018202, "N") is None                 # 손상된 것은 설치 창구에 닿지 않았다
    assert world.version(0x000400100002C000, "N") == 3072                 # 앞의 둘은 설치됐다

    spots[2].write_bytes(good)
    done = world.run("prepare", "nnid")
    logs = [line for line in done.stdout.splitlines() if line.startswith("log 설치: ")]
    assert len(logs) == 1 and "WebKit" in logs[0] and "닌텐도 원본과 같음" in logs[0]      # 남은 하나만 설치한다
    assert all(world.version(int(tid, 16), "N") is not None for tid in names)
    assert "feature nnid off" in world.run("status").stdout
    assert "feature nnid on" in world.run("enable", "nnid").stdout


# ── 티켓 보존 ───────────────────────────────────────────────────────────
EMPTY_INDEX = "k3ee-pkg 1\nbuild test\n! 1 1 1 1\n"
TICKET_DBS = WORKSPACE / "private" / "ticketdb"


def ticket_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("ticket ")]


def ticket_line(title: int, ticket: bytes, modulus: int | None) -> str:
    head = ticket_head(ticket)
    return (f"ticket {title:016X} {head.ticket_id:016X} {'personal' if head.personal else 'common'} "
            f"{'signed' if modulus and signed(ticket, modulus) else 'unsigned'} {len(ticket)} {hashlib.sha256(ticket).hexdigest()}")


def cdn_cetk() -> bytes:
    found = sorted((DUMPS / "nus").glob("*/cetk"))
    if not found:
        pytest.skip("CDN에서 받은 cetk 없음(workspace/dumps/nus)")
    return found[0].read_bytes()


def put_ticket(world: World, tid: int, ticket: bytes) -> None:
    path = world.console / "tickets" / f"{tid:016X}" / f"{ticket_head(ticket).ticket_id:016X}.tik"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(ticket)


def console_tickets(world: World, tid: int) -> dict[int, bytes]:
    return {int(p.stem, 16): p.read_bytes() for p in sorted((world.console / "tickets" / f"{tid:016X}").glob("*.tik"))}


def test_ticket_database_written_by_rust_reads_back_in_python(rust_host, tmp_path):
    """시험용 본체의 티켓 데이터베이스는 Rust 쪽이 실제 형식으로 써서 Rust 쪽이 읽는다. 같은 파일을 따로 짠 Python 읽기로 읽어 대조한다."""
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "index.txt").write_text(EMPTY_INDEX, encoding="utf-8", newline="\n")
    world = World(rust_host, tmp_path / "world", package)
    rng = random.Random(3)
    want: dict[int, list[bytes]] = {}
    for n in range(70):
        tid = 0x0004000000100000 + n * 0x100
        want[tid] = [loose_ticket(tid, k * 7 + 1, rng.randrange(256)) for k in range(1 + n % 4)]
    want[UPDATE] = [loose_ticket(UPDATE, 9, 0x11, console=0x1234) + rng.randbytes(0x1200), loose_ticket(UPDATE, 0, 0x22)]
    for tid, tickets in want.items():
        for ticket in tickets:
            put_ticket(world, tid, ticket)
    done = world.run("tickets", f"{UPDATE:016X}")
    by_id = sorted(want[UPDATE], key=lambda t: ticket_head(t).ticket_id)
    assert ticket_lines(done.stdout) == [ticket_line(UPDATE, t, None) for t in by_id]
    assert "am 0000000000000000 0000000000000009" in done.stdout
    read: dict[int, list[bytes]] = {}
    for tid, ticket in read_tickets(world.console / "nand-ticket.db"):
        read.setdefault(tid, []).append(ticket)
    assert read == {tid: sorted(tickets, key=lambda t: ticket_head(t).ticket_id) for tid, tickets in want.items()}


def test_real_ticket_databases_read_the_same_in_rust_and_python(rust_host):
    """소유자 본체의 실제 ticket.db: 두 구현이 같은 티켓을 같은 순서로 읽고, 서명 판정도 같다. 본체 귀속 티켓은 모두 서명이 맞는다."""
    files = sorted(TICKET_DBS.glob("*/ticket.db"))
    if not files:
        pytest.skip("실제 ticket.db 없음(workspace/private/ticketdb)")
    modulus = xs_modulus(cdn_cetk())
    for file in files:
        done = bash(f"{rust_host} ticketdb '{wsl(file)}'")
        assert done.returncode == 0, done.stderr[-2000:]
        tickets = read_tickets(file)
        want = [ticket_line(tid, ticket, modulus) for tid, ticket in tickets]
        assert ticket_lines(done.stdout) == want, file
        personal = [line for line in want if " personal " in line]
        assert len(want) > 100 and personal and all(" personal signed " in line for line in personal), file
        assert all(ticket_head(ticket).title == tid for tid, ticket in tickets)


def test_embedded_signing_key_is_the_cdn_certificate_key(rust_host, tmp_path):
    """본체 도구에 넣은 티켓 서명 공개 키가 CDN이 주는 인증서의 키와 같고, 닌텐도가 서명한 티켓(cetk)을 맞다고, 한 비트 바꾼 것을 아니라고 한다."""
    cetk = cdn_cetk()
    source = (APP / "src" / "core" / "ticket.rs").read_text(encoding="utf-8")
    block = source[source.index("XS_MODULUS: [u8; 256] = ["):]
    embedded = bytes(int(word, 16) for word in block[block.index("= [") + 3:block.index("];")].replace("\n", " ").split(",") if word.strip())
    assert int.from_bytes(embedded, "big") == xs_modulus(cetk)
    ticket = cetk[:0x350]
    assert signed(ticket, xs_modulus(cetk))
    good, bad = tmp_path / "good.tik", tmp_path / "bad.tik"
    good.write_bytes(ticket)
    torn = bytearray(ticket)
    torn[0x2A4] ^= 0x01
    bad.write_bytes(torn)
    assert " common signed 848 " in bash(f"{rust_host} ticket '{wsl(good)}'").stdout
    assert " common unsigned 848 " in bash(f"{rust_host} ticket '{wsl(bad)}'").stdout


@pytest.fixture
def ticket_world(rust_host, sample, tmp_path) -> World:
    """정발 추가 콘텐츠 v3이 설치돼 있고 그 CIA가 SD에 있는 본체."""
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "index.txt").write_text(
        EMPTY_INDEX + f"C - demo 시험 추가 콘텐츠\ns 설명\nB {BASE:016X} N\nw {DLC:016X} S 3 0 추가 콘텐츠\nu 3\n", encoding="utf-8", newline="\n")
    build_pack(sample["target"], [sample["official"]], sample["pack"], official=3)
    world = World(rust_host, tmp_path / "world", package)
    world.set_title(BASE, 1024)
    (world.sd / "k3ee" / "packs").mkdir(parents=True)
    shutil.copyfile(sample["pack"], world.sd / "k3ee" / "packs" / "demo.k3k")
    (world.sd / "cias").mkdir()
    shutil.copyfile(sample["official"], world.sd / "cias" / "official.cia")
    world.set_title(DLC, 3, "S")
    romfs = world.console / "titles" / "S" / f"{DLC:016X}" / "romfs"
    romfs.mkdir()
    for index, data in sample["old"].items():
        (romfs / f"{index}.bin").write_bytes(data)
    return world


def test_other_tickets_stay_and_rollback_restores_the_exact_set(ticket_world, sample):
    """설치 전에 있던 티켓: 번호가 다른 것은 손대지 않고, 번호가 같은 것은 SD의 사본으로 되돌린다. 되돌린 뒤의 구성은 바이트까지 같다."""
    world = ticket_world
    cetk = cdn_cetk()
    real = cetk[:0x350]                                   # 닌텐도가 서명한 공용 티켓(다른 타이틀의 것이지만 본체에 든 모양은 같다)
    old_same, other = loose_ticket(DLC, 0, 0x5A), loose_ticket(DLC, 0x77, 0x33)
    for ticket in (old_same, other):
        put_ticket(world, DLC, ticket)
    put_ticket(world, UPDATE, real)                       # 다른 타이틀의 티켓은 건드릴 일이 없다
    before = console_tickets(world, DLC)

    done = world.run("forge-install", "demo")
    assert forge_line(done, "demo") == "done", done.stdout
    assert "log 티켓 사본 2장을 SD에 둠" in done.stdout
    now = console_tickets(world, DLC)
    assert set(now) == {0, 0x77} and now[0x77] == other and now[0] != old_same
    kept = world.sd / "k3ee" / "tickets" / f"{DLC:016X}"
    assert sorted(p.name for p in kept.iterdir()) == sorted(
        [f"{ticket_head(t).ticket_id:016X}-{hashlib.sha256(t).hexdigest()[:8]}.tik" for t in (old_same, other)] + ["journal.txt"])
    assert all((kept / f"{i:016X}-{hashlib.sha256(t).hexdigest()[:8]}.tik").read_bytes() == t for i, t in before.items())

    assert forge_line(world.run("forge-rollback", "demo"), "demo") == "ready"
    assert console_tickets(world, DLC) == before
    assert console_tickets(world, UPDATE) == {ticket_head(real).ticket_id: real}
    assert not (kept / "journal.txt").exists() and (kept / "journal-test.txt").exists()


def test_install_is_refused_when_a_console_bound_ticket_cannot_be_verified(ticket_world, sample):
    """본체 ID가 적힌 티켓인데 읽은 사본의 서명이 맞지 않으면(읽기가 틀렸을 수 있다) 타이틀을 건드리기 전에 멈춘다.
    시험용 키로 서명한 티켓은 배포용 빌드에서 서명된 것으로 치지 않는다(시험 빌드만 그 키를 믿는다)."""
    world = ticket_world
    personal = (APP / "testdata" / "personal-1.tik").read_bytes()
    head = ticket_head(personal)
    assert head.personal and head.title == UPDATE
    forged = bytearray(personal)
    struct.pack_into(">Q", forged, 0x1DC, DLC)
    put_ticket(world, DLC, bytes(forged))
    failed = world.run("forge-install", "demo", check=False)
    assert failed.returncode != 0 and "서명이 확인되지 않습니다" in failed.stderr and "본체는 바뀌지 않았습니다" in failed.stderr
    assert world.version(DLC) == 3 and world.romfs(DLC, 0) == sample["old"][0]
    assert console_tickets(world, DLC) == {head.ticket_id: bytes(forged)}
    # 그 티켓을 한 장씩 다룰 수 없는 본체, 데이터베이스를 못 여는 본체도 같다
    for flag in ("no-am-net", "no-ticket-db"):
        (world.console / flag).write_text("1")
        failed = world.run("forge-install", "demo", check=False)
        assert failed.returncode != 0 and "본체는 바뀌지 않았습니다" in failed.stderr, flag
        assert world.version(DLC) == 3 and console_tickets(world, DLC) == {head.ticket_id: bytes(forged)}
        (world.console / flag).unlink()


def test_undo_pack_keeps_the_official_version_for_rollback(ticket_world, sample, tmp_path):
    """정발 CIA 파일이 SD에 없어도 되돌릴 수 있다: 설치돼 있는 정발판에서 정발 CIA를 SD에 만들어 둔 뒤에 새 버전을 설치한다."""
    world = ticket_world
    (world.sd / "cias" / "official.cia").unlink()
    plan = world.run("forge-plan", "demo").stdout
    assert "복원할 파일을 확인하거나 만들 수 없습니다" in plan
    refused = world.run("forge-install", "demo", check=False)
    assert refused.returncode != 0
    assert world.version(DLC) == 3 and world.romfs(DLC, 3) == sample["old"][3]
    undo = tmp_path / "undo.k3k"
    report = build_pack(sample["official"], [sample["official"]], undo, undo=True)
    assert report["undo"] and read_pack(undo.read_bytes()).undo and not read_pack(sample["pack"].read_bytes()).undo
    assert report["pack_bytes"] < sample["official"].stat().st_size // 4
    shutil.copyfile(undo, world.sd / "k3ee" / "packs" / "demo-undo.k3k")
    assert forge_line(world.run("status"), "demo") == "ready"
    done = world.run("forge-install", "demo")
    assert "plan 추가 콘텐츠: 되돌리기용 정발 v3 파일을 SD에 만들어 둠" in done.stdout and forge_line(done, "demo") == "done"
    kept = world.sd / "k3ee" / "rollback" / f"{DLC:016X}-v3.cia"
    assert kept.read_bytes() == sample["official"].read_bytes()
    back = world.run("forge-rollback", "demo")
    assert f"k3ee/rollback/{DLC:016X}-v3.cia" in back.stdout and forge_line(back, "demo") == "ready"
    assert world.romfs(DLC, 0) == sample["old"][0] and world.romfs(DLC, 3) == sample["old"][3]


def test_real_plaza_update_undo_pack(rust_host, tmp_path):
    """실제 광장 업데이트: 정발 v9216이 설치된 본체에서 되돌리기 팩으로 만든 파일이 정발 CIA와 바이트까지 같고, 그것으로 되돌아간다."""
    prep = WORKSPACE / "private" / "kor-plaza-prep-20261203"
    official, target = prep / "plaza-update" / "input1.cia", prep / "plaza-update-v14464" / "0004000E00027800-v14464.cia"
    if not official.is_file() or not target.is_file():
        pytest.skip("준비해 둔 광장 CIA 없음(workspace/private)")
    packs = tmp_path / "packs"
    packs.mkdir()
    build_pack(target, [official], packs / "update.k3k", official=9216)
    report = build_pack(official, [official], packs / "update-undo.k3k", undo=True)
    assert apply_pack(packs / "update-undo.k3k", [official]) == report["output_sha256"] == hashlib.sha256(official.read_bytes()).hexdigest()
    assert report["pack_bytes"] < 8 * 1024 * 1024
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "index.txt").write_text(
        EMPTY_INDEX + f"C - plaza 광장\ns 설명\nB {BASE:016X} N\nw {UPDATE:016X} S 14464 14465 업데이트\nu 9216\n", encoding="utf-8", newline="\n")
    world = World(rust_host, tmp_path / "world", package)
    world.set_title(BASE, 1024)
    shutil.copytree(packs, world.sd / "k3ee" / "packs")
    (world.sd / "cias").mkdir()
    shutil.copyfile(official, world.sd / "cias" / "update.cia")
    assert forge_line(world.run("forge-install", "plaza"), "plaza") == "done"
    assert forge_line(world.run("forge-rollback", "plaza"), "plaza") == "ready"
    assert world.version(UPDATE) is None
    from contextlib import ExitStack
    from k3ee.pack import open_cia
    world.set_title(UPDATE, 9216, "S")
    romfs = world.console / "titles" / "S" / f"{UPDATE:016X}" / "romfs"
    romfs.mkdir(exist_ok=True)
    with ExitStack() as stack:
        cia = open_cia(stack, official)
        for content in cia.contents:
            if content.level3:
                offset, size = content.level3
                (romfs / f"{content.index}.bin").write_bytes(cia.data[offset:offset + size])
    (world.sd / "cias" / "update.cia").unlink()                                      # 이제 정발 CIA 파일이 없는 사용자
    done = world.run("forge-install", "plaza")
    assert "되돌리기용 정발 v9216 파일을 SD에 만들어 둠" in done.stdout and world.version(UPDATE) == 14464
    kept = world.sd / "k3ee" / "rollback" / f"{UPDATE:016X}-v9216.cia"
    assert hashlib.sha256(kept.read_bytes()).hexdigest() == report["output_sha256"]
    assert forge_line(world.run("forge-rollback", "plaza"), "plaza") == "ready" and world.version(UPDATE) == 9216


JPN_UPDATE, JPN_DLC = 0x0004000E00020800, 0x0004008C00020800
_PLAZA_HEAD = EMPTY_INDEX + f"C - plaza 광장\ns 설명\nB {BASE:016X} N\nm {JPN_UPDATE:016X} 일본판 광장 업데이트\nm {JPN_DLC:016X} 일본판 광장 추가 콘텐츠\n"
PLAZA_INDEX = _PLAZA_HEAD + f"w {UPDATE:016X} S 14466 0 업데이트\np 14464 14465\nu 9216\nw {DLC:016X} S 32 0 추가 콘텐츠\nu 0\n"
# RC8까지의 도구가 쓰던 색인(목표 v14464)
PLAZA_INDEX_RC8 = _PLAZA_HEAD + f"w {UPDATE:016X} S 14464 14465 업데이트\nu 9216\nw {DLC:016X} S 32 0 추가 콘텐츠\nu 0\n"


def real_plaza() -> dict:
    """배포하는 광장 팩과 그 재료·정발 CIA. 없으면 시험을 건너뛴다.
    `basic`은 기본 묶음의 팩 넷(workspace/build/tool-rs/packs: 설치된 정발판도 읽는다),
    `packs`는 복원 팩 묶음의 원본(가장 최근에 만든 plaza-packs-*: 설치된 정발판을 읽지 않는다)이다."""
    prep = WORKSPACE / "private" / "kor-plaza-prep-20261203"
    built = max(WORKSPACE.glob("build/plaza-packs-*/report.json"), default=None)
    files = {"update": prep / "plaza-update" / "input1.cia", "dlc": prep / "plaza-dlc" / "input1.cia"}
    resources = WORKSPACE / "private" / "t79" / "sd" / "cias" / "k3ee-resources"
    files |= {"jpn_update": resources / "plaza-jpn-update-v14464.cia", "jpn_dlc": resources / "plaza-jpn-dlc-v32.cia"}
    basic = WORKSPACE / "build" / "tool-rs" / "packs"
    if built is None or len(list(basic.glob("plaza-*.k3k"))) != 4 or not all(path.is_file() for path in files.values()):
        pytest.skip("만들어 둔 광장 팩이나 정발·일본판 CIA 없음(workspace)")
    return files | {"basic": basic, "packs": built.parent, "report": json.loads(built.read_text(encoding="utf-8"))}


def add_restore_packs(world: World, real: dict) -> list[str]:
    """복원 팩 묶음(k3ee-<빌드>-restore.zip)을 SD에 푼 것과 같게 놓는다: 기본 팩 옆에 다른 이름으로."""
    from k3ee import release
    from k3ee.paths import CONFIGS
    config = json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))
    chosen = release.select_restore_packs(config, real["basic"], real["packs"])
    for name, (path, _info) in chosen.items():
        shutil.copyfile(path, world.sd / name)
    return sorted(chosen)


def install_from_cia(world: World, path: Path) -> dict[int, bytes]:
    """복호화된 CIA를 시험 본체에 ｢설치된 타이틀｣로 놓는다(콘텐츠마다 RomFS 레벨 3). 놓은 바이트를 돌려준다."""
    from contextlib import ExitStack
    from k3ee.pack import open_cia
    with ExitStack() as stack:
        cia = open_cia(stack, path)
        world.set_title(cia.tid, cia.version, "S")
        romfs = world.console / "titles" / "S" / f"{cia.tid:016X}" / "romfs"
        romfs.mkdir(exist_ok=True)
        placed = {}
        for content in cia.contents:
            if content.level3:
                offset, size = content.level3
                placed[content.index] = cia.data[offset:offset + size]
                (romfs / f"{content.index}.bin").write_bytes(placed[content.index])
    return placed


def plaza_world(rust_host, tmp_path, real: dict, restore: bool = True) -> World:
    """기본 묶음의 광장 팩 넷이 SD에 있는 본체. `restore`면 복원 팩 묶음도 풀어 둔다."""
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "index.txt").write_text(PLAZA_INDEX, encoding="utf-8", newline="\n")
    world = World(rust_host, tmp_path / "world", package)
    world.set_title(BASE, 1024)
    (world.sd / "k3ee" / "packs").mkdir(parents=True)
    for pack in real["basic"].glob("plaza-*.k3k"):
        shutil.copyfile(pack, world.sd / "k3ee" / "packs" / pack.name)
    if restore:
        assert len(add_restore_packs(world, real)) == 3
    return world


def test_real_plaza_packs_are_built_from_installed_japanese_titles(rust_host, tmp_path):
    """실제 광장 팩(일본판 재료): 일본판 업데이트·추가 콘텐츠가 설치된 본체에서 목표 CIA 두 개를 바이트까지 다시 만들어 설치한다.
    한국판 정발 타이틀도 그 CIA도 없는 본체다(복원 팩 묶음의 설치 팩은 일본판만 읽고, 기본 팩과 함께 있으면 그쪽이 쓰인다)."""
    real = real_plaza()
    report = real["report"]
    world = plaza_world(rust_host, tmp_path, real)
    # 일본판이 없으면 무엇이 필요한지 이름으로 알린다
    missing = world.run("forge-plan", "plaza", check=False)
    assert "일본판 광장 업데이트 v14464" in missing.stdout and "일본판 광장 추가 콘텐츠 v32" in missing.stdout
    assert "한국판" not in missing.stdout
    for name in ("jpn_update", "jpn_dlc"):
        install_from_cia(world, real[name])
    done = world.run("forge-install", "plaza")
    assert forge_line(done, "plaza") == "done" and world.version(UPDATE) == 14466 and world.version(DLC) == 32
    assert f"만듦: 추가 콘텐츠 v32" in done.stdout
    assert report["dlc"]["pack_bytes"] < 16 * 1024 * 1024 and report["update"]["pack_bytes"] < 16 * 1024 * 1024
    assert {s["title"] for s in report["dlc"]["sources"]} == {f"{JPN_DLC:016X}"}       # 정발 추가 콘텐츠 없이도 만들 수 있다
    assert {s["title"] for s in report["update"]["sources"]} == {f"{JPN_UPDATE:016X}"}  # 정발 업데이트 없이도 만들 수 있다
    assert world.version(JPN_UPDATE) == 14464 and world.version(JPN_DLC) == 32         # 재료는 그대로 둔다
    # 정발판이 깔려 있지 않던 본체이므로 되돌리면 두 타이틀이 없어진다
    assert forge_line(world.run("forge-rollback", "plaza"), "plaza") == "ready"
    assert world.version(UPDATE) is None and world.version(DLC) is None


def test_real_plaza_packs_on_a_console_that_cannot_read_installed_titles(rust_host, tmp_path):
    """제보된 실기 상황(T109): 정발 업데이트 v9216과 추가 콘텐츠 v0이 깔려 있는데 본체가 설치된 타이틀의 내용을 내주지 않고(D9004676),
    한국판 CIA 파일도 되돌리기 파일도 SD에 없다. 재료는 SD의 일본판 CIA뿐이다. 기본 팩 옆에 복원 팩 묶음을 풀어 둔 SD에서는
    계획이 서고, 설치되고, 정발판으로 바이트까지 되돌아간다."""
    real = real_plaza()
    report = real["report"]
    world = plaza_world(rust_host, tmp_path, real)
    stock = {UPDATE: install_from_cia(world, real["update"]), DLC: install_from_cia(world, real["dlc"])}
    assert world.version(UPDATE) == 9216 and world.version(DLC) == 0
    (world.console / "deny-content").mkdir()
    for tid in (UPDATE, DLC, JPN_UPDATE, JPN_DLC):
        (world.console / "deny-content" / f"{tid:016X}").write_bytes(b"")
    resources = world.sd / "cias" / "k3ee-resources"
    resources.mkdir(parents=True)
    for name in ("jpn_update", "jpn_dlc"):
        try:
            os.link(real[name], resources / real[name].name)      # 400 MB짜리를 시험마다 베끼지 않는다(도구는 재료를 읽기만 한다)
        except OSError:
            shutil.copyfile(real[name], resources / real[name].name)
    sources = {name: hashlib.sha256(real[name].read_bytes()).hexdigest() for name in ("jpn_update", "jpn_dlc")}

    plan = world.run("forge-plan", "plaza")
    assert "problem " not in plan.stdout, plan.stdout
    done = world.run("forge-install", "plaza")
    assert forge_line(done, "plaza") == "done", done.stdout
    assert world.version(UPDATE) == 14466 and world.version(DLC) == 32
    for tid, version, key in ((UPDATE, 9216, "update-undo"), (DLC, 0, "dlc-undo")):
        kept = world.sd / "k3ee" / "rollback" / f"{tid:016X}-v{version}.cia"
        assert hashlib.sha256(kept.read_bytes()).hexdigest() == report[key]["output_sha256"]
    assert hashlib.sha256((world.sd / "k3ee" / "rollback" / f"{UPDATE:016X}-v9216.cia").read_bytes()).digest() == hashlib.sha256(real["update"].read_bytes()).digest()
    assert hashlib.sha256((world.sd / "k3ee" / "rollback" / f"{DLC:016X}-v0.cia").read_bytes()).digest() == hashlib.sha256(real["dlc"].read_bytes()).digest()

    # 되돌리기 파일을 잃어도 팩에서 다시 만들어 되돌린다
    (world.sd / "k3ee" / "rollback" / f"{DLC:016X}-v0.cia").unlink()
    back = world.run("forge-rollback", "plaza")
    assert forge_line(back, "plaza") == "ready", back.stdout
    assert world.version(UPDATE) == 9216 and world.version(DLC) == 0
    for tid, placed in stock.items():
        for index, data in placed.items():
            assert world.romfs(tid, index) == data, (f"{tid:016X}", index)
    # 재료 CIA는 읽기만 했다
    assert {name: hashlib.sha256((resources / real[name].name).read_bytes()).hexdigest() for name in sources} == sources


def test_basic_plaza_packs_name_the_restore_bundle_when_installed_titles_cannot_be_read(rust_host, tmp_path):
    """기본 묶음만 푼 SD(T110): 본체가 설치된 정발판을 내주지 않으면 계획 단계에서 ｢광장 복원 팩｣을 받으라고 알리고 아무것도 바꾸지 않는다.
    복원 팩 묶음을 풀면 같은 본체에서 계획이 선다. 설치된 정발판이 읽히는 본체에서는 기본 묶음만으로 설치하고 바이트까지 되돌린다(RC6까지와 같다)."""
    real = real_plaza()
    world = plaza_world(rust_host, tmp_path, real, restore=False)
    stock = {UPDATE: install_from_cia(world, real["update"]), DLC: install_from_cia(world, real["dlc"])}
    (world.console / "deny-content").mkdir()
    for tid in (UPDATE, DLC):
        (world.console / "deny-content" / f"{tid:016X}").write_bytes(b"")
    for name in ("jpn_update", "jpn_dlc"):
        install_from_cia(world, real[name])
    refused = world.run("forge-plan", "plaza", check=False)
    problems = [line for line in refused.stdout.splitlines() if line.startswith("problem ")]
    assert len(problems) == 2 and all("｢광장 복원 팩｣ ZIP" in line and "Universal-Updater" in line for line in problems), refused.stdout
    blocked = world.run("forge-install", "plaza", check=False)
    assert blocked.returncode != 0 and "｢광장 복원 팩｣ ZIP" in blocked.stderr, blocked
    assert [line for line in blocked.stdout.splitlines() if line.startswith("problem ")] == problems
    assert "forge plaza done" not in blocked.stdout
    assert world.version(UPDATE) == 9216 and world.version(DLC) == 0 and not (world.sd / "k3ee" / "rollback").exists()

    added = add_restore_packs(world, real)
    assert "problem " not in world.run("forge-plan", "plaza").stdout
    for name in added:
        (world.sd / name).unlink()

    shutil.rmtree(world.console / "deny-content")
    done = world.run("forge-install", "plaza")
    assert forge_line(done, "plaza") == "done", done.stdout
    assert world.version(UPDATE) == 14466 and world.version(DLC) == 32
    assert hashlib.sha256((world.sd / "k3ee" / "rollback" / f"{UPDATE:016X}-v9216.cia").read_bytes()).digest() == hashlib.sha256(real["update"].read_bytes()).digest()
    assert forge_line(world.run("forge-rollback", "plaza"), "plaza") == "ready"
    assert world.version(UPDATE) == 9216 and world.version(DLC) == 0
    for tid, placed in stock.items():
        for index, data in placed.items():
            assert world.romfs(tid, index) == data, (f"{tid:016X}", index)


@pytest.mark.parametrize("restore", [False, True])
def test_real_plaza_update_is_rebuilt_where_the_rights_list_shows_only_the_first_ticket(rust_host, tmp_path, restore):
    """제보(T112): 추가 콘텐츠에 다른 티켓이 먼저 있던 본체는 AM 목록의 ｢구입함｣ 표시가 첫 티켓 것뿐이라, RC8까지의 도구가
    ｢권한 0/12｣로 막았다. 새 도구는 권한을 하나씩 확인하고, 그 표시를 보정하는 업데이트(v14466)로만 바꿔 설치한다.
    RC8 도구와 RC4 팩으로 v14464·v32를 설치한 SD에 새 묶음을 덮어쓴 상황을 실제 배포 팩으로 돈다.
    `restore`는 설치된 타이틀의 내용을 내주지 않는 본체에서 복원 팩 묶음까지 푼 경우다."""
    real = real_plaza()
    old_pack = WORKSPACE / "build" / "tool-rs" / "packs-rc4" / "plaza-update-v14464.k3k"
    if not old_pack.is_file():
        pytest.skip("RC4의 업데이트 팩(workspace/build/tool-rs/packs-rc4) 없음")
    world = plaza_world(rust_host, tmp_path, real, restore=False)
    index = world.package / "index.txt"

    def with_save(text: str) -> str:
        # 실제 색인처럼 광장 세이브 묶음을 단다(권한 판정은 광장 항목에만 있다)
        assert text.count("\nw ") == 2
        return text.replace("\nw ", "\ny plaza\nw ", 1) + f"Y plaza {BASE:016X} 00020278 00000278 엇갈림 Mii 광장 세이브\n"

    index.write_text(with_save(PLAZA_INDEX_RC8), encoding="utf-8", newline="\n")
    for name, data in (("system/00020278/meet.dat", b"plaza system save"), ("extdata/00000278/user/a.bin", bytes(range(200)))):
        path = world.console / "saves" / name
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
    shutil.copyfile(old_pack, world.sd / "k3ee" / "packs" / old_pack.name)
    stock = {UPDATE: install_from_cia(world, real["update"]), DLC: install_from_cia(world, real["dlc"])}
    resources = world.sd / "cias" / "k3ee-resources"
    resources.mkdir(parents=True)
    for name in ("jpn_update", "jpn_dlc"):
        try:
            os.link(real[name], resources / real[name].name)
        except OSError:
            shutil.copyfile(real[name], resources / real[name].name)
    first = world.run("forge-install", "plaza")
    assert forge_line(first, "plaza") == "done" and world.version(UPDATE) == 14464 and world.version(DLC) == 32
    dlc_dir = world.console / "titles" / "S" / f"{DLC:016X}"
    dlc_before = {path.name: path.read_bytes() for path in (dlc_dir / "romfs").iterdir()}
    (world.console / "saves" / "system" / "00020278" / "meet.dat").write_bytes(b"played the late games")
    saves = {path.relative_to(world.console).as_posix(): path.read_bytes() for path in (world.console / "saves").rglob("*") if path.is_file()}
    backups = sorted(path.name for path in (world.sd / "k3ee" / "save-backup" / "plaza").iterdir())
    assert len(saves) == 2 and len(backups) == 1

    # 새 도구(색인). 목록 둘은 첫 티켓의 표시만, 개별 권한은 12개 모두
    index.write_text(with_save(PLAZA_INDEX), encoding="utf-8", newline="\n")
    assert forge_line(world.run("status"), "plaza") == "done"            # 목록이 권한을 다 보여 주는 본체는 v14464 그대로 설치됨이다
    for name in ("plaza-masks", "plaza-find"):
        (dlc_dir / name).write_bytes(bytes([0xFF, 0x1F, 0x01, 0x00]))
    (dlc_dir / "plaza-rights").write_bytes(bytes([0xFE, 0x1F]))
    if restore:
        (world.console / "deny-content").mkdir()
        for tid in (UPDATE, DLC):
            (world.console / "deny-content" / f"{tid:016X}").write_bytes(b"")
        assert len(add_restore_packs(world, real)) == 3
    plan = world.run("forge-plan", "plaza")
    state = next(line for line in plan.stdout.splitlines() if line.startswith("forge plaza "))
    assert forge_line(plan, "plaza") == "partial" and "v14464" in state and "열지 말고" in state and "손보기" in state and "v14466" in state, state
    assert "problem " not in plan.stdout and "업데이트 v14464 → v14466" in plan.stdout and "추가 콘텐츠: 이미 설치됨" in plan.stdout, plan.stdout
    done = world.run("forge-install", "plaza")
    assert forge_line(done, "plaza") == "done", done.stdout
    assert "설치: 업데이트 v14466" in done.stdout and "설치: 추가 콘텐츠" not in done.stdout
    assert world.version(UPDATE) == 14466 and world.version(DLC) == 32
    assert {path.name: path.read_bytes() for path in (dlc_dir / "romfs").iterdir()} == dlc_before
    # 진행 중인 세이브는 그대로고, 설치 전 백업도 처음 것 하나뿐이다
    assert {name: (world.console / name).read_bytes() for name in saves} == saves
    assert sorted(path.name for path in (world.sd / "k3ee" / "save-backup" / "plaza").iterdir()) == backups
    # 설치된 실행 코드가 만들어 둔 v14466 CIA의 것이다(팩이 그 CIA를 바이트까지 다시 만든다)
    built = WORKSPACE / "build" / "plaza-rights" / "report.json"
    if built.is_file():
        assert real["report"]["update"]["output_sha256"] == json.loads(built.read_text(encoding="utf-8"))["sha256"]

    back = world.run("forge-rollback", "plaza")
    assert forge_line(back, "plaza") == "ready", back.stdout
    assert world.version(UPDATE) == 9216 and world.version(DLC) == 0
    for tid, placed in stock.items():
        for content, data in placed.items():
            assert world.romfs(tid, content) == data, (f"{tid:016X}", content)


@pytest.mark.parametrize("strict", [False, True])
def test_owner_console_ticket_survives_the_real_plaza_update(rust_host, strict):
    """소유자 본체의 실제 티켓(광장 업데이트를 e숍에서 받은 본체 귀속 티켓)으로: 배포용 빌드가 닌텐도 서명을 확인해 사본을 뜨고,
    실제 광장 업데이트를 만들어 설치한 뒤에도 그 티켓이 그대로이며, 되돌리면 티켓 구성이 바이트까지 처음과 같다.
    `strict`는 다른 티켓이 남아 있으면 설치를 받지 않는 본체다(구입 티켓을 지키려고 설치 전에 멈춘다).
    티켓은 본체 고유 파일이라 시험 폴더도 workspace/private 안에 만든다."""
    prep = WORKSPACE / "private" / "kor-plaza-prep-20261203"
    official, target = prep / "plaza-update" / "input1.cia", prep / "plaza-update-v14464" / "0004000E00027800-v14464.cia"
    modulus = xs_modulus(cdn_cetk())
    owned = [ticket for file in sorted(TICKET_DBS.glob("*/ticket.db")) for tid, ticket in read_tickets(file)
             if tid == UPDATE and ticket_head(ticket).personal and signed(ticket, modulus)]
    if not owned or not official.is_file() or not target.is_file():
        pytest.skip("본체 귀속 티켓이 든 ticket.db나 준비해 둔 광장 CIA 없음(workspace/private)")
    root = Path(tempfile.mkdtemp(prefix="ticket-test-", dir=WORKSPACE / "private"))
    try:
        package = root / "pkg"
        package.mkdir()
        (package / "index.txt").write_text(
            EMPTY_INDEX + f"C - plaza 광장\ns 설명\nB {BASE:016X} N\nw {UPDATE:016X} S 14464 14465 업데이트\nu 9216\n", encoding="utf-8", newline="\n")
        world = World(rust_host, root / "world", package)
        world.set_title(BASE, 1024)
        (world.sd / "k3ee" / "packs").mkdir(parents=True)
        build_pack(target, [official], world.sd / "k3ee" / "packs" / "update.k3k", official=9216)
        (world.sd / "cias").mkdir()
        shutil.copyfile(official, world.sd / "cias" / "update.cia")
        put_ticket(world, UPDATE, owned[0])
        if strict:
            (world.console / "am-rejects-other-tickets").write_text("1")
        ticket_id = ticket_head(owned[0]).ticket_id
        assert f"본체 귀속 티켓 1장" in world.run("ticket-check").stdout

        if strict:
            # 구입 티켓을 지워야만 설치할 수 있는 본체: 타이틀을 지우기 전에 알아채고 멈춘다(본체 그대로)
            stopped = world.run("forge-install", "plaza", check=False)
            assert stopped.returncode != 0 and "티켓을 더 받지 않습니다" in stopped.stdout + stopped.stderr
            assert world.version(UPDATE) is None and console_tickets(world, UPDATE) == {ticket_id: owned[0]}  # 설치 전 그대로(이 시험의 본체에는 업데이트가 깔려 있지 않다)
            return
        done = world.run("forge-install", "plaza")
        assert forge_line(done, "plaza") == "done" and world.version(UPDATE) == 14464
        assert "log 티켓 사본 1장을 SD에 둠" in done.stdout and "본체 귀속 1장" in done.stdout
        assert "잠시 빼고" not in done.stdout
        now = console_tickets(world, UPDATE)
        assert set(now) == {0, ticket_id} and now[ticket_id] == owned[0]
        copy = world.sd / "k3ee" / "tickets" / f"{UPDATE:016X}" / f"{ticket_id:016X}-{hashlib.sha256(owned[0]).hexdigest()[:8]}.tik"
        assert copy.read_bytes() == owned[0]

        assert forge_line(world.run("forge-rollback", "plaza"), "plaza") == "ready" and world.version(UPDATE) is None
        assert console_tickets(world, UPDATE) == {ticket_id: owned[0]}
    finally:
        shutil.rmtree(root, ignore_errors=True)
