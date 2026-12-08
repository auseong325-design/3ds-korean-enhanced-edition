"""code.bps(k3ee/bps.py, docs/TESTING.md T65): Luma 로더가 받는 꼴인지, 배지 뽑기 센터에서 IPS 조각과 같은 코드를 내는지,
다른 프로젝트가 code.ips를 바꿔도 우리 코드가 남는지."""
import random
import subprocess
import tempfile
from pathlib import Path

import pytest

from k3ee.bps import LumaRefused, apply_luma, make_bps
from k3ee.build import BuildError, bps_patch, build_fragments, find_extracted, module_meta
from k3ee.ips import apply_ips, make_ips

ROOT = Path(__file__).resolve().parent.parent
FLIPS = ROOT / "tools" / "flips" / "flips.exe"
BADGE = ("badge-arcade-installed", "badge-arcade-jpn")


def module(name: str):
    meta = module_meta(ROOT / "modules" / name)
    try:
        extracted = find_extracted(meta["title_id"], meta["version"])
    except BuildError:
        pytest.skip("풀어 둔 원본이 없다")
    code = (extracted / "exefs" / "code.bin").read_bytes()
    return meta, code, build_fragments(ROOT / "modules" / name, meta)


def luma_patch_code(code: bytes, room: int, *, bps: bytes | None = None, ips: bytes | None = None) -> bytes:
    """Luma patchCode의 차례: code.bps → code.ips(있는 것만). 내장 패치가 없는 앱의 경우."""
    if bps is not None:
        code = apply_luma(code, room, bps)
    if ips is not None:
        code = apply_ips(code, ips)
    return code


def test_random_round_trips_and_lumas_checks():
    rng = random.Random(7)
    for _ in range(200):
        size = rng.randint(1, 400)
        source = bytes(rng.randrange(3) for _ in range(size))
        target = bytearray(source[:rng.randint(0, size)] if rng.random() < 0.2 else source)
        for _ in range(rng.randint(0, 25)):
            if target:
                target[rng.randrange(len(target))] = rng.randrange(3)
        if rng.random() < 0.2:
            target += bytes(rng.randrange(3) for _ in range(rng.randint(1, 40)))
        patch = make_bps(source, bytes(target), gap=rng.randint(1, 8))
        assert apply_luma(source, len(source) + len(target) + 16, patch) == bytes(target)
    source, target = bytes(64), bytes(32) + b"\x01" * 32
    patch = make_bps(source, target)
    with pytest.raises(LumaRefused, match="원본 CRC32"):
        apply_luma(target, 128, patch)                         # 다른 코드(이미 고친 코드 포함)에는 걸지 않는다
    with pytest.raises(LumaRefused, match="코드 영역"):
        apply_luma(source, 16, patch)
    broken = bytearray(patch)
    broken[-13] ^= 1                                           # 명령 바이트 하나
    with pytest.raises(LumaRefused):
        apply_luma(source, 128, bytes(broken))
    metadata = bytearray(patch)
    metadata[6] = 0x81                                          # 메타데이터 크기 1
    with pytest.raises(LumaRefused, match="메타데이터"):
        apply_luma(source, 128, bytes(metadata))


@pytest.mark.skipif(not FLIPS.exists(), reason="flips가 없다")
def test_independent_tool_agrees_both_ways():
    rng = random.Random(11)
    source = bytes(rng.randrange(256) for _ in range(5000))
    target = bytearray(source)
    for at in rng.sample(range(5000), 60):
        target[at] ^= 0x5A
    target += b"tail"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "a.bin").write_bytes(source)
        (tmp / "b.bin").write_bytes(bytes(target))
        (tmp / "ours.bps").write_bytes(make_bps(source, bytes(target)))
        subprocess.run([str(FLIPS), "--create", "--bps", "a.bin", "b.bin", "theirs.bps"], cwd=tmp, check=True, capture_output=True)
        subprocess.run([str(FLIPS), "--apply", "ours.bps", "a.bin", "out.bin"], cwd=tmp, check=True, capture_output=True)
        assert (tmp / "out.bin").read_bytes() == bytes(target)  # flips가 우리 BPS를 받는다(CRC까지)
        assert apply_luma(source, 8192, (tmp / "theirs.bps").read_bytes()) == bytes(target)  # 우리 적용기가 flips의 BPS를 받는다


@pytest.mark.parametrize("name", BADGE)
def test_badge_bps_gives_the_same_code_as_the_ips_fragments(name):
    meta, code, fragments = module(name)
    bps, size, sha = bps_patch({**meta, "name": name}, fragments)
    assert (size, sha) == (len(code), meta["code_sha256"])
    patched = code
    for patch in fragments.values():
        patched = apply_ips(patched, patch)
    room = len(code) + 0x100000
    assert luma_patch_code(code, room, bps=bps) == patched
    # 우리 code.bps와 예전 꼴의 code.ips가 함께 있어도(옮기는 사이) 같은 코드다
    assert luma_patch_code(code, room, bps=bps, ips=fragments["all"]) == patched
    # 이미 고친 코드나 다른 코드에는 Luma가 걸지 않는다(로더가 멈춘다 — 그래서 도구가 설치된 코드를 먼저 본다)
    with pytest.raises(LumaRefused):
        apply_luma(patched, room, bps)


@pytest.mark.parametrize("name", BADGE)
def test_badgecade_rewriting_code_ips_no_longer_drops_our_code(name):
    """BadgeCade가 code.ips를 통째로 자기 것으로 바꾼 경우: 우리 코드 바이트는 code.bps에서 그대로 걸린다."""
    meta, code, fragments = module(name)
    bps, _, _ = bps_patch({**meta, "name": name}, fragments)
    ours = {offset for offset, value in _ips_bytes(fragments["all"])}
    # 우리 조각과 떨어진 자리를 고치는 그쪽 IPS(우리 바이트와 겹치는 것은 도구가 code.bps를 넣지 않는다 — Rust 시험)
    far = max(ours) + 0x1000
    theirs = make_ips(code, code[:far] + bytes(b ^ 0xFF for b in code[far:far + 8]) + code[far + 8:])
    room = len(code) + 0x100000
    result = luma_patch_code(code, room, bps=bps, ips=theirs)
    patched = apply_ips(code, fragments["all"])
    assert all(result[o] == patched[o] for o in ours)
    assert result[far:far + 8] == bytes(b ^ 0xFF for b in code[far:far + 8])


def _ips_bytes(patch: bytes):
    from k3ee.ips import ips_ranges

    data = apply_ips(bytes(max(e for _, e in ips_ranges(patch))), patch)
    for start, end in ips_ranges(patch):
        for offset in range(start, end):
            yield offset, data[offset]


@pytest.mark.parametrize("name", ["mset", "home-menu", "olv"])
def test_bps_is_refused_where_luma_patches_first_or_for_non_apps(name):
    meta, code, fragments = module(name)
    with pytest.raises(BuildError, match="code.bps"):
        bps_patch({**meta, "name": name}, fragments)


def test_only_the_badge_modules_ask_for_bps():
    found = sorted(p.parent.name for p in (ROOT / "modules").glob("*/module.json") if module_meta(p.parent).get("luma_code") == "bps")
    assert found == sorted(BADGE)


def test_blz_sample_for_the_rust_tool_decompresses_with_pyctr():
    from k3ee.flipnote import blz_decompress

    data = ROOT / "apps" / "k3ee-rs" / "testdata"
    assert blz_decompress((data / "blz-sample.bin").read_bytes()) == (data / "blz-plain.bin").read_bytes()
