"""cargo test용 티켓 자료를 만든다: 시험용 RSA 키로 서명한 "본체 귀속 티켓" 두 장과 그 키의 공개 값.

    .venv\\Scripts\\python.exe apps\\k3ee-rs\\testdata\\make.py

닌텐도의 키가 아니다. 시험 빌드(cfg(test))만 이 공개 키를 서명 확인에 함께 쓴다. 개인 키는 남기지 않으므로
다시 만들면 세 파일이 함께 바뀐다. 실제 닌텐도 서명의 확인은 tests/test_tool_rs.py가 CDN의 cetk와 소유자 본체의 ticket.db로 한다.
"""
from pathlib import Path

from Cryptodome.Hash import SHA256
from Cryptodome.PublicKey import RSA
from Cryptodome.Signature import pkcs1_15

HERE = Path(__file__).resolve().parent
UPDATE = 0x0004000E00027800
RIGHTS = bytes.fromhex("00010014000000ac000000140001001400000000000000280000000100000084000000840003000000000000") + b"\xff" * 0x80


def ticket(key, tid: int, ticket_id: int, console: int) -> bytes:
    body = bytearray(0x210)
    body[:0x1A] = b"Root-CA00000003-XS0000000c"
    body[0x7C] = 1  # 티켓 형식 판
    body[0x7F:0x8F] = bytes(range(16))  # 타이틀 키 자리
    body[0x90:0x98] = ticket_id.to_bytes(8, "big")
    body[0x98:0x9C] = console.to_bytes(4, "big")
    body[0x9C:0xA4] = tid.to_bytes(8, "big")
    body[0x164:0x164 + len(RIGHTS)] = RIGHTS
    signature = pkcs1_15.new(key).sign(SHA256.new(bytes(body)))
    data = bytes.fromhex("00010004") + signature + bytes(0x3C) + bytes(body)
    assert len(data) == 0x350
    return data


def main() -> None:
    key = RSA.generate(2048)
    (HERE / "test-xs-modulus.bin").write_bytes(key.n.to_bytes(256, "big"))
    (HERE / "personal-1.tik").write_bytes(ticket(key, UPDATE, 0x0004AAAA00000001, 0x12345678))
    (HERE / "personal-2.tik").write_bytes(ticket(key, UPDATE, 0x0004AAAA00000002, 0x12345678))
    print("만듦:", ", ".join(sorted(p.name for p in HERE.glob("*.*") if p.suffix != ".py")))


if __name__ == "__main__":
    main()
