"""닌텐도 CDN에서 받은 파일(tmd, cetk, 콘텐츠)을 설치용 CIA로 묶는다.

내용물은 손대지 않는다: 티켓·TMD·콘텐츠는 CDN의 바이트 그대로이고 서명도 닌텐도 것 그대로다.
CIA는 그것들을 순서대로 담는 그릇일 뿐이라 키가 필요 없다(검증에만 boot9가 필요하다).
"""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

TICKET_SIZE = 0x350
CERT_CA = 0x400
CERT_SMALL = 0x300


def _align64(n: int) -> int:
    return (n + 63) & ~63


def _tmd_size(tmd: bytes) -> int:
    count = struct.unpack_from(">H", tmd, 0x140 + 0x9E)[0]
    return 0xB04 + 0x30 * count


def parse_tmd_chunks(tmd: bytes) -> list[dict]:
    """TMD의 콘텐츠 목록: id, index, type, size, sha256."""
    count = struct.unpack_from(">H", tmd, 0x140 + 0x9E)[0]
    chunks = []
    for i in range(count):
        off = 0xB04 + 0x30 * i
        cid, index, ctype, size = struct.unpack_from(">IHHQ", tmd, off)
        chunks.append({"id": cid, "index": index, "type": ctype, "size": size, "sha256": tmd[off + 0x10 : off + 0x30]})
    return chunks


def build_cia(cdn_dir: Path, out_path: Path) -> dict:
    """`cdn_dir`(tmd, cetk, 콘텐츠 ID 이름의 파일들)을 CIA로 쓴다. 요약 정보를 돌려준다."""
    tmd_file = (cdn_dir / "tmd").read_bytes()
    cetk = (cdn_dir / "cetk").read_bytes()

    tmd_len = _tmd_size(tmd_file)
    tmd = tmd_file[:tmd_len]
    cp_cert = tmd_file[tmd_len : tmd_len + CERT_SMALL]
    ca_cert = tmd_file[tmd_len + CERT_SMALL : tmd_len + CERT_SMALL + CERT_CA]
    ticket = cetk[:TICKET_SIZE]
    xs_cert = cetk[TICKET_SIZE : TICKET_SIZE + CERT_SMALL]
    if len(cp_cert) != CERT_SMALL or len(ca_cert) != CERT_CA or len(xs_cert) != CERT_SMALL:
        raise ValueError(f"{cdn_dir}: tmd/cetk에 인증서가 붙어 있지 않다")
    if cetk[TICKET_SIZE + CERT_SMALL : TICKET_SIZE + CERT_SMALL + CERT_CA] != ca_cert:
        raise ValueError(f"{cdn_dir}: tmd와 cetk의 CA 인증서가 다르다")
    cert_chain = ca_cert + xs_cert + cp_cert

    chunks = parse_tmd_chunks(tmd)
    index_bits = bytearray(0x2000)
    total = 0
    for chunk in chunks:
        path = cdn_dir / f"{chunk['id']:08x}"
        if path.stat().st_size != chunk["size"]:
            raise ValueError(f"{path}: 크기가 TMD와 다르다")
        index_bits[chunk["index"] // 8] |= 0x80 >> (chunk["index"] % 8)
        total += chunk["size"]

    header = struct.pack("<IHHIIIIQ", 0x2020, 0, 0, len(cert_chain), len(ticket), len(tmd), 0, total) + bytes(index_bits)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("wb") as out:
        for part in (header, cert_chain, ticket, tmd):
            out.write(part)
            out.write(b"\0" * (_align64(len(part)) - len(part)))
        for chunk in chunks:
            out.write((cdn_dir / f"{chunk['id']:08x}").read_bytes())
    return {
        "title_id": tmd[0x18C:0x194].hex().upper(),
        "version": struct.unpack_from(">H", tmd, 0x1DC)[0],
        "contents": len(chunks),
        "size": out_path.stat().st_size,
    }


def verify_cia(path: Path) -> list[str]:
    """CIA를 다시 읽어 구조와 콘텐츠 해시를 확인한다. 문제 목록을 돌려준다(빈 목록이면 정상).

    콘텐츠 복호화에 boot9가 필요하다(k3ee.paths.ensure_boot9를 먼저 부른다).
    """
    from pyctr.crypto import CryptoEngine, Keyslot

    data = path.read_bytes()
    problems: list[str] = []
    hsize, _type, _ver, cert_len, tik_len, tmd_len, meta_len, content_len = struct.unpack_from("<IHHIIIIQ", data, 0)
    if hsize != 0x2020 or meta_len != 0:
        problems.append("헤더가 예상과 다르다")
    pos = _align64(hsize)
    cert_off, pos = pos, _align64(pos + cert_len)
    tik_off, pos = pos, _align64(pos + tik_len)
    tmd_off, pos = pos, _align64(pos + tmd_len)
    if cert_len != CERT_CA + 2 * CERT_SMALL or data[cert_off + 0x240 : cert_off + 0x245] != b"Root\0":
        problems.append("인증서 묶음이 예상과 다르다")
    ticket = data[tik_off : tik_off + tik_len]
    tmd = data[tmd_off : tmd_off + tmd_len]
    if ticket[0x1DC:0x1E4] != tmd[0x18C:0x194]:
        problems.append("티켓과 TMD의 타이틀 ID가 다르다")
    if pos + content_len != len(data):
        problems.append("콘텐츠 길이가 파일 크기와 맞지 않는다")

    crypto = CryptoEngine()
    crypto.load_from_ticket(ticket)
    for chunk in parse_tmd_chunks(tmd):
        raw = data[pos : pos + chunk["size"]]
        pos += chunk["size"]
        if chunk["type"] & 1:
            iv = struct.pack(">H", chunk["index"]) + b"\0" * 14
            raw = crypto.create_cbc_cipher(Keyslot.DecryptedTitlekey, iv).decrypt(raw)
        if hashlib.sha256(raw).digest() != chunk["sha256"]:
            problems.append(f"콘텐츠 {chunk['id']:08x}의 SHA-256이 TMD와 다르다")
    return problems
