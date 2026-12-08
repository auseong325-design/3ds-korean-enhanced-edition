"""배지 뽑기 센터의 그림 밖 자료를 한국어로 바꾼다: 경품·분류 이름(sharc/pc.sarc)과 게시물 예시(post/*.sarc).

pc.sarc(45MB, 압축 안 된 SARC) 안에는 Yaz0으로 눌린 자료가 종류별로 들어 있다.
  - pc/rt/Pr/*.prb.szs (PRBS, 경품 배지 2,229개): +0xE0부터 0x100바이트짜리 이름 칸 16개(UTF-16LE). 16칸이 모두 같은 영어다.
  - pc/rt/Ca/*.cab.szs (CABS, 분류 47개): +0x68부터 같은 모양의 이름 칸 16개.
  - 그 밖(crb 뽑기판 배경, icb·cib 아이콘, fob·atb 장애물)에는 글자가 없다. 뽑기판 배경은 게임 장면 그림이다.
이름 칸은 모두 한국어로 채운다(게임이 몇째 칸을 읽는지와 관계없이 같게 나오도록 원본과 같은 방식).

게시물 예시(Miiverse 견본 3개)는 일본판 HOME 메뉴 화면 사진이라 아래 단추에 ｢はじめる｣가 적혀 있다(북미판도 그대로).
한국판 HOME 메뉴 표기 ｢시작｣으로 고친다. JPEG은 원본의 양자화 표·색 간격·Exif를 그대로 두고 다시 저장한다.
올린 사람 이름(post.xml, 미국판 ｢Staff｣·일본판 ｢バイト｣)도 ｢직원｣으로 바꾼다(2026-12-07 점검).
"""
from __future__ import annotations

import io
import re
from pathlib import Path

from PIL import Image

from k3ee import sarc
from k3ee.badge_pics import _row_fill, _ui_text

SLOTS, SLOT_SIZE = 16, 0x100
PRIZE_NAMES_AT, CATEGORY_NAMES_AT = 0xE0, 0x68

# 시리즈 이름. 국내에 정식 발매된 것은 그 이름, 나머지는 한국닌텐도의 다른 자료 표기나 원제를 따른다.
SERIES = {
    "Animal Crossing": "동물의 숲",
    "Animal Crossing: New Leaf": "튀어나와요 동물의 숲",
    "Animal Crossing: New Leaf Characters": "튀어나와요 동물의 숲 캐릭터",
    "Animal Crossing: New Leaf Characters 2": "튀어나와요 동물의 숲 캐릭터 2",
    "Animal Crossing: New Leaf Items": "튀어나와요 동물의 숲 아이템",
    "Animal Crossing: New Leaf Items 2": "튀어나와요 동물의 숲 아이템 2",
    "Animal Crossing: Happy Home Designer": "동물의 숲 해피 홈 디자이너",
    "Animal Crossing: amiibo Festival": "동물의 숲 amiibo 페스티벌",
    "BOXBOY!": "BOXBOY!",
    "Cat Mario": "고양이 마리오",
    "Fire Emblem": "파이어 엠블렘",
    "Kirby": "별의 커비",
    "Kirby: Triple Deluxe": "별의 커비 트리플 디럭스",
    "Kirby Keychain Series": "커비 열쇠고리 시리즈",
    "Kirby Keychain Series 1": "커비 열쇠고리 시리즈 1",
    "Kirby Keychain Series 2": "커비 열쇠고리 시리즈 2",
    "Kirby Keychain Series 3": "커비 열쇠고리 시리즈 3",
    "Mario & Friends": "마리오와 친구들",
    "Mario Kart 8": "마리오 카트 8",
    "Mario Party": "마리오 파티",
    "Mario vs. Donkey Kong": "마리오 vs. 동키콩",
    "NES Remix": "NES Remix",
    "Nikki & Friends": "니키와 친구들",
    "Nintendo Badge Arcade": "배지 뽑기 센터",
    "Pikmin": "피크민",
    "Pixel Collection": "도트 컬렉션",
    "Pokémon": "포켓몬스터",
    "Pokémon - Kanto Region\r\n(National Pokédex No.001～)": "포켓몬스터 - 관동지방\r\n(전국도감 No.001~)",
    "Pokémon - Johto Region\r\n(National Pokédex No.152～)": "포켓몬스터 - 성도지방\r\n(전국도감 No.152~)",
    "Pokémon - Hoenn Region\r\n(National Pokédex No.252～)": "포켓몬스터 - 호연지방\r\n(전국도감 No.252~)",
    "Pokémon - Sinnoh Region\r\n(National Pokédex No.387～)": "포켓몬스터 - 신오지방\r\n(전국도감 No.387~)",
    "Pokémon - Unova Region\r\n(National Pokédex No.494～)": "포켓몬스터 - 하나지방\r\n(전국도감 No.494~)",
    "Pokémon - Kalos Region\r\n(National Pokédex No.650～)": "포켓몬스터 - 칼로스지방\r\n(전국도감 No.650~)",
    "Pushmo": "Pushmo",
    "Pushmo Series": "Pushmo 시리즈",
    "Rhythm Heaven": "리듬 세상",
    "Splatoon": "스플래툰",
    "Super Mario Bros.": "슈퍼 마리오브라더스",
    "Super Mario Maker": "슈퍼 마리오 메이커",
    "The Legend of Zelda": "젤다의 전설",
    "The Legend of Zelda: A Link Between\r\nWorlds": "젤다의 전설 신들의 트라이포스 2",
    "The Legend of Zelda: Majora's Mask": "젤다의 전설 무쥬라의 가면",
    "The Legend of Zelda: Majora's Mask 3D": "젤다의 전설 무쥬라의 가면 3D",
    "The Legend of Zelda: Tri Force Heroes": "젤다의 전설 트라이포스 삼총사",
    "The Legend of Zelda: Wind Waker HD": "젤다의 전설 바람의 지휘봉 HD",
    "Tomodachi Life": "친구모아 아파트",
    "WarioWare": "메이드 인 와리오",
    "Yoshi's Woolly World": "요시 울리 월드",
}


