"""배지 뽑기 센터 자료 한국어화: Yaz0 앞부분만 다시 압축하기, 이름 칸 바꾸기, 이름 번역 규칙."""
import random
import struct

import pytest

from k3ee import badge_data, sarc


def blob(size: int, seed: int) -> bytes:
    """압축이 어느 정도 되는 자료(되풀이와 난수가 섞임)."""
    rng = random.Random(seed)
    words = [bytes(rng.randrange(256) for _ in range(rng.randrange(3, 40))) for _ in range(60)]
    out = bytearray()
    while len(out) < size:
        out += rng.choice(words) if rng.random() < 0.7 else bytes(rng.randrange(256) for _ in range(5))
    return bytes(out[:size])


@pytest.mark.parametrize("size", [0x1800, 0x3000, 0xC4E0])
def test_patch_head_changes_only_the_head(size):
    for seed in range(4):
        original = bytearray(blob(size, seed))
        original[0x100:0x900] = bytes(0x800)                     # 이름 칸처럼 비어 있는 구역
        packed = sarc.yaz0_compress(bytes(original), alignment=0x80)

        def edit(head: bytearray):
            head[0x100:0x140] = b"K" * 0x40
            head[0x200:0x204] = b"\x01\x02\x03\x04"

        patched = sarc.yaz0_patch_head(packed, 0x900, edit)
        want = bytearray(original)
        edit(want)
        assert patched[:16] == packed[:16]                       # 길이·정렬 머리는 그대로
        assert sarc.yaz0_decompress(patched) == bytes(want)


def test_patch_head_rejects_edits_outside_the_range():
    packed = sarc.yaz0_compress(blob(0x4000, 1))
    with pytest.raises(ValueError):
        sarc.yaz0_patch_head(packed, 0x100, lambda head: head.__setitem__(0x180, head[0x180] ^ 1))


def test_pad_keeps_data_and_makes_groups_of_eight():
    data = blob(0x900, 7)
    tokens = sarc._yaz0_tokens(data)[:-3]                        # 일부러 8의 배수가 아니게
    covered = sum(t[1] for t in tokens)
    padded = sarc._yaz0_pad(tokens)
    assert len(padded) % 8 == 0 and sum(t[1] for t in padded) == covered
    stream = b"Yaz0" + struct.pack(">II", covered, 0) + bytes(4) + sarc._yaz0_pack(data, padded)
    assert sarc.yaz0_decompress(stream) == data[:covered]


def prize_file(name: str) -> bytes:
    body = bytearray(blob(0xC4E0, 3))
    body[:4] = b"PRBS"
    for i in range(16):
        raw = name.encode("utf-16-le")
        body[0xE0 + i * 0x100:0xE0 + (i + 1) * 0x100] = raw + bytes(0x100 - len(raw))
    return bytes(body)


def test_rename_fills_all_sixteen_slots():
    original = prize_file("The Legend of Zelda: Wind Waker HD\r\nbadge")
    packed = sarc.yaz0_compress(original, alignment=0x80)
    out = sarc.yaz0_decompress(badge_data._rename(packed, badge_data.PRIZE_NAMES_AT, badge_data.prize_name))
    assert len(out) == len(original)
    assert {badge_data._slot(out, 0xE0, i) for i in range(16)} == {"젤다의 전설 바람의 지휘봉 HD\r\n배지"}
    assert out[:0xE0] == original[:0xE0] and out[0x10E0:] == original[0x10E0:]


def test_start_label_keeps_jpeg_shape():
    import io

    from PIL import Image, ImageDraw

    shot = Image.new("RGB", (320, 240), (90, 160, 230))
    d = ImageDraw.Draw(shot)
    d.rectangle((0, 212, 319, 239), fill=(250, 204, 20))
    d.text((140, 222), "START", fill=(120, 100, 10))
    buf = io.BytesIO()
    shot.save(buf, "JPEG", quality=90, subsampling=2, exif=Image.Exif().tobytes())
    plain = buf.getvalue()
    # 본체 사진처럼: JFIF 없이, SOF가 표들보다 앞에 오게 고친 것을 원본으로 삼는다
    segments, rest = badge_data._segments(plain)
    order = sorted((s for s in segments if s[0] != 0xE0), key=lambda s: {0xE1: 0, 0xC0: 1, 0xDB: 2, 0xC4: 3}.get(s[0], 9))
    original = b"\xff\xd8" + b"".join(bytes((0xFF, m)) + (len(b) + 2).to_bytes(2, "big") + b for m, b in order) + rest
    assert Image.open(io.BytesIO(original)).size == (320, 240)
    out = badge_data.start_label(original)
    marks = badge_data.jpeg_markers(out)
    assert marks == list(dict.fromkeys(badge_data.jpeg_markers(original))) and 0xE0 not in marks
    new, old = Image.open(io.BytesIO(out)).convert("RGB"), Image.open(io.BytesIO(original)).convert("RGB")
    assert new.size == (320, 240)
    assert max(abs(a - b) for a, b in zip(new.getpixel((40, 100)), old.getpixel((40, 100)))) <= 4      # 다른 곳은 그대로
    box = badge_data.START_BOX
    changed = sum(new.getpixel((x, y)) != old.getpixel((x, y)) for x in range(box[0], box[2]) for y in range(box[1], box[3]))
    assert changed > 50


def test_names():
    assert badge_data.prize_name("Super Mario Bros. badge") == "슈퍼 마리오브라더스 배지"
    assert badge_data.prize_name("Nintendo Badge Arcade badge") == "배지 뽑기 센터 배지"
    assert badge_data.category_name("Tomodachi Life") == "친구모아 아파트"
    with pytest.raises(KeyError):
        badge_data.prize_name("Unknown badge")
    assert all(len(v.encode("utf-16-le")) <= 0xFE for v in badge_data.SERIES.values())
