import pytest

from k3ee.build import BuildError, find_extracted
from k3ee.title_name import SMDH_SIZE, TITLE_FIELDS, PUBLISHER, korean_fields, with_korean_name
from k3ee.titles import lookup


def test_name_fills_both_korean_fields_without_changing_icon_or_other_languages():
    title = lookup("Miiverse (olv)", "jpn", "applet")
    try:
        icon = find_extracted(title, 4096) / "exefs/icon.bin"
    except BuildError:
        pytest.skip("일본판 미버스 원본을 풀어 두지 않음")
    if not icon.is_file():
        pytest.skip("일본판 미버스 SMDH 원본이 없음")
    raw = icon.read_bytes()
    assert korean_fields(raw)[:2] == ("", "")
    named = with_korean_name(raw, "미버스")
    assert korean_fields(named) == ("미버스", "미버스", "Nintendo")
    assert raw[:TITLE_FIELDS[0].start] == named[:TITLE_FIELDS[0].start]
    assert raw[PUBLISHER.stop:] == named[PUBLISHER.stop:]


def test_name_preserves_existing_publisher_and_rejects_invalid_metadata():
    data = bytearray(SMDH_SIZE)
    data[:4] = b"SMDH"
    publisher = "한국닌텐도".encode("utf-16-le")
    data[PUBLISHER.start:PUBLISHER.start + len(publisher)] = publisher
    assert korean_fields(with_korean_name(bytes(data), "미버스에 게시")) == ("미버스에 게시", "미버스에 게시", "한국닌텐도")
    for name in (" ", "미\0버스", "미" * 64):
        with pytest.raises(ValueError):
            with_korean_name(bytes(data), name)
    with pytest.raises(ValueError):
        with_korean_name(b"SMDH", "미버스")


def test_name_uses_the_original_publisher_and_separate_long_title():
    data = bytearray(SMDH_SIZE)
    data[:4] = b"SMDH"
    publisher = "Original Publisher".encode("utf-16-le")
    english_publisher = PUBLISHER.start - 6 * 0x200
    data[english_publisher:english_publisher + len(publisher)] = publisher
    named = with_korean_name(bytes(data), "제목", long_name="긴 제목\nVer.1")
    assert korean_fields(named) == ("제목", "긴 제목\nVer.1", "Original Publisher")
