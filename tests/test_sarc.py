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
