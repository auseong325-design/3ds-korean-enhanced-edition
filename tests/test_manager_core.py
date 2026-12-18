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

from k3ee.build import build_module, find_extracted, module_meta as load_module_meta
from k3ee.cia import build_cia
from k3ee.deploy import Deployer
from k3ee.ips import apply_ips, ips_ranges, make_ips, merge_ips
from k3ee.package import build_package
from k3ee.paths import CONFIGS, DUMPS, EXTRACTED
from k3ee.titles import lookup

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "apps" / "k3ee-manager"
MODULES = ["mset", "nnid-settings", "home-menu", "olv", "memolib", "solv3", "mcopy", "activity-log"]
HOME, MSET, OLV, NNID, MEMO = "000400300000A902", "0004001000027000", "000400300000BC02", "000400100002C000", "000400300000F602"
STOCK = {HOME: 15361, MSET: 7168, lookup("Activity Log", "kor", "app"): 16}

# 2026-12-07(docs/TESTING.md T69): ｢닌텐도 네트워크 ID 설정｣ 기능에 e숍 애플릿(000400300000E302) 코드 패치 모듈 mint가 더해졌다.
# 이 시험들의 흉내 본체에는 그 애플릿이 없어 C 관리 앱이 그 기능(과 그것을 필요로 하는 미버스)을 ｢이 본체에 … 없습니다｣로 막는다.
# C 관리 앱은 동결이라(AGENTS.md 4절) 앱도 흉내 본체도 고치지 않고 이 시험들만 건너뛴다. 본체 도구(Rust)의 같은 시험은 그대로 돈다.
MINT_BLOCKED = {
    "test_existing_system_features_equal_pc_deploy",
    "test_enabling_pulls_required_features_and_disabling_takes_dependents",
    "test_old_3ds_never_gets_new_3ds_only_feature",
    "test_wrong_system_title_version_blocks_its_patches",
    "test_missing_title_shows_as_needing_repair",
    "test_foreign_code_patch_is_merged_kept_and_restored",
    "test_foreign_update_and_removal_after_merge_are_followed",
    "test_conflicting_foreign_patch_is_left_alone",
    "test_home_manual_install_is_held_in_every_normal_entry_point",
    "test_home_manual_test_install_stays_removable",
    "test_hazard_files_block_enabling_until_set_aside",
    "test_titles_are_downloaded_verified_and_installed_like_pc_built_cias",
    "test_corrupt_download_installs_nothing_and_leaves_patches_off",
    "test_titles_install_from_cia_on_sd_and_tampered_cia_is_refused",
    "test_disable_can_delete_titles_no_other_feature_needs",
    "test_installed_mode_refuses_title_changes_and_save_reading",
    "test_mset_manual_install_is_held_and_test_install_stays_removable",
    "test_sysmodule_feature_merges_and_restores_other_project_ips",
}


@pytest.fixture(autouse=True)
def _skip_tests_broken_by_the_mint_module(request):
    if request.node.originalname in MINT_BLOCKED:
        pytest.skip("C 관리 앱 동결: nnid 기능의 e숍 애플릿(mint)이 흉내 본체에 없어 막힌다(T69, AGENTS.md 4절)")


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
def host(once) -> str:
    if shutil.which("wsl") is None:
        pytest.skip("WSL 없음")

    def make(folder: Path) -> None:
        out = f"'{wsl(folder)}/host'"      # WSL의 /tmp는 WSL이 쉬는 동안 비워질 수 있다
        script = (f"cd '{wsl(APP)}' && gcc -std=gnu11 -O1 -g -Wall -Wextra -Wshadow -Werror "
                  f"-Wno-format-truncation -fsanitize=address,undefined -fno-sanitize-recover=undefined -fno-omit-frame-pointer "
                  f"host/host_main.c source/core/*.c -lz -o {out}")
        try:
            result = bash(script)
        except (OSError, subprocess.TimeoutExpired):
            pytest.skip("WSL 실행 실패")
        if result.returncode != 0:
            if "gcc: command not found" in result.stderr or "not found" in result.stderr[:200]:
                pytest.skip("WSL에 gcc 없음")
            pytest.fail(f"핵심 로직 빌드 실패:\n{result.stdout}\n{result.stderr}")

    folder, _ = once("asan-host", make)          # 병렬 작업자가 함께 한 번만 빌드한다(tests/conftest.py)
    return f"'{wsl(folder)}/host'"


@pytest.fixture(scope="session")
def workspace_ready() -> None:
    if not EXTRACTED.is_dir() or not (DUMPS / "nus").is_dir():
        pytest.skip("workspace(풀어 둔 원본·CDN 덤프) 없음")


@pytest.fixture(scope="session")
def package(stock_package, workspace_ready) -> Path:
    return stock_package[0]                      # tests/conftest.py: 병렬 작업자가 함께 한 번만 만든다


@pytest.fixture(scope="session")
def dist(once, workspace_ready) -> Path:
    """PC 빌드 결과(luma/titles) — 대조용."""
    def make(out: Path) -> None:
        for name in MODULES:
            build_module(ROOT / "modules" / name, out)

    out, _ = once("dist", make)
    return out / "luma" / "titles"


def module_meta(name: str) -> dict:
    return load_module_meta(ROOT / "modules" / name)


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

    def set_title(self, tid: str, version: int | None, media: str = "N", size: int | None = None) -> None:
        """size: AM이 알려 주는 설치된 크기(주지 않으면 설치해 둔 CIA 머리의 값, 그것도 없으면 모름)"""
        path = self.db / media / f"{tid}.ver"
        size_path = self.db / media / f"{tid}.size"
        size_path.unlink(missing_ok=True)
        if version is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(str(version))
            if size is not None:
                size_path.write_text(str(size))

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
                                   "held": " held=1" in rest, "reason": rest.split(" reason=", 1)[1]}
            elif kind == "LOG":
                self.logs.append(rest)
            elif kind == "ERR":
                self.error = rest
            elif kind == "CONFLICTS":
                self.conflicts = int(rest)


@pytest.fixture
def console(host, package, tmp_path) -> Console:
    return Console(host, package, tmp_path)


