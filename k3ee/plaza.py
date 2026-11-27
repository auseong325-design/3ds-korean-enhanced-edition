"""광장 업데이트의 6열 BMSM 문구. 키·스타일·제어 표시는 원본에서 보존한다."""
from __future__ import annotations

from collections import Counter
import re
import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class Message:
    key: str
    text: str
    start: int
    end: int
    style: str = ""


def messages(data: bytes) -> list[Message]:
    count, columns = struct.unpack_from("<II", data)
    if columns != 6:
        raise ValueError("6열 BMSM이 아님")
    pos = 8
    result = []
    for _ in range(count):
        for column in range(columns):
            while pos < len(data) and data[pos] == 0:
                pos += 1
            if column == 2:
                if data[pos:pos + 2] != b"\xff\xfe":
                    raise ValueError(f"UTF-16LE 표시 없음: {pos}")
                start = pos + 2
                pos = start
                while pos + 2 <= len(data) and data[pos:pos + 2] != b"\0\0":
                    pos += 2
                if pos + 2 > len(data):
                    raise ValueError("문구 끝이 잘림")
                result.append(Message(key, data[start:pos].decode("utf-16-le"), start, pos, style))
                pos += 2
            else:
                end = data.index(0, pos)
                value = data[pos:end].decode("ascii")
                if column == 0:
                    key = value
                elif column == 1:
                    style = value
                pos = end + 1
    if any(data[pos:]):
        raise ValueError("마지막 행 뒤에 데이터가 남음")
    return result


CONTROL = re.compile(r"\[[^\]]*\]|[-]")


# 대괄호로 싸였지만 제어 표시가 아니라 화면에 그대로 나오는 영어 문구.
BRACKET_TEXT = ("[Save Current Arrangement]",)


def row_ids(rows) -> list[str]:
    """행 키. 같은 키가 되풀이되면 두 번째부터 `키#2`처럼 순번을 붙인다."""
    seen = Counter()
    result = []
    for row in rows:
        seen[row.key] += 1
        result.append(row.key if seen[row.key] == 1 else f"{row.key}#{seen[row.key]}")
    return result


def translatable(text: str) -> bool:
    """제어 표시를 뺀 나머지에 글자가 있는 문구만 번역 대상이다."""
    return any(ch.isalpha() for ch in CONTROL.sub("", text))


def check_controls(source: str, text: str) -> None:
    """제어 표시와 버튼 기호는 종류와 개수가 원문과 같아야 한다(순서·줄바꿈은 자유)."""
    wanted = Counter(CONTROL.findall(source)) - Counter(BRACKET_TEXT)
    if "\0" in text or Counter(CONTROL.findall(text)) != wanted:
        raise ValueError("제어 표시 불일치")


PARTICLE = re.compile(r'\[Kor:Particle(?: char="(\w+)")? \]')
# 정발 실행 코드만 아는 조사 선택 표시. 앞말의 받침에 따라 한쪽을 골라 넣는다.
PARTICLE_FORMS = {"wo": "을(를)", "ha": "은(는)", "ga": "이(가)", "to": "와(과)", "ni": "(으)", "ya": "(이)"}


def static_particles(data: bytes) -> tuple[bytes, int]:
    """조사 선택 표시를 「을(를)」 같은 병기 표기로 바꾼다.

    해외판 후기 실행 코드에는 이 표시를 처리하는 부분이 없다(코드에 Kor·Particle 문자열이 없음).
    """
    table = {}
    rows = messages(data)
    for row, row_id in zip(rows, row_ids(rows)):
        text = PARTICLE.sub(lambda m: PARTICLE_FORMS.get(m.group(1), ""), row.text)
        if text != row.text:
            table[row_id] = text
    return localize(data, table, check=False)


def localize(data: bytes, translations: dict[str, str], *, check: bool = True) -> tuple[bytes, int]:
    """`row_ids`의 행 키로 문구를 바꾼다. 같은 영어 문구라도 행마다 따로 번역할 수 있다."""
    rows = messages(data)
    output = bytearray()
    cursor = changed = 0
    expected = []
    for row, row_id in zip(rows, row_ids(rows)):
        text = translations.get(row_id, row.text)
        expected.append((row.key, text))
        if text == row.text:
            continue
        try:
            if check:
                check_controls(row.text, text)
        except ValueError as error:
            raise ValueError(f"{error}: {row_id}") from None
        encoded = text.encode("utf-16-le")
        output.extend(data[cursor:row.start])
        output.extend(encoded)
        # 다음 필드의 원래 4바이트 정렬 나머지를 유지한다.
        output.extend(bytes((row.end - row.start - len(encoded)) % 4))
        cursor = row.end
        changed += 1
    output.extend(data[cursor:])
    rebuilt = bytes(output)
    if [(row.key, row.text) for row in messages(rebuilt)] != expected:
        raise ValueError("문구 재독해 실패")
    return rebuilt, changed


