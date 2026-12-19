"""해외판 후기 광장 실행부를 한국판 타이틀로 옮긴다.

일본판과 미국판 후기 코드는 같은 빌드이며, 지역에 따라 다른 값은 셋뿐이다.

- 광장 고유 ID(일본 0x208, 미국 0x218): `mov rX, #고유ID` 여섯 곳. DLC 타이틀 ID,
  엇갈림 통신 상자, 확장 데이터를 열 때 쓴다.
- 고유 ID와 변형 번호를 묶은 값(0x00020208): 시스템 세이브 ID와 같은 값.
- SpotPass(BOSS) 작업에 쓰는 10자리 숫자 문자열(일본 2394025433) 두 곳.

한국판 v9 코드에도 같은 함수들이 있고 각각 0x278, 0x00020278, 1143920531을 쓴다.
일본판과 미국판을 비교해 지역 값의 위치를 찾고, 거기에 한국판 값을 넣는다.
"""
from __future__ import annotations

import re
import struct

KOREAN_UNIQUE_ID = 0x278
_MOV_MASK = 0xFFF00FFF        # 조건·연산·대상 레지스터를 뺀 mov 즉값 부분
_BOSS_KEY = re.compile(rb"(?<![0-9])([0-9]{10})\x00")


def _mov_imm(word: int) -> int | None:
    """`mov rX, #imm`(조건 AL, 회전 즉값)이면 즉값을 돌려준다."""
    if word & 0xFFEF0000 != 0xE3A00000:
        return None
    rotate, imm8 = (word >> 8) & 0xF, word & 0xFF
    return ((imm8 >> (2 * rotate)) | (imm8 << (32 - 2 * rotate))) & 0xFFFFFFFF


def _encode_mov(word: int, value: int) -> int:
    for rotate in range(16):
        imm8 = ((value << (2 * rotate)) | (value >> (32 - 2 * rotate))) & 0xFFFFFFFF
        if imm8 < 0x100:
            return (word & ~0xFFF) | (rotate << 8) | imm8
    raise ValueError(f"mov 즉값으로 쓸 수 없음: {value:#x}")


def _boss_key_sites(code: bytes) -> list[re.Match]:
    """리터럴 풀 안의 4바이트 정렬된 10자리 숫자 문자열(0123456789 표는 제외)."""
    return [m for m in _BOSS_KEY.finditer(code) if m.start(1) % 4 == 0 and m.group(1) != b"0123456789"]


def boss_key(code: bytes) -> bytes:
    """코드에 들어 있는 10자리 SpotPass 숫자 문자열. 지역마다 하나다."""
    keys = {m.group(1) for m in _boss_key_sites(code)}
    if len(keys) != 1:
        raise ValueError(f"SpotPass 숫자 문자열을 하나로 정하지 못함: {keys}")
    return keys.pop()


def region_sites(donor: bytes, other: bytes) -> dict:
    """같은 빌드인 두 지역 코드를 비교해 지역 값 위치를 찾는다."""
    if len(donor) != len(other):
        raise ValueError("두 코드의 크기가 다름(같은 빌드가 아님)")
    n = len(donor) // 4
    a = struct.unpack(f"<{n}I", donor[:n * 4])
    b = struct.unpack(f"<{n}I", other[:n * 4])
    movs, words = [], []
    unique_a = unique_b = None
    for i in range(n):
        if a[i] == b[i]:
            continue
        ia, ib = _mov_imm(a[i]), _mov_imm(b[i])
        if ia is not None and ib is not None and a[i] & _MOV_MASK != b[i] & _MOV_MASK:
            if (a[i] ^ b[i]) & ~0xFFF:
                continue
            unique_a, unique_b = unique_a or ia, unique_b or ib
            if (ia, ib) != (unique_a, unique_b):
                raise ValueError(f"고유 ID가 일정하지 않음: {i * 4:#x}")
            movs.append(i * 4)
    if not movs:
        raise ValueError("고유 ID 위치를 찾지 못함")
    for i in range(n):
        if a[i] == (0x20000 | unique_a) and b[i] == (0x20000 | unique_b):
            words.append(i * 4)
    key_a, key_b = boss_key(donor), boss_key(other)
    keys = [m.start(1) for m in _boss_key_sites(donor)]
    if any(other[k:k + 10] != key_b for k in keys):
        raise ValueError("SpotPass 문자열 위치가 두 코드에서 다름")
    return {"unique_id": unique_a, "movs": movs, "words": words, "boss_keys": keys, "boss_key": key_a}


