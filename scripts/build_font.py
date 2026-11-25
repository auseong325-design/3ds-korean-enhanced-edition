r"""미버스·NNID 설정의 웹 영역(WebKit)이 쓰는 글꼴의 대체본을 만든다.

원본 `dll:/font/nintendo.ttf`(데이터 아카이브 0004001B00018202)에는 한글이 없다.
SIL OFL 1.1인 Noto Sans KR을 굵기 500으로 고정하고, 원본이 가진 글자(한자는 JIS 제1수준과 KS X 1001 한자만) + 한글(KS X 1001 2,350자 + 자모)로 줄여
원본 크기(2,408,068바이트) 이하로 만든다. 닌텐도 글꼴의 글리프는 쓰지 않는다.

    .venv\Scripts\python.exe scripts\build_font.py [NotoSansKR-VF.ttf 경로]

결과: workspace/build/font/nintendo.ttf
"""

from __future__ import annotations

import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from k3ee.paths import BUILD, EXTRACTED  # noqa: E402

for _s in (sys.stdout, sys.stderr):
    _s.reconfigure(errors="replace")

ORIGINAL = EXTRACTED / "common" / "0004001B00018202_v2050" / "romfs" / "font" / "nintendo.ttf"
DEFAULT_SOURCE = Path("C:/Windows/Fonts/NotoSansKR-VF.ttf")


def ks_x_1001_hangul() -> set[int]:
    out = set()
    for b1 in range(0xB0, 0xC9):
        for b2 in range(0xA1, 0xFF):
            try:
                out.add(ord(bytes([b1, b2]).decode("euc_kr")))
            except UnicodeDecodeError:
                pass
    return out


def _common_kanji(code: int) -> bool:
    ch = chr(code)
    try:
        if ch.encode("shift_jis")[0] <= 0x98:  # JIS X 0208 제1수준(16~47구)
            return True
    except UnicodeEncodeError:
        pass
    try:
        ch.encode("euc_kr")
        return True
    except UnicodeEncodeError:
        return False


def main() -> int:
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SOURCE
    limit = ORIGINAL.stat().st_size
    wanted = set(TTFont(ORIGINAL).getBestCmap()) | ks_x_1001_hangul() | set(range(0x3131, 0x3164)) | set(range(0x1100, 0x1200))

    font = instancer.instantiateVariableFont(TTFont(source), {"wght": 500})
    wanted &= set(font.getBestCmap())
    # 크기를 맞추려고 한자를 줄인다: JIS 제1수준이거나 KS X 1001에 있는 한자만 남긴다(제2수준 전용 한자는 뺀다).
    wanted = {c for c in wanted if not (0x4E00 <= c <= 0x9FFF) or _common_kanji(c)}
    opt = subset.Options()
    opt.hinting = False
    opt.layout_features = []
    opt.name_IDs = [1, 2, 3, 4, 6, 13, 14]  # 이름과 라이선스 문구는 남긴다
    opt.notdef_outline = True
    opt.glyph_names = False
    sub = subset.Subsetter(opt)
    sub.populate(unicodes=wanted)
    sub.subset(font)
    for tag in ("vhea", "vmtx", "GSUB", "GPOS", "GDEF", "gasp"):  # 가로쓰기 웹 글자에 쓰이지 않는 표
        if tag in font:
            del font[tag]

    # 앱이 글꼴을 이름으로 찾을 수 있으므로 패밀리·전체·PostScript 이름은 원본과 같게 둔다.
    # (Noto Sans KR에는 예약 글꼴 이름이 없어 OFL상 이름 변경이 허용된다. 라이선스 문구는 그대로 남긴다.)
    original_names = {n.nameID: n.toUnicode() for n in TTFont(ORIGINAL)["name"].names if n.nameID in (1, 2, 4, 6)}
    font["name"].names = [n for n in font["name"].names if n.nameID in (13, 14)]
    for name_id, value in sorted(original_names.items()):
        font["name"].setName(value, name_id, 3, 1, 0x409)
        font["name"].setName(value, name_id, 1, 0, 0)
    font["name"].setName("Noto Sans KR (SIL OFL 1.1) subset, renamed for 3DS Korean Enhanced Edition", 3, 3, 1, 0x409)

    out = BUILD / "font" / "nintendo.ttf"
    out.parent.mkdir(parents=True, exist_ok=True)
    font.save(out)
    size = out.stat().st_size
    cmap = TTFont(out).getBestCmap()
    hangul = sum(1 for c in cmap if 0xAC00 <= c <= 0xD7A3)
    print(f"{out}\n  {size:,} 바이트 (원본 {limit:,}), 글자 {len(cmap)}개, 한글 음절 {hangul}개")
    if size > limit:
        print("  원본보다 크다")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
