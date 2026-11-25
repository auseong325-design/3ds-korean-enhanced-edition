import struct

from k3ee.code2elf import PAGE, build_elf, parse_exheader


def _exheader(text_pages=2, rodata_pages=1, data_pages=1, bss=0x1800, compressed=True):
    ex = bytearray(0x400)
    ex[0:8] = b"menu\0\0\0\0"
    ex[0x0D] = 1 if compressed else 0
    struct.pack_into("<4I", ex, 0x10, 0x00100000, text_pages, text_pages * PAGE - 4, 0x4000)
    ro_addr = 0x00100000 + text_pages * PAGE
    struct.pack_into("<4I", ex, 0x20, ro_addr, rodata_pages, rodata_pages * PAGE - 8, 0)
    data_addr = ro_addr + rodata_pages * PAGE
    struct.pack_into("<4I", ex, 0x30, data_addr, data_pages, 0x300, bss)
    return bytes(ex)


def test_parse_and_address_mapping():
    cs = parse_exheader(_exheader())
    assert cs.name == "menu" and cs.compressed
    assert cs.text_addr == 0x00100000 and cs.rodata_addr == 0x00102000 and cs.data_addr == 0x00103000
    assert cs.bss_addr == 0x00104000
    assert cs.file_offset(0x00100010) == 0x10
    assert cs.file_offset(0x00102004) == 0x2004
    assert cs.file_offset(0x00103FFF) == 0x3FFF
    assert cs.file_offset(0x00104000) is None  # bss
    assert cs.address_of(0x3000) == 0x00103000
    assert cs.address_of(0x4000) is None


def test_elf_layout():
    cs = parse_exheader(_exheader())
    code = bytes([0xAA]) * (2 * PAGE) + bytes([0xBB]) * PAGE + bytes([0xCC]) * 0x300  # data 페이지가 잘린 입력
    elf = build_elf(code, cs)

    assert elf[:4] == b"\x7fELF" and elf[4] == 1 and elf[5] == 1
    e_type, e_machine = struct.unpack_from("<HH", elf, 16)
    assert (e_type, e_machine) == (2, 40)
    e_entry, e_phoff, e_shoff = struct.unpack_from("<III", elf, 24)
    e_phnum, e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHHH", elf, 44)
    assert e_entry == 0x00100000 and e_phnum == 4 and e_shnum == 6 and e_shstrndx == 5

    phdrs = [struct.unpack_from("<8I", elf, e_phoff + 32 * i) for i in range(e_phnum)]
    (_, t_off, t_addr, _, t_filesz, t_memsz, t_flags, _) = phdrs[0]
    assert (t_addr, t_filesz, t_memsz, t_flags) == (0x00100000, 2 * PAGE, 2 * PAGE, 5)
    assert elf[t_off : t_off + 4] == b"\xaa" * 4
    (_, r_off, r_addr, _, _, _, r_flags, _) = phdrs[1]
    assert r_addr == 0x00102000 and r_flags == 4 and elf[r_off] == 0xBB
    (_, d_off, d_addr, _, d_filesz, _, d_flags, _) = phdrs[2]
    assert d_addr == 0x00103000 and d_flags == 6 and d_filesz == PAGE
    assert elf[d_off] == 0xCC and elf[d_off + 0x300] == 0  # 잘린 부분은 0으로 채워짐
    (_, _, b_addr, _, b_filesz, b_memsz, _, _) = phdrs[3]
    assert (b_addr, b_filesz, b_memsz) == (0x00104000, 0, 2 * PAGE)

    assert e_shoff + e_shentsize * e_shnum == len(elf)
