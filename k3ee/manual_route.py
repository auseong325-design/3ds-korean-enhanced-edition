"""전자 설명서가 어느 타이틀의 설명서(콘텐츠 1)를 여는지: 한국판 HOME 메뉴·설명서 보기·NS의 정적 분석을 unicorn으로 재현한다.

경로(2026-11-30 분석, docs/MANUAL.md 5절):
1. HOME 메뉴(000400300000A902 v15361)
   - 아이콘의 ｢설명서｣: 상태 0xD4 처리(0x2B7F14)에서 객체 +0x3CF8이 비어 있으면 아이콘 목록의 타이틀(본편 ID)을 넘긴다.
   - HOME 메뉴 설정의 ｢HOME 메뉴 설명서｣: 0x28129C에서 시스템 앱 표(0x2254CC) 0x1B번 고유 ID 0x2D7로 ID를 만들고,
     New 3DS면(0x2328D8) 하위에 0x20000000을 더해 000400102002D700(구형이면 000400100002D700). 0x2D2224가 +0x3CF8에 저장하고
     상태 0xD4 → 0x2B7F14가 그 ID를 그대로 설명서 보기(AppID 0x115, 0x224490)에 넘긴다. 업데이트 ID 식(0x2262A4)은 이 길에 없다.
2. 설명서 보기(000400300000AC02 v6144): ns:c LockSpecialContent(0x148030 → 0x166264, IPC 0x00010100)를 부른 뒤 man:을 붙인다.
   스스로 업데이트 ID를 만들지 않는다(0004000E 상수가 없다).
3. NS(0004013000008002 v23553): LockSpecialContent(명령 1, 0x116BA0)가 0x111454로 ｢업데이트를 쓸지｣ 정한다.
   고유 ID(하위 >> 8의 20비트)가 0x300 이상(0xF8000~0xFEFFF 제외, 0xFF400 미만)이거나 0x208·0x218·0x228·0x268·0x278·0x288
   (각 지역 엇갈림 Mii 광장)일 때만 업데이트 ID(0x111368: 0004000E + 하위의 맨 위 니블을 지운 값)를 AM에 묻고, 업데이트 버전이 더 높으면 그것을 쓴다.
   HOME 메뉴 설명서(0x2D7)·본체 설정(0x270)은 업데이트를 묻지도 않는다 → 어떤 업데이트 ID로 깔아도 본편 설명서가 뜬다(정적 결론, 실기 미검증).
"""
from __future__ import annotations

import struct
from pathlib import Path

from .paths import EXTRACTED

HOME_CODE = EXTRACTED / "kor" / "000400300000A902_v15361" / "exefs" / "code.bin"
NS_CODE = EXTRACTED / "common" / "0004013000008002_v23553" / "exefs" / "code.bin"
VIEWER_CODE = EXTRACTED / "other" / "000400300000AC02_v6144" / "exefs" / "code.bin"

BASE, STOP, STACK, ARG = 0x100000, 0x0FF00000, 0x0E000000, 0x0D000000
KOREA = 5

# HOME 메뉴
HOME_SYSTEM_APP_ID = 0x2254CC        # (표 번호) → 시스템 앱 고유 ID(지역별)
HOME_REGION_CALL = 0x2254D8          # 그 안의 본체 지역 조회 bl
HOME_UPDATE_FORMULA = 0x2262A4       # 아이콘용 업데이트 ID 식
HOME_MANUAL_LAUNCH = (0x28129C, 0x281364)   # HOME 메뉴 설정 → HOME 메뉴 설명서: ID 만들기
HOME_MANUAL_REGION_CALL = 0x2812B4
HOME_MANUAL_NEW3DS_CALL = 0x2812C8
HOME_MANUAL_INDEX = 0x1B
# NS
NS_USES_UPDATE = 0x111454
NS_UPDATE_FORMULA = 0x111368
NS_AM_LOOKUP = 0x114C74
# 설명서 보기
VIEWER_LOCK_SPECIAL_CONTENT = 0x166264
VIEWER_LOCK_HEADER = 0x00010100


def _machine(code: bytes):
    from unicorn import UC_ARCH_ARM, UC_MODE_ARM, Uc
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(BASE, (len(code) + 0xFFFF) & ~0xFFF)
    uc.mem_write(BASE, code)
    for addr in (STOP, ARG):
        uc.mem_map(addr, 0x1000)
    uc.mem_map(STACK - 0x10000, 0x10000)
    return uc


def _call(uc, addr: int, *args: int, count: int = 20000):
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_SP)
    for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
        uc.reg_write(reg, val)
    uc.reg_write(UC_ARM_REG_SP, STACK - 0x200)
    uc.reg_write(UC_ARM_REG_LR, STOP)
    uc.emu_start(addr, STOP, count=count)
    return uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)


def _mov_r0(value: int) -> bytes:
    return struct.pack("<I", 0xE3A00000 | value)