@pytest.fixture(scope="session")
def variant(once, workspace_ready):
    """features.json을 고친 패키지를 이름마다 한 번만 만든다(패키지 빌드는 수십 초 걸리고, 테스트는 패키지를 읽기만 한다).

    `variant(이름, 준비)`: `준비(built, config)`가 `built` 폴더에 CIA를 만들고 config를 고친다. (built, 패키지 폴더)를 돌려준다.
    병렬 작업자들도 함께 한 번만 만든다(tests/conftest.py의 once).
    """
    def get(name: str, prepare) -> tuple[Path, Path]:
        def make(root: Path) -> None:
            built = root / "built"
            built.mkdir()
            config = json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))
            prepare(built, config)
            (root / "features.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            build_package(root / "pkg", features_path=root / "features.json", stamp="test")

        root, _ = once(f"variant-{name}", make)
        return root / "built", root / "pkg"

    return get


def test_release_only_patches_installed_titles(host, tmp_path):
    package = tmp_path / "patch-only"
    payload = b"example"
    asset = package / "files/example/romfs/data.bin"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(payload)
    tid = "000400000004A900"
    prerequisite = "0004000000130500"
    sha = hashlib.sha256(payload).hexdigest()
    (package / "index.txt").write_text(
        f"k3ee-pkg 1\nbuild test\nT {prerequisite} 7 S 16 준비 앱\n"
        f"M example {tid} {tid} 3 S 예제\nF {len(payload)} {sha} romfs/data.bin\nI {prerequisite}\n"
        f"E example - 예제 앱\nP example -\n! 14 14 93 110\n"
        f"C r required 준비 확인\nw {tid} S 3 4 본편\n", encoding="utf-8"
    )
    console = Console(host, package, tmp_path)
    console.set_title(tid, 3, "S")
    assert console.run("enable", "example", check=False).rc == 1
    assert console.title(prerequisite, "S") is None
    assert not console.tree()

    console.set_title(prerequisite, 6, "S")
    assert console.run("enable", "example", check=False).rc == 1
    assert not console.tree()
    console.set_title(prerequisite, 7, "S")
    assert console.run("enable", "example").features["example"]["status"] == "on"
    before = console.tree()
    assert console.run("cia", "required", check=False).rc == 1
    assert console.run("remove-all", "titles", check=False).rc == 1
    assert console.tree() == before
    console.run("disable", "example")
    assert console.title(prerequisite, "S") == 7
    assert not (console.title_dir(tid) / "romfs/data.bin").exists()


@pytest.mark.parametrize("failure", [None, "original", "recipe", "space", "cancel", "existing"])
def test_prepare_cia_uses_local_ticket_and_never_installs(host, tmp_path, failure):
    from k3ee.plaza_cia import set_content, write_cia
    from scripts.build_cia_recipe import build_recipe

    target = int(lookup("Swapdoodle (イラスト交換日記)", "jpn", "dlc"), 16)
    donor = int(lookup("Swapdoodle", "usa", "dlc"), 16)
    directory = tmp_path / "prepare"
    directory.mkdir()

    def cia_image(path, tid, version, body, marker):
        tmd = bytearray(0xB34)
        tmd[:4] = b"\0\1\0\4"
        struct.pack_into(">Q", tmd, 0x18C, tid)
        struct.pack_into(">HH", tmd, 0x1DC, version, 1)
        struct.pack_into(">HH", tmd, 0x204, 0, 1)
        ticket = bytearray(0x350)
        ticket[:len(marker)] = marker
        struct.pack_into(">Q", ticket, 0x1DC, tid)
        data = tmp_path / "content.bin"
        data.write_bytes(body)
        set_content(tmd, 0, data)
        write_cia(path, bytes(0xA00), bytes(ticket), bytes(tmd), {0: data})
        return bytes(ticket)

    original = bytes(range(128)) * 11
    addition = bytes(range(128, 256)) * 10
    goal_body = original + b"\0" * 304 + addition + b"localization" * 500
    src = directory / "input1.cia"
    second = directory / "input2.cia"
    ticket = cia_image(src, target, 48, original, b"user ticket")
    cia_image(second, donor, 48, addition, b"second ticket")
    target_file = tmp_path / "goal.cia"
    cia_image(target_file, target, 49, goal_body, b"builder ticket")
    recipe = directory / "recipe.k3p"
    report = build_recipe(target_file, [src, second], recipe)
    assert report["copied"] == len(original) + len(addition)
    assert report["compressed_blocks"] > 0
    assert b"builder ticket" not in recipe.read_bytes() and b"user ticket" not in recipe.read_bytes()

    package = tmp_path / "package"
    package.mkdir()
    (package / "index.txt").write_text("k3ee-pkg 1\nbuild test\n", encoding="utf8")
    console = Console(host, package, tmp_path)
    result_file = directory / f"{target:016X}-v49.cia"
    options = ()
    if failure == "original":
        src.write_bytes(src.read_bytes()[:-1] + b"!")
    elif failure == "recipe":
        recipe.write_bytes(recipe.read_bytes()[:-1])
    elif failure == "space":
        options = ("--sd-free", "1")
    elif failure == "cancel":
        options = ("--cancel-after", str(len(original) + len(addition) + 1))
    elif failure == "existing":
        result_file.write_bytes(b"existing")
    interrupted = directory / ".prepare-967295"
    if failure is None:
        interrupted.write_bytes(b"incomplete prior run")
    run = console.run("prepare-cia", f"'{wsl(directory)}'", options=options, check=False)
    assert run.rc == int(failure is not None)
    if failure is None:
        assert interrupted.read_bytes() == b"incomplete prior run"
        interrupted.unlink()
    assert not list(directory.glob(".prepare-*"))
    assert console.title(f"{target:016X}", "S") is None
    if failure == "existing":
        assert result_file.read_bytes() == b"existing"
    elif failure:
        assert not result_file.exists()
    else:
        result = result_file.read_bytes()
        ticket_start = 0x2040 + 0xA00
        assert result[ticket_start:ticket_start + len(ticket)] == ticket
        assert result.endswith(goal_body)
        stamp = result_file.stat().st_mtime_ns
        console.run("prepare-cia", f"'{wsl(directory)}'", options=("--sd-free", "1"))
        assert result_file.stat().st_mtime_ns == stamp


@pytest.mark.parametrize("locale, compatible", [
    (b"USA EN", True), (b"USA EN\n", True), (b"USA EN\r\n", True),
    (b"JPN JP\n", False), (b"USA EN\0", False), (b"USA EN US\n", False),
])
def test_manager_preserves_only_compatible_title_locale(host, tmp_path, locale, compatible):
    from k3ee.titles import lookup

    tid = lookup("Nintendo Badge Arcade", "usa", "eshop-app")
    package = tmp_path / "package"
    asset = package / "files/example/romfs/data.bin"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"data")
    digest = hashlib.sha256(b"data").hexdigest()
    (package / "index.txt").write_text(
        f"k3ee-pkg 1\nbuild test\nM example {tid} {tid} 3 S 예제\nl USA EN\n"
        f"F 4 {digest} romfs/data.bin\nE example - 예제 앱\nP example -\n", encoding="utf-8"
    )
    console = Console(host, package, tmp_path)
    console.set_title(tid, 3, "S")
    folder = console.title_dir(tid)
    folder.mkdir()
    existing = folder / "locale.txt"
    existing.write_bytes(locale)
    result = console.run("enable", "example", check=False)
    assert result.rc == (0 if compatible else 1)
    assert (folder / "romfs/data.bin").exists() == compatible
    if compatible:
        console.run("disable", "example")
    assert existing.read_bytes() == locale


