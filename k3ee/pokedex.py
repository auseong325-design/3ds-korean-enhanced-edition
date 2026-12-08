"""포켓몬 전국도감 Pro v1040의 영문 경로에 한국어 자료를 만든다."""

from __future__ import annotations

import json
import re
import struct
import unicodedata
from pathlib import Path

from . import bcfna, lzh8, mario_photo, pokedex_black2, pokedex_logo
from .paths import ROOT


TRANSLATIONS = ROOT / "modules/pokedex/translations"
LOCALES = ("en", "ja", "fr", "ge", "it", "sp")
_FORMAT = re.compile(r"%(?:[-+0-9.]*[difsu]|%)")


def pool_strings(data: bytes) -> dict[int, bytes]:
    """다른 언어의 원본 문자열에서 UTF-8 해석 없이 시작 위치를 찾는다."""
    result = {}
    offset = 0
    while offset < len(data):
        stop = data.index(0, offset)
        if stop > offset:
            result[offset] = data[offset:stop]
        offset = stop + 1
    return result


def fsb_strings(data: bytes) -> tuple[int, int, dict[int, bytes]]:
    begin, code_end, table, pool, end = struct.unpack_from("<5I", data)
    if not 32 <= begin <= code_end <= table == pool <= end == len(data):
        raise ValueError("FSB 코드와 문자열 영역이 올바르지 않습니다.")
    return begin, code_end, pool_strings(data[pool:])


def patch_fsb(data: bytes, translations: dict[str, str]) -> tuple[bytes, set[str]]:
    begin, code_end, strings = fsb_strings(data)
    pool = struct.unpack_from("<I", data, 12)[0]
    values = {offset: text.decode("utf-8") for offset, text in strings.items()}
    added: dict[int, int] = {}
    changed: set[str] = set()
    patched = bytearray(data)
    position = begin
    while (position := data.find(b"\x13", position, code_end)) != -1:
        operand = position + 1
        position = operand
        if operand + 3 > code_end:
            break
        offset = int.from_bytes(data[operand:operand + 3], "little")
        source = values.get(offset)
        if source not in translations:
            continue
        text = translations[source]
        if _FORMAT.findall(source) != _FORMAT.findall(text):
            raise ValueError(f"FSB 서식 지정자가 달라졌습니다. {source!r}")
        if offset not in added:
            added[offset] = len(patched) - pool
            patched.extend(text.encode("utf-8") + b"\0")
        patched[operand:operand + 3] = added[offset].to_bytes(3, "little")
        changed.add(source)
        position = operand + 3
    struct.pack_into("<I", patched, 16, len(patched))
    return bytes(patched), changed


def relocate_pool(records: list[bytes], pools: list[bytes], translations: dict[int, str]) -> tuple[bytes, bytes]:
    """여섯 언어의 같은 레코드에서 문자열 포인터를 확인하고 긴 번역문을 재배치한다."""
    refs = [pool_strings(pool) for pool in pools]
    original = records[0]
    if len(records) != len(LOCALES) or len(pools) != len(LOCALES) or any(len(row) != len(original) for row in records):
        raise ValueError("여섯 언어의 도감 레코드 크기가 일치하지 않습니다.")
    if len(original) != 315395 or len(pools[0]) != 188207:
        raise ValueError("전국도감 Pro v1040 영문 도감 자료가 필요합니다.")
    new_records = bytearray(original)
    new_pool = bytearray(pools[0])
    relocate = {}
    for offset, text in sorted(translations.items()):
        source = refs[0][offset]
        encoded = text.encode("utf-8")
        if not encoded or b"\0" in encoded:
            raise ValueError(f"빈 문자열이나 NUL을 삽입할 수 없습니다. {offset:#x}")
        if len(encoded) <= len(source):
            new_pool[offset:offset + len(source)] = encoded.ljust(len(source), b"\0")
        else:
            relocate[offset] = len(new_pool)
            new_pool.extend(encoded + b"\0")

    linked = set()
    for at in range(0, len(original) - 3, 4):
        offset = struct.unpack_from("<I", original, at)[0]
        if offset not in relocate:
            continue
        values = [struct.unpack_from("<I", row, at)[0] for row in records]
        if len(set(values)) > 1 and all(value in lookup for value, lookup in zip(values, refs, strict=True)):
            struct.pack_into("<I", new_records, at, relocate[offset])
            linked.add(offset)
    if unlinked := relocate.keys() - linked:
        raise ValueError(f"길어진 도감 문구의 참조를 찾지 못했습니다. {sorted(unlinked)[:10]}")
    return bytes(new_records), bytes(new_pool)


def _read(name: str) -> dict:
    return json.loads((TRANSLATIONS / name).read_text(encoding="utf-8"))


def replace_descriptions(records: bytes, pool: bytes, descriptions: dict[int, str]) -> tuple[bytes, bytes]:
    """Pro의 기본 종과 다른 모습에 블랙 2의 전국도감 번호별 설명을 연결한다."""
    if descriptions.keys() != set(range(1, pokedex_black2.SPECIES_COUNT + 1)):
        raise ValueError("블랙 2 설명에 누락된 전국도감 번호가 있습니다.")
    patched = bytearray(records)
    strings = bytearray(pool)
    offsets = {}
    for number, description in sorted(descriptions.items()):
        offsets[number] = len(strings)
        strings.extend(description.encode("utf-8") + b"\0")
    original_strings = pool_strings(pool)
    for index in range(SPECIES_RECORDS):
        name = SPECIES_NAMES + index * SPECIES_SIZE
        species = struct.unpack_from("<I", records, name + 4)[0] + 1
        fields = name - 0x18
        previous = struct.unpack_from("<4I", records, fields)
        if (species not in offsets or (index < pokedex_black2.SPECIES_COUNT and species != index + 1)
                or any(not original_strings.get(ref, b"").startswith(b"\x08") for ref in previous)):
            raise ValueError(f"전국도감 Pro 설명 필드 확인 실패 {index}")
        struct.pack_into("<4I", patched, fields, *([offsets[species]] * 4))
    return bytes(patched), bytes(strings)