def patch_code(donor: bytes, other: bytes, korean_v9: bytes) -> tuple[bytes, dict]:
    """후기 코드(donor)의 지역 값을 한국판 값으로 바꾼다."""
    sites = region_sites(donor, other)
    if len(sites["movs"]) != 6 or len(sites["words"]) != 1 or len(sites["boss_keys"]) != 2:
        raise ValueError(f"지역 값 개수가 예상과 다름: {sites}")
    korean_key = boss_key(korean_v9)
    if struct.pack("<I", 0x20000 | KOREAN_UNIQUE_ID) not in korean_v9:
        raise ValueError("한국판 코드에 0x00020278이 없음")
    code = bytearray(donor)
    for at in sites["movs"]:
        word = struct.unpack_from("<I", code, at)[0]
        struct.pack_into("<I", code, at, _encode_mov(word, KOREAN_UNIQUE_ID))
    for at in sites["words"]:
        struct.pack_into("<I", code, at, 0x20000 | KOREAN_UNIQUE_ID)
    for at in sites["boss_keys"]:
        code[at:at + 10] = korean_key
    report = {"donor_unique_id": f"{sites['unique_id']:#x}", "korean_unique_id": f"{KOREAN_UNIQUE_ID:#x}",
              "mov_sites": [f"{0x100000 + a:#x}" for a in sites["movs"]],
              "word_sites": [f"{0x100000 + a:#x}" for a in sites["words"]],
              "boss_key": f"{sites['boss_key'].decode()} -> {korean_key.decode()}"}
    return bytes(code), report


TEXT_SIZE = 0x18          # 실행 헤더의 .text 실제 크기 필드


def _wsl_path(path) -> str:
    resolved = str(path.resolve()).replace("\\", "/")
    return f"/mnt/{resolved[0].lower()}{resolved[2:]}"


def compile_hook(source_dir, work_dir, address: int) -> bytes:
    """modules/plaza의 조사 처리 코드를 devkitARM으로 address에 맞춰 링크한 바이트를 돌려준다."""
    import subprocess

    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "hook.ld").write_text(
        "SECTIONS {\n"
        f"  . = {address:#x};\n"
        "  .text : { *(.text.entry) *(.text*) *(.rodata*) }\n"
        "  /DISCARD/ : { *(.data*) *(.bss*) *(.comment) *(.ARM.*) *(.note*) }\n"
        "}\n", "ascii")
    bin_dir = "/opt/devkitpro/devkitARM/bin"
    src, out = _wsl_path(source_dir), _wsl_path(work_dir)
    script = (
        f"set -e; cd {out}; "
        f"{bin_dir}/arm-none-eabi-gcc -marm -mcpu=mpcore -mfloat-abi=soft -Os -ffreestanding "
        f"-fno-builtin -nostdlib -fno-pic -ffunction-sections -c {src}/particle.c -o particle.o; "
        f"{bin_dir}/arm-none-eabi-as -mcpu=mpcore {src}/hook.s -o hook.o; "
        f"{bin_dir}/arm-none-eabi-ld -T hook.ld hook.o particle.o -o hook.elf; "
        f"{bin_dir}/arm-none-eabi-objcopy -O binary -j .text hook.elf hook.bin; "
        f"{bin_dir}/arm-none-eabi-nm hook.elf > hook.map"
    )
    subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-lc", script], check=True)
    symbols = {line.split()[2]: int(line.split()[0], 16)
               for line in (work_dir / "hook.map").read_text().splitlines() if len(line.split()) == 3}
    if symbols.get("plaza_particle_hook") != address:
        raise ValueError("조사 처리 진입점이 빈 공간 시작에 놓이지 않음")
    return (work_dir / "hook.bin").read_bytes()


def _bl(at: int, target: int) -> int:
    offset = (target - (at + 8)) >> 2
    if not -(1 << 23) <= offset < (1 << 23):
        raise ValueError("BL 거리 초과")
    return 0xEB000000 | (offset & 0xFFFFFF)


# 후기 변수 치환 함수의 끝: ldr r0, [r7, #8] / add sp, sp, #0x14 / pop {r4-r11, pc}
_SUBST_EPILOGUE = struct.pack("<3I", 0xE5970008, 0xE28DD014, 0xE8BD8FF0)


