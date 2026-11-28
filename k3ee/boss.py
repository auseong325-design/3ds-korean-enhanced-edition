"""SpotPass(BOSS) 파일 풀기.

npdl에서 받은 파일은 `boss` 머리(0x28) 뒤가 AES-CTR(키슬롯 0x38, boot9.bin에서 나오는 키)로 암호화돼 있다.
카운터는 머리 0x1C의 12바이트 + 00000001. 풀면 내용 머리(0x132, 해시·서명) 다음에 페이로드 머리(0x13C)와 페이로드가 온다.
2026-11-28 테마숍 자료(docs/SHOP.md 3절)로 확인했다.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

CONTENT_HEADER = 0x132
PAYLOAD_HEADER = 0x13C


@dataclass
class BossPayload:
    program_id: int      # 자료를 받을 타이틀(예: 미국 테마숍 0x000400100002CD00)
    data_type: int
    ns_data_id: int
    version: int
    data: bytes


def decrypt(raw: bytes, boot9: Path) -> BossPayload:
    from pyctr.crypto import CryptoEngine, Keyslot

    if raw[:4] != b"boss":
        raise ValueError("BOSS 파일이 아니다")
    size = struct.unpack_from(">I", raw, 8)[0]
    counter = int.from_bytes(raw[0x1C:0x28] + b"\0\0\0\1", "big")
    engine = CryptoEngine(boot9=str(boot9))
    plain = engine.create_ctr_cipher(Keyslot.BOSS, counter).decrypt(raw[0x28:size])
    program, _, dtype, psize, nsid, version = struct.unpack_from(">QIIIII", plain, CONTENT_HEADER)
    start = CONTENT_HEADER + PAYLOAD_HEADER
    return BossPayload(program, dtype, nsid, version, plain[start:start + psize])
