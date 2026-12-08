r"""버전만 올린 자작 업데이트 CIA를 원본과 다시 읽어 대조하고, 순정 NS 재현으로 원본 거부·새 버전 선택을 확인한다.

    .venv\Scripts\python.exe scripts\check_update_bump.py flipnote      v17 ↔ v3073
    .venv\Scripts\python.exe scripts\check_update_bump.py swapdoodle    v1024 ↔ v5120
    .venv\Scripts\python.exe scripts\check_update_bump.py mario-photo   v1024 ↔ v1025

결과: workspace/build/update-bump/<이름>.json. 문제가 있으면 끝 코드 1.
"""
from __future__ import annotations

import hashlib
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(errors="replace")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from k3ee.paths import BUILD, EXTRACTED, ensure_boot9  # noqa: E402

TOOL = ROOT / "tools" / "3dstool" / "3dstool.exe"
CASES = {
    "flipnote": {"base": 0x00040000000C6600, "update": 0x0004000E000C6600, "base_version": 2128,
                 "base_exheader": EXTRACTED / "usa" / "00040000000C6600_v2128" / "exheader.bin",
                 "old": BUILD / "flipnote/cia/flipnote-update-kor-v17.cia", "new": BUILD / "flipnote/cia/flipnote-update-kor-v3073.cia",
                 "code_patches": [0x17E9E4, 0x17DBC4]},       # 앱의 업데이트 버전 상한(docs/FLIPNOTE.md 8절)
    "swapdoodle": {"base": 0x00040000001A2C00, "update": 0x0004000E001A2C00, "base_version": 4176,
                   "base_exheader": EXTRACTED / "jpn" / "00040000001A2C00_v4176" / "exheader.bin",
                   "old": BUILD / "swapdoodle-manual/cia/swapdoodle-manual-kor.cia",
                   "new": BUILD / "swapdoodle-manual/cia/swapdoodle-manual-kor-v5120.cia"},
    "mario-photo": {"base": 0x0004000000130500, "update": 0x0004000E00130500, "base_version": 0,
                    "base_exheader": EXTRACTED / "usa" / "0004000000130500_v0" / "exheader.bin",
                    "old": BUILD / "mario-photo-manual/cia/mario-photo-manual-kor.cia",
                    "new": BUILD / "mario-photo-manual/cia/mario-photo-manual-kor-v1025.cia"},
}
CERTS_END, TICKET_TITLE, TICKET_VERSION = None, 0x140 + 0x9C, 0x140 + 0xA6


def manual_bytes(cfa: bytes, work: Path) -> bytes:
    (work / "m.cfa").write_bytes(cfa)
    subprocess.run([str(TOOL), "-xvtf", "cfa", str(work / "m.cfa"), "--romfs", str(work / "romfs.bin")], check=True, capture_output=True)
    subprocess.run([str(TOOL), "-xvtf", "romfs", str(work / "romfs.bin"), "--romfs-dir", str(work / "tree")], check=True, capture_output=True)
    return (work / "tree" / "Manual.bcma").read_bytes()