def particle_hook_site(code: bytes) -> int:
    """변수 치환 함수 끝(모든 경로가 모이는 곳). 코드 전체에서 한 곳뿐이어야 한다."""
    hits = [m.start() for m in re.finditer(re.escape(_SUBST_EPILOGUE), code) if m.start() % 4 == 0]
    if len(hits) != 1:
        raise ValueError(f"변수 치환 함수 끝을 하나로 정하지 못함: {len(hits)}곳")
    return 0x100000 + hits[0]


def install_particle_hook(code: bytes, header: bytes, blob_for) -> tuple[bytes, bytes, dict]:
    """.text 끝의 빈 공간(쪽 경계까지)에 조사 처리 코드를 넣고 치환 함수 끝에서 부르게 한다.

    blob_for(address) → 그 주소에 링크한 코드 바이트.
    """
    base = 0x100000
    hook_site = particle_hook_site(code)
    text_size = struct.unpack_from("<I", header, TEXT_SIZE)[0]
    text_pages = struct.unpack_from("<I", header, 0x14)[0]
    cave = (base + text_size + 15) & ~15
    limit = base + text_pages * 0x1000
    if struct.unpack_from("<I", code, hook_site - base)[0] != 0xE5970008:
        raise ValueError("조사 처리를 걸 자리가 예상과 다름")
    blob = blob_for(cave)
    if cave + len(blob) > limit or any(code[cave - base:cave - base + len(blob)]):
        raise ValueError(f"빈 공간 부족 또는 비어 있지 않음: {len(blob)}바이트")
    patched = bytearray(code)
    patched[cave - base:cave - base + len(blob)] = blob
    struct.pack_into("<I", patched, hook_site - base, _bl(hook_site, cave))
    new_header = bytearray(header)
    struct.pack_into("<I", new_header, TEXT_SIZE, cave + len(blob) - base)
    return bytes(patched), bytes(new_header), {"hook_site": f"{hook_site:#x}", "cave": f"{cave:#x}",
                                              "bytes": len(blob), "free": limit - cave - len(blob)}


# 1세대 게임 "패치" 안내(대화 27번) 조건: ldrsb r0, [r4, #0x24] / ands r0, r0, r6 / strb r0, [r4, #0x24]
_MEET3_CONDITION = struct.pack("<3I", 0xE1D402D4, 0xE0100006, 0xE5C40024)
_MEET3_DIALOG = 0xE3A0101B          # mov r1, #0x1b
_MOVS_R0_0 = 0xE3B00000             # movs r0, #0


