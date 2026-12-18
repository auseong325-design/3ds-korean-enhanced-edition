"""공개용 묶음(k3ee/release.py): 도구 빌드 확인, 팩 고르기, 안내서 기능표, 묶음 구성."""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile

import pytest

from k3ee import release
from k3ee.build import BuildError
from k3ee.pack import TARGET
from k3ee.package import tool_forges
from k3ee.paths import BUILD, CONFIGS
from k3ee.titles import lookup

PACKS = BUILD / "tool-rs" / "packs"


def _config() -> dict:
    return json.loads((CONFIGS / "features.json").read_text(encoding="utf-8"))


def _packs() -> dict:
    if not PACKS.is_dir():
        pytest.skip("팩 폴더(workspace/build/tool-rs/packs) 없음")
    return release.select_packs(_config(), PACKS)


def _fake_tool(folder, tool_package, index: bytes, tail: bytes = release.NUS_URL + release.SEED_URL):
    pkg = folder / "romfs" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "index.txt").write_bytes(index)
    shutil.copytree(tool_package / "deltas", pkg / "deltas")
    icon = tool_package / "files" / "home-menu" / "romfs" / release.THEME_ICON
    payload = b"".join(path.read_bytes() for path in (pkg / "deltas").rglob("*.k3k"))
    (folder / "k3ee.3dsx").write_bytes(b"3DSX" + index + tail + icon.read_bytes() + payload)
    return folder


def test_release_packs_are_the_release_forge_items_and_their_undo_packs():
    chosen = _packs()
    wanted = set()
    for forge in tool_forges(_config(), dev=False):
        for item in forge["items"]:
            wanted.add((item["title_id"].upper(), item["version"], False))
            if "official" in item:
                wanted.add((item["title_id"].upper(), item["official"], True))
    assert set(chosen) == wanted
    # 정발 버전 0으로 되돌리는 추가 콘텐츠의 되돌리기 팩도 든다(예전 판정은 0을 ｢없음｣으로 봐서 빠뜨렸다)
    assert any(undo and version == 0 for _tid, version, undo in chosen)
    dev_only = {item["title_id"].upper() for forge in _config()["release"]["forges"] if forge.get("development_only")
                for item in forge["items"]}
    assert not dev_only & {tid for tid, _v, _u in chosen}


def _restore_dir():
    built = max(BUILD.glob("plaza-packs-*/report.json"), default=None)
    if built is None:
        pytest.skip("복원 팩 원본(workspace/build/plaza-packs-*) 없음")
    return built.parent


def test_restore_bundle_packs_never_read_the_installed_korean_titles():
    """실기 FS는 설치된 SD 타이틀의 RomFS를 열어 주지 않을 수 있다(D9004676, TESTING T77·T109).
    기본 묶음의 팩은 정발 업데이트·추가 콘텐츠를 읽으므로(작다), 그런 본체를 위한 복원 팩 묶음은 그것을 읽지 않아야 한다(T110)."""
    chosen = _packs()
    plaza = next(forge for forge in tool_forges(_config(), dev=False) if forge["id"] == "plaza")
    korean = {int(item["title_id"], 16) for item in plaza["items"]}
    materials = {int(material["title_id"], 16) for material in plaza["materials"]}
    restore = release.select_restore_packs(_config(), PACKS, _restore_dir())
    basic_names = {f"k3ee/packs/{path.name}" for path, _info in chosen.values()}
    assert len(restore) == 3 and not set(restore) & basic_names
    assert all(name.startswith("k3ee/packs/restore-plaza-") and name.endswith(".k3k") for name in restore)
    by_key = {(f"{info.tid:016X}", info.version, info.undo): info for _path, info in restore.values()}
    reads_stock = []
    for item in plaza["items"]:
        tid = item["title_id"].upper()
        basic_install, basic_undo = chosen[(tid, item["version"], False)][1], chosen[(tid, item["official"], True)][1]
        undo = by_key[(tid, item["official"], True)]
        assert undo.sources == [], "정발 복원 팩은 팩만으로 정발 CIA를 만든다"
        # 읽을 수 있는 본체(에뮬레이터)에서는 설치본이 정발판인지 표본으로 가린다
        assert any(source == TARGET for source, *_ in undo.probes)
        assert (undo.output_size, undo.output_sha) == (basic_undo.output_size, basic_undo.output_sha)
        assert {source[0] for source in basic_undo.sources} == {int(tid, 16)}       # 기본 되돌리기 팩은 설치본을 읽는다
        install = by_key.get((tid, item["version"], False), basic_install)          # 기본 팩이 이미 설치본을 읽지 않으면 다시 싣지 않는다
        assert {source[0] for source in install.sources} <= materials
        assert not {source[0] for source in install.sources} & korean
        assert (install.output_size, install.output_sha) == (basic_install.output_size, basic_install.output_sha)
        reads_stock.append(bool({source[0] for source in basic_install.sources} & korean))
    assert any(reads_stock)


def test_restore_bundle_is_a_separate_zip_that_lands_beside_the_basic_packs(tmp_path):
    _packs()
    restore_dir = _restore_dir()
    base = tmp_path / "k3ee-test.zip"
    base.write_bytes(b"")
    summary = {"build": "test", "zip": base}
    archive = release.build_restore_release(summary, PACKS, restore_dir)
    assert archive == tmp_path / "k3ee-test-restore.zip" and summary["restore_zip"] == archive
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == summary["restore_zip_sha256"]
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        assert names == set(summary["restore_files"]) | {release.RESTORE_SUMS}
        sums = dict(reversed(line.split(" *", 1)) for line in zf.read(release.RESTORE_SUMS).decode().splitlines())
        assert set(sums) == set(summary["restore_files"])
        for name, (size, sha) in summary["restore_files"].items():
            data = zf.read(name)
            assert len(data) == size and hashlib.sha256(data).hexdigest() == sha == sums[name]
            assert data == (restore_dir / name.removeprefix("k3ee/packs/restore-")).read_bytes()
    # 기본 팩 폴더를 복원 팩 원본으로 주면 넣을 것이 없다
    with pytest.raises(BuildError, match="넣을 팩이 없습니다"):
        release.select_restore_packs(_config(), PACKS, PACKS)
    # 설치된 정발판을 읽는 팩은 복원 팩이 될 수 없다
    with pytest.raises(BuildError, match="설치된 정발판을 읽습니다"):
        release.select_restore_packs(_config(), restore_dir, PACKS)