def test_release_routes_japanese_and_us_apps_independently(host, tmp_path, release_package, workspace_ready):
    from k3ee import darc, lz
    from k3ee.build import find_extracted, module_meta
    from k3ee.mario_photo import romfs_files as mario_photo_files
    from k3ee.nintendo_video import logo_arc
    from k3ee.regional_reference import reference_file

    package = release_package                    # tests/conftest.py(build_package(stamp="test", release=True))
    console = Console(host, package, tmp_path)
    from k3ee.titles import lookup

    viewer = lookup("Electronic Manual Viewer", "kor", "applet")
    console.set_title(viewer, 6143)
    assert console.run("enable", "manual", check=False).rc == 1
    assert not console.tree()
    console.set_title(viewer, 6144)
    assert console.run("enable", "manual", options=("--new3ds", "0")).features["manual"]["status"] == "on"
    files = package / "files/manual-viewer"
    code = original_code("manual-viewer")
    assert apply_ips(code, console.code(viewer)) == apply_ips(code, (package / "frags/manual-viewer/all.ips").read_bytes())
    for payload in (files / "romfs/k3").iterdir():
        assert (console.title_dir(viewer) / "romfs/k3" / payload.name).read_bytes() == payload.read_bytes()
    console.run("disable", "manual")
    assert not console.tree()
    assert console.title(viewer) == 6144

    console.set_title(MSET, 7169)
    assert console.run("enable", "mset-home-banner", check=False).rc == 1
    assert not console.tree()
    console.set_title(MSET, 7168)
    assert console.run("enable", "mset-home-banner").features["mset-home-banner"]["status"] == "on"
    assert console.code(HOME) is not None
    assert (console.title_dir(HOME) / "romfs/k3ee/mset-banner.bin").is_file()
    console.run("disable", "mset-home-banner")
    assert not console.tree()
    assert console.title(MSET) == 7168

    plaza = next(x for x in json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))["cia_features"]
                 if x["id"] == "plaza")
    update, addon = (item["title_id"] for item in plaza["install"])
    console.set_title(update, 14465, "S")
    console.set_title(addon, 32, "S")
    console.set_title(PLAZA, None)
    assert console.run("status").cias["plaza"]["status"] == "blocked"
    console.set_title(PLAZA, 5120)
    assert console.run("status").cias["plaza"]["status"] == "on"
    console.title_dir(PLAZA).mkdir()
    assert console.run("status").cias["plaza"]["status"] == "blocked"
    assert console.run("cia", "plaza", check=False).rc == 1
    console.title_dir(PLAZA).rmdir()
    for original, new, module, port, media in (
        ("flipnote-patch", "flipnote-jpn-patch", "flipnote", "flipnote-jpn", "S"),
        ("swapdoodle-patch", "swapdoodle-usa-patch", "swapdoodle", "swapdoodle-usa", "S"),
        ("mario-photo-patch", "mario-photo-jpn-patch", "mario-photo", "mario-photo-jpn", "S"),
        ("video-patch", "video-usa-patch", "nintendo-video", "nintendo-video-usa", "S"),
        ("zone-patch", "zone-usa-patch", "nintendo-zone", "nintendo-zone-usa", "N"),
    ):
        base = module_meta(ROOT / "modules" / module)
        variant = module_meta(ROOT / "modules" / port)
        tid = variant["title_id"]
        console.set_title(base["title_id"], base["version"], media)
        assert console.run("enable", new, check=False).rc == 1
        console.set_title(tid, variant["version"] + 2, media)
        assert console.run("enable", new, check=False).rc == 1
        for version in (variant["version"], variant["version"] + 1):
            console.set_title(tid, version, media)
            result = console.run("enable", new)
            assert result.features[new]["status"] == "on"
            assert result.features[original]["status"] == "off"
            assert list((console.title_dir(tid) / "romfs").rglob("*.*"))
            assert not console.title_dir(base["title_id"]).exists()
            assert "anime-patch" not in result.features
            console.run("disable", new)
            assert console.title(tid, media) == version
            assert not list((console.title_dir(tid) / "romfs").rglob("*.*"))

    badge = module_meta(ROOT / "modules/badge-arcade-jpn")
    jp_base = badge["luma_title_id"]
    jp_update = badge["title_id"]
    console.set_title(jp_update, badge["version"], "S")
    assert console.run("enable", "badge-jpn-text", check=False).rc == 1
    assert not console.title_dir(jp_base).exists()
    console.set_title(jp_base, 1040, "S")
    console.set_title(jp_update, badge["version"] - 1, "S")
    assert console.run("enable", "badge-jpn-text", check=False).rc == 1
    assert not console.title_dir(jp_base).exists()
    console.set_title(jp_update, badge["version"], "S")
    assert console.run("enable", "badge-jpn-text").features["badge-jpn-text"]["status"] == "on"
    assert (console.title_dir(jp_base) / "romfs/message/rom/JPja/Center.sarc").is_file()
    assert not console.title_dir(jp_update).exists()
    console.run("disable", "badge-jpn-text")
    assert console.title(jp_update, "S") == badge["version"]

    # 이미 승인된 그림과 배치로 이식했는지 확인한다.
    files = package / "files"
    for module, target, donor in (
        ("badge-arcade-jpn", "region_JPN/model/TitleSt.bch.szs", "region_USA/model/TitleSt.bch.szs"),
        ("badge-arcade-jpn", "region_common/layout/MnTitleStartD.szs", "region_USA/layout/MnTitleStartD.szs"),
        ("badge-arcade-jpn", "region_common/layout/MnTitleD.szs", "region_common/layout/MnTitleD.szs"),
        ("nintendo-zone-usa", "www/included_html/3dbanner_US.nwcla", "www/included_html/3dbanner_JP.nwcla"),
    ):
        assert (files / module / "romfs" / target).read_bytes() == reference_file(module, "romfs", donor)
    reference = reference_file("flipnote-jpn", "romfs", "TexturePack/US/USTexturePack.blz")
    donor = darc.read_darc(lz.decompress(reference))
    pack = (files / "flipnote-jpn/romfs/TexturePack/JP/JPTexturePack.blz").read_bytes()
    target = darc.read_darc(lz.decompress(pack))
    for layer in ("1", "2", "2Sha", "3", "3Sha"):
        assert target[f"timg/TitleLogo{layer}.bclim"] == donor[f"timg/TitleLogo{layer}USEU.bclim"]
    reference = module_meta(ROOT / "modules/mario-photo")
    mario = mario_photo_files(find_extracted(reference["title_id"], reference["version"]) / "romfs")
    port = files / "mario-photo-jpn/romfs"
    assert (port / "LayoutData/TitleLogo.szs").read_bytes() == mario["LayoutData/TitleLogo.szs"]
    # 글꼴은 더는 미국판과 같지 않다(2026-12-18, TESTING T107): 일본판 레이아웃이 저장 확인 문구와 카메라 안내를 다른 글꼴로 그려
    # 미국판 글꼴에 그 글자를 더한다. ｢미국판 글꼴과 같다｣는 대조는 뺐고, 일본판 글꼴은 tests/test_mario_photo.py의 일본판 시험이 본다.
    reference = module_meta(ROOT / "modules/nintendo-video")
    video = find_extracted(reference["title_id"], reference["version"]) / "romfs/logo.arc"
    donor = darc.read_darc(logo_arc(video.read_bytes()))
    target = darc.read_darc((files / "nintendo-video-usa/romfs/logo.arc").read_bytes())
    assert target["logo/timg/logo_jp.bclim"] == donor["logo/timg/logo_jp.bclim"]
    for screen in ("logo", "logo_upper"):
        assert target[f"logo/blyt/{screen}.bclyt"] == donor[f"logo/blyt/{screen}_jp.bclyt"]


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

def test_existing_system_features_equal_pc_deploy(console, dist):
    console.install_all_titles()
    console.run("recommended")
    console.run("enable", "theme-shop")
    console.run("enable", "badge-link")
    console.run("enable", "mset-home-banner")
    result = console.run("enable", "title-media")
    applied = {"nnid", "miiverse", "theme", "theme-shop", "mcopy", "raku-raku", "badge-link", "title-media", "mset-home-banner"}
    assert {key for key, state in result.features.items() if state["status"] == "on"} == applied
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
    assert {k for k, v in result.features.items() if v["status"] == "on"} == {"nnid", "miiverse", "theme", "raku-raku"}
    mset = original_code("mset")
    expected = {}
    for name in ("nnid", "miiverse-parental", "raku-raku"):
        expected.update(patched_bytes(mset, fragment(package, "mset", name)))
    assert patched_bytes(mset, console.code(MSET)) == expected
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
    # PC 도구가 올린 시스템 모듈(MODULES)로만 된 기능은 켜짐으로 읽힌다. 앱 한국어 기능(본편이 설치돼 있어야 함)은 여기서 다루지 않는다
    features = json.loads((ROOT / "configs/features.json").read_text(encoding="utf-8"))["features"]
    system = {f["id"] for f in features if all(p["module"] in MODULES for p in f["parts"])}
    assert system and all(result.features[k]["status"] == "on" for k in system), \
        {k: result.features[k] for k in system if result.features[k]["status"] != "on"}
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
    assert all(result.features[k]["status"] == "on" for k in system), result.features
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
def plaza_console(host, tmp_path, variant) -> Console:
    update, dlc = "0004000E00027800", "0004008C00027800"

    def prepare(built: Path, config: dict) -> None:
        fake_cia(built / "update.cia", update, 14464, b"late update" * 1000)
        fake_cia(built / "dlc.cia", dlc, 32, b"late dlc" * 5000)
        plaza = next(f for f in config["cia_features"] if f["id"] == "plaza")
        plaza["install"][0]["build_path"] = str(built / "update.cia")
        plaza["install"][1]["build_path"] = str(built / "dlc.cia")

    built, package = variant("plaza", prepare)
    console = Console(host, package, tmp_path)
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


BADGE_UPDATE = "0004000E00153500"
BADGE_BASE = "0004000000153500"
KOREAN_BADGE = b"korean badge update" * 1000


@pytest.fixture
def badge_console(host, tmp_path, variant) -> Console:
    """한국어 업데이트는 정발과 같은 v5136(BadgeCade가 게임 패치를 v5136에만 올린다, 2026-12-01 실기 022-2482)."""
    def prepare(built: Path, config: dict) -> None:
        badge = next(f for f in config["cia_features"] if f["id"] == "badge-arcade")
        base, update = badge["install"]
        assert update.get("build_path"), "배지 업데이트에 알려진 빌드(build_path)가 없다"
        assert update.get("same_version_as_official"), "정발과 같은 버전이면 크기로 가른다"
        fake_cia(built / "badge-base.cia", BADGE_BASE, 4097, b"Korean HOME banner")
        fake_cia(built / "badge.cia", BADGE_UPDATE, 5136, KOREAN_BADGE)
        base["build_path"] = str(built / "badge-base.cia")
        update["build_path"] = str(built / "badge.cia")

    built, package = variant("badge", prepare)
    shutil.copytree(built, tmp_path / "built")          # 테스트가 여기서 CIA를 가져다 쓴다
    console = Console(host, package, tmp_path)
    console.set_title(BADGE_BASE, 4097, "S")
    return console


