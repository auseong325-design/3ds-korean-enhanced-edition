"""자작 업데이트의 버전 조건 공통 회귀 시험(docs/FLIPNOTE.md 7절, docs/SWAPDOODLE.md 14절, docs/MARIO_PHOTO.md 7절).

순정 NS(0004013000008002 v23553) 0x111454는 pm:app GetTitleExheaderFlags로 받은 확장 헤더 remaster 버전(SCI +0x0E)을 업데이트·본편에서 비교해
업데이트 > 본편일 때만 업데이트를 쓴다. 개발 업데이트(Flipnote v16·v17, 일러스트 교환 일기 v1024, 마리오와 함께 사진 v1024)는 remaster가 본편과 같아
쓰이지 않았고, 새 버전(v3073·v5120·v1025)은 설명서·실행 내용을 바이트 그대로 두고 remaster만 올렸다
(Flipnote만 앱의 업데이트 버전 상한 두 곳을 함께 올렸다: v3072는 그 검사에 걸려 ｢업데이트 데이터가 손상｣이 났다). 빌드 파일·NS 코드가 없으면 그 시험은 건너뛴다.
"""
import hashlib
import struct

import pytest

from k3ee.paths import BUILD, EXTRACTED
from k3ee.update_version import changed_ranges, code_range, patch_code, remaster, remaster_for, set_remaster

CASES = {
    "flipnote": dict(base=0x00040000000C6600, update=0x0004000E000C6600, base_version=2128,
                     base_exheader=EXTRACTED / "usa/00040000000C6600_v2128/exheader.bin",
                     old=BUILD / "flipnote/cia/flipnote-update-kor-v17.cia", old_version=17,
                     old_sha="7753a8c79255cbd36535b746b97c93d93a3b71c54c82e208a8adff049429f12e",       # 2026-12-01 타이틀 로고를 한글로 바꿔 다시 묶음
                     new=BUILD / "flipnote/cia/flipnote-update-kor-v3073.cia", new_version=3073,
                     new_sha="9f5d846d2ee15a4469d2e19d5995f93038377626c3694641aa647e75f8b3ff8d",
                     code_patches=[0x17E9E4, 0x17DBC4],        # 앱의 업데이트 버전 상한 2 → 3(docs/FLIPNOTE.md 8절)
                     manual_sha="f36770211e29a7e0eca93318cafc0a2f4987ef30c42ac4b618e3b2234b20d572"),
    "swapdoodle": dict(base=0x00040000001A2C00, update=0x0004000E001A2C00, base_version=4176,
                       base_exheader=EXTRACTED / "jpn/00040000001A2C00_v4176/exheader.bin",
                       old=BUILD / "swapdoodle-manual/cia/swapdoodle-manual-kor.cia", old_version=1024,
                       old_sha="fec147e8e7dc63d6e20714e1d64840adb622fe5a5f5169b19a2de58c86b71db3",
                       new=BUILD / "swapdoodle-manual/cia/swapdoodle-manual-kor-v5120.cia", new_version=5120,
                       new_sha="e9bd5e191e813ae4260f79ee562c7dfaa67e1ec819cbc7d03dc2dcbaf8e756d5",
                       manual_sha="caf1a20cb1b5681629da1053da813893a9745d5a40913312e167e0d2e75612d2"),
    "mario-photo": dict(base=0x0004000000130500, update=0x0004000E00130500, base_version=0,
                        base_exheader=EXTRACTED / "usa/0004000000130500_v0/exheader.bin",
                        old=BUILD / "mario-photo-manual/cia/mario-photo-manual-kor.cia", old_version=1024,
                        old_sha="f114198391dafc74383c27ddea5fa207e5c3f59524d2b39d4a41738a8adbb9c6",
                        new=BUILD / "mario-photo-manual/cia/mario-photo-manual-kor-v1025.cia", new_version=1025,
                        new_sha="bcba21cfebd44b531cc4bdbd94d34057a5e956fccdac61e18c6078a452ef71ec",
                        manual_sha="809a38f5f829838089b1c6e7e9d21cd84d0cba2fa34809dcfe8822f52da2a9b6"),
}
PRESERVED = {      # 버전을 올려도 그대로여야 하는 다른 빌드
    BUILD / "flipnote/cia/flipnote-update-kor-v16.cia": "ce9aa215d707afea42db48cea0574491fbe76997cb61e88f54e1347fed07dcc9",
    BUILD / "flipnote/cia/flipnote-update-kor-v3072.cia": "c0dedbbb66d26532c4c32c14edc219a591f8b49a1ebe1c3b767137c60781ea90",   # 결함본, 그대로 둠
    BUILD / "swapdoodle/cia/swapdoodle-jpn-kor-v4176.cia": "40d5f4c08c551a21d1d4f93465ac77910c7f0efd429b7820bb5c9bd349c9c7c3",
    BUILD / "swapdoodle/cia/swapdoodle-dlc-jpn-kor-v48.cia": "0cb8f035ab87cbc1a6ab0b9cc059a4e73cbf8e235400fbbaa2bedf08843be2b0",     # 2026-12-01 레슨 그림 글자를 새 손글씨로 다시 묶음
}
PLAZA = BUILD / "plaza-manual/cia/plaza-update-kor.cia"       # v14465, 실기에서 업데이트의 설명서가 쓰임(T17)


