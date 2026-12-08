"""닌텐도 존 뷰어(일본판 v1034)의 글자가 든 그림을 한국어로 다시 그린다.

한국 본체에서 이 앱이 여는 내장 페이지는 일본판 그림이다(docs/ZONE.md 2절).
- 오프라인 페이지 `offline_mode/OFFLINE_JP/<언어>/`: 한국어 본체는 `ko` 폴더를 찾는데 원본에는 `ja`만 있다.
  `ja` 것을 바탕으로 `ko` 폴더를 새로 만든다.
- 안내 페이지 `boss_page/BOSS_JP/ja/images/*.jpg`: 언어와 관계없이 `ja`를 쓴다. 같은 이름으로 바꾼다.
- 위 화면 배너 `3dbanner_JP.nwcla`의 `timg/zone_rogo_J.bclim`(｢ニンテンドーゾーン｣ 로고 글자).

지우기는 바탕에 따라 셋 중 하나다: `grid`(12화소 주기 격자 무늬 — 같은 열의 12의 배수만큼 떨어진 깨끗한 줄을 복사),
`fit`(k3ee.shotedit.fill_background — 흰 단추·말풍선·완만한 그러데이션), `solid`(파란 띠 — 둘레의 대표 색).
쓰기는 본체 공유 글꼴(한국)으로 한다(k3ee.shotedit.TextPainter). 로고만 Noto Sans KR로 그린다(큰 글자).
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from .bcfnt import parse as parse_font
from .ctrtex import bclim_decode, bclim_info, encode
from .darc import read_darc, replace_in_darc
from .lz import compress, decompress
from .paths import EXTRACTED
from .shotedit import TextPainter, fill_background
from .zone_logo import wordmark_mask

GRID = 12
HANGUL_RATIO = 26 / 21      # 공유 글꼴(한국) 칸 높이 ÷ 한글 글리프 높이(｢한｣ 2~22행)
KOREAN_FONT = EXTRACTED / "common" / "0004009B00014202_v1024" / "romfs" / "cbf_ko-Hang-KR.bcfnt.lz"

NAVY = (40, 64, 104)
BLUE = (28, 98, 168)
GREY = (80, 84, 92)
WHITE = (255, 255, 255)


@dataclass
class Text:
    """box를 지우고 그 안에 줄들을 쓴다. size는 한글 글자 높이(화소)."""
    box: tuple[int, int, int, int]
    lines: list[str]
    size: float
    color: tuple[int, int, int]
    erase: str = "fit"                       # grid | fit | solid | row | none
    align: str = "center"                    # center | left
    x: float | None = None                   # left 정렬의 시작 x(없으면 box 왼쪽)
    gap: float = 0.35                        # 줄 사이(글자 높이의 배수)
    weight: int = 1
    sample: tuple[int, int, int, int] | None = None   # fit/solid 바탕을 맞출 영역
    clear: list[tuple[int, int, int, int]] = field(default_factory=list)  # 글자 없이 지우기만 할 상자(같은 방법)
    area: tuple[int, int, int, int] | None = None    # 글을 놓을 영역(없으면 box). 지우는 곳보다 넓을 수 있다


def korean_painter() -> TextPainter:
    return TextPainter(parse_font(decompress(KOREAN_FONT.read_bytes())))


def _lum(p) -> float:
    return 0.299 * p[0] + 0.587 * p[1] + 0.114 * p[2]


def erase_grid(img: Image.Image, box, avoid=(), min_lum: float = 185.0, tolerance: float = 6.0) -> Image.Image:
    """격자 바탕 지우기: box의 각 행을 GRID의 배수만큼 위나 아래로 떨어진, 글자가 없는 행 조각으로 채운다.
    격자는 가로·세로 모두 12화소 주기이고 바탕 그러데이션은 세로로만 완만해서, 가장 가까운 깨끗한 행을 쓴다.
    단추 그림자처럼 고르지만 바탕이 아닌 행을 피하려고, 같은 행의 box 밖 바탕(있으면)과 밝기 중앙값이 가까운 행만 쓴다."""
    out = img.convert("RGBA").copy()
    px = out.load()
    x0, y0, x1, y1 = box
    blocked = [box, *avoid]

    def free(x: int, y: int) -> bool:
        return not any(ax0 <= x < ax1 and ay0 <= y < ay1 for ax0, ay0, ax1, ay1 in blocked)

    def median(values: list[float]) -> float:
        values = sorted(values)
        return values[len(values) // 2]

    def clean(y: int, reference: float | None) -> bool:
        if not 0 <= y < out.height:
            return False
        if any(ay0 <= y < ay1 and ax0 < x1 and x0 < ax1 for ax0, ay0, ax1, ay1 in blocked):
            return False
        lums = [_lum(px[x, y]) for x in range(x0, x1)]
        if min(lums) < min_lum:
            return False
        return reference is None or abs(median(lums) - reference) <= tolerance

    for y in range(y0, y1):
        outside = [_lum(px[x, y]) for x in (*range(max(0, x0 - 24), x0), *range(x1, min(out.width, x1 + 24)))
                   if free(x, y)]
        reference = median(outside) if len(outside) >= 8 else None
        for k in sorted(range(-12, 13), key=abs):
            if k and clean(y + k * GRID, reference):
                src = y + k * GRID
                break
        else:
            raise ValueError(f"격자 바탕으로 채울 행이 없다: {box} y={y}")
        for x in range(x0, x1):
            px[x, y] = px[x, src]
    return out


def erase_solid(img: Image.Image, box, sample) -> Image.Image:
    """sample 영역(단색 면 안쪽으로 잡는다)에서 가장 흔한 색으로 box를 채운다(파란 머리 띠·분홍 단추처럼 단색인 곳).
    글자 획은 가늘어 면의 색이 가장 많다. 비슷한 색(8단계)끼리 묶어 센 뒤 그 묶음의 평균을 쓴다."""
    out = img.convert("RGBA").copy()
    px = out.load()
    sx0, sy0, sx1, sy1 = sample
    groups: dict[tuple, list] = {}
    for y in range(sy0, sy1):
        for x in range(sx0, sx1):
            p = px[x, y][:3]
            groups.setdefault(tuple(v // 8 for v in p), []).append(p)
    members = max(groups.values(), key=len)
    color = tuple(round(sum(c[i] for c in members) / len(members)) for i in range(3))
    ImageDraw.Draw(out).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=(*color, 255))
    return out


def erase_row(img: Image.Image, box) -> Image.Image:
    """가로로 고르고 세로로만 그러데이션이 있는 면(사진 속 단추·아래 막대): 각 행을 box 바로 왼쪽·오른쪽 화소 사이의
    직선 보간으로 채운다."""
    out = img.convert("RGBA").copy()
    px = out.load()
    x0, y0, x1, y1 = box
    for y in range(y0, y1):
        left, right = px[x0 - 1, y], px[x1, y]
        for x in range(x0, x1):
            t = (x - x0 + 1) / (x1 - x0 + 1)
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(left, right))
    return out


def _erase(img: Image.Image, box, t: Text, avoid) -> Image.Image:
    if t.erase == "grid":
        return erase_grid(img, box, avoid)
    if t.erase == "fit":
        return fill_background(img, box, sample=t.sample)
    if t.erase == "row":
        return erase_row(img, box)
    if t.erase == "solid":
        return erase_solid(img, box, t.sample or (box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3))
    return img


def apply(img: Image.Image, texts: list[Text], painter: TextPainter) -> Image.Image:
    """지울 곳을 모두 지운 뒤 글자를 쓴다(격자 지우기가 다른 상자의 원래 글자를 바탕으로 쓰지 않게)."""
    out = img.convert("RGBA")
    boxes = [b for t in texts for b in (t.box, *t.clear)]
    for t in texts:
        for b in (t.box, *t.clear):
            out = _erase(out, b, t, [o for o in boxes if o != b])
    for t in texts:
        cell = t.size * HANGUL_RATIO
        x0, y0, x1, y1 = t.area or t.box
        widths = [painter.mask(line, cell)[1] if line else 0.0 for line in t.lines]
        room = (x1 - x0) if t.align == "center" else (x1 - (t.x if t.x is not None else x0))
        if max(widths) > room:                       # 넘치면 글자를 줄인다(원래 크기의 85%까지)
            shrink = room / max(widths)
            if shrink < 0.85:
                raise ValueError(f"글이 상자보다 너무 길다: {t.lines} ({max(widths):.1f} > {room})")
            cell *= shrink
        glyph_h = cell / HANGUL_RATIO
        step = glyph_h * (1 + t.gap)
        total = glyph_h + step * (len(t.lines) - 1)
        top = (y0 + y1) / 2 - total / 2 - cell * 2 / 26    # 칸 위 2행은 비어 있다
        for i, line in enumerate(t.lines):
            if not line:
                continue
            y = top + i * step
            if t.align == "center":
                out = painter.draw(out, ((x0 + x1) / 2, y), line, cell, t.color, align="center", weight=t.weight)
            else:
                out = painter.draw(out, (t.x if t.x is not None else x0, y), line, cell, t.color, weight=t.weight)
    return out


# ── 그림별 내용 ──────────────────────────────────────────────

OFFLINE = [  # offline_mode.gif (320×212)
    Text((52, 77, 270, 101), ["닌텐도 존 찾기"], 16, (37, 62, 104)),
    Text((99, 147, 251, 163), ["닌텐도 존이란"], 14, (52, 72, 112), erase="solid", sample=(70, 147, 282, 162),
         area=(98, 145, 252, 166)),
    Text((26, 186, 294, 207), ["을 누르면 HOME 메뉴로 돌아갑니다"], 13, (78, 86, 96), erase="grid", area=(18, 186, 302, 207)),
]

INFO = [  # info.jpg (320×212)
    Text((104, 27, 230, 50), ["어디에 있나요?"], 17, NAVY, area=(66, 27, 266, 50), erase="solid", sample=(66, 26, 280, 51)),
    Text((40, 54, 284, 68), ["닌텐도 존 공식 홈페이지"], 12, WHITE, erase="solid", sample=(40, 56, 282, 66)),
    Text((44, 80, 294, 99), ["인터넷에 접속해야 합니다."], 14, (32, 82, 140), erase="grid", align="left", x=46),
    Text((94, 117, 238, 141), ["무엇을 할 수 있나요?"], 17, NAVY, area=(32, 117, 300, 141), erase="solid",
         sample=(34, 116, 286, 142)),
    Text((60, 171, 276, 200), ["최신 정보는 ｢메뉴｣의", "｢알림｣에서 볼 수 있습니다."], 13, (40, 86, 140), gap=0.3,
         sample=(58, 171, 278, 200), area=(58, 168, 278, 205)),
]

INFO_TOP = [  # info_top.jpg (400×220)
    Text((52, 90, 346, 117), ["닌텐도 존이란?"], 22, (36, 112, 212)),
    Text((36, 133, 352, 154), ["닌텐도 존에 대한 안내입니다."], 15, (62, 70, 88)),
]

NO_CONTENT = [  # no_content.jpg (320×212)
    Text((12, 36, 312, 62), ["현재 배포 중인 정보가 없습니다."], 17, (40, 110, 186), erase="grid"),
    Text((26, 84, 298, 135), ["※ ｢어느새 통신｣을 ｢수신함｣으로", "　 설정하면 닌텐도 존에 관한", "　 새로운 서비스 안내가 도착합니다."],
         13, (92, 100, 118), erase="grid", align="left", x=31, gap=0.45),
    Text((30, 171, 290, 194), ["새 정보가 있으면 ｢메뉴｣가 빛납니다"], 13, (34, 110, 178), sample=(28, 168, 292, 197)),
]

_SCREEN_BTN = (52, 52, 56)
INFO_CONTENT = [  # info_content.jpg (320×978)
    Text((90, 13, 232, 34), ["무엇을 할 수 있나요?"], 16, (32, 104, 172), erase="grid", area=(30, 13, 292, 34)),
    Text((16, 46, 306, 92), ["｢닌텐도 존｣은 닌텐도 3DS를 간단히", "인터넷에 연결하여 아래와 같은 다양한",
                             "서비스를 이용할 수 있게 해 줍니다."], 12, (88, 88, 92), erase="grid", align="left", x=20, gap=0.3),
    Text((16, 100, 308, 120), ["※이 서비스는 집에서는 이용할 수 없습니다."], 12, (32, 104, 172), erase="grid",
         align="left", x=20),
    Text((10, 139, 300, 160), ["1. 오리지널 콘텐츠"], 17, WHITE, erase="solid", align="left", x=14,
         sample=(8, 136, 312, 162)),
    Text((10, 170, 304, 215), ["가게나 상품 정보, 쿠폰 외에도 퀴즈와", "미니 게임, 스탬프 랠리 등 각 지역의",
                               "오리지널 콘텐츠를 즐길 수 있습니다."], 12, (88, 84, 84), align="left", x=14, gap=0.3,
         sample=(9, 167, 306, 218)),
    Text((223, 224, 255, 236), ["도움말"], 9, (70, 62, 56), erase="row", align="left", x=223),
    Text((110, 251, 206, 269), ["신작 소프트웨어"], 11, _SCREEN_BTN, erase="row"),
    Text((108, 287, 210, 305), ["조건으로 찾기"], 11, _SCREEN_BTN, erase="row"),
    Text((106, 323, 210, 342), ["인기 소프트웨어"], 11, _SCREEN_BTN, erase="row"),
    Text((76, 371, 116, 390), ["뒤로"], 11, (64, 74, 96), erase="row"),
    Text((146, 371, 194, 390), ["메뉴"], 11, (64, 74, 96), erase="row"),
    Text((226, 371, 258, 390), ["저장"], 11, (64, 74, 96), erase="row"),
    Text((10, 394, 304, 452), ["예를 들어 전자제품 양판점 등에 있는", "｢닌텐도 3DS 스테이션｣에서는 자신의",
                               "취향에 맞는 DS나 Wii 소프트웨어를", "찾을 수 있습니다!"], 12, (88, 84, 84), align="left",
         x=14, gap=0.3, sample=(9, 392, 306, 455)),
    Text((10, 486, 300, 512), ["2. 체험판 다운로드"], 17, WHITE, erase="solid", align="left", x=14,
         sample=(8, 484, 312, 514)),
    Text((10, 524, 300, 544), ["체험판을 다운로드할 수 있습니다."], 12, (88, 84, 84), align="left", x=14,
         sample=(9, 522, 306, 546)),
    Text((22, 649, 46, 660), ["뒤로"], 7, WHITE, erase="solid", sample=(23, 650, 45, 659)),
    Text((10, 668, 290, 700), ["※다운로드할 수 있는 소프트웨어는", "　지역마다 다를 수 있습니다."], 12, (88, 84, 84),
         align="left", x=14, gap=0.35, sample=(9, 666, 306, 703)),
    Text((10, 736, 300, 778), ["3. 네트워크를 이용한", "　 게임 콘텐츠"], 17, WHITE, erase="solid", align="left", x=14,
         gap=0.25, sample=(8, 734, 312, 780)),
    Text((10, 910, 306, 958), ["인터넷 대응 소프트웨어가 있으면 멀리 있는", "친구와 대전하거나 네트워크를 이용한",
                               "게임을 즐길 수 있습니다."], 12, (88, 84, 84), align="left", x=14, gap=0.3,
         sample=(9, 908, 308, 960)),
]

# 체험판 목록 사진 속 분홍 ｢ダウン/ロード｣ 단추 넷(사진 속 소프트웨어 이름·로고는 실제 상품 화면이라 그대로 둔다)
for _top in (555, 579, 603, 627):
    INFO_CONTENT.append(Text((131, _top, 153, _top + 17), ["다운", "로드"], 6.5, WHITE, erase="solid", gap=0.25,
                             sample=(133, _top + 1, 151, _top + 16)))

PAGES = {
    "offline_mode/OFFLINE_JP/ja/offline_mode.gif": ("offline_mode/OFFLINE_JP/ko/offline_mode.gif", OFFLINE),
    "boss_page/BOSS_JP/ja/images/info.jpg": ("boss_page/BOSS_JP/ja/images/info.jpg", INFO),
    "boss_page/BOSS_JP/ja/images/info_top.jpg": ("boss_page/BOSS_JP/ja/images/info_top.jpg", INFO_TOP),
    "boss_page/BOSS_JP/ja/images/no_content.jpg": ("boss_page/BOSS_JP/ja/images/no_content.jpg", NO_CONTENT),
    "boss_page/BOSS_JP/ja/images/info_content.jpg": ("boss_page/BOSS_JP/ja/images/info_content.jpg", INFO_CONTENT),
}
# 오프라인 페이지의 HTML 두 개는 그대로 ko 폴더로 옮긴다(그림 이름만 같으면 된다).
COPIES = {
    "offline_mode/OFFLINE_JP/ja/offline_mode.html": "offline_mode/OFFLINE_JP/ko/offline_mode.html",
    "offline_mode/OFFLINE_JP/ja/offline_mode_top.html": "offline_mode/OFFLINE_JP/ko/offline_mode_top.html",
}


def _save(img: Image.Image, name: str, original: bytes) -> bytes:
    buf = io.BytesIO()
    if name.endswith(".gif"):
        img.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(buf, "GIF")
    else:
        img.convert("RGB").save(buf, "JPEG", quality=92, subsampling=0)
    return buf.getvalue()


def localize_pages(html_root: Path) -> dict[str, bytes]:
    """`www/included_html` 아래 상대 경로 → 새 내용."""
    painter = korean_painter()
    out: dict[str, bytes] = {}
    for src, (dst, texts) in PAGES.items():
        original = (html_root / src).read_bytes()
        img = apply(Image.open(io.BytesIO(original)), texts, painter)
        out[dst] = _save(img, dst, original)
    for src, dst in COPIES.items():
        out[dst] = (html_root / src).read_bytes()
    return out


# ── 위 화면 배너 로고 ────────────────────────────────────────

LOGO = "timg/zone_rogo_J.bclim"


def draw_logo(original: Image.Image) -> Image.Image:
    """원본의 오른쪽 끝과 아래쪽에 HOME 배너와 같은 한글 글자 모양을 놓는다."""
    _, _, right, bottom = original.getchannel("A").getbbox()
    alpha = wordmark_mask(original.size, height=34, right=right, bottom=bottom - 1)
    lum = alpha.point(lambda value: 255 if value == 0 else 0)
    return Image.merge("LA", (lum, alpha))


def localize_banner(data: bytes) -> bytes:
    """3dbanner_JP.nwcla(LZ11 darc) → 로고 글자를 바꾼 같은 형식의 바이트열."""
    arc = decompress(data)
    files = read_darc(arc)
    clim = files[LOGO]
    _, _, fmt, size = bclim_info(clim)
    shown = ImageOps.flip(bclim_decode(clim).convert("LA"))
    new = ImageOps.flip(draw_logo(shown))
    raw = encode(new.convert("RGBA") if fmt not in ("LA4", "LA8") else new, fmt)
    if len(raw) != size:
        raise ValueError("로고 텍스처 크기가 다르다")
    return compress(replace_in_darc(arc, {LOGO: raw + clim[size:]}))


BANNER = "www/included_html/3dbanner_JP.nwcla"


def romfs_files(romfs: Path) -> dict[str, bytes]:
    """modules/nintendo-zone의 generated 진입점: 원본 RomFS → {RomFS 상대 경로: 내용}."""
    files = {f"www/included_html/{rel}": data for rel, data in localize_pages(romfs / "www" / "included_html").items()}
    files[BANNER] = localize_banner((romfs / BANNER).read_bytes())
    return files


def romfs_files_usa(romfs: Path) -> dict[str, bytes]:
    """미국판 자체 이미지와 HTML의 경로를 유지하고 한국 본체의 기본 경로도 채운다."""
    from .regional_reference import reference_file

    html = "www/included_html"
    root = romfs / html
    painter = korean_painter()
    out: dict[str, bytes] = {}
    offline = root / "offline_mode/OFFLINE_US/en"
    image = Image.open(offline / "offline_mode.gif")
    offline_text = (
        Text((54, 78, 267, 99), ["닌텐도 존 검색"], 16, NAVY),
        Text((92, 145, 255, 162), ["닌텐도 존이란?"], 13, NAVY, erase="row"),
        Text((79, 190, 275, 208), ["HOME 메뉴로 돌아가기"], 13, NAVY, erase="grid"),
    )
    offline_files = {name: (offline / name).read_bytes() for name in ("offline_mode.html", "offline_mode_top.html")}
    offline_files["offline_mode.gif"] = _save(apply(image, offline_text, painter), "offline_mode.gif", b"")
    for folder in ("OFFLINE_US/en", "OFFLINE_US/ko", "OFFLINE_JP/ko"):
        out.update({f"{html}/offline_mode/{folder}/{name}": data for name, data in offline_files.items()})

    pages = root / "boss_page/BOSS_US"
    headings = (
        Text((44, 8, 283, 29), ["닌텐도 존이란?"], 15, WHITE, erase="row"),
        Text((39, 47, 289, 95), ["닌텐도 존을 이용할 수 있는 곳을 방문하면",
                                "무료 특별 콘텐츠를 즐길 수 있습니다."], 13, GREY, erase="grid"),
        Text((70, 109, 286, 143), ["닌텐도 존에서 할 수 있는 일"], 15, BLUE, erase="grid"),
        Text((12, 165, 298, 187), ["1. 특별 콘텐츠와 혜택"], 14, WHITE, erase="solid"),
        Text((32, 195, 297, 230), ["3D 영상과 게임을 둘러보고 다양한 혜택을", "확인할 수 있습니다."], 12, GREY, erase="solid"),
        Text((11, 462, 294, 482), ["2. 닌텐도 3DS 게임 미리 보기"], 14, WHITE, erase="solid"),
        Text((23, 492, 295, 529), ["게임 화면과 3D 영상을 보고", "체험판도 다운로드할 수 있습니다."], 12, GREY, erase="solid"),
        Text((11, 774, 294, 798), ["3. 인터넷에 연결"], 14, WHITE, erase="solid"),
        Text((17, 805, 303, 858), ["닌텐도 e숍과 인터넷에 접속하거나", "대응 게임의 온라인 플레이와",
                                  "어느새 통신 콘텐츠를 즐길 수 있습니다."], 12, GREY, erase="solid"),
    )
    info = {
        "images/info.jpg": headings,
        "images/info_top_text.jpg": (Text((41, 3, 359, 36), ["여러 장소에서 특별 콘텐츠를 즐겨 보세요!"], 13, BLUE, erase="none"),),
        "images/no_content.gif": (
            Text((6, 8, 315, 31), ["현재 어느새 통신 메시지가 없습니다."], 14, WHITE, erase="row"),
            Text((10, 45, 309, 104), ["닌텐도 존의 새 소식과 특별 콘텐츠는",
                                      "어느새 통신으로 안내됩니다."], 13, GREY, erase="solid"),
            Text((6, 112, 314, 137), ["닌텐도 존 아이콘의 파란 점을 확인해 주세요."], 11, BLUE, erase="solid"),
        ),
    }
    data = {name: (pages / "en" / name).read_bytes()
            for name in ("info.html", "info_top.html", "news.html", "news_top.html")}
    for name, specs in info.items():
        source = pages / "en" / name
        image = Image.open(source)
        if name == "images/info_top_text.jpg":
            image = image.convert("RGB")
            tile = image.crop((12, 0, 24, image.height))
            for x in range(36, 360, GRID):
                image.paste(tile, (x, 0))
        data[name] = _save(apply(image, specs, painter), name, source.read_bytes())
    shared = (pages / "shared_images/info_top.jpg").read_bytes()
    for region, language in (("BOSS_US", "en"), ("BOSS_US", "ko"), ("BOSS_JP", "ja")):
        out.update({f"{html}/boss_page/{region}/{language}/{name}": contents for name, contents in data.items()})
        out[f"{html}/boss_page/{region}/shared_images/info_top.jpg"] = shared

    banner = f"{html}/3dbanner_US.nwcla"
    out[banner] = reference_file("nintendo-zone-usa", "romfs", BANNER)
    return out
