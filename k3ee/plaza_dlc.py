"""정발 한국판 DLC의 한국 전용 그림을 후기판 DLC 파일에 합친다.

정발 v0 DLC에는 엇갈림 배틀에만 region_kor 파일 10개가 있다. 병사·장수·왕 텍스처와 UI 그림을
한국풍으로 바꾼 것이다. 후기판 일본·미국 DLC에는 이 폴더가 없고 region_common 파일이 더 새
버전이므로, 후기판 region_common 파일을 기반으로 같은 이름·규격의 텍스처만 한국판으로 바꾼다.

- 모델(.bcres): 같은 이름·크기·형식의 이미지 텍스처 데이터를 덮어쓴다.
- 레이아웃(.arc 안의 .bclim): 같은 크기의 그림 파일을 바꾼다. 레이아웃·애니메이션(.bclyt,
  .bclan)은 후기판 것을 둔다(정발의 finish 연출은 후기 코드가 모르는 한국 전용 표시를 쓴다).
"""
from __future__ import annotations

from pathlib import Path

from k3ee import cgfx, gfa
from k3ee.darc import read_darc, replace_in_darc


def _hybrid_member(name: str, late: bytes, korean: bytes, report: list[str]) -> bytes:
    if late == korean:
        return late
    if name.endswith(".bcres"):
        merged, changed = cgfx.replace_textures(late, korean)
        report += [f"{name}:{t}" for t in changed]
        return merged
    if name.endswith(".arc"):
        late_files, korean_files = read_darc(late), read_darc(korean)
        swap = {path: data for path, data in korean_files.items()
                if path.endswith(".bclim") and path in late_files and late_files[path] != data
                and len(late_files[path]) == len(data)}
        report += [f"{name}:{p}" for p in sorted(swap)]
        return replace_in_darc(late, swap) if swap else late
    return late


def _korean_assets(korean_romfs: Path):
    """정발 RomFS에서 region_kor 파일이 region_common 짝과 다른 그림만 모은다.

    돌려주는 값: (텍스처 이름 → (한국판, 공통판) 이미지 바이트, .arc 안 경로 → (한국판, 공통판)).
    """
    textures, images = {}, {}
    for korean_path in sorted((korean_romfs / "region_kor/common").rglob("*.gfa")):
        common_path = korean_romfs / "region_common" / korean_path.relative_to(korean_romfs / "region_kor/common")
        if not common_path.exists():
            continue
        common = {name: data for name, _, data in gfa.read(common_path.read_bytes())}
        for name, _, data in gfa.read(korean_path.read_bytes()):
            other = common.get(name)
            if other is None or other == data:
                continue
            if name.endswith(".bcres"):
                mine, theirs = cgfx.textures(data), cgfx.textures(other)
                for tex, (w, h, fmt, at, size) in mine.items():
                    if tex in theirs and theirs[tex][:3] == (w, h, fmt):
                        o = theirs[tex]
                        if data[at:at + size] != other[o[3]:o[3] + o[4]]:
                            textures[tex] = (data[at:at + size], other[o[3]:o[3] + o[4]])
            elif name.endswith(".arc"):
                mine, theirs = read_darc(data), read_darc(other)
                for path, content in mine.items():
                    if path.endswith(".bclim") and path in theirs and theirs[path] != content:
                        images[path] = (content, theirs[path])
    return textures, images


def korean_update_files(late_romfs: Path, korean_romfs: Path) -> tuple[dict[str, bytes], list[str]]:
    """정발 업데이트의 한국 전용 그림을 후기판 region_common 파일에 옮긴다.

    정발 v9 업데이트의 region_kor는 레이아웃(main.gfa)과 건물(build.gfa) 두 파일이고, 공통판과
    다른 것은 엇갈림 배틀 아이콘뿐이다(관문 모델의 icon_mgBtl_icon_color/mask, 게임 목록의
    gameicon_64x64_03). 후기판은 파일 구성이 바뀌어(아이콘은 obj/build/game/btl.gfa,
    layout/common.gfa로 이동) 정발 파일을 그대로 쓸 수 없다. 그래서 후기판 공통 파일에서
    정발 공통판과 같은 그림을 찾아 한국판 그림으로 바꾼다. 같은 그림이 아니면 건드리지 않는다.
    """
    textures, images = _korean_assets(korean_romfs)
    result, report = {}, []
    for path in sorted((late_romfs / "region_common").rglob("*.gfa")):
        raw = path.read_bytes()
        try:
            entries = gfa.read(raw)
        except ValueError:
            continue
        changed = False
        new_entries = []
        for name, name_hash, data in entries:
            if name.endswith(".bcres") and textures:
                out = bytearray(data)
                for tex, (w, h, fmt, at, size) in cgfx.textures(data).items():
                    if tex in textures and data[at:at + size] == textures[tex][1]:
                        out[at:at + size] = textures[tex][0]
                        report.append(f"{path.relative_to(late_romfs).as_posix()}:{name}:{tex}")
                if out != data:
                    data, changed = bytes(out), True
            elif name.endswith(".arc") and images:
                files = read_darc(data)
                swap = {p: images[p][0] for p, content in files.items() if p in images and content == images[p][1]}
                if swap:
                    data, changed = replace_in_darc(data, swap), True
                    report += [f"{path.relative_to(late_romfs).as_posix()}:{name}:{p}" for p in sorted(swap)]
            new_entries.append((name, name_hash, data))
        if changed:
            result[path.relative_to(late_romfs).as_posix()] = gfa.write(raw, new_entries)
    found = {r.rsplit(":", 1)[1] for r in report}
    missing = sorted((set(textures) | set(images)) - found)
    if missing:
        raise ValueError(f"후기판에서 짝을 찾지 못한 한국 그림: {missing}")
    return result, report


def korean_region_files(late_romfs: Path, korean_romfs: Path) -> tuple[dict[str, bytes], list[str]]:
    """region_kor 파일마다 후기판 region_common 짝에 한국 그림을 합친 새 내용을 만든다.

    돌려주는 경로는 region_common 쪽(후기 DLC가 실제로 읽는 파일)이다.
    """
    result, report = {}, []
    for korean_path in sorted((korean_romfs / "region_kor/common").rglob("*.gfa")):
        rel = korean_path.relative_to(korean_romfs / "region_kor/common")
        late_path = late_romfs / "region_common" / rel
        if not late_path.exists():
            report.append(f"짝 없음: {rel.as_posix()}")
            continue
        late_raw = late_path.read_bytes()
        late_entries = gfa.read(late_raw)
        korean_entries = {name: data for name, _, data in gfa.read(korean_path.read_bytes())}
        before = len(report)
        entries = [(name, name_hash,
                    _hybrid_member(name, data, korean_entries[name], report) if name in korean_entries else data)
                   for name, name_hash, data in late_entries]
        if len(report) > before:
            result[f"region_common/{rel.as_posix()}"] = gfa.write(late_raw, entries)
    return result, report