# v1040 영문 data.flz의 표. 기술은 번호순 0x48바이트이고 이름 앞 28·24바이트가 설명이다.
# 특성은 영어 이름순 0x20바이트(이름, 설명, 설명), 분류는 전국도감 번호순 0x18바이트의 첫 필드다.
MOVE_NAMES = 0x3B3A4
ABILITIES = 0x60
CLASSIFICATIONS = 0x486D8
# 종 레코드(다른 모습 포함)는 이름 필드 기준으로 0xF8바이트 간격이다. 이름 앞 4바이트가 키, 뒤 8바이트가 몸무게다.
SPECIES_NAMES = 0xE760
SPECIES_SIZE = 0xF8
SPECIES_RECORDS = 738
_HEIGHT = (-4, re.compile(r"\d+'\d\d\""), re.compile(r"\d+\.\dm"))
_WEIGHT = (8, re.compile(r"\d+\.\d lbs\."), re.compile(r"\d+\.\dkg"))


def black2_fields(records: bytes, pool: bytes, bank: dict[int, str], texts: dict[str, list[str]]) -> dict[int, str]:
    """블랙 2의 기술·특성 문구를 넣을 레코드 필드 위치와 문구를 돌려준다."""
    strings = pool_strings(pool)
    fields = {}

    def text_at(at: int) -> bytes:
        return strings.get(struct.unpack_from("<I", records, at)[0], b"")

    for number in range(1, pokedex_black2.MOVE_COUNT + 1):
        name = MOVE_NAMES + (number - 1) * 0x48
        first, second = struct.unpack_from("<2I", records, name - 28)
        if first != second or not text_at(name - 28).startswith(b"\x08") or not text_at(name):
            raise ValueError(f"전국도감 Pro 기술 레코드 확인 실패 #{number}")
        fields[name] = texts["move_names"][number]
        fields[name - 28] = fields[name - 24] = texts["move_descriptions"][number]

    # 특성 번호는 영어 이름순 표라서 번역 데이터의 이름으로 블랙 2 번호를 찾는다.
    numbers = {name: number for number, name in enumerate(texts["ability_names"]) if number}
    seen = set()
    for index in range(pokedex_black2.ABILITY_COUNT):
        at = ABILITIES + index * 0x20
        name, first, second = struct.unpack_from("<3I", records, at)
        number = numbers.get(bank.get(name, ""))
        if first != second or number is None or number in seen or not text_at(at + 4):
            raise ValueError(f"전국도감 Pro 특성 레코드 확인 실패 {index}")
        seen.add(number)
        fields[at] = texts["ability_names"][number]
        fields[at + 4] = fields[at + 8] = texts["ability_descriptions"][number]

    return fields


def classification_fields(records: bytes, pool: bytes, official: list[str]) -> dict[int, str]:
    """분류는 종마다 필드를 따로 잇는다. 「Seed Pokémon」은 여섯 언어에서 문자열 위치가 같아 재배치로 찾을 수 없다."""
    strings = pool_strings(pool)
    fields = {}
    for index in range(pokedex_black2.SPECIES_COUNT):
        at = CLASSIFICATIONS + index * 0x18
        offset = struct.unpack_from("<I", records, at)[0]
        if not strings.get(offset, b"").endswith("Pokémon".encode()):
            raise ValueError(f"전국도감 Pro 분류 레코드 확인 실패 #{index + 1:03d}")
        fields[at] = official[index + 1]
    return fields


def metric_fields(records: list[bytes], pools: list[bytes]) -> dict[int, str]:
    """영문 경로의 키·몸무게(피트·파운드)를 일본어판의 미터법 문자열로 잇는다. 값은 일본어판 원문 그대로다."""
    english, japanese = (pool_strings(pools[LOCALES.index(language)]) for language in ("en", "ja"))
    fields = {}
    for index in range(SPECIES_RECORDS):
        name = SPECIES_NAMES + index * SPECIES_SIZE
        for offset, imperial, metric in (_HEIGHT, _WEIGHT):
            at = name + offset
            source = english.get(struct.unpack_from("<I", records[0], at)[0], b"").decode("utf-8")
            target = japanese.get(struct.unpack_from("<I", records[LOCALES.index("ja")], at)[0], b"").decode("utf-8")
            if source == target == "Null":
                continue  # 쓰이지 않는 바스라오 레코드
            if not imperial.fullmatch(source) or not metric.fullmatch(target):
                raise ValueError(f"전국도감 Pro 키·몸무게 필드 확인 실패 {index}: {source!r} {target!r}")
            fields[at] = target
    return fields


def split_fields(records: bytes, fields: dict[int, str]) -> tuple[dict[int, str], dict[int, str]]:
    """같은 원본 문자열을 쓰는 필드끼리 문구가 같으면 문자열째 바꾸고, 다르면 해당 필드만 따로 잇는다."""
    groups: dict[int, list[int]] = {}
    for at in fields:
        groups.setdefault(struct.unpack_from("<I", records, at)[0], []).append(at)
    shared, separate = {}, {}
    for offset, places in groups.items():
        counts: dict[str, int] = {}
        for at in places:
            counts[fields[at]] = counts.get(fields[at], 0) + 1
        common = max(counts, key=lambda text: (counts[text], text))
        shared[offset] = common
        separate.update((at, fields[at]) for at in places if fields[at] != common)
    return shared, separate


