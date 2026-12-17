"""K3EE 설치형 HOME 배너. 자체 메시·색상표·한글 활자·두 음을 CBMD로 기록한다.

CGFX 5의 단일 재질, 두 본, 위치·UV 인터리브 형식. 리소스를 읽거나
기존 배너에 덧씌우지 않고 빈 버퍼에서 각 레코드와 상대 포인터를 만든다.
"""
from __future__ import annotations

import math
import struct

from PIL import Image, ImageDraw

from .badge_pics import font
from .ctrtex import encode
from .lz import compress

TEX_W, TEX_H = 512, 128
# 타일이 떠 있는 움직임. 작은 타원을 그리며 떠다니되, 두 배 느린 흔들림을 섞어 같은 길을 그대로
# 되짚지 않게 하고 움직이는 쪽으로 살짝 기운다. HOME 메뉴는 배너 전체를 약 4초에 한 바퀴씩 계속
# 돌리고 Y축 빌보드는 본의 Y축 방향만 남기므로, 기운 방향은 그 회전을 따라 천천히 돈다.
# 본은 원점 가까이에만 둔다(타일 자리로 옮기면 그 회전에 실려 타일이 글자 앞을 지나간다).
FLOAT_FRAMES, FLOAT_STEP = 360, 10


def _float_pose(frame: float) -> tuple[float, float, float, float]:
    """(X 회전, Z 회전, X 이동, Y 이동)."""
    t = math.tau * frame / FLOAT_FRAMES
    pitch = math.radians(0.9 + 0.4 * math.sin(2 * t + 0.4))
    roll = math.radians(0.45 * math.sin(2 * t + 0.9) + 0.2 * math.sin(t + 1.9))
    dx = 0.16 * math.cos(2 * t + 0.3) + 0.06 * math.sin(t + 1.0)
    dy = 0.20 * math.sin(2 * t) + 0.07 * math.sin(t + 2.2) + 0.03 * math.sin(3 * t + 1.1)
    return pitch, roll, dx, dy


def _float_keys() -> dict[int, list[tuple[float, float, float]]]:
    """트랙의 채널 칸(3 X 회전, 5 Z 회전, 7 X 이동, 8 Y 이동)마다 프레임·값·기울기."""
    out = {3: [], 5: [], 7: [], 8: []}
    for frame in range(0, FLOAT_FRAMES + 1, FLOAT_STEP):
        now, a, b = _float_pose(frame), _float_pose(frame - 0.01), _float_pose(frame + 0.01)
        for slot, value, lo, hi in zip(out, now, a, b):
            out[slot].append((float(frame), value, (hi - lo) / 0.02))
    return out


def _align(n: int, unit: int = 128) -> int:
    return (n + unit - 1) // unit * unit


