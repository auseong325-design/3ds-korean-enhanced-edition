"""관리 앱의 핵심 로직(apps/k3ee-manager/source/core)을 PC에서 돌려 확인한다.

WSL Ubuntu의 gcc로 시험용 실행 파일(host/host_main.c)을 주소·정의되지 않은 동작 검사기(ASan·UBSan)와 함께 빌드하고,
임시 폴더를 SD 카드로 삼아 기능 켜기·끄기·병합·되돌리기·타이틀 설치를 돌려 본다. 결과는 PC 배포 도구(k3ee/deploy.py,
k3ee/ips.py, k3ee/cia.py)가 만드는 것과 대조한다. WSL·gcc나 풀어 둔 원본(workspace/)이 없으면 건너뛴다.
"""

from __future__ import annotations

import hashlib
import json
import random
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

import pytest

from k3ee.build import build_module, find_extracted
from k3ee.cia import build_cia
from k3ee.deploy import Deployer
from k3ee.ips import apply_ips, ips_ranges, make_ips, merge_ips
from k3ee.package import build_package
from k3ee.paths import CONFIGS, DUMPS, EXTRACTED

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "apps" / "k3ee-manager"
MODULES = ["mset", "nnid-settings", "home-menu", "olv", "memolib", "solv3", "mcopy"]
HOME, MSET, OLV, NNID, MEMO = "000400300000A902", "0004001000027000", "000400300000BC02", "000400100002C000", "000400300000F602"
STOCK = {HOME: 15361, MSET: 7168}


def wsl(path: Path | str) -> str:
    resolved = str(Path(path).resolve()).replace("\\", "/")
    return f"/mnt/{resolved[0].lower()}{resolved[2:]}"


def bash(script: str, timeout: int = 600) -> subprocess.CompletedProcess:
    """스크립트를 파일로 써서 WSL의 bash로 돌린다(명령줄로 넘기면 따옴표·$가 wsl.exe를 지나며 망가진다)."""
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False, encoding="utf-8", newline="\n") as handle:
        handle.write(script + "\n")
    try:
        return subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", wsl(handle.name)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    finally:
        Path(handle.name).unlink(missing_ok=True)


@pytest.fixture(scope="session")
def host(tmp_path_factory) -> str:
    if shutil.which("wsl") is None:
        pytest.skip("WSL 없음")
    out = f"'{wsl(tmp_path_factory.mktemp('host'))}/host'"      # WSL의 /tmp는 WSL이 쉬는 동안 비워질 수 있다
    script = (f"cd '{wsl(APP)}' && gcc -std=gnu11 -O1 -g -Wall -Wextra -Wshadow -Werror "
              f"-Wno-format-truncation -fsanitize=address,undefined -fno-sanitize-recover=undefined -fno-omit-frame-pointer "
              f"host/host_main.c source/core/*.c -o {out}")
    try:
        result = bash(script)
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("WSL 실행 실패")
    if result.returncode != 0:
        if "gcc: command not found" in result.stderr or "not found" in result.stderr[:200]:
            pytest.skip("WSL에 gcc 없음")
        pytest.fail(f"핵심 로직 빌드 실패:\n{result.stdout}\n{result.stderr}")
    return out


@pytest.fixture(scope="session")
def workspace_ready() -> None:
    if not EXTRACTED.is_dir() or not (DUMPS / "nus").is_dir():
        pytest.skip("workspace(풀어 둔 원본·CDN 덤프) 없음")


@pytest.fixture(scope="session")
def package(tmp_path_factory, workspace_ready) -> Path:
    out = tmp_path_factory.mktemp("pkg") / "pkg"
    build_package(out, stamp="test")
    return out


@pytest.fixture(scope="session")
def dist(tmp_path_factory, workspace_ready) -> Path:
    """PC 빌드 결과(luma/titles) — 대조용."""
    out = tmp_path_factory.mktemp("dist")
    for name in MODULES:
        build_module(ROOT / "modules" / name, out)
    return out / "luma" / "titles"


def module_meta(name: str) -> dict:
    return json.loads((ROOT / "modules" / name / "module.json").read_text(encoding="utf-8"))


def original_code(name: str) -> bytes:
    meta = module_meta(name)
    return (find_extracted(meta["title_id"], meta["version"]) / "exefs" / "code.bin").read_bytes()


class Console:
    """임시 폴더로 흉내 낸 본체: SD 카드와 설치된 타이틀 목록."""

    def __init__(self, host: str, package: Path, root: Path):
        self.host, self.package = host, package
        self.sd = root / "sd"
        self.db = root / "titledb"
        (self.sd / "luma" / "titles").mkdir(parents=True)
        for media in "NS":
            (self.db / media).mkdir(parents=True)
        for tid, version in STOCK.items():
            self.set_title(tid, version)

    def set_title(self, tid: str, version: int | None, media: str = "N") -> None:
        path = self.db / media / f"{tid}.ver"
        if version is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(str(version))

    def install_all_titles(self) -> None:
        for line in (self.package / "index.txt").read_text(encoding="utf-8").splitlines():
            if line.startswith("T "):
                _, tid, version, media, *_ = line.split(" ")
                self.set_title(tid, int(version), media)

    def title(self, tid: str, media: str = "N") -> int | None:
        path = self.db / media / f"{tid}.ver"
        return int(path.read_text()) if path.exists() else None

    def run(self, *args: str, options: tuple[str, ...] = (), prefix: str = "", check: bool = True) -> "Result":
        command = " ".join([self.host, f"'{wsl(self.sd)}'", f"'{wsl(self.package)}'", f"'{wsl(self.db)}'", *options, *args])
        done = bash(prefix + command)
        result = Result(done)
        if check:
            assert done.returncode == 0, f"{args}: {done.stdout}\n{done.stderr}"
        assert "ERROR: AddressSanitizer" not in done.stderr and "runtime error" not in done.stderr, done.stderr
        return result

    def title_dir(self, tid: str) -> Path:
        return self.sd / "luma" / "titles" / tid

    def code(self, tid: str) -> bytes | None:
        path = self.title_dir(tid) / "code.ips"
        return path.read_bytes() if path.exists() else None

    def tree(self) -> dict[str, str]:
        root = self.sd / "luma"
        return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(root.rglob("*")) if p.is_file()}