def _ncch(remaster_value=2, crypto=False):
    data = bytearray(0x800)
    data[0x100:0x104] = b"NCCH"
    struct.pack_into("<I", data, 0x180, 0x400)
    data[0x188 + 7] = 0 if crypto else 0x04
    data[0x200:0x208] = b"TESTAPP\0"
    struct.pack_into("<H", data, 0x20E, remaster_value)
    data[0x160:0x180] = hashlib.sha256(data[0x200:0x600]).digest()
    return bytes(data)


def test_set_remaster_changes_only_the_version_and_exheader_hash():
    old = _ncch(2)
    new = set_remaster(old, 3)
    assert remaster(new) == 3 and remaster_for(3072) == 3 and remaster_for(2128) == 2
    assert all(0x160 <= a and b <= 0x180 or 0x20E <= a and b <= 0x210 for a, b in changed_ranges(old, new))
    assert hashlib.sha256(new[0x200:0x600]).digest() == new[0x160:0x180]
    with pytest.raises(ValueError):
        set_remaster(_ncch(2, crypto=True), 3)                  # 암호화된 NCCH는 건드리지 않는다
    broken = bytearray(old)
    broken[0x210] ^= 1
    with pytest.raises(ValueError):
        set_remaster(bytes(broken), 3)                           # 원래 해시가 맞지 않으면 멈춘다


def _code_patch_ranges(ncch, addresses):
    """코드 패치가 바꿔도 되는 곳: 그 명령어들, ExeFS 머리의 파일 해시, NCCH의 ExeFS 해시."""
    if not addresses:
        return []
    start = code_range(ncch)[0]
    exefs = struct.unpack_from("<I", ncch, 0x1A0)[0] * 0x200
    return [(start + a - 0x100000, start + a - 0x100000 + 4) for a in addresses] + [(exefs + 0xC0, exefs + 0x200), (0x1C0, 0x1E0)]


MOV_R1_2, MOV_R1_3 = bytes.fromhex("0210a0e3"), bytes.fromhex("0310a0e3")


def _cxi_with_code(code=MOV_R1_2 * 4):
    """확장 헤더 + ExeFS(.code 하나)만 있는 작은 CXI."""
    data = bytearray(_ncch(2)) + bytearray(0x400)
    struct.pack_into("<III", data, 0x1A0, 4, 2, 1)                # ExeFS 0x800부터, 2단위, 해시 구간 1단위
    exefs = 0x800
    data[exefs:exefs + 5] = b".code"
    struct.pack_into("<II", data, exefs + 8, 0, len(code))
    data[exefs + 0x200:exefs + 0x200 + len(code)] = code
    data[exefs + 0x1E0:exefs + 0x200] = hashlib.sha256(code).digest()
    data[0x1C0:0x1E0] = hashlib.sha256(data[exefs:exefs + 0x200]).digest()
    return bytes(data)


def test_patch_code_changes_only_the_bytes_and_exefs_hashes():
    old = _cxi_with_code()
    new = patch_code(old, [(0x100004, MOV_R1_2, MOV_R1_3)])
    start, end = code_range(new)
    assert (start, end) == (0xA00, 0xA10) and new[start + 4:start + 8] == MOV_R1_3
    assert hashlib.sha256(new[start:end]).digest() == new[0x9E0:0xA00]
    assert hashlib.sha256(new[0x800:0xA00]).digest() == new[0x1C0:0x1E0]
    allowed = [(0x1C0, 0x1E0), (0x9E0, 0xA00), (start + 4, start + 8)]
    assert all(any(lo <= a and b <= hi for lo, hi in allowed) for a, b in changed_ranges(old, new))
    with pytest.raises(ValueError):
        patch_code(old, [(0x100004, MOV_R1_3, MOV_R1_2)])        # 원래 바이트가 다르면 멈춘다
    broken = bytearray(old)
    broken[start] ^= 1
    with pytest.raises(ValueError):
        patch_code(bytes(broken), [(0x100004, MOV_R1_2, MOV_R1_3)])   # 원래 해시가 다르면 멈춘다


