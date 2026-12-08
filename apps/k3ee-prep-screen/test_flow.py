"""Portable rollback uses the registered raw digest even for zero-padded dumps."""
import json
from pathlib import Path

import pytest

import flow


@pytest.mark.parametrize("pinned_match", [True, False])
def test_portable_rollback_checks_the_registered_dump(tmp_path, monkeypatch, pinned_match):
    entries = flow.worker.feature("plaza")["rollback"]
    supplied = []
    pinned = {}
    identities = {}
    for item in entries:
        title, version = item["title_id"], item["version"]
        source = tmp_path / f"{title}_v{version}.cia"
        content = source.stem.encode("ascii") + b"\0"
        source.write_bytes(content)
        pinned[source.stem] = flow.worker.digest(source) if pinned_match else "0" * 64
        identities[content] = (title, version)
        supplied.append(source)

    def identify(path: Path):
        return identities[path.read_bytes()]

    def no_key():
        raise ValueError("본체 키 필요")

    def invalid_repack(_path):
        pytest.fail("the padded reference dump should use its raw digest")

    manifest = tmp_path / "pc-rollback.json"
    manifest.write_text(json.dumps(pinned), encoding="utf-8")
    job = tmp_path / "job"
    job.mkdir()
    monkeypatch.setattr(flow, "PORTABLE", True)
    monkeypatch.setattr(flow, "ROLLBACK_INDEX", manifest)
    monkeypatch.setattr(flow.worker, "identify", identify)
    monkeypatch.setattr(flow.worker, "need_key", no_key)
    monkeypatch.setattr(flow.worker, "verify_cia", invalid_repack)
    if not pinned_match:
        with pytest.raises(ValueError, match="본체 키 필요"):
            flow.rollback_exports("plaza", supplied, job)
        return

    exports = flow.rollback_exports("plaza", list(reversed(supplied)), job)
    assert [(item.title, item.version) for item in exports] == [
        (entry["title_id"], entry["version"]) for entry in entries
    ]
    assert all(item.source.name == f"{item.title}_v{item.version}.cia" for item in exports)
    assert all(item.sha256 == flow.worker.digest(item.source) for item in exports)