class Result:
    def __init__(self, done: subprocess.CompletedProcess):
        self.rc = done.returncode
        self.out = done.stdout
        self.features: dict[str, dict] = {}
        self.modules: dict[str, dict] = {}
        self.cias: dict[str, dict] = {}
        self.logs: list[str] = []
        self.error = ""
        self.conflicts = 0
        for line in done.stdout.splitlines():
            kind, _, rest = line.partition(" ")
            if kind == "F":
                name, status, *pairs = rest.split(" ", 6)
                reason = rest.split(" reason=", 1)[1]
                fields = dict(p.split("=", 1) for p in pairs[:4])
                self.features[name] = {"status": status, "enabled": fields["enabled"] == "1", "repair": fields["repair"] == "1",
                                       "titles": fields["titles"], "reason": reason}
            elif kind == "M":
                name, *pairs = rest.split(" ")
                self.modules[name] = {k: v for k, v in (p.split("=", 1) for p in pairs)}
            elif kind == "A":
                name, status, *_ = rest.split(" ")
                self.cias[name] = {"status": status, "install": " install=1" in rest, "rollback": " rollback=1" in rest,
                                   "reason": rest.split(" reason=", 1)[1]}
            elif kind == "LOG":
                self.logs.append(rest)
            elif kind == "ERR":
                self.error = rest
            elif kind == "CONFLICTS":
                self.conflicts = int(rest)


@pytest.fixture
def console(host, package, tmp_path) -> Console:
    return Console(host, package, tmp_path)


def fragment(package: Path, module: str, name: str) -> bytes:
    return (package / "frags" / module / f"{name}.ips").read_bytes()


def patched_bytes(original: bytes, patch: bytes) -> dict[int, int]:
    applied = apply_ips(original, patch)
    return {offset: applied[offset] for start, end in ips_ranges(patch) for offset in range(start, end)}


# ── 낱개 기능: IPS·매니페스트 ─────────────────────────────────────────────

def random_ips(rng: random.Random, original: bytes, runs: int) -> bytes:
    modified = bytearray(original)
    for _ in range(runs):
        start = rng.randrange(len(original) - 40)
        for offset in range(start, start + rng.randrange(1, 40)):
            modified[offset] = rng.randrange(256)
    return make_ips(original, bytes(modified), merge_gap=rng.choice([0, 8]))


def test_ips_merge_matches_pc_tool(host, tmp_path):
    rng = random.Random(20261128)
    original = bytes(rng.randrange(256) for _ in range(6000))
    script = []
    cases = []
    for index in range(40):
        first, second = random_ips(rng, original, rng.randrange(1, 6)), random_ips(rng, original, rng.randrange(1, 6))
        (tmp_path / f"a{index}.ips").write_bytes(first)
        (tmp_path / f"b{index}.ips").write_bytes(second)
        script.append(f"{host} ips-merge a{index}.ips b{index}.ips out{index}.ips; echo \"RC{index} $?\"")
        cases.append((first, second))
    done = bash(f"cd '{wsl(tmp_path)}' && " + "; ".join(script))
    assert "AddressSanitizer" not in done.stderr and "runtime error" not in done.stderr, done.stderr
    codes = {int(line.split()[0][2:]): int(line.split()[1]) for line in done.stdout.splitlines() if line.startswith("RC")}
    merged = conflicted = 0
    for index, (first, second) in enumerate(cases):
        try:
            expected = merge_ips(original, first, second)
        except ValueError:
            # PC 도구는 "같은 값으로 고치는 겹침"을 허용한다. 본체 쪽도 같아야 한다
            assert codes[index] == 2
            conflicted += 1
            continue
        assert codes[index] == 0
        got = (tmp_path / f"out{index}.ips").read_bytes()
        assert apply_ips(original, got) == apply_ips(original, expected)
        merged += 1
    assert merged >= 3 and conflicted >= 3


def test_ips_rewrite_keeps_every_byte_including_rle_and_eof_offset(host, tmp_path):
    # RLE 레코드, 뒤 레코드가 앞 레코드를 덮는 경우, "EOF"로 읽히는 오프셋(0x454F46)을 지나는 긴 줄
    patch = b"PATCH" + bytes([0, 0, 0x10, 0, 0, 0, 5, 0xAA]) + bytes([0, 0, 0x12, 0, 2, 1, 2])
    long_start = 0x454F46 - 0xFFFF - 3
    body = bytes(range(256)) * 260
    patch += long_start.to_bytes(3, "big") + (0xFFFF).to_bytes(2, "big") + body[:0xFFFF]
    patch += (long_start + 0xFFFF).to_bytes(3, "big") + (10).to_bytes(2, "big") + bytes(range(10)) + b"EOF"
    (tmp_path / "in.ips").write_bytes(patch)
    done = bash(f"cd '{wsl(tmp_path)}' && {host} ips-rewrite in.ips out.ips")
    assert done.returncode == 0, done.stdout + done.stderr
    out = (tmp_path / "out.ips").read_bytes()
    base = bytes(0x460000)
    assert apply_ips(base, out) == apply_ips(base, patch)
    assert all(start != 0x454F46 for start, _ in ips_ranges(out))


