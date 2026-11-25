"""닌텐도 LZ 압축(LZ10/LZ11) 해제. 시스템 타이틀 RomFS의 `*_LZ.bin`이 이 형식이다."""

from __future__ import annotations


def decompress(data: bytes) -> bytes:
    """LZ10(0x10) 또는 LZ11(0x11) 스트림을 푼다. 헤더가 다르면 ValueError."""
    kind = data[0]
    if kind not in (0x10, 0x11):
        raise ValueError(f"LZ10/LZ11이 아니다 (첫 바이트 {kind:#04x})")
    size = int.from_bytes(data[1:4], "little")
    pos = 4
    if size == 0:
        size = int.from_bytes(data[4:8], "little")
        pos = 8
    out = bytearray()
    while len(out) < size:
        flags = data[pos]
        pos += 1
        for bit in range(8):
            if len(out) >= size:
                break
            if not flags & (0x80 >> bit):
                out.append(data[pos])
                pos += 1
                continue
            if kind == 0x10:
                b0, b1 = data[pos], data[pos + 1]
                pos += 2
                length = (b0 >> 4) + 3
                disp = ((b0 & 0xF) << 8 | b1) + 1
            else:
                b0 = data[pos]
                indicator = b0 >> 4
                if indicator == 0:
                    b1, b2 = data[pos + 1], data[pos + 2]
                    pos += 3
                    length = ((b0 & 0xF) << 4 | b1 >> 4) + 0x11
                    disp = ((b1 & 0xF) << 8 | b2) + 1
                elif indicator == 1:
                    b1, b2, b3 = data[pos + 1], data[pos + 2], data[pos + 3]
                    pos += 4
                    length = ((b0 & 0xF) << 12 | b1 << 4 | b2 >> 4) + 0x111
                    disp = ((b2 & 0xF) << 8 | b3) + 1
                else:
                    b1 = data[pos + 1]
                    pos += 2
                    length = indicator + 1
                    disp = ((b0 & 0xF) << 8 | b1) + 1
            start = len(out) - disp
            for i in range(length):
                out.append(out[start + i])
    return bytes(out[:size])


def compress(data: bytes) -> bytes:
    """LZ11로 압축한다. 탐색 창 4096바이트, 가장 긴 일치를 고르는 단순 구현."""
    n = len(data)
    if n < 0x1000000:
        out = bytearray([0x11]) + n.to_bytes(3, "little")
    else:
        out = bytearray([0x11, 0, 0, 0]) + n.to_bytes(4, "little")
    heads: dict[bytes, list[int]] = {}
    pos = 0
    while pos < n:
        flag_at = len(out)
        out.append(0)
        flags = 0
        for bit in range(8):
            if pos >= n:
                break
            best_len, best_disp = 0, 0
            key = data[pos : pos + 3]
            cands = heads.get(key) if len(key) == 3 else None
            if cands:
                limit = min(n - pos, 0x10110)
                for cand in reversed(cands):
                    if pos - cand > 0x1000:
                        break
                    length = 3
                    while length < limit and data[cand + length] == data[pos + length]:
                        length += 1
                    if length > best_len:
                        best_len, best_disp = length, pos - cand
                        if length == limit:
                            break
            if best_len >= 3:
                flags |= 0x80 >> bit
                disp = best_disp - 1
                if best_len <= 0x10:
                    out += bytes([(best_len - 1) << 4 | disp >> 8, disp & 0xFF])
                elif best_len <= 0x110:
                    v = best_len - 0x11
                    out += bytes([v >> 4, (v & 0xF) << 4 | disp >> 8, disp & 0xFF])
                else:
                    v = best_len - 0x111
                    out += bytes([0x10 | v >> 12, (v >> 4) & 0xFF, (v & 0xF) << 4 | disp >> 8, disp & 0xFF])
                step = best_len
            else:
                out.append(data[pos])
                step = 1
            for p in range(pos, pos + step):
                k = data[p : p + 3]
                if len(k) == 3:
                    heads.setdefault(k, []).append(p)
            pos += step
        out[flag_at] = flags
    out += b"\0" * (-len(out) % 4)
    return bytes(out)