def test_installed_known_badge_update_shows_as_installed_without_the_cia_on_sd(badge_console):
    """배지 뽑기 센터 한국어 업데이트: 패키지에 알려진 빌드가 있으면, SD에 CIA가 없어도 그 빌드가 설치된 본체는 ｢설치됨｣이다
    (2026-11-30 실기 근접 Azahar: v5151이 설치돼 있는데 목록이 ｢설치 안 됨｣이었다). 버전이 같은 공식 미국판 업데이트(v5136)는
    설치된 크기가 달라 우리 것이 아니다."""
    console = badge_console
    lines = (console.package / "index.txt").read_text(encoding="utf-8").splitlines()
    pin = next(line for line in lines if line.startswith("K 5136 "))
    assert pin.split(" ")[4] == str(len(KOREAN_BADGE))            # 넷째 칸 = 콘텐츠 크기 합
    console.set_title(BADGE_UPDATE, 5136, "S", size=len(KOREAN_BADGE))
    state = console.run("status").cias["badge-arcade"]
    assert state["status"] == "on" and not state["install"] and state["reason"] == ""
    console.set_title(BADGE_UPDATE, 5136, "S", size=len(KOREAN_BADGE) + 0x200000)      # 정발(크기가 다르다)
    state = console.run("status").cias["badge-arcade"]
    assert state["status"] == "partial" and "CIA 파일이 없습니다" in state["reason"]
    console.set_title(BADGE_UPDATE, 5136, "S")                                           # 크기를 모르면 버전만으로
    assert console.run("status").cias["badge-arcade"]["status"] == "on"
    console.set_title(BADGE_UPDATE, None, "S")
    assert console.run("status").cias["badge-arcade"]["status"] == "partial"


def test_official_badge_update_with_same_version_is_replaced_by_korean(badge_console, tmp_path):
    """정발 v5136이 설치된 본체에 한국어 v5136 CIA가 SD에 있으면 설치를 권하고, 설치하면 ｢설치됨｣이 된다."""
    console = badge_console
    folder = console.sd / "cias" / "k3ee-badge"
    folder.mkdir(parents=True)
    # 실기 SD처럼 같은 폴더에 정발 업데이트 CIA(같은 v5136)도 있다 — 이름 순으로 먼저 나와도 고르지 않는다
    fake_cia(folder / "2-badge-arcade-usa-update-v5.1.0.cia", BADGE_UPDATE, 5136, b"official update" * 3000)
    fake_cia(folder / "6-badge-arcade-update-kor-v5153.cia", BADGE_UPDATE, 5153, b"older korean build" * 1000)
    shutil.copyfile(tmp_path / "built" / "badge.cia", folder / "7-badge-arcade-update-kor-v5136.cia")
    console.set_title(BADGE_UPDATE, 5153, "S")                    # 예전 한국어 빌드가 설치된 본체(실기 2026-12-01)
    state = console.run("status").cias["badge-arcade"]
    assert state["status"] != "on" and state["install"]
    console.set_title(BADGE_UPDATE, 5136, "S", size=len(KOREAN_BADGE) + 0x200000)
    state = console.run("status").cias["badge-arcade"]
    assert state["status"] != "on" and state["install"]
    console.run("cia", "badge-arcade")
    assert console.title(BADGE_UPDATE, "S") == 5136
    installed = (console.db / "S" / f"{BADGE_UPDATE}.cia").read_bytes()
    assert installed == (tmp_path / "built" / "badge.cia").read_bytes()
    assert not (console.db / "S" / f"{BADGE_BASE}.cia").exists()
    assert console.run("status").cias["badge-arcade"]["status"] == "on"


def test_one_badge_entry_can_install_both_titles(badge_console, tmp_path):
    console = badge_console
    console.set_title(BADGE_BASE, 4096, "S")
    folder = console.sd / "cias" / "k3ee-badge"
    folder.mkdir(parents=True)
    shutil.copyfile(tmp_path / "built" / "badge.cia", folder / "update.cia")
    status = console.run("status").cias
    assert [key for key in status if key.startswith("badge-")] == ["badge-arcade"]
    assert not status["badge-arcade"]["install"]
    shutil.copyfile(tmp_path / "built" / "badge-base.cia", folder / "base.cia")
    console.run("cia", "badge-arcade")
    assert console.title(BADGE_BASE, "S") == 4097
    assert console.title(BADGE_UPDATE, "S") == 5136


def test_badge_install_leaves_badgecade_client_files_untouched(badge_console, tmp_path):
    from k3ee.titles import lookup

    console = badge_console
    tid = lookup("BadgeCade", "other", "homebrew")
    folder = console.sd / "cias/k3ee-badge"
    folder.mkdir(parents=True)
    shutil.copyfile(tmp_path / "built" / "badge.cia", folder / "update.cia")
    console.set_title(tid, 2061, "S")
    app_dir = console.title_dir(tid)
    app_dir.mkdir(parents=True)
    original = b"PATCH\x00\x00\x10\x00\x01\x5aEOF"
    (app_dir / "code.ips").write_bytes(original)
    console.run("cia", "badge-arcade")
    assert "badgecade-ko" not in console.run("status").features
    assert console.code(tid) == original


def test_badgecade_files_in_badge_folder_are_left_alone(badge_console, tmp_path):
    """luma/titles/0004000000153500은 BadgeCade도 쓴다(locale.txt 지역 맞춤, code.ips 게임 패치). 우리 매니페스트가 없으면
    예전 패치로 보지 않고, 있으면 우리 파일만 치운다(stale_luma_ours)."""
    console = badge_console
    folder = console.sd / "cias" / "k3ee-badge"
    folder.mkdir(parents=True)
    shutil.copyfile(tmp_path / "built" / "badge.cia", folder / "badge-arcade-update-kor-v5136.cia")
    titles = console.title_dir("0004000000153500")
    titles.mkdir(parents=True)
    (titles / "locale.txt").write_text("USA EN")
    (titles / "code.ips").write_bytes(b"PATCH" + b"EOF")
    state = console.run("status").cias["badge-arcade"]
    assert state["install"] and state["status"] == "partial" and "예전 패치" not in state["reason"]
    console.run("cia", "badge-arcade")
    assert (titles / "locale.txt").read_text() == "USA EN" and (titles / "code.ips").exists()

    (titles / "romfs/message/rom/KRko").mkdir(parents=True)
    (titles / "romfs/message/rom/KRko/Center.sarc").write_bytes(b"old korean layeredfs")
    sha = hashlib.sha256(b"old korean layeredfs").hexdigest()
    (titles / ".k3ee-manifest.json").write_text(json.dumps({"files": {"romfs/message/rom/KRko/Center.sarc": sha}}))
    result = console.run("cia", "badge-arcade", check=False)
    assert result.rc == 1
    console.run("aside", "badge-arcade")
    assert not (titles / ".k3ee-manifest.json").exists() and not (titles / "romfs/message/rom/KRko/Center.sarc").exists()
    assert (titles / "locale.txt").read_text() == "USA EN" and (titles / "code.ips").exists()
    backup = console.sd / "k3ee/backup/test/luma/titles/0004000000153500"
    assert (backup / "romfs/message/rom/KRko/Center.sarc").read_bytes() == b"old korean layeredfs"
    assert (backup / ".k3ee-manifest.json").exists()
    assert console.run("cia", "badge-arcade").rc == 0


def test_plaza_cias_install_only_after_stale_luma_folders_are_set_aside(plaza_console):
    console = plaza_console
    stale = console.title_dir("0004001000027800") / "romfs" / "old.bin"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old layeredfs file")
    result = console.run("status")
    assert result.cias["plaza"] == {"status": "off", "install": True, "rollback": True, "held": False, "reason": ""}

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
def home_manual_console(host, tmp_path, variant) -> Console:
    """HOME 메뉴 설명서 업데이트(New 3DS 전용). 순정 NS가 쓰지 않아 설치는 보류하고, 시험 설치해 둔 것의 지우기만 둔다."""
    update = "0004000E2002D700"

    def prepare(built: Path, config: dict) -> None:
        fake_cia(built / "update.cia", update, 1024, b"home manual update" * 500)
        feature = next(f for f in config["cia_features"] if f["id"] == "home-manual")
        feature["install"][0]["build_path"] = str(built / "update.cia")

    built, package = variant("home-manual", prepare)
    console = Console(host, package, tmp_path)
    console.set_title("000400102002D700", 32)
    folder = console.sd / "cias" / "k3ee-home-manual"
    folder.mkdir(parents=True)
    shutil.copyfile(built / "update.cia", folder / "home-manual-kor.cia")
    return console


