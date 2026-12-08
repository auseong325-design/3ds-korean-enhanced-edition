"""지원하는 BadgeCade 설치본에서, 자체 한국어 문구만 담은 Luma IPS를 만든다."""
from __future__ import annotations

import hashlib
import re
import struct

from .ips import make_ips
from .msbt import encode_text


_FORMAT = re.compile(rb"%(?:%|(?:\d+\$)?[-+#0 '.0-9*]*(?:hh|ll|h|l|j|z|t|L)?[diuoxXfFeEgGaAcsp])")


def client_ips(code: bytes, spec: dict) -> bytes:
    """버전별 원본 해시를 확인하고, 문자열 슬롯 또는 선언된 페이지 여백만 사용한다."""
    if hashlib.sha256(code).hexdigest() != spec["sha256"]:
        raise ValueError("지원하는 BadgeCade 실행 파일과 해시가 다릅니다")
    base = int(spec["base"], 16)
    spans = [tuple(int(value, 16) for value in span) for span in spec["string_padding"]]
    for start, stop in spans:
        if not 0 < start < stop <= len(code) or any(code[start:stop]):
            raise ValueError("문구를 담을 여백이 원본과 다릅니다")
    patched = bytearray(code)
    addresses = {value for (value,) in struct.iter_unpack("<I", code) if base <= value < base + len(code)}
    locations = [[start, stop] for start, stop in spans]
    for offset, translation in spec["strings"].items():
        pos = int(offset, 16)
        end = code.find(b"\0", pos)
        if not 0 < pos < end < spans[0][0] or code[pos - 1] != 0:
            raise ValueError(f"문구 슬롯이 잘못됐습니다 ({offset})")
        original = code[pos:end]
        localized = translation.encode("utf-8")
        if b"\0" in localized or _FORMAT.findall(original) != _FORMAT.findall(localized):
            raise ValueError(f"문구의 제어 서식이 달라졌습니다 ({offset})")
        original_pointer = struct.pack("<I", base + pos)
        refs = [hit.start() for hit in re.finditer(re.escape(original_pointer), code) if hit.start() % 4 == 0]
        if not refs:
            raise ValueError(f"문구의 주소 참조를 찾지 못했습니다 ({offset})")
        if len(localized) <= len(original) and not any(base + at in addresses for at in range(pos + 1, end + 1)):
            patched[pos:end] = localized.ljust(len(original), b"\0")
            continue
        need = len(localized) + 1
        location = next((area for area in locations if area[1] - area[0] >= need), None)
        if location is None:
            raise ValueError("BadgeCade 한국어 문구가 페이지 여백을 넘습니다")
        cursor = location[0]
        stop = cursor + need
        patched[cursor:stop] = localized + b"\0"
        for ref in refs:
            struct.pack_into("<I", patched, ref, base + cursor)
        location[0] = stop
    return make_ips(code, patched, merge_gap=0)


def append_dialogue_table(code: bytes, exheader: bytes, spec: dict) -> tuple[bytes, bytes]:
    """시험용 CIA에서 원본 BSS의 주소·초깃값을 보존하고 그 뒤에 번역표를 붙인다."""
    data, pages, size, bss = struct.unpack_from("<4I", exheader, 0x30)
    end_of_bss = data + pages * 0x1000 + ((bss + 0xFFF) & ~0xFFF)
    if data + pages * 0x1000 != 0x100000 + len(code) or end_of_bss != 0x4CD000 or size > pages * 0x1000:
        raise ValueError("지원하는 배지 뽑기 센터 데이터 배치와 다릅니다")
    rows = spec["rows"]
    if not rows or len(rows) > 331:
        raise ValueError("SpotPass 번역 항목 수가 유효하지 않습니다")
    chosen = {}
    for row in rows:
        key = (row["size"], int(row["fingerprint"], 16))
        if key in chosen and chosen[key] != row["ko"]:
            raise ValueError("같은 SpotPass 원문에 서로 다른 번역이 있습니다")
        chosen[key] = row["ko"]
    records = bytearray(struct.pack("<I", len(chosen)))
    records_size = len(records) + len(chosen) * 12
    strings = bytearray()
    for (size, fingerprint), translation in chosen.items():
        encoded = encode_text(translation)
        records += struct.pack("<3I", size, fingerprint, end_of_bss + records_size + len(strings))
        strings += encoded
    prefix = code.ljust(end_of_bss - 0x100000, b"\0")
    result = prefix + records + strings
    result = result.ljust((len(result) + 0xFFF) & ~0xFFF, b"\0")
    new_data_size = len(result) - (data - 0x100000)
    fixed_header = bytearray(exheader)
    struct.pack_into("<3I", fixed_header, 0x34, new_data_size // 0x1000, new_data_size, 0)
    return result, bytes(fixed_header)
