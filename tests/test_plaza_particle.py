"""modules/plaza의 조사 처리 코드를 실제로 컴파일해 unicorn에서 돌린다(WSL devkitARM 필요)."""
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from k3ee.plaza_port import compile_hook

ROOT = Path(__file__).resolve().parents[1]
CAVE = 0x00ED3750
RED = "\x01￿ｋｋ￿"      # [System:Color name="red" ]의 실행 중 모습
END = "\x01．ｳ～￿"      # [/System:Color]


def _have_devkitarm():
    if not shutil.which("wsl"):
        return False
    probe = subprocess.run(["wsl", "-d", "Ubuntu", "--", "test", "-x",
                            "/opt/devkitpro/devkitARM/bin/arm-none-eabi-gcc"], capture_output=True)
    return probe.returncode == 0


pytestmark = pytest.mark.skipif(not _have_devkitarm(), reason="WSL devkitARM 없음")


@pytest.fixture(scope="module")
def blob(tmp_path_factory):
    return compile_hook(ROOT / "modules/plaza", tmp_path_factory.mktemp("hook"), CAVE)


@pytest.fixture(autouse=True)
def _quiet_faulthandler():
    """unicorn은 Windows에서 내부 예외로 메모리를 잡는데, faulthandler가 이를 치명 오류처럼 찍는다."""
    import faulthandler
    import sys

    was = faulthandler.is_enabled()
    faulthandler.disable()
    yield
    if was:
        faulthandler.enable(file=sys.__stderr__)


def run(blob, text, refcount=0):
    from unicorn import UC_ARCH_ARM, UC_MODE_ARM, Uc
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R7, UC_ARM_REG_SP

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x00ED3000, 0x2000)
    uc.mem_write(CAVE, blob)
    uc.mem_map(0x10000000, 0x10000)          # 스택·데이터
    data = text.encode("utf-16-le") + b"\0\0"
    header = struct.pack("<3i", refcount, len(text) + 8, len(text))
    buf = 0x10001000
    uc.mem_write(buf - 12, header + data)
    self_ptr = 0x10000100
    uc.mem_write(self_ptr + 8, struct.pack("<I", buf))
    uc.reg_write(UC_ARM_REG_R7, self_ptr)
    uc.reg_write(UC_ARM_REG_SP, 0x1000F000)
    stop = 0x10000010
    uc.reg_write(UC_ARM_REG_LR, stop)
    uc.emu_start(CAVE, stop, count=200000)
    length = struct.unpack("<i", uc.mem_read(buf - 4, 4))[0]
    return bytes(uc.mem_read(buf, length * 2)).decode("utf-16-le")


@pytest.mark.parametrize("text, expected", [
    ('엇갈림 슈팅[Kor:Particle char="wo" ] 플레이', "엇갈림 슈팅을 플레이"),
    ('엇갈림 낚시[Kor:Particle char="wo" ] 플레이', "엇갈림 낚시를 플레이"),
    ('「배틀」\r\n[Kor:Particle char="wo" ] 달성!', "「배틀」\r\n을 달성!"),
    ('[System:Color name="red" ]구역[/System:Color][Kor:Particle char="ha" ] 평화', '[System:Color name="red" ]구역[/System:Color]은 평화'),
    ('서울[Kor:Particle char="ni" ]로', "서울로"),
    ('부산[Kor:Particle char="ni" ]로', "부산으로"),
    ('3[Kor:Particle char="ga" ] 있다', "3이 있다"),
    ('2[Kor:Particle char="ga" ] 있다', "2가 있다"),
    ('Mii[Kor:Particle char="to" ] 함께', "Mii와 함께"),
    ('철수[Kor:Particle char="ya" ]라고', "철수라고"),
    ('길동[Kor:Particle char="san" ]!', "길동아!"),
    ('이름[Kor:Particle ] 끝', "이름 끝"),
    ("조사 없음", "조사 없음"),
    # 실행 중 색 표시는 이진 제어열이다(Azahar에서 읽은 실제 선물 문구).
    (RED + "엇갈림 낚시 말풍선" + END + '[Kor:Particle char="wo" ]\r\n선물할게요!',
     RED + "엇갈림 낚시 말풍선" + END + "을\r\n선물할게요!"),
    ("보너스로\r\n" + RED + "크루저 모자" + END + '[Kor:Particle char="wo" ]\r\n선물할게요!',
     "보너스로\r\n" + RED + "크루저 모자" + END + "를\r\n선물할게요!"),
    ("슈팅" + END + '[Kor:Particle char="ga" ]', "슈팅" + END + "이"),
])
def test_particles_follow_final_consonant(blob, text, expected):
    assert run(blob, text) == expected


def test_shared_string_is_left_alone(blob):
    text = '슈팅[Kor:Particle char="wo" ]'
    assert run(blob, text, refcount=1) == text
