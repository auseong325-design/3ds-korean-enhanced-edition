"""전국도감 Pro의 글리프 그룹 형식 CFNA 3.0에 한글을 추가한다."""

from __future__ import annotations

import struct

from PIL import Image

from . import bcfnt, huffman, mario_photo


def _align4(data: bytes) -> bytes:
    return data + bytes(-len(data) % 4)


def sheet_tree(data: bytes) -> bytes:
    finf = 20 + struct.unpack_from("<I", data, 24)[0]
    tglp = struct.unpack_from("<I", data, finf + 16)[0] - 8
    offset = struct.unpack_from("<I", data, tglp + 28)[0]
    length = struct.unpack_from("<I", data, offset)[0]
    return data[offset + 4:offset + 4 + length]


def _bitmap_glyph(bitmap: list[int], bitmap_width: int, top: int, cell_width: int,
                  cell_height: int) -> list[list[tuple[int, int]]]:
    """한 행이 정수 하나(가장 높은 비트가 왼쪽 화소)인 1비트 글리프를 셀의 top행부터 놓는다."""
    if top < 0 or top + len(bitmap) > cell_height:
        raise ValueError("비트맵 글리프가 셀 높이를 넘습니다.")
    outside = (1 << max(0, bitmap_width - cell_width)) - 1         # 셀 폭 밖에 놓일 오른쪽 비트
    if any(row & outside for row in bitmap):
        raise ValueError("비트맵 글리프가 셀 폭을 넘습니다.")
    image = [[(15, 0)] * cell_width for _ in range(cell_height)]
    for y, row in enumerate(bitmap, top):
        image[y] = [(15, 15 if x < bitmap_width and row >> (bitmap_width - 1 - x) & 1 else 0) for x in range(cell_width)]
    return image


_FAINT = 2       # 행의 가장 진한 알파가 이 값 이하면 빈 행으로 본다(줄인 글꼴의 번진 화소)


def _inked_rows(image: list[list[tuple[int, int]]]) -> list[int]:
    return [y for y, row in enumerate(image) if max(alpha for _, alpha in row) > _FAINT]


def _vowel_top(image: list[list[tuple[int, int]]]) -> int:
    """｢으｣ 글리프에서 맨 아래 획 덩어리(ㅡ)가 시작하는 행. ㅇ과 ㅡ 사이에는 빈 행이 있어야 한다."""
    inked = _inked_rows(image)
    if not inked:
        raise ValueError("｢으｣ 글리프가 비어 있다")
    top = inked[-1]
    while top - 1 in inked:
        top -= 1
    if top == inked[0]:
        raise ValueError("｢으｣ 글리프에서 ㅇ과 ㅡ 사이의 빈 행을 찾지 못했다")
    return top


def _upper_part(image: list[list[tuple[int, int]]], vowel_top: int) -> list[list[tuple[int, int]]]:
    """음절 글리프(자음 + 아래 ㅡ)에서 vowel_top행부터 아래(ㅡ)를 지우고, 남은 자음을 원래 글자 높이의 가운데로 옮긴다.
    ｢그·크｣처럼 자음의 세로획이 ㅡ에 닿는 글자도 같은 행에서 자른다."""
    inked = _inked_rows(image)
    upper = [y for y in inked if y < vowel_top]
    if not upper or inked[-1] < vowel_top:
        raise ValueError("음절 글리프가 자음 + 아래 ㅡ 꼴이 아니다")
    shift = round((inked[0] + inked[-1]) / 2 - (upper[0] + upper[-1]) / 2)
    blank = [(value, 0) for value, _ in image[0]]
    result = [list(blank) for _ in image]
    for y in range(vowel_top):
        if not 0 <= y + shift < len(image):
            if max(alpha for _, alpha in image[y]):
                raise ValueError("자음을 옮기면 셀 밖으로 나간다")
            continue
        result[y + shift] = list(image[y])
    return result


_SECTION = 4     # 행의 첫 잉크 덩어리가 이 폭 이하면 세로획의 단면으로 본다(더 길면 가로획)


