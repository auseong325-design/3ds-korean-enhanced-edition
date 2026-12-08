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


# ── 우리 code.ips가 있어야 RomFS를 읽는 타이틀(전자 설명서 뷰어, docs/TESTING.md T64) ──

def test_romfs_is_held_back_when_the_code_patch_cannot_go_in(tmp_path):
    original, code, dist, sd = _setup(tmp_path)
    clash = bytearray(original); clash[40:44] = b"XXXX"
    (sd / "T").mkdir()
    (sd / "T" / "code.ips").write_bytes(make_ips(original, bytes(clash)))

    d = Deployer(dist, sd, tmp_path / "bak", {"T": code}, romfs_needs_code={"t"})
    d.deploy_title("T")
    assert not (sd / "T" / "romfs").exists()
    assert any("romfs" in c and "Luma" in c for c in d.report.conflicts), d.report.conflicts

    # 같은 상황이라도 순정으로 LayeredFS가 걸리는 타이틀은 예전처럼 RomFS를 올린다
    d = Deployer(dist, sd, tmp_path / "bak2", {"T": code})
    d.deploy_title("T")
    assert (sd / "T" / "romfs" / "a.bin").read_bytes() == b"ours-a"


def test_romfs_put_earlier_is_taken_out_when_the_code_patch_later_conflicts(tmp_path):
    original, code, dist, sd = _setup(tmp_path)
    Deployer(dist, sd, tmp_path / "bak", {"T": code}, romfs_needs_code={"T"}).deploy_title("T")
    assert (sd / "T" / "romfs" / "a.bin").exists()
    clash = bytearray(original); clash[40:44] = b"XXXX"
    (sd / "T" / "code.ips").write_bytes(make_ips(original, bytes(clash)))   # 다른 프로젝트가 같은 자리를 다르게 고친 파일로 덮음

    d = Deployer(dist, sd, tmp_path / "bak2", {"T": code}, romfs_needs_code={"T"})
    d.deploy_title("T")
    assert not (sd / "T" / "romfs").exists()


def test_remove_keeps_the_code_patch_while_foreign_romfs_files_remain(tmp_path):
    original, code, dist, sd = _setup(tmp_path)
    Deployer(dist, sd, tmp_path / "bak", {"T": code}, romfs_needs_code={"T"}).deploy_title("T")
    ours = (sd / "T" / "code.ips").read_bytes()
    (sd / "T" / "romfs" / "theirs.bin").write_bytes(b"left by someone else")

    for dry in (True, False):
        d = Deployer(dist, sd, tmp_path / f"bak-{dry}", {"T": code}, romfs_needs_code={"T"}, dry_run=dry)
        d.remove_title("T")
        assert any("code.ips" in c and "Luma" in c for c in d.report.conflicts), d.report.conflicts
    assert (sd / "T" / "code.ips").read_bytes() == ours
    assert not (sd / "T" / "romfs" / "a.bin").exists()

    # 그 파일을 치우고 다시 되돌리면 모두 빠진다
    (sd / "T" / "romfs" / "theirs.bin").unlink()
    d = Deployer(dist, sd, tmp_path / "bak3", {"T": code}, romfs_needs_code={"T"})
    d.remove_title("T")
    assert not d.report.conflicts and not (sd / "T").exists()


def test_order_follows_which_side_depends_on_the_other(tmp_path):
    """우리 code.ips가 있어야 RomFS를 읽는 타이틀(전자 설명서 뷰어)은 code.ips를 먼저 넣고 맨 나중에 뺀다(romfs만 남지 않게).
    그 밖의 타이틀은 거꾸로: 코드가 우리 교체 파일을 읽는 앱(미버스·NNID 설정의 글꼴, 배지 뽑기 센터의 KRko)에 코드만 남지 않게."""
    original, code, dist, sd = _setup(tmp_path)
    d = Deployer(dist, sd, tmp_path / "bak", {"T": code})
    d.deploy_title("T")
    assert d.report.written == ["T/romfs/a.bin", "T/code.ips"]
    d = Deployer(dist, sd, tmp_path / "bak2", {"T": code})
    d.remove_title("T")
    assert d.report.removed == ["T/code.ips", "T/romfs/a.bin"]
    assert not (sd / "T").exists()

    d = Deployer(dist, sd, tmp_path / "bak3", {"T": code}, romfs_needs_code={"T"})
    d.deploy_title("T")
    assert d.report.written == ["T/code.ips", "T/romfs/a.bin"]
    d = Deployer(dist, sd, tmp_path / "bak4", {"T": code}, romfs_needs_code={"T"})
    d.remove_title("T")
    assert d.report.removed == ["T/romfs/a.bin", "T/code.ips"]


def test_a_merged_foreign_patch_comes_back_right_after_ours_is_taken_out(tmp_path):
    """병합해 둔 다른 프로젝트(Nimbus 등)의 code.ips는 우리 병합본을 빼자마자 되돌린다(빠진 채로 있는 틈을 줄인다)."""
    original, code, dist, sd = _setup(tmp_path)
    theirs = bytearray(original); theirs[4:8] = b"THEM"
    foreign = make_ips(original, bytes(theirs))
    (sd / "T").mkdir()
    (sd / "T" / "code.ips").write_bytes(foreign)
    Deployer(dist, sd, tmp_path / "bak", {"T": code}).deploy_title("T")
    d = Deployer(dist, sd, tmp_path / "bak2", {"T": code})
    events: list[str] = []
    d.report.removed = _Log(events, "지움")
    d.report.written = _Log(events, "씀")
    d.remove_title("T")
    assert events == ["지움 T/code.ips", "씀 T/code.ips (보관해 둔 원래 파일로 되돌림)", "지움 T/romfs/a.bin"]
    assert (sd / "T" / "code.ips").read_bytes() == foreign


class _Log(list):
    """보고 목록에 더해지는 차례를 함께 적는다."""

    def __init__(self, events: list[str], tag: str):
        super().__init__()
        self.events, self.tag = events, tag

    def append(self, item):
        self.events.append(f"{self.tag} {item}")
        super().append(item)