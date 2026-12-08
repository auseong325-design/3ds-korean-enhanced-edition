"""전자 설명서 뷰어용 한국어 본문과 순정 그림을 묶는다."""

from __future__ import annotations

from pathlib import Path

from . import flipnote_manual, group2_manual, home_manual, mario_photo_manual, mset_manual, plaza_manual, swapdoodle_manual
from .manual import FontMetrics
from .pokedex_manual import build as pokedex_manual
from .titles import lookup


def build_files(_viewer_romfs: Path) -> dict[str, bytes]:
    font = FontMetrics(plaza_manual.korean_font())
    home = ("HOME Menu manual (New 3DS)", "kor", "app")
    mset = (mset_manual.NAME, "kor", "app")
    plaza = (plaza_manual.PLAZA, "kor", "app")
    flipnote = ("Flipnote Studio 3D",)
    badge = ("Nintendo Badge Arcade",)
    eshop = "eshop-app"
    manuals = [
        # 그림까지 한국어인 빌드(pictures.json의 새 그림·정발 한국판 그림). text_only 빌드는 새 쪽에 일본판 사진이 남는다(2026-12-07 촬영에서 봄)
        ((home,), home_manual.build()[0]),
        ((mset,), mset_manual.build()[0]),
        ((plaza,), plaza_manual.build()[0]),
        ((flipnote + ("usa", eshop), flipnote + ("jpn", eshop)), flipnote_manual.build(font)[0]),
        ((("Swapdoodle (イラスト交換日記)", "jpn", eshop), ("Swapdoodle", "usa", eshop)), swapdoodle_manual.build(font)[0]),
        ((("Photos with Mario", "usa", eshop), ("Photos with Mario (いっしょにフォト スーパーマリオ)", "jpn", eshop)),
         mario_photo_manual.build(font)[0]),
        ((("Photos with Animal Crossing", "jpn", eshop),), group2_manual.build(group2_manual.SPECS["animal-photo"], font)[0]),
        ((("Photos with Pikmin", "jpn", eshop),), group2_manual.build(group2_manual.SPECS["pikmin-photo"], font)[0]),
        ((("Pokédex 3D Pro", "jpn", eshop),), pokedex_manual(font)[0]),
        ((("Nintendo Video (ニンテンドービデオ)", "jpn", eshop), ("Nintendo Video", "usa", eshop)),
         group2_manual.build(group2_manual.SPECS["nintendo-video"], font)[0]),
        ((("Itsunoma TV (いつの間にテレビ)", "jpn", eshop),), group2_manual.build(group2_manual.SPECS["itsunoma-tv"], font)[0]),
        ((badge + ("usa", eshop),), group2_manual.build(group2_manual.SPECS["badge-arcade"], font)[0]),
        ((badge + ("jpn", eshop),), group2_manual.build(group2_manual.SPECS["badge-arcade-jpn"], font)[0]),
        ((("Nintendo Anime Channel", "eur", eshop),), group2_manual.build(group2_manual.SPECS["anime-channel"], font)[0]),
    ]
    paths = {}
    for titles, data in manuals:
        for ref in titles:
            title = lookup(*ref)
            filename = f"k3/{title[-8:].upper()}"
            if filename in paths:
                raise ValueError(f"설명서 경로가 겹칩니다. {title}")
            paths[filename] = data
    return paths
