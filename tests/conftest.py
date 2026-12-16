"""여러 테스트 파일과 병렬 작업자(pytest-xdist)가 함께 쓰는 것.

패키지 빌드(한 번에 수십 초)와 시험용 호스트 빌드는 이번 실행에서 한 번만 한다. 작업자 여럿이 동시에 찾으면
하나가 만들고 나머지는 기다렸다가 같은 결과를 쓴다. 테스트는 이것들을 읽기만 한다(고칠 것은 자기 tmp_path에 복사한다).

    빠른 전체 실행:  .venv\\Scripts\\python.exe -m pytest -q -n 12 --dist worksteal tests
    C 관리 앱 시험 빼고: 위에 -m "not c_manager" (C 관리 앱은 더 개발하지 않는다, AGENTS 4절. 기본 실행에는 그대로 든다)
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Callable

import pytest
from filelock import FileLock

from k3ee.package import build_package
from k3ee.paths import DUMPS, EXTRACTED

# C 관리 앱(개발 흔적으로 남긴 앱)을 빌드해 돌리는 시험. 깨지면 C 앱을 고치지 않고 그 시험을 건너뛰게 한다(AGENTS 4절)
C_MANAGER_FILES = {"test_manager_core.py", "test_manager_cia.py"}
C_MANAGER_TESTS = {"test_same_files_as_the_c_manager"}


def pytest_configure(config):
    config.addinivalue_line("markers", "c_manager: C 관리 앱(apps/k3ee-manager)을 빌드해 돌리는 시험")


def pytest_collection_modifyitems(config, items):
    for item in items:
        if item.path.name in C_MANAGER_FILES or item.originalname in C_MANAGER_TESTS:
            item.add_marker(pytest.mark.c_manager)


@pytest.fixture(scope="session")
def shared_dir(request, tmp_path_factory) -> Path:
    """이번 실행의 작업자들이 함께 쓰는 폴더. 작업자 없이 돌면 이번 실행의 임시 폴더."""
    base = tmp_path_factory.getbasetemp()
    return base.parent if hasattr(request.config, "workerinput") else base


@pytest.fixture(scope="session")
def once(shared_dir) -> Callable[[str, Callable[[Path], Any]], tuple[Path, Any]]:
    """`once(이름, 만들기)`: `만들기(빈 폴더)`를 이번 실행에서 한 번만 부르고 (폴더, 만들기가 돌려준 값)을 준다.

    돌려준 값은 JSON으로 남겨 다른 작업자에게 건넨다. 만들다 실패(건너뜀 포함)하면 다음에 찾는 쪽이 처음부터 다시 만든다.
    """
    root = shared_dir / "once"
    root.mkdir(exist_ok=True)

    def get(name: str, make: Callable[[Path], Any]) -> tuple[Path, Any]:
        folder, done = root / name, root / f"{name}.done.json"
        with FileLock(str(root / f"{name}.lock")):
            if not done.exists():
                if folder.exists():
                    shutil.rmtree(folder)
                folder.mkdir()
                done.write_text(json.dumps({"value": make(folder)}, ensure_ascii=False, default=str), encoding="utf-8")
            return folder, json.loads(done.read_text(encoding="utf-8"))["value"]

    return get


def _need_workspace() -> None:
    if not EXTRACTED.is_dir() or not (DUMPS / "nus").is_dir():
        pytest.skip("workspace(풀어 둔 원본·CDN 덤프) 없음")


@pytest.fixture(scope="session")
def stock_package(once) -> tuple[Path, dict]:
    """설치본 관리 앱의 패키지(`build_package(stamp="test")`)와 요약."""
    _need_workspace()
    folder, summary = once("package", lambda d: build_package(d / "pkg", stamp="test"))
    return folder / "pkg", summary


@pytest.fixture(scope="session")
def release_package(once) -> Path:
    """배포용 패키지(`release=True`)."""
    _need_workspace()
    folder, _ = once("release", lambda d: build_package(d / "pkg", stamp="test", release=True))
    return folder / "pkg"


@pytest.fixture(scope="session")
def tool_package(once) -> Path:
    """본체 도구의 패키지(`tool=True`)."""
    _need_workspace()
    folder, _ = once("tool", lambda d: build_package(d / "pkg", stamp="test", tool=True))
    return folder / "pkg"


@pytest.fixture(scope="session")
def tool_files(once, tool_package) -> Path:
    """색인에 명시한 모든 일반 파일을 SD에 설치될 경로별로 펼친다. D는 설치본이 필요하므로 별도 검사한다."""
    def unpack(folder):
        originals = {}
        for line in (tool_package / "index.txt").read_text(encoding="utf-8").splitlines():
            if line.startswith("M "):
                module = line.split()[1]
            if line.startswith(("F ", "J ")):
                kind, size, sha, rel = line.split(" ", 3)
                if kind == "F":
                    originals[sha] = tool_package / "files" / module / rel
                data = originals[sha].read_bytes()
                assert len(data) == int(size) and hashlib.sha256(data).hexdigest() == sha
                path = folder / module / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                assert not path.exists()
                path.write_bytes(data)

    folder, _ = once("tool-files", unpack)
    return folder
