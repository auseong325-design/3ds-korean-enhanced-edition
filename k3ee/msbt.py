"""MSBT(메시지 스튜디오 바이너리 텍스트) 읽기·고쳐 쓰기.

문자열 안의 제어 태그는 텍스트로 왕복 가능한 표기로 바꾼다.
  0x0E 태그: `<그룹.태그>` 또는 `<그룹.태그:16진 인자>`
  0x0F 닫는 태그: `</그룹.태그>`
  글자 `<` 자체: `<lt>`
"""

from __future__ import annotations

import re
import struct

_TAG = re.compile(r"<(/?)(\d+)\.(\d+)(?::([0-9A-Fa-f]*))?>|<lt>")


def _sections(data: bytes) -> list[tuple[bytes, int, int]]:
    """[(매직, 본문 시작, 본문 길이)]"""
    if data[:8] != b"MsgStdBn":
        raise ValueError("MSBT가 아니다")
    out = []
    pos = 0x20
    while pos + 0x10 <= len(data):
        magic, size = struct.unpack_from("<4sI", data, pos)
        out.append((magic, pos + 0x10, size))
        pos = (pos + 0x10 + size + 0xF) & ~0xF
    return out


def decode_text(raw: bytes) -> str:
    """TXT2 항목 하나(UTF-16LE, 끝의 널 포함 가능) → 표기 문자열."""
    out = []
    i = 0
    while i + 1 < len(raw):
        c = raw[i] | raw[i + 1] << 8
        i += 2
        if c == 0:
            break
        if c == 0x0E:
            group, tag, size = struct.unpack_from("<HHH", raw, i)
            payload = raw[i + 6 : i + 6 + size]
            i += 6 + size
            out.append(f"<{group}.{tag}:{payload.hex().upper()}>" if payload else f"<{group}.{tag}>")
        elif c == 0x0F:
            group, tag = struct.unpack_from("<HH", raw, i)
            i += 4
            out.append(f"</{group}.{tag}>")
        elif c == 0x3C:
            out.append("<lt>")
        else:
            out.append(chr(c))
    return "".join(out)


def encode_text(text: str) -> bytes:
    """표기 문자열 → TXT2 항목(끝의 널 포함)."""
    out = bytearray()
    pos = 0
    for m in _TAG.finditer(text):
        out += text[pos : m.start()].encode("utf-16le")
        pos = m.end()
        if m.group(0) == "<lt>":
            out += "<".encode("utf-16le")
        elif m.group(1):
            out += struct.pack("<HHH", 0x0F, int(m.group(2)), int(m.group(3)))
        else:
            payload = bytes.fromhex(m.group(4) or "")
            out += struct.pack("<HHHH", 0x0E, int(m.group(2)), int(m.group(3)), len(payload)) + payload
    out += text[pos:].encode("utf-16le")
    return bytes(out) + b"\0\0"


def _read_txt2(body: bytes) -> list[bytes]:
    n = struct.unpack_from("<I", body, 0)[0]
    offs = list(struct.unpack_from(f"<{n}I", body, 4)) + [len(body)]
    return [body[offs[i] : offs[i + 1]] for i in range(n)]


def _read_labels(body: bytes) -> dict[str, int]:
    labels: dict[str, int] = {}
    groups = struct.unpack_from("<I", body, 0)[0]
    for g in range(groups):
        cnt, off = struct.unpack_from("<II", body, 4 + g * 8)
        for _ in range(cnt):
            ln = body[off]
            name = body[off + 1 : off + 1 + ln].decode("ascii", "replace")
            labels[name] = struct.unpack_from("<I", body, off + 1 + ln)[0]
            off += 5 + ln
    return labels


def read_msbt(data: bytes) -> dict[str, str]:
    """레이블 → 문자열(표기 형식). LBL1이 없으면 번호를 레이블로 쓴다."""
    texts: list[str] = []
    labels: dict[str, int] = {}
    for magic, start, size in _sections(data):
        body = data[start : start + size]
        if magic == b"TXT2":
            texts = [decode_text(raw) for raw in _read_txt2(body)]
        elif magic == b"LBL1":
            labels = _read_labels(body)
    if not labels:
        return {str(i): t for i, t in enumerate(texts)}
    return {name: texts[idx] if idx < len(texts) else "" for name, idx in labels.items()}


def patch_msbt(data: bytes, changes: dict[str, str]) -> bytes:
    """`changes`의 레이블만 새 문자열로 바꾼 MSBT를 돌려준다. 나머지 바이트는 그대로 둔다.

    없는 레이블이 있으면 KeyError. 바꾼 것이 없으면 원본과 같은 바이트가 나온다.
    """
    secs = _sections(data)
    labels: dict[str, int] = {}
    for magic, start, size in secs:
        if magic == b"LBL1":
            labels = _read_labels(data[start : start + size])
    unknown = sorted(set(changes) - set(labels))
    if unknown:
        raise KeyError(f"MSBT에 없는 레이블: {unknown[:5]}")

    out = bytearray(data[:0x20])
    for magic, start, size in secs:
        body = data[start : start + size]
        if magic == b"TXT2":
            raws = _read_txt2(body)
            for name, text in changes.items():
                raws[labels[name]] = encode_text(text)
            table = bytearray(struct.pack("<I", len(raws)))
            pos = 4 + 4 * len(raws)
            for raw in raws:
                table += struct.pack("<I", pos)
                pos += len(raw)
            body = bytes(table) + b"".join(raws)
        header = bytearray(data[start - 0x10 : start])
        struct.pack_into("<I", header, 4, len(body))
        out += header + body + b"\xAB" * (-len(body) % 16)
    struct.pack_into("<I", out, 0x12, len(out))
    return bytes(out)
