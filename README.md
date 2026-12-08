# 3DS Korean Enhanced Edition

닌텐도 3DS 한국판 기능 복원 프로젝트 (작업명 — 폴더 이름을 따랐고 바꿀 수 있다).

한국 정발 3DS(KOR, 펌웨어 11.16.0-42K)를 한국판 그대로 유지하면서, 한국판에서 꺼져 있거나
제공되지 않았던 시스템 기능을 되살리고 기존 복원 서비스(Pretendo 등)와 함께 쓸 수 있게 한다.
기존 프로젝트를 대체하거나 묶는 통합팩이 아니라, **한국판에서 그것들이 동작하도록 본체 쪽을 보완하는 패치 모음**이다.

- 구상·로드맵: [docs/PLAN.md](docs/PLAN.md)
- 조사 근거와 선행 프로젝트: [docs/RESEARCH.md](docs/RESEARCH.md)
- 정적 분석 결과: [docs/ANALYSIS.md](docs/ANALYSIS.md), 1-C 준비: [docs/SHOP.md](docs/SHOP.md), 엇갈림 Mii 광장: [docs/PLAZA.md](docs/PLAZA.md)
- 실기 시험 절차와 기록: [docs/TESTING.md](docs/TESTING.md)
- 소유자 준비물(본체에서 뽑을 것): [docs/DUMPING.md](docs/DUMPING.md)
- 작업 규칙: [AGENTS.md](AGENTS.md)
- 라이선스: 자체 코드는 [GPL-3.0](LICENSE)

## 현재 상태 (2026-11-28)

한국판 New 3DS XL 실기(EmuNAND·SysNAND 공용 SD)에서 확인된 것:

- 본체 설정의 ｢닌텐도 네트워크 ID 설정｣ → 미국판 NNID 설정 실행 → **Pretendo 계정(PNID) 연결**, 화면 전체 한국어
- HOME 메뉴 **미버스 아이콘**(터치·십자키·A·배너·실행 연출) → 일본판 미버스 애플릿 → **Juxtaposition 접속**, 한글·요일 표시, 손글씨 입력 한국어
- **microSD 관리**(New 3DS) 한국어, 실행 중 전원 버튼 크래시 수정
- HOME 메뉴 **테마 변경**(순정 구조 기준 직접 패치). 배지는 데이터가 없어 미확인
- **엇갈림 Mii 광장 후기 버전**(일본판 v14464 코드를 한국판 타이틀로, 추가 게임 13개 전체 한국어, 정발 v9 세이브 계승): 실기용 업데이트·DLC CIA로 모든 게임 정상 작동 → [docs/PLAZA.md](docs/PLAZA.md)

준비만 하고 실기 미검증인 것: 게임 안 미버스 게시 애플릿 한국어(`modules/solv3`), 테마 셔플·마이 HOME 메뉴 확인 목록(T11),
**배지 뽑기 센터 한국어**(미국판 + 문구 1,952줄 + 한국 지역 코드 패치, `modules/badge-arcade`, T13),
HOME 배지 장식을 서버 없이 보는 **시험 배지 홈브류**(`apps/k3ee-badge`, T14),
**테마숍 열람**(닌텐도 CDN에 남은 미국판 목록을 한국 본체가 받게 하는 HOME 패치, T15),
1-C(배지 뽑기 센터·테마숍·e숍) 분석 → [docs/SHOP.md](docs/SHOP.md), 2군 1차 조사 → [docs/GROUP2.md](docs/GROUP2.md).

시스템 기능은 닌텐도 타이틀을 CDN 원본 그대로 설치하고, 고치는 것은 전부 Luma 경로의 `code.ips`·RomFS 교체 파일이다.
엇갈림 Mii 광장만은 자작 업데이트·DLC CIA로 설치한다(Luma 서명 패치 필요, [docs/PLAZA-INSTALL.md](docs/PLAZA-INSTALL.md)).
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

