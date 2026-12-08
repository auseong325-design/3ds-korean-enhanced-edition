"""전자 설명서(Manual.bcma)와 그 안의 레이아웃(BCLYT) 읽기·고치기·다시 묶기.

Manual.bcma는 압축하지 않은 darc이고, 안에 LZ11로 압축한 darc(`*.arc`)가 들어 있다:

    BcmaInfo.arc             언어·지역 목록, 텍스처 묶음 이름 (blyt/BcmaInfo.bclyt)
    <지역>_<언어>_index.arc    목차: 쪽 제목, 분류, 쪽마다 조각 수 (blyt/Index.bclyt)
    <지역>_<언어>_large.arc    큰 글자 쪽: Page_NNN_large_M.bclyt(조각), _bg(바탕), _info(자리 정보)
    <지역>_<언어>_small.arc    작은 글자 쪽
    <지역>_<언어>_texture.arc  그림 (timg/*.bclim)

쪽 조각은 닌텐도의 ManualEditor가 만든 것으로, 글은 **한 줄에 txt1 하나**씩 미리 줄바꿈해 놓았다.
이 모듈은 구획을 더하거나 빼지 않는다: txt1의 글자, 팬(pane)의 자리·크기, 사용자 데이터의 숫자만 바꾼다.
그래서 고친 파일의 구조는 원본과 같고, 고치지 않은 파일은 바이트까지 같다.

BCLYT 구획 머리: magic(4) size(4). 팬 공통(0x4C): +0x08 flags, origin, alpha · +0x0C 이름[16] · +0x24 자리 xyz ·
+0x30 회전 · +0x3C 배율 xy · +0x44 크기 wh. txt1: +0x4C 버퍼 바이트 · +0x4E 글자 바이트(끝의 0 포함) · +0x50 재질 번호 ·
+0x52 글꼴 번호 · +0x58 글자 오프셋(0x74) · +0x5C 위 색 · +0x60 아래 색 · +0x64 글꼴 크기 xy · +0x6C 자간 · +0x70 줄 간격.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .darc import build_darc, read_darc
from .lz import compress, decompress

PANE_KINDS = ("pan1", "txt1", "pic1", "wnd1", "bnd1")
TEXT_OFFSET = 0x74


class BcmaError(ValueError):
    pass


def read_bcma(data: bytes) -> dict[str, dict[str, bytes]]:
    """Manual.bcma → {묶음 이름: {안의 경로: 내용}}."""
    out: dict[str, dict[str, bytes]] = {}
    for name, blob in read_darc(data).items():
        inner = blob if blob[:4] == b"darc" else decompress(blob)
        if inner[:4] != b"darc":
            raise BcmaError(f"{name}: darc가 아니다")
        out[name] = read_darc(inner)
    return out


def _inner_align(name: str) -> int:
    """안쪽 묶음에서 파일이 놓이는 정렬. 원본은 그림(bclim)을 0x80, 나머지를 4에 맞춘다."""
    return 0x80 if name.lower().endswith(".bclim") else 4


def build_inner(files: dict[str, bytes]) -> bytes:
    """안쪽 묶음(압축 전 darc). 원본과 같은 정렬로 놓는다."""
    return build_darc(files, align=4, align_for=_inner_align)


def build_bcma(arcs: dict[str, dict[str, bytes]]) -> bytes:
    """{묶음 이름: {경로: 내용}} → Manual.bcma. 안쪽 묶음은 LZ11로 압축한다(원본과 같다)."""
    return build_darc({name: compress(build_inner(files)) for name, files in arcs.items()})


def check_bcma(data: bytes) -> list[str]:
    """다시 묶은 Manual.bcma의 구조와 정렬을 본다. 문제 목록(없으면 빈 목록)."""
    problems: list[str] = []
    for arc, blob in read_darc(data).items():
        inner = decompress(blob)
        _bom, _hlen, _ver, size, table, _tlen, _doff = struct.unpack_from("<HHIIIII", inner, 4)
        if size != len(inner):
            problems.append(f"{arc}: darc 크기가 머리와 다르다")
        count = struct.unpack_from("<III", inner, table)[2]
        files = read_darc(inner)
        offsets = [struct.unpack_from("<III", inner, table + 12 * i) for i in range(count)]
        positions = [off for name_off, off, _ in offsets if not name_off & 0x01000000]
        for (name, content), offset in zip(files.items(), positions):
            if offset % _inner_align(name):
                problems.append(f"{arc}/{name}: 정렬이 원본과 다르다({offset:#x})")
            if name.endswith(".bclyt"):
                problems += [f"{arc}/{name}: {p}" for p in check_layout(content)]
    return problems


@dataclass
class Pane:
    """팬 하나. 자리는 부모 기준(tx, ty)과 쪽 기준(x, y: 아래로 갈수록 y가 커진다)."""
    layout: "Layout"
    index: int                      # 구획 번호
    kind: str
    name: str
    parent: "Pane | None"
    depth: int
    children: list["Pane"] = field(default_factory=list)

    def _f(self, offset: int) -> float:
        return struct.unpack_from("<f", self.layout.sections[self.index][1], offset)[0]

    def _set_f(self, offset: int, value: float) -> None:
        struct.pack_into("<f", self.layout.sections[self.index][1], offset, value)

    @property
    def visible(self) -> bool:
        return bool(self.layout.sections[self.index][1][0x08] & 1)

    @visible.setter
    def visible(self, value: bool) -> None:
        raw = self.layout.sections[self.index][1]
        raw[0x08] = (raw[0x08] | 1) if value else (raw[0x08] & ~1)

    tx = property(lambda self: self._f(0x24), lambda self, v: self._set_f(0x24, v))
    ty = property(lambda self: self._f(0x28), lambda self, v: self._set_f(0x28, v))
    width = property(lambda self: self._f(0x44), lambda self, v: self._set_f(0x44, v))
    height = property(lambda self: self._f(0x48), lambda self, v: self._set_f(0x48, v))

    @property
    def x(self) -> float:
        return self.tx + (self.parent.x if self.parent and self.parent.parent else 0.0)

    @property
    def y(self) -> float:
        """쪽 맨 위에서 아래로 잰 거리(레이아웃 좌표는 위가 +라서 부호를 뒤집는다)."""
        return -self.ty + (self.parent.y if self.parent and self.parent.parent else 0.0)

    # ── txt1 ──
    @property
    def text(self) -> str:
        raw = self.layout.sections[self.index][1]
        length = struct.unpack_from("<H", raw, 0x4E)[0]
        offset = struct.unpack_from("<I", raw, 0x58)[0]
        return raw[offset:offset + length].decode("utf-16-le").rstrip("\0")

    @text.setter
    def text(self, value: str) -> None:
        if self.kind != "txt1":
            raise BcmaError(f"{self.name}: txt1이 아니다")
        raw = self.layout.sections[self.index][1]
        if struct.unpack_from("<I", raw, 0x58)[0] != TEXT_OFFSET:
            raise BcmaError(f"{self.name}: 글자 오프셋이 예상과 다르다")
        body = (value + "\0").encode("utf-16-le") if value else b""
        new = bytearray(raw[:TEXT_OFFSET]) + body + bytes(-len(body) % 4)
        struct.pack_into("<I", new, 4, len(new))
        struct.pack_into("<HH", new, 0x4C, len(body), len(body))
        self.layout.sections[self.index] = ("txt1", new)

    @property
    def font_size(self) -> float:
        return self._f(0x64)

    @font_size.setter
    def font_size(self, value: float) -> None:
        ratio = value / self._f(0x64)
        self._set_f(0x64, value)
        self._set_f(0x68, self._f(0x68) * ratio)     # 글꼴 크기의 세로도 같은 비율로

    line_height = property(lambda self: self._f(0x68))
    char_space = property(lambda self: self._f(0x6C), lambda self, v: self._set_f(0x6C, v))

    @property
    def color(self) -> bytes:
        return bytes(self.layout.sections[self.index][1][0x5C:0x60])


class Layout:
    """BCLYT 한 파일. 구획 목록을 그대로 들고 있다가 그대로 다시 쓴다."""

    def __init__(self, data: bytes):
        if data[:4] != b"CLYT":
            raise BcmaError("BCLYT가 아니다")
        self.bom, self.header_size, self.version, size, count = struct.unpack_from("<HHIIH", data, 4)
        if size != len(data):
            raise BcmaError("BCLYT 크기가 머리와 다르다")
        self.header_tail = bytes(data[0x12:self.header_size])
        self.sections: list[tuple[str, bytearray]] = []
        pos = self.header_size
        for _ in range(count):
            magic, length = struct.unpack_from("<4sI", data, pos)
            if length < 8 or pos + length > len(data):
                raise BcmaError("BCLYT 구획 크기가 이상하다")
            self.sections.append((magic.decode("ascii"), bytearray(data[pos:pos + length])))
            pos += length
        if pos != len(data):
            raise BcmaError("BCLYT 구획이 파일 끝과 맞지 않는다")
        self._build_tree()

    def _build_tree(self) -> None:
        self.panes: list[Pane] = []
        stack: list[Pane] = []
        last: Pane | None = None
        for index, (magic, raw) in enumerate(self.sections):
            if magic == "pas1":
                if last is None:
                    raise BcmaError("pas1 앞에 팬이 없다")
                stack.append(last)
            elif magic == "pae1":
                if not stack:
                    raise BcmaError("pae1이 남는다")
                last = stack.pop()
            elif magic in PANE_KINDS:
                name = bytes(raw[0x0C:0x1C]).split(b"\0")[0].decode("ascii")
                parent = stack[-1] if stack else None
                last = Pane(self, index, magic, name, parent, len(stack))
                if parent:
                    parent.children.append(last)
                self.panes.append(last)
        if stack:
            raise BcmaError("pas1이 닫히지 않았다")

    def to_bytes(self) -> bytes:
        body = b"".join(bytes(raw) for _, raw in self.sections)
        size = self.header_size + len(body)
        return b"CLYT" + struct.pack("<HHIIH", self.bom, self.header_size, self.version, size, len(self.sections)) \
            + self.header_tail + body

    def find(self, name: str) -> Pane:
        for pane in self.panes:
            if pane.name == name:
                return pane
        raise KeyError(name)

    # ── lyt1: 화면(쪽) 크기 ──
    @property
    def size(self) -> tuple[float, float]:
        raw = next(raw for magic, raw in self.sections if magic == "lyt1")
        return struct.unpack_from("<ff", raw, 0x0C)

    # ── usd1: 사용자 데이터 ──
    def user_data(self, pane: Pane) -> dict[str, list | str]:
        """팬 바로 뒤의 usd1(있으면)의 내용."""
        if pane.index + 1 >= len(self.sections) or self.sections[pane.index + 1][0] != "usd1":
            return {}
        raw = self.sections[pane.index + 1][1]
        out: dict[str, list | str] = {}
        for i in range(struct.unpack_from("<H", raw, 8)[0]):
            at = 12 + 12 * i
            name_off, data_off, count, kind = struct.unpack_from("<IIHB", raw, at)
            name = bytes(raw[at + name_off:]).split(b"\0")[0].decode("ascii")
            if kind == 0:
                out[name] = bytes(raw[at + data_off:at + data_off + count]).decode("ascii")
            else:
                out[name] = list(struct.unpack_from(f"<{count}{'i' if kind == 1 else 'f'}", raw, at + data_off))
        return out

    def set_user_ints(self, pane: Pane, name: str, values: list[int]) -> None:
        """usd1의 정수 배열을 같은 길이의 값으로 바꾼다."""
        raw = self.sections[pane.index + 1][1]
        if self.sections[pane.index + 1][0] != "usd1":
            raise BcmaError(f"{pane.name}: usd1이 없다")
        for i in range(struct.unpack_from("<H", raw, 8)[0]):
            at = 12 + 12 * i
            name_off, data_off, count, kind = struct.unpack_from("<IIHB", raw, at)
            if bytes(raw[at + name_off:]).split(b"\0")[0].decode("ascii") == name:
                if kind != 1 or count != len(values):
                    raise BcmaError(f"{pane.name}.{name}: 형이나 길이가 다르다")
                struct.pack_into(f"<{count}i", raw, at + data_off, *values)
                return
        raise KeyError(name)

    def names(self, magic: str) -> list[str]:
        """txl1(텍스처)·fnl1(글꼴) 이름 목록."""
        for kind, raw in self.sections:
            if kind == magic:
                count = struct.unpack_from("<I", raw, 8)[0]
                return [bytes(raw[12 + struct.unpack_from("<I", raw, 12 + 4 * i)[0]:]).split(b"\0")[0].decode("ascii")
                        for i in range(count)]
        return []

    def rename_textures(self, replacements: dict[str, str]) -> None:
        """텍스처 이름을 바꾸면서 재질이 참조하는 목록 순서를 유지한다."""
        names = self.names("txl1")
        offsets = bytearray(4 * len(names))
        strings = bytearray()
        for index, name in enumerate(names):
            struct.pack_into("<I", offsets, 4 * index, len(offsets) + len(strings))
            strings += replacements.get(name, name).encode("ascii") + b"\0"
        for index, (magic, raw) in enumerate(self.sections):
            if magic == "txl1":
                body = raw[:12] + offsets + strings
                body += bytes(-len(body) % 4)
                struct.pack_into("<I", body, 4, len(body))
                self.sections[index] = (magic, body)
                return


def check_layout(data: bytes) -> list[str]:
    """고친 BCLYT의 구조를 다시 읽어 본다. 문제 목록(없으면 빈 목록)."""
    problems: list[str] = []
    try:
        layout = Layout(data)
    except BcmaError as exc:
        return [str(exc)]
    materials = 0
    for magic, raw in layout.sections:
        if len(raw) % 4:
            problems.append(f"{magic}: 크기가 4의 배수가 아니다")
        if magic == "mat1":
            materials = struct.unpack_from("<I", raw, 8)[0]
    for pane in layout.panes:
        if pane.kind != "txt1":
            continue
        raw = layout.sections[pane.index][1]
        buf, length, material, font = struct.unpack_from("<HHHH", raw, 0x4C)
        if length > buf or length % 2 or TEXT_OFFSET + length > len(raw):
            problems.append(f"{pane.name}: 글자 길이가 구획과 맞지 않는다")
        if length and bytes(raw[TEXT_OFFSET + length - 2:TEXT_OFFSET + length]) != b"\0\0":
            problems.append(f"{pane.name}: 글자 끝에 0이 없다")
        if material >= materials:
            problems.append(f"{pane.name}: 재질 번호가 범위를 넘는다")
        if font >= len(layout.names("fnl1")):
            problems.append(f"{pane.name}: 글꼴 번호가 범위를 넘는다")
    return problems
