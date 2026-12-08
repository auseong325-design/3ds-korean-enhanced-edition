"""3DS GPU 텍스처(8×8 타일, Z순서, 아래→위)와 BCLIM 변환. RGBA8/RGBA4/RGBA5551/RGB565/RGB8/LA8/LA4/L8/A8/L4/A4/ETC1/ETC1A4."""
from __future__ import annotations

import struct

from PIL import Image

FORMATS = {0: "L8", 1: "A8", 2: "LA4", 3: "LA8", 4: "HILO8", 5: "RGB565", 6: "RGB8", 7: "RGBA5551",
           8: "RGBA4", 9: "RGBA8", 10: "ETC1", 11: "ETC1A4", 12: "L4", 13: "A4"}
BPP = {"L8": 8, "A8": 8, "LA4": 8, "LA8": 16, "HILO8": 16, "RGB565": 16, "RGB8": 24, "RGBA5551": 16,
       "RGBA4": 16, "RGBA8": 32, "ETC1": 4, "ETC1A4": 8, "L4": 4, "A4": 4}
_Z = [(sum(((i >> (2 * b)) & 1) << b for b in range(3)), sum(((i >> (2 * b + 1)) & 1) << b for b in range(3)))
      for i in range(64)]


def _pixel(fmt: str, raw: bytes, i: int):
    if fmt == "RGBA8":
        a, b, g, r = raw[i * 4:i * 4 + 4]
        return r, g, b, a
    if fmt == "RGB8":
        b, g, r = raw[i * 3:i * 3 + 3]
        return r, g, b, 255
    if fmt in ("RGBA4", "RGBA5551", "RGB565", "LA8", "HILO8"):
        v = struct.unpack_from("<H", raw, i * 2)[0]
        if fmt == "RGBA4":
            return tuple(((v >> s) & 15) * 17 for s in (12, 8, 4, 0))
        if fmt == "RGBA5551":
            return ((v >> 11) & 31) * 255 // 31, ((v >> 6) & 31) * 255 // 31, ((v >> 1) & 31) * 255 // 31, (v & 1) * 255
        if fmt == "RGB565":
            return ((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31, 255
        if fmt == "LA8":
            return v >> 8, v >> 8, v >> 8, v & 255
        return v >> 8, v & 255, 0, 255
    if fmt == "L8":
        return raw[i], raw[i], raw[i], 255
    if fmt == "A8":
        return 255, 255, 255, raw[i]
    if fmt == "LA4":
        return (raw[i] >> 4) * 17, (raw[i] >> 4) * 17, (raw[i] >> 4) * 17, (raw[i] & 15) * 17
    if fmt in ("L4", "A4"):
        v = ((raw[i // 2] >> (4 * (i & 1))) & 15) * 17
        return (v, v, v, 255) if fmt == "L4" else (255, 255, 255, v)
    raise ValueError(fmt)


_ETC_MOD = [(2, 8), (5, 17), (9, 29), (13, 42), (18, 60), (24, 80), (33, 106), (47, 183)]


def _etc1_block(block: int):
    """64비트 ETC1 블록 → 4×4 RGB(열 우선 인덱스 x*4+y)."""
    def ext(v, bits):
        return (v << (8 - bits)) | (v >> (2 * bits - 8))
    diff = (block >> 33) & 1
    flip = (block >> 32) & 1
    if diff:
        def sgn(v):
            return v - 8 if v & 4 else v
        r1, g1, b1 = (block >> 59) & 31, (block >> 51) & 31, (block >> 43) & 31
        r2, g2, b2 = r1 + sgn((block >> 56) & 7), g1 + sgn((block >> 48) & 7), b1 + sgn((block >> 40) & 7)
        base = [(ext(r1, 5), ext(g1, 5), ext(b1, 5)), (ext(r2 & 31, 5), ext(g2 & 31, 5), ext(b2 & 31, 5))]
    else:
        base = [(ext((block >> 60) & 15, 4), ext((block >> 52) & 15, 4), ext((block >> 44) & 15, 4)),
                (ext((block >> 56) & 15, 4), ext((block >> 48) & 15, 4), ext((block >> 40) & 15, 4))]
    tables = [(block >> 37) & 7, (block >> 34) & 7]
    out = []
    for x in range(4):
        for y in range(4):
            k = x * 4 + y
            sub = (y >= 2) if flip else (x >= 2)
            lsb, msb = (block >> k) & 1, (block >> (k + 16)) & 1
            small, big = _ETC_MOD[tables[sub]]
            delta = (small, big, -small, -big)[msb * 2 + lsb]
            out.append(tuple(max(0, min(255, c + delta)) for c in base[sub]))
    return out


def decode(raw: bytes, width: int, height: int, fmt: str) -> Image.Image:
    img = Image.new("RGBA", (width, height))
    px = img.load()
    if fmt in ("ETC1", "ETC1A4"):
        step = 16 if fmt == "ETC1A4" else 8
        pos = 0
        for ty in range(0, height, 8):
            for tx in range(0, width, 8):
                for sub in range(4):
                    bx, by = tx + (sub & 1) * 4, ty + (sub >> 1) * 4
                    alpha = struct.unpack_from("<Q", raw, pos)[0] if step == 16 else None
                    block = struct.unpack_from("<Q", raw, pos + (8 if step == 16 else 0))[0]
                    pos += step
                    for k, rgb in enumerate(_etc1_block(block)):
                        x, y = k // 4, k % 4
                        a = ((alpha >> (4 * (x * 4 + y))) & 15) * 17 if alpha is not None else 255
                        if bx + x < width and by + y < height:
                            px[bx + x, by + y] = (*rgb, a)
        return img.transpose(Image.FLIP_TOP_BOTTOM)
    i = 0
    for ty in range(0, height, 8):
        for tx in range(0, width, 8):
            for k in range(64):
                x, y = tx + _Z[k][0], ty + _Z[k][1]
                if x < width and y < height:
                    px[x, y] = _pixel(fmt, raw, i)
                i += 1
    return img.transpose(Image.FLIP_TOP_BOTTOM)


def _etc1_encode_block(pixels) -> int:
    """4×4 RGB(열 우선 x*4+y, _etc1_block과 같은 순서) → 64비트 ETC1 블록. 두 반쪽의 평균색을 바탕색으로 쓰고
    (차이가 작으면 5비트+차분, 크면 4비트씩) 반쪽마다 보정표 8개 중 오차가 가장 작은 것을 고른다."""
    def ext(v, bits):
        return (v << (8 - bits)) | (v >> (2 * bits - 8))

    best = None
    for flip in (0, 1):
        halves = [[], []]
        for k in range(16):
            x, y = k // 4, k % 4
            halves[(y >= 2) if flip else (x >= 2)].append(k)
        avg = [[sum(pixels[k][c] for k in half) / 8 for c in range(3)] for half in halves]
        q5 = [[min(31, int(v * 31 / 255 + 0.5)) for v in a] for a in avg]
        d = [q5[1][c] - q5[0][c] for c in range(3)]
        if all(-4 <= v <= 3 for v in d):
            diff = 1
            base = [[ext(v, 5) for v in q5[0]], [ext(v, 5) for v in q5[1]]]
            bits = sum(((q5[0][c] << 3) | (d[c] & 7)) << s for c, s in zip(range(3), (56, 48, 40)))
        else:
            diff = 0
            q4 = [[min(15, int(v * 15 / 255 + 0.5)) for v in a] for a in avg]
            base = [[ext(v, 4) for v in q4[0]], [ext(v, 4) for v in q4[1]]]
            bits = sum(((q4[0][c] << 4) | q4[1][c]) << s for c, s in zip(range(3), (56, 48, 40)))
        total, tables, selectors = 0, [], 0
        for sub in (0, 1):
            choice = None
            for table, (small, big) in enumerate(_ETC_MOD):
                err, sel = 0, 0
                for k in halves[sub]:
                    pr, pg, pb = pixels[k]
                    best_e, best_i = None, 0
                    for i, delta in enumerate((small, big, -small, -big)):
                        e = 0
                        for c, v in zip(base[sub], (pr, pg, pb)):
                            got = c + delta
                            got = 0 if got < 0 else 255 if got > 255 else got
                            e += (got - v) * (got - v)
                        if best_e is None or e < best_e:
                            best_e, best_i = e, i
                    err += best_e
                    sel |= (best_i & 1) << k | (best_i >> 1) << (k + 16)
                if choice is None or err < choice[0]:
                    choice = (err, table, sel)
            total += choice[0]
            tables.append(choice[1])
            selectors |= choice[2]
        block = bits | tables[0] << 37 | tables[1] << 34 | diff << 33 | flip << 32 | selectors
        if best is None or total < best[0]:
            best = (total, block)
    return best[1]


def _encode_etc1(img: Image.Image, alpha: bool, original: bytes | None, reference: bytes | None) -> bytes:
    """이미 위아래를 뒤집은 그림을 ETC1(A4)으로. original을 주면 풀었을 때 화소가 그대로인 블록은 원래 바이트를 둔다."""
    width, height = img.size
    px = img.load()
    step = 16 if alpha else 8
    out = bytearray()
    pos = 0
    for ty in range(0, height, 8):
        for tx in range(0, width, 8):
            for sub in range(4):
                bx, by = tx + (sub & 1) * 4, ty + (sub >> 1) * 4
                want = [px[bx + k // 4, by + k % 4] for k in range(16)]
                if original is not None:
                    old = original[pos:pos + step]
                    old_rgb = _etc1_block(struct.unpack_from("<Q", old, step - 8)[0])
                    old_a = struct.unpack_from("<Q", old, 0)[0] if alpha else None
                    same = all(tuple(w[:3]) == tuple(o) and (not alpha or ((old_a >> (4 * k)) & 15) * 17 == w[3])
                               for k, (w, o) in enumerate(zip(want, old_rgb)))
                    if same:
                        out += old
                        pos += step
                        continue
                if alpha:
                    out += struct.pack("<Q", sum(((w[3] + 8) // 17) << (4 * k) for k, w in enumerate(want)))
                if reference is not None:
                    rgb = reference[pos + step - 8:pos + step]
                    ref_rgb = _etc1_block(struct.unpack("<Q", rgb)[0])
                    if all(w[:3] == r for w, r in zip(want, ref_rgb)):
                        out += rgb
                        pos += step
                        continue
                out += struct.pack("<Q", _etc1_encode_block([w[:3] for w in want]))
                pos += step
    return bytes(out)


def encode(img: Image.Image, fmt: str, original: bytes | None = None, *, reference: bytes | None = None) -> bytes:
    """모든 형식(HILO8 제외). ETC1·ETC1A4는 간단한 압축기를 쓰며, original(같은 크기의 원래 데이터)을 주면
    바뀌지 않은 블록은 원래 바이트를 그대로 둔다. 같은 배치의 reference를 주면 그쪽과 일치하는 RGB 블록도 그대로 쓴다."""
    img = img.convert("RGBA").transpose(Image.FLIP_TOP_BOTTOM)
    if fmt in ("ETC1", "ETC1A4"):
        if reference is not None and len(reference) != img.width * img.height * BPP[fmt] // 8:
            raise ValueError("참조 텍스처 크기가 다름")
        return _encode_etc1(img, fmt == "ETC1A4", original, reference)
    width, height = img.size
    px = img.load()
    out = bytearray()
    nibble = None
    for ty in range(0, height, 8):
        for tx in range(0, width, 8):
            for k in range(64):
                r, g, b, a = px[tx + _Z[k][0], ty + _Z[k][1]]
                lum = (r * 299 + g * 587 + b * 114) // 1000
                if fmt == "RGBA8":
                    out += bytes((a, b, g, r))
                elif fmt == "RGBA4":
                    out += struct.pack("<H", (r >> 4) << 12 | (g >> 4) << 8 | (b >> 4) << 4 | a >> 4)
                elif fmt == "RGBA5551":
                    out += struct.pack("<H", (r >> 3) << 11 | (g >> 3) << 6 | (b >> 3) << 1 | (a >= 128))
                elif fmt == "RGB565":
                    out += struct.pack("<H", (r >> 3) << 11 | (g >> 2) << 5 | b >> 3)
                elif fmt == "LA8":
                    out += bytes((a, lum))
                elif fmt == "LA4":
                    out.append((lum >> 4) << 4 | a >> 4)
                elif fmt == "L8":
                    out.append(lum)
                elif fmt == "A8":
                    out.append(a)
                elif fmt in ("A4", "L4"):
                    v = (a if fmt == "A4" else lum) >> 4
                    if nibble is None:
                        nibble = v
                    else:
                        out.append(nibble | v << 4)
                        nibble = None
                else:
                    raise ValueError(f"인코딩 미지원: {fmt}")
    return bytes(out)


def bclim_info(data: bytes):
    """(너비, 높이, 형식 이름, 이미지 바이트 수). imag 블록은 끝 0x28바이트에 있다."""
    footer = data[-0x28:]
    if footer[:4] != b"CLIM" or footer[0x14:0x18] != b"imag":
        raise ValueError("BCLIM이 아님")
    width, height, fmt = struct.unpack_from("<HHI", footer, 0x1C)
    size = struct.unpack_from("<I", footer, 0x24)[0]
    return width, height, FORMATS[fmt], size


def bclim_decode(data: bytes) -> Image.Image:
    width, height, fmt, size = bclim_info(data)
    return decode(data[:size], width, height, fmt)


def bclim_replace(data: bytes, img: Image.Image) -> bytes:
    width, height, fmt, size = bclim_info(data)
    if img.size != (width, height):
        raise ValueError("크기가 다름")
    raw = encode(img, fmt)
    if len(raw) != size:
        raise ValueError("이미지 바이트 수가 다름")
    return raw + data[size:]