def link_fields(records: bytes, pool: bytes, separate: dict[int, str]) -> tuple[bytes, bytes]:
    patched = bytearray(records)
    strings = bytearray(pool)
    added: dict[str, int] = {}
    for at, text in sorted(separate.items()):
        if text not in added:
            added[text] = len(strings)
            strings.extend(text.encode("utf-8") + b"\0")
        struct.pack_into("<I", patched, at, added[text])
    return bytes(patched), bytes(strings)


def species_names(records: bytes, pool: bytes) -> list[str]:
    """종 레코드 순서대로 이름(UTF-8)."""
    names = []
    for index in range(SPECIES_RECORDS):
        at = struct.unpack_from("<I", records, SPECIES_NAMES + index * SPECIES_SIZE)[0]
        names.append(pool[at:pool.index(0, at)].decode("utf-8"))
    return names


def list_blocks(data: bytes) -> list[list[int]]:
    """pokemonlistpool: (u16 개수, u16 종 번호 × 개수)가 이어진 목록 1,118개."""
    values = struct.unpack(f"<{len(data) // 2}H", data)
    blocks, at = [], 0
    while at < len(values):
        count = values[at]
        if at + 1 + count > len(values):
            raise ValueError("pokemonlistpool 목록이 파일 끝을 넘는다")
        blocks.append(list(values[at + 1:at + 1 + count]))
        at += 1 + count
    return blocks


def sort_lists(data: bytes, original: list[str], korean: list[str]) -> bytes:
    """앱이 영어 이름순으로 미리 정렬해 둔 종 목록(기술 도감의 ｢이 기술을 배우는 포켓몬｣ 등, 기술 559개 × 2로 보인다)을
    한국어 이름순(가나다)으로 다시 놓는다. 같은 이름(다른 모습)은 원래 차례를 지킨다.
    원본 목록이 모두 영어 이름순일 때만 바꾼다(다른 성격의 목록이면 멈춘다)."""
    blocks = list_blocks(data)
    out = bytearray()
    for block in blocks:
        if [original[i] for i in block] != sorted(original[i] for i in block):
            raise ValueError("pokemonlistpool에 영어 이름순이 아닌 목록이 있다")
        ordered = sorted(block, key=lambda i: korean[i])
        out += struct.pack(f"<H{len(ordered)}H", len(ordered), *ordered)
    if len(out) != len(data):
        raise ValueError("pokemonlistpool 크기가 바뀌었다")
    return bytes(out)


# 정렬 차례 표(2026-12-07 확인). 도감·기술 도감의 ｢정렬｣ 다이얼과 목록, 검색 패널의 특성 고르기는 앱이 실행 중에
# 정렬하지 않고 data.flz에 언어마다 따로 만들어 둔 차례를 그대로 보인다(FilteredList가 표의 행을 차례로 읽는다).
# - 종 차례 표: 738행 × 0x40바이트. 행 앞 0x10바이트는 비어 있고 s16 열 22개(+0x10~+0x3A)가 종 순번을 담는다.
# - 기술 차례 표: 559행 × 0x18바이트, 열 2개(+0x10 위력순, +0x12 이름순).
# - 특성 표(ABILITIES): 행 차례 자체가 그 언어 이름순이고, 종 기록의 특성 칸(+0xC u8, +0xE·+0x10 s16, 없음 -1)이 그 번호를 쓴다.
# 각 열은 (기록 필드 → 그 언어 이름 → 기록 순번)으로 정렬돼 있다. 아래 규칙으로 원본 en·ge·it·sp 표를 바이트까지 똑같이
# 다시 만들 수 있음을 확인했고(fr·ja는 악센트·가나 비교 규칙이 달라 뺐다), 빌드할 때마다 영어 원본으로 다시 확인한다.
# 영어판 차례를 그대로 두면 한국어 이름이 영어 이름순(눈설왕·케이시·앱솔…)으로 나온다.
SPECIES_ORDER = 0x2228
SPECIES_ORDER_ROW = 0x40
MOVE_ORDER = 0x450E0
MOVE_ORDER_ROW = 0x18
_TABLE_HEAD = 0x2E
_ABILITY_FIELDS = ((0xC, "<B"), (0xE, "<h"), (0x10, "<h"))
# 종 목록 아래 색 띠와 색인 탭(colorsectiondata.ranges): 23행 × 0x40, 행마다 s16 칸 24개에 정렬 열(+0x10 + 2×행)의
# 묶음 끝 자리를 차례로 적는다. 1행이 ｢이름｣ 정렬이고 영어판은 ABC·DEF…YZ 9묶음, 일본어판은 ア·カ…ワ 10묶음이다.
# 탭 글자는 page_viewer.fsb 코드 안의 4바이트 칸 10개라 묶음은 10개까지다.
SECTIONS = 0x1620
SECTION_ROWS = 23
_NAME_SECTION_ROW = 1
_ENGLISH_TABS = ("ABC", "DEF", "GHI", "JKL", "MNO", "PQR", "STU", "VWX", "YZ")

# 한글 첫 자음(겹자음은 홑자음으로 접는다). 앱의 이름 비교도 코드 패치(modules/pokedex/patch/code.s)로 같게 한다.
_LEADS = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_FOLD = {"ㄲ": "ㄱ", "ㄸ": "ㄷ", "ㅃ": "ㅂ", "ㅆ": "ㅅ", "ㅉ": "ㅈ"}
CONSONANTS = "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ"
# 색인 탭 10개: 14자음 중 이름이 적은 ㄴ·ㅊ·ㅌ·ㅎ을 앞 묶음에 붙인다(탭 없이 넘어가는 종이 가장 적다: 104/738).
# 탭은 묶음이 시작하는 곳에 첫 자음을 보인다. 십자 버튼 건너뛰기는 탭과 따로 14자음마다 멈춘다.
TAB_LEADS = "ㄱㄷㄹㅁㅂㅅㅇㅈㅋㅍ"


