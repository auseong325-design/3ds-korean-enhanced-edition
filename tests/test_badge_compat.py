"""배지 뽑기 센터(설치된 미국판)와 BadgeCade의 RomFS 공존(k3ee/badge_compat.py, docs/TESTING.md T63 7번).

- studio-stamp가 받는 모델 파일(region_USA 쪽)은 그쪽 것이 있으면 그것을 쓴다(양보). 그쪽이 지우면 우리 파일을 다시 둔다.
- old-helpdesk 고침이 우리 앱 문구(USen/Center.sarc)까지 지우는 계기 파일(talkpic/intro01)은 올리지 않는다.
"""

from __future__ import annotations

from pathlib import Path

from k3ee.badge_compat import DETECT, SEAL, StudioStamp
from k3ee.badge_installed import BADGECADE_CLEANUP_TRIGGER
from k3ee.deploy import Deployer
from k3ee.titles import lookup

TID = lookup("Nintendo Badge Arcade", "usa", "eshop-app").upper()
OTHER = "romfs/region_USA/talkpic/desk.sarc.szs"


def _setup(tmp_path: Path):
    dist = tmp_path / "dist" / TID
    for rel, data in ((SEAL, b"korean seal"), (OTHER, b"korean talk picture")):
        (dist / rel).parent.mkdir(parents=True, exist_ok=True)
        (dist / rel).write_bytes(data)
    sd = tmp_path / "sd" / "luma" / "titles"
    sd.mkdir(parents=True)
    return dist.parent, sd


def _studio_stamp(sd: Path, on: bool) -> None:
    """BadgeCade의 studio-stamp 켜기·끄기(그쪽 동작: 두 모델 파일을 받아 덮어쓰고, 끌 때 지운다)."""
    for rel in (SEAL, DETECT):
        path = sd / TID / rel
        if on:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"their studio stamp model")
        else:
            path.unlink()


def _deploy(tmp_path, dist, sd, tag) -> Deployer:
    d = Deployer(dist, sd, tmp_path / f"bak-{tag}", {}, companions={TID: [StudioStamp(Path())]})
    d.deploy_title(TID)
    return d


def _read(sd, rel) -> bytes:
    return (sd / TID / rel).read_bytes()


def test_their_model_is_used_when_they_came_first(tmp_path):
    dist, sd = _setup(tmp_path)
    _studio_stamp(sd, True)
    d = _deploy(tmp_path, dist, sd, "1")
    assert not d.report.conflicts
    assert _read(sd, SEAL) == b"their studio stamp model" and _read(sd, OTHER) == b"korean talk picture"

    _studio_stamp(sd, False)                       # 그쪽이 끄면 우리 파일을 다시 둔다
    d = _deploy(tmp_path, dist, sd, "2")
    assert not d.report.conflicts and _read(sd, SEAL) == b"korean seal"


def test_their_model_written_over_ours_is_kept_and_left_on_removal(tmp_path):
    dist, sd = _setup(tmp_path)
    _deploy(tmp_path, dist, sd, "1")
    assert _read(sd, SEAL) == b"korean seal"
    _studio_stamp(sd, True)                        # 그쪽이 우리 파일 위에 받았다
    d = _deploy(tmp_path, dist, sd, "2")
    assert not d.report.conflicts and not d.report.written
    assert _read(sd, SEAL) == b"their studio stamp model"

    removal = Deployer(dist, sd, tmp_path / "bak-3", {}, companions={TID: [StudioStamp(Path())]})
    removal.remove_title(TID)
    assert not removal.report.conflicts
    assert _read(sd, SEAL) == b"their studio stamp model" and _read(sd, DETECT) == b"their studio stamp model"
    assert not (sd / TID / OTHER).exists()


def test_without_their_fix_a_foreign_model_is_still_a_conflict(tmp_path):
    """그쪽 고침이 없는데 모르는 파일이 그 자리에 있으면 예전처럼 충돌로 알린다(양보는 그쪽이 있을 때만)."""
    dist, sd = _setup(tmp_path)
    (sd / TID / SEAL).parent.mkdir(parents=True)
    (sd / TID / SEAL).write_bytes(b"someone else's model")
    d = _deploy(tmp_path, dist, sd, "1")
    assert any(SEAL in c for c in d.report.conflicts)
    assert _read(sd, SEAL) == b"someone else's model"


def _module_block(package: Path, name: str) -> list[str]:
    lines = (package / "index.txt").read_text(encoding="utf-8").splitlines()
    start = lines.index(next(line for line in lines if line.startswith(f"M {name} ")))
    block = []
    for line in lines[start + 1:]:
        if line[0] in "MEC":
            break
        block.append(line)
    return block


def test_tool_package_yields_the_model_and_leaves_out_the_cleanup_trigger(tool_package, release_package):
    block = _module_block(tool_package, "badge-arcade-installed")
    assert f"x {DETECT} {StudioStamp.name}" in block
    assert f"h {SEAL}" in block
    files = [line.split(" ", 3)[3] for line in block if line.startswith("F ")]
    assert SEAL in files and "romfs/message/rom/USen/Center.sarc" in files
    assert BADGECADE_CLEANUP_TRIGGER.startswith("region_USA/") and "romfs/" + BADGECADE_CLEANUP_TRIGGER not in files
    release = (release_package / "index.txt").read_text(encoding="utf-8").splitlines()
    assert not any(line.startswith(("x ", "h ", "a ")) for line in release)


def test_installed_intro_pictures_are_reachable_without_old_helpdesk_trigger(tool_package):
    from xml.etree import ElementTree
    from k3ee import sarc
    from k3ee.badge_pics import _talk_archive, _decode_talkpic
    from k3ee.build import find_extracted
    from k3ee.titles import lookup

    us = find_extracted(lookup("Nintendo Badge Arcade", "usa", "eshop-update"), 5136) / "romfs/region_USA"
    region = tool_package / "files/badge-arcade-installed/romfs/region_USA"
    assert not (region / "talkpic/intro01.sarc.szs").exists()
    old = _talk_archive(us, "intro01")
    packed = (region / "talkpic/hallad.sarc.szs").read_bytes()
    assert int.from_bytes(packed[8:12], "big") == 0x80
    raw = sarc.yaz0_decompress(packed)
    assert all(pos % 128 == 0 for pos in sarc.file_starts(raw).values())
    files = sarc.read(raw)
    keys = {"TpOb_Intro01_Home00_320x240", "TpOb_Intro01_Arrow00info_320x240", "TpOb_Intro01_Price02_256x154"}
    assert len(files["talkpic/hallad/k3free"]) == 256 * 256
    assert set(files) == set(_talk_archive(us, "hallad")) | {"talkpic/hallad/" + k for k in keys | {"k3free"}}
    for name in ("TalkPic.xml", "TalkPic_Rom.xml"):
        rel = "xml/talkpic/" + name
        expected = ElementTree.parse(us / rel)
        xml = (region / rel).read_text("utf8")
        for item in expected.iter("TalkPic"):
            key = item.get("Key")
            if key in keys:
                member = "talkpic/hallad/" + key
                src = old[item.get("Path")]
                assert len(files[member]) == len(src) and files[member] != src
                item.set("Arc", "hallad")
                item.set("Path", member)
                assert _decode_talkpic(xml, files, key).size == (int(item.get("Width")), int(item.get("Height")))
        assert ElementTree.tostring(expected.getroot()) == ElementTree.tostring(ElementTree.fromstring(xml))