def test_flipnote_accepts_update_major_up_to_the_patched_limit():
    """원인의 정적 근거(docs/FLIPNOTE.md 8절): 0x224B50은 업데이트 타이틀(상위 0004000E)의 TMD 버전 >> 10이 r1보다 크면
    {0xC8A13B01, 98401}을 돌려주고, 호출부 두 곳이 상한 2를 넘긴다. 빌더의 패치는 그 두 명령어다."""
    code_path = EXTRACTED / "usa/00040000000C6600_v2128/exefs/code.bin"
    if not code_path.exists():
        pytest.skip("Flipnote 코드를 풀어 두지 않음")
    import importlib.util
    from k3ee.paths import ROOT
    spec = importlib.util.spec_from_file_location("build_flipnote_cia", ROOT / "scripts/build_flipnote_cia.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    code = code_path.read_bytes()
    word = lambda a: struct.unpack_from("<I", code, a - 0x100000)[0]          # noqa: E731
    assert [word(a) for a in (0x224BE8, 0x224BF0, 0x224BF4)] == [0x0004000E, 0xC8A13B01, 98401]
    assert word(0x2B5F54) == 0xE1DD01B0 and word(0x2B5F5C) == 0xE1A00520      # ldrh r0,[sp,#0x10]; lsr r0,r0,#10
    assert word(0x224BB4) == 0xE1500005 and word(0x224BB8) >> 24 == 0xCA      # cmp r0,r5; bgt → 오류
    patches = module.version_check_patches(module.BUMP_VERSION)
    assert module.BUMP_VERSION >> 10 == 3 and [a for a, _o, _n in patches] == [0x17E9E4, 0x17DBC4]
    for address, old, new in patches:
        assert code[address - 0x100000:address - 0x100000 + 4] == old and new[0] == 3 and new[1:] == old[1:]
    with pytest.raises(ValueError):
        module.version_check_patches(2128)


def _ns():
    from k3ee import manual_route
    if not manual_route.available():
        pytest.skip("NS 코드를 풀어 두지 않음")
    return manual_route


@pytest.fixture
def _quiet_faulthandler():
    import faulthandler
    enabled = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if enabled:
        faulthandler.enable()


def test_ns_reads_exheader_remaster_through_pm_app(_quiet_faulthandler):
    """원인의 정적 근거: 0x114C74는 핸들 0x124290(시작 때 ｢pm:app｣으로 연다)에 IPC 0x00080100을 보내고,
    0x111454는 두 결과의 두 번째 워드를 16비트 밀어(remaster) cmp / movhi로 업데이트 > 본편일 때만 1을 낸다."""
    import capstone
    mr = _ns()
    code = mr.NS_CODE.read_bytes()
    word = lambda a: struct.unpack_from("<I", code, a - mr.BASE)[0]           # noqa: E731
    assert word(0x114C88 + 8 + 0x44) == 0x00080100 and word(0x114CA4 + 8 + 0x2C) == 0x124290
    assert word(0x101BD8 + 8 + 0x28) == 0x120364 and code[0x120364 - mr.BASE:0x12036A - mr.BASE] == b"pm:app"
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
    text = [f"{i.mnemonic} {i.op_str}" for i in md.disasm(code[0x111504 - mr.BASE:0x11153C - mr.BASE], 0x111504)]
    assert text[0] == "ldr r0, [sp, #4]" and "lsr r5, r0, #0x10" in text
    assert text[-4:] == ["lsr r0, r0, #0x10", "cmp r5, r0", "movhi r0, #1", "bhi #0x111540"]


@pytest.mark.parametrize("name", sorted(CASES))
def test_ns_rejects_old_and_selects_new_update(name, _quiet_faulthandler):
    mr = _ns()
    case = CASES[name]
    if not (case["old"].exists() and case["new"].exists() and case["base_exheader"].exists()):
        pytest.skip("빌드 파일이 없음")
    from k3ee.paths import ensure_boot9
    from k3ee.plaza_manual import read_plain_cia
    ensure_boot9()
    base_exheader = case["base_exheader"].read_bytes()
    old = mr.ns_uses_update_cxi(case["base"], read_plain_cia(case["old"])[3][0], base_exheader)
    new = mr.ns_uses_update_cxi(case["base"], read_plain_cia(case["new"])[3][0], base_exheader)
    assert old["lookups"][0] == new["lookups"][0] == {"title": f"{case['update']:016X}", "media": "sd"}
    assert not old["uses_update"] and old["update_remaster"] == old["base_remaster"] == remaster_for(case["base_version"])
    assert new["uses_update"] and new["update_remaster"] == remaster_for(case["new_version"]) > new["base_remaster"]


def test_plaza_update_that_works_on_hardware_passes_the_same_check(_quiet_faulthandler):
    """같은 모형이 실기 결과(T17: 광장 v14465의 설명서가 쓰임)와 맞는다: remaster 14 > 한국 본편 v5120의 5."""
    mr = _ns()
    base_exheader = EXTRACTED / "kor/0004001000027800_v5120/exheader.bin"
    if not (PLAZA.exists() and base_exheader.exists()):
        pytest.skip("광장 파일이 없음")
    from k3ee.paths import ensure_boot9
    from k3ee.plaza_manual import read_plain_cia
    ensure_boot9()
    result = mr.ns_uses_update_cxi(0x0004001000027800, read_plain_cia(PLAZA)[3][0], base_exheader.read_bytes())
    assert result["uses_update"] and (result["update_remaster"], result["base_remaster"]) == (14, 5)


@pytest.mark.parametrize("name", sorted(CASES))
def test_new_update_keeps_manual_and_program_bytes(name):
    """새 CIA: TMD·티켓 = 업데이트 ID·새 버전(본편보다 높음), 인증서·콘텐츠 ID 그대로, 콘텐츠 해시가 TMD와 맞고,
    설명서 콘텐츠는 바이트 그대로(Manual.bcma 해시 고정), 실행 파일은 remaster와 확장 헤더 해시만 바뀐다. 옛 파일은 그대로 남는다."""
    case = CASES[name]
    if not (case["old"].exists() and case["new"].exists()):
        pytest.skip("빌드 파일이 없음")
    import subprocess
    import tempfile
    from pathlib import Path

    from k3ee.paths import ROOT, ensure_boot9
    from k3ee.plaza_cia import TMD_TITLE_ID, TMD_VERSION, tmd_chunks
    from k3ee.plaza_manual import read_plain_cia
    ensure_boot9()
    assert hashlib.sha256(case["old"].read_bytes()).hexdigest() == case["old_sha"]
    assert hashlib.sha256(case["new"].read_bytes()).hexdigest() == case["new_sha"]
    old, new = read_plain_cia(case["old"]), read_plain_cia(case["new"])
    for (certs, ticket, tmd, contents), version in ((old, case["old_version"]), (new, case["new_version"])):
        assert struct.unpack_from(">QH", tmd, TMD_TITLE_ID)[0] == case["update"]
        assert struct.unpack_from(">H", tmd, TMD_VERSION)[0] == version
        assert struct.unpack_from(">Q", ticket, 0x140 + 0x9C)[0] == case["update"]
        assert struct.unpack_from(">H", ticket, 0x140 + 0xA6)[0] == version
        for c in tmd_chunks(tmd):
            data = contents[c["index"]]
            assert hashlib.sha256(data).digest() == bytes(tmd[c["at"] + 0x10:c["at"] + 0x30]) and len(data) == c["size"]
            assert not c["type"] & 1 and struct.unpack_from("<Q", data, 0x118)[0] == case["update"]
    assert case["new_version"] > case["base_version"] and remaster(new[3][0]) == remaster_for(case["new_version"])
    assert old[0] == new[0]                                                   # 인증서 사슬
    assert [c["id"] for c in tmd_chunks(old[2])] == [c["id"] for c in tmd_chunks(new[2])]
    assert old[3][1] == new[3][1]                                             # 설명서 CFA 바이트 그대로
    allowed = [(0x160, 0x180), (0x20E, 0x210)] + _code_patch_ranges(new[3][0], case.get("code_patches", []))
    assert all(any(lo <= a and b <= hi for lo, hi in allowed) for a, b in changed_ranges(old[3][0], new[3][0]))
    for address in case.get("code_patches", []):                              # 상한 = 새 버전의 주 버전
        at = code_range(new[3][0])[0] + address - 0x100000
        assert new[3][0][at] == case["new_version"] >> 10 and old[3][0][at] == 2
        assert new[3][0][at + 1:at + 4] == old[3][0][at + 1:at + 4]
    tool = ROOT / "tools/3dstool/3dstool.exe"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "m.cfa").write_bytes(new[3][1])
        subprocess.run([str(tool), "-xvtf", "cfa", str(work / "m.cfa"), "--romfs", str(work / "r.bin")], check=True, capture_output=True)
        subprocess.run([str(tool), "-xvtf", "romfs", str(work / "r.bin"), "--romfs-dir", str(work / "t")], check=True, capture_output=True)
        assert hashlib.sha256((work / "t" / "Manual.bcma").read_bytes()).hexdigest() == case["manual_sha"]


@pytest.mark.parametrize("path", sorted(PRESERVED), ids=lambda p: p.name)
def test_other_builds_are_untouched(path):
    if not path.exists():
        pytest.skip("빌드 파일이 없음")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == PRESERVED[path]
