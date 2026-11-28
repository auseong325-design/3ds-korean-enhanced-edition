"""광장 업데이트·DLC를 실기 설치용 CIA로 묶는다.

인증서 사슬·티켓·TMD는 공식 CIA의 것을 바탕으로 타이틀 ID·버전·콘텐츠 정보만 바꾼다.
콘텐츠는 암호화하지 않은 NCCH이고 TMD의 콘텐츠 종류에서도 암호화 표시를 뺀다. 바꾼 뒤의
서명은 맞지 않으므로 서명 검사를 끄는 커스텀 펌웨어(Luma3DS)에서만 설치·실행된다.
"""
from __future__ import annotations

import hashlib
import shutil
import struct
import subprocess
from pathlib import Path

TMD_SIG_RSA2048 = 0x10004
TMD_TITLE_ID = 0x18C
TMD_VERSION = 0x1DC
TMD_COUNT = 0x1DE
TMD_CHUNKS = 0xB04
TICKET_TITLE_ID = 0x1DC
TICKET_VERSION = 0x1E6
CONTENT_ENCRYPTED = 0x0001


def _align(n: int, a: int = 64) -> int:
    return (n + a - 1) & ~(a - 1)


def source_cia(root: Path, env_var: str = "K3EE_CIA_DIR") -> Path:
    """추출에 쓴 원본 CIA. root/info.json의 이름과 해시로 받은 파일 폴더(또는 env_var 폴더)에서 찾는다."""
    import json
    import os

    info = json.loads((root / "info.json").read_text("utf8"))
    folder = Path(os.environ.get(env_var, Path.home() / "Downloads"))
    path = folder / info["source"]
    if not path.exists():
        raise FileNotFoundError(f"원본 CIA가 없음: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 22), b""):
            digest.update(block)
    if digest.hexdigest() != info["source_sha256"]:
        raise ValueError(f"원본 CIA 해시 불일치: {path}")
    return path


def read_cia(path: Path, work: Path, indices: set[int] | None = None):
    """공식 CIA에서 인증서 사슬·티켓·TMD와 복호화한 콘텐츠(번호 → 파일)를 꺼낸다."""
    from pyctr.type.cia import CIAReader, CIASection
    from pyctr.type.ncch import NCCHSection

    from k3ee.paths import ensure_boot9

    ensure_boot9()
    work.mkdir(parents=True, exist_ok=True)
    apps = {}
    with CIAReader(path) as cia:
        parts = []
        for section in (CIASection.CertificateChain, CIASection.Ticket, CIASection.TitleMetadata):
            with cia.open_raw_section(section) as stream:
                parts.append(stream.read())
        for index, ncch in cia.contents.items():
            if indices is not None and index not in indices:
                continue
            apps[index] = work / f"{index:04x}.app"
            with ncch.open_raw_section(NCCHSection.FullDecrypted) as data, apps[index].open("xb") as dest:
                shutil.copyfileobj(data, dest, 1 << 22)
    return parts[0], bytearray(parts[1]), bytearray(parts[2]), apps


def tmd_chunks(tmd: bytes) -> list[dict]:
    count = struct.unpack_from(">H", tmd, TMD_COUNT)[0]
    result = []
    for i in range(count):
        at = TMD_CHUNKS + 0x30 * i
        cid, index, ctype, size = struct.unpack_from(">IHHQ", tmd, at)
        result.append({"id": cid, "index": index, "type": ctype, "size": size, "at": at})
    return result


def retitle(tmd: bytearray, ticket: bytearray, title_id: int, version: int | None = None):
    """TMD·티켓의 타이틀 ID(와 버전)를 바꾸고 콘텐츠 종류에서 암호화 표시를 뺀다."""
    if struct.unpack_from(">I", tmd, 0)[0] != TMD_SIG_RSA2048 or struct.unpack_from(">I", ticket, 0)[0] != TMD_SIG_RSA2048:
        raise ValueError("TMD·티켓 서명 형식이 예상과 다름")
    struct.pack_into(">Q", tmd, TMD_TITLE_ID, title_id)
    struct.pack_into(">Q", ticket, TICKET_TITLE_ID, title_id)
    if version is not None:
        struct.pack_into(">H", tmd, TMD_VERSION, version)
        struct.pack_into(">H", ticket, TICKET_VERSION, version)
    for chunk in tmd_chunks(tmd):
        struct.pack_into(">H", tmd, chunk["at"] + 6, chunk["type"] & ~CONTENT_ENCRYPTED)


def keep_contents(tmd: bytearray, indices: set[int]) -> bytearray:
    """TMD에서 indices에 든 콘텐츠만 남긴다."""
    chunks = [c for c in tmd_chunks(tmd) if c["index"] in indices]
    records = b"".join(bytes(tmd[c["at"]:c["at"] + 0x30]) for c in chunks)
    out = bytearray(tmd[:TMD_CHUNKS]) + records
    struct.pack_into(">H", out, TMD_COUNT, len(chunks))
    struct.pack_into(">HH", out, 0x204, 0, len(chunks))
    return out


def set_content(tmd: bytearray, index: int, path: Path):
    """index번 콘텐츠의 크기·SHA-256을 파일에 맞추고 정보 레코드 해시를 다시 계산한다."""
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 22), b""):
            digest.update(block)
            size += len(block)
    found = False
    for chunk in tmd_chunks(tmd):
        if chunk["index"] == index:
            struct.pack_into(">Q", tmd, chunk["at"] + 8, size)
            tmd[chunk["at"] + 0x10:chunk["at"] + 0x30] = digest.digest()
            found = True
    if not found:
        raise KeyError(f"TMD에 콘텐츠 {index}번이 없음")
    count = struct.unpack_from(">H", tmd, TMD_COUNT)[0]
    if struct.unpack_from(">HH", tmd, 0x204) != (0, count):
        raise ValueError("TMD 콘텐츠 정보 레코드가 예상과 다름")
    tmd[0x208:0x228] = hashlib.sha256(bytes(tmd[TMD_CHUNKS:TMD_CHUNKS + 0x30 * count])).digest()
    tmd[0x1E4:0x204] = hashlib.sha256(bytes(tmd[0x204:TMD_CHUNKS])).digest()


