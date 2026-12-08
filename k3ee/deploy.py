"""빌드 결과(workspace/build/dist/sd)를 SD 카드에 안전하게 올리고 되돌린다.

원칙
- SD에 올린 파일은 타이틀 폴더마다 `.k3ee-manifest.json`에 적어 둔다. 거기 적힌 파일만 우리 것이다.
- 다른 프로젝트·사용자가 둔 `code.ips`는 지우지 않는다. 처음 만났을 때 `code.ips.before-k3ee`로 보관하고, 그것과 우리 IPS를
  병합한 결과를 `code.ips`로 쓴다. 같은 바이트를 다르게 고치면 그 타이틀은 건너뛰고 알린다.
- 우리 것이 아닌 RomFS 파일과 경로가 겹치면 덮어쓰지 않고 알린다(`force`일 때만 PC에 백업한 뒤 덮어쓴다).
- 바꾸거나 지우기 전의 SD 파일은 모두 PC의 백업 폴더에 같은 경로로 복사한다.
- 되돌리기는 매니페스트에 적힌 우리 파일을 지우고 `code.ips.before-k3ee`를 `code.ips`로 되돌린다.
- 병합한 뒤 다른 프로젝트가 `code.ips`를 새로 쓰면(업데이트) 그 파일을 새 보관본으로 삼아 다시 합치고, 지웠으면(제거)
  보관본을 되살리지 않고 치운다. 본체의 관리 앱(apps/k3ee-manager/source/core/luma.c)도 같은 규칙으로 같은 매니페스트를 쓴다.
- 공존 대상(companion, 예: k3ee.zone_compat.SatellaZone)이 SD에 설치돼 있으면 그에 맞춘 파일로 바꿔 쓴다. 그쪽 파일이
  우리 경로(`adopt`)에 있으면 충돌로 보지 않고 `<경로>.before-k3ee`로 보관한 뒤 병합본을 쓰며, 다시 설치·업데이트해
  덮이면 새 파일을 보관본으로 삼는다. 되돌리기는 code.ips와 같은 규칙으로 보관본을 돌려놓는다.
- `romfs_needs_code`에 든 타이틀(순정 코드로는 Luma가 LayeredFS를 걸지 못해 우리 code.ips가 있어야 하는 것, 예: 전자 설명서 뷰어)은
  `romfs` 폴더를 code.ips 없이 두지 않는다: code.ips를 넣지 못하면 RomFS 파일도 올리지 않고, 되돌릴 때 code.ips는 맨 나중에 빼며
  romfs 폴더에 우리 것이 아닌 파일이 남으면 code.ips를 남긴다(그 상태로 앱을 열면 Luma 로더가 멈춘다. docs/TESTING.md T64).
- 그 밖의 타이틀은 거꾸로: 교체 파일을 먼저 쓰고 code.ips를 나중에, 되돌릴 때는 code.ips를 먼저 뺀다. 코드가 우리 교체 파일을
  읽는 앱(미버스·NNID 설정의 글꼴, 배지 뽑기 센터의 KRko)에 도중에 멈춰 코드만 남지 않게 한다(docs/TESTING.md T65).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .ips import apply_ips, merge_ips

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
    notes: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = []
        for name, items in (("씀", self.written), ("병합", self.merged), ("그대로", self.unchanged),
                            ("지움", self.removed), ("백업", self.backed_up), ("알림", self.notes),
                            ("충돌(건너뜀)", self.conflicts)):
            out += [f"  [{name}] {x}" for x in items]
        return out


class Deployer:
    """`dist_titles`(빌드의 luma/titles)를 `sd_titles`(SD의 luma/titles)에 반영한다."""

    def __init__(self, dist_titles: Path, sd_titles: Path, backup_dir: Path, originals: dict[str, Path],
                 *, dry_run: bool = False, force: bool = False, companions: dict[str, list] | None = None,
                 romfs_needs_code: set[str] | None = None):
        self.dist = dist_titles
        self.sd = sd_titles
        self.backup = backup_dir
        self.originals = originals  # 타이틀 ID(Luma 폴더 이름) → 원본 code.bin(IPS 병합용)
        self.dry = dry_run
        self.force = force
        # 타이틀 ID → 공존 대상들. 각각 name, adopt(경로들), active(SD 타이틀 폴더), overrides(wanted, theirs)를 갖는다
        self.companions = companions or {}
        # 우리 code.ips 없이는 romfs 폴더를 두면 안 되는 타이틀 ID(Luma 폴더 이름, 대문자)
        self.romfs_needs_code = {tid.upper() for tid in romfs_needs_code or ()}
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
        name = str(rel).replace("\\", "/")
        if name not in self.report.backed_up:
            self.report.backed_up.append(name)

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

    def _same_patch(self, tid: str, current: bytes, base: bytes, ours_ips: bytes) -> bool:
        """current가 base와 우리 IPS를 합친 것과 같은 바이트를 고치는가(레코드 나눔은 달라도 된다. 관리 앱이 쓴 병합본도 여기에 든다)."""
        try:
            original = self.originals[tid].read_bytes()
            return apply_ips(original, current) == apply_ips(original, merge_ips(original, base, ours_ips))
        except (ValueError, KeyError, IndexError, OSError):
            return False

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
            cur: bytes | None = cur_path.read_bytes() if cur_path.exists() else None
            recorded = ours.get("code.ips")
            if base is not None and recorded and cur is None:
                # 병합해 둔 code.ips가 사라졌다 = 상대 프로젝트가 제거됐다. 보관본을 되살리지 않고 치운다
                self._backup(base_path)
                if not self.dry:
                    base_path.unlink()
                self.report.removed.append(f"{tid}/code.ips{BASE_SUFFIX} (병합본이 지워져 보관본을 치움)")
                base = None
            elif (base is not None and recorded and cur is not None and _sha(cur) != recorded and cur != ours_ips
                  and not self._same_patch(tid, cur, base, ours_ips)):
                # 병합한 뒤 다른 프로젝트가 code.ips를 새로 썼다(업데이트). 새 파일을 보관본으로 삼아 다시 합친다
                self._backup(base_path)
                base = cur
                if not self.dry:
                    base_path.write_bytes(base)
                self.report.written.append(f"{tid}/code.ips{BASE_SUFFIX} (다른 프로젝트가 새로 쓴 code.ips 보관)")
            if base is None and cur is not None:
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

        # 우리 code.ips가 있어야 RomFS를 읽는 타이틀: code.ips를 넣지 못하면 RomFS 파일도 올리지 않는다(예전에 올린 것은 아래에서 지운다)
        if tid.upper() in self.romfs_needs_code and "code.ips" not in wanted:
            held = [rel for rel in wanted if rel.startswith("romfs/")]
            for rel in held:
                del wanted[rel]
            if held:
                self.report.conflicts.append(f"{tid}/romfs — 코드 패치를 넣지 못해 교체 파일 {len(held)}개도 올리지 않음(Luma 로더가 멈추지 않게)")

        # 공존 대상이 설치돼 있으면 그에 맞춘 파일로 바꾼다
        adopted = self._apply_companions(tid, dst, ours, wanted)

        # 우리 것이 아닌 파일과의 겹침
        for rel in list(wanted):
            path = dst / rel
            if rel == "code.ips" or rel in adopted or not path.exists() or rel in ours:
                continue
            if path.read_bytes() == wanted[rel]:
                continue  # 이미 같은 내용(예전에 매니페스트 없이 올린 것) — 우리 것으로 받아들인다
            if not self.force:
                self.report.conflicts.append(f"{tid}/{rel} — 우리 것이 아닌 파일이 있다(--force면 백업 후 덮어씀)")
                del wanted[rel]

        # 쓰기. 우리 code.ips가 있어야 RomFS를 읽는 타이틀은 code.ips를 먼저, 그 밖의 타이틀은 교체 파일을 먼저 쓴다
        # (코드가 새 파일을 읽는 앱에 도중에 멈춰 코드만 남지 않게. 파일만 있는 상태는 순정 코드에서 무해하다)
        code_first = tid.upper() in self.romfs_needs_code
        for rel, data in sorted(wanted.items(), key=lambda item: ((item[0] == "code.ips") != code_first, item[0])):
            if self._write(dst / rel, data):
                self.report.written.append(f"{tid}/{rel}")
            else:
                self.report.unchanged.append(f"{tid}/{rel}")
            ours[rel] = _sha(data)

        # 빌드에서 빠진 우리 파일 지우기(code.ips는 RomFS가 그것에 기대는 타이틀에서 맨 나중, 그 밖에는 맨 먼저)
        for rel in sorted(set(ours) - set(wanted), key=lambda r: ((r == "code.ips") == code_first, r)):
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

    def _apply_companions(self, tid: str, dst: Path, ours: dict[str, str], wanted: dict[str, bytes]) -> set[str]:
        """공존 대상마다: 설치돼 있으면 그쪽 파일을 보관하고 바꿔 쓸 파일을 wanted에 넣는다. 보관한 경로들을 돌려준다."""
        adopted: set[str] = set()
        for comp in self.companions.get(tid, []):
            # 양보하는 경로: 그쪽 파일이 있으면 그것을 쓰고 우리 파일은 올리지 않는다(없으면 우리 파일을 둔다)
            for rel in getattr(comp, "yields", ()):
                cur_path = dst / rel
                if rel in wanted and comp.active(dst) and cur_path.is_file():
                    cur = cur_path.read_bytes()
                    if ours.get(rel) != _sha(cur) and cur != wanted[rel]:
                        del wanted[rel]
                        self.report.unchanged.append(f"{tid}/{rel} ({comp.name}의 파일을 그대로 씀)")
            rels = [rel for rel in comp.adopt if rel in wanted]
            if not comp.active(dst):
                for rel in rels:   # 상대가 제거됐다. 우리 병합본이 그대로면 보관본은 낡은 것이라 치운다
                    base_path, cur_path = dst / (rel + BASE_SUFFIX), dst / rel
                    if base_path.exists() and cur_path.exists() and ours.get(rel) == _sha(cur_path.read_bytes()):
                        self._backup(base_path)
                        if not self.dry:
                            base_path.unlink()
                        self.report.removed.append(f"{tid}/{rel}{BASE_SUFFIX} ({comp.name}가 없어 보관본을 치움)")
                continue
            theirs: dict[str, bytes] = {}
            for rel in rels:
                base_path, cur_path = dst / (rel + BASE_SUFFIX), dst / rel
                if base_path.exists():
                    theirs[rel] = base_path.read_bytes()
            files, _ = comp.overrides(wanted, theirs)
            for rel in rels:
                base_path, cur_path = dst / (rel + BASE_SUFFIX), dst / rel
                adopted.add(rel)
                if not cur_path.exists():
                    continue
                cur = cur_path.read_bytes()
                if ours.get(rel) == _sha(cur) or cur in (wanted[rel], files.get(rel)):
                    continue                     # 우리가 쓴 파일 그대로
                # 그쪽이 새로 쓴 파일(처음 만남·다시 설치·업데이트) — 새 보관본으로 삼는다
                if base_path.exists():
                    self._backup(base_path)
                if not self.dry:               # cur 자체는 아래 _write가 PC에 백업한다
                    base_path.write_bytes(cur)
                theirs[rel] = cur
                self.report.written.append(f"{tid}/{rel}{BASE_SUFFIX} ({comp.name} 파일 보관)")
            files, notes = comp.overrides(wanted, theirs)
            for rel, data in files.items():
                wanted[rel] = data
                self.report.merged.append(f"{tid}/{rel} ({comp.name}에 맞춤)")
            self.report.notes += notes
        return adopted

    # ── 되돌리기 ─────────────────────────────────────────
    def remove_title(self, tid: str) -> None:
        dst = self.sd / tid
        manifest = self._manifest(dst)
        files = manifest["files"]
        # 보관본(.before-k3ee)이 딸린 파일: code.ips와 공존 대상의 파일. 병합본이 그대로일 때만 보관본을 되돌린다.
        # 다른 프로젝트가 그 뒤에 새로 썼으면 그 파일을 그대로 두고, 지웠으면 보관본을 되살리지 않는다(둘 다 보관본은 낡은 것이라 치운다).
        based = ["code.ips"] + [rel for rel in sorted(files) if rel != "code.ips" and (dst / (rel + BASE_SUFFIX)).exists()]
        intact = {rel: bool(files.get(rel)) and (dst / rel).exists() and _sha((dst / rel).read_bytes()) == files[rel]
                  for rel in based}
        yielded = {rel: comp.name for comp in self.companions.get(tid, []) if comp.active(dst) for rel in getattr(comp, "yields", ())}
        # 우리 code.ips가 있어야 RomFS를 읽는 타이틀은 code.ips를 맨 나중에 뺀다: 도중에 멈춰도 romfs만 남지 않게. 그 타이틀은
        # romfs 폴더에 우리가 지우지 않을 파일이 남으면 code.ips를 남긴다(빼면 그 앱을 열 때 Luma 로더가 멈춘다).
        # 그 밖의 타이틀은 code.ips를 맨 먼저 빼고 보관본도 곧바로 되돌린다: 코드가 우리 교체 파일을 읽는 앱(미버스·NNID 설정의 글꼴,
        # 배지 뽑기 센터의 KRko)에 코드만 남지 않게, 병합해 둔 다른 프로젝트의 code.ips가 빠진 채로 있는 틈도 줄이려고
        code_first = tid.upper() not in self.romfs_needs_code
        gone: set[str] = set()
        hold = False

        def restore(rel: str) -> None:
            base_path = dst / (rel + BASE_SUFFIX)
            if not base_path.exists() or (hold and rel == "code.ips"):
                return
            if intact[rel] or not files.get(rel):
                if not self.dry:
                    shutil.move(base_path, dst / rel)
                self.report.written.append(f"{tid}/{rel} (보관해 둔 원래 파일로 되돌림)")
            else:
                self._backup(base_path)
                if not self.dry:
                    base_path.unlink()
                self.report.removed.append(f"{tid}/{rel}{BASE_SUFFIX} (낡은 보관본)")

        if code_first and "code.ips" not in files:
            restore("code.ips")
        for rel, digest in sorted(files.items(), key=lambda item: ((item[0] == "code.ips") != code_first, item[0])):
            path = dst / rel
            if rel == "code.ips" and tid.upper() in self.romfs_needs_code and (dst / "romfs").is_dir():
                left = [p for p in (dst / "romfs").rglob("*") if p.is_file() and p.relative_to(dst).as_posix() not in gone]
                if left:
                    hold = True
                    self.report.conflicts.append(f"{tid}/code.ips — romfs 폴더에 이 도구가 올리지 않은 파일 {len(left)}개가 남아 남겨 둠"
                                                 "(빼면 그 앱을 열 때 Luma가 멈춘다. 그 파일을 치운 뒤 다시 되돌리기)")
                    continue
            if path.exists():
                if rel in intact and not intact[rel]:
                    self.report.unchanged.append(f"{tid}/{rel} (다른 프로젝트가 새로 쓴 파일이라 그대로 둠)")
                elif rel in yielded and _sha(path.read_bytes()) != digest:
                    self.report.unchanged.append(f"{tid}/{rel} ({yielded[rel]}의 파일이라 그대로 둠)")
                elif _sha(path.read_bytes()) == digest:
                    self._backup(path)
                    if not self.dry:
                        path.unlink()
                    gone.add(rel)
                    self.report.removed.append(f"{tid}/{rel}")
                else:
                    self.report.conflicts.append(f"{tid}/{rel} — 올린 뒤 내용이 바뀌어 남겨 둠")
            if code_first and rel == "code.ips":
                restore(rel)
        for rel in based:
            if not (code_first and rel == "code.ips"):
                restore(rel)
        manifest["files"] = {"code.ips": files["code.ips"]} if hold else {}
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