def _cgfx(vertices: bytes, indices: bytes, pixels: bytes, split: int) -> bytes:
    """기본 셰이더가 텍스처 한 장을 읽는 입체 모델. 좌표계는 +Y 위, +Z 앞."""
    model, mat_dict, mesh = 0xEC, 0x1D8, 0x204
    mat, shape = mesh + 0x80, mesh + 0x510
    skeleton, tex = shape + 0x18C, shape + 0x2C4
    parts = tex + 0x5C
    tile = parts + 8
    bones = tile + 0x60
    root = bones + 60
    child = root + 224
    groups = child + 224
    group = groups + 44
    members = group + 40
    channels = members + 60
    animations = channels + 96
    anim = animations + 44
    track = anim + 84
    curve = track + 60
    curves = _float_keys()
    buf = bytearray(curve + sum(44 + 12 * len(keys) for keys in curves.values()))

    def words(at, *values):
        struct.pack_into("<" + "I" * len(values), buf, at, *(v & 0xFFFFFFFF for v in values))

    def floats(at, *values):
        struct.pack_into("<" + "f" * len(values), buf, at, *values)

    def link(at, target):
        words(at, target - at)

    names = {}

    def string(at, name):
        if name not in names:
            names[name] = len(buf)
            buf.extend(name.encode("ascii") + b"\0")
        link(at, names[name])

    def dictionary(at, name, target):
        buf[at:at + 4] = b"DICT"
        words(at + 4, 44, 1, -1, 1)
        bit = (len(name) - 1) * 8 + ord(name[-1]).bit_length() - 1
        words(at + 28, bit, 1 << 16)
        string(at + 36, name)
        link(at + 40, target)

    def pair(at, first, second):
        # 두 본의 Patricia 트리. 더 긴 이름의 최상위 비트로 분기한다.
        buf[at:at + 4] = b"DICT"
        words(at + 4, 60, 2, -1, 2)
        for i, (name, target) in enumerate([("K3EE", first), ("Tile1", second)], 1):
            node = at + 12 + 16 * i
            bit = (len(name) - 1) * 8 + ord(name[-1]).bit_length() - 1
            words(node, bit, (i << 16) | (i - 1))
            string(node + 8, name)
            link(node + 12, target)

    def record(at, flags, magic, rev, name):
        words(at, flags)
        buf[at + 4:at + 8] = magic
        words(at + 8, rev << 24)
        string(at + 12, name)

    identity = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
    buf[:4] = b"CGFX"
    words(4, 0x14FEFF, 5 << 24, 0, 2)
    buf[20:24] = b"DATA"
    words(0x1C, 1, 0x74, 1, 0x98)
    dictionary(0x94, "COMMON", model)
    dictionary(0xC0, "COMMON1", tex)
    record(model, 0x40000092, b"CMDL", 7, "COMMON")
    words(model + 0x18, 1, 1)
    floats(model + 0x30, 1, 1, 1)
    floats(model + 0x54, *identity, *identity)
    words(model + 0xB4, 1, 0x2C, 1)
    link(model + 0xC0, mat_dict)
    words(model + 0xC4, 1, 0x20)
    words(model + 0xD4, 1)
    link(model + 0xE0, skeleton)
    link(model + 0xE4, mesh)
    link(model + 0xE8, shape)
    dictionary(mat_dict, "Enamel", mat)
    record(mesh, 0x01000000, b"SOBJ", 0, "K3EE")
    link(mesh + 32, model)
    words(mesh + 36, 0xFFFF0001)
    string(mesh + 0x70, "K3EE")

    # MTOB: 역면 제외, 깊이 비교, 알파 블렌딩, UV 0. 조명은 면마다 구운 색을 쓴다.
    record(mat, 0x08000000, b"MTOB", 6, "Enamel")
    words(mat + 0x20, 1)
    floats(mat + 0x34, *([1] * 11))
    for i in range(6):
        floats(mat + 0x80 + i * 16, 1)
    words(mat + 0xD8, 0xFFFFFF, -1, 0xFFFFFF, 0, *([0xFF000000] * 6))
    words(mat + 0x108, 1, 0, 2, 0x10040, 1, 0x41, 0x10107, 0x3000000, 0x80126)
    words(mat + 0x12C, 1)
    floats(mat + 0x13C, 1)
    words(mat + 0x140, 0xE40100, 0x803F0100, 0x76760000, 0, 0xFF000000)
    words(mat + 0x15C, 0xD0105, 0, 0xF0106, 1)
    for i in range(3):
        uv = mat + 0x16C + i * 0x58
        floats(uv + 16, 1, 1 if not i else 0)
        floats(uv + 40, *identity)
    mapper, shader, frag = mat + 0x2D8, mat + 0x364, mat + 0x384
    link(mat + 0x274, mapper)
    link(mat + 0x284, shader)
    link(mat + 0x288, frag)
    words(mapper, 0x80000000, 0, 0x44, 0x60, 0, 0x1008E, 0xFF000000, 0x809F0081)
    words(mapper + 36, 0x2206)
    words(mapper + 0x48, 0x38)
    record(mapper + 0x4C, 0x20000004, b"TXOB", 5, "Albedo")
    string(mapper + 0x64, "COMMON1")
    words(mapper + 0x6C, 0x80000000, -0x70, 1)
    floats(mapper + 0x84, 1)
    record(shader, 0x80000001, b"SHDR", 5, "DefaultShader")
    string(shader + 24, "DefaultShader")
    floats(frag + 12, 1)
    words(frag + 0x28, 0xCC)
    for i, reg in enumerate((0xC0, 0xC8, 0xD0, 0xD8, 0xF0, 0xF8)):
        words(frag + 0x30 + i * 28, 0x0E300E30 if not i else 0x0E1F0E1F,
              0x804F0000 | reg, 0, 0x10001 if not i else 0, 0xFF000000)
    words(frag + 0xD4, 0x10, 0xF0104, 0xFF000000, 0xF00FD, 0, 0x200E0, 0x400, 0x201C3)

    # 글자와 타일이 정점 버퍼를 공유하되 각각 다른 본을 쓴다. 인덱스는 unsigned short, 정점은 x y z u v.
    record(shape, 0x10000001, b"SOBJ", 0, "K3EE")
    words(shape + 0x1C, 0x30)
    words(shape + 0x2C, 2, 0, 0, 1, 12, 0, 0x48, 0xA4, 0x80000000)
    floats(shape + 0x5C, 1, 0, 0, 0, 1, 0, 0, 0, 1, 40, 24, 10)
    words(shape + 0x8C, 1, 16, 0, 1, 8, 0, 4, 1, 12, 1, 8, 8, 0)
    link(shape + 0x30, parts)
    link(parts, shape + 0x8C)
    link(parts + 4, tile)
    words(shape + 0xC0, 0x1403, 0x100, len(indices) - split)
    words(tile, 1, 16, 0, 1, 8, 1, 4, 1, 12, 1, 8, 8, 0, 0x1403, 0x100, split)
    words(shape + 0xEC, 0x40000002, 21, 2, 0, 0, len(vertices))
    words(shape + 0x110, 20, 2, 4, 8, 0x38)
    for pos, usage, n, offset in [(shape + 0x124, 0, 3, 0), (shape + 0x158, 4, 2, 12)]:
        words(pos, 0x40000001, usage)
        words(pos + 36, 0x1406, n, 0x3F800000, offset)

    record(skeleton, 0x02000000, b"SOBJ", 0, "K3EE")
    words(skeleton + 24, 2, 0, 0, 0, 2)
    link(skeleton + 28, bones)
    link(skeleton + 32, root)
    pair(bones, root, child)
    for i, (bone, name) in enumerate([(root, "K3EE"), (child, "Tile1")]):
        string(bone, name)
        words(bone + 4, 0x1DA if i else 0x1DF, i, i - 1)
        floats(bone + 32, 1, 1, 1)
        floats(bone + 68, *identity, *identity, *identity)
        # 두 본 모두 Y축 빌보드를 유지해야 HOME 자동 회전 때 타일이 글자 앞을 지나지 않는다.
        words(bone + 212, 5)
    link(root + 20, child)
    link(child + 16, root)

    # CMDL의 본 이름과 CANM의 회전 채널을 연결한다.
    kind = "SkeletalAnimation"
    words(model + 40, 1)
    link(model + 44, groups)
    dictionary(groups, kind, group)
    words(group, 0x80000000, 1, 0, 1, 2, 20, 1, 8, 1, 8)
    string(group + 8, kind)
    pair(members, channels, channels + 48)
    for at, name in [(channels, "K3EE"), (channels + 48, "Tile1")]:
        words(at, 0x40000000)
        for off in (4, 8, 40):
            string(at + off, name)

    words(0x64, 1)
    link(0x68, animations)
    dictionary(animations, "COMMON", anim)
    buf[anim:anim + 4] = b"CANM"
    words(anim + 4, 5 << 24)
    string(anim + 8, "COMMON")
    string(anim + 12, kind)
    end = FLOAT_FRAMES
    words(anim + 16, 1)
    floats(anim + 20, end)
    words(anim + 24, 1, 12)
    dictionary(anim + 40, "Tile1", track)
    # 비트 16+칸이 꺼진 채널만 곡선을 읽는다. 나머지는 기본 자세를 유지한다.
    words(track, 0x3FF0000 & ~sum(1 << (16 + slot) for slot in curves))
    string(track + 4, "Tile1")
    string(track + 8, "Tile1")
    words(track + 16, 5)
    for slot, keys in curves.items():
        link(track + 20 + 4 * slot, curve)
        floats(curve, 0, end)
        words(curve + 8, 0, 4, 1, 4)
        floats(curve + 24, 0, end)
        words(curve + 32, 0x68, len(keys))
        floats(curve + 40, 1 / end)
        for i, key in enumerate(keys):
            floats(curve + 44 + 12 * i, *key)
        curve += 44 + 12 * len(keys)

    record(tex, 0x20000011, b"TXOB", 5, "COMMON1")
    words(tex + 24, TEX_H, TEX_W, 0x6752, 0x8033, 1)
    words(tex + 52, 4, 4, TEX_H, TEX_W, len(pixels), 0, 0, 16)
    image = _align(len(buf) + 8)
    buf.extend(bytes(image - len(buf)))
    buf[image - 8:image - 4] = b"IMAG"
    words(24, image - 8 - 20)
    for pointer, payload in [(shape + 0xCC, indices[split:]), (tile + 0x40, indices[:split]), (shape + 0x104, vertices), (tex + 72, pixels)]:
        link(pointer, len(buf))
        buf.extend(payload)
        buf.extend(bytes(-len(buf) % 128))
    words(image - 4, len(buf) - image + 8)
    words(12, len(buf))
    if len(buf) > 0x80000:
        raise ValueError("HOME 배너 모델이 너무 큽니다.")
    return bytes(buf)


