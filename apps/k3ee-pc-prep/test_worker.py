"""Regression cases for PC staging that the on-device manager tests cannot cover."""
import struct
from pathlib import Path

import pytest

import worker
from k3ee.plaza_cia import set_content, write_cia


def cia(tmp: Path, name: str, *, version: int = 12, payload: bytes = b"content") -> worker.Export:
    title = "0004000E00000000"
    ticket = bytearray(0x350)
    ticket[0x1DC:0x1E4] = bytes.fromhex(title)
    tmd = bytearray(0xB34)
    tmd[0x18C:0x194] = bytes.fromhex(title)
    struct.pack_into(">HH", tmd, 0x1DC, version, 1)
    struct.pack_into(">HH", tmd, 0x204, 0, 1)
    data = tmp / "content.bin"
    data.write_bytes(payload)
    set_content(tmd, 0, data)
    out = tmp / name
    write_cia(out, bytes(0xA00), bytes(ticket), bytes(tmd), {0: data})
    return worker.Export(out, "cias/k3ee-test", "시험", title, version, worker.digest(out))


def test_cia_hash_verification_rejects_changed_content(tmp_path):
    item = cia(tmp_path, "update.cia")
    assert worker.identify(item.source, verify_plain=True) == (item.title, item.version)
    with item.source.open("r+b") as stream:
        stream.seek(-1, 2)
        stream.write(b"!")
    with pytest.raises(ValueError, match="콘텐츠 해시"):
        worker.identify(item.source, verify_plain=True)


def test_export_is_idempotent_and_refuses_competing_versions(tmp_path):
    item = cia(tmp_path, "update.cia")
    root = tmp_path / "가상 SD"
    root.mkdir()
    assert worker.export_files(root, [item]) == 1
    target = root / item.folder / item.source.name
    assert worker.digest(target) == item.sha256
    assert worker.export_files(root, [item]) == 0
    newer = cia(tmp_path, "different-name.cia", version=13)
    with pytest.raises(ValueError, match="같은 타이틀"):
        worker.export_files(root, [newer])
    assert list(target.parent.iterdir()) == [target]
    assert worker.digest(target) == item.sha256


def test_failed_readback_does_not_publish_cia(tmp_path):
    item = cia(tmp_path, "update.cia")
    root = tmp_path / "sd"
    root.mkdir()
    item.source.write_bytes(b"changed since the validation")
    with pytest.raises(OSError, match="SHA-256"):
        worker.export_files(root, [item])
    assert not list(root.iterdir())


def test_rebuilt_cia_must_match_manager_known_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "BUILD", tmp_path)
    reference = cia(tmp_path, "known.cia")
    rebuilt = cia(tmp_path, "new.cia", payload=b"different content")
    install = {"build_path": reference.source.name, "title_id": reference.title,
               "sd_dir": reference.folder, "label": reference.label}
    with pytest.raises(ValueError, match="관리 앱의 등록 빌드와 다릅니다"):
        worker.known_builds({"install": [install]}, {rebuilt.title: rebuilt.source})


def test_cdn_selection_only_includes_selected_apps_and_deduplicates_shared_titles():
    account = worker.cdn_selection(["account"])
    miiverse = worker.cdn_selection(["miiverse"])
    together = worker.cdn_selection(["account", "miiverse"])
    assert together.keys() == account.keys() | miiverse.keys()
    shared = account.keys() & miiverse.keys()
    assert shared
    assert all(len(together[key]) == 2 for key in shared)
    assert worker.cdn_selection(["zone"]).keys().isdisjoint(together)


def test_missing_cdn_uses_an_isolated_download_directory(tmp_path, monkeypatch):
    from scripts import fetch_nus

    options = ["mcopy"]
    title = next(iter(worker.cdn_selection(options)))
    expected = tmp_path / "download/nus" / f"{title}_v2049"
    cached = []

    def get_cache(root, title_id, version):
        return (expected, 2049) if root != worker.paths.DUMPS and cached else None

    def fetch(title_id, version, *, extract, force):
        assert title_id == title
        assert fetch_nus.DUMPS == tmp_path / "download"
        assert not (extract or force)
        cached.append(title_id)
        return True

    monkeypatch.setattr(worker, "cdn_cache", get_cache)
    monkeypatch.setattr(fetch_nus, "fetch", fetch)
    monkeypatch.setattr(fetch_nus, "DUMPS", fetch_nus.DUMPS)
    assert worker.official_sources(tmp_path, options, download=True) == {title: (expected, 2049)}
    assert cached == [title]