def write_cia(out: Path, certs: bytes, ticket: bytes, tmd: bytes, contents: dict[int, Path]) -> dict:
    """CIA를 쓴다. contents는 콘텐츠 번호 → NCCH 파일이며 TMD 순서대로 담는다."""
    chunks = tmd_chunks(tmd)
    if sorted(contents) != sorted(c["index"] for c in chunks):
        raise ValueError("콘텐츠 목록이 TMD와 다름")
    bits = bytearray(0x2000)
    total = 0
    for chunk in chunks:
        size = contents[chunk["index"]].stat().st_size
        if size != chunk["size"]:
            raise ValueError(f"콘텐츠 {chunk['index']} 크기가 TMD와 다름")
        bits[chunk["index"] // 8] |= 0x80 >> (chunk["index"] % 8)
        total += size
    header = struct.pack("<IHHIIIIQ", 0x2020, 0, 0, len(certs), len(ticket), len(tmd), 0, total) + bytes(bits)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("wb") as stream:
        for part in (header, certs, ticket, tmd):
            stream.write(part)
            stream.write(bytes(_align(len(part)) - len(part)))
        for chunk in chunks:
            with contents[chunk["index"]].open("rb") as src:
                shutil.copyfileobj(src, stream, 1 << 22)
    return {"title_id": f"{struct.unpack_from('>Q', tmd, TMD_TITLE_ID)[0]:016X}",
            "version": struct.unpack_from(">H", tmd, TMD_VERSION)[0],
            "contents": len(chunks), "bytes": out.stat().st_size}


def build_exefs(files: list[tuple[str, bytes]]) -> bytes:
    """ExeFS(0x200 머리 + 0x200 정렬 파일, 해시는 뒤에서부터)."""
    if len(files) > 10:
        raise ValueError("ExeFS 파일은 10개까지")
    header = bytearray(0x200)
    body = bytearray()
    for i, (name, data) in enumerate(files):
        body += bytes(_align(len(body), 0x200) - len(body))
        struct.pack_into("<8sII", header, 0x10 * i, name.encode("ascii"), len(body), len(data))
        header[0x1E0 - 0x20 * i:0x200 - 0x20 * i] = hashlib.sha256(data).digest()
        body += data
    return bytes(header) + bytes(body) + bytes(_align(len(body), 0x200) - len(body))


def ncch_parts(tool: Path, ncch: Path, work: Path) -> dict[str, Path]:
    """복호화된 NCCH를 3dstool로 머리·확장 헤더·로고·평문·ExeFS·RomFS로 나눈다."""
    work.mkdir(parents=True, exist_ok=True)
    kind = "cxi" if ncch.read_bytes()[0x18D] & 0x02 else "cfa"
    names = {"header": "--header", "exh": "--exh", "logo": "--logo", "plain": "--plain",
             "exefs": "--exefs", "romfs": "--romfs"}
    args = [str(tool), "-xvtf", kind, str(ncch)]
    for name, flag in names.items():
        if kind == "cfa" and name in ("exh", "logo", "plain"):
            continue
        args += [flag, str(work / f"{name}.bin")]
    subprocess.run(args, check=True, capture_output=True)
    return {name: work / f"{name}.bin" for name in names if (work / f"{name}.bin").exists()}


def assemble_ncch(tool: Path, kind: str, out: Path, parts: dict[str, Path]):
    """3dstool로 암호화하지 않은 NCCH를 만든다(머리의 크기·해시는 3dstool이 다시 채운다)."""
    flags = {"header": "--header", "exh": "--exh", "logo": "--logo", "plain": "--plain",
             "exefs": "--exefs", "romfs": "--romfs"}
    args = [str(tool), "-ctf", kind, str(out)]
    for name, flag in flags.items():
        if name in parts:
            args += [flag, str(parts[name])]
    args.append("--not-encrypt")
    subprocess.run(args, check=True, capture_output=True)


def build_romfs(tool: Path, tree: Path, out: Path):
    subprocess.run([str(tool), "-ctf", "romfs", str(out), "--romfs-dir", str(tree)], check=True, capture_output=True)


def set_ncch_identity(path: Path, title_id: int, product_code: bytes | None = None):
    """NCCH 머리의 파티션·프로그램 ID(와 제품 코드)를 바꾼다(머리 서명은 맞지 않게 된다)."""
    with path.open("r+b") as stream:
        header = stream.read(0x200)
        if header[0x100:0x104] != b"NCCH":
            raise ValueError(f"NCCH가 아님: {path}")
        stream.seek(0x108)
        stream.write(struct.pack("<Q", title_id))
        stream.seek(0x118)
        stream.write(struct.pack("<Q", title_id))
        if product_code is not None:
            stream.seek(0x150)
            stream.write(product_code.ljust(0x10, b"\0")[:0x10])


def content_info_archive(source: bytes) -> bytes:
    """콘텐츠 정보 묶음(개발용 이름 BTL·FLO…)을 정발 한국판 방식으로: 설명 칸을 비운다."""
    if struct.unpack_from("<I", source, 0)[0] != 1:
        raise ValueError("콘텐츠 정보 묶음 형식이 예상과 다름")
    count = struct.unpack_from("<I", source, 4)[0]
    out = bytearray(source)
    for i in range(count):
        at = 0xC8 + 0xC8 * i
        out[at + 0x48:at + 0xC8] = bytes(0x80)
    return bytes(out)
