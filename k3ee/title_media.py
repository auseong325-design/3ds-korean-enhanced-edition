"""SD replacements for native ExeFS banner and SMDH reads on a Korean system."""
from __future__ import annotations

import json
from pathlib import Path

from .ar_photo import animal_banner, pikmin_banner
from .build import find_extracted
from .itsunoma_tv import korean_banner
from .paths import CONFIGS, ROOT
from .pokedex_logo import home_banner as pokedex_banner
from .regional_reference import home_banner
from .swapdoodle_banner import read_cbmd
from .title_name import encode_field, publisher_name, with_korean_name
from .titles import lookup


PAIRED_BANNERS = {
    "zone-jpn": "nintendo-zone-usa", "zone-usa": "nintendo-zone-usa",
    "flipnote-usa": "flipnote-jpn", "flipnote-jpn": "flipnote-jpn",
    "badge-usa": "badge-arcade-jpn", "badge-jpn": "badge-arcade-jpn",
    "swapdoodle-jpn": "swapdoodle-usa", "swapdoodle-usa": "swapdoodle-usa",
    "mario-photo-usa": "mario-photo-jpn", "mario-photo-jpn": "mario-photo-jpn",
    "video-jpn": "nintendo-video-usa", "video-usa": "nintendo-video-usa",
}
HOME = ("HOME Menu", "kor", "applet")
# HOME 메뉴의 Luma 폴더(romfs) 아래 자리. 이 경로 문자열이 타이틀마다 HOME 메뉴·본체 설정 코드의 빈 구간에 들어가므로 짧게 둔다:
# 파일 이름은 타이틀 ID의 종류 바이트와 아래 8자리(모두 10자리)다. 본편(00)과 업데이트(0E)는 아래 8자리가 같아 종류까지 적는다.
FILES_ROOT = "k3/t"


def _from_banner(make):
    return lambda root: make((root / "exefs/banner.bin").read_bytes())


def _pokedex(root: Path) -> bytes:
    """배너 로고를 시작 화면 로고에서 만들므로 romfs의 시작 화면 아틀라스도 넘긴다."""
    return pokedex_banner((root / "exefs/banner.bin").read_bytes(), (root / "romfs/gui/jp/gui_title.z5").read_bytes())


# 원본 타이틀(풀어 둔 폴더)에서 한국 칸 배너를 만드는 것.
STOCK_BANNERS = {"itsunoma": _from_banner(korean_banner), "animal-photo": _from_banner(animal_banner),
                 "pikmin-photo": _from_banner(pikmin_banner), "pokedex": _pokedex}


def entries() -> list[tuple[str, dict]]:
    config = json.loads((CONFIGS / "title_names.json").read_text(encoding="utf-8"))
    result = []
    for key, row in config.items():
        if key.endswith("-dlc") or key == "anime":
            continue
        result.append((key, {**row, "id": lookup(*row["ref"])}))
    short = [row["id"][6:] for _, row in result]
    if len(set(short)) != len(short) or any(not row["id"].startswith("000400") for _, row in result):
        raise ValueError("타이틀 ID의 종류·아래 8자리로 SD 파일 이름을 가를 수 없습니다")
    return result


def badge_target_assembly() -> bytes:
    base = lookup("Nintendo Badge Arcade", "usa", "eshop-app")
    update = lookup("Nintendo Badge Arcade", "usa", "eshop-update")
    if base[8:] != update[8:]:
        raise ValueError("배지 뽑기 센터 본편과 업데이트 ID가 맞지 않습니다")
    return (f"BADGE_USA_LOW equ 0x{base[8:]}\n"
            f"BADGE_USA_BASE equ 0x{base[:8]}\n"
            f"BADGE_USA_UPDATE equ 0x{update[:8]}\n").encode("ascii")


def _file(tid: str, kind: str) -> str:
    return f"{FILES_ROOT}/{tid[6:]}.{kind}"


def _has_banner(key: str) -> bool:
    return key in PAIRED_BANNERS or key in STOCK_BANNERS


