"""일본판 배지 뽑기 센터의 기존 JPja 문구 묶음을 한국어로 바꾼다."""
from __future__ import annotations

import json
import re
import shutil
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from . import badge_jpn_pics as jpn_pics
from . import sarc
from .badge_data import localize_post
from .badge_models import localize_models, localize_poster
from .badge_pics import daily_sticker_master, localize_layout_archive, localize_talkpics
from .build import find_extracted
from .msbt import patch_msbt, read_msbt
from .paths import ROOT
from .regional_reference import reference_file
from .titles import lookup

ARCHIVES = {
    "message/rom/JPja/Center.sarc": "rom",
    "message/rom/JPja/LayoutMsg.sarc": "layout",
    "message/boss_JPN/JPja/Center_DefaultRomfs.sarc": "boss",
}
TRANSLATIONS = ROOT / "modules" / "badge-arcade" / "strings"
# 일본판에만 있는 문장(｢5プレイ90円｣처럼 삽입 인수가 미국판과 다른 것)의 번역. 공용 번역보다 앞선다.
JPN_TRANSLATIONS = ROOT / "modules" / "badge-arcade-jpn" / "strings"
CONTROL = re.compile(r"</?\d+\.\d+(?::[0-9A-F]*)?>")
SPEECH = re.compile(r"<2\.0:[0-9A-F]*>")
# 대사 끝의 발화·표정·대기 지시(<2.0:…><2.2> 따위)와 그 사이에 낀 글자 꾸밈(<0.2:…> 크기, <0.3:…> 색)
TAIL = re.compile(r"(?:<(?:0|2)\.\d+(?::[0-9A-F]*)?>)+$")
DECOR = re.compile(r"<0\.\d+(?::[0-9A-F]*)?>")
FORMAT = re.compile(r"%%|%[-+0-9.#]*(?:ll?|z)?[adiufseEgGxXcpo]")
STYLE = ("<0.2:", "<0.3:", "<2.0:", "<3.1:")
# 미국판 그리기(badge_pics.LAYOUT)를 일본판 region_common 레이아웃에 그대로 쓰는 묶음. 판 크기가 다른 MgCrBonusStart·MgCrShutter와
# 바탕이 다른 MgPostBtnPost는 badge_jpn_pics.LAYOUTS·US_LAYOUT_TEXTURES가 한다.
COMMON_LAYOUTS = (
    "CmnBoardIcon", "MgCrBonusResultTitle", "MgCrBtnSlotStart", "MgCrEftGetLotWin",
    "MgCrEftGetPrize", "MgCrRsltSignD", "MgCrStart",
)
COMMON_MODELS = {"CrObSeal2Day", "CrObSealFinishedFourAM", "CrObSealNew", "CrSt"}
US_UPDATE_VERSION = 5136          # 대화 그림·게시 단추·경품 이름을 옮겨 올 미국판 업데이트(modules/badge-arcade와 같은 판)


def _arguments(text: str) -> tuple[list[str], list[str]]:
    return [tag for tag in CONTROL.findall(text) if not tag.startswith(STYLE)], FORMAT.findall(text)


def merge_line(text: str, ko: str) -> str | None:
    """일본판 대사 `text`의 글만 한국어 `ko`로 바꾼다. 맞출 수 없으면 None.

    대사 끝의 발화·표정·대기 지시(<2.x>)는 일본판 것을 그대로 붙인다(지역마다 값과 개수가 다르다).
    그 앞의 삽입 인수(<4.x> 등)는 일본판과 같아야 한다. 문장 가운데의 발화 지시는 자리를 옮기지 않는다.
    """
    match = TAIL.search(text)
    tail = match.group(0) if match else ""
    body = text[:len(text) - len(tail)]
    if SPEECH.search(body):
        return None
    ko_match = TAIL.search(ko)
    ko_tail = ko_match.group(0) if ko_match else ""
    # 한국어 끝의 꾸밈 되돌리기(색·크기)는 남기고, 발화·대기 지시는 일본판 것으로 바꾼다.
    new = SPEECH.sub("", ko[:len(ko) - len(ko_tail)]) + "".join(DECOR.findall(ko_tail)) + tail
    if _arguments(new) != _arguments(text):
        return None
    return new