@pytest.mark.parametrize("bad", [b"", b"PATCH", b"PATCHEO", b"NOPE!EOF", b"PATCH\x00\x00\x10\x00\x05abEOF", b"PATCH\x00\x00\x10\x00\x00\x00"])
def test_broken_ips_is_rejected_without_crashing(host, tmp_path, bad):
    (tmp_path / "bad.ips").write_bytes(bad)
    done = bash(f"cd '{wsl(tmp_path)}' && {host} ips-rewrite bad.ips out.ips")
    assert done.returncode == 1 and "AddressSanitizer" not in done.stderr and "runtime error" not in done.stderr
    assert not (tmp_path / "out.ips").exists()


def test_manifest_written_by_pc_tool_survives_a_rewrite(host, tmp_path):
    files = {"code.ips": "ab" * 32, "romfs/message/KR_Hangeul/menu_msbt_LZ.bin": "cd" * 32, 'romfs/we"ird\\name.bin': "ef" * 32}
    (tmp_path / "in.json").write_text(json.dumps({"files": files, "other": [1, {"x": "y"}, None]}, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    done = bash(f"cd '{wsl(tmp_path)}' && {host} manifest-rewrite in.json out.json")
    assert done.returncode == 0 and "entries=3 fragments=0 has=0" in done.stdout, done.stdout + done.stderr
    assert json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))["files"] == files


@pytest.mark.parametrize("bad", ["", "{", '{"files": {"a": "zz"}}', '{"files": [1]}', '{"files": {"a": 3}}', "[]", '{"files": {"a": "' + "0" * 64])
def test_broken_manifest_is_rejected_without_crashing(host, tmp_path, bad):
    (tmp_path / "in.json").write_text(bad, encoding="utf-8")
    done = bash(f"cd '{wsl(tmp_path)}' && {host} manifest-rewrite in.json out.json")
    assert "AddressSanitizer" not in done.stderr and "runtime error" not in done.stderr
    assert done.returncode == 1 and not (tmp_path / "out.json").exists()


# ── 기능 켜기·끄기 ───────────────────────────────────────────────────────

def test_everything_enabled_equals_pc_deploy(console, dist, tmp_path):
    console.install_all_titles()
    console.run("recommended")
    console.run("enable", "theme-shop")
    result = console.run("enable", "badge-link")
    assert all(f["status"] == "on" for f in result.features.values()), result.features
    assert result.conflicts == 0

    for name in MODULES:
        meta = module_meta(name)
        tid = meta.get("luma_title_id", meta["title_id"]).upper()
        expected = {p.relative_to(dist / tid).as_posix(): p.read_bytes() for p in (dist / tid).rglob("*") if p.is_file()}
        got = {p.relative_to(console.title_dir(tid)).as_posix(): p.read_bytes()
               for p in console.title_dir(tid).rglob("*") if p.is_file() and p.name != ".k3ee-manifest.json"}
        assert set(got) == set(expected), name
        for rel, data in expected.items():
            if rel == "code.ips":      # 레코드 나눔은 달라도 되고, 고친 결과가 같아야 한다
                original = original_code(name)
                assert apply_ips(original, got[rel]) == apply_ips(original, data), name
            else:
                assert got[rel] == data, f"{name}/{rel}"
        manifest = json.loads((console.title_dir(tid) / ".k3ee-manifest.json").read_text(encoding="utf-8"))
        assert manifest["files"] == {rel: hashlib.sha256(data).hexdigest() for rel, data in got.items()}

    # 다 지우면 luma/titles에 아무것도 남지 않는다
    console.run("remove-all")
    assert console.tree() == {}
    assert not any((console.sd / "luma" / "titles").iterdir())


def test_features_turn_on_and_off_independently(console, package):
    console.install_all_titles()
    result = console.run("enable", "theme")
    assert result.features["theme"]["status"] == "on"
    assert {k for k, v in result.features.items() if v["enabled"]} == {"theme"}
    home = original_code("home-menu")
    assert patched_bytes(home, console.code(HOME)) == patched_bytes(home, fragment(package, "home-menu", "theme"))
    assert console.code(MSET) is None

    result = console.run("enable", "mcopy")
    assert result.features["mcopy"]["status"] == "on"
    mset = original_code("mset")
    assert patched_bytes(mset, console.code(MSET)) == patched_bytes(mset, fragment(package, "mset", "mcopy"))
    both = patched_bytes(home, fragment(package, "home-menu", "theme")) | patched_bytes(home, fragment(package, "home-menu", "guard"))
    assert patched_bytes(home, console.code(HOME)) == both
    manifest = json.loads((console.title_dir(HOME) / ".k3ee-manifest.json").read_text(encoding="utf-8"))
    assert sorted(manifest["fragments"]) == ["guard", "theme"]

    result = console.run("disable", "theme")
    assert result.features["theme"]["status"] == "off" and result.features["mcopy"]["status"] == "on"
    assert patched_bytes(home, console.code(HOME)) == patched_bytes(home, fragment(package, "home-menu", "guard"))
    assert (console.title_dir(HOME) / "romfs/message/KR_Hangeul/menu_msbt_LZ.bin").exists()   # microSD 관리가 아직 HOME 모듈을 쓴다

    result = console.run("disable", "mcopy")
    assert not console.title_dir(HOME).exists() and not console.title_dir(MSET).exists()
    assert all(not f["enabled"] for f in result.features.values())


