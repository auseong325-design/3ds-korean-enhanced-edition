"""Luma3DS가 읽는 IPS(code.ips) 생성·적용.

Luma3DS의 로더는 `/luma/titles/<TitleID>/code.ips`를 **압축 해제된** code.bin에
적용한다. 고전 IPS 포맷이라 오프셋은 3바이트(16 MiB 미만), 레코드 길이는 2바이트다.
오프셋 0x454F46("EOF")에서 시작하는 레코드는 종료 표식과 겹치므로 한 바이트 앞에서
시작하도록 만든다.
"""

from __future__ import annotations

from pathlib import Path

_MAGIC = b"PATCH"
_EOF = b"EOF"
_EOF_OFFSET = 0x454F46
_MAX_OFFSET = 0xFFFFFF
_MAX_RECORD = 0xFFFF


def _first_diff(a: bytes, b: bytes, i: int, end: int) -> int:
    """a와 b가 i부터 처음 다른 자리(end까지 같으면 end). 바이트마다 보지 않고 조각을 비교해 좁힌다."""
    step = 64
    while i < end:
        j = min(i + step, end)
        if a[i:j] == b[i:j]:
            i = j
            step = min(step * 2, 1 << 16)
            continue
        while j - i > 16:                # [i, j) 안에 다른 바이트가 있다: 반씩 좁힌다
            mid = (i + j) // 2
            if a[i:mid] == b[i:mid]:
                i = mid
            else:
                j = mid
        while a[i] == b[i]:
            i += 1
        return i
    return end


def make_ips(original: bytes, modified: bytes, *, merge_gap: int = 8) -> bytes:
    """original → modified 차이를 IPS로 만든다. 길이가 늘어난 부분도 기록한다."""
    if len(modified) < len(original):
        raise ValueError("IPS는 파일을 줄일 수 없다 (modified가 original보다 짧음)")
    if len(modified) > _MAX_OFFSET + 1:
        raise ValueError("IPS 오프셋 한계(16 MiB)를 넘는다")

    runs: list[tuple[int, int]] = []  # (start, end) — end는 미포함
    i, n, m = 0, len(modified), len(original)
    while i < n:
        if i < m and original[i] == modified[i]:
            i = _first_diff(original, modified, i, m)       # 같은 구간은 조각째 건너뛴다
            continue
        start = i
        while i < n and not (i < m and original[i] == modified[i]):
            i += 1
        if runs and start - runs[-1][1] <= merge_gap:
            runs[-1] = (runs[-1][0], i)
        else:
            runs.append((start, i))

    out = bytearray(_MAGIC)
    for start, end in runs:
        pos = start
        while pos < end:
            if pos == _EOF_OFFSET:
                pos -= 1  # "EOF"와 겹치는 오프셋 회피: 한 바이트 앞부터 다시 쓴다
            size = min(end - pos, _MAX_RECORD)
            out += pos.to_bytes(3, "big") + size.to_bytes(2, "big") + modified[pos : pos + size]
            pos += size
    out += _EOF
    return bytes(out)


def apply_ips(original: bytes, patch: bytes) -> bytes:
    """IPS를 적용한 결과를 돌려준다 (RLE 레코드 지원)."""
    if patch[:5] != _MAGIC:
        raise ValueError("IPS 매직이 아니다")
    data = bytearray(original)
    pos = 5
    while True:
        if patch[pos : pos + 3] == _EOF:
            break
        offset = int.from_bytes(patch[pos : pos + 3], "big")
        size = int.from_bytes(patch[pos + 3 : pos + 5], "big")
        pos += 5
        if size:
            chunk = patch[pos : pos + size]
            pos += size
        else:  # RLE
            run = int.from_bytes(patch[pos : pos + 2], "big")
            chunk = patch[pos + 2 : pos + 3] * run
            pos += 3
        end = offset + len(chunk)
        if end > len(data):
            data.extend(b"\0" * (end - len(data)))
        data[offset:end] = chunk
    return bytes(data)


def make_ips_file(original: Path, modified: Path, out: Path) -> int:
    patch = make_ips(Path(original).read_bytes(), Path(modified).read_bytes())
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(patch)
    return len(patch)


def ips_ranges(patch: bytes) -> list[tuple[int, int]]:
    """IPS가 건드리는 [시작, 끝) 범위 목록."""
    if patch[:5] != _MAGIC:
        raise ValueError("IPS 매직이 아니다")
    out = []
    pos = 5
    while patch[pos : pos + 3] != _EOF:
        offset = int.from_bytes(patch[pos : pos + 3], "big")
        size = int.from_bytes(patch[pos + 3 : pos + 5], "big")
        pos += 5
        if size:
            pos += size
        else:
            size = int.from_bytes(patch[pos : pos + 2], "big")
            pos += 3
        out.append((offset, offset + size))
    return out


def merge_ips(original: bytes, first: bytes, second: bytes) -> bytes:
    """두 IPS를 하나로 합친다(다른 프로젝트의 code.ips와 함께 쓰기 위한 것).

    둘이 같은 바이트를 다르게 고치면 ValueError(같은 값으로 고치는 겹침은 허용). 결과는 `original`에 둘을 차례로 적용한 것과 같다.
    """
    a = apply_ips(original, first)
    b = apply_ips(original, second)
    for a0, a1 in ips_ranges(first):
        for b0, b1 in ips_ranges(second):
            lo, hi = max(a0, b0), min(a1, b1)
            if lo < hi and a[lo:hi] != b[lo:hi]:
                raise ValueError(f"두 패치가 같은 바이트를 다르게 고친다: {lo:#x}-{hi:#x}")
    return make_ips(original, apply_ips(a, second))
