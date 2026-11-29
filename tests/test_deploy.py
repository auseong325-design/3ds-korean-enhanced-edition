"""SD 배포 도구: 다른 프로젝트 IPS 보관·병합, 겹침 보고, 되돌리기."""

from pathlib import Path

from k3ee.deploy import BASE_SUFFIX, MANIFEST, Deployer
from k3ee.ips import apply_ips, make_ips


def _setup(tmp_path: Path):
    original = bytes(64)
    code = tmp_path / "code.bin"
    code.write_bytes(original)
    dist = tmp_path / "dist" / "titles" / "T"
    dist.mkdir(parents=True)
    ours = bytearray(original); ours[40:44] = b"OURS"
    (dist / "code.ips").write_bytes(make_ips(original, bytes(ours)))
    (dist / "romfs").mkdir()
    (dist / "romfs" / "a.bin").write_bytes(b"ours-a")
    sd_titles = tmp_path / "sd" / "luma" / "titles"
    sd_titles.mkdir(parents=True)
    return original, code, dist.parent, sd_titles


def test_deploy_merges_foreign_ips_and_reverts(tmp_path):
    original, code, dist, sd = _setup(tmp_path)
    theirs = bytearray(original); theirs[4:8] = b"THEM"
    foreign = make_ips(original, bytes(theirs))
    (sd / "T").mkdir()
    (sd / "T" / "code.ips").write_bytes(foreign)

    d = Deployer(dist, sd, tmp_path / "bak", {"T": code})
    d.deploy_title("T")
    result = apply_ips(original, (sd / "T" / "code.ips").read_bytes())
    assert result[4:8] == b"THEM" and result[40:44] == b"OURS"
    assert (sd / "T" / ("code.ips" + BASE_SUFFIX)).read_bytes() == foreign
    assert (sd / "T" / "romfs" / "a.bin").read_bytes() == b"ours-a"
    assert (sd / "T" / MANIFEST).exists()
    assert (tmp_path / "bak" / "luma" / "titles" / "T" / "code.ips").read_bytes() == foreign

    # 두 번째 실행은 바뀌는 것이 없다
    d2 = Deployer(dist, sd, tmp_path / "bak2", {"T": code})
    d2.deploy_title("T")
    assert not d2.report.written and not d2.report.conflicts

    Deployer(dist, sd, tmp_path / "bak3", {"T": code}).remove_title("T")
    assert (sd / "T" / "code.ips").read_bytes() == foreign
    assert not (sd / "T" / "romfs").exists() and not (sd / "T" / MANIFEST).exists()


def test_deploy_reports_foreign_romfs_and_conflicting_ips(tmp_path):
    original, code, dist, sd = _setup(tmp_path)
    clash = bytearray(original); clash[40:44] = b"XXXX"
    (sd / "T" / "romfs").mkdir(parents=True)
    (sd / "T" / "code.ips").write_bytes(make_ips(original, bytes(clash)))
    (sd / "T" / "romfs" / "a.bin").write_bytes(b"someone-else")

    d = Deployer(dist, sd, tmp_path / "bak", {"T": code})
    d.deploy_title("T")
    assert len(d.report.conflicts) == 2
    assert (sd / "T" / "romfs" / "a.bin").read_bytes() == b"someone-else"


def test_dry_run_changes_nothing(tmp_path):
    original, code, dist, sd = _setup(tmp_path)
    d = Deployer(dist, sd, tmp_path / "bak", {"T": code}, dry_run=True)
    d.deploy_title("T")
    assert d.report.written and not (sd / "T").exists()


def _merged_with(tmp_path, tag: bytes):
    """남의 IPS(4~8바이트를 tag로)를 두고 병합까지 마친 상태."""
    original, code, dist, sd = _setup(tmp_path)
    theirs = bytearray(original); theirs[4:8] = tag
    foreign = make_ips(original, bytes(theirs))
    (sd / "T").mkdir()
    (sd / "T" / "code.ips").write_bytes(foreign)
    Deployer(dist, sd, tmp_path / "bak", {"T": code}).deploy_title("T")
    return original, code, dist, sd, foreign


def test_foreign_update_after_merge_becomes_the_new_base(tmp_path):
    original, code, dist, sd, old = _merged_with(tmp_path, b"OLD1")
    newer = bytearray(original); newer[4:10] = b"NEWER2"
    update = make_ips(original, bytes(newer))
    (sd / "T" / "code.ips").write_bytes(update)          # 상대 프로젝트의 업데이트가 병합본을 덮어씀

    d = Deployer(dist, sd, tmp_path / "bak2", {"T": code})
    d.deploy_title("T")
    result = apply_ips(original, (sd / "T" / "code.ips").read_bytes())
    assert result[4:10] == b"NEWER2" and result[40:44] == b"OURS" and not d.report.conflicts
    assert (sd / "T" / ("code.ips" + BASE_SUFFIX)).read_bytes() == update
    assert (tmp_path / "bak2" / "luma" / "titles" / "T" / ("code.ips" + BASE_SUFFIX)).read_bytes() == old

    Deployer(dist, sd, tmp_path / "bak3", {"T": code}).remove_title("T")
    assert (sd / "T" / "code.ips").read_bytes() == update


def test_foreign_removal_after_merge_is_not_resurrected(tmp_path):
    original, code, dist, sd, old = _merged_with(tmp_path, b"GONE")
    (sd / "T" / "code.ips").unlink()                     # 상대 프로젝트를 제거하면서 code.ips를 지움

    d = Deployer(dist, sd, tmp_path / "bak2", {"T": code})
    d.deploy_title("T")
    result = apply_ips(original, (sd / "T" / "code.ips").read_bytes())
    assert result[4:8] == original[4:8] and result[40:44] == b"OURS"
    assert not (sd / "T" / ("code.ips" + BASE_SUFFIX)).exists()

    Deployer(dist, sd, tmp_path / "bak3", {"T": code}).remove_title("T")
    assert not (sd / "T").exists()


def test_remove_leaves_a_foreign_file_written_after_the_merge(tmp_path):
    original, code, dist, sd, old = _merged_with(tmp_path, b"OLD1")
    newer = bytearray(original); newer[4:8] = b"NEW2"
    update = make_ips(original, bytes(newer))
    (sd / "T" / "code.ips").write_bytes(update)

    Deployer(dist, sd, tmp_path / "bak2", {"T": code}).remove_title("T")
    assert (sd / "T" / "code.ips").read_bytes() == update
    assert not (sd / "T" / ("code.ips" + BASE_SUFFIX)).exists() and not (sd / "T" / MANIFEST).exists()