def category_name(english: str) -> str:
    return SERIES[english]


def prize_name(english: str) -> str:
    """｢<시리즈> badge｣ → ｢<시리즈> 배지｣. 원본이 줄을 바꿔 ｢badge｣를 따로 쓴 긴 이름은 한국어도 같은 자리에서 바꾼다."""
    for tail in ("\r\nbadge", " badge"):
        if english.endswith(tail):
            return SERIES[english[:-len(tail)]] + tail.replace("badge", "배지")
    raise KeyError(english)


def _slot(data, at: int, index: int) -> str:
    start = at + index * SLOT_SIZE
    return bytes(data[start:start + SLOT_SIZE]).decode("utf-16-le").split("\0")[0]


def _rename(packed: bytes, at: int, translate) -> bytes:
    """Yaz0으로 눌린 PRBS·CABS의 이름 칸 16개를 번역으로 채운다. 앞부분만 다시 압축한다."""
    def edit(head: bytearray):
        for i in range(SLOTS):
            raw = translate(_slot(head, at, i)).encode("utf-16-le")
            if len(raw) > SLOT_SIZE - 2:
                raise ValueError("이름이 칸보다 길다")
            start = at + i * SLOT_SIZE
            head[start:start + SLOT_SIZE] = raw + bytes(SLOT_SIZE - len(raw))
    return sarc.yaz0_patch_head(packed, at + SLOTS * SLOT_SIZE, edit)


def localize_prize_collection(region_dir: Path) -> dict:
    """sharc/pc.sarc의 경품·분류 이름을 한국어로. 바꾼 개수를 돌려준다."""
    path = region_dir / "sharc" / "pc.sarc"
    raw = path.read_bytes()
    files, count = sarc.read(raw), {"prize": 0, "category": 0}
    for name, packed in list(files.items()):
        if name.endswith(".prb.szs"):
            files[name] = _rename(bytes(packed), PRIZE_NAMES_AT, prize_name)
            count["prize"] += 1
        elif name.endswith(".cab.szs"):
            files[name] = _rename(bytes(packed), CATEGORY_NAMES_AT, category_name)
            count["category"] += 1
    # 이 묶음은 모든 파일이 0x80 정렬이다. 자리로 정렬을 짐작하는 sarc.replace 대신 원본 배치 규칙 그대로 다시 쓴다.
    path.write_bytes(sarc.write(files, **sarc.layout(raw)))
    return count


