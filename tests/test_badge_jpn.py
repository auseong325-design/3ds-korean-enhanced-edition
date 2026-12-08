"""일본판 배지 뽑기 센터 한국어(modules/badge-arcade-jpn): 문구 합치기와 그림·이름 바꿈(2026-12-07 한글화 누락 점검)."""
from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path

import pytest

from k3ee import badge_jpn, badge_jpn_pics as jpn_pics, flim, sarc
from k3ee.badge_data import CATEGORY_NAMES_AT, POST_NAME, PRIZE_NAMES_AT, _slot
from k3ee.build import BuildError, find_extracted, module_meta
from k3ee.msbt import read_msbt

ROOT = Path(__file__).resolve().parent.parent
JAPANESE = re.compile(r"[぀-ヿ一-鿿]")


# ── 문구 합치기 ──────────────────────────────────────────────────────────────
def test_merge_line_keeps_the_japanese_speech_tail():
    text = "こんにちは!<2.0:0102><2.2>"
    assert badge_jpn.merge_line(text, "안녕하세요!<2.0:0300>") == "안녕하세요!<2.0:0102><2.2>"


def test_merge_line_keeps_korean_decoration_reset_before_the_tail():
    text = "<0.3:0500>あ<2.2>"
    assert badge_jpn.merge_line(text, "<0.3:0500>아<0.3:FFFF>") == "<0.3:0500>아<0.3:FFFF><2.2>"


def test_merge_line_refuses_different_arguments_or_speech_inside():
    assert badge_jpn.merge_line("<4.1:00>回<2.2>", "%d회") is None
    assert badge_jpn.merge_line("あ<2.0:0102>い<2.2>", "아이") is None


# ── 빌드 결과(패키지) ───────────────────────────────────────────────────────
@pytest.fixture(scope="module")
def jp_romfs() -> Path:
    meta = module_meta(ROOT / "modules" / "badge-arcade-jpn")
    try:
        return find_extracted(meta["title_id"], meta["version"]) / "romfs"
    except BuildError:
        pytest.skip("일본판 업데이트 원본을 풀어 두지 않음")


@pytest.fixture(scope="module")
def built(tool_package, jp_romfs) -> Path:
    root = tool_package / "files" / "badge-arcade-jpn" / "romfs"
    if not root.is_dir():
        pytest.skip("패키지에 일본판 배지 뽑기 센터가 없다")
    return root


def test_message_archives_have_no_japanese_left(built):
    for path in badge_jpn.ARCHIVES:
        for name, data in sarc.read((built / path).read_bytes()).items():
            if name.endswith(".msbt"):
                for label, text in read_msbt(data).items():
                    assert not JAPANESE.search(badge_jpn.CONTROL.sub("", text or "")), (path, name, label)


def test_every_shipped_file_replaces_a_stock_file(built, jp_romfs):
    """순정 RomFS에 없는 새 파일은 실기 LayeredFS에서 읽히지 않았다(docs/SHOP.md T13 2차). 공통 셔터는 본편 RomFS 파일이다."""
    for path in built.rglob("*"):
        rel = path.relative_to(built).as_posix()
        if path.is_file() and rel != "region_common/model/CrSt.bch.szs":
            assert (jp_romfs / rel).is_file(), rel


def _textures(packed: bytes) -> dict[str, dict]:
    return {name: flim.info(data) for name, data in sarc.read(sarc.yaz0_decompress(packed)).items() if name.endswith(".bflim")}


@pytest.mark.parametrize("rel", sorted({*jpn_pics.LAYOUTS, *(f"region_common/layout/{n}.szs" for n in jpn_pics.US_LAYOUT_TEXTURES)}))
def test_layout_textures_keep_their_shape(built, jp_romfs, rel):
    stock, new = (jp_romfs / rel).read_bytes(), (built / rel).read_bytes()
    assert _textures(new) == _textures(stock)
    old_files, new_files = sarc.read(sarc.yaz0_decompress(stock)), sarc.read(sarc.yaz0_decompress(new))
    changed = {name for name in old_files if old_files[name] != new_files[name]}
    expected = set(jpn_pics.LAYOUTS.get(rel, {})) | set(jpn_pics.US_LAYOUT_TEXTURES.get(Path(rel).stem, ()))
    assert changed == {f"timg/{tex}.bflim" for tex in expected}


def test_effect_changes_only_the_get_texture(built, jp_romfs):
    stock, new = (jp_romfs / jpn_pics.EFFECT).read_bytes(), (built / jpn_pics.EFFECT).read_bytes()
    assert len(new) == len(stock)
    start = struct.unpack_from("<I", stock, 0x14)[0] + struct.unpack_from("<I", stock, jpn_pics.GET_RECORD + 0x74)[0]
    size = 128 * 64 * 2
    assert hashlib.sha256(stock[start:start + size]).hexdigest() == jpn_pics.GET_SHA256
    assert new[:start] == stock[:start] and new[start + size:] == stock[start + size:]
    assert new[start:start + size] != stock[start:start + size]


def test_exit_sign_is_the_common_arrow_sign(built, jp_romfs):
    for target, source in jpn_pics.COMMON_MODEL_SUBSTITUTES.items():
        assert (built / target).read_bytes() == (jp_romfs / source).read_bytes()


def test_prize_and_category_names_are_korean_in_every_slot(jp_romfs):
    files = sarc.read(badge_jpn.romfs_files(jp_romfs)[jpn_pics.PRIZE_COLLECTION])
    counted = 0
    for name, packed in files.items():
        if name.endswith((".prb.szs", ".cab.szs")):
            head = sarc.yaz0_decompress(bytes(packed))
            at = PRIZE_NAMES_AT if name.endswith(".prb.szs") else CATEGORY_NAMES_AT
            slots = {_slot(head, at, i) for i in range(16)}
            assert len(slots) == 1 and not JAPANESE.search(slots.pop()), name
            counted += 1
    assert counted > 3000


def test_posts_are_signed_by_staff_in_korean(built, jp_romfs):
    posts = sorted((jp_romfs / "region_JPN" / "post").glob("*.sarc"))
    assert posts
    for path in posts:
        files = sarc.read((built / path.relative_to(jp_romfs)).read_bytes())
        assert f"<Name>{POST_NAME}</Name>" in bytes(files["post.xml"]).decode("utf-8")
        assert files["Mii.Etc1_a4"] == sarc.read(path.read_bytes())["Mii.Etc1_a4"]


def test_hall_poster_is_shipped_for_both_versions(tool_package):
    folder = tool_package
    for module in ("badge-arcade-jpn", "badge-arcade-installed"):
        path = folder / "files" / module / "romfs" / "region_common" / "model" / "PtOb.bch.szs"
        assert path.is_file(), module