def test_enabling_pulls_required_features_and_disabling_takes_dependents(console):
    console.install_all_titles()
    result = console.run("enable", "miiverse")
    assert result.features["miiverse"]["status"] == "on" and result.features["nnid"]["status"] == "on"
    result = console.run("enable", "theme-shop")
    assert result.features["theme"]["status"] == "on"
    result = console.run("disable", "nnid")
    assert result.features["nnid"]["status"] == "off" and result.features["miiverse"]["status"] == "off"
    assert result.features["theme"]["status"] == "on" and result.features["theme-shop"]["status"] == "on"
    assert not console.title_dir(OLV).exists() and not console.title_dir(NNID).exists() and not console.title_dir(MEMO).exists()


def test_old_3ds_never_gets_new_3ds_only_feature(console, package):
    console.install_all_titles()
    result = console.run("recommended", options=("--new3ds", "0"))
    assert result.features["mcopy"]["status"] == "blocked" and "New 3DS" in result.features["mcopy"]["reason"]
    assert {k for k, v in result.features.items() if v["status"] == "on"} == {"nnid", "miiverse", "theme"}
    mset = original_code("mset")
    assert patched_bytes(mset, console.code(MSET)) == patched_bytes(mset, fragment(package, "mset", "nnid"))
    assert not console.title_dir("0004001000023100").exists()
    result = console.run("enable", "mcopy", options=("--new3ds", "0"), check=False)
    assert result.rc == 1 and "New 3DS" in result.error


def test_other_region_console_is_read_only(console):
    console.install_all_titles()
    result = console.run("recommended", options=("--region", "0"))
    assert all(f["status"] == "blocked" for f in result.features.values())
    assert console.tree() == {}
    result = console.run("enable", "theme", options=("--region", "0"), check=False)
    assert result.rc == 1 and console.tree() == {}


def test_wrong_system_title_version_blocks_its_patches(console):
    console.install_all_titles()
    console.set_title(HOME, 15360)                    # 다른 HOME 메뉴 버전: IPS를 걸면 크래시가 난다
    result = console.run("recommended")
    assert result.features["theme"]["status"] == "blocked" and "버전" in result.features["theme"]["reason"]
    assert result.features["miiverse"]["status"] == "blocked"
    assert result.features["nnid"]["status"] == "on"
    assert console.code(HOME) is None
    console.set_title(HOME, None)
    assert console.run("status").features["theme"]["status"] == "blocked"


def test_missing_title_shows_as_needing_repair(console):
    console.install_all_titles()
    console.run("enable", "nnid")
    console.set_title(NNID, None)
    result = console.run("status")
    assert result.features["nnid"]["status"] == "partial" and result.features["nnid"]["repair"]
    assert "타이틀" in result.features["nnid"]["reason"]


# ── 다른 프로젝트와의 공존 ───────────────────────────────────────────────

def foreign_patch(module: str, offset: int, data: bytes) -> bytes:
    original = original_code(module)
    modified = bytearray(original)
    modified[offset:offset + len(data)] = data
    return make_ips(original, bytes(modified))


def test_foreign_code_patch_is_merged_kept_and_restored(console, package):
    console.install_all_titles()
    nimbus = foreign_patch("olv", 0x1000, b"\xDE\xAD\xBE\xEF\x01\x02")
    console.title_dir(OLV).mkdir(parents=True)
    (console.title_dir(OLV) / "code.ips").write_bytes(nimbus)
    before = console.tree()

    result = console.run("enable", "miiverse")
    assert result.features["miiverse"]["status"] == "on" and result.conflicts == 0
    assert any("병합" in line for line in result.logs)
    original = original_code("olv")
    ours = fragment(package, "olv", "all")
    assert apply_ips(original, console.code(OLV)) == apply_ips(original, merge_ips(original, nimbus, ours))
    assert (console.title_dir(OLV) / "code.ips.before-k3ee").read_bytes() == nimbus
    assert result.modules["olv"]["foreign"] == "1"

    console.run("remove-all")
    assert console.tree() == before                    # 남의 파일은 바이트 그대로 돌아온다


def test_foreign_update_and_removal_after_merge_are_followed(console, package):
    console.install_all_titles()
    original = original_code("olv")
    ours = fragment(package, "olv", "all")
    v1 = foreign_patch("olv", 0x1000, b"\x11\x11\x11\x11")
    v2 = foreign_patch("olv", 0x1000, b"\x22\x22\x22\x22\x22\x22")
    console.title_dir(OLV).mkdir(parents=True)
    (console.title_dir(OLV) / "code.ips").write_bytes(v1)
    console.run("enable", "miiverse")

    (console.title_dir(OLV) / "code.ips").write_bytes(v2)          # Nimbus 업데이트가 덮어씀
    result = console.run("status")
    assert result.features["miiverse"]["status"] == "partial" and "다시 병합" in result.features["miiverse"]["reason"]
    result = console.run("repair")
    assert result.features["miiverse"]["status"] == "on"
    assert apply_ips(original, console.code(OLV)) == apply_ips(original, merge_ips(original, v2, ours))
    assert (console.title_dir(OLV) / "code.ips.before-k3ee").read_bytes() == v2
    assert (console.sd / "k3ee/backup/test/luma/titles" / OLV / "code.ips.before-k3ee").read_bytes() == v1

    (console.title_dir(OLV) / "code.ips").unlink()                 # Nimbus 제거
    result = console.run("status")
    assert result.features["miiverse"]["status"] == "partial"
    result = console.run("repair")
    assert result.features["miiverse"]["status"] == "on"
    assert patched_bytes(original, console.code(OLV)) == patched_bytes(original, ours)
    assert not (console.title_dir(OLV) / "code.ips.before-k3ee").exists()   # 지워진 남의 패치를 되살리지 않는다


