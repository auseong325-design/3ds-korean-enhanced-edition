"""빌드 결과(workspace/build/dist/sd)를 SD 카드에 안전하게 올리고 되돌린다.

원칙
- SD에 올린 파일은 타이틀 폴더마다 `.k3ee-manifest.json`에 적어 둔다. 거기 적힌 파일만 우리 것이다.
- 다른 프로젝트·사용자가 둔 `code.ips`는 지우지 않는다. 처음 만났을 때 `code.ips.before-k3ee`로 보관하고, 그것과 우리 IPS를
  병합한 결과를 `code.ips`로 쓴다. 같은 바이트를 다르게 고치면 그 타이틀은 건너뛰고 알린다.
- 우리 것이 아닌 RomFS 파일과 경로가 겹치면 덮어쓰지 않고 알린다(`force`일 때만 PC에 백업한 뒤 덮어쓴다).
- 바꾸거나 지우기 전의 SD 파일은 모두 PC의 백업 폴더에 같은 경로로 복사한다.
- 되돌리기는 매니페스트에 적힌 우리 파일을 지우고 `code.ips.before-k3ee`를 `code.ips`로 되돌린다.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .ips import merge_ips

MANIFEST = ".k3ee-manifest.json"
BASE_SUFFIX = ".before-k3ee"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Report:
    written: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    backed_up: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = []
        for name, items in (("씀", self.written), ("병합", self.merged), ("그대로", self.unchanged),
                            ("지움", self.removed), ("백업", self.backed_up), ("충돌(건너뜀)", self.conflicts)):
            out += [f"  [{name}] {x}" for x in items]
        return out


class Deployer:
    """`dist_titles`(빌드의 luma/titles)를 `sd_titles`(SD의 luma/titles)에 반영한다."""

    def __init__(self, dist_titles: Path, sd_titles: Path, backup_dir: Path, originals: dict[str, Path],
                 *, dry_run: bool = False, force: bool = False):
        self.dist = dist_titles
        self.sd = sd_titles
        self.backup = backup_dir
        self.originals = originals  # 타이틀 ID(Luma 폴더 이름) → 원본 code.bin(IPS 병합용)
        self.dry = dry_run
        self.force = force
        self.report = Report()

    # ── 공통 ─────────────────────────────────────────────
    def _backup(self, path: Path) -> None:
        if not path.exists():
            return
        rel = path.relative_to(self.sd.parent.parent)  # SD 루트 기준
        dst = self.backup / rel
        if not self.dry and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)
        self.report.backed_up.append(str(rel).replace("\\", "/"))

    def _write(self, path: Path, data: bytes) -> bool:
        if path.exists() and path.read_bytes() == data:
            return False
        self._backup(path)
        if not self.dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return True

    def _manifest(self, title_dir: Path) -> dict:
        p = title_dir / MANIFEST
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"files": {}}

    def _save_manifest(self, title_dir: Path, manifest: dict) -> None:
        if self.dry:
            return
        if manifest["files"]:
            title_dir.mkdir(parents=True, exist_ok=True)
            (title_dir / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        elif (title_dir / MANIFEST).exists():
            (title_dir / MANIFEST).unlink()

    # ── 올리기 ───────────────────────────────────────────
    def deploy_title(self, tid: str) -> None:
        src = self.dist / tid
        dst = self.sd / tid
        manifest = self._manifest(dst)
        ours: dict[str, str] = manifest["files"]
        wanted: dict[str, bytes] = {
            p.relative_to(src).as_posix(): p.read_bytes() for p in sorted(src.rglob("*")) if p.is_file()
        }

        # code.ips: 사용자·다른 프로젝트의 IPS가 있으면 보관하고 병합
        if "code.ips" in wanted:
            ours_ips = wanted["code.ips"]
            base_path = dst / ("code.ips" + BASE_SUFFIX)
            cur_path = dst / "code.ips"
            base: bytes | None = base_path.read_bytes() if base_path.exists() else None
            if base is None and cur_path.exists():
                cur = cur_path.read_bytes()
                adopted = "code.ips" in ours and _sha(cur) == ours["code.ips"]
                if not adopted and cur != ours_ips:
                    base = cur  # 우리 것이 아닌 IPS — 보관한다
                    self._backup(cur_path)
                    if not self.dry:
                        base_path.write_bytes(base)
                    self.report.written.append(f"{tid}/code.ips{BASE_SUFFIX} (원래 code.ips 보관)")
            if base is not None:
                try:
                    wanted["code.ips"] = merge_ips(self.originals[tid].read_bytes(), base, ours_ips)
                    self.report.merged.append(f"{tid}/code.ips")
                except (ValueError, KeyError) as exc:
                    self.report.conflicts.append(f"{tid}/code.ips — {exc}")
                    del wanted["code.ips"]

        # 우리 것이 아닌 파일과의 겹침
        for rel in list(wanted):
            path = dst / rel
            if rel == "code.ips" or not path.exists() or rel in ours:
                continue
            if path.read_bytes() == wanted[rel]:
                continue  # 이미 같은 내용(예전에 매니페스트 없이 올린 것) — 우리 것으로 받아들인다
            if not self.force:
                self.report.conflicts.append(f"{tid}/{rel} — 우리 것이 아닌 파일이 있다(--force면 백업 후 덮어씀)")
                del wanted[rel]

        # 쓰기
        for rel, data in wanted.items():
            if self._write(dst / rel, data):
                self.report.written.append(f"{tid}/{rel}")
            else:
                self.report.unchanged.append(f"{tid}/{rel}")
            ours[rel] = _sha(data)

        # 빌드에서 빠진 우리 파일 지우기
        for rel in sorted(set(ours) - set(wanted)):
            path = dst / rel
            if path.exists() and _sha(path.read_bytes()) == ours[rel]:
                self._backup(path)
                if not self.dry:
                    path.unlink()
                self.report.removed.append(f"{tid}/{rel}")
            del ours[rel]
        if not self.dry:
            _prune_empty(dst)
        self._save_manifest(dst, manifest)

    # ── 되돌리기 ─────────────────────────────────────────
    def remove_title(self, tid: str) -> None:
        dst = self.sd / tid
        manifest = self._manifest(dst)
        for rel, digest in sorted(manifest["files"].items()):
            path = dst / rel
            if path.exists():
                if rel == "code.ips" or _sha(path.read_bytes()) == digest:
                    self._backup(path)
                    if not self.dry:
                        path.unlink()
                    self.report.removed.append(f"{tid}/{rel}")
                else:
                    self.report.conflicts.append(f"{tid}/{rel} — 올린 뒤 내용이 바뀌어 남겨 둠")
        base_path = dst / ("code.ips" + BASE_SUFFIX)
        if base_path.exists():
            if not self.dry:
                shutil.move(base_path, dst / "code.ips")
            self.report.written.append(f"{tid}/code.ips (보관해 둔 원래 파일로 되돌림)")
        manifest["files"] = {}
        self._save_manifest(dst, manifest)
        if not self.dry:
            _prune_empty(dst)


def _prune_empty(root: Path) -> None:
    if not root.exists():
        return
    for d in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    if root.exists() and not any(root.iterdir()):
        root.rmdir()
