"""시스템에서 읽는 SMDH 한국어 짧은·긴 이름."""
from __future__ import annotations

SMDH_SIZE = 0x36C0
KOREAN = 8 + 7 * 0x200
TITLE_FIELDS = (slice(KOREAN, KOREAN + 0x80), slice(KOREAN + 0x80, KOREAN + 0x180))
PUBLISHER = slice(KOREAN + 0x180, KOREAN + 0x200)


def korean_fields(data: bytes) -> tuple[str, str, str]:
    if len(data) != SMDH_SIZE or data[:4] != b"SMDH":
        raise ValueError("올바른 SMDH가 아닙니다.")
    return tuple(data[field].decode("utf-16-le").split("\0", 1)[0] for field in (*TITLE_FIELDS, PUBLISHER))


def publisher_name(data: bytes) -> str:
    _, _, korean = korean_fields(data)
    if korean.strip():
        return korean
    for language in (1, 0):
        start = 8 + language * 0x200 + 0x180
        publisher = data[start:start + 0x80].decode("utf-16-le").split("\0", 1)[0]
        if publisher.strip():
            return publisher
    return ""


def encode_field(text: str, size: int) -> bytes:
    if not text.strip() or "\0" in text:
        raise ValueError("SMDH 표기가 비었거나 널 문자가 들어 있습니다.")
    value = text.encode("utf-16-le") + b"\0\0"
    if len(value) > size:
        raise ValueError(f"SMDH 표기가 너무 깁니다: {text}")
    return value


def with_korean_name(data: bytes, name: str, *, long_name: str | None = None) -> bytes:
    publisher = publisher_name(data)
    out = bytearray(data)
    long_name = name if long_name is None else long_name
    for field, text in zip(TITLE_FIELDS, (name, long_name), strict=True):
        length = field.stop - field.start
        out[field] = encode_field(text, length).ljust(length, b"\0")
    if publisher and data[PUBLISHER.start:PUBLISHER.start + 2] == b"\0\0":
        out[PUBLISHER] = encode_field(publisher, 0x80).ljust(0x80, b"\0")
    return bytes(out)
