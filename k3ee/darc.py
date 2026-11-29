"""darc 아카이브(시스템 타이틀 RomFS의 레이아웃·메시지 묶음) 읽기."""

from __future__ import annotations

import struct


def read_darc(data: bytes) -> dict[str, bytes]:
    """darc 바이트열 → {경로: 내용}. 경로는 `/`로 구분하고 루트의 `.`는 뺀다."""
    if data[:4] != b"darc":
        raise ValueError("darc가 아니다")
    _bom, _hlen, _ver, _fsize, tbl_off, _tbl_len, _data_off = struct.unpack_from("<HHIIIII", data, 4)
    root = struct.unpack_from("<III", data, tbl_off)
    count = root[2]
    names_off = tbl_off + count * 12

    def name_at(off: int) -> str:
        end = names_off + off
        while data[end : end + 2] != b"\0\0":
            end += 2
        return data[names_off + off : end].decode("utf-16le")

    files: dict[str, bytes] = {}
    stack: list[tuple[int, str]] = []  # (끝 인덱스, 경로)
    for i in range(count):
        name_off, offset, length = struct.unpack_from("<III", data, tbl_off + i * 12)
        while stack and i >= stack[-1][0]:
            stack.pop()
        name = name_at(name_off & 0xFFFFFF)
        prefix = stack[-1][1] if stack else ""
        if name_off & 0x01000000:
            path = prefix if name in ("", ".") else f"{prefix}{name}/"
            stack.append((length, path))
        else:
            files[prefix + name] = data[offset : offset + length]
    return files


def replace_in_darc(data: bytes, changes: dict[str, bytes]) -> bytes:
    """darc 안의 파일 내용만 바꾼다. 항목 순서·이름 표는 그대로 두고 데이터 구역을 다시 쌓는다.

    각 파일의 정렬은 원본 오프셋에서 추정한다(0x80/0x20/4 중 원본이 지키던 가장 큰 값).
    없는 경로가 있으면 KeyError. 바꾼 것이 없으면 원본과 같은 바이트가 나온다.
    """
    if data[:4] != b"darc":
        raise ValueError("darc가 아니다")
    _bom, _hlen, _ver, _fsize, tbl_off, _tbl_len, data_off = struct.unpack_from("<HHIIIII", data, 4)
    count = struct.unpack_from("<III", data, tbl_off)[2]
    names_off = tbl_off + count * 12

    def name_at(off: int) -> str:
        end = names_off + off
        while data[end : end + 2] != b"\0\0":
            end += 2
        return data[names_off + off : end].decode("utf-16le")

    entries = []  # (인덱스, 경로, 오프셋, 길이)
    stack: list[tuple[int, str]] = []
    for i in range(count):
        name_off, offset, length = struct.unpack_from("<III", data, tbl_off + i * 12)
        while stack and i >= stack[-1][0]:
            stack.pop()
        name = name_at(name_off & 0xFFFFFF)
        prefix = stack[-1][1] if stack else ""
        if name_off & 0x01000000:
            stack.append((length, prefix if name in ("", ".") else f"{prefix}{name}/"))
        else:
            entries.append((i, prefix + name, offset, length))

    unknown = sorted(set(changes) - {e[1] for e in entries})
    if unknown:
        raise KeyError(f"darc에 없는 경로: {unknown}")

    out = bytearray(data[:data_off])
    for i, path, offset, length in sorted(entries, key=lambda e: e[2]):
        align = next(a for a in (0x80, 0x20, 4, 1) if offset % a == 0)
        out += b"\0" * (-len(out) % align)
        content = changes.get(path, data[offset : offset + length])
        struct.pack_into("<II", out, tbl_off + i * 12 + 4, len(out), len(content))
        out += content
    struct.pack_into("<I", out, 0x0C, len(out))
    return bytes(out)


def build_darc(files: dict[str, bytes], *, align: int = 0x20, align_for=None) -> bytes:
    """{경로: 내용}으로 darc를 새로 만든다. 경로는 `/`로 구분하고, 같은 폴더의 항목은 대소문자를 가리지 않는 이름순으로 둔다(원본과 같다).

    align은 데이터 구역의 시작과 파일의 기본 정렬이다. align_for(이름)이 있으면 파일마다 그 값으로 맞춘다
    (파일 안의 텍스처를 GPU가 그대로 쓰는 묶음은 원본의 정렬을 지켜야 한다: 어긋나면 실기에서 화면이 멈춘다)."""
    tree: dict = {}
    for path, content in files.items():
        node = tree
        parts = path.split("/")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = content

    entries: list[list] = []  # [이름, 폴더 여부, 부모/내용, 끝 인덱스]
    def walk(name: str, node: dict, parent: int) -> None:
        me = len(entries)
        entries.append([name, True, parent, 0])
        for key in sorted(node, key=str.lower):
            if isinstance(node[key], dict):
                walk(key, node[key], me)
            else:
                entries.append([key, False, node[key], 0])
        entries[me][3] = len(entries)

    entries.append(["", True, 0, 0])
    walk(".", tree, 0)
    entries[0][3] = len(entries)

    names = bytearray()
    name_offs = []
    for name, *_ in entries:
        name_offs.append(len(names))
        names += name.encode("utf-16le") + b"\0\0"
    table_len = len(entries) * 12 + len(names)
    data_off = (0x1C + table_len + align - 1) & ~(align - 1)
    payload = bytearray()
    table = bytearray()
    for (name, is_dir, extra, end), noff in zip(entries, name_offs):
        if is_dir:
            table += struct.pack("<III", 0x01000000 | noff, extra, end)
        else:
            file_align = align_for(name) if align_for else align
            payload += b"\0" * (-(data_off + len(payload)) % file_align)
            table += struct.pack("<III", noff, data_off + len(payload), len(extra))
            payload += extra
    total = data_off + len(payload)
    header = b"darc" + struct.pack("<HHIIIII", 0xFEFF, 0x1C, 0x01000000, total, 0x1C, table_len, data_off)
    body = header + bytes(table) + bytes(names)
    return body + b"\0" * (data_off - len(body)) + bytes(payload)
