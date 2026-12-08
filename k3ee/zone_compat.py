"""닌텐도 존 뷰어 한국어화와 SatellaZone(사용자가 따로 설치하는 닌텐도 존 부활 팩)의 공존. docs/ZONE.md 7절.

SatellaZone은 `luma/titles/0004001000020B00/romfs/`에 풀어 넣는 LayeredFS 팩이다. 일본판에서는 오프라인 페이지
`OFFLINE_JP/ja`의 ｢닌텐도 존 찾기｣ 단추를 자기 시작 페이지(`rom:/www/SatellaZone/…`) 링크로 바꾸고, 13개 언어 메시지
파일을 모두 자기 것(EU_English 사본 + 레이블 4개를 환영·안내 문구로 바꾼 것)으로 덮는다.
한국 본체는 오프라인 페이지를 `OFFLINE_JP/ko`(이 프로젝트가 새로 둔 폴더)에서, 메시지를 `US_English`에서 읽으므로
그대로는 SatellaZone에 들어갈 수 없고, 들어가더라도 앱 문구가 영어로 돌아간다.

그래서 SD에 SatellaZone이 있으면(`detect` 파일) 배포 도구(k3ee.deploy)가 이 프로젝트의 파일 두 가지를 바꿔 쓴다.
- 오프라인 페이지(`OFFLINE_JP/ko`): 닌텐도 원본 HTML에서 존 찾기 요소만 SatellaZone 시작 페이지 링크로 바꾸고,
  그림은 원본 단추에 ｢SatellaZone 시작하기｣를 우리가 다시 그린다. 그쪽 그림·HTML은 쓰지 않는다.
- 메시지(`US_English/mars.msbt`): 한국어판을 바탕으로, 그쪽이 바꾼 레이블만 그 뜻의 한국어로 바꾼다.
  · 아는 문구(영어 원문 SHA-256 앞 16자리가 설정 파일에 있음) → 우리가 쓴 한국어
  · 닌텐도 원문의 앞 문단만 남긴 것 → 우리 한국어의 같은 수 문단
  · 모르는 문구(다른 판·새 판) → 사용자 SD의 그쪽 문구를 그대로(영어) 두고 알린다
  그쪽 원래 파일은 SD에 `mars.msbt.before-k3ee`로 보관하고, 되돌리기 때 돌려놓는다(k3ee.deploy).
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

from PIL import Image

from .msbt import patch_msbt, read_msbt
from .paths import ROOT

CONFIG = ROOT / "modules" / "nintendo-zone" / "companions" / "satellazone.json"
MESSAGES = "romfs/messages/US_English/mars.msbt"
OFFLINE_SRC = "www/included_html/offline_mode/OFFLINE_JP/ja/"
OFFLINE_DST = "romfs/www/included_html/offline_mode/OFFLINE_JP/ko/"
SCAN = '<zone_beaconscan class="button"></zone_beaconscan>'


def text_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _paragraphs(text: str) -> list[str]:
    return text.split("\n\n")


def decide(korean: bytes, theirs: bytes, originals: list[bytes], known: dict[str, dict[str, str]]
           ) -> tuple[dict[str, str], dict[str, str]]:
    """그쪽이 바꾼 레이블마다 어떤 한국어를 쓸지 정한다. (판단, 한국어가 없어 그쪽 문구를 그대로 둘 레이블 → 그쪽 문구).

    판단은 `key:<영어 원문 SHA-256 앞 16자리>`(설정 파일의 아는 문구) 또는 `para:<n>`(원문 앞 n문단만 남긴 것 →
    우리 한국어의 같은 수 문단)이다. 그쪽 문장은 판단에 담기지 않는다.
    """
    ours = read_msbt(korean)
    bases = [read_msbt(o) for o in originals]
    decisions: dict[str, str] = {}
    kept: dict[str, str] = {}
    for label, text in read_msbt(theirs).items():
        if label not in ours or any(b.get(label) == text for b in bases):
            continue                                   # 닌텐도 원문 그대로인 레이블 — 한국어 그대로
        if text_key(text) in known.get(label, {}):
            decisions[label] = f"key:{text_key(text)}"
            continue
        n = len(_paragraphs(text))
        if any(n < len(paras) and paras[:n] == _paragraphs(text) and n <= len(_paragraphs(ours[label]))
               for paras in (_paragraphs(b.get(label, "")) for b in bases)):
            decisions[label] = f"para:{n}"             # 원문의 앞 문단만 남긴 것
            continue
        kept[label] = text
    return decisions, kept


def apply_decisions(korean: bytes, decisions: dict[str, str], known: dict[str, dict[str, str]],
                    kept: dict[str, str] | None = None) -> bytes:
    """한국어 MSBT에 판단(decide)대로 한국어를, kept에는 그쪽 문구를 넣는다."""
    ours = read_msbt(korean)
    changes: dict[str, str] = {}
    for label, decision in decisions.items():
        kind, _, value = decision.partition(":")
        if kind == "key":
            ko = known[label][value]
        elif kind == "para" and value.isdigit() and 0 < int(value) <= len(_paragraphs(ours[label])):
            ko = "\n\n".join(_paragraphs(ours[label])[:int(value)])
        else:
            raise ValueError(f"{label}: 알 수 없는 판단 {decision}")
        if ko != ours[label]:
            changes[label] = ko
    for label, text in (kept or {}).items():
        if text != ours[label]:
            changes[label] = text
    return patch_msbt(korean, changes)


def merge_messages(korean: bytes, theirs: bytes, originals: list[bytes], known: dict[str, dict[str, str]]
                   ) -> tuple[bytes, list[str], list[str]]:
    """(새 MSBT, 한국어로 바꾼 레이블, 그쪽 문구를 그대로 둔 레이블).

    korean: 이 프로젝트의 한국어 US_English, theirs: 사용자가 설치한 그쪽 파일,
    originals: 닌텐도 원본 메시지(그쪽이 바탕으로 삼았을 수 있는 US_English·EU_English).
    """
    decisions, kept = decide(korean, theirs, originals, known)
    return apply_decisions(korean, decisions, known, kept), sorted(decisions), sorted(kept)


class SatellaZone:
    """k3ee.deploy.Deployer의 공존 대상(companion) 한 가지."""

    def __init__(self, original_romfs: Path, config: Path = CONFIG):
        self.cfg = json.loads(config.read_text(encoding="utf-8"))
        self.name: str = self.cfg["name"]
        self.adopt: tuple[str, ...] = (MESSAGES,)     # 그쪽 파일이 우리 경로에 있을 수 있는 곳
        self.romfs = original_romfs
        self._entry: dict[str, bytes] | None = None

    def active(self, title_dir: Path) -> bool:
        return (title_dir / self.cfg["detect"]).is_file()

    def entry_page(self) -> dict[str, bytes]:
        """SatellaZone으로 들어가는 한국어 오프라인 페이지(HTML·그림)."""
        if self._entry is None:
            from .zone_pics import OFFLINE, Text, _save, apply, korean_painter

            src = self.romfs / OFFLINE_SRC
            html = (src / "offline_mode.html").read_bytes().decode("utf-8")
            if html.count(SCAN) != 1:
                raise ValueError("오프라인 페이지에 존 찾기 요소가 하나가 아니다")
            link = f'<a href="{self.cfg["entry"]}" class="button"></a>'
            first = OFFLINE[0]
            texts = [Text(first.box, [self.cfg["entry_button"]], first.size, first.color)] + OFFLINE[1:]
            img = apply(Image.open(io.BytesIO((src / "offline_mode.gif").read_bytes())), texts, korean_painter())
            self._entry = {
                OFFLINE_DST + "offline_mode.html": html.replace(SCAN, link).encode("utf-8"),
                OFFLINE_DST + "offline_mode.gif": _save(img, "offline_mode.gif", b""),
            }
        return self._entry

    def alternates(self, wanted: dict[str, bytes]) -> list[tuple[str, str | None, bytes]]:
        """본체 도구(apps/k3ee-rs) 패키지용: SatellaZone이 있을 때 바꿔 쓸 파일을 미리 만든다.

        (경로, 그쪽 파일의 SHA-256 또는 None(언제나), 쓸 내용). 문구는 설정 파일 `variants`에 적은 아는 판마다
        판단(decide)대로 만든 한국어 병합본이다. 그쪽 파일·문장은 담지 않는다. 모르는 판이면 도구가 그쪽 파일을 그대로 둔다.
        """
        out: list[tuple[str, str | None, bytes]] = [(rel, None, data) for rel, data in self.entry_page().items() if rel in wanted]
        if MESSAGES in wanted:
            for digest, variant in self.cfg["variants"].items():
                out.append((MESSAGES, digest, apply_decisions(wanted[MESSAGES], variant["labels"], self.cfg["messages"])))
        return out

    def overrides(self, wanted: dict[str, bytes], theirs: dict[str, bytes]) -> tuple[dict[str, bytes], list[str]]:
        """SatellaZone이 있을 때 바꿔 쓸 파일과 알릴 말. wanted: 이 프로젝트의 원래 파일, theirs: 그쪽 보관본."""
        out = {rel: data for rel, data in self.entry_page().items() if rel in wanted}
        notes: list[str] = []
        if MESSAGES in wanted and MESSAGES in theirs:
            messages = self.romfs / "messages"
            originals = [(messages / f / "mars.msbt").read_bytes() for f in ("US_English", "EU_English")]
            data, translated, kept = merge_messages(wanted[MESSAGES], theirs[MESSAGES], originals, self.cfg["messages"])
            out[MESSAGES] = data
            if kept:
                notes.append(f"{self.name} 문구 중 한국어가 준비되지 않은 {len(kept)}개는 그쪽 문구 그대로: {', '.join(kept)}")
        return out, notes