def check(name: str) -> dict:
    from k3ee import manual_route
    from k3ee.plaza_cia import TMD_TITLE_ID, TMD_VERSION, tmd_chunks
    from k3ee.plaza_manual import read_plain_cia
    from k3ee.update_version import changed_ranges, remaster

    case = CASES[name]
    ensure_boot9()
    old, new = read_plain_cia(case["old"]), read_plain_cia(case["new"])
    report: dict = {"old": str(case["old"]), "new": str(case["new"]), "problems": []}
    problems = report["problems"]
    for label, (certs, ticket, tmd, contents), path in (("old", old, case["old"]), ("new", new, case["new"])):
        info = {"bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "tmd_title": f"{struct.unpack_from('>Q', tmd, TMD_TITLE_ID)[0]:016X}",
                "tmd_version": struct.unpack_from(">H", tmd, TMD_VERSION)[0],
                "ticket_title": f"{struct.unpack_from('>Q', ticket, TICKET_TITLE)[0]:016X}",
                "ticket_version": struct.unpack_from(">H", ticket, TICKET_VERSION)[0],
                "contents": []}
        for c in tmd_chunks(tmd):
            data = contents[c["index"]]
            ok = hashlib.sha256(data).digest() == bytes(tmd[c["at"] + 0x10:c["at"] + 0x30]) and len(data) == c["size"]
            info["contents"].append({"index": c["index"], "id": f"{c['id']:08x}", "type": c["type"], "size": c["size"],
                                     "sha256": hashlib.sha256(data).hexdigest(), "tmd_hash_ok": ok,
                                     "program_id": f"{struct.unpack_from('<Q', data, 0x118)[0]:016X}",
                                     "partition_id": f"{struct.unpack_from('<Q', data, 0x108)[0]:016X}"})
            if not ok:
                problems.append(f"{label} 콘텐츠 {c['index']}의 크기·해시가 TMD와 다르다")
            if c["type"] & 1:
                problems.append(f"{label} 콘텐츠 {c['index']}에 암호화 표시")
        info["remaster"] = remaster(contents[0])
        report[label] = info
        if info["tmd_title"] != info["ticket_title"] or info["tmd_title"] != f"{case['update']:016X}":
            problems.append(f"{label} TMD·티켓 타이틀 ID가 업데이트 ID가 아니다")
        if info["tmd_version"] != info["ticket_version"]:
            problems.append(f"{label} TMD·티켓 버전이 다르다")
    o, n = report["old"], report["new"]
    if old[0] != new[0]:
        problems.append("인증서 사슬이 다르다")
    if [c["id"] for c in o["contents"]] != [c["id"] for c in n["contents"]]:
        problems.append("콘텐츠 ID가 다르다")
    report["content1_identical"] = old[3][1] == new[3][1]
    if not report["content1_identical"]:
        problems.append("설명서 콘텐츠(1)가 바이트까지 같지 않다")
    diff = changed_ranges(old[3][0], new[3][0])
    report["content0_changed_ranges"] = [[f"{a:#x}", f"{b:#x}"] for a, b in diff]
    allowed = [(0x160, 0x180), (0x20E, 0x210)]                  # NCCH 확장 헤더 해시, 확장 헤더 remaster
    if case.get("code_patches"):                                # 코드 패치: 그 명령어, ExeFS 파일 해시, NCCH의 ExeFS 해시
        from k3ee.update_version import code_range
        start = code_range(new[3][0])[0]
        exefs = struct.unpack_from("<I", new[3][0], 0x1A0)[0] * 0x200
        allowed += [(start + a - 0x100000, start + a - 0x100000 + 4) for a in case["code_patches"]]
        allowed += [(exefs + 0xC0, exefs + 0x200), (0x1C0, 0x1E0)]
        report["code_patches"] = [f"{a:#x}" for a in case["code_patches"]]
    if any(not any(lo <= a and b <= hi for lo, hi in allowed) for a, b in diff):
        problems.append(f"콘텐츠 0이 remaster·확장 헤더 해시 말고도 바뀌었다: {report['content0_changed_ranges']}")
    with tempfile.TemporaryDirectory() as tmp:
        a, b = Path(tmp) / "a", Path(tmp) / "b"
        a.mkdir(), b.mkdir()
        old_manual, new_manual = manual_bytes(old[3][1], a), manual_bytes(new[3][1], b)
        report["manual_identical"] = old_manual == new_manual
        report["manual_sha256"] = hashlib.sha256(new_manual).hexdigest()
    if not report["manual_identical"]:
        problems.append("Manual.bcma가 다르다")
    if n["tmd_version"] <= case["base_version"]:
        problems.append("새 TMD 버전이 본편보다 높지 않다")
    if manual_route.available():
        base_exheader = case["base_exheader"].read_bytes()
        report["ns_old"] = manual_route.ns_uses_update_cxi(case["base"], old[3][0], base_exheader)
        report["ns_new"] = manual_route.ns_uses_update_cxi(case["base"], new[3][0], base_exheader)
        if report["ns_old"]["uses_update"]:
            problems.append("NS 재현: 원본도 쓰인다고 나온다(원인 판단이 틀렸다)")
        if not report["ns_new"]["uses_update"]:
            problems.append("NS 재현: 새 버전을 쓰지 않는다")
    else:
        report["ns"] = "NS 코드가 없어 재현하지 못함"
    out = BUILD / "update-bump" / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    name = sys.argv[1]
    report = check(name)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