# 색마다 수직 명암을 담은 폭 8 texel의 띠. 나머지 영역은 한글 부제에 쓴다.
RAMPS = [
    (0x258FFF, 0x143DAD), (0x084498, 0x082B74), (0xA7EFFF, 0x3795EE),
    (0xFFFFFF, 0xE9F5FF), (0x97CAF3, 0x5694D9), (0xFFFFFF, 0xDBECFF),
    (0x254670, 0x112447), (0x112D50, 0x081839), (0x76A0C5, 0x27416C),
    (0x19CEBA, 0x008B96), (0x00657B, 0x023B62), (0x95FFF1, 0x31D7D3),
    (0xE3FCFF, 0x8FA9CB), (0x7892BB, 0x384977), (0xFFFFFF, 0xC6F6FF),
]


def _atlas():
    img = Image.new("RGBA", (TEX_W, TEX_H))
    draw = ImageDraw.Draw(img)
    for i, (a, b) in enumerate(RAMPS):
        for y in range(TEX_H):
            t = y / (TEX_H - 1)
            rgb = tuple(round(((a >> s) & 255) * (1 - t) + ((b >> s) & 255) * t) for s in (16, 8, 0))
            draw.line((8 * i, y, 8 * i + 7, y), fill=rgb)
    draw.text((320, 64), "한국판 기능 복원 도구", fill="#254269", font=font(39, 800), anchor="mm")
    return img


