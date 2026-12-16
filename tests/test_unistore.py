import hashlib
import json
import zipfile

import pytest

from k3ee import unistore
from k3ee.build import BuildError
from k3ee.release import GUIDE, NOTICES
from k3ee.tool_cia import build_installed, tool_id
from k3ee.unistore import STORE_URL, build_unistore, store_data


def test_stable_url_and_pinned_download():
    first = store_data("20261215-085959", "v1")
    second = store_data("20261215-090000", "v2")
    assert first["storeInfo"]["url"] == second["storeInfo"]["url"] == STORE_URL
    assert second["storeInfo"]["revision"] == first["storeInfo"]["revision"] + 1
    entry, = second["storeContent"]
    assert entry["info"]["last_updated"] == "2026-12-15 at 00:00 (UTC)"
    get, extract, delete = entry["k3ee.3dsx"]
    assert get["file"].endswith("/download/v2/k3ee-20261215-090000.zip")
    assert get["output"] == extract["file"] == delete["file"]
    assert extract["output"] == "sdmc:/" and extract["input"] == ""
    assert delete["type"] == "deleteFile" and delete["file"].startswith("sdmc:/k3ee-uu-")
    assert ".cia" not in str(second)


@pytest.mark.parametrize("stamp,tag", [("20261215-184012", "../master"), ("20261401-123456", None), ("../", "v2")])
def test_invalid_release(stamp, tag):
    with pytest.raises(BuildError):
        store_data(stamp, tag)


@pytest.mark.parametrize("name", ["../temp", "3ds/tool.cia", "k3ee/theme.txt", "k3ee/packs/../../save.k3k"])
def test_no_unexpected_install_targets(tmp_path, name):
    stamp = "20261215-155500"
    path = tmp_path / f"k3ee-{stamp}.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for file in ("3ds/k3ee.3dsx", GUIDE, NOTICES, "k3ee/LICENSE.txt", "k3ee/SHA256SUMS.txt", "k3ee/packs/a.k3k", name):
            zf.writestr(file, b"x")
    with pytest.raises(BuildError, match="설치 경로"):
        build_unistore({"build": stamp, "zip": path, "zip_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}, tmp_path)


def test_distinct_local_tool_and_version(tmp_path):
    assert len(tool_id()) == 16  # 등록된 모든 타이틀과 중복 검사
    for invalid in (0, 65536):
        with pytest.raises(ValueError):
            build_installed(tmp_path, invalid)


@pytest.mark.parametrize("cia", [True, False])
def test_split_only_reuses_identical_packs(tmp_path, monkeypatch, cia):
    monkeypatch.setattr(unistore, "CONFIGS", tmp_path)
    stamp = "20261216-161959"
    packs = {"k3ee/packs/a.k3k": b"install", "k3ee/packs/undo.k3k": b"undo"}
    common = {GUIDE: b"guide", NOTICES: b"notices", "k3ee/LICENSE.txt": b"license"}
    base = {**common, "3ds/k3ee.3dsx": b"tool"}
    installed = {**common, unistore.cia_path(stamp): b"cia"}
    baseline = tmp_path / "unistore-rc4-packs.json"
    baseline.write_text(json.dumps({k: hashlib.sha256(v).hexdigest() for k, v in packs.items()}))

    def bundle(name, files):
        path = tmp_path / name
        with zipfile.ZipFile(path, "w") as z:
            for key, data in files.items():
                z.writestr(key, data)
        return path

    summary = {"build": stamp, "zip": bundle("old.zip", base | packs)}
    if cia:
        summary["cia_zip"] = bundle("old-cia.zip", installed | packs)
    assert unistore._split_archives(summary, set(packs))
    entry = store_data(stamp, "v5", cia=cia, split=True)["storeContent"][0]
    expected = {"빠른 업데이트.3dsx": base, "광장 팩만": packs}
    if cia:
        expected["빠른 업데이트.cia"] = installed
    else:
        assert "빠른 업데이트.cia" not in entry
    for key, files in expected.items():
        get, extract, clean, *rest = entry[key]
        assert get["output"] == extract["file"] == clean["file"]
        assert extract["output"] == "sdmc:/" and "/download/v5/" in get["file"]
        if key.endswith(".cia"):
            assert rest == entry["k3ee.cia"][3:]
        else:
            assert not rest
        with zipfile.ZipFile(tmp_path / get["file"].split("/")[-1]) as z:
            sums, = set(z.namelist()) - files.keys()
            assert sums.startswith("k3ee/SHA256SUMS")
            assert {k: z.read(k) for k in files} == files
            assert z.read(sums).decode().splitlines() == [
                f"{hashlib.sha256(files[k]).hexdigest()} *{k}" for k in sorted(files)]
    changed = packs | {"k3ee/packs/undo.k3k": b"UNDO"}
    if cia:
        summary["cia_zip"] = bundle("wrong.zip", installed | changed)
        with pytest.raises(BuildError, match="광장 팩"):
            unistore._split_archives(summary, set(packs))
    summary["zip"] = bundle("changed.zip", base | changed)
    assert not unistore._split_archives(summary, set(packs))
    assert not unistore._split_archives(summary, {"k3ee/packs/a.k3k"})
    if cia:
        summary["cia_zip"] = bundle("outdated.zip", installed | packs)
        with pytest.raises(BuildError, match="광장 팩"):
            unistore._split_archives(summary, set(packs))