# ── 게시물 예시 ─────────────────────────────────────────────────────────────
START_BOX = (118, 215, 202, 239)       # ｢はじめる｣가 적힌 자리(320×240 화면 사진 기준)
START_CENTER = (160, 228)


def start_label(jpeg: bytes) -> bytes:
    """HOME 메뉴 화면 사진의 ｢はじめる｣ 단추 글자를 ｢시작｣으로. 글자색은 원본 글자에서 가장 바탕과 다른 색을 쓴다."""
    src = Image.open(io.BytesIO(jpeg))
    src.load()
    if src.size != (320, 240):
        raise ValueError("화면 사진 크기가 다르다")
    work = src.convert("RGBA")
    px = work.load()
    sample_x = START_BOX[0] - 8
    ink, far = None, -1
    for y in range(START_BOX[1] + 4, START_BOX[3] - 3):
        base = px[sample_x, y]
        for x in range(START_BOX[0], START_BOX[2]):
            d = sum(abs(a - b) for a, b in zip(px[x, y][:3], base[:3]))
            if d > far:
                far, ink = d, px[x, y][:3]
    _row_fill(work, START_BOX, sample_x)
    _ui_text(work, START_CENTER, ["시작"], 16, ink=ink)
    src.paste(work.convert("RGB").crop(START_BOX), START_BOX[:2])
    out = io.BytesIO()
    src.save(out, "JPEG", quality="keep", subsampling="keep", exif=src.info.get("exif", b""))
    return _arrange_like(out.getvalue(), jpeg)


def _segments(data: bytes):
    """SOS 앞까지의 (표지, 내용) 목록과 SOS부터의 나머지."""
    found, pos = [], 2
    while data[pos] == 0xFF and data[pos + 1] != 0xDA:
        size = int.from_bytes(data[pos + 2:pos + 4], "big")
        found.append((data[pos + 1], data[pos + 4:pos + 2 + size]))
        pos += 2 + size
    return found, data[pos:]


def jpeg_markers(data: bytes) -> list[int]:
    """SOS 앞까지의 구획 표지 목록(구조 비교용)."""
    return [m for m, _ in _segments(data)[0]]


def _arrange_like(data: bytes, original: bytes) -> bytes:
    """구획을 원본과 같은 차례·묶음으로 다시 놓는다(본체가 만든 사진은 Exif, SOF, 양자화 표 한 구획, 허프만 표 한 구획 차례).
    표를 한 구획에 여럿 담는 것은 규격이 허용한다. 원본에 없는 종류의 구획(JFIF)은 뺀다."""
    grouped: dict[int, list[bytes]] = {}
    segments, rest = _segments(data)
    for marker, body in segments:
        grouped.setdefault(marker, []).append(body)
    out = bytearray(b"\xff\xd8")
    for marker in dict.fromkeys(jpeg_markers(original)):
        body = b"".join(grouped.get(marker, []))
        if body:
            out += bytes((0xFF, marker)) + (len(body) + 2).to_bytes(2, "big") + body
    return bytes(out) + rest


# 게시물 예시의 올린 사람 이름(post.xml <Name>): 미국판 ｢Staff｣, 일본판 ｢バイト｣(아르바이트). 게시판에 이름으로 나온다.
POST_NAME = "직원"


def localize_post(raw: bytes) -> bytes:
    """게시물 예시 한 묶음: 사진의 ｢はじめる｣ 단추와 올린 사람 이름."""
    files = sarc.read(raw)
    xml = bytes(files["post.xml"]).decode("utf-8")
    named = re.sub(r"<Name>[^<]*</Name>", f"<Name>{POST_NAME}</Name>", xml, count=1)
    if named == xml and f"<Name>{POST_NAME}</Name>" not in xml:
        raise ValueError("게시물 예시에 이름 칸이 없다")
    return sarc.replace(raw, {"Image.jpg": start_label(bytes(files["Image.jpg"])), "post.xml": named.encode("utf-8")})


def localize_posts(region_dir: Path) -> list[str]:
    done = []
    for path in sorted((region_dir / "post").glob("*.sarc")):
        path.write_bytes(localize_post(path.read_bytes()))
        done.append(path.name)
    return done