HELD_REASON = "이전 시험 설치 정리"


def test_home_manual_install_is_held_in_every_normal_entry_point(home_manual_console):
    """SD에 개발용 CIA가 있어도 설치·다시 설치·권장 기능 일괄 켜기·손보기 어디에서도 설치하지 않는다."""
    console = home_manual_console
    update = "0004000E2002D700"
    result = console.run("status")
    cia = result.cias["home-manual"]
    assert cia["status"] == "off" and cia["held"] and not cia["install"] and not cia["rollback"]
    assert cia["reason"].startswith(HELD_REASON) and "시험용 업데이트" in cia["reason"]
    result = console.run("cia", "home-manual", check=False)          # 설치(=다시 설치와 같은 진입점)
    assert result.rc == 1 and HELD_REASON in result.error and console.title(update, "S") is None
    console.install_all_titles()                                   # 권장 기능 일괄 켜기가 CDN에서 받지 않도록
    console.set_title("000400102002D700", 32)
    for command in ("recommended", "repair"):
        result = console.run(command)
        assert result.cias["home-manual"]["status"] == "off" and console.title(update, "S") is None
    assert console.title("000400102002D700") == 32                 # 본편은 건드리지 않는다


def test_home_manual_test_install_stays_removable(home_manual_console):
    """예전 관리 앱으로 시험 설치해 둔 업데이트는 ｢지우기 필요｣로 남고, 되돌리기로만 지운다."""
    console = home_manual_console
    update = "0004000E2002D700"
    console.set_title(update, 1024, "S")
    result = console.run("status")
    cia = result.cias["home-manual"]
    assert cia["status"] == "partial" and cia["held"] and not cia["install"] and cia["rollback"]
    assert "되돌리기" in cia["reason"] and HELD_REASON in cia["reason"]
    result = console.run("cia", "home-manual", check=False)          # 다시 설치도 막는다
    assert result.rc == 1 and console.title(update, "S") == 1024
    console.install_all_titles()
    console.set_title("000400102002D700", 32)
    for command in ("recommended", "repair", "remove-all"):          # 일괄 작업은 CIA 기능을 건드리지 않는다
        result = console.run(command)
        assert result.cias["home-manual"]["status"] == "partial" and console.title(update, "S") == 1024
    result = console.run("cia", "home-manual", "rollback")
    assert result.cias["home-manual"]["status"] == "off" and console.title(update, "S") is None
    assert console.title("000400102002D700") == 32
    result = console.run("cia", "home-manual", "rollback", check=False)   # 지울 것이 없으면 되돌리기도 없다
    assert result.rc == 1 and not result.cias["home-manual"]["rollback"]


def test_home_manual_is_new3ds_only(home_manual_console):
    console = home_manual_console
    result = console.run("status", options=("--new3ds", "0"))
    cia = result.cias["home-manual"]
    assert cia["status"] == "blocked" and "New" in cia["reason"] and not cia["held"] and not cia["install"]
    result = console.run("cia", "home-manual", options=("--new3ds", "0"), check=False)
    assert result.rc == 1 and console.title("0004000E2002D700", "S") is None


@pytest.fixture
def mset_manual_console(host, tmp_path, variant) -> Console:
    """본체 설정 설명서 업데이트(모든 기종). 순정 NS가 쓰지 않아 설치는 보류하고, 시험 설치해 둔 것의 지우기만 둔다."""
    def prepare(built: Path, config: dict) -> None:
        fake_cia(built / "update.cia", "0004000E00027000", 1024, b"mset manual update" * 500)
        feature = next(f for f in config["cia_features"] if f["id"] == "mset-manual")
        feature["install"][0]["build_path"] = str(built / "update.cia")

    built, package = variant("mset-manual", prepare)
    console = Console(host, package, tmp_path)
    console.set_title("0004001000027000", 7168)
    folder = console.sd / "cias" / "k3ee-mset-manual"
    folder.mkdir(parents=True)
    shutil.copyfile(built / "update.cia", folder / "mset-manual-kor.cia")
    return console


@pytest.mark.parametrize("new3ds", ["0", "1"])
def test_mset_manual_install_is_held_and_test_install_stays_removable(mset_manual_console, new3ds):
    console = mset_manual_console
    update, base = "0004000E00027000", "0004001000027000"
    opts = ("--new3ds", new3ds)
    console.install_all_titles()
    console.set_title(base, 7168)
    result = console.run("status", options=opts)
    cia = result.cias["mset-manual"]
    assert cia["status"] == "off" and cia["held"] and not cia["install"] and not cia["rollback"]
    assert cia["reason"].startswith(HELD_REASON)
    for args in (("cia", "mset-manual"), ("recommended",), ("repair",)):
        result = console.run(*args, options=opts, check=args[0] != "cia")
        assert console.title(update, "S") is None
        assert result.cias["mset-manual"]["status"] == "off"
    console.set_title(update, 1024, "S")                            # 예전에 시험 설치해 둔 본체
    result = console.run("status", options=opts)
    assert result.cias["mset-manual"]["status"] == "partial" and result.cias["mset-manual"]["rollback"]
    result = console.run("cia", "mset-manual", "rollback", options=opts)
    assert result.cias["mset-manual"]["status"] == "off" and console.title(update, "S") is None
    assert console.title(base) == 7168                             # 본편(NAND)은 건드리지 않는다


def test_only_the_two_system_manuals_are_held():
    """보류는 순정 NS가 업데이트를 쓰지 않는 두 시스템 설명서에만. 광장·배지 등 다른 CIA 기능은 그대로 설치한다."""
    config = json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))
    held = {f["id"] for f in config["cia_features"] if f.get("hold")}
    assert held == {"home-manual", "mset-manual"}
    for feature in config["cia_features"]:
        if feature["id"] in held:
            assert feature["hold"]["status"] == HELD_REASON
            assert "바꿉니다" not in feature["summary"] and "완전판" not in feature["label"]


def test_settings_replacement_requires_known_recovery_and_keeps_raku_working(console):
    from k3ee.paths import BUILD, PRIVATE

    test_cia = PRIVATE / "mset-base/mset-kor-banner-manual-v7169.cia"
    stock_cia = BUILD / "cia/0004001000027000_v7168.cia"
    if not test_cia.is_file() or not stock_cia.is_file():
        pytest.skip("본체 설정 시험·원복 CIA 없음")
    folder = console.sd / "cias/k3ee-mset-test"
    folder.mkdir(parents=True)
    shutil.copyfile(test_cia, folder / test_cia.name)
    blocked = console.run("cia", "mset-base", check=False)
    assert blocked.rc != 0 and console.title(MSET) == 7168
    assert "원복 CIA" in blocked.error
    rollback = folder / "rollback"
    rollback.mkdir()
    shutil.copyfile(stock_cia, rollback / stock_cia.name)
    assert console.run("cia", "mset-base").cias["mset-base"]["status"] == "on"
    assert console.title(MSET) == 7169
    assert console.run("enable", "raku-raku").features["raku-raku"]["status"] == "on"
    console.run("cia", "mset-base", "rollback")
    assert console.title(MSET) == 7168
    assert console.run("status").features["raku-raku"]["status"] == "on"


def test_failed_settings_replacement_puts_the_stock_title_back(console):
    """NAND 본편 교체는 지우고 설치한다(AM은 있는 타이틀 위에 받지 않는다 — 실기 C8E083FC). 지운 뒤 설치가 실패하면 원복 CIA를 바로 다시 설치한다."""
    from k3ee.paths import BUILD, PRIVATE

    test_cia = PRIVATE / "mset-base/mset-kor-banner-manual-v7169.cia"
    stock_cia = BUILD / "cia/0004001000027000_v7168.cia"
    if not test_cia.is_file() or not stock_cia.is_file():
        pytest.skip("본체 설정 시험·원복 CIA 없음")
    folder = console.sd / "cias/k3ee-mset-test"
    (folder / "rollback").mkdir(parents=True)
    shutil.copyfile(test_cia, folder / test_cia.name)
    shutil.copyfile(stock_cia, folder / "rollback" / stock_cia.name)
    failed = console.run("cia", "mset-base", options=("--fail-install-version", "7169"), check=False)
    assert failed.rc != 0 and console.title(MSET) == 7168            # 본편이 빠진 채로 남지 않는다
    assert "원래 버전(v7168)을 다시 설치했습니다" in failed.error
    assert console.run("cia", "mset-base").cias["mset-base"]["status"] == "on" and console.title(MSET) == 7169


