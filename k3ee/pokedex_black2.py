"""한국판 포켓몬스터 블랙 2의 도감 설명·기술·특성·분류 원문과 대화창 글꼴의 한글을 읽는다.

빌드는 `modules/pokedex/translations/black2.json`과 `black2_font.json`만 읽는다. 두 파일은
한국판 블랙 2 덤프에서 아래 명령으로 다시 만들 수 있다(관리자용).

    python -m k3ee.pokedex_black2 "포켓몬스터 블랙2(K).nds"
"""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

from . import narc
from .paths import ROOT


SPECIES_COUNT = 649
MOVE_COUNT = 559
ABILITY_COUNT = 164
TEXT = ROOT / "modules/pokedex/translations/black2.json"
# a/0/0/2 안의 묶음 번호와 항목 수(0번 빈 항목 포함)
BANKS = {
    "descriptions": ("442", 733),
    "move_names": ("403", MOVE_COUNT + 1),
    "move_descriptions": ("402", MOVE_COUNT + 1),
    "ability_names": ("374", ABILITY_COUNT + 1),
    "ability_descriptions": ("375", ABILITY_COUNT + 1),
    "classifications": ("464", SPECIES_COUNT + 1),
}
LINE_BREAK = "￾"


def _narc(rom: Path, path: str) -> dict[str, bytes]:
    with rom.open("rb") as file:
        header = file.read(0x200)
        if header[0xC:0x10] != b"IREK":
            raise ValueError("한국판 포켓몬스터 블랙 2 덤프가 필요합니다.")
        names_at, names_size, fat_at, fat_size = struct.unpack_from("<4I", header, 0x40)
        file.seek(names_at)
        names = narc._names(file.read(names_size), fat_size // 8)
        file.seek(fat_at + names.index(path) * 8)
        start, end = struct.unpack("<2I", file.read(8))
        file.seek(start)
        return narc.read(file.read(end - start))


def _banks(rom: Path) -> dict[str, bytes]:
    members = _narc(rom, "a/0/0/2")
    return {key: members[member] for key, (member, _) in BANKS.items()}


# 글꼴 ------------------------------------------------------------------------------------------------------------
# 한국판 블랙 2의 대화창 글꼴(a/0/2/3의 0번, NFTR). 한글 칸은 12×16, 2비트(1 = 글자, 2 = 그림자)이고
# 한 칸이 48바이트다. 첫 행(앞 3바이트)은 글자 그림이 아니다: 이 행을 빼면 모든 한글이 3~12행에 놓이고,
# 첫 행에는 칸마다 다른 점이 흩어져 있다. 그림자는 전국도감 글씨에 없으므로 글자 화소만 담는다.
FONT = ROOT / "modules/pokedex/translations/black2_font.json"
FONT_FILE = ("a/0/2/3", "0")
FONT_CELL = (12, 16)
FONT_ROWS = range(3, 13)


def _nftr_hangul(data: bytes) -> dict[str, str]:
    """NFTR에서 한글 음절의 글자 화소를 행마다 16진수 세 자리(가장 높은 비트가 왼쪽 화소)로 꺼낸다."""
    if data[:4] != b"RTFN":
        raise ValueError("NFTR 글꼴이 아닙니다.")
    finf = struct.unpack_from("<H", data, 0xC)[0]
    cglp, _, cmap = (offset - 8 for offset in struct.unpack_from("<III", data, finf + 16))
    width, _, cell_size, _, _, bpp = struct.unpack_from("<BBHbBB", data, cglp + 8)
    if (width, cell_size * 8 // (width * bpp), bpp) != (*FONT_CELL, 2):
        raise ValueError("블랙 2 대화창 글꼴의 칸 규격이 예상과 다릅니다.")
    glyph_data = data[cglp + 16:cglp + struct.unpack_from("<I", data, cglp + 4)[0]]
    codes = {}
    while True:
        low, high, method, following = struct.unpack_from("<HHHxxI", data, cmap + 8)
        body = cmap + 20
        if method == 0:
            codes.update((code, struct.unpack_from("<H", data, body)[0] + code - low) for code in range(low, high + 1))
        elif method == 1:
            for code, (index,) in zip(range(low, high + 1), struct.iter_unpack("<H", data[body:body + 2 * (high - low + 1)])):
                if index != 0xFFFF:
                    codes[code] = index
        else:
            count = struct.unpack_from("<H", data, body)[0]
            codes.update(struct.iter_unpack("<HH", data[body + 2:body + 2 + 4 * count]))
        if not following or following + 12 > len(data):
            break
        cmap = following - 8
    glyphs = {}
    for code, index in sorted(codes.items()):
        if not 0xAC00 <= code <= 0xD7A3:
            continue
        bits = int.from_bytes(glyph_data[index * cell_size:(index + 1) * cell_size], "big")
        values = [bits >> (2 * (FONT_CELL[0] * FONT_CELL[1] - 1 - i)) & 3 for i in range(FONT_CELL[0] * FONT_CELL[1])]
        rows = [sum(1 << (FONT_CELL[0] - 1 - x) for x in range(FONT_CELL[0]) if values[y * FONT_CELL[0] + x] == 1)
                for y in range(FONT_CELL[1])]
        if any(rows[y] for y in range(1, FONT_CELL[1]) if y not in FONT_ROWS) or not any(rows):
            raise ValueError(f"블랙 2 글꼴의 {chr(code)} 글리프가 예상한 행 밖에 있습니다.")
        glyphs[chr(code)] = "".join(f"{rows[y]:03X}" for y in FONT_ROWS)
    if len(glyphs) != 2355:
        raise ValueError(f"블랙 2 글꼴의 한글 음절 수가 예상과 다릅니다({len(glyphs)}).")
    return glyphs


def extract_font(rom: Path) -> dict:
    path, member = FONT_FILE
    return {
        "source": f"포켓몬스터 블랙 2 한국판 {path}의 {member}번 글꼴(대화창), 글자 화소만",
        "width": FONT_CELL[0],
        "rows": len(FONT_ROWS),
        "glyphs": _nftr_hangul(_narc(rom, path)[member]),
    }


def load_font(path: Path = FONT) -> dict:
    """black2_font.json을 읽는다. 글리프는 행 목록(정수, 가장 높은 비트가 왼쪽 화소)이다."""
    font = json.loads(path.read_text(encoding="utf-8"))
    rows = font["rows"]
    return {
        "width": font["width"],
        "glyphs": {ord(char): [int(text[3 * y:3 * y + 3], 16) for y in range(rows)]
                   for char, text in font["glyphs"].items()},
    }


def entries(bank: bytes, count: int) -> list[str]:
    """암호화된 한 언어 문자열 묶음을 풀어 항목별 문자열로 돌려준다. 줄 나눔은 U+FFFE다."""
    sections, entry_count, size, _, section = struct.unpack_from("<HHIII", bank)
    if sections != 1 or entry_count != count or section != 16 or section + size != len(bank):
        raise ValueError("블랙 2 한국판의 문자열 묶음 형식이 아닙니다.")
    result = []
    for number in range(count):
        offset, words, _ = struct.unpack_from("<IHH", bank, section + 4 + number * 8)
        if offset < 4 + count * 8 or words < 1 or section + offset + words * 2 > len(bank):
            raise ValueError(f"블랙 2 문자열 범위 오류 #{number}")
        encrypted = struct.unpack_from(f"<{words}H", bank, section + offset)
        # 마지막 단어의 평문은 FFFF다. 각 16비트 키를 역순으로 복구한다.
        key = encrypted[-1] ^ 0xFFFF
        decoded = []
        for word in reversed(encrypted[:-1]):
            key = ((key >> 3) | (key << 13)) & 0xFFFF
            decoded.append(chr(word ^ key))
        result.append("".join(reversed(decoded)))
    return result


def _check(lines: list[str], where: str, counts: tuple[int, ...]) -> list[str]:
    if (len(lines) not in counts or any(not line.strip() or any(ord(c) < 32 or ord(c) >= 0xE000 for c in line)
                                        for line in lines)
            or not any("가" <= c <= "힣" for line in lines for c in line)):
        raise ValueError(f"블랙 2 한국어 문구 형식 오류 {where}")
    return lines


def _unique(names: list[str], what: str) -> list[str]:
    if len(set(names)) != len(names):
        raise ValueError(f"블랙 2 {what} 이름에 같은 이름이 있습니다.")
    return names


def extract(rom: Path) -> dict:
    """덤프에서 black2.json에 넣을 내용을 만든다. 여러 줄 문구는 원문의 줄 나눔대로 목록에 담는다."""
    raw = {key: entries(data, BANKS[key][1]) for key, data in _banks(rom).items()}

    def lines(key: str, number: int, counts: tuple[int, ...]) -> list[str]:
        # 특성 39번은 둘째 줄이 비어 있다.
        return _check(raw[key][number].rstrip(LINE_BREAK).split(LINE_BREAK), f"{key} #{number}", counts)

    species, moves, abilities = (range(1, count + 1) for count in (SPECIES_COUNT, MOVE_COUNT, ABILITY_COUNT))
    text = {
        "descriptions": {str(n): lines("descriptions", n, (3,)) for n in species},
        "classifications": {str(n): lines("classifications", n, (1,))[0] for n in species},
        "moves": {str(n): {"name": lines("move_names", n, (1,))[0],
                           "description": lines("move_descriptions", n, (2, 3))} for n in moves},
        "abilities": {str(n): {"name": lines("ability_names", n, (1,))[0],
                               "description": lines("ability_descriptions", n, (1, 2))} for n in abilities},
    }
    _parse(text)
    return text


def _boxed(lines: list[str]) -> str:
    # Pro의 여러 줄 설명은 첫 줄 앞과 줄바꿈 앞에 08을 둔다.
    return "\b" + "\b\n".join(lines)


def _parse(text: dict) -> dict:
    def numbered(key: str, count: int) -> list:
        if text[key].keys() != {str(n) for n in range(1, count + 1)}:
            raise ValueError(f"black2.json의 {key} 번호가 맞지 않습니다.")
        return [text[key][str(n)] for n in range(1, count + 1)]

    descriptions = numbered("descriptions", SPECIES_COUNT)
    classifications = numbered("classifications", SPECIES_COUNT)
    moves = numbered("moves", MOVE_COUNT)
    abilities = numbered("abilities", ABILITY_COUNT)
    for kind, items, counts in (("descriptions", descriptions, (3,)), ("classifications", classifications, (1,))):
        for number, item in enumerate(items, 1):
            _check(item if isinstance(item, list) else [item], f"{kind} #{number}", counts)
    for kind, items, counts in (("moves", moves, (2, 3)), ("abilities", abilities, (1, 2))):
        for number, item in enumerate(items, 1):
            _check([item["name"]], f"{kind} #{number}", (1,))
            _check(item["description"], f"{kind} #{number}", counts)
    # 0번은 빈 항목으로 두어 블랙 2 번호로 바로 찾는다.
    return {
        "descriptions": {number: _boxed(lines) for number, lines in enumerate(descriptions, 1)},
        "classifications": [""] + classifications,
        "move_names": [""] + _unique([move["name"] for move in moves], "기술"),
        "move_descriptions": [""] + [_boxed(move["description"]) for move in moves],
        "ability_names": [""] + _unique([ability["name"] for ability in abilities], "특성"),
        # Pro의 특성 설명은 한 줄 문자열이라 블랙 2의 두 줄을 띄어 잇는다.
        "ability_descriptions": [""] + [" ".join(ability["description"]) for ability in abilities],
    }


def load(path: Path = TEXT) -> dict:
    """black2.json을 읽어 번호로 찾는 표를 돌려준다."""
    return _parse(json.loads(path.read_text(encoding="utf-8")))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("rom", type=Path, help="한국판 포켓몬스터 블랙 2 NDS 덤프")
    args = parser.parse_args()
    text = extract(args.rom)
    TEXT.write_text(json.dumps(text, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"전국도감 설명·분류 {len(text['descriptions'])}개, 기술 {len(text['moves'])}개, "
          f"특성 {len(text['abilities'])}개를 {TEXT}에 썼습니다.")
    font = extract_font(args.rom)
    FONT.write_text(json.dumps(font, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    print(f"한글 글리프 {len(font['glyphs'])}개를 {FONT}에 썼습니다.")


if __name__ == "__main__":
    main()
