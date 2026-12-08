"""배지 뽑기 센터(설치된 미국판) 한국어화와 BadgeCade(사용자가 따로 설치하는 배지 뽑기 센터 부활 도구)의 공존.
docs/TESTING.md T63 7번.

BadgeCade의 고침 ｢studio-stamp-usa｣는 미국판의 Luma 타이틀 폴더 `romfs/` 아래 region_USA·region_common 두 곳에
`model/CrObSealNew.bch.szs`를 받아 두고, 같은 고침의 코드 패치와 짝으로 쓴다(사용자 SD의 BadgeCade 설정 파일에 적힌 단계).
region_USA 쪽은 이 프로젝트가 ｢NEW｣ 딱지를 한국어로 다시 그린 파일과 경로가 같다.

그쪽 코드와 짝인 파일이므로, 그쪽 파일이 있으면 그것을 그대로 쓰고 우리 파일은 올리지 않는다(양보). 그쪽이 고침을 끄며
파일을 지우면 우리 파일을 다시 둔다. 설치 여부는 우리가 쓰지 않는 region_common 쪽 파일이 있는지로만 본다.
그쪽 파일은 읽거나 패키지에 담지 않는다.
"""

from __future__ import annotations

from pathlib import Path

SEAL = "romfs/region_USA/model/CrObSealNew.bch.szs"
DETECT = "romfs/region_common/model/CrObSealNew.bch.szs"


class StudioStamp:
    """k3ee.deploy.Deployer·본체 도구 패키지(k3ee/package.py의 x·h 줄)의 공존 대상."""

    name = "BadgeCade studio-stamp"

    def __init__(self, original_romfs: Path):
        self.cfg = {"detect": DETECT}
        self.adopt: tuple[str, ...] = ()           # 보관본으로 옮겨 두고 맞춘 파일을 쓰는 경로는 없다
        self.yields: tuple[str, ...] = (SEAL,)     # 그쪽 파일이 있으면 그것을 쓰는 경로

    def active(self, title_dir: Path) -> bool:
        return (title_dir / DETECT).is_file()

    def alternates(self, wanted: dict[str, bytes]) -> list[tuple[str, str | None, bytes]]:
        return []

    def overrides(self, wanted: dict[str, bytes], theirs: dict[str, bytes]) -> tuple[dict[str, bytes], list[str]]:
        return {}, []
