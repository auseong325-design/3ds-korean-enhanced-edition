"""BadgeCade 설치본에서 풀어 둔 code.bin을 확인해 한국어 IPS를 재생성한다."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from k3ee.badgecade_l10n import client_ips
from k3ee.paths import ROOT


def main() -> int:
    module = ROOT / "modules/badgecade-client"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", type=Path, help="지원 버전 설치본에서 풀어 둔 code.bin")
    parser.add_argument("--out", type=Path, default=module / "code.ips")
    args = parser.parse_args()
    spec = json.loads((module / "strings.json").read_text(encoding="utf-8"))
    patch = client_ips(args.code.read_bytes(), spec)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(patch)
    print(f"{len(spec['strings'])}개 문구, {len(patch):,}바이트: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
