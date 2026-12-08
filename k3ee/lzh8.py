"""닌텐도 3DS LZH8 자료를 읽고 쓴다."""

from __future__ import annotations

import heapq


def _words(data: bytes, width: int):
    value = count = 0
    mask = (1 << width) - 1
    for byte in data:
        value = (value << 8) | byte
        count += 8
        while count >= width:
            count -= width
            yield (value >> count) & mask
        value &= (1 << count) - 1


def decompress(data: bytes) -> bytes:
    if len(data) < 12 or data[0] != 0x40:
        raise ValueError("LZH8 헤더가 없습니다.")
    size = int.from_bytes(data[1:4], "little")
    at = 4
    if not size:
        size = int.from_bytes(data[4:8], "little")
        at += 4

    def tree(header: int, width: int) -> tuple[int, ...]:
        nonlocal at
        end = at + (int.from_bytes(data[at:at + header], "little") + 1) * 4
        if end > len(data):
            raise ValueError("LZH8 트리가 잘렸습니다.")
        nodes = (0, *_words(data[at + header:end], width))
        at = end
        return nodes

    lengths = tree(2, 9)
    distances = tree(1, 5)
    # The tree entries are stored MSB first. The payload is read MSB first
    # within each little-endian 32-bit word.
    if (len(data) - at) % 4:
        raise ValueError("LZH8 스트림의 32비트 단어가 잘렸습니다.")
    payload = b"".join(data[i:i + 4][::-1] for i in range(at, len(data), 4))
    stream = iter(_words(payload, 1))

    def symbol(nodes: tuple[int, ...], flag: int) -> int:
        index = 1
        while index < len(nodes):
            side = next(stream)
            node = nodes[index]
            index = (index & ~1) + 2 + 2 * (node & ((flag >> 1) - 1)) + side
            if node & (flag >> side):
                return nodes[index]
        raise ValueError("LZH8 트리 위치가 범위를 벗어납니다.")

    out = bytearray()
    try:
        while len(out) < size:
            code = symbol(lengths, 0x100)
            if code < 256:
                out.append(code)
                continue
            width = symbol(distances, 0x10)
            distance = 0
            if width:
                distance = 1
                for _ in range(width - 1):
                    distance = (distance << 1) | next(stream)
            distance += 1
            count = code - 253
            if distance > len(out) or len(out) + count > size:
                raise ValueError("LZH8 복사 범위가 올바르지 않습니다.")
            for _ in range(count):
                out.append(out[-distance])
    except (StopIteration, IndexError) as exc:
        raise ValueError("LZH8 스트림 또는 트리가 잘렸습니다.") from exc
    return bytes(out)


_WINDOW = 0x8000      # 거리 너비 기호 0~15(거리 1~32768)
_SHORTEST, _LONGEST = 3, 258   # 길이 기호 256~511 = 길이 3~258
_CANDIDATES = 48      # 한 자리에서 견줘 보는 앞 일치 후보 수(가까운 것부터)


def _tokens(data: bytes, longest: int) -> list[int | tuple[int, int]]:
    """탐욕 LZ77: 리터럴(int) 또는 (길이, 거리)."""
    from .lz import _match

    n = len(data)
    heads: dict[bytes, list[int]] = {}
    tokens: list[int | tuple[int, int]] = []
    pos = 0
    while pos < n:
        best_len = best_dist = 0
        cands = heads.get(data[pos:pos + 3]) if pos + 3 <= n else None
        if cands:
            limit = min(n - pos, longest)
            low = pos - _WINDOW
            for i in range(len(cands) - 1, max(-1, len(cands) - 1 - _CANDIDATES), -1):
                cand = cands[i]
                if cand < low:
                    break
                if best_len and data[cand + best_len] != data[pos + best_len]:
                    continue
                length = _match(data, cand, pos, limit)
                if length > best_len:
                    best_len, best_dist = length, pos - cand
                    if length == limit:
                        break
        if best_len >= _SHORTEST:
            tokens.append((best_len, best_dist))
            step = best_len
        else:
            tokens.append(data[pos])
            step = 1
        for p in range(pos, min(pos + step, n - 2)):
            key = data[p:p + 3]
            chain = heads.get(key)
            if chain is None:
                heads[key] = [p]
            else:
                chain.append(p)
        pos += step
    return tokens


