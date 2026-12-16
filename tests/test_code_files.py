"""코드가 우리 교체 파일을 읽는 앱과, 이 도구가 설치한 소프트가 열리는 데 필요한 언어 파일(docs/TESTING.md T65).

- module.json `code_needs_files` → 본체 도구 패키지의 `f *` 줄: 코드만 있고 그 파일이 빠진 상태를 손볼 것으로 알린다
  (켤 때 파일을 먼저 올리는 차례는 romfs 진입 조각이 없는 모든 앱에 같다).
- module.json `launch_files` → `g <경로>` 줄: 기능을 꺼도 그 소프트가 설치돼 있는 동안 남긴다(도구는 설치한 소프트를 지우지 않는다).
"""

from pathlib import Path

from k3ee.build import BuildError, find_extracted, module_meta

ROOT = Path(__file__).resolve().parents[1]

NEEDS_FILES = {"olv", "nnid-settings", "badge-arcade"}
LAUNCH_FILES = {
    "olv": ["romfs/message/KR_Hangeul/cave.msbt"],
    "nnid-settings": ["romfs/message/KR_Hangeul/cave.msbt"],
    "solv3": ["romfs/message/KR_Hangeul/message.msbt.lz", "romfs/message/KR_Hangeul/RI.mstl.lz"],
    "mcopy": ["romfs/message_KR_LZ.bin", "romfs/font/Hud_KR.bcfnt", "romfs/font/Hud_JP.bcfnt"],
}
# 코드가 새 파일을 읽지만 없을 때 순정 동작으로 돌아가는 모듈(그 까닭)
FALLS_BACK = {
    "home-menu": "k3ee/mset-banner.bin이 없으면 순정 ExeFS의 배너를 쓴다",
    "badge-arcade-installed": "k3ee/badge-dialogue.bin이 없으면 순정 대사를 쓴다",
}


def _blocks(package: Path) -> dict[str, list[str]]:
    blocks: dict[str, list[str]] = {}
    current = None
    for line in (package / "index.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("M "):
            current = line.split(" ")[1]
            blocks[current] = []
        elif line[:1] in ("E", "C"):
            current = None
        elif current:
            blocks[current].append(line)
    return blocks


def _flagged() -> set[str]:
    return {path.parent.name for path in (ROOT / "modules").glob("*/module.json") if module_meta(path.parent).get("code_needs_files")}


def test_tool_package_marks_code_that_reads_our_files_and_files_installed_applets_need(tool_package):
    blocks = _blocks(tool_package)
    # 미국판 배지 뽑기 센터의 KRko 모듈은 본체 도구 패키지에 없다(도구는 설치본용 badge-arcade-installed를 쓴다)
    assert _flagged() == NEEDS_FILES
    assert {name for name, block in blocks.items() if "f *" in block} == NEEDS_FILES & blocks.keys()
    kept = {name: [line[2:] for line in block if line.startswith("g ")] for name, block in blocks.items()}
    assert {name: paths for name, paths in kept.items() if paths} == LAUNCH_FILES
    for name, paths in LAUNCH_FILES.items():
        shipped = {line.split(" ")[3] for line in blocks[name] if line.startswith(("F ", "J "))}
        assert set(paths) <= shipped, name
        assert not any(line.startswith("r ") for line in blocks[name]), name


def test_every_module_whose_code_reads_a_new_file_says_so(tool_package):
    """패치 코드가 순정 romfs에 없는 우리 파일의 이름을 부르면 `code_needs_files`이거나, 없을 때 순정 동작으로 돌아가야 한다."""
    blocks = _blocks(tool_package)
    found = set()
    for name, block in blocks.items():
        module_dir = ROOT / "modules" / name
        meta = module_meta(module_dir)
        sources = {(module_dir / meta["code_patch"]).resolve()} if meta.get("code_patch") else set()
        sources |= set((module_dir / "patch").glob("*.s")) if (module_dir / "patch").is_dir() else set()
        text = "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in sources if path.exists())
        if not text:
            continue
        try:
            stock = find_extracted(meta["title_id"], meta["version"]) / "romfs"
        except BuildError:
            stock = None
        shipped = [line.split(" ")[3] for line in block if line.startswith(("F ", "J ")) and line.split(" ")[3].startswith("romfs/")]
        new = [Path(rel[len("romfs/"):]) for rel in shipped if stock is None or not (stock / rel[len("romfs/"):]).exists()]
        if any(path.name in text or path.stem in text for path in new):
            found.add(name)
    assert found - FALLS_BACK.keys() == NEEDS_FILES & blocks.keys(), found
