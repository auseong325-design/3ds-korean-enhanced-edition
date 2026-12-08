"""e숍 애플릿(mint) 한국판: 정발 한국어 MSBT에서 비어 있는 문구를 코드에 넣는 표.

mint에서는 Luma의 LayeredFS가 걸리지 않는다(아카이브 마운트 함수의 꼴이 Luma가 찾는 것과 달라 진입점을 못 찾는다).
그래서 RomFS의 message/KR_Hangeul/mint.msbt.lz를 바꾸지 않고, 문구 찾기 함수가 빈 문구를 돌려줄 때 이 표의 문구를
대신 돌려주게 한다(modules/mint/patch/code.s). 이 모듈은 표를 armips 소스로 만든다(module.json code_includes의 builder).

표: `MintTextTable: .word 레이블, 문구 …, 0, 0`. 레이블은 ASCII(끝 널), 문구는 MSBT TXT2 항목과 같은 UTF-16LE(끝 널).
"""

from __future__ import annotations

import json
import re

from .paths import EXTRACTED, ROOT

STRINGS = ROOT / "modules/mint/strings/mint.json"
KR_MSBT = "kor/000400300000E302_v22530/romfs/message/KR_Hangeul/mint.msbt.lz"
SOURCE_LANGS = ("JP_Japanese", "US_English")


class MintTextError(Exception):
    pass


def _tags(text: str) -> list[str]:
    return sorted(re.findall(r"</?\d+\.\d+(?::[0-9A-F]*)?>", text))


def _messages(lang: str) -> dict[str, str]:
    from .lz import decompress
    from .msbt import read_msbt

    return read_msbt(decompress((EXTRACTED / KR_MSBT.replace("KR_Hangeul", lang)).read_bytes()))


def texts() -> dict[str, str]:
    """번역 표(레이블 → 문구). 정발 한국어가 비어 있고 원문이 있는 레이블만, 제어 표시는 원문과 같아야 한다."""
    table = {k: v for k, v in json.loads(STRINGS.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    kr = _messages("KR_Hangeul")
    sources = {lang: _messages(lang) for lang in SOURCE_LANGS}
    for label, text in table.items():
        if not label.isascii() or not label.replace("_", "").isalnum():
            raise MintTextError(f"{label}: 레이블은 ASCII 영숫자와 밑줄만 쓴다")
        if label not in kr:
            raise MintTextError(f"{label}: 정발 한국어 MSBT에 없는 레이블")
        if kr[label].strip():
            raise MintTextError(f"{label}: 정발 한국어에 이미 문구가 있다(바꾸지 않는다)")
        original = next((src[label] for src in sources.values() if src.get(label, "").strip()), None)
        if original is None:
            raise MintTextError(f"{label}: 일본어·영어 원문이 모두 비어 있다")
        if _tags(text) != _tags(original):
            raise MintTextError(f"{label}: 제어 표시가 원문({_tags(original)})과 다르다")
        if not text.strip():
            raise MintTextError(f"{label}: 빈 번역")
    return table


def _bytes_line(data: bytes) -> str:
    return "    .byte " + ", ".join(str(b) for b in data)


def table_assembly() -> bytes:
    """armips 소스: 표(MintTextTable)와 레이블. 문구(MintText<n>)는 text_assembly가 따로 둔다(다른 구획의 여백에 놓는다)."""
    table = texts()
    lines = [".align 4", "MintTextTable:"]
    lines += [f"    .word MintLabel{i}, MintText{i}" for i in range(len(table))]
    lines.append("    .word 0, 0")
    for i, label in enumerate(table):
        lines += [f"MintLabel{i}:", f'    .ascii "{label}"', "    .byte 0"]
    return ("\n".join(lines) + "\n").encode("ascii")


def text_assembly() -> bytes:
    """armips 소스: 문구(MSBT TXT2 항목과 같은 UTF-16LE, 끝 널). 2바이트 정렬."""
    from .msbt import encode_text

    lines = [".align 2"]
    for i, text in enumerate(texts().values()):
        lines += [f"MintText{i}:", _bytes_line(encode_text(text))]
    return ("\n".join(lines) + "\n").encode("ascii")