def localize_archive(stock: bytes, directory: Path, override: Path | None = None) -> bytes:
    """지역별로 다른 대사 인수와 음성 지시를 일본판 값으로 보존한다. `override`의 일본판 전용 번역이 앞선다."""
    members = sarc.read(stock)
    changed = {}
    names = {p.relative_to(directory).with_suffix(".msbt").as_posix() for p in directory.rglob("*.json")}
    if override is not None and override.is_dir():
        names |= {p.relative_to(override).with_suffix(".msbt").as_posix() for p in override.rglob("*.json")}
    for name in sorted(names):
        original = read_msbt(members[name])
        shared = directory / Path(name).with_suffix(".json")
        translations = json.loads(shared.read_text(encoding="utf-8")) if shared.is_file() else {}
        if name == "LayoutMsg/MnTitleD.msbt":
            # 일본판에는 미국판의 시각 삽입 코드가 없다. 일본판 시각을 미국판 한글 표기로 표시한다.
            translations["TimeT"] = "영업 시간 4:00 a.m. - 3:59 a.m."
        own = override / Path(name).with_suffix(".json") if override is not None else None
        special = json.loads(own.read_text(encoding="utf-8")) if own is not None and own.is_file() else {}
        labels = {}
        for label, ko in {**translations, **special}.items():
            if label.startswith("_"):
                continue
            text = original[label]
            if not text:
                continue
            new = merge_line(text, ko)
            if new is None:
                if label in special:
                    raise ValueError(f"일본판 전용 번역의 삽입 인수가 원문과 다르다: {name} {label}")
                continue  # 지역별 전용 문구에서 게임이 기대하는 삽입 인수를 바꾸지 않는다(일본판 전용 번역에서 다룬다).
            labels[label] = new
        if labels:
            changed[name] = patch_msbt(members[name], labels)
    return sarc.replace(stock, changed)


def _pictures(romfs: Path) -> dict[str, bytes]:
    base = lookup("Nintendo Badge Arcade", "jpn", "eshop-app")
    shutter = find_extracted(base, 1040) / "romfs/region_common/model/CrSt.bch.szs"
    us_romfs = find_extracted(lookup("Nintendo Badge Arcade", "usa", "eshop-update"), US_UPDATE_VERSION) / "romfs"
    stock_common = romfs / "region_common"
    files = {}
    with TemporaryDirectory() as temp:
        common = Path(temp) / "region_common"
        for directory in ("xml/talkpic", "talkpic"):
            shutil.copytree(stock_common / directory, common / directory)
        daily = daily_sticker_master(common)
        localize_talkpics(common, daily)
        jpn_pics.transplant_talkpics(common, us_romfs)   # 일본판과 미국판 순정이 다른 대화 그림은 미국판 한국어 그림을 옮긴다
        for path in (common / "talkpic").glob("*.sarc.szs"):
            rel = path.relative_to(common)
            data = path.read_bytes()
            if data != (stock_common / rel).read_bytes():
                files[f"region_common/{rel.as_posix()}"] = data

        models = common / "model"
        models.mkdir()
        for name in sorted(COMMON_MODELS):
            filename = f"{name}.bch.szs"
            original = shutter if name == "CrSt" else stock_common / "model" / filename
            shutil.copyfile(original, models / filename)
        for name in localize_models(common, shutter, stock_common / "model", daily_sticker=daily, names=COMMON_MODELS):
            filename = f"{name}.bch.szs"
            files[f"region_common/model/{filename}"] = (models / filename).read_bytes()
        shutil.copyfile(stock_common / "model" / "PtOb.bch.szs", models / "PtOb.bch.szs")
        localize_poster(common)                          # 홀 포스터(미국판과 같은 파일)
        files["region_common/model/PtOb.bch.szs"] = (models / "PtOb.bch.szs").read_bytes()

    for name in COMMON_LAYOUTS:
        rel = f"region_common/layout/{name}.szs"
        files[rel], _ = localize_layout_archive(name, (romfs / rel).read_bytes())
    files.update(jpn_pics.layout_files(romfs, us_romfs))
    files.update(jpn_pics.model_files(romfs))
    files[jpn_pics.EFFECT] = jpn_pics.effect_file(romfs)
    files[jpn_pics.PRIZE_COLLECTION], _ = jpn_pics.localize_prize_collection_jpn(romfs, us_romfs)
    for path in sorted((romfs / "region_JPN" / "post").glob("*.sarc")):
        files[path.relative_to(romfs).as_posix()] = localize_post(path.read_bytes())
    return files


@lru_cache(maxsize=1)
def romfs_files(romfs: Path) -> dict[str, bytes]:
    files = {path: localize_archive((romfs / path).read_bytes(), TRANSLATIONS / kind, JPN_TRANSLATIONS / kind)
             for path, kind in ARCHIVES.items()}
    screen_files = {
        "region_JPN/model/TitleSt.bch.szs": "region_USA/model/TitleSt.bch.szs",
        "region_common/layout/MnTitleD.szs": "region_common/layout/MnTitleD.szs",
        "region_common/layout/MnTitleStartD.szs": "region_USA/layout/MnTitleStartD.szs",
    }
    for target, source in screen_files.items():
        if not (romfs / target).is_file():
            raise FileNotFoundError(romfs / target)
        files[target] = reference_file("badge-arcade-jpn", "romfs", source)
    files.update(_pictures(romfs))
    return files
