"""BadgeCade SpotPass 대사 번역표(modules/badge-arcade/strings/badgecade-spotpass.json)의 글 검사.

2026-12-07 한글화 누락 점검(docs/TESTING.md T67)에서 이 표가 기계 번역(｢당신｣·직역 어순)으로 나간 것을 찾아 다시 번역했다.
원문(남의 서버 문구)은 저장소에 두지 않으므로, 원문과의 태그 대조는 소유자 자료(workspace/private)가 있을 때만 한다."""
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from k3ee import msbt
from k3ee.paths import EXTRACTED, PRIVATE

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "modules/badge-arcade/strings/badgecade-spotpass.json"
SAMPLE = PRIVATE / "badge-boss-message-audit-20261201/sample.msbt"
KO_FONT = EXTRACTED / "common" / "0004009B00014202_v1024" / "romfs" / "cbf_ko-Hang-KR.bcfnt.lz"
TAG = re.compile(r"<[^>]*>")
TRAIL = re.compile(r"(?:<[^>]*>)+$")
# 원문 줄은 공유 글꼴 폭 합으로 505까지(하나만 570), 실기에서 본 사람 번역 대사는 474까지 한 줄에 든다.
LINE_WIDTH = 470
# 기계 번역에서 나온 말(배지 센터 한국어 대사에서는 쓰지 않는 말)
MACHINE_WORDS = ("당신", "귀하", "포켓몬스터", "감사합니다 배지", "환영합니다", "습니다")


def rows():
    return json.loads(SPEC.read_text(encoding="utf-8"))["rows"]


def lines_of(text):
    return [part.strip() for part in TAG.sub("", text).split("\n")]


def test_badgecade_lines_are_short_and_in_house_style():
    for row in rows():
        parts = lines_of(row["ko"])
        assert len(parts) <= 2, row["label"]
        assert all(parts), row["label"]
        for word in MACHINE_WORDS:
            assert word not in TAG.sub("", row["ko"]), (row["label"], word)
        # 이름·날짜 같은 값 태그는 글자로 보고 겹친 빈칸을 찾는다
        assert "  " not in TAG.sub("", re.sub(r"<[34]\.[^>]*>", "X", row["ko"])), row["label"]


def test_badgecade_same_source_same_korean():
    seen = {}
    for row in rows():
        key = (row["size"], row["fingerprint"])
        assert seen.setdefault(key, row["ko"]) == row["ko"], row["label"]


def test_badgecade_lines_fit_the_dialogue_box():
    if not KO_FONT.exists():
        pytest.skip("한국 공유 글꼴을 풀어 두지 않음")
    from k3ee.mario_photo import system_font

    font = system_font()
    for row in rows():
        for part in lines_of(row["ko"]):
            missing = [ch for ch in part if ord(ch) not in font.cmap]
            assert not missing, (row["label"], missing)
            width = sum(font.widths[font.cmap[ord(ch)]][2] for ch in part)
            assert width <= LINE_WIDTH, (row["label"], width, part)


def test_badgecade_tags_match_the_source():
    if not SAMPLE.exists():
        pytest.skip("소유자 SpotPass 시험 자료가 없음")
    data = SAMPLE.read_bytes()
    sections = {kind: (start, size) for kind, start, size in msbt._sections(data)}
    start, size = sections[b"TXT2"]
    body = data[start:start + size]
    count = int.from_bytes(body[:4], "little")
    offsets = [int.from_bytes(body[4 + 4 * i:8 + 4 * i], "little") for i in range(count)] + [size]
    by_key = {}
    for i in range(count):
        raw = body[offsets[i]:offsets[i + 1]]
        h = 0x811C9DC5
        for b in raw:
            h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
        by_key[(len(raw), h)] = msbt.decode_text(raw)
    for row in rows():
        source = by_key[(row["size"], int(row["fingerprint"], 16))]
        assert Counter(TAG.findall(row["ko"])) == Counter(TAG.findall(source)), row["label"]
        trail = TRAIL.search(source)
        if trail:
            assert row["ko"].endswith(trail.group(0)), row["label"]
        assert len(lines_of(row["ko"])) <= max(2, len(lines_of(source))), row["label"]
