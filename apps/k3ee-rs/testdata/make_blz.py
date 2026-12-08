"""cargo test용 BLZ(코드 압축) 표본을 만든다: 3dstool로 압축하고 pyctr로 풀어 원문과 같은지 확인한다.

    .venv\\Scripts\\python.exe apps\\k3ee-rs\\testdata\\make_blz.py

blz-plain.bin(원문)과 blz-sample.bin(압축본). 원문 앞부분은 압축하지 않고 남는 구간(그대로 둔 바이트)이 생기도록 흩어진 바이트로 둔다.
"""
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from k3ee.flipnote import blz_compress, blz_decompress  # noqa: E402


def main() -> None:
    rng = random.Random(3)
    head = bytes(rng.randrange(256) for _ in range(96))
    words = [b"k3ee ", b"badge ", b"arcade ", b"0123456789 ", b"ABCABCABC ", b"\x00\x00\x00\x00", b"\xe5\x9f\x10\x00"]
    body = b"".join(rng.choice(words) for _ in range(220))
    plain = head + body
    packed = blz_compress(plain)
    assert blz_decompress(packed) == plain and len(packed) < len(plain)
    (HERE / "blz-plain.bin").write_bytes(plain)
    (HERE / "blz-sample.bin").write_bytes(packed)
    print(f"만듦: blz-plain.bin {len(plain)}바이트, blz-sample.bin {len(packed)}바이트")


if __name__ == "__main__":
    main()