def test_conflicting_foreign_patch_is_left_alone(console, package):
    console.install_all_titles()
    start = ips_ranges(fragment(package, "olv", "all"))[0][0]
    clash = foreign_patch("olv", start, b"\x77")
    if clash == make_ips(original_code("olv"), apply_ips(original_code("olv"), fragment(package, "olv", "all"))):
        pytest.skip("우연히 같은 값")
    console.title_dir(OLV).mkdir(parents=True)
    (console.title_dir(OLV) / "code.ips").write_bytes(clash)
    result = console.run("enable", "miiverse")
    assert result.conflicts == 1 and any("충돌" in line for line in result.logs)
    assert console.code(OLV) == clash
    assert not (console.title_dir(OLV) / "code.ips.before-k3ee").exists()
    assert result.features["miiverse"]["status"] == "partial"


def test_foreign_romfs_file_is_not_overwritten_unless_forced(console, dist):
    console.install_all_titles()
    rel = "romfs/message/KR_Hangeul/menu_msbt_LZ.bin"
    target = console.title_dir(HOME) / rel
    target.parent.mkdir(parents=True)
    target.write_bytes(b"someone else's translation")
    result = console.run("enable", "theme")
    assert result.conflicts == 1 and target.read_bytes() == b"someone else's translation"
    assert result.features["theme"]["status"] == "partial"
    result = console.run("enable", "theme", options=("--force",))
    assert result.conflicts == 0 and target.read_bytes() == (dist / HOME / rel).read_bytes()
    assert (console.sd / "k3ee/backup/test/luma/titles" / HOME / rel).read_bytes() == b"someone else's translation"
    assert result.features["theme"]["status"] == "on"


def test_hazard_files_block_enabling_until_set_aside(console):
    console.install_all_titles()
    console.title_dir(HOME).mkdir(parents=True)
    (console.title_dir(HOME) / "code.bps").write_bytes(b"BPS1")
    (console.title_dir(MEMO) / "romfs").mkdir(parents=True)
    (console.title_dir(MEMO) / "romfs" / "x.bin").write_bytes(b"x")
    result = console.run("enable", "theme", check=False)
    assert result.rc == 1 and "code.bps" in result.error and console.code(HOME) is None
    result = console.run("enable", "miiverse", check=False)
    assert result.rc == 1
    console.run("clear-hazards", "home-menu")
    console.run("clear-hazards", "memolib")
    assert (console.sd / "k3ee/backup/test/luma/titles" / HOME / "code.bps").read_bytes() == b"BPS1"
    assert (console.sd / "k3ee/backup/test/luma/titles" / MEMO / "romfs/x.bin").exists()
    assert not (console.title_dir(MEMO) / "romfs").exists()
    result = console.run("enable", "miiverse")
    assert result.features["miiverse"]["status"] == "on"


def test_sd_prepared_by_pc_tool_is_recognised_and_stays_compatible(console, dist, tmp_path):
    console.install_all_titles()
    originals = {}
    for name in MODULES:
        meta = module_meta(name)
        originals[meta.get("luma_title_id", meta["title_id"]).upper()] = find_extracted(meta["title_id"], meta["version"]) / "exefs/code.bin"
    nimbus = foreign_patch("olv", 0x1000, b"\xDE\xAD")
    console.title_dir(OLV).mkdir(parents=True)
    (console.title_dir(OLV) / "code.ips").write_bytes(nimbus)
    deployer = Deployer(dist, console.sd / "luma" / "titles", tmp_path / "pc-backup", originals)
    for tid in originals:
        deployer.deploy_title(tid)
    assert not deployer.report.conflicts
    before = console.tree()

    result = console.run("status", options=("--deep",))
    assert all(f["status"] == "on" for f in result.features.values()), result.features
    console.run("repair")
    assert console.tree() == before                    # 손볼 것이 없으면 아무것도 쓰지 않는다

    console.run("disable", "theme-shop")
    home = original_code("home-menu")
    full = patched_bytes(home, (dist / HOME / "code.ips").read_bytes())
    shop = patched_bytes(home, fragment(console.package, "home-menu", "theme-shop"))
    assert patched_bytes(home, console.code(HOME)) == {k: v for k, v in full.items() if k not in shop}
    assert set(shop) <= set(full)

    # PC 도구로 다시 올리면 전체로 돌아오고, 관리 앱은 그것을 다시 알아본다
    deployer = Deployer(dist, console.sd / "luma" / "titles", tmp_path / "pc-backup2", originals)
    for tid in originals:
        deployer.deploy_title(tid)
    assert not deployer.report.conflicts
    result = console.run("status", options=("--deep",))
    assert all(f["status"] == "on" for f in result.features.values()), result.features
    assert (console.title_dir(OLV) / "code.ips.before-k3ee").read_bytes() == nimbus


# ── 타이틀 설치 ──────────────────────────────────────────────────────────

def nus_dir(tid: str) -> Path:
    return sorted((DUMPS / "nus").glob(f"{tid}_v*"))[-1]


def cdn_tree(root: Path, package: Path, corrupt: str | None = None) -> None:
    """workspace/dumps/nus를 닌텐도 CDN과 같은 주소 꼴(ccs/download/<TID>/…)로 늘어놓는다."""
    for line in (package / "index.txt").read_text(encoding="utf-8").splitlines():
        if not line.startswith("T "):
            continue
        _, tid, version, *_ = line.split(" ")
        src = nus_dir(tid)
        dst = root / "ccs" / "download" / tid
        dst.mkdir(parents=True)
        for path in src.iterdir():
            name = f"tmd.{version}" if path.name == "tmd" else path.name
            data = path.read_bytes()
            if corrupt == tid and path.name not in ("tmd", "cetk"):
                data = data[:-1] + bytes([data[-1] ^ 1])
            (dst / name).write_bytes(data)


