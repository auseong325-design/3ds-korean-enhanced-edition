import hashlib
import struct
import zipfile

import pytest

from k3ee.cgfx import textures
from k3ee.lz import decompress
from k3ee import tool_cia
from k3ee.release import build_cia_release, cia_path
from k3ee.tool_banner import build_banner
from k3ee.unistore import store_data


def test_native_model_and_stereo_chime():
    banner = build_banner()
    assert banner[:4] == b"CBMD"
    start, = struct.unpack_from("<I", banner, 8)
    audio, = struct.unpack_from("<I", banner, 0x84)
    gfx = decompress(banner[start:audio])
    assert gfx[:4] == b"CGFX" and len(gfx) <= 0x80000
    assert textures(gfx)["COMMON1"][:3] == (512, 128, "RGBA4")
    shape = gfx.index(b"\x01\x00\x00\x10SOBJ")

    def stream(pos):
        size, rel = struct.unpack_from("<II", gfx, pos)
        at = pos + 4 + rel
        assert at + size <= len(gfx)
        return gfx[at:at + size]

    vertices = list(struct.iter_unpack("<5f", stream(shape + 0x100)))
    tris = list(struct.iter_unpack("<3H", stream(shape + 0xC8)))
    assert len(tris) > 300 and max(max(t) for t in tris) < len(vertices)
    assert len({round(v[2], 2) for v in vertices}) > 20
    assert all(0 <= u <= 1 and 0 <= v <= 1 for *_, u, v in vertices)
    wav = banner[audio:]
    assert wav[:4] == b"CWAV" and len(wav) == struct.unpack_from("<I", wav, 12)[0]
    rate, _, samples, _, channels = struct.unpack_from("<5I", wav, 76)
    assert channels == 2 and 0 < samples <= rate * 3
    assert len(wav) == 224 + samples * 4
    # 두 채널의 상대 오프셋을 실제로 따라가 무음·클리핑·잘못된 참조를 검출한다.
    payload, = struct.unpack_from("<I", wav, 0x24)
    assert wav[payload:payload + 4] == b"DATA"
    tracks = []
    for channel in range(channels):
        relative, = struct.unpack_from("<I", wav, 100 + channel * 8)
        sample_offset, = struct.unpack_from("<I", wav, 92 + relative + 4)
        track = struct.unpack_from(f"<{samples}h", wav, payload + 8 + sample_offset)
        assert 0 < max(map(abs, track)) < 32767
        tracks.append(track)
    assert tracks[0] != tracks[1]


def test_update_uses_the_cia_from_its_own_bundle(tmp_path, monkeypatch):
    stamp = "20261215-120501"
    build = store_data(stamp, "v4", cia=True)["storeContent"][0]
    get, extract, clean, install, remove = build["k3ee.cia"]
    assert get["file"].endswith(f"/v4/k3ee-{stamp}-cia.zip")
    assert get["output"] == extract["file"] == clean["file"]
    assert install == {"type": "installCia", "file": "sdmc:/" + cia_path(stamp)}
    assert remove == {"type": "deleteFile", "file": install["file"]}
    assert build["k3ee.3dsx"] == store_data(stamp, "v4")["storeContent"][0]["k3ee.3dsx"]
    src = tmp_path / "base.zip"
    files = {"3ds/k3ee.3dsx": b"tool", "k3ee/packs/test.k3k": b"pack", "k3ee/SHA256SUMS.txt": b"skip"}
    with zipfile.ZipFile(src, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    summary = dict(zip=src, zip_sha256=hashlib.sha256(src.read_bytes()).hexdigest(), build=stamp,
                   files={k: (len(v), hashlib.sha256(v).hexdigest()) for k, v in files.items()})
    monkeypatch.setattr(tool_cia, "verified_cia", lambda *_: b"app")
    with zipfile.ZipFile(build_cia_release(summary, tmp_path)) as zf:
        assert set(zf.namelist()) == {cia_path(stamp), "k3ee/packs/test.k3k", "k3ee/SHA256SUMS-CIA.txt"}
        assert zf.read(cia_path(stamp)) == b"app"


def test_refuse_mixed_builds(tmp_path):
    (tmp_path / "cia").mkdir()
    (tmp_path / "cia/verified.json").write_text('{"3dsx":"other"}')
    (tmp_path / "cia/k3ee.cia").write_bytes(b"other")
    with pytest.raises(ValueError, match="빌드"):
        tool_cia.verified_cia(tmp_path, "new")