def _code_lengths(freq: dict[int, int]) -> dict[int, int]:
    """허프만 부호 길이. 기호가 하나뿐이면 짝이 될 기호를 하나 더해 트리가 늘 두 갈래이게 한다."""
    freq = dict(freq)
    while len(freq) < 2:
        freq[next(s for s in range(512) if s not in freq)] = 0
    heap = [(count, index, (symbol,)) for index, (symbol, count) in enumerate(sorted(freq.items()))]
    heapq.heapify(heap)
    lengths = dict.fromkeys(freq, 0)
    order = len(heap)
    while len(heap) > 1:
        a, _, left = heapq.heappop(heap)
        b, _, right = heapq.heappop(heap)
        for symbol in left + right:
            lengths[symbol] += 1
        heapq.heappush(heap, (a + b, order, left + right))
        order += 1
    return lengths


def _tree(lengths: dict[int, int], width: int, flag: int) -> tuple[bytes, dict[int, tuple[int, int]]] | None:
    """부호 길이로 LZH8 트리 표(머리 포함)와 {기호: (부호, 비트 수)}를 만든다. 자리 차가 표현 범위를 넘으면 None.

    깊이마다 잎을 앞에, 안 마디를 뒤에 두고, 안 마디의 자식 짝을 다음 깊이에 같은 차례로 놓는다.
    그러면 안 마디의 자리 차는 그 깊이 안 마디 수보다 작다."""
    mask = (flag >> 1) - 1
    depth = max(lengths.values())
    by_depth = [sorted(s for s, length in lengths.items() if length == level) for level in range(depth + 1)]
    slots = [0, 0]                    # 칸 0은 쓰지 않는다. 칸 1은 뿌리
    codes: dict[int, tuple[int, int]] = {}
    level_nodes = [(1, 0)]            # 이 깊이의 안 마디들 (칸, 부호)
    for level in range(1, depth + 1):
        leaves = by_depth[level]
        first = len(slots)            # 늘 짝수: 자식 짝은 (짝수, 홀수) 칸
        if len(leaves) > 2 * len(level_nodes):
            raise ValueError("허프만 부호 길이가 트리를 이루지 않는다")
        slots.extend([0] * (2 * len(level_nodes)))
        children = []
        for index, (parent, code) in enumerate(level_nodes):
            pair = first + 2 * index
            offset = (pair - ((parent & ~1) + 2)) // 2
            if not 0 <= offset <= mask:
                return None
            value = offset
            for side in (0, 1):
                if 2 * index + side < len(leaves):   # 이 깊이의 앞 칸들이 잎이다
                    value |= flag >> side
            slots[parent] = value
            children += [(pair, code << 1), (pair + 1, code << 1 | 1)]
        for (slot, code), symbol in zip(children, leaves):
            slots[slot] = symbol
            codes[symbol] = (code, level)
        level_nodes = children[len(leaves):]
    if level_nodes:
        raise ValueError("허프만 부호 길이가 트리를 이루지 않는다")
    packed = bytearray()
    value = bits = 0
    for entry in slots[1:]:
        value = (value << width) | entry
        bits += width
        while bits >= 8:
            bits -= 8
            packed.append((value >> bits) & 0xFF)
        value &= (1 << bits) - 1
    if bits:
        packed.append((value << (8 - bits)) & 0xFF)
    header = 2 if width == 9 else 1
    packed.extend(bytes(-(len(packed) + header) % 4))
    words = (len(packed) + header) // 4 - 1
    if words >= 1 << (8 * header):
        return None
    return words.to_bytes(header, "little") + bytes(packed), codes


