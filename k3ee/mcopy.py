"""microSD 관리의 일본판 상태 표시줄 글꼴에 한국판 요일을 추가한다."""
from pathlib import Path

from . import bcfnt
from .build import BuildError, module_meta
from .paths import EXTRACTED, ROOT


def romfs_files(romfs: Path) -> dict[str, bytes]:
    meta = module_meta(ROOT / "modules/mcopy")
    source = next(f["from_extracted"] for f in meta["files"] if f["file"] == "font/Hud_KR.bcfnt")
    path = "font/Hud_JP.bcfnt"
    jp = bcfnt.parse((romfs / path).read_bytes())
    kr = bcfnt.parse((EXTRACTED / source).read_bytes())
    # 두 글꼴은 기준선이 같고 일본판 셀이 한 줄 높다. build가 아래쪽을 투명하게 채운다.
    if (any(jp.tglp[k] != kr.tglp[k] for k in ("format", "baseline", "cell_width"))
            or jp.tglp["cell_height"] < kr.tglp["cell_height"]):
        raise BuildError("microSD 관리 상태 표시줄 글꼴의 셀 규격이 다릅니다.")
    glyphs = [(c, jp.glyph(i), jp.widths[i]) for c, i in sorted(jp.cmap.items(), key=lambda p: p[1])]
    for c in map(ord, "일월화수목금토"):
        i = kr.cmap[c]
        glyphs.append((c, kr.glyph(i), kr.widths[i]))
    return {path: bcfnt.build(jp, glyphs)}
