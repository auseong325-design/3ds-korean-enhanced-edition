"""압축 해제된 code.bin + exheader.bin → ARM ELF.

Ghidra·IDA·objdump가 별도 로더 없이 올바른 주소(.text 0x00100000 …)와 세그먼트
권한으로 읽을 수 있게 한다. 3DS 로더가 하는 것과 같은 배치를 쓴다:
code.bin은 text → rodata → data가 각각 페이지(0x1000) 단위로 이어 붙어 있고,
bss는 data 페이지 바로 뒤에 온다.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

PAGE = 0x1000


@dataclass(frozen=True)
class CodeSet:
    name: str
    text_addr: int
    text_pages: int
    text_size: int
    rodata_addr: int
    rodata_pages: int
    rodata_size: int
    data_addr: int
    data_pages: int
    data_size: int
    bss_size: int
    stack_size: int
    compressed: bool

    @property
    def bss_addr(self) -> int:
        return self.data_addr + self.data_pages * PAGE

    def file_offset(self, address: int) -> int | None:
        """가상 주소 → code.bin 오프셋 (bss 등 파일에 없는 곳은 None)."""
        offset = 0
        for addr, pages in (
            (self.text_addr, self.text_pages),
            (self.rodata_addr, self.rodata_pages),
            (self.data_addr, self.data_pages),
        ):
            if addr <= address < addr + pages * PAGE:
                return offset + (address - addr)
            offset += pages * PAGE
        return None

    def address_of(self, file_offset: int) -> int | None:
        """code.bin 오프셋 → 가상 주소."""
        offset = 0
        for addr, pages in (
            (self.text_addr, self.text_pages),
            (self.rodata_addr, self.rodata_pages),
            (self.data_addr, self.data_pages),
        ):
            if offset <= file_offset < offset + pages * PAGE:
                return addr + (file_offset - offset)
            offset += pages * PAGE
        return None


def parse_exheader(exheader: bytes) -> CodeSet:
    if len(exheader) < 0x40:
        raise ValueError("exheader가 너무 짧다")
    name = exheader[0:8].rstrip(b"\0").decode("ascii", "replace")
    flags = exheader[0x0D]
    text_addr, text_pages, text_size, stack_size = struct.unpack_from("<4I", exheader, 0x10)
    rodata_addr, rodata_pages, rodata_size, _ = struct.unpack_from("<4I", exheader, 0x20)
    data_addr, data_pages, data_size, bss_size = struct.unpack_from("<4I", exheader, 0x30)
    return CodeSet(
        name=name,
        text_addr=text_addr,
        text_pages=text_pages,
        text_size=text_size,
        rodata_addr=rodata_addr,
        rodata_pages=rodata_pages,
        rodata_size=rodata_size,
        data_addr=data_addr,
        data_pages=data_pages,
        data_size=data_size,
        bss_size=bss_size,
        stack_size=stack_size,
        compressed=bool(flags & 1),
    )


# ELF 상수
_PT_LOAD = 1
_PF_X, _PF_W, _PF_R = 1, 2, 4
_SHT_PROGBITS, _SHT_STRTAB, _SHT_NOBITS = 1, 3, 8
_SHF_WRITE, _SHF_ALLOC, _SHF_EXEC = 1, 2, 4
_EHDR_SIZE, _PHDR_SIZE, _SHDR_SIZE = 52, 32, 40


def build_elf(code: bytes, cs: CodeSet) -> bytes:
    expected = (cs.text_pages + cs.rodata_pages + cs.data_pages) * PAGE
    if len(code) < expected:
        # 일부 타이틀은 마지막 data 페이지가 잘려 있다 — 0으로 채워 맞춘다
        code = code + b"\0" * (expected - len(code))

    segments = [
        # (이름, 주소, 파일 내 크기, 메모리 크기, PF 플래그, SH 종류, SH 플래그)
        (".text", cs.text_addr, cs.text_pages * PAGE, cs.text_pages * PAGE, _PF_R | _PF_X, _SHT_PROGBITS, _SHF_ALLOC | _SHF_EXEC),
        (".rodata", cs.rodata_addr, cs.rodata_pages * PAGE, cs.rodata_pages * PAGE, _PF_R, _SHT_PROGBITS, _SHF_ALLOC),
        (".data", cs.data_addr, cs.data_pages * PAGE, cs.data_pages * PAGE, _PF_R | _PF_W, _SHT_PROGBITS, _SHF_ALLOC | _SHF_WRITE),
        (".bss", cs.bss_addr, 0, (cs.bss_size + PAGE - 1) // PAGE * PAGE, _PF_R | _PF_W, _SHT_NOBITS, _SHF_ALLOC | _SHF_WRITE),
    ]
    segments = [s for s in segments if s[3] > 0]

    shstrtab = bytearray(b"\0")
    name_offsets = {}
    for seg in segments:
        name_offsets[seg[0]] = len(shstrtab)
        shstrtab += seg[0].encode() + b"\0"
    name_offsets[".shstrtab"] = len(shstrtab)
    shstrtab += b".shstrtab\0"

    phoff = _EHDR_SIZE
    data_start = (phoff + _PHDR_SIZE * len(segments) + PAGE - 1) // PAGE * PAGE
    shstr_off = data_start + expected
    shoff = (shstr_off + len(shstrtab) + 3) // 4 * 4
    shnum = len(segments) + 2  # NULL + 세그먼트들 + .shstrtab

    ident = b"\x7fELF" + bytes([1, 1, 1, 0]) + b"\0" * 8  # ELF32, LE, v1, SYSV
    ehdr = ident + struct.pack(
        "<HHIIIIIHHHHHH",
        2,  # ET_EXEC
        40,  # EM_ARM
        1,
        cs.text_addr,  # entry
        phoff,
        shoff,
        0x05000200,  # EF_ARM_EABI_VER5 | soft-float
        _EHDR_SIZE,
        _PHDR_SIZE,
        len(segments),
        _SHDR_SIZE,
        shnum,
        shnum - 1,
    )

    phdrs = bytearray()
    shdrs = bytearray(struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
    file_pos = data_start
    for name, addr, filesz, memsz, pflags, shtype, shflags in segments:
        phdrs += struct.pack("<8I", _PT_LOAD, file_pos, addr, addr, filesz, memsz, pflags, PAGE)
        shdrs += struct.pack("<10I", name_offsets[name], shtype, shflags, addr, file_pos, memsz, 0, 0, 4, 0)
        file_pos += filesz
    shdrs += struct.pack("<10I", name_offsets[".shstrtab"], _SHT_STRTAB, 0, 0, shstr_off, len(shstrtab), 0, 0, 1, 0)

    out = bytearray(ehdr + phdrs)
    out += b"\0" * (data_start - len(out))
    out += code[:expected]
    out += shstrtab
    out += b"\0" * (shoff - len(out))
    out += shdrs
    return bytes(out)


def convert(extracted_dir: Path, out_path: Path | None = None) -> Path:
    """extract_title.py가 만든 폴더(exheader.bin + exefs/code.bin)에서 ELF를 만든다."""
    extracted_dir = Path(extracted_dir)
    cs = parse_exheader((extracted_dir / "exheader.bin").read_bytes())
    code = (extracted_dir / "exefs" / "code.bin").read_bytes()
    out_path = Path(out_path) if out_path else extracted_dir / f"{cs.name or 'code'}.elf"
    out_path.write_bytes(build_elf(code, cs))
    return out_path
