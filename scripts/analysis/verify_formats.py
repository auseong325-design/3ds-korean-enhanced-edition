r"""풀어 둔 실제 타이틀로 LZ11·darc·MSBT 읽기/쓰기 왕복을 확인한다(추출물이 있어야 한다).

사용: .venv\Scripts\python.exe scripts\analysis\verify_formats.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from k3ee.darc import read_darc, replace_in_darc  # noqa: E402
from k3ee.lz import compress, decompress  # noqa: E402
from k3ee.msbt import _read_txt2, _sections, decode_text, encode_text, patch_msbt, read_msbt  # noqa: E402
from k3ee.paths import EXTRACTED  # noqa: E402

for _s in (sys.stdout, sys.stderr):
    _s.reconfigure(errors="replace")


def text_roundtrip_failures(msbt: bytes) -> int:
    bad = 0
    for magic, start, size in _sections(msbt):
        if magic == b"TXT2":
            bad += sum(1 for raw in _read_txt2(msbt[start : start + size]) if encode_text(decode_text(raw)) != raw)
    return bad


def main() -> int:
    ok = True

    def check(name: str, cond: bool) -> None:
        nonlocal ok
        ok &= cond
        print(f"[{'OK' if cond else '실패'}] {name}")

    raw = (EXTRACTED / "kor/0004001000027000_v7168/romfs/message_KR_LZ.bin").read_bytes()
    darc = decompress(raw)
    t = time.time()
    packed = compress(darc)
    print(f"     LZ11 압축 {len(darc)} -> {len(packed)} (원본 {len(raw)}), {time.time() - t:.1f}초")
    check("LZ11 압축 후 해제하면 원본", decompress(packed) == darc)
    check("darc: 바꾼 것 없이 다시 쓰면 동일", replace_in_darc(darc, {}) == darc)

    files = read_darc(darc)
    key = "message_mset/KR_Hangeul/mset.msbt"
    mset = files[key]
    home = decompress((EXTRACTED / "kor/000400300000A902_v15361/romfs/message/KR_Hangeul/menu_msbt_LZ.bin").read_bytes())
    home_us = decompress((EXTRACTED / "usa/0004003000008F02_v30720/romfs/message/US_English/menu_msbt_LZ.bin").read_bytes())
    cave = (EXTRACTED / "jpn/000400100002BF00_v3072/romfs/message/US_English/cave.msbt").read_bytes()
    for name, data in (("mset KR", mset), ("HOME KR", home), ("HOME US", home_us), ("cave US", cave)):
        check(f"MSBT {name}: 문자열 표기 왕복", text_roundtrip_failures(data) == 0)
        check(f"MSBT {name}: 바꾼 것 없이 다시 쓰면 동일", patch_msbt(data, {}) == data)

    patched = patch_msbt(mset, {"top_nnid": "닌텐도 네트워크 ID 설정"})
    before, after = read_msbt(mset), read_msbt(patched)
    check("MSBT 패치: 지정한 레이블만 바뀜", [k for k in before if before[k] != after[k]] == ["top_nnid"])
    darc2 = replace_in_darc(darc, {key: patched})
    files2 = read_darc(darc2)
    check("darc 교체: 대상만 바뀜", files2[key] == patched and all(files2[k] == v for k, v in files.items() if k != key))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