def compress(data: bytes) -> bytes:
    """LZH8로 압축한다(탐욕 LZ77 + 허프만). 트리가 형식에 담기지 않으면 가장 긴 일치를 줄여 다시 하고, 끝내 안 되면 store."""
    if not 0 < len(data) < 1 << 24:
        raise ValueError("LZH8에 넣을 자료 크기가 범위를 벗어납니다.")
    for longest in (_LONGEST, 130, 66, 34):
        tokens = _tokens(data, longest)
        length_freq: dict[int, int] = {}
        distance_freq: dict[int, int] = {}
        for token in tokens:
            if isinstance(token, int):
                length_freq[token] = length_freq.get(token, 0) + 1
            else:
                count, distance = token
                symbol = count + 253
                length_freq[symbol] = length_freq.get(symbol, 0) + 1
                width = (distance - 1).bit_length()
                distance_freq[width] = distance_freq.get(width, 0) + 1
        length_tree = _tree(_code_lengths(length_freq), 9, 0x100)
        distance_tree = _tree(_code_lengths(distance_freq), 5, 0x10)
        if length_tree is None or distance_tree is None:
            continue
        (length_table, length_codes), (distance_table, distance_codes) = length_tree, distance_tree
        out = bytearray()
        value = bits = 0
        for token in tokens:
            if isinstance(token, int):
                code, size = length_codes[token]
                value, bits = (value << size) | code, bits + size
            else:
                count, distance = token
                code, size = length_codes[count + 253]
                value, bits = (value << size) | code, bits + size
                extra = distance - 1
                width = extra.bit_length()
                code, size = distance_codes[width]
                value, bits = (value << size) | code, bits + size
                if width > 1:
                    value, bits = (value << (width - 1)) | (extra & ((1 << (width - 1)) - 1)), bits + width - 1
            while bits >= 8:
                bits -= 8
                out.append((value >> bits) & 0xFF)
            value &= (1 << bits) - 1
        if bits:
            out.append((value << (8 - bits)) & 0xFF)
        out.extend(bytes(-len(out) % 4))
        payload = b"".join(out[i:i + 4][::-1] for i in range(0, len(out), 4))
        packed = b"\x40" + len(data).to_bytes(3, "little") + length_table + distance_table + payload
        if decompress(packed) != data:
            raise ValueError("LZH8 압축 결과가 원본으로 풀리지 않는다")
        return packed
    return store(data)


def store(data: bytes) -> bytes:
    """압축 대신 완전 이진 트리의 8비트 리터럴로 LZH8에 담는다."""
    if not 0 < len(data) < 1 << 24:
        raise ValueError("LZH8에 넣을 자료 크기가 범위를 벗어납니다.")
    # 완전 이진 트리에서 왼쪽과 오른쪽 선택 비트가 그대로 바이트 값이다.
    nodes = [index - index // 2 - 1 | (0x180 if index >= 128 else 0) for index in range(1, 256)]
    packed = bytearray()
    value = count = 0
    for entry in (*nodes, *range(256)):
        value = (value << 9) | entry
        count += 9
        while count >= 8:
            count -= 8
            packed.append((value >> count) & 255)
        value &= (1 << count) - 1
    if count:
        packed.append(value << (8 - count))
    packed.extend(bytes(-(len(packed) + 2) % 4))
    tree = ((len(packed) + 2) // 4 - 1).to_bytes(2, "little") + packed
    # 복사 명령에만 필요한 거리 트리는 0과 1을 갖는 최소 트리로 둔다.
    distances = bytes.fromhex("00 c0 02 00")
    padded = data + bytes(-len(data) % 4)
    words = b"".join(padded[i:i + 4][::-1] for i in range(0, len(padded), 4))
    return b"\x40" + len(data).to_bytes(3, "little") + tree + distances + words