def skip_meet3_patch_prompt(code: bytes) -> tuple[bytes, dict]:
    """정발 v9 세이브를 옮긴 뒤 뜨는 "구입하신 게임의 업데이트가 있습니다" 안내를 끈다.

    후기 코드는 v3 시절(meet3) 세이브를 옮길 때 플래그 0x200을 세우고, 구입한 게임이 하나라도
    있으면 콘텐츠 버전과 관계없이 e숍에서 1세대 게임(정원·미궁·슈팅) 2.0 콘텐츠를 받으려 한다.
    한국 e숍은 닫혀 있어 항상 "업데이트에 실패했어요 → 구입하신 게임을 플레이할 수 없습니다"로
    끝난다. 이 빌드의 DLC에는 2.0 콘텐츠가 이미 들어 있고, 실제로 게임을 막는 것은 따로 도는
    version.txt 검사(슬롯별 요구 버전 표)이므로, 안내 조건만 거짓으로 만든다. 플래그는 원래대로 지워진다.
    """
    hits = [m.start() for m in re.finditer(re.escape(_MEET3_CONDITION), code) if m.start() % 4 == 0]
    if len(hits) != 1:
        raise ValueError(f"패치 안내 조건을 하나로 정하지 못함: {len(hits)}곳")
    at = hits[0] + 4
    window = code[at + 8:at + 40]
    following = struct.unpack(f"<{len(window) // 4}I", window[:len(window) // 4 * 4])
    if _MEET3_DIALOG not in following:
        raise ValueError("패치 안내 조건 뒤에 대화 27번 호출이 없음")
    patched = bytearray(code)
    struct.pack_into("<I", patched, at, _MOVS_R0_0)
    return bytes(patched), {"meet3_patch_prompt": f"{0x100000 + at:#x}"}


AM_LIST_HEADER = 0x10030142     # am:app ListDLCContentInfos(일반 인자 5, 변환 인자 2)
AM_FIND_HEADER = 0x10020104     # am:app FindDLCContentInfos(일반 인자 4, 변환 인자 4)
_PUSH_R0_R6_LR = 0xE92D407F     # push {r0-r6, lr}: 두 IPC 함수의 첫 명령


def compile_rights(source_dir, work_dir, address: int, list_stub: int, find_stub: int) -> tuple[bytes, dict[str, int]]:
    """modules/plaza/rights.c를 devkitARM으로 address에 맞춰 링크한다. (바이트, 기호 → 주소)를 돌려준다.

    list_stub·find_stub는 실행부에 있는 두 IPC 함수의 주소다(rights.c가 그대로 부른다).
    """
    import subprocess

    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "rights.ld").write_text(
        "SECTIONS {\n"
        f"  plaza_am_list = {list_stub:#x};\n"
        f"  plaza_am_find = {find_stub:#x};\n"
        f"  . = {address:#x};\n"
        "  .text : { *(.text*) *(.rodata*) }\n"
        "  .refused : { *(.data*) *(.bss*) *(COMMON) }\n"
        "  /DISCARD/ : { *(.comment) *(.ARM.*) *(.note*) }\n"
        "}\n", "ascii")
    bin_dir = "/opt/devkitpro/devkitARM/bin"
    src, out = _wsl_path(source_dir), _wsl_path(work_dir)
    script = (
        f"set -e; cd {out}; "
        f"{bin_dir}/arm-none-eabi-gcc -marm -mcpu=mpcore -mfloat-abi=soft -Os -ffreestanding "
        f"-fno-builtin -nostdlib -fno-pic -ffunction-sections -c {src}/rights.c -o rights.o; "
        f"{bin_dir}/arm-none-eabi-ld -T rights.ld rights.o -o rights.elf; "
        f"{bin_dir}/arm-none-eabi-objcopy -O binary -j .text rights.elf rights.bin; "
        f"{bin_dir}/arm-none-eabi-nm rights.elf > rights.map; "
        f"{bin_dir}/arm-none-eabi-size -A rights.elf > rights.size"
    )
    subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-lc", script], check=True)
    symbols = {line.split()[2]: int(line.split()[0], 16)
               for line in (work_dir / "rights.map").read_text().splitlines() if len(line.split()) == 3}
    blob = (work_dir / "rights.bin").read_bytes()
    for name in ("plaza_list_rights", "plaza_find_rights"):
        if not address <= symbols.get(name, 0) < address + len(blob) or symbols[name] % 4:
            raise ValueError(f"{name}이 빈 공간 안에 놓이지 않음")
    sizes = {line.split()[0]: int(line.split()[1]) for line in (work_dir / "rights.size").read_text().splitlines()
             if len(line.split()) == 3 and line.split()[1].isdigit()}
    if sizes.get(".refused", 0):
        raise ValueError("권한 표시 처리에 쓰기 데이터가 들어 있음(빈 공간은 실행 전용)")
    return blob, symbols


def _ipc_stub(code: bytes, header: int) -> int:
    """IPC 머리값 header를 리터럴로 쓰는 함수의 시작 주소. 코드 전체에서 한 곳뿐이어야 한다."""
    base = 0x100000
    hits = [m.start() for m in re.finditer(re.escape(struct.pack("<I", header)), code) if m.start() % 4 == 0]
    if len(hits) != 1:
        raise ValueError(f"IPC 머리값 {header:#010x}을 하나로 정하지 못함: {len(hits)}곳")
    literal = hits[0]
    for at in range(literal - 4, max(literal - 0x84, -4), -4):
        if struct.unpack_from("<I", code, at)[0] != _PUSH_R0_R6_LR:
            continue
        # 함수 안에서 그 리터럴을 pc 기준으로 읽는 ldr가 있어야 한다
        for site in range(at, literal, 4):
            word = struct.unpack_from("<I", code, site)[0]
            if word & 0xFFFF0000 == 0xE59F0000 and site + 8 + (word & 0xFFF) == literal:
                return base + at
        break
    raise ValueError(f"IPC 머리값 {header:#010x}을 쓰는 함수의 시작을 찾지 못함")


def _sole_call(code: bytes, target: int) -> int:
    """target으로 가는 분기가 `bl` 하나뿐이고 주소를 값으로 쥔 곳도 없을 때, 그 bl의 주소."""
    from array import array

    base = 0x100000
    words = array("I")
    words.frombytes(code[:len(code) // 4 * 4])
    if words.itemsize != 4:
        raise ValueError("32비트 배열을 쓸 수 없음")
    calls = []
    for index, word in enumerate(words):
        if word == target:
            raise ValueError(f"{target:#x}을 값으로 쥔 곳이 있음: {base + index * 4:#x}")
        if word & 0x0E000000 != 0x0A000000 or word >> 28 == 0xF:
            continue
        offset = word & 0xFFFFFF
        if offset & 0x800000:
            offset -= 0x1000000
        if base + index * 4 + 8 + offset * 4 == target:
            calls.append((base + index * 4, word))
    if len(calls) != 1 or calls[0][1] >> 24 != 0xEB:
        raise ValueError(f"{target:#x}을 부르는 곳을 하나로 정하지 못함: {[hex(a) for a, _ in calls]}")
    return calls[0][0]


def rights_hook_sites(code: bytes) -> dict[str, int]:
    """추가 콘텐츠 정보를 받는 두 IPC 함수와, 그 함수를 부르는 한 곳씩."""
    list_stub, find_stub = _ipc_stub(code, AM_LIST_HEADER), _ipc_stub(code, AM_FIND_HEADER)
    return {"list_stub": list_stub, "find_stub": find_stub,
            "list_call": _sole_call(code, list_stub), "find_call": _sole_call(code, find_stub)}


def install_rights_hook(code: bytes, header: bytes, blob_for) -> tuple[bytes, bytes, dict]:
    """.text 끝의 빈 공간에 권한 표시 처리(modules/plaza/rights.c)를 넣고 두 IPC 호출을 그쪽으로 돌린다.

    왜: 순정 AM은 추가 콘텐츠 목록의 ｢구입함｣ 표시를 그 타이틀의 첫 티켓으로만 채운다. 본체에 다른 티켓이 먼저 있으면
    이 빌드의 추가 게임이 ｢구입 안 함｣으로 보여 열리지 않는다(docs/TESTING.md T112).

    blob_for(address, list_stub, find_stub) → (그 주소에 링크한 코드 바이트, 기호 → 주소).
    조사 처리(install_particle_hook)를 넣은 뒤에 불러도 된다: 빈 공간은 그때의 .text 끝에서 시작한다.
    """
    base = 0x100000
    sites = rights_hook_sites(code)
    text_size = struct.unpack_from("<I", header, TEXT_SIZE)[0]
    text_pages = struct.unpack_from("<I", header, 0x14)[0]
    cave = (base + text_size + 15) & ~15
    limit = base + text_pages * 0x1000
    blob, symbols = blob_for(cave, sites["list_stub"], sites["find_stub"])
    if cave + len(blob) > limit or any(code[cave - base:cave - base + len(blob)]):
        raise ValueError(f"빈 공간 부족 또는 비어 있지 않음: {len(blob)}바이트")
    patched = bytearray(code)
    patched[cave - base:cave - base + len(blob)] = blob
    for call, name in (("list_call", "plaza_list_rights"), ("find_call", "plaza_find_rights")):
        struct.pack_into("<I", patched, sites[call] - base, _bl(sites[call], symbols[name]))
    new_header = bytearray(header)
    struct.pack_into("<I", new_header, TEXT_SIZE, cave + len(blob) - base)
    report = {name: f"{value:#x}" for name, value in sites.items()}
    report.update({"cave": f"{cave:#x}", "bytes": len(blob), "free": limit - cave - len(blob),
                   "list_hook": f"{symbols['plaza_list_rights']:#x}", "find_hook": f"{symbols['plaza_find_rights']:#x}"})
    return bytes(patched), bytes(new_header), report


def korean_exheader(donor: bytes, korean_v9: bytes) -> bytes:
    """후기 실행 헤더에 한국판 타이틀·세이브·확장 데이터 ID를 넣는다.

    코드 배치, 스택, 의존 모듈, 서비스 권한, New 3DS 설정은 후기판 그대로 둔다.
    """
    if len(donor) != 0x800 or len(korean_v9) != 0x800 or donor[:8] != korean_v9[:8]:
        raise ValueError("광장 실행 헤더가 아님")
    header = bytearray(donor)
    for start, size in ((0x1C8, 8),    # 점프 ID
                        (0x200, 8),    # 프로그램 ID
                        (0x230, 8),    # 확장 데이터 ID
                        (0x238, 8),    # 시스템 세이브 ID
                        (0x600, 8)):   # 접근 기술자의 프로그램 ID
        header[start:start + size] = korean_v9[start:start + size]
    return bytes(header)