def _stem_width(images: list[list[list[int]]]) -> float:
    """세로획의 실효 굵기: 글리프들의 행마다 첫 잉크 덩어리가 세로획 단면이면 그 알파 합 / 15, 그 중앙값."""
    sections = []
    for image in images:
        for row in image:
            if max(row) <= _FAINT:
                continue
            start = next(x for x, alpha in enumerate(row) if alpha)
            end = start
            while end < len(row) and row[end]:
                end += 1
            if end - start <= _SECTION:
                sections.append(sum(row[start:end]) / 15)
    if not sections:
        raise ValueError("세로획 단면을 찾지 못했다")
    return sorted(sections)[len(sections) // 2]


def _runs(row: list[int]) -> list[int]:
    """한 행의 잉크 덩어리(이어진 화소) 길이들."""
    runs, length = [], 0
    for alpha in (*row, 0):
        if alpha > _FAINT:
            length += 1
        elif length:
            runs.append(length)
            length = 0
    return runs


def _cap_stem(capital: list[list[int]]) -> int:
    """라틴 대문자 H의 세로획 단면 길이(덩어리가 둘인 행의 가장 긴 덩어리)."""
    stems = [max(runs) for runs in map(_runs, capital) if len(runs) == 2]
    if not stems:
        raise ValueError("H에서 세로획 단면을 찾지 못했다")
    return max(stems)


def _cap_height(image: list[list[tuple[int, int]]], top: int, bottom: int, stem: int) -> list[list[tuple[int, int]]]:
    """자음 글리프의 잉크 행을 라틴 대문자의 잉크 행(top~bottom)에 맞춘다. 행을 되풀이해 늘린다:
    가로획이 지나는 행(덩어리가 세로획 단면 stem보다 긴 행)은 그대로 두고, 나머지 행(세로획·사선만 지나는 행과
    획 사이의 빈 행)을 같은 행끼리 묶은 토막의 길이를 같은 배율로 늘린다(나머지는 긴 토막, 가운데 토막 먼저).
    되풀이만 하므로 획 굵기는 그대로이고 그림이 흐려지지 않는다. 이미 그 높이 이상이면 자리만 가운데로 옮긴다."""
    inked = _inked_rows(image)
    if not inked:
        raise ValueError("자음 글리프가 비어 있다")
    rows = image[inked[0]:inked[-1] + 1]
    alphas = [[alpha for _, alpha in row] for row in rows]
    blocks: list[list[int]] = []                       # 같은 행끼리 묶은 토막(행 번호들)
    for index, row in enumerate(alphas):
        if blocks and alphas[blocks[-1][0]] == row:
            blocks[-1].append(index)
        else:
            blocks.append([index])
    stretchy = [block for block in blocks if all(run <= stem for run in _runs(alphas[block[0]]))]
    fixed = len(rows) - sum(map(len, stretchy))
    target = bottom - top + 1 - fixed
    lengths = {id(block): len(block) for block in blocks}
    if target > sum(map(len, stretchy)):
        if not stretchy:
            raise ValueError("자음을 라틴 대문자 높이로 늘릴 행을 찾지 못했다")
        scale = target / sum(map(len, stretchy))
        wanted = {id(block): len(block) * scale for block in stretchy}
        for block in stretchy:
            lengths[id(block)] = int(wanted[id(block)])
        middle = (len(rows) - 1) / 2
        order = sorted(stretchy, key=lambda block: (-(wanted[id(block)] - int(wanted[id(block)])), -len(block),
                                                    abs((block[0] + block[-1]) / 2 - middle)))
        for block in order[:target - sum(lengths[id(block)] for block in stretchy)]:
            lengths[id(block)] += 1
    stretched = [list(rows[block[0]]) for block in blocks for _ in range(lengths[id(block)])]
    start = round((top + bottom + 1 - len(stretched)) / 2)
    if start < 0 or start + len(stretched) > len(image):
        raise ValueError("자음을 늘리면 셀 밖으로 나간다")
    blank = [(value, 0) for value, _ in image[0]]
    result = [list(blank) for _ in image]
    result[start:start + len(stretched)] = stretched
    return result


_SOURCE_INK = 48  # 공유 글꼴 원본(0~255)에서 잉크로 보는 값


def _tall_consonant(system: bcfnt.Font, code: int, scale: float, cell: tuple[int, int],
                    top: int, bottom: int) -> list[list[tuple[int, int]]]:
    """공유 글꼴의 음절(자음 + 아래 ㅡ) 원본에서 ㅡ 위의 자음만 잘라, 가로는 scale배, 세로는 top~bottom행 높이로
    다시 줄여 셀에 놓는다. 이미 줄인 글리프의 행을 되풀이하면 번진 가장자리 행까지 겹쳐 흐려지므로,
    공유 글꼴을 줄여 만드는 글꼴은 원본에서 한 번에 줄인다(줄이는 방법은 mario_photo.synthesize와 같다)."""
    def ink_rows(plane: Image.Image) -> list[int]:
        pixels = plane.load()
        return [y for y in range(plane.height) if any(pixels[x, y] > _SOURCE_INK for x in range(plane.width))]

    vowel = ink_rows(mario_photo._plane(system, 0xC73C, 1))            # ｢으｣
    cut = vowel[-1]
    while cut - 1 in vowel:
        cut -= 1
    if cut == vowel[0]:
        raise ValueError("공유 글꼴 ｢으｣에서 ㅇ과 ㅡ 사이의 빈 행을 찾지 못했다")
    plane = mario_photo._plane(system, code, 1).crop((0, 0, system.tglp["cell_width"], cut))
    box = plane.point(lambda v: 255 if v > _SOURCE_INK else 0).getbbox()
    if not box:
        raise ValueError("음절 원본에서 ㅡ 위의 자음을 찾지 못했다")
    size = (max(1, round((box[2] - box[0]) * scale)), bottom - top + 1)
    big = plane.crop(box).resize((size[0] * 4, size[1] * 4), Image.BICUBIC).point(
        lambda v: max(0, min(255, (v - 128) * 3 + 128)))
    fill = Image.new("L", cell)
    left = round(box[0] * scale)
    if left + size[0] > cell[0] or bottom >= cell[1]:
        raise ValueError("자음을 라틴 대문자 높이로 줄이면 셀 밖으로 나간다")
    fill.paste(big.resize(size, Image.LANCZOS), (left, top))
    alpha = fill.tobytes()
    return [[(15, (alpha[y * cell[0] + x] + 8) // 17) for x in range(cell[0])] for y in range(cell[1])]


def _widen(image: list[list[tuple[int, int]]], amount: int) -> list[list[tuple[int, int]]]:
    """글리프를 오른쪽으로 amount화소 번지게 해 세로획을 굵게 한다(가로획 굵기는 그대로)."""
    if amount <= 0:
        return image
    if any(alpha for row in image for _, alpha in row[len(row) - amount:]):
        raise ValueError("자음을 굵게 하면 셀 밖으로 나간다")
    return [[(value, max(row[x - k][1] for k in range(amount + 1) if x - k >= 0)) for x, (value, _) in enumerate(row)]
            for row in image]


def extend(data: bytes, system: bcfnt.Font, wanted: set[int], tree: bytes | None = None,
           bitmaps: dict | None = None, consonants: dict[int, int] | None = None) -> bytes:
    """빠진 글자를 공유 글꼴에서 줄여 만든다. A4 글꼴은 bitmaps({"width", "top", "glyphs": {문자: 행 목록}})에
    있는 글자를 그 비트맵 그대로 셀의 top행부터 넣는다. 진행 폭은 어느 쪽이든 공유 글꼴을 줄인 값이라
    글 칸 계산이 달라지지 않는다.
    consonants({자모: 음절})의 자모는 그 음절(자음 + ㅡ, 예: ㄱ ← 그) 글리프에서 아래 ㅡ를 지운 자음으로 만든다.
    공유 글꼴의 호환 자모는 글줄 가운데의 작은 글자라 색인 탭·자판 글자로 쓰면 알아보기 어렵다.
    자모는 라틴 대문자(｢ABC｣ 탭, A–Z 자판) 자리에 놓이므로, 높이를 이 글꼴 ｢H｣의 잉크 행에 맞추고(행 되풀이,
    음절에서 떼어 낸 자음은 대문자보다 2~3행 낮아 탭에서 ｢ABC｣보다 작게 보였다), 세로획을 ｢H｣의 세로획 굵기만큼
    오른쪽으로 넓힌다(한글 획은 1화소 남짓이라 탭처럼 가로로 줄여 그리면 흐려진다)."""
    if data[:12] != b"CFNA\xff\xfe\x14\x00\x00\x00\x00\x03" or data[20:24] != b"GLGR":
        raise ValueError("CFNA 3.0 글리프 그룹이 아닙니다.")
    glyph_size, per_sheet, group_count, old_sheets, width_count, map_count = struct.unpack_from("<I5H", data, 28)
    if width_count != 1:
        raise ValueError("CFNA 글자 폭 섹션이 한 개여야 합니다.")
    names_at = struct.unpack_from(f"<{group_count}H", data, 42)
    group_names = [data[at:data.index(0, at) + 1] for at in names_at]
    size_at = (42 + 2 * group_count + 3) & ~3
    flags_at = size_at + 4 * (old_sheets + width_count + map_count)
    flags = list(struct.iter_unpack("<III", data[flags_at:flags_at + 12 * group_count]))
    finf_at = 20 + struct.unpack_from("<I", data, 24)[0]
    finf = bytearray(data[finf_at:finf_at + 32])
    tglp_at, width_at, map_at = (offset - 8 for offset in struct.unpack_from("<III", finf, 16))
    tglp = bytearray(data[tglp_at:tglp_at + 32])
    cell_width, cell_height, baseline, _, sheet_size, count, fmt, rows, lines, sw, sh, texture = struct.unpack_from(
        "<BBbBIHHHHHHI", tglp, 8,
    )
    pixels_per_byte = 2 if fmt == 0x800B else 1
    if (count != old_sheets or per_sheet != rows * lines or sheet_size != glyph_size
            or sheet_size * pixels_per_byte != sw * sh or fmt not in (0x8008, 0x800B)):
        raise ValueError("GLGR와 TGLP의 글리프 텍스처 규격이 일치하지 않습니다.")
    sheets = []
    for _ in range(count):
        length = struct.unpack_from("<I", data, texture)[0]
        texture += 4
        sheets.append(data[texture:texture + length])
        texture += length
    if texture != width_at:
        raise ValueError("TGLP와 CWDH 사이에 예상과 다른 자료가 있습니다.")
    first, last, next_width = struct.unpack_from("<HHI", data, width_at + 8)
    if first or next_width:
        raise ValueError("지원하지 않는 CWDH 범위입니다.")
    widths = bytearray(data[width_at + 16:width_at + 16 + 3 * (last + 1)])

    maps: list[bytearray] = []
    existing: set[int] = set()
    for _ in range(map_count):
        size, low, high, method, _, following = struct.unpack_from("<IHHHHI", data, map_at + 4)
        section = bytearray(data[map_at:map_at + size])
        maps.append(section)
        if method == 0:
            existing.update(range(low, high + 1))
        elif method == 1:
            existing.update(low + index for index, (glyph,) in enumerate(struct.iter_unpack("<H", section[20:20 + 2 * (high - low + 1)]))
                            if glyph != 0xFFFF)
        elif method == 2:
            pairs = struct.unpack_from("<H", section, 20)[0]
            existing.update(code for code, _ in struct.iter_unpack("<HH", section[22:22 + 4 * pairs]))
        else:
            raise ValueError(f"지원하지 않는 CFNA 문자표 방식 {method}")
        map_at = following - 8

    added = sorted(wanted - existing)
    if not added:
        return data
    if absent := set(added) - system.cmap.keys():
        raise ValueError(f"공유 글꼴에 문자가 없습니다. {''.join(map(chr, sorted(absent)))}")
    scan = maps[-1]
    if scan[12:14] != b"\x02\x00":
        raise ValueError("마지막 CFNA 문자표가 스캔 표가 아닙니다.")
    pair_count = struct.unpack_from("<H", scan, 20)[0]
    pairs = list(struct.iter_unpack("<HH", scan[22:22 + 4 * pair_count]))

    glyph_count = last + 1 + len(added)
    grow_european_sub = fmt == 0x8008 and glyph_count > count * per_sheet
    if grow_european_sub:
        old_rows, old_per_sheet, old_width = rows, per_sheet, sw
        # 시트 수를 늘린 빌드는 앱에서 글자를 표시하지 못했다. 순정 개수를 유지하고 글리프를 다시 놓는다.
        while glyph_count > count * rows * lines:
            if sw <= sh:
                sw *= 2
            else:
                sh *= 2
            if max(sw, sh) > 1024:
                raise ValueError("CFNA 텍스처가 3DS의 최대 크기를 넘습니다.")
            rows = (sw - 1) // (cell_width + 1)
            lines = (sh - 1) // (cell_height + 1)
        per_sheet = rows * lines
        sheet_size = sw * sh
        new_sheets = count
        first_sheet = 0
        output_sheets = [bytearray(sheet_size) for _ in range(new_sheets)]
        decoded = [huffman.decompress(sheet) for sheet in sheets]
        for index in range(last + 1):
            old_page, old_cell = divmod(index, old_per_sheet)
            page, cell = divmod(index, per_sheet)
            ox = (old_cell % old_rows) * (cell_width + 1) + 1
            oy = (old_cell // old_rows) * (cell_height + 1) + 1
            nx = (cell % rows) * (cell_width + 1) + 1
            ny = (cell // rows) * (cell_height + 1) + 1
            for y in range(cell_height):
                for x in range(cell_width):
                    output_sheets[page][bcfnt._offset(sw, nx + x, ny + y)] = decoded[old_page][
                        bcfnt._offset(old_width, ox + x, oy + y)
                    ]
    else:
        new_sheets = max(count, (glyph_count + per_sheet - 1) // per_sheet)
        first_sheet = (last + 1) // per_sheet
        output_sheets = [bytearray(huffman.decompress(sheets[index])) if index < count else bytearray(sheet_size)
                         for index in range(first_sheet, new_sheets)]
    if new_sheets > 32:
        raise ValueError("CFNA 글리프 그룹이 선택할 수 있는 시트 수를 넘습니다.")
    target = bcfnt.Font({}, {"cell_width": cell_width, "cell_height": cell_height, "baseline": baseline, "format": bcfnt.A4}, [], [])
    consonants = {code: source for code, source in (consonants or {}).items() if code in added}
    sources = {consonants.get(code, code) for code in added}
    if absent := sources - system.cmap.keys():
        raise ValueError(f"공유 글꼴에 문자가 없습니다. {''.join(map(chr, sorted(absent)))}")
    scale = mario_photo.fit_scale(target, system, cell_width / system.tglp["cell_width"], 0, sorted(sources))
    if bitmaps and fmt != 0x800B:
        raise ValueError("비트맵 글리프는 A4 글꼴에만 넣습니다.")
    glyph_bitmaps = bitmaps["glyphs"] if bitmaps else {}

    def render(source: int):
        if source in glyph_bitmaps:
            char = system.widths[system.cmap[source]][2]
            return (_bitmap_glyph(glyph_bitmaps[source], bitmaps["width"], bitmaps["top"], cell_width, cell_height),
                    (0, 0, round(char * scale)))
        return mario_photo.synthesize(target, system, source, scale, 0, 0)

    glyphs = {code: render(consonants.get(code, code)) for code in added}
    if consonants:
        if ord("H") not in existing:
            raise ValueError("자모 크기·굵기를 맞출 라틴 대문자 H가 글꼴에 없다")
        capital = glyph(data, ord("H"))[0]
        cap_rows = [y for y, row in enumerate(capital) if max(row) > _FAINT]
        # 비트맵 글리프는 ｢으｣로 ㅡ 자리를 찾아 잘라 낸 뒤 행을 되풀이해 높이를 맞추고(아래),
        # 공유 글꼴을 줄이는 글리프는 원본에서 잘라 대문자 높이로 바로 줄인다.
        if any(source in glyph_bitmaps for source in consonants.values()):
            vowel_top = _vowel_top(render(0xC73C)[0])                     # ｢으｣의 ㅡ가 시작하는 행
        for code, source in consonants.items():
            if source in glyph_bitmaps:
                image = _upper_part(glyphs[code][0], vowel_top)
            else:
                image = _tall_consonant(system, source, scale, (cell_width, cell_height), cap_rows[0], cap_rows[-1])
            glyphs[code] = (image, glyphs[code][1])
        latin = _stem_width([capital])
        jamo = _stem_width([[[alpha for _, alpha in row] for row in glyphs[code][0]] for code in consonants])
        amount = max(0, round(latin - jamo))
        # 행 되풀이는 굵게 한 뒤에 한다(가로획인지 세로획인지를 H의 세로획 단면과 같은 굵기에서 견준다).
        stem = _cap_stem(capital)
        for code, source in consonants.items():
            image = _widen(glyphs[code][0], amount)
            if source in glyph_bitmaps:
                image = _cap_height(image, cap_rows[0], cap_rows[-1], stem)
            glyphs[code] = (image, glyphs[code][1])
    for index, code in enumerate(added, last + 1):
        image, metrics = glyphs[code]
        # 앱은 셀 왼쪽부터 글리프 폭만큼만 그린다. 줄이면서 번진 오른쪽 화소까지 그리도록 폭을 넓힌다(진행 폭은 그대로).
        right = max((x + 1 for row in image for x, (_, alpha) in enumerate(row) if alpha), default=0)
        metrics = (metrics[0], min(cell_width, max(metrics[1], right)), metrics[2])
        widths.extend(struct.pack("<bBB", *metrics))
        pairs.append((code, index))
        sheet_index, cell = divmod(index, per_sheet)
        x0 = (cell % rows) * (cell_width + 1) + 1
        y0 = (cell // rows) * (cell_height + 1) + 1
        sheet = output_sheets[sheet_index - first_sheet]
        for y, row in enumerate(image):
            for x, (_, alpha) in enumerate(row):
                at = bcfnt._offset(sw, x0 + x, y0 + y)
                if fmt == 0x8008:
                    sheet[at] = alpha * 17
                else:
                    shift = 4 * (at & 1)
                    sheet[at // 2] = (sheet[at // 2] & ~(15 << shift)) | (alpha << shift)

    packed_sheets = sheets[:first_sheet]
    for index, image in enumerate(output_sheets, first_sheet):
        packed_sheets.append(huffman.encode_with_tree(tree or sheets[min(index, count - 1)], bytes(image)))
    width_data = _align4(bytes(widths))
    cwdh = struct.pack("<4sIHHI", b"CWDH", 16 + len(width_data), 0, last + len(added), 0) + width_data
    body = _align4(struct.pack("<H", len(pairs)) + b"".join(struct.pack("<HH", *pair) for pair in sorted(pairs)))
    maps[-1] = scan[:20] + body
    struct.pack_into("<I", maps[-1], 4, len(maps[-1]))

    # 각 그룹은 시트, 글자 폭 표, 문자표에서 쓸 항목을 세 개의 비트마스크로 지정한다.
    added_sheet_bits = sum(1 << (31 - index) for index in range(first_sheet, new_sheets))
    name_base = (42 + 2 * group_count + 3) & ~3
    name_base += 4 * (new_sheets + 1 + map_count) + 12 * group_count
    glgr = bytearray(struct.pack("<4sII5H", b"GLGR", 0, sheet_size, per_sheet, group_count, new_sheets, 1, map_count))
    name_offset = name_base
    for name in group_names:
        glgr.extend(struct.pack("<H", name_offset))
        name_offset += len(name)
    glgr = bytearray(_align4(glgr))
    for size in (*map(len, packed_sheets), len(cwdh), *map(len, maps)):
        glgr.extend(struct.pack("<I", size))
    for sheet_flags, width_flags, map_flags in flags:
        glgr.extend(struct.pack("<III", sheet_flags | added_sheet_bits, width_flags | 0x80000000,
                                map_flags | (1 << (32 - map_count))))
    if 20 + len(glgr) != name_base:
        raise ValueError("CFNA 글리프 그룹 이름 위치가 일치하지 않습니다.")
    glgr = bytearray(_align4(glgr + b"".join(group_names)))
    struct.pack_into("<I", glgr, 4, len(glgr))

    tglp_at = 20 + len(glgr) + len(finf)
    texture = (tglp_at + len(tglp) + 0x7F) & ~0x7F
    sheet_data = b"".join(struct.pack("<I", len(sheet)) + sheet for sheet in packed_sheets)
    width_at = texture + len(sheet_data)
    map_at = width_at + len(cwdh)
    struct.pack_into("<III", finf, 16, tglp_at + 8, width_at + 8, map_at + 8)
    struct.pack_into("<I", tglp, 4, width_at - tglp_at)
    struct.pack_into("<IHHHHHHI", tglp, 12, sheet_size, new_sheets, fmt, rows, lines, sw, sh, texture)
    for index, section in enumerate(maps):
        following = map_at + len(section) + 8 if index + 1 < len(maps) else 0
        struct.pack_into("<I", section, 16, following)
        map_at += len(section)
    result = bytearray(data[:20] + glgr + finf + tglp)
    result.extend(bytes(texture - len(result)))
    result.extend(sheet_data + cwdh + b"".join(maps))
    struct.pack_into("<I", result, 12, len(result))
    return bytes(result)


def advances(data: bytes) -> dict[int, int]:
    """CFNA 3.0 글꼴의 문자별 진행 폭(픽셀)을 읽는다. 글 칸 넘침 계산용이다."""
    return {code: metrics[2] for code, (_, metrics) in _characters(data).items()}


def glyph(data: bytes, code: int) -> tuple[list[list[int]], tuple[int, int, int]]:
    """한 글자의 셀 그림(행마다 0~15 알파)과 (왼쪽 여백, 글리프 폭, 진행 폭)을 읽는다."""
    index, metrics = _characters(data)[code]
    finf_at = 20 + struct.unpack_from("<I", data, 24)[0]
    tglp_at = struct.unpack_from("<I", data, finf_at + 16)[0] - 8
    cell_width, cell_height, _, _, _, count, fmt, rows, lines, sw, _, texture = struct.unpack_from(
        "<BBbBIHHHHHHI", data, tglp_at + 8)
    page, cell = divmod(index, rows * lines)
    for _ in range(page):
        texture += 4 + struct.unpack_from("<I", data, texture)[0]
    length = struct.unpack_from("<I", data, texture)[0]
    sheet = huffman.decompress(data[texture + 4:texture + 4 + length])
    x0 = (cell % rows) * (cell_width + 1) + 1
    y0 = (cell // rows) * (cell_height + 1) + 1
    image = []
    for y in range(cell_height):
        line = []
        for x in range(cell_width):
            at = bcfnt._offset(sw, x0 + x, y0 + y)
            line.append(sheet[at] >> 4 if fmt == 0x8008 else sheet[at // 2] >> 4 * (at & 1) & 15)
        image.append(line)
    return image, metrics


def _characters(data: bytes) -> dict[int, tuple[int, tuple[int, int, int]]]:
    """문자 → (글리프 번호, (왼쪽 여백, 글리프 폭, 진행 폭))."""
    if data[:12] != b"CFNA\xff\xfe\x14\x00\x00\x00\x00\x03" or data[20:24] != b"GLGR":
        raise ValueError("CFNA 3.0 글리프 그룹이 아닙니다.")
    finf_at = 20 + struct.unpack_from("<I", data, 24)[0]
    _, width_at, map_at = (offset - 8 for offset in struct.unpack_from("<III", data, finf_at + 16))
    first, last, _ = struct.unpack_from("<HHI", data, width_at + 8)
    widths = [struct.unpack_from("<bBB", data, width_at + 16 + 3 * index) for index in range(last - first + 1)]
    result = {}
    while True:
        low, high, method, _, following = struct.unpack_from("<HHHHI", data, map_at + 8)
        if method == 0:
            start = struct.unpack_from("<H", data, map_at + 20)[0]
            pairs = ((code, start + code - low) for code in range(low, high + 1))
        elif method == 1:
            pairs = zip(range(low, high + 1), (glyph for (glyph,) in struct.iter_unpack(
                "<H", data[map_at + 20:map_at + 20 + 2 * (high - low + 1)])))
        else:
            count = struct.unpack_from("<H", data, map_at + 20)[0]
            pairs = struct.iter_unpack("<HH", data[map_at + 22:map_at + 22 + 4 * count])
        for code, index in pairs:
            if index != 0xFFFF and first <= index <= last:
                result[code] = (index, widths[index - first])
        if not following:
            return result
        map_at = following - 8