def _rounded(x, y, w, h, r, steps=6):
    points = []
    for c, (dx, dy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        for i in range(steps + 1):
            a = math.pi / 2 * (c + i / steps)
            points.append((x + dx * (w / 2 - r) + r * math.cos(a), y + dy * (h / 2 - r) + r * math.sin(a)))
    return points


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _triangles(points):
    """오목한 글자 외곽선도 채울 수 있게 반시계 방향으로 귀를 잘라 낸다."""
    ids = list(range(len(points)))
    while len(ids) >= 3:
        for i, b in enumerate(ids):
            a, c = ids[i - 1], ids[(i + 1) % len(ids)]
            tri = points[a], points[b], points[c]
            if _cross(*tri) <= 1e-8:
                continue
            if any(min(_cross(tri[k - 1], tri[k], points[j]) for k in range(3)) >= -1e-8
                   for j in ids if j not in (a, b, c)):
                continue
            yield a, b, c
            del ids[i]
            break
        else:
            raise ValueError("삼각형으로 나눌 수 없는 글자 윤곽입니다.")


def _inset(points, radius):
    def normal(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        size = math.hypot(dx, dy)
        return -dy / size, dx / size

    out = []
    for i, (x, y) in enumerate(points):
        a = normal(points[i - 1], points[i])
        b = normal(points[i], points[(i + 1) % len(points)])
        d = radius / (1 + a[0] * b[0] + a[1] * b[1])
        out.append((x + (a[0] + b[0]) * d, y + (a[1] + b[1]) * d))
    return out


class _Mesh:
    def __init__(self):
        self.vertices = bytearray()
        self.indices = bytearray()
        self.badge = True

    def vertex(self, x, y, z, u, v):
        if self.badge:
            # 살짝 돌린 에나멜 타일. 앞쪽 모서리와 옆면이 같이 보이게 한다.
            a, b = math.radians(-17), math.radians(10)
            y, z = y * math.cos(b) - z * math.sin(b), y * math.sin(b) + z * math.cos(b)
            x, z = x * math.cos(a) + z * math.sin(a) - 10.6, -x * math.sin(a) + z * math.cos(a)
        else:
            x, y = x + z * 0.105, y + z * 0.19
        idx = len(self.vertices) // 20
        self.vertices.extend(struct.pack("<5f", x, y, z, u, v))
        return idx

    def tri(self, a, b, c):
        self.indices.extend(struct.pack("<3H", a, b, c))

    def band(self, a, b):
        for i in range(len(a)):
            self.tri(a[i - 1], a[i], b[i])
            self.tri(a[i - 1], b[i], b[i - 1])

    def ring(self, pts, z, color):
        return [self.vertex(x, y, z, (color * 8 + 4) / TEX_W, 0.5 + y / 13) for x, y in pts]

    def solid(self, pts, low, high, color, bevel):
        if sum(_cross((0, 0), pts[i - 1], p) for i, p in enumerate(pts)) < 0:
            pts = pts[::-1]
        top = _inset(pts, bevel)
        self.band(self.ring(pts, low, color + 1), self.ring(pts, high - bevel, color + 1))
        self.band(self.ring(pts, high - bevel, color + 2), self.ring(top, high, color + 2))
        ids = self.ring(top, high, color)
        for a, b, c in _triangles(top):
            self.tri(ids[a], ids[b], ids[c])

    def circle(self):
        def loop(r, z, color):
            return self.ring([(-0.94 + r * math.cos(i * math.pi / 20), 0.02 + r * math.sin(i * math.pi / 20))
                              for i in range(40)], z, color)
        self.band(loop(1.57, 0.7, 4), loop(1.57, 1.13, 4))
        self.band(loop(1.57, 1.13, 5), loop(1.50, 1.2, 5))
        self.band(loop(1.50, 1.2, 3), loop(0.82, 1.2, 3))
        self.band(loop(0.82, 1.2, 4), loop(0.82, 0.7, 4))


def model() -> bytes:
    m = _Mesh()
    m.solid(_rounded(0, 0, 10.0, 10.0, 2.20), -1.45, -0.62, 12, 0.20)
    m.solid(_rounded(0, 0, 9.95, 9.95, 2.18), -0.65, 0.72, 0, 0.19)
    # 독자적으로 그린 한 글자. 획과 고리는 앞판 위로 돌출된다.
    for rect in [(-0.94, 3.12, 1.90, 0.73), (-0.94, 2.16, 4.12, 0.74),
                 (2.17, 0.82, 0.88, 4.91), (3.06, 1.04, 1.15, 0.84)]:
        m.solid(_rounded(*rect, 0.16, 3), 0.7, 1.20, 3, 0.065)
    m.circle()
    m.solid([(-2.12, -1.94), (-1.21, -1.94), (-1.21, -2.68), (2.52, -2.68),
             (2.52, -3.52), (-2.12, -3.52)], 0.70, 1.20, 3, 0.065)

    split = len(m.indices)
    m.badge = False
    k = [(0, 0), (1.15, 0), (1.15, 1.82), (1.64, 2.40), (3.06, 0), (4.46, 0), (2.43, 3.34),
         (4.32, 5.64), (2.88, 5.64), (1.15, 3.46), (1.15, 5.64), (0, 5.64)]
    three = [(0, 0), (3.12, 0), (4, 0.84), (4, 2.30), (3.45, 2.85), (4, 3.40), (4, 4.82),
             (3.14, 5.64), (0, 5.64), (0, 4.56), (2.61, 4.56), (2.84, 4.32), (2.84, 3.63),
             (2.56, 3.35), (0.76, 3.35), (0.76, 2.32), (2.56, 2.32), (2.84, 2.04),
             (2.84, 1.31), (2.61, 1.08), (0, 1.08)]
    e = [(0, 0), (3.85, 0), (3.85, 1.1), (1.16, 1.1), (1.16, 2.32), (3.50, 2.32),
         (3.50, 3.39), (1.16, 3.39), (1.16, 4.54), (3.85, 4.54), (3.85, 5.64), (0, 5.64)]
    for dx, letter, color in [(-3.94, k, 6), (1.00, three, 9), (5.98, e, 6), (10.77, e, 6)]:
        m.solid([(x + dx, y - 1.43) for x, y in letter], -0.93, 0.65, color, 0.08)
    # 한글은 독립된 UV 면에 올려 작은 화면에서도 획이 겹치지 않게 한다.
    ids = [m.vertex(x, y, 0, u, v) for x, u in [(-4.36, 0.25), (15.14, 1.0)]
           for y, v in [(-6.44, 0), (-0.04, 1)]]
    m.tri(ids[0], ids[2], ids[3])
    m.tri(ids[0], ids[3], ids[1])
    return _cgfx(m.vertices, m.indices, encode(_atlas().transpose(Image.Transpose.FLIP_TOP_BOTTOM), "RGBA4"), split)


def _chime() -> bytes:
    """짧은 맑은 두 음을 직접 합성한 2채널 PCM16 BCWAV."""
    rate, n = 22050, 16384
    data = bytearray(192 + 32 + 4 * n)
    data[:4] = b"CWAV"
    struct.pack_into("<10I", data, 4, 0x40FEFF, 0x2010000, len(data), 2, 0x7000, 64, 128, 0x7001, 192, len(data) - 192)
    struct.pack_into("<4s10I", data, 64, b"INFO", 128, 1, rate, 0, n, 0, 2, 0x7100, 20, 0x7100)
    struct.pack_into("<I", data, 108, 40)
    struct.pack_into("<4sI", data, 192, b"DATA", len(data) - 192)
    for ch in range(2):
        struct.pack_into("<5I", data, 112 + 20 * ch, 0x1F00, 24 + ch * 2 * n, 0, 0xFFFFFFFF, 0)
        for i in range(n):
            t = i / rate
            val = 0.0
            for j, (start, hz) in enumerate([(0, 659.255), (0.117, 987.767)]):
                s = t - start
                if s > 0:
                    phase = math.tau * hz * s
                    val += (0.85 if ch != j else 1) * min(1, s * 160) * math.exp(-9 * s) * (
                        math.sin(phase) + 0.17 * math.sin(2.01 * phase))
            struct.pack_into("<h", data, 224 + 2 * (n * ch + i), round(7800 * val * min(1, (n - i) / 400)))
    return bytes(data)


def build_banner() -> bytes:
    packed = compress(model())
    wav = _align(0x88 + len(packed), 16)
    data = bytearray(wav)
    data[:4] = b"CBMD"
    struct.pack_into("<I", data, 8, 0x88)
    struct.pack_into("<I", data, 0x84, wav)
    data[0x88:0x88 + len(packed)] = packed
    return bytes(data) + _chime()