def serve(root: Path, port: int) -> str:
    return (f"python3 -m http.server {port} --bind 127.0.0.1 --directory '{wsl(root)}' >/dev/null 2>&1 & SERVER=$!; "
            f"trap 'kill $SERVER' EXIT; for i in $(seq 50); do (echo > /dev/tcp/127.0.0.1/{port}) 2>/dev/null && break; sleep 0.1; done; ")


def test_titles_are_downloaded_verified_and_installed_like_pc_built_cias(console, package, tmp_path):
    cdn_tree(tmp_path / "cdn", package)
    result = console.run("enable", "nnid", options=("--cdn", "127.0.0.1:18631"), prefix=serve(tmp_path / "cdn", 18631))
    assert result.features["nnid"]["status"] == "on" and result.features["nnid"]["titles"] == "3/3"
    for tid in ("000400100002C000", "0004001B00018002", "0004001B00018202"):
        reference = tmp_path / f"{tid}.cia"
        info = build_cia(nus_dir(tid), reference)
        assert console.title(tid) == info["version"]
        assert (console.db / "N" / f"{tid}.cia").read_bytes() == reference.read_bytes()


def test_corrupt_download_installs_nothing_and_leaves_patches_off(console, package, tmp_path):
    cdn_tree(tmp_path / "cdn", package, corrupt="0004001B00018202")
    result = console.run("enable", "nnid", options=("--cdn", "127.0.0.1:18632"), prefix=serve(tmp_path / "cdn", 18632), check=False)
    assert result.rc == 1 and "해시" in result.error
    assert console.title("0004001B00018202") is None
    assert not list((console.db / "N").glob("*.part"))
    assert console.code(MSET) is None and not console.title_dir(NNID).exists()      # 타이틀이 다 없으면 패치를 올리지 않는다
    assert result.features["nnid"]["status"] == "off"


def test_unreachable_server_fails_cleanly(console):
    result = console.run("enable", "nnid", check=False)        # 시험 기본값은 닫힌 포트
    assert result.rc == 1 and result.error
    assert console.tree() == {}


def test_titles_install_from_cia_on_sd_and_tampered_cia_is_refused(console, package):
    folder = console.sd / "cias" / "k3ee"
    folder.mkdir(parents=True)
    names = {}
    for tid in ("000400100002C000", "0004001B00018002", "0004001B00018202"):
        src = nus_dir(tid)
        names[tid] = folder / f"{src.name}.cia"
        build_cia(src, names[tid])
    bad = bytearray(names["0004001B00018002"].read_bytes())
    bad[-5] ^= 0x40
    good = names["0004001B00018002"].read_bytes()
    names["0004001B00018002"].write_bytes(bad)
    result = console.run("enable", "nnid", check=False)
    assert result.rc == 1 and "CDN 원본과 다릅니다" in result.error
    assert console.title("0004001B00018002") is None and console.code(MSET) is None

    names["0004001B00018002"].write_bytes(good)
    result = console.run("enable", "nnid")
    assert result.features["nnid"]["status"] == "on"
    for tid, path in names.items():
        assert (console.db / "N" / f"{tid}.cia").read_bytes() == path.read_bytes()


def test_disable_can_delete_titles_no_other_feature_needs(console):
    console.install_all_titles()
    console.run("enable", "miiverse")
    console.run("disable", "miiverse", "titles")
    assert console.title(OLV) is None and console.title(MEMO) is None and console.title("0004001B00018102") is None
    assert console.title("0004001B00018202") is not None       # 닌텐도 네트워크 ID 설정이 아직 쓴다
    assert console.title(NNID) is not None
    assert console.title(HOME) == 15361 and console.title(MSET) == 7168   # 본체 원래 타이틀은 절대 대상이 아니다


# ── CIA 기능(엇갈림 Mii 광장 등) ─────────────────────────────────────────

def fake_cia(path: Path, tid: str, version: int, payload: bytes) -> None:
    tmd = bytearray(0xB04 + 0x30)
    struct.pack_into(">I", tmd, 0, 0x00010004)
    tmd[0x18C:0x194] = bytes.fromhex(tid)
    struct.pack_into(">H", tmd, 0x1DC, version)
    struct.pack_into(">H", tmd, 0x140 + 0x9E, 1)
    struct.pack_into(">IHHQ", tmd, 0xB04, 0, 0, 0, len(payload))      # 암호화되지 않은 콘텐츠 하나
    tmd[0xB04 + 0x10:0xB04 + 0x30] = hashlib.sha256(payload).digest()
    pad = lambda data: data + bytes(-len(data) % 64)  # noqa: E731
    header = struct.pack("<IHHIIIIQ", 0x2020, 0, 0, 0xA00, 0x350, len(tmd), 0, len(payload)) + bytes([0x80]) + bytes(0x1FFF)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pad(header) + pad(bytes(0xA00)) + pad(bytes(0x350)) + pad(bytes(tmd)) + payload)


