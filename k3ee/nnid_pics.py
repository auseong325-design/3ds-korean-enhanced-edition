"""NNID 설정 안내 그림(본체 설정 첫 화면)의 한국어판: 원본 그림의 화면 부분만 한국어 본체 설정 화면으로 바꾼다.

원본(미국 영어 images/ndnsetup01_usen.png·ndnsetup02_usen.png)은 본체 설정 아래 화면(320×240)을 0.5625배로 줄여
흰 2화소·회색 1화소 테두리 안(180×135)에 넣고, 가리키는 버튼에 주황 틀(흰·주황 2·흰)과 화살표를 그린 것이다.
한국어 본체 설정의 버튼 자리는 원본과 같다(소유자 실기 스크린숏으로 확인, docs/TESTING.md T69).
그래서 테두리·틀·화살표·투명 부분은 원본 화소를 그대로 두고, 그 안의 화면 화소만 한국어 화면(modules/nnid-settings/source/
mset-menu-kr.png, 소유자 실기 스크린숏)을 같은 배율로 줄인 것으로 바꾼다. 원본 그림은 웹 본문 트리(content: 아카이브)의 것이다.

웹 본문은 한국 본체에서 US_English 페이지(언어 접미사 usen)를 쓰므로 그 이름으로 둔다.
"""

from __future__ import annotations

import io

from PIL import Image, ImageFilter

from .paths import EXTRACTED, ROOT

KOREAN_SCREEN = ROOT / "modules/nnid-settings/source/mset-menu-kr.png"
WEB_IMAGES = "common/0004001B00018002_v9216/romfs/images"
SCALE = 0.5625                              # 320 → 180
CONTENT_X = (3, 183)                        # 화면 부분 [x0, x1)
# 그림별: 화면 위끝(소수: 01은 반 화소 내려 그려져 위아래 회색 줄이 두 줄에 걸쳐 있다), 화면 부분 줄 [y0, y1),
#         주황 틀(주황 2화소의 바깥 사각형 L, T, R, B), 화살표가 화면에 걸치는 줄 범위
LAYOUT = {
    "ndnsetup01_usen.png": {"top": 13.5, "rows": (14, 148), "frame": (8, 6, 177, 37), "arrow_rows": (10, 33)},
    "ndnsetup02_usen.png": {"top": 3.0, "rows": (3, 138), "frame": (91, 20, 177, 72), "arrow_rows": (24, 68)},
}
ARROW_X = 181                               # 화살표 끝(흰 테두리)이 시작하는 칸. 그 오른쪽은 원본 그대로
CORNER = 7                                  # 테두리 둥근 모서리(원본 그대로 두는 칸)


def _keep_original(name: str, x: int, y: int) -> bool:
    """원본 화소를 그대로 둘 자리(테두리·틀·화살표·모서리)인가."""
    lay = LAYOUT[name]
    x0, x1 = CONTENT_X
    y0, y1 = lay["rows"]
    if not (x0 <= x < x1 and y0 <= y < y1):
        return True
    L, T, R, B = lay["frame"]
    in_outer = L - 1 <= x <= R + 1 and T - 1 <= y <= B + 1
    in_hole = L + 3 <= x <= R - 3 and T + 3 <= y <= B - 3
    if in_outer and not in_hole:
        return True
    a0, a1 = lay["arrow_rows"]
    if x >= ARROW_X and a0 <= y <= a1:
        return True
    near_x = x < x0 + CORNER or x >= x1 - CORNER
    near_y = y < y0 + CORNER or y >= y1 - CORNER
    return near_x and near_y


def korean_content(name: str, screen: Image.Image | None = None) -> Image.Image:
    """그림 좌표의 화면 부분(CONTENT_X × rows)을 한국어 화면으로 만든다."""
    screen = (screen or Image.open(KOREAN_SCREEN)).convert("RGB")
    lay = LAYOUT[name]
    x0, x1 = CONTENT_X
    y0, y1 = lay["rows"]
    top = lay["top"]
    box = (0.0, (y0 - top) / SCALE, 320.0, (y1 - top) / SCALE)
    if box[1] < 0 or box[3] > 240:
        raise ValueError(f"{name}: 화면 밖을 읽는다 {box}")
    # 아이콘 자리(언어와 무관)에서 원본과 가장 가까운 축소 필터(BILINEAR 9.7~11.4, LANCZOS 11.1~12.7, 반 화소 어긋나면 16~24).
    # 한글 획이 가늘어 줄이면 흐려지므로 가볍게 또렷하게 한다(글자 화소 수가 원본 영어판과 비슷해진다)
    small = screen.resize((x1 - x0, y1 - y0), Image.BILINEAR, box=box)
    return small.filter(ImageFilter.UnsharpMask(radius=0.8, percent=80, threshold=2))


def korean_picture(name: str, screen: Image.Image | None = None) -> Image.Image:
    original = Image.open(EXTRACTED / WEB_IMAGES / name).convert("RGBA")
    content = korean_content(name, screen)
    out = original.copy()
    x0, _ = CONTENT_X
    y0, _ = LAYOUT[name]["rows"]
    px, src = out.load(), content.load()
    for y in range(out.height):
        for x in range(out.width):
            if not _keep_original(name, x, y) and px[x, y][3] == 255:
                px[x, y] = src[x - x0, y - y0] + (255,)
    return out


def romfs_files(_romfs=None) -> dict[str, bytes]:
    """module.json `generated`의 builder: 웹 본문 트리의 같은 이름 그림을 덮는다."""
    out = {}
    for name in LAYOUT:
        buf = io.BytesIO()
        korean_picture(name).save(buf, format="PNG", optimize=True)
        out[f"images/{name}"] = buf.getvalue()
    return out
