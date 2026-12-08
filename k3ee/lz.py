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
            if start < 0:
                raise ValueError(f"LZ 스트림이 손상됐다(앞에 없는 자료 {disp}바이트 전을 가리킨다)")
            if disp >= length:
                out += out[start : start + length]
            else:                                   # 겹치는 복사: 마지막 disp바이트가 되풀이된다
                out += (out[start:] * (length // disp + 1))[:length]
    return bytes(out[:size])


def _match(data: bytes, a: int, b: int, limit: int) -> int:
    """data[a:]와 data[b:]가 앞에서부터 몇 바이트 같은지(3바이트는 같다고 알고 있다, limit까지)."""
    length = 3
    # 짧은 일치가 대부분이라 몇 바이트는 하나씩 보고, 길어지면 조각을 통째로 비교한다
    stop = min(limit, 8)
    while length < stop:
        if data[a + length] != data[b + length]:
            return length
        length += 1
    step = 32
    while length < limit:
        end = min(length + step, limit)
        if data[a + length : a + end] != data[b + length : b + end]:
            while data[a + length] == data[b + length]:      # 이 조각 안에 다른 바이트가 있다
                length += 1
            return length
        length = end
        step = min(step * 2, 0x4000)
    return length


def compress(data: bytes) -> bytes:
    """LZ11로 압축한다. 탐색 창 4096바이트, 가장 긴 일치를 고르는 단순 구현.

    고르는 규칙(출력 바이트가 여기에 달려 있다): 가까운 후보부터 보고, 더 긴 것만 바꾼다(같은 길이면 가까운 쪽),
    끝까지 맞으면 멈춘다. 이미 실기에서 확인한 산출물이 이 출력과 바이트까지 같아야 하므로 규칙을 바꾸지 않는다.
    빠르게 하려고 바꾼 것은 같은 답을 내는 것뿐이다: 지금까지의 최선보다 길어질 수 없는 후보는 그 길이 자리의
    한 바이트로 먼저 걸러내고, 긴 일치는 조각째 비교한다.
    """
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
            cands = heads.get(data[pos : pos + 3]) if pos + 3 <= n else None
            if cands:
                limit = min(n - pos, 0x10110)
                low = pos - 0x1000
                for i in range(len(cands) - 1, -1, -1):
                    cand = cands[i]
                    if cand < low:
                        break
                    # best_len < limit이 늘 성립한다(limit에 닿으면 멈춘다). 이 바이트가 다르면 best_len보다 길 수 없다
                    if best_len and data[cand + best_len] != data[pos + best_len]:
                        continue
                    length = _match(data, cand, pos, limit)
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
            for p in range(pos, min(pos + step, n - 2)):
                k = data[p : p + 3]
                chain = heads.get(k)
                if chain is None:
                    heads[k] = [p]
                else:
                    chain.append(p)
            pos += step
        out[flag_at] = flags
    out += b"\0" * (-len(out) % 4)
    return bytes(out)
