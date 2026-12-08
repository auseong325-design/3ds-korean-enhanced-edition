"""닌텐도 허프만 압축(머리 0x24 = 4비트, 0x28 = 8비트) 풀기. 어느새 교환 일기의 `*.rldat.l`이 이 형식이다.

머리 4바이트: 하위 4비트가 자료 단위(4 또는 8), 위 24비트가 풀린 크기. 이어서 트리 크기 바이트(n → (n+1)*2바이트),
트리, 그다음 32비트 리틀엔디언 낱말들을 최상위 비트부터 읽는다. 트리 마디: 하위 6비트 = 자식 위치 오프셋,
비트 7 = 왼쪽(0) 자식이 잎, 비트 6 = 오른쪽(1) 자식이 잎. 자식 쌍의 위치 = (마디 위치 & ~1) + 오프셋*2 + 2.
"""
from __future__ import annotations

import struct


def decompress(data: bytes) -> bytes:
    kind = data[0]
    if kind not in (0x24, 0x28):
        raise ValueError(f"허프만 압축이 아니다: {kind:#x}")
    bits = kind & 0x0F
    size = struct.unpack_from("<I", data, 0)[0] >> 8
    tree_at = 4
    tree_len = (data[tree_at] + 1) * 2
    stream = tree_at + tree_len
    out = bytearray()
    half = None
    node = tree_at + 1
    pos = stream
    while len(out) < size:
        word = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        for i in range(31, -1, -1):
            bit = (word >> i) & 1
            value = data[node]
            child = (node & ~1) + (value & 0x3F) * 2 + 2
            leaf = value & (0x80 >> bit)
            node = child + bit
            if leaf:
                symbol = data[node]
                node = tree_at + 1
                if bits == 8:
                    out.append(symbol)
                else:
                    if half is None:
                        half = symbol & 0x0F
                    else:
                        out.append(half | (symbol & 0x0F) << 4)
                        half = None
                if len(out) >= size:
                    break
    return bytes(out[:size])


def encode_with_tree(template: bytes, raw: bytes) -> bytes:
    """8비트 허프만 템플릿의 문자표로 새 자료를 인코딩한다."""
    if template[0] != 0x28 or not 0 < len(raw) < 1 << 24:
        raise ValueError("잘못된 8비트 허프만 템플릿 또는 길이")
    tree_end = 4 + (template[4] + 1) * 2
    codes: dict[int, tuple[int, int]] = {}

    def visit(at: int, code: int, count: int) -> None:
        value = template[at]
        pair = (at & ~1) + (value & 0x3F) * 2 + 2
        if pair + 1 >= tree_end or count >= 32:
            raise ValueError("허프만 트리를 인코딩에 사용할 수 없습니다.")
        for bit in (0, 1):
            chosen = (code << 1) | bit
            if value & (0x80 >> bit):
                symbol = template[pair + bit]
                if symbol not in codes or count + 1 < codes[symbol][1]:
                    codes[symbol] = chosen, count + 1
            else:
                visit(pair + bit, chosen, count + 1)

    visit(5, 0, 0)
    if missing := set(raw) - codes.keys():
        raise ValueError(f"허프만 트리에 없는 기호 {sorted(missing)}")
    out = bytearray(b"\x28" + len(raw).to_bytes(3, "little") + template[4:tree_end])
    word = bits = 0
    for byte in raw:
        code, count = codes[byte]
        word = (word << count) | code
        bits += count
        if bits >= 32:
            bits -= 32
            out += (word >> bits).to_bytes(4, "little")
            word &= (1 << bits) - 1
    if bits:
        out += (word << (32 - bits)).to_bytes(4, "little")
    return bytes(out)
