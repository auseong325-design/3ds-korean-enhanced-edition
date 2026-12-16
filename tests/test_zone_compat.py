"""닌텐도 존 뷰어 한국어화와 SatellaZone의 공존(k3ee/zone_compat.py, k3ee/deploy.py의 companions).

1. 문구: 설정 파일의 한국어(그쪽이 바꾼 레이블)가 한국 공유 글꼴에 있고, 줄 폭이 그 레이블의 닌텐도 원문 가장 긴 줄을 넘지 않는지.
   병합 규칙(아는 문구 → 한국어, 원문 앞 문단만 남긴 것 → 한국어 같은 수 문단, 모르는 것 → 그쪽 문구 그대로).
2. 입구 페이지: 닌텐도 원본 HTML에서 존 찾기 요소 하나만 SatellaZone 링크로 바뀌고, 그림은 큰 단추 글자만 다르다.
3. 배포: 설치 순서(그쪽 먼저·우리 먼저), 그쪽 다시 설치·업데이트, 그쪽 제거, 우리 되돌리기에서 보관본이 맞게 움직이는지.
원본(workspace/extracted)이 없으면 건너뛴다. external/의 실제 SatellaZone이 있으면 그것으로도 확인한다.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from k3ee.deploy import BASE_SUFFIX, MANIFEST, Deployer
from k3ee.msbt import patch_msbt, read_msbt
from k3ee.paths import EXTRACTED

ROOT = Path(__file__).resolve().parents[1]
ZONE = EXTRACTED / "jpn" / "0004001000020B00_v1034"
MODULE = ROOT / "modules" / "nintendo-zone"
CONFIG = MODULE / "companions" / "satellazone.json"
KOR_FONT = EXTRACTED / "common" / "0004009B00014202_v1024" / "romfs" / "cbf_ko-Hang-KR.bcfnt.lz"
STD_FONT = EXTRACTED / "common" / "0004009B00014002_v0" / "romfs" / "cbf_std.bcfnt.lz"
REAL = ROOT / "external" / "satellazone-2.2.1" / "x" / "romfs"     # 받아 둔 SatellaZone 2.2.1(라이트판), 저장소 밖
VARIANTS = {                                                          # 2.2.1의 세 판(Local·LocalHQ는 동영상 포함)
    "lite": REAL,
    "local": ROOT / "external" / "satellazone-2.2.1" / "local" / "x" / "romfs",
    "hq": ROOT / "external" / "satellazone-2.2.1" / "hq" / "x" / "romfs",
}
TID = "0004001000020B00"
MSG = "romfs/messages/US_English/mars.msbt"
KO = "romfs/www/included_html/offline_mode/OFFLINE_JP/ko/"
TAG = re.compile(r"<\d+\.\d+(?::[0-9A-F]*)?>")

pytestmark = pytest.mark.skipif(not (ZONE / "romfs").exists(), reason="닌텐도 존 원본을 풀어 두지 않음")


def _original(folder: str) -> dict[str, str]:
    return read_msbt((ZONE / "romfs" / "messages" / folder / "mars.msbt").read_bytes())


# ── 1. 문구 ────────────────────────────────────────────────────

def test_korean_texts_fit_and_use_shared_font_glyphs():
    from k3ee.bcfnt import parse
    from k3ee.lz import decompress
    from k3ee.manual import FontMetrics

    if not (KOR_FONT.exists() and STD_FONT.exists()):
        pytest.skip("공유 글꼴을 풀어 두지 않음")
    kor = FontMetrics(parse(decompress(KOR_FONT.read_bytes())))
    std = FontMetrics(parse(decompress(STD_FONT.read_bytes())))
    us, jp = _original("US_English"), _original("JP_Japanese")
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))

    def widest(fm, text):
        return max(fm.width(line, 1.0) for line in TAG.sub("", text).split("\n"))

    for label, texts in cfg["messages"].items():
        for key, text in texts.items():
            assert re.fullmatch(r"[0-9a-f]{16}", key)
            assert kor.missing(text) == [], label
            assert widest(kor, text) <= max(widest(std, us[label]), widest(std, jp[label])) + 0.5, label
            assert text.count("\n") <= 12, label         # 그쪽 문구(가장 긴 것 13줄)보다 길지 않게
    # 입구 단추 글자도 공유 글꼴에 있어야 한다
    assert kor.missing(cfg["entry_button"]) == []


def _fake_theirs(changes: dict[str, str]) -> bytes:
    """그쪽 방식(EU_English 사본 + 몇 레이블만 바꿈)을 흉내 낸 파일. 실제 그쪽 문장은 쓰지 않는다."""
    return patch_msbt((ZONE / "romfs" / "messages" / "EU_English" / "mars.msbt").read_bytes(), changes)


def _korean_msbt() -> bytes:
    from k3ee.build import build_strings

    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
        build_strings(ZONE / "romfs", meta["strings"][0], MODULE, Path(tmp))
        return (Path(tmp) / "messages" / "US_English" / "mars.msbt").read_bytes()


def test_merge_rules():
    from k3ee.zone_compat import merge_messages, text_key

    eu = _original("EU_English")
    korean = _korean_msbt()
    ko = read_msbt(korean)
    welcome = "Hello from a test pack!\n\nPress OK."
    theirs = _fake_theirs({
        "App_ERR_Comm_WirelessDisconnect": welcome,                                     # 아는 문구
        "App_ERR_Comm_Wired": eu["App_ERR_Comm_Wired"].split("\n\n")[0],                # 앞 문단만
        "App_ERR_SD_GeneralReadError": "Something only this pack says.",                # 모르는 문구
    })
    originals = [(ZONE / "romfs" / "messages" / f / "mars.msbt").read_bytes() for f in ("US_English", "EU_English")]
    known = {"App_ERR_Comm_WirelessDisconnect": {text_key(welcome): "테스트 팩 환영 문구"}}
    data, translated, kept = merge_messages(korean, theirs, originals, known)
    got = read_msbt(data)
    assert translated == ["App_ERR_Comm_Wired", "App_ERR_Comm_WirelessDisconnect"]
    assert kept == ["App_ERR_SD_GeneralReadError"]
    assert got["App_ERR_Comm_WirelessDisconnect"] == "테스트 팩 환영 문구"
    assert got["App_ERR_Comm_Wired"] == ko["App_ERR_Comm_Wired"].split("\n\n")[0] == "통신 에러가 발생했습니다."
    assert got["App_ERR_SD_GeneralReadError"] == "Something only this pack says."
    changed = {k for k in got if got[k] != ko[k]}
    assert changed == {"App_ERR_Comm_WirelessDisconnect", "App_ERR_Comm_Wired", "App_ERR_SD_GeneralReadError"}

    # 그쪽이 닌텐도 원문(US·EU 어느 쪽이든) 그대로 둔 레이블은 한국어 그대로
    data, translated, kept = merge_messages(korean, _fake_theirs({}), originals, known)
    assert data == korean and translated == [] and kept == []


@pytest.mark.parametrize("variant, expected", [
    ("lite", ["App_ERR_Comm_Wired", "App_ERR_Comm_WirelessDisconnect", "App_ERR_Comm_WirelessSwitchOff",
              "App_ERR_SD_GeneralReadError"]),
    ("local", ["App_ERR_Comm_Wired", "App_ERR_Comm_WirelessDisconnect", "App_ERR_Comm_WirelessSwitchOff"]),
    ("hq", ["App_ERR_Comm_Wired", "App_ERR_Comm_WirelessDisconnect", "App_ERR_Comm_WirelessSwitchOff"]),
])
def test_merge_with_real_satellazone(variant, expected):
    """실제 2.2.1 세 판: 그쪽이 바꾼 레이블이 모두 한국어가 되고(영어로 남는 것 없음) 나머지는 한국어판 그대로."""
    from k3ee.zone_compat import merge_messages

    theirs = VARIANTS[variant] / "messages" / "US_English" / "mars.msbt"
    if not theirs.exists():
        pytest.skip(f"SatellaZone {variant} 판을 받아 두지 않음")
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    originals = [(ZONE / "romfs" / "messages" / f / "mars.msbt").read_bytes() for f in ("US_English", "EU_English")]
    korean = _korean_msbt()
    data, translated, kept = merge_messages(korean, theirs.read_bytes(), originals, cfg["messages"])
    assert kept == [] and translated == expected
    got, ko = read_msbt(data), read_msbt(korean)
    assert {k for k in got if got[k] != ko[k]} <= set(translated)
    assert got["App_ERR_Comm_WirelessDisconnect"].startswith("SatellaZone에 어서 오세요!")
    assert all(not re.search(r"[A-Za-z]{4,}", TAG.sub("", got[k]).replace("SatellaZone", "").replace("GitHub", "")
                             .replace("Local", "")) for k in translated)


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_variant_table_matches_the_real_release(variant):
    """본체 도구용 판별 표(설정 파일 variants)가 실제 판에서 뽑은 판단과 같고, 그 표로 만든 병합본이 배포 도구(PC)의 병합본과 바이트까지 같다."""
    import hashlib

    from k3ee.zone_compat import apply_decisions, decide, merge_messages

    theirs_path = VARIANTS[variant] / "messages" / "US_English" / "mars.msbt"
    if not theirs_path.exists():
        pytest.skip(f"SatellaZone {variant} 판을 받아 두지 않음")
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    theirs = theirs_path.read_bytes()
    originals = [(ZONE / "romfs" / "messages" / f / "mars.msbt").read_bytes() for f in ("US_English", "EU_English")]
    korean = _korean_msbt()
    decisions, kept = decide(korean, theirs, originals, cfg["messages"])
    entry = cfg["variants"][hashlib.sha256(theirs).hexdigest()]
    assert kept == {} and entry["labels"] == decisions
    assert apply_decisions(korean, entry["labels"], cfg["messages"]) == merge_messages(korean, theirs, originals, cfg["messages"])[0]


def test_tool_package_carries_prebuilt_companion_files(tool_package, release_package, tool_files):
    """본체 도구 패키지: 닌텐도 존 모듈에 SatellaZone 감지(x)와 바꿔 쓸 파일(a)이 있고, 파일은 이 프로젝트의 것만으로 만든다.
    판마다 문구 병합본, 입구 페이지 두 파일. C 관리 앱용 패키지에는 이 줄이 없다(그 앱은 모르는 줄을 거부한다)."""
    import hashlib

    from k3ee.zone_compat import SatellaZone, apply_decisions

    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    lines = (tool_package / "index.txt").read_text(encoding="utf-8").splitlines()
    start = lines.index(next(line for line in lines if line.startswith("M nintendo-zone ")))
    block = []
    for line in lines[start + 1:]:
        if line[0] in "MEC":
            break
        block.append(line)
    assert f"x {cfg['detect']} SatellaZone" in block
    alts = [line.split(" ", 4) for line in block if line.startswith("a ")]
    files = {line.split(" ", 3)[3]: line.split(" ")[2] for line in block if line.startswith(("F ", "J "))}
    assert sorted((a[1], a[4]) for a in alts) == sorted(
        [("-", KO + "offline_mode.gif"), ("-", KO + "offline_mode.html")] + [(digest, MSG) for digest in cfg["variants"]])
    for _, _, size, digest, rel in alts:
        data = (tool_package / "alt" / "nintendo-zone" / digest).read_bytes()
        assert len(data) == int(size) and hashlib.sha256(data).hexdigest() == digest and rel in files
    korean = (tool_files / "nintendo-zone" / MSG).read_bytes()
    for _, theirs, _, digest, rel in alts:
        if theirs != "-":
            want = apply_decisions(korean, cfg["variants"][theirs]["labels"], cfg["messages"])
            assert hashlib.sha256(want).hexdigest() == digest
    entry = SatellaZone(ZONE / "romfs").entry_page()
    for rel, data in entry.items():
        assert any(a[4] == rel and a[1] == "-" and a[3] == hashlib.sha256(data).hexdigest() for a in alts)
    release = (release_package / "index.txt").read_text(encoding="utf-8").splitlines()
    assert not any(line.startswith(("x ", "a ")) for line in release)


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_real_satellazone_overlaps_only_the_message_file(variant):
    """그쪽 판이 이 모듈과 겹치는 경로는 US_English 문구 하나뿐이고, 동영상 링크는 모두 지역과 무관한 rom:/www/SatellaZone/ 아래다."""
    root = VARIANTS[variant]
    if not (root / "www" / "SatellaZone" / "index.html").exists():
        pytest.skip(f"SatellaZone {variant} 판을 받아 두지 않음")
    ours = {"messages/US_English/mars.msbt", "www/included_html/3dbanner_JP.nwcla"} | {
        f"www/included_html/boss_page/BOSS_JP/ja/images/{n}" for n in ("info.jpg", "info_content.jpg", "info_top.jpg",
                                                                        "no_content.jpg")} | {
        f"www/included_html/offline_mode/OFFLINE_JP/ko/{n}" for n in ("offline_mode.gif", "offline_mode.html",
                                                                       "offline_mode_top.html")}
    theirs = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    assert theirs & ours == {"messages/US_English/mars.msbt"}
    links = set()
    for page in root.rglob("*.html"):
        links |= set(re.findall(r"src='(rom:[^']*\.moflex)'", page.read_text(encoding="utf-8", errors="replace")))
    assert links and all(link.startswith("rom:/www/SatellaZone/media/") for link in links)


# ── 2. 입구 페이지 ─────────────────────────────────────────────

@pytest.fixture(scope="module")
def entry():
    from k3ee.zone_compat import SatellaZone

    if not KOR_FONT.exists():
        pytest.skip("공유 글꼴을 풀어 두지 않음")
    return SatellaZone(ZONE / "romfs").entry_page()


def test_entry_html_only_swaps_the_scan_element(entry):
    original = (ZONE / "romfs" / "www/included_html/offline_mode/OFFLINE_JP/ja/offline_mode.html").read_bytes().decode()
    html = entry[KO + "offline_mode.html"].decode()
    link = '<a href="rom:/www/SatellaZone/index_top.html,rom:/www/SatellaZone/index.html" class="button"></a>'
    assert "zone_beaconscan" not in html and html.count(link) == 1
    assert html.replace(link, '<zone_beaconscan class="button"></zone_beaconscan>') == original
    assert set(entry) == {KO + "offline_mode.html", KO + "offline_mode.gif"}


def test_entry_picture_differs_only_on_the_big_button(entry):
    from k3ee.zone_pics import localize_pages

    standard = localize_pages(ZONE / "romfs" / "www" / "included_html")["offline_mode/OFFLINE_JP/ko/offline_mode.gif"]
    a = Image.open(io.BytesIO(standard)).convert("RGB")
    b = Image.open(io.BytesIO(entry[KO + "offline_mode.gif"])).convert("RGB")
    assert a.size == b.size == (320, 212) and Image.open(io.BytesIO(entry[KO + "offline_mode.gif"])).format == "GIF"
    diff = ImageChops.difference(a, b).point(lambda v: 255 if v > 24 else 0)   # 따로 줄인 256색 차이는 무시
    x0, y0, x1, y1 = diff.getbbox()
    assert 40 <= x0 and x1 <= 282 and 70 <= y0 and y1 <= 108                    # 큰 단추 글자 줄(52,77)-(270,101)


# ── 3. 배포 ────────────────────────────────────────────────────

class FakePack:
    """SatellaZone과 같은 꼴의 가짜 공존 대상(빠른 시험용)."""
    name = "Pack"
    adopt = (MSG,)

    def active(self, title_dir: Path) -> bool:
        return (title_dir / "romfs/www/Pack/index.html").is_file()

    def overrides(self, wanted, theirs):
        out = {KO + "offline_mode.html": b"entry-to-pack"}
        if MSG in theirs:
            out[MSG] = b"merged(" + wanted[MSG] + b"+" + theirs[MSG] + b")"
        return out, []


def _setup(tmp_path: Path):
    dist = tmp_path / "dist" / TID
    for rel, data in ((MSG, b"korean"), (KO + "offline_mode.html", b"standard"), ("romfs/other.bin", b"ours")):
        (dist / rel).parent.mkdir(parents=True, exist_ok=True)
        (dist / rel).write_bytes(data)
    sd = tmp_path / "sd" / "luma" / "titles"
    sd.mkdir(parents=True)
    return dist.parent, sd


def _install_pack(sd: Path, version: bytes) -> None:
    for rel, data in ((MSG, b"pack-msg-" + version), ("romfs/www/Pack/index.html", b"pack-index-" + version)):
        (sd / TID / rel).parent.mkdir(parents=True, exist_ok=True)
        (sd / TID / rel).write_bytes(data)


def _deploy(tmp_path, dist, sd, tag, **kw) -> Deployer:
    d = Deployer(dist, sd, tmp_path / f"bak-{tag}", {}, companions={TID: [FakePack()]}, **kw)
    d.deploy_title(TID)
    return d


def _read(sd, rel) -> bytes:
    return (sd / TID / rel).read_bytes()


def test_pack_installed_first(tmp_path):
    dist, sd = _setup(tmp_path)
    _install_pack(sd, b"1")
    d = _deploy(tmp_path, dist, sd, "1")
    assert not d.report.conflicts
    assert _read(sd, MSG + BASE_SUFFIX) == b"pack-msg-1"
    assert _read(sd, MSG) == b"merged(korean+pack-msg-1)"
    assert _read(sd, KO + "offline_mode.html") == b"entry-to-pack"
    assert (tmp_path / "bak-1" / "luma/titles" / TID / MSG).read_bytes() == b"pack-msg-1"   # PC 백업도

    again = _deploy(tmp_path, dist, sd, "2")
    assert not again.report.written and not again.report.conflicts and not again.report.removed

    Deployer(dist, sd, tmp_path / "bak-3", {}, companions={TID: [FakePack()]}).remove_title(TID)
    assert _read(sd, MSG) == b"pack-msg-1"                       # 그쪽 파일을 돌려놓는다
    assert not (sd / TID / (MSG + BASE_SUFFIX)).exists()
    assert not (sd / TID / KO).exists() and not (sd / TID / MANIFEST).exists()
    assert _read(sd, "romfs/www/Pack/index.html") == b"pack-index-1"


def test_pack_installed_after_us_then_updated(tmp_path):
    dist, sd = _setup(tmp_path)
    _deploy(tmp_path, dist, sd, "1")
    assert _read(sd, MSG) == b"korean" and _read(sd, KO + "offline_mode.html") == b"standard"

    _install_pack(sd, b"1")                                        # 그쪽 압축을 풀면 우리 문구 파일이 덮인다
    d = _deploy(tmp_path, dist, sd, "2")
    assert not d.report.conflicts
    assert _read(sd, MSG + BASE_SUFFIX) == b"pack-msg-1"
    assert _read(sd, MSG) == b"merged(korean+pack-msg-1)"
    assert _read(sd, KO + "offline_mode.html") == b"entry-to-pack"

    _install_pack(sd, b"2")                                        # 그쪽 업데이트
    _deploy(tmp_path, dist, sd, "3")
    assert _read(sd, MSG + BASE_SUFFIX) == b"pack-msg-2"
    assert _read(sd, MSG) == b"merged(korean+pack-msg-2)"
    assert (tmp_path / "bak-3" / "luma/titles" / TID / (MSG + BASE_SUFFIX)).read_bytes() == b"pack-msg-1"


def test_pack_removed_returns_to_standard(tmp_path):
    dist, sd = _setup(tmp_path)
    _install_pack(sd, b"1")
    _deploy(tmp_path, dist, sd, "1")
    (sd / TID / "romfs/www/Pack/index.html").unlink()              # 그쪽 페이지를 지움
    d = _deploy(tmp_path, dist, sd, "2")
    assert _read(sd, MSG) == b"korean" and _read(sd, KO + "offline_mode.html") == b"standard"
    assert not (sd / TID / (MSG + BASE_SUFFIX)).exists()
    assert not d.report.conflicts


def test_remove_after_pack_rewrote_the_file_keeps_theirs(tmp_path):
    dist, sd = _setup(tmp_path)
    _install_pack(sd, b"1")
    _deploy(tmp_path, dist, sd, "1")
    _install_pack(sd, b"2")                                        # 다시 풀었는데 우리 배포를 다시 돌리지 않음
    d = Deployer(dist, sd, tmp_path / "bak-2", {}, companions={TID: [FakePack()]})
    d.remove_title(TID)
    assert _read(sd, MSG) == b"pack-msg-2"                         # 새 그쪽 파일을 그대로 두고
    assert not (sd / TID / (MSG + BASE_SUFFIX)).exists()           # 낡은 보관본은 치운다
    assert not d.report.conflicts


def test_without_companion_a_foreign_message_file_is_still_a_conflict(tmp_path):
    dist, sd = _setup(tmp_path)
    (sd / TID / MSG).parent.mkdir(parents=True)
    (sd / TID / MSG).write_bytes(b"someone-else")                  # 공존 대상이 설치되지 않은 상태의 남의 파일
    d = _deploy(tmp_path, dist, sd, "1")
    assert any(MSG in c for c in d.report.conflicts)
    assert _read(sd, MSG) == b"someone-else"


@pytest.mark.skipif(not (REAL / "www" / "SatellaZone" / "index.html").exists(), reason="SatellaZone을 받아 두지 않음")
def test_deploy_with_real_satellazone(tmp_path):
    """실제 SatellaZone 2.2.1 위에 실제 모듈 빌드를 올리고 되돌린다."""
    import shutil

    from k3ee.build import build_module
    from k3ee.zone_compat import SatellaZone

    if not KOR_FONT.exists():
        pytest.skip("공유 글꼴을 풀어 두지 않음")
    out = tmp_path / "dist"
    build_module(MODULE, out)
    sd = tmp_path / "sd" / "luma" / "titles"
    shutil.copytree(REAL, sd / TID / "romfs")
    before = {p.relative_to(sd).as_posix(): p.read_bytes() for p in sd.rglob("*") if p.is_file()}
    comp = SatellaZone(ZONE / "romfs")
    d = Deployer(out / "luma" / "titles", sd, tmp_path / "bak", {}, companions={TID: [comp]})
    d.deploy_title(TID)
    assert not d.report.conflicts and not d.report.notes
    got = read_msbt(_read(sd, MSG))
    assert got["App_ERR_Comm_WirelessDisconnect"].startswith("SatellaZone에 어서 오세요!")
    assert b"rom:/www/SatellaZone/index_top.html" in _read(sd, KO + "offline_mode.html")
    assert _read(sd, MSG + BASE_SUFFIX) == (REAL / "messages" / "US_English" / "mars.msbt").read_bytes()
    # 그쪽의 다른 파일(다른 지역 페이지·메시지·SatellaZone 페이지)은 건드리지 않는다
    for rel, data in before.items():
        if rel != f"{TID}/{MSG}":
            assert (sd / rel).read_bytes() == data, rel

    Deployer(out / "luma" / "titles", sd, tmp_path / "bak2", {}, companions={TID: [comp]}).remove_title(TID)
    after = {p.relative_to(sd).as_posix(): p.read_bytes() for p in sd.rglob("*") if p.is_file()}
    assert after == before                                          # 그쪽 설치 상태 그대로 돌아간다
