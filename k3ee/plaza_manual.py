"""엇갈림 Mii 광장 후기 버전의 한국어 전자 설명서(Manual.bcma).

일본판 후기 업데이트(v14464)의 설명서를 틀로, 정발 한국판(v5120 본편)의 설명서를 문구·그림의 바탕으로 쓴다.
본문은 modules/plaza/manual/pages.json, 새로 만든 그림은 modules/plaza/manual/pictures.json.
"""

from __future__ import annotations

import json
from pathlib import Path

from .bcfnt import parse as parse_font
from .bcma import read_bcma
from .lz import decompress
from .manual import FontMetrics, build_korean_manual
from .manual_pics import build_pictures
from .paths import EXTRACTED, ROOT
from .shotedit import TextPainter
from .titles import lookup

MODULE = ROOT / "modules" / "plaza" / "manual"
PLAZA = "StreetPass Mii Plaza"
SOURCES = {
    "donor": (lookup(PLAZA, "jpn", "update"), 14464, "content1/romfs/Manual.bcma"),   # 일본판 후기 업데이트의 설명서
    "donor_base": (lookup(PLAZA, "jpn", "app"), 5121, "content1/romfs/Manual.bcma"),  # 일본판 본편(옛 화면)의 설명서
    "korean_base": (lookup(PLAZA, "kor", "app"), 5120, "content1/romfs/Manual.bcma"), # 정발 한국판 본편의 설명서
}
KOREAN_FONT = (lookup("Shared font (KOR)", "common", "data"), 1024, "romfs/cbf_ko-Hang-KR.bcfnt.lz")


def _extracted(title_id: str, version: int, rel: str) -> bytes:
    matches = list(EXTRACTED.glob(f"*/{title_id}_v{version}/{rel}"))
    if not matches:
        raise FileNotFoundError(f"풀어 둔 원본이 없다: {title_id} v{version} {rel}")
    return matches[0].read_bytes()


def korean_font():
    return parse_font(decompress(_extracted(*KOREAN_FONT)))


def build(module_dir: Path = MODULE, *, text_only: bool = False) -> tuple[bytes, dict]:
    """(Manual.bcma, 보고)."""
    data = {key: _extracted(*src) for key, src in SOURCES.items()}
    font = korean_font()
    spec = {k: v for k, v in json.loads((module_dir / "pages.json").read_text(encoding="utf-8")).items() if not k.startswith("_")}
    if text_only:
        return build_korean_manual(data["donor"], data["korean_base"], spec, FontMetrics(font), text_only=True)
    recipe = json.loads((module_dir / "pictures.json").read_text(encoding="utf-8"))

    def textures(blob: bytes) -> dict[str, bytes]:
        arcs = read_bcma(blob)
        name = next(n for n in arcs if n.endswith("_texture.arc"))
        return {path.split("/")[-1]: content for path, content in arcs[name].items()}

    pictures = build_pictures(recipe, {"jl": textures(data["donor"]), "kb": textures(data["korean_base"])}, TextPainter(font))
    manual, report = build_korean_manual(data["donor"], data["korean_base"], spec, FontMetrics(font),
                                         pictures=pictures, donor_base=data["donor_base"])
    report["pictures"] = sorted(pictures)
    return manual, report


# ── 업데이트 CIA에 설명서 넣기 ─────────────────────────────────────────────

MANUAL_INDEX = 1
MANUAL_PARTITION = 0x000400000FF3FF00     # 설명서 CFA의 파티션 ID(일본판 후기 업데이트의 콘텐츠 1과 같다)


def read_plain_cia(path: Path) -> tuple[bytes, bytes, bytearray, dict[int, bytes]]:
    """암호화하지 않은 CIA(이 프로젝트가 만든 것) → (인증서, 티켓, TMD, {콘텐츠 번호: NCCH})."""
    import struct

    from .plaza_cia import tmd_chunks

    data = Path(path).read_bytes()
    hsize, _t, _v, cert_len, tik_len, tmd_len, meta_len, content_len = struct.unpack_from("<IHHIIIIQ", data, 0)
    align = lambda n: (n + 63) & ~63  # noqa: E731
    pos = align(hsize)
    certs = data[pos:pos + cert_len]
    pos = align(pos + cert_len)
    ticket = data[pos:pos + tik_len]
    pos = align(pos + tik_len)
    tmd = bytearray(data[pos:pos + tmd_len])
    pos = align(pos + tmd_len)
    contents = {}
    for chunk in tmd_chunks(tmd):
        if chunk["type"] & 1:
            raise ValueError(f"{path}: 암호화된 콘텐츠가 있다(이 프로젝트가 만든 CIA가 아니다)")
        contents[chunk["index"]] = data[pos:pos + chunk["size"]]
        pos += chunk["size"]
    if pos + meta_len != len(data) or sum(len(c) for c in contents.values()) != content_len:
        raise ValueError(f"{path}: CIA 크기가 맞지 않는다")
    return certs, ticket, tmd, contents


