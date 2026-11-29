from k3ee import sarc


def test_write_read_roundtrip_and_replace_keeps_layout():
    files = {"talk/A.msbt": b"MsgStdBn" + b"a" * 30, "talk/A.msbf": b"MsgFlwBn" + b"b" * 7, "x/y.msbp": b"p" * 100}
    data = sarc.write(files, align=0x10, data_align=4)
    assert sarc.read(data) == files
    layout = sarc.layout(data)
    assert layout["multiplier"] == 0x65 and layout["little"]
    assert sarc.write(sarc.read(data), **layout) == data
    changed = sarc.replace(data, {"talk/A.msbt": b"MsgStdBn" + b"k" * 50})
    out = sarc.read(changed)
    assert out["talk/A.msbt"].endswith(b"k" * 50)
    assert out["talk/A.msbf"] == files["talk/A.msbf"] and out["x/y.msbp"] == files["x/y.msbp"]


def test_yaz0_roundtrip():
    payload = (b"SARC" + bytes(range(256)) * 20 + b"abcabcabcabc" * 50)
    assert sarc.yaz0_decompress(sarc.yaz0_compress(payload)) == payload


def test_replace_keeps_per_file_alignment():
    """크기가 바뀐 파일 뒤의 파일도 원본에서 놓였던 정렬(텍스처 0x80)을 지킨다."""
    from k3ee import sarc

    files = {"timg/a.bflim": bytes(0x1028), "blyt/x.bflyt": bytes(0x174), "timg/b.bflim": bytes(0x428)}
    aligns = {"timg/a.bflim": 0x80, "timg/b.bflim": 0x80, "blyt/x.bflyt": 4}
    original = sarc.write(files, align=4, data_align=0x80, aligns=aligns)
    assert all(sarc.file_starts(original)[n] % 0x80 == 0 for n in files if n.endswith(".bflim"))
    changed = sarc.replace(original, {"blyt/x.bflyt": bytes(0x175), "timg/a.bflim": bytes(0x4028)})
    starts = sarc.file_starts(changed)
    assert starts["timg/a.bflim"] % 0x80 == 0 and starts["timg/b.bflim"] % 0x80 == 0
    assert sarc.read(changed)["timg/a.bflim"] == bytes(0x4028)