def test_guide_table_lists_every_release_feature_and_needed_title(tool_package):
    config = _config()
    index = (tool_package / "index.txt").read_text(encoding="utf-8")
    table = release.feature_table(config, index, {key: info for key, (_path, info) in _packs().items()})
    for feature in release.release_features(config):
        assert f"■ {feature['label']}" in table
    for forge in tool_forges(config, dev=False):
        assert f"■ {forge['label']} [만들어 설치]" in table
        for material in forge["materials"]:
            assert material["title_id"].upper() in table
        if forge["id"] == "plaza":
            section = table.split(f"■ {forge['label']} [만들어 설치]")[1].split("■")[0]
            supply = next(line for line in section.splitlines() if "직접 준비" in line)
            # 정발 업데이트는 따로 준비하는 것이 아니라 설치된 것을 읽는다(읽히지 않는 본체는 복원 팩 묶음, TESTING T110)
            assert "한국판" not in supply and "일본판 광장 업데이트" in supply and "v14464" in supply
            reads = next(line for line in section.splitlines() if "설치된 것을 읽음" in line)
            assert "한국판 업데이트" in reads and "v9216" in reads and "｢광장 복원 팩｣" in section
            assert "없던 항목은 제거" in section
    for tid, version in release.index_titles(index).items():      # 도구가 받는 시스템 타이틀
        assert f"{tid} v{version}" in table
    assert "포켓몬 전국도감 Pro (공용판) " + lookup("Pokédex 3D Pro", "jpn", "eshop-app") + " v1040" in table
    for feature in config["features"]:
        if feature.get("development_only"):
            assert f"■ {feature['label']}" not in table
    assert "{" not in table and "}" not in table


def test_check_tool_accepts_only_a_release_build(tmp_path, tool_package):
    index = (tool_package / "index.txt").read_bytes()
    config = _config()
    assert release.check_tool(_fake_tool(tmp_path / "ok", tool_package, index), config) == index.decode("utf-8")
    with pytest.raises(BuildError, match="서버 주소"):          # 시험용 주소로 빌드한 것
        release.check_tool(_fake_tool(tmp_path / "test-nus", tool_package, index, b""), config)
    for name, tail in [("seed", b""), ("ticket", release.SEED_URL + b"sdmc:/k3ee-test"),
                       ("panic", release.SEED_URL + "시험: 주 스레드에서 멈춤".encode())]:
        with pytest.raises(BuildError, match="시험 설정"):
            release.check_tool(_fake_tool(tmp_path / name, tool_package, index, release.NUS_URL + tail), config)
    with pytest.raises(BuildError, match="만들어 설치"):        # 개발용(--dev) 빌드
        release.check_tool(_fake_tool(tmp_path / "dev", tool_package, index + "C - swapdoodle-jpn-dlc 시험\n".encode()), config)
    stale = _fake_tool(tmp_path / "stale", tool_package, index)
    (stale / "romfs" / "pkg" / "index.txt").write_bytes(index + b"\n")
    with pytest.raises(BuildError, match="색인"):
        release.check_tool(stale, config)
    old = index.replace(b"\nD ", b"\nF ")
    with pytest.raises(BuildError, match="변경 팩 목록"):
        release.check_tool(_fake_tool(tmp_path / "full-archives", tool_package, old), config)


def test_bundle_is_an_sd_root_with_guide_notices_and_checksums(tmp_path, tool_package):
    _packs()
    tool = _fake_tool(tmp_path / "tool", tool_package, (tool_package / "index.txt").read_bytes())
    summary = release.build_release(tool, PACKS, tmp_path / "out")
    sd = summary["sd"]
    names = set(summary["files"])
    assert {"3ds/k3ee.3dsx", release.GUIDE, release.NOTICES, "k3ee/LICENSE.txt", "k3ee/SHA256SUMS.txt"} <= names
    assert {name for name in names if name.startswith("k3ee/packs/")} == {
        f"k3ee/packs/{path.name}" for path, _info in release.select_packs(_config(), PACKS).values()}
    assert all(name.startswith(("3ds/", "k3ee/")) or name == release.GUIDE for name in names)
    guide = (sd / release.GUIDE).read_text(encoding="utf-8-sig")
    assert "묶음: test" in guide and "■ 포켓몬 전국도감 Pro" in guide
    notices = (sd / release.NOTICES).read_text(encoding="utf-8-sig")
    assert "SIL OPEN FONT LICENSE Version 1.1" in notices and "Do Hyeon" in notices
    sums = dict(reversed(line.split(" *", 1)) for line in (sd / "k3ee" / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines())
    assert set(sums) == names - {"k3ee/SHA256SUMS.txt"}
    for name, sha in sums.items():
        assert hashlib.sha256((sd / name).read_bytes()).hexdigest() == sha
    with zipfile.ZipFile(summary["zip"]) as zf:
        assert set(zf.namelist()) == names
        assert zf.read("3ds/k3ee.3dsx") == (tool / "k3ee.3dsx").read_bytes()