def table_records(data: bytes, columns: int, *, wide_text: bool = False):
    """원본 표에서 키와 행 전체 바이트를 얻는다. 패딩과 중복 키를 보존한다."""
    count, width = struct.unpack_from("<II", data)
    if width != columns:
        raise ValueError(f"열 개수 불일치: {width}")
    pos = 8
    for _ in range(count):
        start = pos
        for field in range(width):
            if wide_text and field == 2:
                if data[pos:pos+2] != bytes.fromhex("ff fe"):
                    raise ValueError(f"문구 시작 표시 없음: {pos}")
                pos += 2
                while pos + 2 <= len(data) and data[pos:pos+2] != bytes(2):
                    pos += 2
                if pos + 2 > len(data):
                    raise ValueError("잘린 UTF-16 문구")
                pos += 2
            else:
                end = data.index(0, pos)
                if field == 0:
                    key = data[pos:end].decode("ascii")
                pos = end + 1
            while pos < len(data) and data[pos] == 0:
                pos += 1
        yield key, data[start:pos]
    if pos != len(data):
        raise ValueError("행 수와 표 크기가 맞지 않음")


def merge_table(korean: bytes, donor: bytes, columns: int, *, wide_text: bool = False):
    """정발 행을 보존하고 키별 출현 횟수까지 대조해 해외판의 추가 행만 붙인다."""
    opts = {"wide_text": wide_text}
    original = list(table_records(korean, columns, **opts))
    available = Counter(key for key, _ in original)
    additions = []
    for key, record in table_records(donor, columns, **opts):
        if available[key]:
            available[key] -= 1
        else:
            additions.append((key, record))
    result = struct.pack("<I", len(original) + len(additions)) + korean[4:] + b"".join(
        record for _, record in additions
    )
    if list(table_records(result, columns, **opts)) != original + additions:
        raise ValueError("지역별 표 병합 재독해 실패")
    return result, len(additions)


def gfa_members(data: bytes) -> set[str]:
    """GFAC 0x301의 파일명 표를 읽는다. 압축된 데이터에는 원본 오프셋을 사용한다."""
    if len(data) < 0x30 or data[:8] != b"GFAC\x01\x03\0\0":
        raise ValueError("지원하지 않는 GFAC 헤더")
    index, index_size, payload, stored_size = struct.unpack_from("<4I", data, 0x0C)
    index_end = index + index_size
    if index != 0x2C or index_end > payload or payload + stored_size != len(data):
        raise ValueError("GFAC 색인 또는 데이터 범위 오류")
    count = struct.unpack_from("<I", data, index)[0]
    names_start = index + 4 + count * 16
    if names_start > index_end:
        raise ValueError("GFAC 행 수 오류")

    expanded_size = stored_size
    if data[payload:payload + 4] == b"GFCP":
        if stored_size < 20:
            raise ValueError("잘린 GFCP 헤더")
        expanded_size, packed_size = struct.unpack_from("<2I", data, payload + 12)
        if packed_size + 20 != stored_size:
            raise ValueError("GFCP 압축 크기 오류")

    names = set()
    previous_end = payload
    for i in range(count):
        _, name_flags, size, offset = struct.unpack_from("<4I", data, index + 4 + i * 16)
        name_offset = name_flags & 0x7FFFFFFF
        if not names_start <= name_offset < index_end:
            raise ValueError("GFAC 이름 오프셋 오류")
        if not previous_end <= offset <= offset + size <= payload + expanded_size:
            raise ValueError("GFAC 데이터 오프셋 오류")
        end = data.index(0, name_offset, index_end)
        name = data[name_offset:end].decode("ascii")
        if not name or name in names:
            raise ValueError("GFAC 파일명이 비어 있거나 중복됨")
        names.add(name)
        previous_end = offset + size
    return names
