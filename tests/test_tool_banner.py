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
    def follow(pos):
        return pos + struct.unpack_from("<i", gfx, pos)[0]

    parts = follow(shape + 0x30)
    text, tile = follow(parts), follow(parts + 4)
    assert struct.unpack_from("<I", gfx, shape + 0x2C)[0] == 2
    assert [gfx[follow(part + 4)] for part in (text, tile)] == [0, 1]
    tris = []
    for part in (text, tile):
        faces = list(struct.iter_unpack("<3H", stream(part + 0x3C)))
        assert faces and all((vertices[i][0] < -5) == (part == tile) for face in faces for i in face)
        tris.extend(faces)
    skeleton = follow(gfx.index(b"CMDL") - 4 + 0xE0)
    bones = follow(skeleton + 28)
    for entry in (40, 56):
        bone = follow(bones + entry)
        assert struct.unpack_from("<3f", gfx, bone + 56) == (0, 0, 0)
        assert struct.unpack_from("<I", gfx, bone + 212)[0] == 5
    anim = follow(follow(0x68) + 40)
    assert gfx[anim:anim + 4] == b"CANM"
    loop, end, count = struct.unpack_from("<IfI", gfx, anim + 16)
    assert loop == count == 1
    track = follow(follow(anim + 28) + 40)
    assert gfx[follow(track + 4):][:6] == b"Tile1\0"
    # X·Z 회전과 X·Y 이동만 움직인다(비트 16+칸이 꺼진 채널). 크기·Y 회전·Z 이동은 기본 자세 그대로다.
    assert struct.unpack_from("<I", gfx, track)[0] == 0x2570000
    assert end == 360
    for slot, limit in ((3, 0.03), (5, 0.03), (7, 0.3), (8, 0.3)):
        curve = follow(track + 20 + 4 * slot)
        assert struct.unpack_from("<2f", gfx, curve) == (0, end)
        n = struct.unpack_from("<I", gfx, curve + 36)[0]
        keys = [struct.unpack_from("<fff", gfx, curve + 44 + i * 12) for i in range(n)]
        assert [k[0] for k in keys] == list(range(0, 361, 10))
        # 끝이 처음과 값·기울기까지 같아 되풀이가 끊기지 않고, 원점 근처에서만 작게 움직인다.
        assert keys[-1][1:] == pytest.approx(keys[0][1:], abs=1e-6)
        assert all(abs(value) < limit for _, value, _ in keys)
        values = [k[1] for k in keys]
        assert max(values) - min(values) > limit / 8
        assert max(abs(b - a) for a, b in zip(values, values[1:])) < limit / 4
        # 키 사이를 에르미트 보간한 값이 이웃 키 사이에서 벗어나지 않는다(튀는 구간이 없다).
        for (f0, v0, s0), (f1, v1, s1) in zip(keys, keys[1:]):
            h = f1 - f0
            mid = (v0 + v1) / 2 + (s0 - s1) * h / 8
            assert min(v0, v1) - limit / 50 <= mid <= max(v0, v1) + limit / 50
    for slot in (0, 1, 2, 4, 6, 9):
        assert struct.unpack_from("<I", gfx, track + 20 + 4 * slot)[0] == 0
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