위 명령은 개발·검증용이다. 사용자가 쓰는 것은 본체 도구 하나다([docs/TOOL.md](docs/TOOL.md), Rust, 실기 미검증):
배포 묶음(`scripts/build_release.py`)을 SD 맨 위에 풀고(`3ds/k3ee.3dsx`, `k3ee/packs/*.k3k`, `k3ee-안내서.txt` 등) Homebrew Launcher에서 실행하면 준비·적용·되돌리기를 본체에서 한다.
기능에 필요한 시스템 소프트 9개는 도구가 닌텐도 업데이트 서버에서 받아 원본 해시로 확인한 뒤 설치하고(실기 미검증), 그 밖의 소프트(광장 재료 등)는 CIA를 `cias/`에 넣는다.
WSL Ubuntu의 devkitPro와 고정한 Rust 야간 컴파일러로 빌드한다.

```powershell
.venv\Scripts\python.exe scripts\build_tool.py              # workspace\build\tool\k3ee.3dsx
.venv\Scripts\python.exe scripts\build_release.py --tool tool   # 배포 묶음(workspace\build 아래 빌드 폴더 이름): release-<빌드>\sd(SD 맨 위 그대로)·zip, 안내서·고지·해시
.venv\Scripts\python.exe scripts\build_pack.py --help       # 만들어 설치용 팩(*.k3k)
.venv\Scripts\python.exe scripts\planb_archive.py collect   # 플랜 B: 받는 시스템 타이틀 원본을 workspace\planb에 모으기(check로 대조)
```

시험은 병렬로 돌린다(pytest-xdist). 8코어·16스레드 PC에서 전체 620개가 약 8분이다(한 줄로 돌리면 약 1시간).
패키지 빌드와 시험용 호스트 빌드는 `tests/conftest.py`가 실행마다 한 번만 하고 작업자들이 함께 쓴다.

```powershell
.venv\Scripts\python.exe -m pytest -q -n 12 --dist worksteal tests     # 전체
.venv\Scripts\python.exe -m pytest -q tests\test_tool_rs.py             # 파일 하나
```

이전의 C 관리 앱(`apps/k3ee-manager`, [docs/MANAGER.md](docs/MANAGER.md))은 개발 흔적으로 남기고 더 개발하지 않는다(소유자 결정, 2026-12-07, AGENTS 4절).
그 앱의 시험은 `-m "not c_manager"`로 뺄 수 있다.

## 구조

```text
AGENTS.md            작업 규칙
configs/titles.json  타이틀 ID 목록과 그룹 (3dbrew·ninupdates 대조)
configs/tools.lock.json  PC 도구 고정 버전
k3ee/                공용 Python 모듈 (추출, code.bin→ELF, IPS, LZ11·darc·MSBT 읽기/쓰기, 모듈 빌드)
modules/<이름>/      기능 모듈: module.json, armips 패치, 한국어 문자열 → Luma용 code.bps·RomFS 교체 파일
apps/k3ee-rs/        본체 도구(3DS 홈브류, Rust + libctru·citro2d 얇은 C 층): 준비·켜기·끄기·만들어 설치·되돌리기·백업 관리(scripts/build_tool.py)
apps/k3ee-manager/   이전의 C 관리 앱(개발 흔적으로 남김, 더 개발하지 않음)
apps/k3ee-badge/     배지 시험 앱: HOME 메뉴 배지 extdata에 시험 배지 넣기·내보내기·가져오기·되돌리기
scripts/             fetch_nus · extract_title · code2elf · setup_tools · check_env · build_modules · make_cia · deploy_sd · build_font
scripts/analysis/    정적 분석 도구 (역어셈블, 참조 검색, Ghidra headless, NS 표 에뮬레이션)
scripts/gm9/         GodMode9용 본체 덤프 스크립트
tests/               단위 테스트
workspace/ tools/ external/   Git 제외: 덤프·추출물·키 / 받은 도구 / 선행 프로젝트 소스
```