def test_sd_title_without_a_ticket_counts_as_not_installed(console):
    """SD 타이틀의 목록은 SD에, 티켓은 NAND에 있다: 다른 NAND에서 설치한 타이틀은 목록에 보여도 티켓이 없어 HOME에서 깨져 보인다.
    그런 타이틀은 설치되지 않은 것으로 보고 까닭을 알려 주며, 다시 설치하면 풀린다."""
    from k3ee.paths import BUILD

    base = BUILD / "flipnote/cia/flipnote-usa-kor-base-v2129.cia"
    update = BUILD / "flipnote/cia/flipnote-update-kor-v3073.cia"
    if not base.is_file() or not update.is_file():
        pytest.skip("Flipnote CIA 없음")
    folder = console.sd / "cias/k3ee-flipnote"
    folder.mkdir(parents=True)
    shutil.copyfile(base, folder / base.name)
    shutil.copyfile(update, folder / update.name)
    console.run("cia", "flipnote", check=False)                       # 연결된 Luma 패치는 이 시험의 관심이 아니다
    assert console.title("00040000000C6600", "S") == 2129 and console.title("0004000E000C6600", "S") == 3073
    before = console.run("status").cias["flipnote"]
    tickets = console.db / "tickets"
    tickets.mkdir(exist_ok=True)
    (tickets / "00040000000C6600.none").write_text("")
    state = console.run("status").cias["flipnote"]
    assert state["status"] != "on" and state["install"] and "티켓이 없습니다" in state["reason"]
    console.run("cia", "flipnote", check=False)
    assert not (tickets / "00040000000C6600.none").exists()
    assert console.run("status").cias["flipnote"]["status"] == before["status"]


def test_video_cia_install_applies_the_linked_sd_patch_and_checks_the_pin(console):
    from k3ee.paths import BUILD

    cia = BUILD / "group2-cia/nintendo-video-kor-v3072.cia"
    if not cia.is_file():
        pytest.skip("닌텐도 비디오 CIA 없음")
    folder = console.sd / "cias/k3ee-group2"
    folder.mkdir(parents=True)
    target = folder / cia.name
    bad = bytearray(cia.read_bytes())
    bad[-1] ^= 1
    target.write_bytes(bad)
    failed = console.run("cia", "nintendo-video", check=False)
    assert failed.rc != 0 and console.title("000400000004A900", "S") is None
    shutil.copyfile(cia, target)
    result = console.run("cia", "nintendo-video")
    assert result.cias["nintendo-video"]["status"] == "on"
    assert result.features["video-patch"]["status"] == "on"
    assert console.title("000400000004A900", "S") == 3072
    assert (console.title_dir("000400000004A900") / "romfs/logo.arc").is_file()


def test_sysmodule_feature_merges_and_restores_other_project_ips(console, package):
    console.install_all_titles()
    meta = module_meta("act")
    console.set_title(meta["title_id"], meta["version"])
    original = original_code("act")
    changed = bytearray(original)
    changed[-32] ^= 1
    nimbus = make_ips(original, changed, merge_gap=0)
    target = console.sd / meta["luma_path"]
    target.parent.mkdir(parents=True)
    target.write_bytes(nimbus)
    assert console.run("enable", "act-language").features["act-language"]["status"] == "on"
    expected = merge_ips(original, nimbus, fragment(package, "act", "all"))
    assert apply_ips(original, target.read_bytes()) == apply_ips(original, expected)
    console.run("disable", "act-language")
    assert target.read_bytes() == nimbus


def test_held_feature_package_lines(stock_package, workspace_ready):
    package, summary = stock_package
    assert summary
    lines = (package / "index.txt").read_text(encoding="utf-8").splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("A ")]
    blocks = {lines[i].split(" ")[1]: lines[i:j] for i, j in zip(starts, starts[1:] + [len(lines)])}
    for name, block in blocks.items():
        holds = [line for line in block if line.startswith("H ")]
        if name in ("home-manual", "mset-manual"):
            assert holds == [f"H {HELD_REASON}"] and any(line.startswith("h ") for line in block)
        else:
            assert not holds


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


# ── 세이브 백업(core/savebak.c, docs/MANAGER.md 8절) ──────────────────────────────
# 시험용 실행 파일은 아카이브를 <titledb>/save/system/<ID>/, <titledb>/save/extdata/<ID>/ 폴더로 흉내 낸다.

PLAZA, PLAZA_SAVE, PLAZA_EXT = "0004001000027800", "00020278", "00000278"
STAMP = "20261130-120000"


def plaza_save_files(rng: random.Random) -> dict[str, bytes]:
    """광장 세이브와 같은 이름의 합성 파일. 하나는 K_IO_CHUNK(128 KiB)보다 커서 여러 덩어리로 읽힌다."""
    files = {"system/meet.dat": bytes(rng.randrange(256) for _ in range(300_000))}
    for name in ("meet_ext0.dat", "meet_ext1.dat", "meet_u000.dat", "mgBtl0.dat", "mgFlo1.dat"):
        files[f"extdata/{name}"] = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 5000)))
    files["extdata/sub/inner.bin"] = b"nested folder"
    files["extdata/empty.dat"] = b""
    return files


@pytest.fixture
def save_console(console) -> Console:
    console.set_title(PLAZA, 5120)
    console.save_files = plaza_save_files(random.Random(20261130))
    for rel, data in console.save_files.items():
        kind, _, name = rel.partition("/")
        path = console.db / "save" / kind / (PLAZA_SAVE if kind == "system" else PLAZA_EXT) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return console


def save_source(console: Console) -> dict[str, str]:
    root = console.db / "save"
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def backup_tree(console: Console) -> dict[str, str]:
    root = console.sd / "k3ee" / "save-backup"
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def check_backup(console: Console, folder: Path) -> None:
    """백업 폴더의 파일이 원본과 같고, manifest.txt가 파일·크기·SHA-256을 빠짐없이 적었는지."""
    got = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    manifest = got.pop("manifest.txt").decode("utf-8")
    assert got == console.save_files
    lines = manifest.splitlines()
    assert "set plaza" in lines and f"title {PLAZA}" in lines
    assert f"system_save {PLAZA_SAVE}" in lines and f"extdata {PLAZA_EXT}" in lines
    assert f"files {len(console.save_files)}" in lines
    assert f"bytes {sum(map(len, console.save_files.values()))}" in lines
    listed = {line.split(" ")[1]: (int(line.split(" ")[2]), line.split(" ")[3]) for line in lines if line.startswith("file ")}
    assert listed == {rel: (len(data), hashlib.sha256(data).hexdigest()) for rel, data in console.save_files.items()}


def test_save_backup_package_line_matches_korean_exheader(package):
    lines = (package / "index.txt").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith("Y ")] == [f"Y plaza {PLAZA} {PLAZA_SAVE} {PLAZA_EXT} 엇갈림 Mii 광장 세이브"]
    from k3ee.package import save_ids_from_exheader
    exheader = find_extracted(PLAZA, 5120) / "exheader.bin"
    if exheader.exists():
        assert save_ids_from_exheader(exheader.read_bytes()) == (int(PLAZA_SAVE, 16), int(PLAZA_EXT, 16))


def test_save_backup_config_mismatch_is_rejected(tmp_path, workspace_ready):
    from k3ee.build import BuildError
    from k3ee.package import check_save_backup
    good = {"id": "plaza", "label": "x", "title_id": PLAZA, "system_save": PLAZA_SAVE, "extdata": PLAZA_EXT}
    check_save_backup(good)
    for bad in ({"system_save": "00020279"}, {"extdata": "00000279"}, {"title_id": "0004001000021800"}, {"id": "../x"}):
        with pytest.raises(BuildError):
            check_save_backup({**good, **bad})


def test_save_backup_copies_and_verifies(save_console):
    console = save_console
    before = save_source(console)
    result = console.run("savebackup", "plaza")
    folder = console.sd / "k3ee" / "save-backup" / "plaza" / STAMP
    assert f"SAVEBACKUP {wsl(folder)} files={len(console.save_files)}" in result.out
    assert f"Y plaza {PLAZA} {PLAZA_SAVE} {PLAZA_EXT}" in result.out
    check_backup(console, folder)
    sha_lines = {line.split(" ")[1]: line.split(" ")[3] for line in result.out.splitlines() if line.startswith("SAVEFILE ")}
    assert sha_lines == {rel: hashlib.sha256(data).hexdigest() for rel, data in console.save_files.items()}
    assert save_source(console) == before                                       # 원본은 읽기만 했다
    assert not list((console.sd / "k3ee" / "save-backup" / "plaza").glob("*.partial"))
    assert not (console.sd / "luma" / "titles").exists() or not any((console.sd / "luma" / "titles").iterdir())


