import struct

import pytest

from k3ee.plaza import localize, messages


def test_bmsm_translation_preserves_adjacent_rows_and_controls():
    def row(key, text):
        return key + b"\0\0style\0\xff\xfe" + text.encode("utf-16-le") + b"\0\0\0\x31\0\x31\0nil\0"

    data = struct.pack("<II", 3, 6) + row(b"a", "[0] Back") + row(b"b", "Untouched") + row(b"a", "Back")
    assert localize(data, {}) == (data, 0)
    # 같은 키가 되풀이되면 두 번째 행은 `키#2`로 따로 번역한다.
    result, count = localize(data, {"a": "돌아가기 [0]", "a#2": "뒤로"})
    assert count == 2
    assert [m.text for m in messages(result)] == ["돌아가기 [0]", "Untouched", "뒤로"]
    assert row(b"b", "Untouched") in result
    with pytest.raises(ValueError):
        localize(data, {"a": "돌아가기"})


def test_translatable_ignores_controls_and_symbols():
    from k3ee.plaza import translatable

    assert translatable("[0] Back")
    assert not translatable("##")
    assert not translatable("[AIM]")
    assert not translatable("12/34")


def test_merge_preserves_original_records_and_extra_occurrences():
    from k3ee.plaza import merge_table, table_records

    def table(rows):
        return struct.pack("<II", len(rows), 2) + b"".join(
            key + b"\0" + value + b"\0" for key, value in rows
        )

    kor = table([(b"a", b"kor"), (b"b", b"local")])
    donor = table([(b"a", b"usa"), (b"a", b"second"), (b"c", b"new")])
    merged, count = merge_table(kor, donor, 2)
    assert count == 2
    assert merged[4:].startswith(kor[4:])
    assert [key for key, _ in table_records(merged, 2)] == ["a", "b", "a", "c"]
