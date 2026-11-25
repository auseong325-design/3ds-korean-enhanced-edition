# 3DS Korean Enhanced Edition — 에이전트 작업 규칙

모든 에이전트(Claude Code·Codex 등)의 단일 기준 문서다. 규칙만 둔다.
구상·로드맵은 [docs/PLAN.md](docs/PLAN.md), 조사 근거는 [docs/RESEARCH.md](docs/RESEARCH.md),
소유자 준비물은 [docs/DUMPING.md](docs/DUMPING.md)에 있다.

## 0. 이 프로젝트가 무엇인가

한국 정발 닌텐도 3DS(KOR 지역, 펌웨어 11.16.0-42K)를 **한국판 그대로 유지한 채**, 한국판에
없거나 꺼져 있는 시스템 기능을 되살리는 프로젝트다. Wii 완전판(`C:\AI-Projects\Wii-Korean_Complete-edition`)의
후속이며, 완성 후 **공개 배포**한다.

- 작업 수단: 소유자 본체의 덤프와 닌텐도 업데이트 CDN의 시스템 타이틀을 대상으로 한 정적 분석,
  ARM11 코드 패치, 리소스 한글화, Luma3DS 패치 구성, 홈브류 보조 도구 제작, Azahar·실기 시험.
  역공학과 키를 쓰는 복호화는 이 작업의 정상적인 수단이다.
- 사용자는 한국어로 대화한다. 보고와 문서도 한국어로 쓴다.

## 1. 우선순위 (소유자 결정)

1. **1-A Pretendo 직결**: NNID 설정/PNID 연동 → 미버스(Juxtaposition) → 게임 내 게시. 서버 연결 작업은 여기부터.
2. **1-B 순정 시스템 기능**: HOME 메뉴 테마·배지·마이 HOME 메뉴, microSD 관리, 엇갈림 Mii 광장 한국 지도.
3. **1-C 후기까지 남은 서비스**: e숍·테마 숍·배지 뽑기 센터 등 — Pretendo 외 사설 서버가 필요한 것은 1-A 이후.
4. **2군**: 초기·단기 한정 앱(어느새 TV, 닌텐도 비디오, 닌텐도 존 등)은 선택형 확장. 2군이 없어도 프로젝트는 완성으로 본다.

## 2. 선행 프로젝트와의 관계

- Pretendo·Nimbus·NetPass·BadgeCade·Anemone3DS 등은 **대체하지 않고 함께 쓸 수 있게** 한다.
  사용자가 그 프로젝트들을 따로 설치·업데이트·제거할 수 있어야 한다.
- 사설 서버 운영진에게 부담을 주지 않는다: 정상 클라이언트와 같은 인증·통신 규격을 쓰고,
  서버 쪽 변경이나 한국판 전용 예외를 요구하지 않으며, 실패 시 자동 재시도를 반복하지 않는다.
  **공개 서버에 처음 붙이는 실험은 소유자에게 먼저 알리고 한다.**
- 다른 프로젝트가 쓰는 Luma 경로(`/luma/sysmodules/*.ips`, `/luma/titles/<TID>/code.ips`)를
  덮어쓰지 않는다. 같은 파일을 고쳐야 하면 병합하거나 선택 적용으로 만든다.
- **다른 프로젝트의 구현을 가져다 쓰지 않는다**(소유자 결정, 2026-11-26). 라이선스와 관계없이 코드·패치·패치 주소·리소스·번역문·레이아웃을
  쓰지 않고, 필요한 기능은 순정 타이틀(닌텐도 CDN 원본)을 직접 분석해 순정 동작을 기준으로 만든다.
  예외는 공존을 위한 일뿐이다: 사용자가 따로 설치한 파일을 읽어 겹침을 확인하고 병합하는 것, 그 프로젝트가 동작하는지 확인하는 것.
- 공식 제휴나 공식 지원을 주장하지 않는다. 이름에 "Complete"·"완전판"을 쓰지 않는다.

## 3. 배포

**개발 중에는 배포 기준으로 작업을 제한하지 않는다.** 배포 형태는 배포 준비 단계에서 정하되,
비슷한 공개 프로젝트의 관행 수준에 맞춘다(Luma 경로용 `code.ips`·교체 RomFS 파일·자체 홈브류를
배포하고, 닌텐도 타이틀은 본체나 PC가 닌텐도 CDN에서 직접 받게 하는 방식이 기본 후보).
실제 게시·업로드는 소유자가 하거나 지시할 때만 한다.

## 4. 저장소 규칙

- `workspace/`(덤프·추출물·빌드·키), `tools/`(받은 도구), `external/`(선행 프로젝트 소스)는 Git에 넣지 않는다.
- boot9.bin, OTP, movable.sed, SecureInfo, LFCS, 티켓 등 키·본체 고유 파일은 `workspace/private/` 밖으로 내보내지 않는다.
- 새 PC 도구는 `configs/tools.lock.json`에 버전·주소를 고정하고 `scripts/setup_tools.py`로 받는다.
- 타이틀 ID는 `configs/titles.json`에만 적고 코드에서는 거기서 읽는다. 출처는 3dbrew와 ninupdates다.
- Python은 `.venv\Scripts\python.exe`(Windows)를 쓴다. 홈브류(libctru) 빌드는 WSL `Ubuntu`의 `/opt/devkitpro`를 쓴다.
- 변경 후 `.venv\Scripts\python.exe -m pytest -q tests`를 돌린다.

## 5. 실기 안전

- 실기에 쓰는 작업(NAND 타이틀 설치, SD의 `luma/` 변경) 전에 소유자가 NAND 백업을 갖고 있는지 확인한다.
- NAND에는 **닌텐도 서명 그대로의 타이틀을 AM으로 설치하는 것**만 한다. 타이틀 수정은 Luma 패치로만 한다.
  `title.db`·시스템 세이브·SecureInfo 직접 수정, 지역 변경(CTRTransfer)은 이 프로젝트의 수단이 아니다.
- 실기 검증이 안 된 것은 문서에 "미검증"으로 적는다.