def test_manage_save_and_patch_backups(save_console):
    console = save_console
    source = save_source(console)
    console.run("savebackup", "plaza")
    patch = console.sd / "k3ee" / "backup"
    existing = patch / STAMP / "luma" / "titles" / "notes.txt"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"prior Luma data")
    unrelated = patch / "20261130-120100" / "other.txt"
    unrelated.parent.mkdir()
    unrelated.write_bytes(b"not a manager backup")
    partial = patch / f"{STAMP}-2.partial"
    partial.mkdir()

    save_root = console.sd / "k3ee" / "save-backup" / "plaza"
    manifest = save_root / STAMP / "manifest.txt"
    manifest.write_bytes(manifest.read_bytes().replace(b"\n", b"\r\n"))
    rows = [line for line in console.run("backups").out.splitlines() if line.startswith("BACKUP ")]
    assert rows == [f"BACKUP patch {STAMP}", f"BACKUP plaza {STAMP}"]
    result = console.run("backup-copy", "plaza", STAMP)
    assert f"BACKUP_COPY {STAMP}-2" in result.out
    check_backup(console, save_root / f"{STAMP}-2")
    assert (save_root / STAMP / "manifest.txt").read_bytes() == (save_root / f"{STAMP}-2" / "manifest.txt").read_bytes()

    assert console.run("backup-copy", "patch", STAMP, options=("--sd-free", "1"), check=False).rc == 1
    assert console.run("backup-copy", "patch", STAMP, options=("--cancel-after", "1"), check=False).rc == 1
    assert not (patch / f"{STAMP}-3.partial").exists()
    assert f"BACKUP_COPY {STAMP}-3" in console.run("backup-copy", "patch", STAMP).out
    assert (patch / f"{STAMP}-3" / "luma" / "titles" / "notes.txt").read_bytes() == existing.read_bytes()
    assert console.run("backup-delete", "patch", "../outside", check=False).rc == 1
    assert console.run("backup-delete", "patch", unrelated.parent.name, check=False).rc == 1

    console.run("backup-delete", "plaza", f"{STAMP}-2")
    console.run("backup-delete", "patch", f"{STAMP}-3")
    assert not (save_root / f"{STAMP}-2").exists()
    assert not (patch / f"{STAMP}-3").exists()
    assert existing.is_file() and unrelated.is_file() and partial.is_dir()
    check_backup(console, save_root / STAMP)
    assert save_source(console) == source

    # 전원이 끊겨 삭제가 끝나지 않은 백업은 복제하지 않고 삭제를 이어 갈 수 있다.
    unfinished = patch / f"{STAMP}-4.deleting"
    unfinished.mkdir()
    (unfinished / "leftover").write_bytes(b"data")
    assert f"BACKUP patch {STAMP}-4.deleting" in console.run("backups").out
    assert console.run("backup-copy", "patch", f"{STAMP}-4.deleting", check=False).rc == 1
    console.run("backup-delete", "patch", f"{STAMP}-4.deleting")
    assert not unfinished.exists()


def test_save_backup_twice_keeps_the_first(save_console):
    console = save_console
    console.run("savebackup", "plaza")
    first = backup_tree(console)
    console.run("savebackup", "plaza")                                          # 같은 시각 이름이면 -2로
    second = console.sd / "k3ee" / "save-backup" / "plaza" / f"{STAMP}-2"
    check_backup(console, second)
    now = backup_tree(console)
    assert {k: v for k, v in now.items() if k in first} == first
    # 앞선 실행이 남긴 .partial(이 앱이 끝내지 못한 것)도 건드리지 않고 피해 간다
    leftover = console.sd / "k3ee" / "save-backup" / "plaza" / f"{STAMP}-3.partial" / "half.bin"
    leftover.parent.mkdir()
    leftover.write_bytes(b"half")
    console.run("savebackup", "plaza")
    check_backup(console, console.sd / "k3ee" / "save-backup" / "plaza" / f"{STAMP}-4")
    assert leftover.read_bytes() == b"half"


def test_save_backup_failure_in_the_middle_leaves_nothing_new(save_console):
    console = save_console
    console.run("savebackup", "plaza")
    first, source = backup_tree(console), save_source(console)
    # 읽기 순서: 크기 재기 8번(파일 8개) → 파일마다 복사·다시 읽기. 10번째 = 두 번째 파일 복사 중
    for call in (1, 9, 10, 12, 20, 24):
        failed = console.run("savebackup", "plaza", options=("--fail-read", str(call)), check=False)
        assert failed.rc == 1 and "FSFILE_Read" in failed.error, (call, failed.out)
        assert backup_tree(console) == first, call                              # 이전 백업 그대로, 새 폴더·.partial 없음
        assert sorted(p.name for p in (console.sd / "k3ee" / "save-backup" / "plaza").iterdir()) == [STAMP]
    assert save_source(console) == source


def test_save_backup_cancel_removes_only_its_own_folder(save_console):
    console = save_console
    console.run("savebackup", "plaza")
    first = backup_tree(console)
    for after in (0, 1, 200_000, 300_005):                                       # 첫 덩어리 전·중간·큰 파일 뒤
        stopped = console.run("savebackup", "plaza", options=("--cancel-after", str(after)), check=False)
        assert stopped.rc == 1 and "멈췄습니다" in stopped.error, (after, stopped.out)
        assert backup_tree(console) == first
        assert sorted(p.name for p in (console.sd / "k3ee" / "save-backup" / "plaza").iterdir()) == [STAMP]


def test_save_backup_low_space_writes_nothing(save_console):
    console = save_console
    total = sum(map(len, console.save_files.values()))
    failed = console.run("savebackup", "plaza", options=("--sd-free", str(total)), check=False)
    assert failed.rc == 1 and "빈 공간" in failed.error
    assert not (console.sd / "k3ee" / "save-backup").exists()
    console.run("savebackup", "plaza", options=("--sd-free", str(total + 64 * 1024)))   # 여유분(64 KiB)까지 있으면 된다
    check_backup(console, console.sd / "k3ee" / "save-backup" / "plaza" / STAMP)


def test_save_backup_refuses_and_names_the_blocking_api(save_console):
    console = save_console
    cases = [
        (("--deny", "system"), "FSUSER_OpenArchive(ARCHIVE_SYSTEM_SAVEDATA)"),
        (("--deny", "extdata"), "FSUSER_OpenArchive(ARCHIVE_EXTDATA)"),
        (("--running", PLAZA), "실행 중"),
        (("--region", "0"), "한국판 본체가 아닙니다"),
    ]
    for options, expect in cases:
        failed = console.run("savebackup", "plaza", options=options, check=False)
        assert failed.rc == 1 and expect in failed.error, (options, failed.out)
    console.run("savebackup", "plaza", options=("--running", "0004000000123400"))   # 다른 소프트가 떠 있는 것은 상관없다
    shutil.rmtree(console.sd / "k3ee" / "save-backup")
    shutil.rmtree(console.db / "save" / "extdata")
    failed = console.run("savebackup", "plaza", check=False)
    assert failed.rc == 1 and "ARCHIVE_EXTDATA" in failed.error and "0xC8804478" in failed.error
    console.set_title(PLAZA, None)
    failed = console.run("savebackup", "plaza", check=False)
    assert failed.rc == 1 and PLAZA in failed.error
    assert not (console.sd / "k3ee" / "save-backup").exists()
    unknown = console.run("savebackup", "nothing", check=False)
    assert unknown.rc == 64


# ── 별도 앱: 배지 시험 앱(core/companion.c, docs/MANAGER.md 9절) ─────────────────────
# 관리 앱은 SD에서 k3ee-badge.3dsx를 찾아 3DSX 머리·SMDH 이름만 읽는다. 배지 extdata(0x14D1)·그 앱 파일은 어떤 작업에서도 건드리지 않는다.

