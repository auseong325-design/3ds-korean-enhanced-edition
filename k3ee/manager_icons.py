"""관리 앱의 아이콘 보기에서 쓰는 48×48 원본과 시스템 표시 그림."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from . import ctrtex
from .build import module_meta
from .darc import read_darc
from .lz import decompress
from .paths import CONFIGS, EXTRACTED, ROOT
from .titles import load_catalog

ICON_SIZE = 48
TEXTURE_SIZE = 64
SMDH_LARGE = slice(0x24C0, 0x36C0)


def smdh_image(data: bytes) -> Image.Image:
    if len(data) < SMDH_LARGE.stop or data[:4] != b"SMDH":
        raise ValueError("SMDH 큰 아이콘을 읽을 수 없습니다")
    # SMDH 타일의 Y는 위에서 아래로 늘어난다.
    return ctrtex.decode(data[SMDH_LARGE], ICON_SIZE, ICON_SIZE, "RGB565").transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def icon_texture(image: Image.Image, pixel_format: str) -> bytes:
    if image.size != (ICON_SIZE, ICON_SIZE):
        raise ValueError("아이콘은 48×48이어야 합니다")
    canvas = Image.new("RGBA", (TEXTURE_SIZE, TEXTURE_SIZE))
    # ctrtex는 BCLIM의 Y 순서로 뒤집어 저장하므로 화면에서 읽는 순서에 맞춘다.
    canvas.paste(image.transpose(Image.Transpose.FLIP_TOP_BOTTOM))
    return ctrtex.encode(canvas, pixel_format)


def _title_icon(tid: str, version: int | None) -> Image.Image:
    pattern = f"*/{tid}_v{version if version is not None else '*'}/exefs/icon.bin"
    paths = sorted(EXTRACTED.glob(pattern))
    if not paths:
        raise FileNotFoundError(pattern)
    if len(paths) != 1:
        raise ValueError(f"아이콘 원본이 두 개 이상입니다. {pattern}")
    return smdh_image(paths[0].read_bytes())


def _stock_image(spec: dict, titles: list[dict]) -> tuple[Image.Image, str]:
    if "module" in spec:
        meta = module_meta(ROOT / "modules" / spec["module"])
        return _title_icon(meta["title_id"], meta["version"]), "RGB565"
    if "title" in spec:
        entry, = (title for title in titles if title["name"] == spec["title"] and title["region"] == spec["region"]
                  and ("kind" not in spec or title["kind"] == spec["kind"]))
        return _title_icon(entry["id"], entry.get("input_version", entry.get("latest"))), "RGB565"
    if "local" in spec:
        return smdh_image((ROOT / spec["local"]).read_bytes()), "RGB565"
    meta = module_meta(ROOT / "modules/home-menu")
    file, = sorted(EXTRACTED.glob(f"*/{meta['title_id']}_v{meta['version']}/romfs/{spec['menu']}")) or [None]
    if file is None:
        raise FileNotFoundError(spec["menu"])
    resources = read_darc(decompress(file.read_bytes()))
    image = ctrtex.bclim_decode(resources[spec["texture"]]).convert("RGBA")
    image = image.crop(image.getbbox())
    image.thumbnail((36, 36), Image.Resampling.LANCZOS)
    tile = _symbol("empty")
    tile.alpha_composite(image, ((48 - image.width) // 2, (48 - image.height) // 2))
    return tile, "RGBA8"


def _symbol(name: str) -> Image.Image:
    image = Image.new("RGBA", (48, 48))
    pen = ImageDraw.Draw(image)
    ink = "#304b67"
    pen.rounded_rectangle((1, 1, 46, 46), radius=9, fill="#e6eef6", outline="#a2b8ce", width=2)
    if name == "check":
        pen.line((12, 25, 21, 34, 37, 15), width=4, fill=ink, joint="curve")
    elif name == "inspect":
        pen.ellipse((11, 10, 28, 27), width=4, outline=ink)
        pen.line((25, 25, 37, 37), width=4, fill=ink)
    elif name == "undo":
        pen.arc((13, 14, 36, 36), 190, 470, fill=ink, width=4)
        pen.line((11, 12, 11, 23, 21, 23), width=4, fill=ink, joint="curve")
    elif name == "info":
        pen.ellipse((21, 10, 26, 15), fill=ink)
        pen.rounded_rectangle((21, 20, 26, 37), radius=2, fill=ink)
    elif name == "book":
        pen.line((10, 13, 19, 13, 24, 16, 29, 13, 38, 13, 38, 32, 29, 32, 24, 35, 19, 32, 10, 32, 10, 13),
                 fill=ink, width=3, joint="curve")
        pen.line((24, 16, 24, 35), fill=ink, width=2)
    elif name == "badge":
        pen.polygon((24, 9, 28, 19, 39, 19, 31, 26, 34, 37, 24, 31, 14, 37, 17, 26, 9, 19, 20, 19), fill=ink)
    elif name == "storage":
        pen.line((10, 34, 10, 14, 21, 14, 25, 18, 38, 18, 38, 34, 10, 34),
                 fill=ink, width=3, joint="curve")
        pen.line((24, 22, 24, 30, 20, 26), fill=ink, width=2)
        pen.line((24, 30, 28, 26), fill=ink, width=2)
    elif name == "patch":
        pen.rounded_rectangle((11, 13, 37, 35), radius=4, outline=ink, width=3)
        pen.line((19, 24, 29, 24), fill=ink, width=3)
        pen.line((24, 19, 24, 29), fill=ink, width=3)
    return image


def build_icons(out: Path, row_ids: set[str]) -> dict[str, str]:
    config = json.loads((CONFIGS / "manager_icons.json").read_text(encoding="utf-8"))
    titles = load_catalog()["titles"]
    directory = out / "icons"
    directory.mkdir()
    cache: dict[str, tuple[bytes, str]] = {}
    sources = {}
    for row in sorted(row_ids | {"fallback", "manual", "recommended", "repair", "remove-all", "environment", "backups"}):
        name = config["rows"].get(row, row)
        if name not in config["assets"]:
            continue
        if name not in cache:
            spec = config["assets"][name]
            if "symbol" in spec:
                image, fmt = _symbol(spec["symbol"]), "RGBA8"
            else:
                try:
                    image, fmt = _stock_image(spec, titles)
                except FileNotFoundError:
                    continue  # 원본 덤프가 없으면 화면에서 기본 패치 아이콘을 쓴다.
            cache[name] = icon_texture(image, fmt), "565" if fmt == "RGB565" else "rgba"
        data, ext = cache[name]
        (directory / f"{row}.{ext}").write_bytes(data)
        sources[row] = name
    return sources