@pytest.fixture
def plaza_console(host, tmp_path, workspace_ready) -> Console:
    update, dlc = "0004000E00027800", "0004008C00027800"
    built = tmp_path / "built"
    fake_cia(built / "update.cia", update, 14464, b"late update" * 1000)
    fake_cia(built / "dlc.cia", dlc, 32, b"late dlc" * 5000)
    config = json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))
    plaza = next(f for f in config["cia_features"] if f["id"] == "plaza")
    plaza["install"][0]["build_path"] = str(built / "update.cia")
    plaza["install"][1]["build_path"] = str(built / "dlc.cia")
    (tmp_path / "features.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    build_package(tmp_path / "pkg", features_path=tmp_path / "features.json", stamp="test")
    console = Console(host, tmp_path / "pkg", tmp_path)
    console.set_title("0004001000027800", 5120)
    console.set_title(update, 9216, "S")
    console.set_title(dlc, 0, "S")
    folder = console.sd / "cias" / "k3ee-plaza"
    folder.mkdir(parents=True)
    shutil.copyfile(built / "update.cia", folder / "plaza-update-kor.cia")
    shutil.copyfile(built / "dlc.cia", folder / "plaza-dlc-kor.cia")
    fake_cia(folder / "rollback" / "rollback-update-v9216.cia", update, 9216, b"stock update")
    fake_cia(folder / "rollback" / "rollback-dlc-v0.cia", dlc, 0, b"stock dlc")
    return console


def test_plaza_cias_install_only_after_stale_luma_folders_are_set_aside(plaza_console):
    console = plaza_console
    stale = console.title_dir("0004001000027800") / "romfs" / "old.bin"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old layeredfs file")
    result = console.run("status")
    assert result.cias["plaza"] == {"status": "off", "install": True, "rollback": True, "reason": ""}

    result = console.run("cia", "plaza", check=False)
    assert result.rc == 1 and "먼저 치워야" in result.error and console.title("0004000E00027800", "S") == 9216
    console.run("aside", "plaza")
    assert not console.title_dir("0004001000027800").exists()
    assert (console.sd / "k3ee/backup/test/luma/titles/0004001000027800/romfs/old.bin").read_bytes() == b"old layeredfs file"

    result = console.run("cia", "plaza")
    assert result.cias["plaza"]["status"] == "on"
    assert console.title("0004000E00027800", "S") == 14464 and console.title("0004008C00027800", "S") == 32

    result = console.run("cia", "plaza", "rollback")
    assert result.cias["plaza"]["status"] == "off"
    assert console.title("0004000E00027800", "S") == 9216 and console.title("0004008C00027800", "S") == 0


def test_newer_plaza_build_on_sd_is_offered_as_an_upgrade(plaza_console):
    """예전 빌드(v14464)를 설치한 본체의 SD에 새 빌드(v14465, 설명서를 더한 것)를 넣으면 새 빌드를 골라 설치한다."""
    console = plaza_console
    console.run("cia", "plaza")
    folder = console.sd / "cias" / "k3ee-plaza"
    fake_cia(folder / "plaza-update-kor-v14465.cia", "0004000E00027800", 14465, b"late update + manual" * 1000)
    result = console.run("status")
    assert result.cias["plaza"]["status"] == "partial" and "더 새 빌드" in result.cias["plaza"]["reason"]
    result = console.run("cia", "plaza")
    assert result.cias["plaza"]["status"] == "on"
    assert console.title("0004000E00027800", "S") == 14465 and console.title("0004008C00027800", "S") == 32


def test_damaged_copy_of_a_known_cia_build_is_refused(plaza_console):
    console = plaza_console
    path = console.sd / "cias" / "k3ee-plaza" / "plaza-dlc-kor.cia"
    data = bytearray(path.read_bytes())
    data[-100] ^= 0xFF                                  # 크기는 같고 내용만 깨진 복사본
    path.write_bytes(data)
    result = console.run("cia", "plaza", check=False)
    assert result.rc == 1 and "손상" in result.error
    assert console.title("0004008C00027800", "S") == 0  # 깨진 쪽은 설치되지 않는다
    assert result.cias["plaza"]["status"] == "partial"

    path.write_bytes(data[:-200])                       # 덜 복사된 파일
    result = console.run("cia", "plaza", check=False)
    assert result.rc == 1


@pytest.fixture
def home_manual_console(host, tmp_path, workspace_ready) -> Console:
    """HOME 메뉴 설명서 완전판: SD 업데이트 하나를 설치하고, 되돌리기는 그 업데이트를 지운다(New 3DS 전용)."""
    update = "0004000E2002D700"
    built = tmp_path / "built"
    fake_cia(built / "update.cia", update, 1024, b"home manual update" * 500)
    config = json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))
    feature = next(f for f in config["cia_features"] if f["id"] == "home-manual")
    feature["install"][0]["build_path"] = str(built / "update.cia")
    (tmp_path / "features.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    build_package(tmp_path / "pkg", features_path=tmp_path / "features.json", stamp="test")
    console = Console(host, tmp_path / "pkg", tmp_path)
    console.set_title("000400102002D700", 32)
    folder = console.sd / "cias" / "k3ee-home-manual"
    folder.mkdir(parents=True)
    shutil.copyfile(built / "update.cia", folder / "home-manual-kor.cia")
    return console


def test_home_manual_update_installs_and_rolls_back_by_deleting(home_manual_console):
    console = home_manual_console
    update = "0004000E2002D700"
    result = console.run("status")
    assert result.cias["home-manual"] == {"status": "off", "install": True, "rollback": True, "reason": ""}
    result = console.run("cia", "home-manual")
    assert result.cias["home-manual"]["status"] == "on" and console.title(update, "S") == 1024
    assert console.title("000400102002D700") == 32                 # 본편은 건드리지 않는다
    result = console.run("cia", "home-manual", "rollback")
    assert result.cias["home-manual"]["status"] == "off" and console.title(update, "S") is None
    assert console.title("000400102002D700") == 32
    result = console.run("cia", "home-manual", "rollback")          # 이미 없으면 할 일이 없다
    assert result.rc == 0 and result.cias["home-manual"]["status"] == "off"


def test_home_manual_is_new3ds_only(home_manual_console):
    console = home_manual_console
    result = console.run("status", options=("--new3ds", "0"))
    assert result.cias["home-manual"]["status"] == "blocked" and "New" in result.cias["home-manual"]["reason"]
    result = console.run("cia", "home-manual", options=("--new3ds", "0"), check=False)
    assert result.rc == 1 and console.title("0004000E2002D700", "S") is None


def test_cia_feature_needs_its_base_title(plaza_console):
    console = plaza_console
    console.set_title("0004001000027800", None)
    result = console.run("cia", "plaza", check=False)
    assert result.rc == 1 and result.cias["plaza"]["status"] == "blocked"


# ── 패키지 색인 ──────────────────────────────────────────────────────────

def test_broken_package_index_is_rejected_without_crashing(host, package, tmp_path):
    text = (package / "index.txt").read_text(encoding="utf-8")
    rng = random.Random(7)
    lines = text.splitlines()
    variants = [text[: len(text) // 2], "k3ee-pkg 2\n", "", text.replace("M mset", "M " + "x" * 80)]
    for _ in range(12):
        broken = list(lines)
        index = rng.randrange(1, len(broken))
        broken[index] = broken[index][: rng.randrange(len(broken[index]))]
        variants.append("\n".join(broken) + "\n")
    script = []
    for index, variant in enumerate(variants):
        folder = tmp_path / f"p{index}"
        folder.mkdir()
        (folder / "index.txt").write_text(variant, encoding="utf-8", newline="\n")
        script.append(f"{host} sd '{wsl(folder)}' db status >/dev/null; echo \"RC $?\"")
    (tmp_path / "sd").mkdir()
    done = bash(f"cd '{wsl(tmp_path)}' && " + "; ".join(script))
    assert "AddressSanitizer" not in done.stderr and "runtime error" not in done.stderr, done.stderr
    codes = [int(line.split()[1]) for line in done.stdout.splitlines() if line.startswith("RC")]
    assert len(codes) == len(variants) and all(code in (0, 1) for code in codes)
    assert codes[1] == 1 and codes[2] == 1


# ── Luma 호환 점검(core/lumacheck.c, PC의 k3ee/luma_compat.py와 같은 규칙) ─────────────

LUMA_IPS_SAMPLES = {
    "ok": b"PATCH" + bytes([0, 0, 0x10, 0, 2]) + b"AB" + b"EOF",
    "size3": b"PATCH" + bytes([0, 0, 0x10, 0, 2]) + b"AB" + b"EOF" + bytes([0, 0x20, 0]),
    "rle": b"PATCH" + bytes([0, 0, 0x10, 0, 0, 0, 4, 0xFF]) + b"EOF",
    "tail1": b"PATCH" + b"EOF" + b"\0",
    "tail2": b"PATCH" + b"EOF" + b"\0\0",
    "tail4": b"PATCH" + b"EOF" + bytes(4),
    "noeof": b"PATCH" + bytes([0, 0, 0x10, 0, 2]) + b"AB",
    "cut": b"PATCH" + bytes([0, 0, 0x10, 0, 9]) + b"AB",
    "nohead": b"PATCX" + b"EOF",
}


def test_ips_luma_rule_matches_pc_tool(host, tmp_path):
    from k3ee.luma_compat import check_ips

    script = [f"cd '{wsl(tmp_path)}'"]
    for name, data in LUMA_IPS_SAMPLES.items():
        (tmp_path / f"{name}.ips").write_bytes(data)
        script.append(f"echo \"{name} $({host} ips-luma {name}.ips)\"")
    done = bash(" && ".join(script))
    assert "AddressSanitizer" not in done.stderr and "runtime error" not in done.stderr, done.stderr
    got = dict(line.split(" ", 1) for line in done.stdout.splitlines())
    for name, data in LUMA_IPS_SAMPLES.items():
        assert (got[name] == "OK") == (check_ips(data) is None), (name, got[name])


def test_luma_version_and_sd_ips_scan(console):
    from k3ee.luma_compat import TESTED

    index = (console.package / "index.txt").read_text(encoding="utf-8").splitlines()
    versions = [line[2:] for line in index if line.startswith("V ")]
    assert versions == [".".join((v.lstrip("v").split(".") + ["0", "0"])[:3]) for v in TESTED]

    tested = console.run("status", options=("--luma", versions[-1]))
    assert f"LUMA {versions[-1]} tested=1 known={len(versions)}" in tested.out
    assert "IPS checked=0 bad=0" in tested.out
    unknown = console.run("status", options=("--luma", "99.1.2"))
    assert "LUMA 99.1.2 tested=0" in unknown.out

    good = console.sd / "luma" / "titles" / "0004000000ABCD00" / "code.ips"
    good.parent.mkdir(parents=True)
    good.write_bytes(LUMA_IPS_SAMPLES["ok"])
    bad = console.sd / "luma" / "sysmodules" / "0004013000002602.ips"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(LUMA_IPS_SAMPLES["tail1"])
    (console.sd / "luma" / "sysmodules" / "0004013000002602.ips.before-k3ee").write_bytes(b"junk")   # .ips로 끝나지 않으면 보지 않는다
    scanned = console.run("status")
    assert "IPS checked=2 bad=1" in scanned.out
    assert "IPSBAD luma/sysmodules/0004013000002602.ips EOF 뒤 꼬리" in scanned.out
