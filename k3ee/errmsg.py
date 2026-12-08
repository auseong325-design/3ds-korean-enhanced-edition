"""에러 문구 자료(msg:)의 한국어 빈 문구를 채운 사본: NNID 설정 등이 rom:에서 읽게 한다.

한국판 에러 문구 자료(시스템 데이터 아카이브, configs/titles.json의 "Error message archive (msg:)" kor)는 닌텐도 네트워크 ID에
관한 022-xxxx 등 78개 코드의 문구가 비어 있다(한국에는 NNID 서비스가 없었다). 이 아카이브는 본체에 원래 있는 시스템 타이틀이라
바꾸지 않고, 그것을 읽는 앱의 에러 문구 읽기가 아카이브 이름 "msg" 대신 "rom"을 쓰게 해서(각 모듈의 code.s) 그 앱의 RomFS에 둔
이 사본을 읽게 한다.

사본의 짜임은 원본과 같다: `<무리>.bin`(코드 표, 손대지 않음)과 `KR_Hangeul/<무리>_msbt_LZ.bin`(LZ11 MSBT, 레이블 = 코드 뒷자리).
문구는 modules/_shared/errmsg.json(일본어·미국 영어 원문에서 직접 번역).
"""

from __future__ import annotations

import json
import re

from .paths import ROOT

STRINGS = ROOT / "modules/_shared/errmsg.json"
TITLE = ("Error message archive (msg:)", "kor", "data")
VERSION = 12288
SOURCES = {"usa": 15360, "jpn": 16384}      # 번역 원문(같은 코드 표)
LANG = {"kor": "KR_Hangeul", "usa": "US_English", "jpn": "JP_Japanese"}


class ErrMsgError(Exception):
    pass


def _root(region: str, version: int):
    from .build import find_extracted
    from .titles import lookup

    return find_extracted(lookup(TITLE[0], region, TITLE[2]), version) / "romfs"


def _messages(region: str, version: int, group: str) -> dict[str, str]:
    from .lz import decompress
    from .msbt import read_msbt

    return read_msbt(decompress((_root(region, version) / LANG[region] / f"{group}_msbt_LZ.bin").read_bytes()))


def _tags(text: str) -> list[str]:
    return sorted(re.findall(r"</?\d+\.\d+(?::[0-9A-F]*)?>", text))


def translations() -> dict[str, dict[str, str]]:
    """{무리: {레이블: 문구}}. 정발 한국어가 빈 문구 전부를 채우는지, 정발 문구를 덮지 않는지, 제어 표시가 원문과 같은지 확인한다."""
    table = {g: v for g, v in json.loads(STRINGS.read_text(encoding="utf-8")).items() if not g.startswith("_")}
    kr_root = _root("kor", VERSION)
    groups = sorted(p.stem for p in kr_root.glob("*.bin"))
    for group in table:
        if group not in groups:
            raise ErrMsgError(f"{group}: 한국판 에러 문구 자료에 없는 무리")
    for group in groups:
        kr = _messages("kor", VERSION, group)
        sources = [_messages(region, version, group) for region, version in SOURCES.items()]
        ours = table.get(group, {})
        for label, text in ours.items():
            if label not in kr:
                raise ErrMsgError(f"{group}/{label}: 한국판에 없는 레이블")
            if kr[label].strip():
                raise ErrMsgError(f"{group}/{label}: 정발 한국어 문구가 있다(바꾸지 않는다)")
            if not text.strip():
                raise ErrMsgError(f"{group}/{label}: 빈 번역")
        for label, text in kr.items():
            original = next((src[label] for src in sources if src.get(label, "").strip()), None)
            if text.strip() or original is None:
                continue
            if label not in ours:
                raise ErrMsgError(f"{group}/{label}: 한국어가 비어 있는데 번역이 없다")
            if _tags(ours[label]) != _tags(original):
                raise ErrMsgError(f"{group}/{label}: 제어 표시가 원문({_tags(original)})과 다르다")
    return table


def romfs_files(_romfs=None) -> dict[str, bytes]:
    """RomFS 상대 경로 → 내용(module.json `generated`의 builder). 원본의 모든 무리를 담는다(rom:에 없는 무리는 빈 문구가 된다)."""
    from .lz import compress, decompress
    from .msbt import patch_msbt

    table = translations()
    root = _root("kor", VERSION)
    out: dict[str, bytes] = {}
    for table_file in sorted(root.glob("*.bin")):
        group = table_file.stem
        out[table_file.name] = table_file.read_bytes()
        rel = f"{LANG['kor']}/{group}_msbt_LZ.bin"
        raw = (root / rel).read_bytes()
        out[rel] = compress(patch_msbt(decompress(raw), table[group])) if group in table else raw
    return out


def line_width_limit() -> float:
    """정발 한국어 문구에서 가장 긴 줄의 폭(한국 공유 글꼴의 글자 폭 합). 에러 화면의 글 칸에 들어간다고 보는 기준."""
    widths = [line_width(line) for group in sorted(p.stem for p in _root("kor", VERSION).glob("*.bin"))
              for text in _messages("kor", VERSION, group).values() for line in text.split("\n")]
    return max(widths)


def line_width(line: str) -> float:
    from .mario_photo import system_font

    font = _font_cache.get("ko") or _font_cache.setdefault("ko", system_font())
    line = re.sub(r"</?\d+\.\d+(?::[0-9A-F]*)?>", "", line)
    return float(sum(font.widths[font.cmap[ord(c)]][2] for c in line if ord(c) in font.cmap))


_font_cache: dict = {}
