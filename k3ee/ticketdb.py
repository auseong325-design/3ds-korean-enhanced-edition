"""본체 NAND의 티켓 데이터베이스(`dbs/ticket.db`)를 PC에서 읽는다(읽기만 한다).

본체 도구(apps/k3ee-rs/src/core/ticket.rs)의 읽기와 따로 짠 대조용 구현이다. 형식은 3dbrew의 설명(DISA·DIFF, Inner FAT,
Title Database)과 소유자 본체의 실제 파일로 맞췄다.

    파일 0x100: DIFF 머리 — 표 두 벌의 위치, 표 크기, 본문 위치, 지금 쓰는 표의 SHA-256(해시가 맞는 쪽이 쓰는 표다)
    표: DIFI → IVFC(레벨 4의 위치·크기) + DPFS(레벨 1~3: 각 레벨이 두 벌씩 있고, 윗 레벨의 비트가 블록마다 어느 벌인지 고른다)
    레벨 4: "TICK" 머리 0x10 + BDRI(파일 표, FAT, 데이터 블록)
    파일 하나 = 타이틀 하나: u32 장수, 이어서 (u32 크기, 티켓)이 장수만큼

ticket.db는 본체 고유 파일이다. `workspace/private/` 밖에 두지 않는다(AGENTS.md 4절).
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path

from k3ee.build import BuildError

XS_ISSUER = b"Root-CA00000003-XS0000000c"
_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
_ENTRY = 0x2C


def _bit(words: bytes, index: int) -> int:
    """비트 표: 리틀 엔디언 32비트 낱말, 낱말 안에서는 높은 비트부터."""
    word = struct.unpack_from("<I", words, (index // 32) * 4)[0]
    return (word >> (31 - index % 32)) & 1


class _Diff:
    def __init__(self, data: bytes):
        self.data = data
        head = data[0x100:0x300]
        if head[:4] != b"DIFF":
            raise BuildError("ticket.db가 아닙니다(DIFF 머리 없음).")
        first, second, table_size, self.base, _size = struct.unpack_from("<5Q", head, 8)
        tables = [data[at:at + table_size] for at in (first, second)]
        table = next((t for t in tables if hashlib.sha256(t).digest() == head[0x34:0x54]), None)
        if table is None or table[:4] != b"DIFI":
            raise BuildError("ticket.db의 표가 머리의 해시와 맞지 않습니다.")
        ivfc_at, ivfc_size, dpfs_at, dpfs_size = struct.unpack_from("<4Q", table, 8)
        self.external, self.selector = table[0x38], table[0x39]
        self.external_at = struct.unpack_from("<Q", table, 0x3C)[0]
        ivfc = table[ivfc_at:ivfc_at + ivfc_size]
        self.level4 = struct.unpack_from("<QQ", ivfc, 0x10 + 3 * 0x18)
        dpfs = table[dpfs_at:dpfs_at + dpfs_size]
        self.levels = [struct.unpack_from("<QQI", dpfs, 8 + n * 0x18) for n in range(3)]

    def _level2(self, at: int, length: int) -> bytes:
        offset, size, _ = self.levels[0]
        start = self.base + offset + self.selector * size
        level1 = self.data[start:start + size]
        offset, size, log = self.levels[1]
        out = bytearray()
        while length:
            take = min(length, (1 << log) - at % (1 << log))
            where = self.base + offset + _bit(level1, at >> log) * size + at
            out += self.data[where:where + take]
            at, length = at + take, length - take
        return bytes(out)

    def _level3(self, at: int, length: int) -> bytes:
        offset, size, log = self.levels[2]
        out = bytearray()
        while length:
            block = at >> log
            take = min(length, (1 << log) - at % (1 << log))
            where = self.base + offset + _bit(self._level2((block // 32) * 4, 4), block % 32) * size + at
            out += self.data[where:where + take]
            at, length = at + take, length - take
        return bytes(out)

    def read(self, at: int, length: int) -> bytes:
        offset, size = self.level4
        if at + length > size:
            raise BuildError("ticket.db: 레벨 4 밖을 읽으려 했습니다.")
        if self.external:
            where = self.base + self.external_at + at
            return self.data[where:where + length]
        return self._level3(offset + at, length)


@dataclass(frozen=True)
class TicketHead:
    title: int
    ticket_id: int
    console: int        # 0이 아니면 그 본체에만 발급된 티켓

    @property
    def personal(self) -> bool:
        return self.console != 0


def ticket_head(ticket: bytes) -> TicketHead:
    if len(ticket) < 0x2A4 or ticket[:4] != bytes.fromhex("00010004"):
        raise BuildError("RSA-2048·SHA-256 서명 티켓이 아닙니다.")
    ticket_id, console, title = struct.unpack_from(">QIQ", ticket, 0x1D0)
    return TicketHead(title, ticket_id, console)


def xs_modulus(cetk: bytes) -> int:
    """CDN의 cetk(티켓 + 인증서 묶음)에서 티켓 서명 인증서(XS0000000c)의 공개 키를 꺼낸다."""
    at = cetk.find(b"XS0000000c", 0x350)
    while at >= 0:
        # 인증서: 발급자 0x40, 키 종류 4(1 = RSA-2048), 이름 0x40, 날짜 4, 그다음이 키. 이름이 XS0000000c인 것을 찾는다
        if cetk[at - 4:at] == bytes.fromhex("00000001"):
            return int.from_bytes(cetk[at + 0x44:at + 0x144], "big")
        at = cetk.find(b"XS0000000c", at + 1)
    raise BuildError("cetk에 XS0000000c 인증서가 없습니다.")


def signed(ticket: bytes, modulus: int) -> bool:
    """닌텐도의 서명이 맞는가(PKCS#1 v1.5, SHA-256, 본문은 0x140부터 끝까지)."""
    if len(ticket) < 0x180 or ticket[:4] != bytes.fromhex("00010004") or ticket[0x140:0x180].rstrip(b"\0") != XS_ISSUER:
        return False
    padded = pow(int.from_bytes(ticket[4:0x104], "big"), 65537, modulus).to_bytes(0x100, "big")
    digest = hashlib.sha256(ticket[0x140:]).digest()
    return padded == b"\x00\x01" + b"\xff" * (0x100 - 3 - len(_SHA256_PREFIX) - 32) + b"\x00" + _SHA256_PREFIX + digest


def read_tickets(source: Path | bytes) -> list[tuple[int, bytes]]:
    """ticket.db에 든 티켓을 (타이틀 ID, 티켓 바이트)로 모두 돌려준다. 파일 표의 순서 그대로다."""
    diff = _Diff(source if isinstance(source, bytes) else Path(source).read_bytes())
    base = 0x10  # "TICK" 머리 다음

    def read(at: int, length: int) -> bytes:
        return diff.read(base + at, length)

    head = read(0, 0x20)
    if head[:4] != b"BDRI":
        raise BuildError("ticket.db: BDRI 머리 없음.")
    info = read(struct.unpack_from("<Q", head, 8)[0], 0x68)
    block_size = struct.unpack_from("<I", info, 4)[0]
    fat_at = struct.unpack_from("<Q", info, 0x28)[0]
    data_at = struct.unpack_from("<Q", info, 0x38)[0]
    table_block, _count, table_max = struct.unpack_from("<III", info, 0x58)

    def chain(first: int, size: int) -> bytes:
        out = bytearray()
        node, steps = first + 1, 0
        while node and len(out) < size:
            _prev, after = struct.unpack("<II", read(fat_at + node * 8, 8))
            last = node
            if after & 0x80000000:  # 블록 여러 개짜리 마디: 다음 칸에 (처음, 끝)
                begin, end = struct.unpack("<II", read(fat_at + (node + 1) * 8, 8))
                if begin != node | 0x80000000:
                    raise BuildError("ticket.db: FAT 마디가 예상과 다릅니다.")
                last = end
            out += read(data_at + (node - 1) * block_size, (last - node + 1) * block_size)
            node, steps = after & 0x7FFFFFFF, steps + 1
            if steps > 1 << 20:
                raise BuildError("ticket.db: FAT 사슬이 끝나지 않습니다.")
        return bytes(out[:size])

    table = chain(table_block, (table_max + 1) * _ENTRY)
    out: list[tuple[int, bytes]] = []
    for index in range(1, struct.unpack_from("<I", table, 0)[0]):
        _parent, title, _sibling, _unknown, first, size = struct.unpack_from("<IQIIIQ", table, index * _ENTRY)
        blob = chain(first, size)
        at = 4
        for _ in range(struct.unpack_from("<I", blob, 0)[0]):
            length = struct.unpack_from("<I", blob, at)[0]
            out.append((title, blob[at + 4:at + 4 + length]))
            at += 4 + length
    return out