def lead_consonant(name: str) -> str:
    """이름 첫 글자가 한글 음절이면 그 첫 자음(겹자음은 홑자음), 아니면 그 글자."""
    char = name[0]
    if "가" <= char <= "힣":
        lead = _LEADS[(ord(char) - 0xAC00) // 588]
        return _FOLD.get(lead, lead)
    return char


_EMPTY_KEY = "○"   # 순정 자판의 빈 칸 표시. 자판 함수(SKBModule SetKB)가 이 글자인 칸을 비운다.
_KEY_FILLER = "_"  # 한국어 이름 자판의 빈 칸 표시(1바이트). ○(3바이트)로는 50칸이 묶음 길이에 들어가지 않는다.
KEYBOARD_KEYS = 50  # SetKB는 글자가 꼭 50개(10칸 × 5줄)여야 받아들인다. 아니면 오류 기록을 남기고 실패를 돌려준다.
# 스크립트 코드 안에 박힌 글자 묶음(같은 길이로만 바꾼다). 앞뒤 코드의 상대 위치가 바뀌면 안 된다.
# (원래 묶음, 새 묶음, 새 빈 칸 표시 또는 None)
# - page_kb: 이름 첫 글자 자판(영문 경로는 A~Z 26칸 + 빈 칸 24, 한 줄 10칸). 한국어는 14자음 + 빈 칸 36.
#   기술 도감의 기술 이름 찾기도 같은 자판을 쓴다. 이 자판을 넘기는 곳의 빈 칸 표시만 _KEY_FILLER로 바꾼다.
# - page_viewer: ｢이름｣ 정렬 색인 탭 글자 4바이트 칸 10개(영문 경로는 ABC…YZ와 빈 칸 하나).
FSB_BLOCKS = {
    "page_kb": (b"ABCDEFGHIJKLMNOPQRSTUVWXYZ" + _EMPTY_KEY.encode() * 24 + b"\0\0",
                (CONSONANTS + _KEY_FILLER * (KEYBOARD_KEYS - len(CONSONANTS))).encode().ljust(100, b"\0"),
                _KEY_FILLER),
    "page_viewer": (b"ABC\0DEF\0GHI\0JKL\0MNO\0PQR\0STU\0VWX\0YZ\0\0 \0\0\0",
                    b"".join(lead.encode() + b"\0" for lead in TAB_LEADS), None),
}


def patch_fsb_block(data: bytes, old: bytes, new: bytes) -> bytes:
    """FSB 코드 영역 안에 한 번만 있는 글자 묶음을 같은 길이의 다른 글자로 바꾼다."""
    begin, code_end, _ = fsb_strings(data)
    if len(old) != len(new):
        raise ValueError("FSB 글자 묶음은 같은 길이로만 바꾼다")
    at = data.find(old, begin, code_end)
    if at < 0 or data.find(old, at + 1, code_end) >= 0:
        raise ValueError("FSB 글자 묶음을 코드 영역에서 하나로 찾지 못했다")
    return data[:at] + new + data[at + len(new):]


# 메인 메뉴 위 화면의 날짜(page_topmenu). 지역 설정 값에 따라 경우가 넷이고, 경우마다 년·월·일 지역 변수
# (-4·-5·-6)를 서식 문자열 앞에 미는 차례가 다르다(sprintf는 나중에 민 값부터 쓴다).
#   -6·-5·-4 → 년/월/일(일본어), -4·-6·-5 → 월/일/년(영어, 한국어 설정 에뮬레이터는 이 경우), -4·-5·-6 → 일/월/년(유럽)
# 한국어는 어느 경우든 일본어 경우의 차례로 밀어 년.월.일로 보인다(서식은 scripts.json에서 %d.%d.%d).
_DATE_FORMATS = (b"%d/%d/%d", b"%d.%d.%d")
_DATE_LOCALS = tuple(bytes.fromhex(f"0b00{slot:02x}ff") for slot in (0xFA, 0xFB, 0xFC))
DATE_SITES = 4


def year_first_dates(data: bytes) -> bytes:
    """날짜 서식 문자열을 미는 곳마다 바로 앞의 세 지역 변수 밀기를 년·월·일 차례(-6·-5·-4)로 바꾼다."""
    begin, code_end, strings = fsb_strings(data)
    formats = {offset for offset, text in strings.items() if text in _DATE_FORMATS}
    patched = bytearray(data)
    sites = 0
    for position in range(begin, code_end - 15, 4):
        if data[position + 12] != 0x13 or int.from_bytes(data[position + 13:position + 16], "little") not in formats:
            continue
        words = tuple(data[position + 4 * index:position + 4 * index + 4] for index in range(3))
        if sorted(words) != sorted(_DATE_LOCALS):
            raise ValueError(f"날짜 서식 앞의 밀기가 년·월·일 지역 변수가 아니다 {position:#x}")
        patched[position:position + 12] = b"".join(_DATE_LOCALS)
        sites += 1
    if sites != DATE_SITES:
        raise ValueError(f"날짜 서식을 미는 곳이 {DATE_SITES}곳이 아니다: {sites}")
    return bytes(patched)


FSB_CODE_FIXES = {"page_topmenu": year_first_dates}


def _block_users(data: bytes, block: bytes) -> list[int]:
    """코드 안 글자 묶음의 주소를 미는 명령(0x19, 부호 있는 24비트 낱말 거리, 다음 명령 기준)의 자리들."""
    begin, code_end, _ = fsb_strings(data)
    at = data.find(block, begin, code_end)
    if at < 0 or data.find(block, at + 1, code_end) >= 0:
        raise ValueError("FSB 글자 묶음을 코드 영역에서 하나로 찾지 못했다")
    users = []
    for position in range(begin, code_end - 3, 4):
        if data[position] == 0x19:
            distance = int.from_bytes(data[position + 1:position + 4], "little", signed=True)
            if position + 4 + 4 * distance == at:
                users.append(position)
    return users


def patch_fsb_key_filler(data: bytes, block: bytes, filler: str) -> bytes:
    """자판 묶음(block)을 넘기는 바로 앞 명령이 미는 빈 칸 표시 문자열(○)을 filler로 바꾼다.
    다른 자판의 ○ 참조는 그대로 두고, filler는 문자열 풀 끝에 새로 붙인다."""
    begin, code_end, strings = fsb_strings(data)
    pool = struct.unpack_from("<I", data, 12)[0]
    users = _block_users(data, block)
    if len(users) != 1:
        raise ValueError(f"자판 묶음을 넘기는 곳이 하나가 아니다 {[hex(u) for u in users]}")
    push = users[0] - 4
    offset = int.from_bytes(data[push + 1:push + 4], "little")
    if data[push] != 0x13 or strings.get(offset) != _EMPTY_KEY.encode():
        raise ValueError("자판 묶음 바로 앞에서 빈 칸 표시(○)를 밀지 않는다")
    patched = bytearray(data)
    patched[push + 1:push + 4] = (len(patched) - pool).to_bytes(3, "little")
    patched.extend(filler.encode("utf-8") + b"\0")
    struct.pack_into("<I", patched, 16, len(patched))
    return bytes(patched)


# 이름 첫 글자 자판의 키 틀은 스크립트가 아니라 GUI 묶음(gui/en/gui01~06.z5, 메뉴 색 6가지) 안 모델 page_kb.c5의
# 사각형 26개(A~Z 자리, 10·10·6칸)다. 키 글자를 비워도 틀은 남으므로, 14자음 뒤의 틀 12개를 넓이 없는 사각형으로 접는다.
# 정점 기록은 (x, y, z, uv, 색) 20바이트이고 키 틀은 z = -1, 26×22다. 크기·자리는 바꾸지 않는다.
GUI_SKINS = tuple(f"gui/en/gui{index:02d}.z5" for index in range(1, 7))
KEYBOARD_MODEL = "page_kb.c5"
_KEY_FRAME = (26.0, 22.0)
_KEY_ROWS = (10, 10, 6)


def c5_models(raw: bytes) -> dict[str, tuple[int, int]]:
    """풀린 GUI 묶음(c5)의 모델 목록 {이름: (자리, 크기)}. 목록은 머리 +0x5C부터 (이름 자리, 크기, 자리) 3낱말씩."""
    if raw[:2] != b"\xc5\x78":
        raise ValueError("전국도감 GUI 묶음(c5) 머리가 아니다")
    count, = struct.unpack_from("<I", raw, 0x24)
    start, = struct.unpack_from("<I", raw, 0x5C)
    table, = struct.unpack_from("<I", raw, 0x64)
    models = {}
    for index in range(count):
        name_at, size, at = struct.unpack_from("<3I", raw, start + 12 * index)
        name = raw[table + name_at:raw.index(b"\0", table + name_at)].decode("ascii")
        models[name] = (at, size)
    return models


def _vertex(model: bytes, at: int) -> tuple[float, float, float] | None:
    """at의 20바이트가 GUI 정점 기록(z = -1 또는 -2, 색의 알파 0xFF, 화면 안 좌표)이면 (x, y, z)."""
    if at + 20 > len(model):
        return None
    x, y, z = struct.unpack_from("<3f", model, at)
    color, = struct.unpack_from("<I", model, at + 16)
    if z in (-1.0, -2.0) and color >> 24 == 0xFF and abs(x) < 512 and abs(y) < 512:
        return x, y, z
    return None


def _key_frames(model: bytes) -> list[int]:
    """모델 안 키 틀 사각형(정점 4개)의 첫 정점 자리들, 키 차례(위 줄부터, 왼쪽부터)로.
    정점 기록이 이어지는 줄을 찾아 줄 처음부터 4개씩 사각형으로 묶는다."""
    frames = []
    at = 0
    while at < len(model):
        if _vertex(model, at) is None:
            at += 4
            continue
        run = []
        while (vertex := _vertex(model, at)) is not None:
            run.append((at, vertex))
            at += 20
        if len(run) % 4:
            raise ValueError(f"자판 모델의 정점 줄이 사각형 단위가 아니다 ({len(run)}개)")
        for first in range(0, len(run), 4):
            vertices = [vertex for _, vertex in run[first:first + 4]]
            xs = sorted({x for x, _, _ in vertices})
            ys = sorted({y for _, y, _ in vertices})
            if (all(z == -1.0 for _, _, z in vertices) and len(xs) == 2 and len(ys) == 2
                    and (xs[1] - xs[0], ys[1] - ys[0]) == _KEY_FRAME):
                frames.append((-ys[1], xs[0], run[first][0]))
    frames.sort()
    rows = [sum(1 for top, _, _ in frames if top == row) for row in sorted({top for top, _, _ in frames})]
    if tuple(rows) != _KEY_ROWS or len({at for _, _, at in frames}) != sum(_KEY_ROWS):
        raise ValueError(f"자판 모델의 키 틀이 A~Z 배치(10·10·6)가 아니다: {rows}")
    return [at for _, _, at in frames]


def hide_key_frames(raw: bytes, keys: int) -> bytes:
    """풀린 GUI 묶음의 이름 자판 모델에서 keys번째(0부터) 뒤 키 틀을 첫 정점 한 점으로 접는다(그려지지 않는다)."""
    at, size = c5_models(raw)[KEYBOARD_MODEL]
    model = bytearray(raw[at:at + size])
    for frame in _key_frames(bytes(model))[keys:]:
        x, y = struct.unpack_from("<2f", model, frame)
        for index in range(1, 4):
            struct.pack_into("<2f", model, frame + 20 * index, x, y)
    return raw[:at] + bytes(model) + raw[at + size:]


def _check_table(records: bytes, data_at: int, count: int, row: int) -> None:
    head = data_at - _TABLE_HEAD
    if (struct.unpack_from("<HI", records, head) != (0x118, count)
            or struct.unpack_from("<I", records, head + 14)[0] != row):
        raise ValueError(f"전국도감 Pro 정렬 표 머리가 예상과 다르다 {data_at:#x}")


def _order_columns(records: bytes, data_at: int, count: int, row: int) -> dict[int, list[int]]:
    _check_table(records, data_at, count, row)
    return {col: [struct.unpack_from("<h", records, data_at + i * row + col)[0] for i in range(count)]
            for col in range(0x10, row, 2)}


def _species_order(records: bytes, names: list[str]) -> dict[int, list[int]]:
    """종 차례 표의 열마다 (기준 → 이름 → 순번) 차례. 특성 기준은 특성 표 번호(=그 언어 특성 이름순)다.
    +0x1C는 언어마다 같아 이름이 끼지 않으므로 다시 만들지 않는다."""
    def field(s: int, rel: int, fmt: str = "<B") -> int:
        return struct.unpack_from(fmt, records, SPECIES_NAMES + s * SPECIES_SIZE + rel)[0]

    def second(s: int, rel: int) -> int:  # 둘째 타입·알그룹이 없으면(0xFF) 맨 앞
        value = field(s, rel)
        return -1 if value == 0xFF else value

    def single_first(s: int, first: int, other: int) -> tuple:
        # 하나뿐인 것부터 첫째 값으로, 둘인 것은 둘째 값 → 첫째 값으로
        a, b = field(s, first), field(s, other)
        return (b != 0xFF, a if b == 0xFF else b, a)

    rules = {
        0x10: lambda s: (field(s, 0x54, "<H"),),
        0x12: lambda s: (),
        0x14: lambda s: (field(s, 0x50),),
        0x16: lambda s: (field(s, 0x8C, "<H"),),
        0x18: lambda s: (field(s, 0x90),),
        0x1A: lambda s: (field(s, 0xCD), second(s, 0xCE)),
        0x1E: lambda s: (field(s, 0x91), second(s, 0x92)),
        0x20: lambda s: single_first(s, 0xCD, 0xCE),
        0x22: lambda s: single_first(s, 0x91, 0x92),
        0x24: lambda s: (field(s, 0xC), field(s, 0xE, "<h")),
        0x26: lambda s: (field(s, 0xE, "<h"), field(s, 0xC)),
        0x28: lambda s: (field(s, 0x10, "<h"), field(s, 0xC)),
        0x2A: lambda s: (field(s, 0x56, "<h"), field(s, 0x54, "<H")),
        0x2C: lambda s: (field(s, 0xA4, "<H"),),
        **{0x2E + 2 * stat: (lambda s, stat=stat: (field(s, 0xBC + stat),)) for stat in range(6)},
        0x3A: lambda s: (field(s, 0x4, "<H"),),
    }
    return {col: sorted(range(SPECIES_RECORDS), key=lambda s, rule=rule: (*rule(s), names[s], s))
            for col, rule in rules.items()}


def _move_order(records: bytes, keys: list[str]) -> dict[int, list[int]]:
    """기술 차례 표: +0x10은 위력 내림차순(위력 없음·변동은 한데 묶는다), +0x12는 이름순. 둘 다 그다음 기술 번호."""
    power = [struct.unpack_from("<H", records, MOVE_NAMES + i * 0x48 + 4)[0] for i in range(pokedex_black2.MOVE_COUNT)]
    return {
        0x10: sorted(range(len(keys)), key=lambda i: (-(power[i] if power[i] > 1 else 0), keys[i], i)),
        0x12: sorted(range(len(keys)), key=lambda i: (keys[i], i)),
    }


def _english_move_key(name: str) -> str:
    """원본 기술 이름순의 비교 규칙: 대소문자·붙임표·악센트를 무시한다(Mud-Slap은 Muddy Water 뒤)."""
    plain = "".join(c for c in unicodedata.normalize("NFD", name) if not unicodedata.combining(c))
    return plain.replace("-", "").casefold()


def _move_names(records: bytes, pool: bytes) -> list[str]:
    return [_pool_text(pool, struct.unpack_from("<I", records, MOVE_NAMES + i * 0x48)[0])
            for i in range(pokedex_black2.MOVE_COUNT)]


def _pool_text(pool: bytes, offset: int) -> str:
    return pool[offset:pool.index(0, offset)].decode("utf-8")


def _section_ends(order: list[int], group) -> list[int]:
    """이름순 차례(order)를 group(종 순번 → 묶음 번호)으로 나눈 묶음마다의 끝 자리. 묶음 번호는 줄지 않아야 한다."""
    groups = [group(s) for s in order]
    if groups != sorted(groups):
        raise ValueError("이름순 차례에서 색인 묶음이 앞뒤로 섞였다")
    return [i + 1 for i in range(len(groups)) if i + 1 == len(groups) or groups[i + 1] != groups[i]]


def _name_sections(records: bytes) -> list[int]:
    at = SECTIONS + _NAME_SECTION_ROW * SPECIES_ORDER_ROW + 0x10
    values = list(struct.unpack_from("<24h", records, at))
    return values[:values.index(0)] if 0 in values else values


def _english_tab(name: str) -> int:
    letter = unicodedata.normalize("NFD", name)[0].upper()
    return next(i for i, tab in enumerate(_ENGLISH_TABS) if letter in tab)


def _write_order(records: bytearray, data_at: int, row: int, columns: dict[int, list[int]]) -> None:
    for col, order in columns.items():
        if sorted(order) != list(range(len(order))):
            raise ValueError(f"정렬 표 열 +{col:#x}이 순번을 모두 한 번씩 담지 않는다")
        for i, value in enumerate(order):
            struct.pack_into("<h", records, data_at + i * row + col, value)


def order_tables(stock: bytes, stock_pool: bytes, records: bytes, pool: bytes) -> bytes:
    """한국어 자료(records·pool)의 특성 표를 한국어 이름순으로 다시 놓고(종 기록의 특성 번호도 바꾼다),
    종·기술 차례 표의 이름이 끼는 열을 한국어 이름으로 다시 만든다. 먼저 같은 규칙이 영어 원본 표를 그대로 만드는지 본다."""
    count = pokedex_black2.ABILITY_COUNT
    if struct.unpack_from("<I", stock, 4)[0] != count or struct.unpack_from("<I", stock, 16)[0] != 0x20:
        raise ValueError("전국도감 Pro 특성 표 머리가 예상과 다르다")
    english = species_names(stock, stock_pool)
    stock_species = _order_columns(stock, SPECIES_ORDER, SPECIES_RECORDS, SPECIES_ORDER_ROW)
    for col, order in _species_order(stock, english).items():
        if order != stock_species[col]:
            raise ValueError(f"종 정렬 표 +{col:#x} 규칙이 영어 원본과 맞지 않는다")
    stock_moves = _order_columns(stock, MOVE_ORDER, pokedex_black2.MOVE_COUNT, MOVE_ORDER_ROW)
    english_moves = [_english_move_key(name) for name in _move_names(stock, stock_pool)]
    for col, order in _move_order(stock, english_moves).items():
        if order != stock_moves[col]:
            raise ValueError(f"기술 정렬 표 +{col:#x} 규칙이 영어 원본과 맞지 않는다")
    stock_abilities = [_pool_text(stock_pool, struct.unpack_from("<I", stock, ABILITIES + i * 0x20)[0]) for i in range(count)]
    if stock_abilities != sorted(stock_abilities):
        raise ValueError("전국도감 Pro 영어 특성 표가 이름순이 아니다")
    _check_table(stock, SECTIONS, SECTION_ROWS, SPECIES_ORDER_ROW)
    name_column = stock_species[0x10 + 2 * _NAME_SECTION_ROW]
    if _section_ends(name_column, lambda s: _english_tab(english[s])) != _name_sections(stock):
        raise ValueError("이름순 색인 묶음 규칙이 영어 원본(ABC…YZ)과 맞지 않는다")

    patched = bytearray(records)
    # 특성 행은 0x20바이트: 앞 0x10은 빈 행 머리(ABILITIES - 0x10부터), 뒤 0x10이 자료(이름·설명·설명·0)다.
    # 자료 부분만 옮긴다. 마지막 행 자료 바로 뒤(0x14D2)에 다음 표 머리가 붙어 있다.
    if any(records[ABILITIES - 0x10 + i * 0x20:ABILITIES + i * 0x20] != bytes(0x10) for i in range(count)):
        raise ValueError("전국도감 Pro 특성 행 머리가 비어 있지 않다")
    rows = [records[ABILITIES + i * 0x20:ABILITIES + i * 0x20 + 0x10] for i in range(count)]
    korean_abilities = [_pool_text(pool, struct.unpack_from("<I", row)[0]) for row in rows]
    order = sorted(range(count), key=lambda i: (korean_abilities[i], i))
    moved = {old: new for new, old in enumerate(order)}
    for new, old in enumerate(order):
        patched[ABILITIES + new * 0x20:ABILITIES + new * 0x20 + 0x10] = rows[old]
    for s in range(SPECIES_RECORDS):
        for rel, fmt in _ABILITY_FIELDS:
            at = SPECIES_NAMES + s * SPECIES_SIZE + rel
            value = struct.unpack_from(fmt, patched, at)[0]
            if value in moved:
                struct.pack_into(fmt, patched, at, moved[value])
            elif value != -1:  # 둘째·숨은 특성이 없으면 -1
                raise ValueError(f"종 기록의 특성 번호가 표 밖이다 #{s} +{rel:#x}={value}")
    korean = species_names(patched, pool)
    species_order = _species_order(bytes(patched), korean)
    _write_order(patched, SPECIES_ORDER, SPECIES_ORDER_ROW, species_order)
    _write_order(patched, MOVE_ORDER, MOVE_ORDER_ROW, _move_order(bytes(patched), _move_names(patched, pool)))
    # ｢이름｣ 정렬의 색 띠·색인 탭: 첫 자음 묶음(TAB_LEADS)의 끝 자리. 탭 글자는 page_viewer.fsb에서 같은 차례로 바꾼다.
    sections = _section_ends(species_order[0x10 + 2 * _NAME_SECTION_ROW],
                             lambda s: max(i for i, lead in enumerate(TAB_LEADS)
                                           if CONSONANTS.index(lead) <= CONSONANTS.index(lead_consonant(korean[s]))))
    if len(sections) != len(TAB_LEADS):
        raise ValueError("한국어 색인 묶음 수가 탭 글자 수와 다르다")
    section_at = SECTIONS + _NAME_SECTION_ROW * SPECIES_ORDER_ROW + 0x10
    struct.pack_into("<24h", patched, section_at, *sections, *[0] * (24 - len(sections)))
    # 바뀐 바이트는 특성 자료, 종 기록의 특성 번호, 두 정렬 표의 열, 이름순 색인 행 안에만 있어야 한다
    # (표 머리 등을 덮으면 앱이 표를 못 찾아 멈춘다).
    allowed = set(range(section_at, section_at + 48))
    for i in range(count):
        allowed.update(range(ABILITIES + i * 0x20, ABILITIES + i * 0x20 + 0x10))
    for s in range(SPECIES_RECORDS):
        for rel, fmt in _ABILITY_FIELDS:
            at = SPECIES_NAMES + s * SPECIES_SIZE + rel
            allowed.update(range(at, at + struct.calcsize(fmt)))
        allowed.update(range(SPECIES_ORDER + s * SPECIES_ORDER_ROW + 0x10, SPECIES_ORDER + (s + 1) * SPECIES_ORDER_ROW))
    for m in range(pokedex_black2.MOVE_COUNT):
        allowed.update(range(MOVE_ORDER + m * MOVE_ORDER_ROW + 0x10, MOVE_ORDER + m * MOVE_ORDER_ROW + 0x14))
    if stray := [at for at in range(len(records)) if records[at] != patched[at] and at not in allowed]:
        raise ValueError(f"정렬 표를 고치다 다른 자리가 바뀌었다 {[hex(at) for at in stray[:5]]}")
    return bytes(patched)


def romfs_files(romfs: Path) -> dict[str, bytes]:
    scripts = _read("scripts.json")
    bank = {int(offset): text for offset, text in _read("data.json").items()}
    paths = {}
    if unknown := FSB_CODE_FIXES.keys() - scripts.keys():
        raise ValueError(f"번역 없는 FSB의 코드 고침 {sorted(unknown)}")
    for name, translations in scripts.items():
        path = f"scripts_en/{name}.fsb"
        source = (romfs / path).read_bytes()
        if fix := FSB_CODE_FIXES.get(name):
            source = fix(source)
        patched, changed = patch_fsb(source, translations)
        if missing := translations.keys() - changed:
            raise ValueError(f"{name}: FSB에 문자열 참조가 없습니다. {sorted(missing)[:5]}")
        paths[path] = patched
    for name, (old, new, filler) in FSB_BLOCKS.items():
        path = f"scripts_en/{name}.fsb"
        paths[path] = patch_fsb_block(paths.get(path) or (romfs / path).read_bytes(), old, new)
        if filler:
            paths[path] = patch_fsb_key_filler(paths[path], new, filler)
    records = [lzh8.decompress((romfs / f"data/{language}/data.flz").read_bytes()) for language in LOCALES]
    pools = [lzh8.decompress((romfs / f"data/{language}/stringpool.binz").read_bytes()) for language in LOCALES]
    official = pokedex_black2.load()
    shared, separate = split_fields(records[0], black2_fields(records[0], pools[0], bank, official))
    classes = classification_fields(records[0], pools[0], official["classifications"])
    separate.update(classes)
    separate.update(metric_fields(records, pools))
    class_offsets = {struct.unpack_from("<I", records[0], at)[0] for at in classes}
    bank = {offset: text for offset, text in {**bank, **shared}.items() if offset not in class_offsets}
    new_records, new_pool = relocate_pool(records, pools, bank)
    new_records, new_pool = link_fields(new_records, new_pool, separate)
    descriptions = official["descriptions"]
    new_records, new_pool = replace_descriptions(new_records, new_pool, descriptions)
    # ｢정렬｣ 다이얼·특성 고르기의 차례는 data.flz의 정렬 표를 그대로 보인다(영어 차례면 눈설왕·케이시·앱솔… 순이었다).
    new_records = order_tables(records[0], pools[0], new_records, new_pool)
    # LZH8 파일은 원본처럼 압축해 넣는다(풀린 크기로 담으면 읽기 버퍼가 몇 배로 커진다. 게임은 LZ11을 읽지 못한다).
    paths["data/en/data.flz"] = lzh8.compress(new_records)
    paths["data/en/stringpool.binz"] = lzh8.compress(new_pool)
    # 기술마다 배우는 포켓몬 목록 등은 pokemonlistpool에 영어 이름순으로 미리 정렬돼 있다.
    lists = "data/en/pokemonlistpool.binz"
    paths[lists] = lzh8.compress(sort_lists(lzh8.decompress((romfs / lists).read_bytes()),
                                            species_names(records[0], pools[0]), species_names(new_records, new_pool)))
    logo = "gui/en/gui_title.z5"
    paths[logo] = pokedex_logo.app_logo((romfs / "gui/jp/gui_title.z5").read_bytes())
    for skin in GUI_SKINS:
        paths[skin] = lzh8.compress(hide_key_frames(lzh8.decompress((romfs / skin).read_bytes()), len(CONSONANTS)))
    script_text = (text for translations in scripts.values() for text in translations.values())
    wanted = {ord(char) for text in (*bank.values(), *separate.values(), *script_text, *descriptions.values(), CONSONANTS)
              for char in text if "\uac00" <= char <= "\ud7a3" or "\u3131" <= char <= "\u318e"}
    system = mario_photo.system_font()
    # 본문 글꼴(font_eu)의 한글은 한국판 블랙 2 대화창 글꼴의 비트맵을 그대로 쓴다. 공유 글꼴을 11화소로 줄이면
    # 획이 반투명하게 번져 타입 배지처럼 색 바탕 위에서 흐려진다. 큰 글꼴(sub_eu)은 공유 글꼴을 줄여 만든다.
    # 한글 10행의 윗선을 라틴 대문자 윗선(2행)에 맞춘다. 타입 배지(16행) 안 글자 가운데가 일본어판(7행)에
    # 가까워진다(1행에서 시작하면 5.5행, 2행이면 6.5행).
    hangul = {**pokedex_black2.load_font(), "top": 2}
    # 자판·색인 탭의 자음(ㄱ~ㅎ)은 ｢그·느…흐｣ 글리프에서 ㅡ를 지워 만든다(공유 글꼴의 호환 자모는 작은 글자다).
    consonants = {ord(lead): 0xAC00 + (_LEADS.index(lead) * 21 + 18) * 28 for lead in CONSONANTS}
    for name in ("font_eu", "sub_eu"):
        path = f"font/{name}.bcfna"
        tree = bcfna.sheet_tree((romfs / "font/font_jp.bcfna").read_bytes()) if name == "font_eu" else None
        paths[path] = bcfna.extend((romfs / path).read_bytes(), system, wanted, tree=tree,
                                   bitmaps=hangul if name == "font_eu" else None, consonants=consonants)
    return paths
