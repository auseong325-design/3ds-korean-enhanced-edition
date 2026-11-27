"""광장 문구 번역 작업 묶음을 내보내고, 번역 결과를 검사해 configs/plaza_ko에 넣는다.

번역 단위는 한 파일 안에서 (영어, 일본어) 문구가 같은 행들의 묶음이다. 일본판과 미국판은
행 키와 순서가 같으므로 일본어 원문을 기준으로 옮기고 영어는 뜻을 가릴 때 참고한다.
작업 자료는 workspace/build/plaza-l10n 아래에만 두고, 저장소에는 행 키와 한국어만 남긴다.
"""
from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from k3ee.paths import BUILD, CONFIGS
from k3ee.plaza import CONTROL, check_controls, messages, row_ids, translatable
from scripts.build_plaza import inputs, new_rows

WORK = BUILD / "plaza-l10n"
LANG = {"usa": "US_English", "jpn": "JP_Japanese", "kor": "KR_Hangeul"}
# 묶음 이름 → (파일명, 나눌 조각 수). 고유명사 용어집을 먼저 번역할 파일은 TERM_FILES에 둔다.
BATCHES = {
    "mgFsh": (["mgFsh"], 3),
    "mgZmb": (["mgZmb"], 2),
    "mgChf": (["mgChf"], 1),
    "mgExp": (["mgExp"], 1),
    "mgCar-mgNja": (["mgCar", "mgNja"], 1),
    "mgTrd-etc": (["mgTrd", "mgLegend", "mgLegend_battle", "mgFlo", "mgPiece", "mgPzd", "mgSht"], 1),
}
TERM_FILES = ("mgFsh", "mgZmb")


def message_dir(roots, region):
    return roots[region, "update"] / "romfs/message" / LANG[region] / "message"


def width(text: str) -> int:
    """제어 표시를 뺀 가장 긴 줄의 너비. 전각 2, 반각 1."""
    lines = CONTROL.sub(lambda m: "MM" if len(m.group()) == 1 else "", text).split("\r\n")
    return max(sum(2 if unicodedata.east_asian_width(c) in "WFA" else 1 for c in line) for line in lines)


def units(roots):
    """파일별 번역 단위. 정발 파일에 이미 있는 행은 빼고, 해외판에서 새로 붙는 행만 다룬다."""
    us, jp, ko = (message_dir(roots, r) for r in ("usa", "jpn", "kor"))
    result = {}
    for file in sorted(us.rglob("*.bmsm")):
        rel = file.relative_to(us)
        english = messages(file.read_bytes())
        japanese = messages((jp / rel).read_bytes())
        ids = row_ids(english)
        if [m.key for m in english] != [m.key for m in japanese]:
            raise ValueError(f"일본판과 행 키가 다름: {rel}")
        wanted = set(ids)
        if (ko / rel).exists():
            wanted = new_rows(messages((ko / rel).read_bytes()), english)
        grouped = {}
        for en, ja, row_id in zip(english, japanese, ids):
            if row_id not in wanted or not (translatable(en.text) or translatable(ja.text)):
                continue
            grouped.setdefault((en.text, ja.text), []).append(row_id)
        result[file.stem] = [
            {"id": f"{file.stem}:{n}", "keys": keys, "ja": ja, "en": en,
             "max_width": max(width(ja), width(en)),
             "max_lines": max(ja.count("\r\n"), en.count("\r\n")) + 1}
            for n, ((en, ja), keys) in enumerate(grouped.items())
        ]
    return result


def is_term(unit) -> bool:
    """이름·항목처럼 보이는 짧은 한 줄 문구."""
    ja = unit["ja"]
    return "\r\n" not in ja + unit["en"] and len(ja) <= 16 and not any(c in ja for c in "。！？!?…") \
        and not CONTROL.search(ja)