BADGE_TITLE = "k3ee 배지 시험"
BADGE_BUILDS = [ROOT / "workspace/build/manager-20261130/k3ee-badge.3dsx", ROOT / "workspace/build/manager/k3ee-badge.3dsx"]
BADGE_EXT = "Nintendo 3DS/00000000000000000000000000000000/00000000000000000000000000000000/extdata/00000000/000014d1"


def fake_3dsx(title: str, *, smdh: bool = True) -> bytes:
    """3dsxtool 형식의 머리(확장 머리 0x2C) + SMDH(16개 언어 칸 모두 같은 짧은 이름)."""
    body = b"\0" * 64
    smdh_data = bytearray(0x36C0)
    smdh_data[:4] = b"SMDH"
    name = title.encode("utf-16-le")
    for lang in range(16):
        smdh_data[8 + lang * 0x200: 8 + lang * 0x200 + len(name)] = name
    head = b"3DSX" + struct.pack("<HHII", 0x2C, 8, 0, 0) + struct.pack("<IIII", len(body), 0, 0, 0)
    head += struct.pack("<III", 0x2C + len(body) if smdh else 0, 0x36C0 if smdh else 0, 0)
    return head + body + (bytes(smdh_data) if smdh else b"")


def companion(result: Result) -> dict:
    line = next(line for line in result.out.splitlines() if line.startswith("Z badge-tool "))
    status = line.split(" ")[2]
    fields = line.split(" size=", 1)[1]
    size, rest = fields.split(" path=", 1)
    path, reason = rest.split(" reason=", 1)
    return {"status": status, "size": int(size), "path": path, "reason": reason}


def test_companion_package_lines(package):
    lines = (package / "index.txt").read_text(encoding="utf-8").splitlines()
    at = lines.index("Z badge-tool 3ds/k3ee-badge.3dsx,3ds/k3ee-badge/k3ee-badge.3dsx 배지 시험 앱")
    assert lines[at + 1] == f"z {BADGE_TITLE}"
    makefile = (ROOT / "apps/k3ee-badge/Makefile").read_text(encoding="utf-8")
    assert f"APP_TITLE\t:=\t{BADGE_TITLE}" in makefile and "TARGET\t\t:=\tk3ee-badge" in makefile


def test_companion_found_missing_or_other(console):
    first, second = console.sd / "3ds" / "k3ee-badge.3dsx", console.sd / "3ds" / "k3ee-badge" / "k3ee-badge.3dsx"
    missing = companion(console.run("status"))
    assert missing["status"] == "missing" and missing["path"].endswith("/3ds/k3ee-badge.3dsx")
    first.parent.mkdir(parents=True)
    cases = [(b"not a 3dsx at all", "3DSX 파일이 아닙니다"), (fake_3dsx(BADGE_TITLE, smdh=False), "SMDH"),
             (fake_3dsx("k3ee 배지 시험 2"), "다른 앱"), (fake_3dsx("다른 앱"), "다른 앱"), (b"3DSX", "3DSX 파일이 아닙니다")]
    for data, reason in cases:
        first.write_bytes(data)
        other = companion(console.run("status"))
        assert other["status"] == "other" and reason in other["reason"], (data[:20], other)
    second.parent.mkdir()
    second.write_bytes(fake_3dsx(BADGE_TITLE))
    found = companion(console.run("status"))                                    # 앞 자리가 다른 파일이어도 뒤 자리의 맞는 앱을 찾는다
    assert found["status"] == "ok" and found["path"].endswith("/3ds/k3ee-badge/k3ee-badge.3dsx")
    first.write_bytes(fake_3dsx(BADGE_TITLE))
    assert companion(console.run("status"))["path"].endswith("/3ds/k3ee-badge.3dsx")
    real = next((p for p in BADGE_BUILDS if p.exists()), None)
    if real:                                                                    # 실제로 빌드된 배지 시험 앱
        first.write_bytes(real.read_bytes())
        got = companion(console.run("status"))
        assert got["status"] == "ok" and got["size"] == real.stat().st_size


def test_companion_and_badge_data_untouched_by_every_operation(console):
    """목록 읽기·권장 켜기·손보기·모두 끄기·세이브 백업 어느 것도 배지 시험 앱이나 배지 extdata를 만들거나 바꾸지 않는다."""
    def badge_side() -> dict[str, str]:
        found = {}
        for base in (console.sd / "3ds", console.sd / "Nintendo 3DS"):
            for p in sorted(base.rglob("*")) if base.exists() else []:
                if p.is_file():
                    found[p.relative_to(console.sd).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
        return found

    console.install_all_titles()
    commands = [("status",), ("recommended",), ("repair",), ("remove-all",), ("recommended",), ("remove-all", "titles")]
    for command in commands:                                                    # 처음: 둘 다 없음 → 계속 없어야 한다
        console.run(*command, check=False)
        assert badge_side() == {}, command
    app = console.sd / "3ds" / "k3ee-badge.3dsx"
    app.parent.mkdir(parents=True)
    app.write_bytes(fake_3dsx(BADGE_TITLE))
    ext = console.sd / BADGE_EXT
    ext.mkdir(parents=True)
    (ext / "00000001").write_bytes(bytes(range(256)) * 64)
    (ext / "00000002").write_bytes(b"\x01" * 4096)
    (console.sd / "3ds" / "k3ee" / "badge-backup").mkdir(parents=True)
    (console.sd / "3ds" / "k3ee" / "badge-backup" / "done.txt").write_text("k3ee badge backup\n")
    before = badge_side()
    console.install_all_titles()
    for command in commands:
        result = console.run(*command, check=False)
        assert "ERROR: AddressSanitizer" not in result.out
        assert badge_side() == before, command
        assert companion(console.run("status"))["status"] == "ok"
    console.set_title(PLAZA, 5120)
    (console.db / "save" / "system" / PLAZA_SAVE).mkdir(parents=True)
    (console.db / "save" / "system" / PLAZA_SAVE / "meet.dat").write_bytes(b"meet")
    (console.db / "save" / "extdata" / PLAZA_EXT).mkdir(parents=True)
    (console.db / "save" / "extdata" / PLAZA_EXT / "meet_ext0.dat").write_bytes(b"ext")
    console.run("savebackup", "plaza")                                          # 세이브 백업은 그대로 되고 배지 쪽은 그대로
    assert badge_side() == before


# ── 설치형(CIA) 실행: 선언하지 않은 권한이 필요한 일은 거절(core/runmode.c, docs/MANAGER.md 10절) ─────────────
INSTALLED = ("--installed",)


def db_tree(console: Console) -> dict[str, str]:
    return {p.relative_to(console.db).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(console.db.rglob("*")) if p.is_file()}


def test_installed_mode_refuses_title_changes_and_save_reading(plaza_console):
    console = plaza_console
    before_db = db_tree(console)
    for args in [("cia", "plaza"), ("cia", "plaza", "rollback"), ("recommended",), ("savebackup", "plaza")]:
        result = console.run(*args, options=INSTALLED, check=False)
        assert result.rc == 1 and "설치형" in result.error and "k3ee.3dsx" in result.error, (args, result.out)
        assert db_tree(console) == before_db, args                             # 타이틀이 생기거나 지워지지 않았다
    assert "다른 소프트의 세이브 읽기" in console.run("savebackup", "plaza", options=INSTALLED, check=False).error
    assert "타이틀 설치·삭제" in console.run("cia", "plaza", options=INSTALLED, check=False).error
    assert not (console.sd / "k3ee" / "save-backup").exists()
    status = console.run("status", options=INSTALLED)                         # 목록 읽기는 된다
    assert status.cias["plaza"]["status"] == "off"


def test_installed_mode_still_switches_sd_patches_when_titles_are_there(console):
    console.install_all_titles()
    titles = db_tree(console)
    result = console.run("enable", "theme-shop", options=INSTALLED)           # 필요한 타이틀이 이미 있으면 SD 패치만 쓴다
    assert result.features["theme-shop"]["status"] == "on"
    other = Console(console.host, console.package, console.sd.parent / "plain")
    other.install_all_titles()
    other.run("enable", "theme-shop")
    assert console.tree() == other.tree()                                     # 3dsx로 한 것과 같은 파일
    result = console.run("remove-all", "titles", options=INSTALLED, check=False)
    assert db_tree(console) == titles                                         # 타이틀 삭제는 거절, 설치된 것은 그대로
    assert result.rc == 1 and "설치형" in result.error
    console.run("remove-all", options=INSTALLED)                              # 패치만 끄기는 된다
    assert console.code("000400300000A902") is None