def _ids(key: str, row: dict) -> tuple[str, ...]:
    tid = row["id"]
    if key == "microsd":
        # The New 3DS title ID and the logical program ID both occur in system requests.
        return (tid, f"{int(tid, 16) & ~(1 << 29):016X}")
    return (tid,)


def _exefs(row: dict) -> Path:
    return find_extracted(row["id"], row["version"]) / "exefs"


def romfs_files(_unused: Path) -> dict[str, bytes]:
    files = {}
    paired = {}
    for key, row in entries():
        tid = row["id"]
        if "version" in row:
            stock = (_exefs(row) / "icon.bin").read_bytes()
            files[_file(tid, "ic")] = with_korean_name(stock, row["ko"], long_name=row.get("ko_long"))
        if not _has_banner(key):
            continue
        if key in STOCK_BANNERS:
            banner = STOCK_BANNERS[key](_exefs(row).parent)
        else:
            module = PAIRED_BANNERS[key]
            if module not in paired:
                paired[module] = home_banner(module)
            banner = paired[module]
        read_cbmd(banner)
        files[_file(tid, "bn")] = banner
    return files


def _words(tid: str) -> str:
    return f"0x{tid[8:]}, 0x{tid[:8]}"


def _paths(kind: str, rows: list[tuple[str, str]]) -> bytes:
    home = lookup(*HOME)
    prefix = f"/luma/titles/{home}/romfs/"
    paths = [(tid, _file(asset, kind)) for tid, asset in rows]
    if len({len(path) for _, path in paths}) != 1:
        raise ValueError("제목 자료의 SD 경로 길이가 일정하지 않습니다")
    lines = ["TitleOpenArgs:", "    .word 1, TitleEmptyArchivePath, 1, 3, 0, TitlePath1 - TitlePath0, 1, 0",
             "TitleEmptyArchivePath:", "    .word 0", "TitlePaths:"]
    lines.extend(f"    .word {_words(tid)}, TitlePath{index}" for index, (tid, _) in enumerate(paths))
    lines.append("    .word 0, 0, 0")
    for index, (_, path) in enumerate(paths):
        lines += [f"TitlePath{index}:", f'    .ascii "{prefix}{path}"', "    .byte 0"]
    lines.append(".align 4")
    return "\n".join(lines).encode("ascii") + b"\n"


def banner_paths() -> bytes:
    return _paths("bn", [(row["id"], row["id"]) for key, row in entries() if _has_banner(key)])


def icon_paths() -> bytes:
    return _paths("ic", [(tid, row["id"]) for key, row in entries() if "version" in row for tid in _ids(key, row)])


def name_table() -> bytes:
    specs = dict(entries())
    lines = ["TitleNames:"]
    records: dict[tuple[int, int, int], int] = {}
    strings: dict[bytes, int] = {}
    for key, row in specs.items():
        source = specs[row["publisher_from"]] if "publisher_from" in row else row
        publisher = publisher_name((_exefs(source) / "icon.bin").read_bytes())
        values = (row["ko"], row.get("ko_long", row["ko"]), publisher)
        record = tuple(strings.setdefault(encode_field(value, size), len(strings))
                       for value, size in zip(values, (0x80, 0x100, 0x80), strict=True))
        index = records.setdefault(record, len(records))
        lines.extend(f"    .word {_words(tid)}, TitleRecord{index}" for tid in _ids(key, row))
    lines.append("    .word 0, 0, 0")
    for (short, long, publisher), index in records.items():
        lines += [f"TitleRecord{index}:", f"    .word TitleText{short}, TitleText{long}, TitleText{publisher}"]
    for value, index in strings.items():
        lines += [f"TitleText{index}:", "    .byte " + ", ".join(str(byte) for byte in value)]
    return "\n".join(lines).encode("ascii") + b"\n"


def open_assembly() -> bytes:
    return (ROOT / "modules/_shared/title-media-open.s").read_bytes()


def write_assembly() -> bytes:
    return (ROOT / "modules/_shared/title-media-name.s").read_bytes()