def add_manual_to_update(update_cia: Path, donor_update_cia: Path, manual: bytes, out: Path, version: int,
                         work: Path) -> dict:
    """이미 만든 광장 업데이트 CIA(콘텐츠 0)에 설명서 CFA(콘텐츠 1)를 더해 새 CIA를 쓴다.

    콘텐츠 0(실행 파일)은 바이트를 그대로 둔다. 설명서 CFA는 일본판 후기 업데이트의 콘텐츠 1을 바탕으로
    RomFS의 Manual.bcma만 바꾸고 프로그램 ID를 한국판 업데이트 ID로 바꾼다(파티션 ID는 설명서 공통값 그대로).
    TMD에는 콘텐츠 1의 기록을 일본판 것과 같은 종류로 더하고(암호화 표시는 뺀다), 버전을 version으로 올린다.
    """
    import shutil
    import struct

    from .plaza_cia import (CONTENT_ENCRYPTED, TMD_CHUNKS, TMD_COUNT, TMD_TITLE_ID, TMD_VERSION, TICKET_VERSION,
                            assemble_ncch, build_romfs, ncch_parts, read_cia, set_content, tmd_chunks, write_cia)

    tool = ROOT / "tools/3dstool/3dstool.exe"
    certs, ticket, tmd, contents = read_plain_cia(update_cia)
    if sorted(contents) != [0]:
        raise ValueError(f"{update_cia}: 콘텐츠가 0번 하나가 아니다(이미 설명서가 들어 있을 수 있다)")
    update_id = struct.unpack_from(">Q", tmd, TMD_TITLE_ID)[0]

    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    _, _, donor_tmd, apps = read_cia(donor_update_cia, work / "donor", {MANUAL_INDEX})
    donor_chunk = next(c for c in tmd_chunks(donor_tmd) if c["index"] == MANUAL_INDEX)
    parts = ncch_parts(tool, apps[MANUAL_INDEX], work / "parts")
    tree = work / "romfs-tree"
    tree.mkdir()
    (tree / "Manual.bcma").write_bytes(manual)
    build_romfs(tool, tree, parts["romfs"])
    cfa = work / "manual.cfa"
    assemble_ncch(tool, "cfa", cfa, {k: v for k, v in parts.items() if k in ("header", "romfs")})
    with cfa.open("r+b") as stream:
        header = stream.read(0x200)
        if header[0x100:0x104] != b"NCCH" or struct.unpack_from("<Q", header, 0x108)[0] != MANUAL_PARTITION:
            raise ValueError("설명서 CFA 머리가 예상과 다르다")
        stream.seek(0x118)
        stream.write(struct.pack("<Q", update_id))

    count = struct.unpack_from(">H", tmd, TMD_COUNT)[0]
    record = bytearray(tmd[TMD_CHUNKS:TMD_CHUNKS + 0x30])
    struct.pack_into(">IHH", record, 0, donor_chunk["id"], MANUAL_INDEX, donor_chunk["type"] & ~CONTENT_ENCRYPTED)
    tmd = bytearray(tmd[:TMD_CHUNKS + 0x30 * count]) + record
    struct.pack_into(">H", tmd, TMD_COUNT, count + 1)
    struct.pack_into(">HH", tmd, 0x204, 0, count + 1)
    struct.pack_into(">H", tmd, TMD_VERSION, version)
    ticket = bytearray(ticket)
    struct.pack_into(">H", ticket, TICKET_VERSION, version)
    program = work / "program.cxi"
    program.write_bytes(contents[0])
    set_content(tmd, 0, program)
    set_content(tmd, MANUAL_INDEX, cfa)
    report = write_cia(out, certs, bytes(ticket), bytes(tmd), {0: program, MANUAL_INDEX: cfa})
    shutil.rmtree(work)
    return report
