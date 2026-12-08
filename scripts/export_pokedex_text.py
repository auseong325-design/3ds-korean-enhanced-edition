"""전국도감 Pro 원본에서 번역용 문자열 목록을 내보낸다."""

from __future__ import annotations

import argparse
import csv
import struct
import sys
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from k3ee.bcma import Layout, read_bcma
from k3ee.lzh8 import decompress


SCRIPT_DIRS = {"ja": "scripts", "en": "scripts_en", "fr": "scripts_fr",
               "ge": "scripts_ge", "it": "scripts_it", "sp": "scripts_sp"}


def strings(data: bytes, offset: int, end: int) -> Iterator[tuple[int, str]]:
    position = offset
    while position < end:
        stop = data.index(0, position, end)
        if stop > position:
            yield position, data[position:stop].decode("utf-8")
        position = stop + 1


def scripts(folder: Path) -> Iterator[tuple[Path, int, str]]:
    files = sorted(folder.glob("*.fsb"))
    if not files:
        raise ValueError(f"FSB 파일이 없습니다. {folder}")
    for path in files:
        data = path.read_bytes()
        code, exports, pool, start, end = struct.unpack_from("<5I", data)
        if not 32 <= code <= exports <= pool == start <= end == len(data):
            raise ValueError(f"FSB 문자열 위치가 올바르지 않습니다. {path}")
        for offset, source in strings(data, start, end):
            yield path, offset, source


def manual(path: Path) -> Iterator[tuple[str, int, str]]:
    arcs = read_bcma(path.read_bytes())
    for key in ("KOR_en_index.arc", "KOR_en_large.arc"):
        for name, data in sorted(arcs[key].items()):
            if not name.endswith(".bclyt"):
                continue
            for index, pane in enumerate(Layout(data).panes):
                if pane.kind == "txt1" and pane.text.strip():
                    yield f"{key}/{name}", index, pane.text


def species_names(folder: Path) -> Iterator[tuple[int, str]]:
    records = decompress((folder / "data.flz").read_bytes())
    pool = decompress((folder / "stringpool.binz").read_bytes())
    # v1040의 기본 종 레코드는 각 0xF8바이트이며 전국도감 번호 순서다.
    for index in range(649):
        offset, record_index = struct.unpack_from("<II", records, 0xE760 + 0xF8 * index)
        if record_index != index or not 0 < offset < len(pool) or pool[offset - 1] != 0:
            raise ValueError(f"전국도감 v1040 레코드와 일치하지 않습니다. {folder} No. {index + 1}")
        name = pool[offset:pool.index(0, offset)].decode("utf-8")
        yield index + 1, name


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("romfs", type=Path, help="추출한 전국도감 Pro의 RomFS 위치")
    parser.add_argument("output", type=Path, help="내보낼 CSV 경로")
    parser.add_argument("--language", choices=SCRIPT_DIRS, default="en")
    parser.add_argument("--manual", type=Path, help="한국 지역의 영문 설명서도 내보낼 원본 Manual.bcma")
    parser.add_argument("--species", type=Path, help="전국도감 번호별 영어·일본어 종 이름을 내보낼 CSV 경로")
    args = parser.parse_args()

    script_rows = list(scripts(args.romfs / SCRIPT_DIRS[args.language]))
    reference = "en" if args.language == "ja" else "ja"
    reference_strings = {(path.name, source) for path, _, source in scripts(args.romfs / SCRIPT_DIRS[reference])}
    pool = args.romfs / "data" / args.language / "stringpool.binz"
    data = decompress(pool.read_bytes())
    data_rows = list(strings(data, 0, len(data)))
    manual_rows = list(manual(args.manual)) if args.manual else []

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(("file", "offset", "kind", "source", "korean"))
        for path, offset, source in script_rows:
            kind = "common-script" if (path.name, source) in reference_strings else "localized-script"
            writer.writerow((path.relative_to(args.romfs).as_posix(), offset, kind, source, ""))
        for offset, source in data_rows:
            writer.writerow((pool.relative_to(args.romfs).as_posix(), offset, "decompressed-stringpool", source, ""))
        for path, index, source in manual_rows:
            writer.writerow((path, index, "manual-pane", source, ""))
    print(f"FSB 문자열 {len(script_rows)}개, 도감 문자열 {len(data_rows)}개, 설명서 문단·행 {len(manual_rows)}개")
    if args.species:
        english = list(species_names(args.romfs / "data/en"))
        japanese = dict(species_names(args.romfs / "data/ja"))
        args.species.parent.mkdir(parents=True, exist_ok=True)
        with args.species.open("w", encoding="utf-8-sig", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(("number", "english", "japanese", "korean"))
            writer.writerows((number, name, japanese[number], "") for number, name in english)
        print(f"전국도감 기본 종 {len(english)}개")


if __name__ == "__main__":
    main()
