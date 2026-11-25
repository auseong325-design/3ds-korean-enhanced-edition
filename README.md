# 3DS Korean Enhanced Edition

닌텐도 3DS 한국판 기능 복원 프로젝트 (작업명 — 폴더 이름을 따랐고 바꿀 수 있다).

한국 정발 3DS(KOR, 펌웨어 11.16.0-42K)를 한국판 그대로 유지하면서, 한국판에서 꺼져 있거나
제공되지 않았던 시스템 기능을 되살리고 기존 복원 서비스(Pretendo 등)와 함께 쓸 수 있게 한다.
기존 프로젝트를 대체하거나 묶는 통합팩이 아니라, **한국판에서 그것들이 동작하도록 본체 쪽을 보완하는 패치 모음**이다.

- 구상·로드맵: [docs/PLAN.md](docs/PLAN.md)
- 조사 근거와 선행 프로젝트: [docs/RESEARCH.md](docs/RESEARCH.md)
- 정적 분석 결과: [docs/ANALYSIS.md](docs/ANALYSIS.md)
- 실기 시험 절차와 기록: [docs/TESTING.md](docs/TESTING.md)
- 소유자 준비물(본체에서 뽑을 것): [docs/DUMPING.md](docs/DUMPING.md)
- 작업 규칙: [AGENTS.md](AGENTS.md)
- 라이선스: 자체 코드는 [GPL-3.0](LICENSE)

## 현재 상태 (2026-11-26)

한국판 New 3DS XL 실기(EmuNAND·SysNAND 공용 SD)에서 확인된 것:

- 본체 설정의 ｢닌텐도 네트워크 ID 설정｣ → 미국판 NNID 설정 실행 → **Pretendo 계정(PNID) 연결**, 화면 전체 한국어
- HOME 메뉴 **미버스 아이콘**(터치·십자키·A·배너·실행 연출) → 일본판 미버스 애플릿 → **Juxtaposition 접속**, 한글·요일 표시, 손글씨 입력 한국어
- **microSD 관리**(New 3DS) 한국어, 실행 중 전원 버튼 크래시 수정
- HOME 메뉴 **테마 변경**(순정 구조 기준 직접 패치). 배지는 데이터가 없어 미확인

닌텐도 타이틀은 CDN 원본을 그대로 설치하고, 고치는 것은 전부 Luma 경로의 `code.ips`·RomFS 교체 파일이다.
모듈은 `modules/`, 근거는 [docs/ANALYSIS.md](docs/ANALYSIS.md), 시험 경과는 [docs/TESTING.md](docs/TESTING.md).

## 빠른 시작

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe scripts\setup_tools.py --all     # tools/에 ctrtool·makerom·armips·Ghidra 등
.venv\Scripts\python.exe scripts\check_env.py             # 도구·키·타이틀 점검
```

boot9.bin을 `workspace\private\`에 둔 뒤:

```powershell
.venv\Scripts\python.exe scripts\fetch_nus.py --group pnid --group home --group kor-base --group sysmodules --group mcopy
.venv\Scripts\python.exe scripts\build_modules.py           # modules/ → workspace\build\dist\sd\luma\...
.venv\Scripts\python.exe scripts\deploy_sd.py D:\ --dry-run # SD에 올릴 내용 미리보기
.venv\Scripts\python.exe scripts\deploy_sd.py D:\           # 올리기(백업·병합 포함). --remove 로 되돌리기
```

CIA(`cias/k3ee/`)는 본체에서 FBI로 설치한다.

## 구조

```text
AGENTS.md            작업 규칙
configs/titles.json  타이틀 ID 목록과 그룹 (3dbrew·ninupdates 대조)
configs/tools.lock.json  PC 도구 고정 버전
k3ee/                공용 Python 모듈 (추출, code.bin→ELF, IPS, LZ11·darc·MSBT 읽기/쓰기, 모듈 빌드)
modules/<이름>/      기능 모듈: module.json, armips 패치, 한국어 문자열 → Luma용 code.bps·RomFS 교체 파일
scripts/             fetch_nus · extract_title · code2elf · setup_tools · check_env · build_modules · make_cia · deploy_sd · build_font
scripts/analysis/    정적 분석 도구 (역어셈블, 참조 검색, Ghidra headless, NS 표 에뮬레이션)
scripts/gm9/         GodMode9용 본체 덤프 스크립트
tests/               단위 테스트
workspace/ tools/ external/   Git 제외: 덤프·추출물·키 / 받은 도구 / 선행 프로젝트 소스
```