def export(args):
    roots = inputs()
    by_file = units(roots)
    work = WORK / "work"
    work.mkdir(parents=True, exist_ok=True)
    assigned = set()
    for name, (stems, parts) in BATCHES.items():
        body = []
        for stem in stems:
            rows = by_file[stem]
            if stem in TERM_FILES:
                terms = [u for u in rows if is_term(u)]
                (work / f"terms-{stem}.json").write_text(json.dumps(terms, ensure_ascii=False, indent=1), "utf8")
                rows = [u for u in rows if not is_term(u)]
            body += rows
            assigned.add(stem)
        size = -(-len(body) // parts)
        for part in range(parts):
            suffix = f"-{part + 1}" if parts > 1 else ""
            chunk = body[part * size:(part + 1) * size]
            (work / f"{name}{suffix}.json").write_text(json.dumps(chunk, ensure_ascii=False, indent=1), "utf8")
    rest = [u for stem, rows in by_file.items() if stem not in assigned for u in rows]
    (work / "park-system.json").write_text(json.dumps(rest, ensure_ascii=False, indent=1), "utf8")

    # 정발 한국어가 있는 행을 일본어·영어와 나란히 적어 용어와 말투의 기준으로 쓴다.
    us, jp, ko = (message_dir(roots, r) for r in ("usa", "jpn", "kor"))
    lines = []
    for file in sorted(ko.rglob("*.bmsm")):
        rel = file.relative_to(ko)
        if not (jp / rel).exists():
            continue
        sources = defaultdict(list)
        for en, ja in zip(messages((us / rel).read_bytes()), messages((jp / rel).read_bytes())):
            sources[en.key].append((ja.text, en.text))
        for m in messages(file.read_bytes()):
            if sources[m.key] and translatable(m.text):
                ja, en = sources[m.key].pop(0)
                lines.append("\t".join(json.dumps(x, ensure_ascii=False)[1:-1] for x in (rel.stem, m.key, ja, en, m.text)))
    reference = WORK / "reference"
    reference.mkdir(exist_ok=True)
    (reference / "official.tsv").write_text("file\tkey\tja\ten\tko(정발)\n" + "\n".join(lines) + "\n", "utf8")
    for path in sorted(work.glob("*.json")):
        rows = json.loads(path.read_text("utf8"))
        # 번역자가 읽는 한 줄짜리 형식. w는 한 줄 너비 한도(전각 2·반각 1), l은 줄 수 한도다.
        path.with_suffix(".jsonl").write_text("".join(
            json.dumps({"id": u["id"], "ja": u["ja"], "en": u["en"], "w": u["max_width"], "l": u["max_lines"]},
                       ensure_ascii=False) + "\n" for u in rows), "utf8")
        print(f"{path.name:24} {len(rows):5}단위 {sum(len(u['ja']) for u in rows):7}자")


def glossary(args):
    """번역이 끝난 용어 묶음을 본문 번역자가 참조할 표로 만든다."""
    for stem in TERM_FILES:
        terms = json.loads((WORK / "work" / f"terms-{stem}.json").read_text("utf8"))
        done = {}
        for path in sorted((WORK / "out").glob(f"terms-{stem}*.json")):
            done.update(json.loads(path.read_text("utf8")))
        if not done:
            continue
        lines = ["\t".join(json.dumps(x, ensure_ascii=False)[1:-1] for x in (u["ja"], u["en"], done[u["id"]]))
                 for u in terms if u["id"] in done]
        (WORK / "reference" / f"glossary-{stem}.tsv").write_text("ja\ten\tko\n" + "\n".join(lines) + "\n", "utf8")
        print(stem, len(lines), "/", len(terms))


def collect(args):
    """out/*.json(단위 id → 한국어)을 검사해 configs/plaza_ko/<파일명>.json(행 키 → 한국어)으로 쓴다."""
    all_units = {u["id"]: u for rows in units(inputs()).values() for u in rows}
    done = {}
    for path in sorted((WORK / "out").glob("*.json")):
        for unit_id, text in json.loads(path.read_text("utf8")).items():
            if unit_id not in all_units:
                print("모르는 단위:", path.name, unit_id)
            elif isinstance(text, str) and text:
                # 가운뎃점은 한글 자판의 U+00B7로 통일한다(일본어 중점 U+30FB 대신).
                done[unit_id] = text.replace("\r\n", "\n").replace("\n", "\r\n").replace("・", "·")
    problems = {"missing": [], "controls": [], "untranslated": [], "too_wide": [], "too_many_lines": []}
    tables = defaultdict(dict)
    for unit_id, unit in all_units.items():
        text = done.get(unit_id)
        if text is None:
            problems["missing"].append(unit_id)
            continue
        source = unit["en"]
        try:
            check_controls(source, text)
        except ValueError:
            problems["controls"].append({"id": unit_id, "en": source, "ko": text})
            continue
        if any("぀" <= c <= "ヿ" for c in text):
            problems["untranslated"].append({"id": unit_id, "ko": text})
        if width(text) > unit["max_width"] + 2:
            problems["too_wide"].append({"id": unit_id, "limit": unit["max_width"], "width": width(text),
                                         "ja": unit["ja"], "ko": text})
        if text.count("\r\n") + 1 > unit["max_lines"]:
            problems["too_many_lines"].append({"id": unit_id, "limit": unit["max_lines"], "ja": unit["ja"], "ko": text})
        for key in unit["keys"]:
            tables[unit_id.split(":")[0]][key] = text
    out = CONFIGS / "plaza_ko"
    out.mkdir(exist_ok=True)
    for stem, table in sorted(tables.items()):
        (out / f"{stem}.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", "utf8")
    (WORK / "problems.json").write_text(json.dumps(problems, ensure_ascii=False, indent=1), "utf8")
    print(f"단위 {len(all_units)}개 중 {len(done)}개 번역,", {k: len(v) for k, v in problems.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("export", "glossary", "collect"))
    args = parser.parse_args()
    {"export": export, "glossary": glossary, "collect": collect}[args.command](args)