def home_machine(region: int = KOREA):
    uc = _machine(HOME_CODE.read_bytes())
    uc.mem_write(HOME_REGION_CALL, _mov_r0(region))
    return uc


def home_system_app_id(index: int, region: int = KOREA) -> int:
    return _call(home_machine(region), HOME_SYSTEM_APP_ID, index)[0]


def home_update_formula(title_id: int) -> int:
    low, high = _call(home_machine(), HOME_UPDATE_FORMULA, 0, 0, title_id & 0xFFFFFFFF, title_id >> 32)
    return (high << 32) | low


def home_manual_launch_title(is_new3ds: bool, region: int = KOREA) -> tuple[int, int]:
    """HOME 메뉴 설정 → ｢HOME 메뉴 설명서｣가 실행하고 설명서 보기에 그대로 넘기는 (타이틀 ID, 매체)."""
    from unicorn.arm_const import UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_SP
    uc = home_machine(region)
    uc.mem_write(HOME_MANUAL_REGION_CALL, _mov_r0(region))
    uc.mem_write(HOME_MANUAL_NEW3DS_CALL, _mov_r0(int(is_new3ds)))
    uc.reg_write(UC_ARM_REG_R8, 0)                       # 매체: NAND
    uc.reg_write(UC_ARM_REG_SP, STACK - 0x200)
    uc.emu_start(HOME_MANUAL_LAUNCH[0], HOME_MANUAL_LAUNCH[1], count=200)
    low, high, media = (uc.reg_read(r) for r in (UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8))
    return (high << 32) | low, media


def ns_update_formula(title_id: int) -> int:
    uc = _machine(NS_CODE.read_bytes())
    uc.mem_write(ARG, struct.pack("<QB", title_id, 0))
    _call(uc, NS_UPDATE_FORMULA, ARG + 0x100, ARG, count=100)
    return struct.unpack("<Q", bytes(uc.mem_read(ARG + 0x100, 8)))[0]


def ns_lock_uses_update(title_id: int, update_version: int = 1024, base_version: int = 32) -> dict:
    """NS의 0x111454를 돌린다. {'lookups': [...], 'uses_update': bool}.

    0x114C74는 pm:app 명령 8(GetTitleExheaderFlags, IPC 0x00080100, 핸들 0x124290 = ｢pm:app｣)이다. 두 번째 출력(8바이트)은 그 타이틀
    확장 헤더의 SystemInfoFlags이고 0x111454는 그 두 번째 워드의 위 16비트 = **remaster 버전(확장 헤더 SCI +0x0E)**을 읽어
    업데이트 > 본편(부호 없음)일 때만 1을 낸다(0x111530 cmp / movhi). 그래서 update_version·base_version은 TMD 버전이 아니라
    확장 헤더의 remaster 버전이다. 가로챈 조회는 물은 타이틀을 적고, 첫 조회(업데이트, SD)에 update_version, 둘째(본편)에 base_version을 돌려준다."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2
    uc = _machine(NS_CODE.read_bytes())
    uc.mem_write(ARG, struct.pack("<QB", title_id, 0))
    lookups: list[dict] = []

    def hook(uc, address, size, _):
        tid, media = struct.unpack("<QB", bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R2), 9)))
        lookups.append({"title": f"{tid:016X}", "media": "sd" if media == 1 else "nand"})
        version = update_version if len(lookups) == 1 else base_version
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<II", 0, version << 16))
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook, begin=NS_AM_LOOKUP, end=NS_AM_LOOKUP)
    result = _call(uc, NS_USES_UPDATE, ARG)[0]
    return {"lookups": lookups, "uses_update": bool(result)}


def ns_uses_update_cxi(title_id: int, update_cxi: bytes, base_exheader: bytes) -> dict:
    """업데이트 CIA의 콘텐츠 0(평문 CXI)과 본편 확장 헤더로 NS 판단을 재현한다(두 remaster 버전을 실제 파일에서 읽는다)."""
    from .update_version import REMASTER, remaster
    update_remaster = remaster(update_cxi)
    base_remaster = struct.unpack_from("<H", base_exheader, REMASTER)[0]
    result = ns_lock_uses_update(title_id, update_remaster, base_remaster)
    result.update(update_remaster=update_remaster, base_remaster=base_remaster)
    return result


def viewer_has_update_logic() -> dict:
    """설명서 보기 코드에 업데이트 ID 상수(0004000E)가 있는지, LockSpecialContent 요청(IPC 머리)이 있는지."""
    code = VIEWER_CODE.read_bytes()
    words = [struct.unpack_from("<I", code, i)[0] for i in range(0, len(code) - 3, 4)]
    return {"has_0004000E": 0x0004000E in words,
            "lock_special_content_header_at": [hex(BASE + 4 * i) for i, w in enumerate(words) if w == VIEWER_LOCK_HEADER][:4]}


def available() -> bool:
    return HOME_CODE.exists() and NS_CODE.exists() and VIEWER_CODE.exists()
