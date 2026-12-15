import hashlib
import zipfile

import pytest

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
