# 3DS Korean Enhanced Edition

닌텐도 3DS 한국판 기능 복원 프로젝트입니다. 한국 정발 본체의 지역과
시스템을 유지하면서 HOME 메뉴 테마, 닌텐도 네트워크 ID 설정, 미버스 등
한국판에서 꺼져 있거나 빠진 기능을 쓸 수 있게 합니다. 배포용 본체 도구의
화면에는 **3DS 한국판 패치**로 표시됩니다.

[기능 쇼케이스 보기 (30분 37초)](https://youtu.be/Aredg5SZx0U) · [최신 패치 다운로드](https://github.com/auseong325-design/3ds-korean-enhanced-edition/releases/latest)

영상에서 [계정 연결](https://youtu.be/Aredg5SZx0U?t=684), [미버스](https://youtu.be/Aredg5SZx0U?t=767), [HOME 메뉴 테마](https://youtu.be/Aredg5SZx0U?t=965), [해외 앱 한글화](https://youtu.be/Aredg5SZx0U?t=1125)를 바로 볼 수 있습니다.

## 사용하기

한국판 시스템 **11.16.0-42K**를 기준으로 만들었습니다.
[릴리즈](https://github.com/auseong325-design/3ds-korean-enhanced-edition/releases)에서
최신 ZIP을 받고, 압축을 푼 폴더 안의 `k3ee-안내서.txt`를 열어 주세요.

1. Luma3DS와 Homebrew Launcher가 있는 한국판 본체에서 NAND와 SD 카드 백업을 확인합니다.
   SELECT를 누른 채 전원을 켜고 **Enable game patching**을 켜세요.
   Nimbus나 시스템 모듈 패치를 쓰면 **Enable loading external FIRMs and modules**도 켜고 START로 저장하세요.
2. ZIP의 `3ds`와 `k3ee` 폴더를 SD 카드 맨 위에 복사합니다.
3. Homebrew Launcher에서 **k3ee 패치**를 열고 원하는 기능을 A로 고릅니다.
   처음에는 기능을 하나씩 켜고 재시작해 확인하세요.

Pretendo 연결에 쓰는 Nimbus와 NetPass·BadgeCade·Anemone3DS 등은 따로 설치합니다.
이 도구는 그 프로젝트들의 파일을 덮어쓰지 않고 병합합니다.
최신판 `20261213-122849`의 변경 사항은 [릴리즈 안내](release/20261213-122849.md)에 있습니다.

<img src="docs/screenshots/20261209-101021/plaza-tool.png" alt="정발 광장이 업데이트를 반복해서 요구할 때 도구에 표시되는 안내" width="320">

Azahar에서 실행한 도구의 광장 화면입니다.
[세이브 복원 뒤 다시 열린 광장](docs/screenshots/20261209-101021/plaza-restored.png),
[일본판 배지 자료 적용 결과](docs/screenshots/20261209-002039/badge-jpn-result.png),
[테마·계정 설정·광장 화면](docs/screenshots/20261208-000630/README.md)도 볼 수 있습니다.

## 원본 준비와 광장 세이브

「준비 필요」에서 A를 누르면 필요한 소프트와 버전이 나옵니다. 「직접 준비」에 해당하는 소프트는
설치본을 쓰거나 원본 CIA를 `SD:/cias/`에 넣으세요. 파일 이름은 자유입니다.

광장은 일본판 업데이트 v14464와 추가 콘텐츠 v32, 한국판 업데이트 v9216이 필요합니다.
설치본 또는 `SD:/cias/k3ee-resources/`에 넣은 복호화된 원본 CIA를 읽어
**「만들어 설치」에서 3DS가 직접 제작합니다.** 일본판 자료는 읽기만 하며 PC 제작 도구는 필요 없습니다.

> [!WARNING]
> **광장을 정발판으로 되돌리면 광장 세이브도 설치 직전으로 돌아갑니다.**
> 되돌리기 직전의 진행도 따로 백업하지만, 설치 후 진행한 내용은 정발판에 합쳐지지 않습니다.

## 문제가 생겼을 때

- 패치를 새 버전으로 바꾸거나 Nimbus 등을 업데이트·제거한 뒤 기능이 작동하지 않으면
  **「k3ee 패치」 → [「점검하고 손보기」](https://youtu.be/Aredg5SZx0U?t=220)** 를 실행하세요.
- 광장 설치나 복원이 중단되면 광장을 닫고 중단된 메뉴를 다시 선택하세요.
  남은 단계부터 이어서 진행합니다. 백업과 복원 자료가 있는 `SD:/k3ee/` 폴더는 지우지 마세요.

## 확인 범위

- **구형 3DS XL sysNAND**에서 기존 PNID 연결과 미버스 접속을 확인했습니다.
  Mii 선택 뒤 022-5432가 뜨면 [안내서 2절](release/안내서.txt)을 참고하세요.
  같은 본체에서 T78 시험판이 SD의 미국판 배지 뽑기 센터 업데이트 CIA(v5136)로 한글 자료를 만들었습니다.
  BadgeCade를 별도로 설정한 뒤 한글 화면을 유지한 채 센터에 접속했습니다.
- **구형 3DS XL sysNAND**에서 T79로 광장 후기 콘텐츠를 설치하고 슬롯카 튜토리얼을 저장한 뒤,
  정발판으로 되돌려 설치 전 진행 상황을 확인했습니다.
- **New 3DS XL 실기**에서 HOME 메뉴 테마 변경과 배지 장식, PNID 연결과 미버스 접속,
  New 계열의 PC microSD 관리를 확인했습니다.
- **New 3DS XL sysNAND**에서 도구로 닌텐도 업데이트 서버의 시스템 소프트 8개를 받아 설치하고,
  광장 정발판 원복과 구입 티켓 유지를 확인했습니다.
- PC에서 설치·되돌리기·패치 켜기·끄기를 모든 쓰기 지점에서 중단시키는 시험(4,513곳)과
  Azahar의 New·구형 모드 실행을 통과했습니다.

> **⚠ 실기 미검증:** 구형 3DS·2DS, 최신판의 중단 복구, Anemone3DS 병행

자세한 결과는 [실기 시험 기록](docs/TESTING.md)에 있습니다.

## 개발 문서

- 구상·로드맵: [docs/PLAN.md](docs/PLAN.md)
- 조사 근거와 선행 프로젝트: [docs/RESEARCH.md](docs/RESEARCH.md)
- 정적 분석 결과: [docs/ANALYSIS.md](docs/ANALYSIS.md), 1-C 준비: [docs/SHOP.md](docs/SHOP.md), 엇갈림 Mii 광장: [docs/PLAZA.md](docs/PLAZA.md)
- 실기 시험 절차와 기록: [docs/TESTING.md](docs/TESTING.md)
- 소유자 준비물(본체에서 뽑을 것): [docs/DUMPING.md](docs/DUMPING.md)
- 작업 규칙: [AGENTS.md](AGENTS.md)
- 라이선스: 자체 코드는 [GPL-3.0](LICENSE)

## 개발용 빌드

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

[Rust 본체 도구](docs/TOOL.md)는 WSL Ubuntu의 devkitPro와 고정된 Rust 야간 컴파일러로 빌드합니다.
배포용 ZIP에는 `3ds/k3ee.3dsx`, 광장 설치·원복 팩, 한국어 안내서, 라이선스와 해시 목록이 들어갑니다. 배지 뽑기 센터의 경품·분류 자료는 설치된 업데이트 또는 SD의 복호화된 업데이트 CIA에서 읽어 본체에서 한글 파일을 만듭니다. HOME 테마 아이콘은 프로젝트에서 그린 그림을 사용합니다.
빌드에 필요한 로컬 원본 자료는 [덤프 안내](docs/DUMPING.md)를 참고하세요.

```powershell
.venv\Scripts\python.exe scripts\build_tool.py              # workspace\build\tool\k3ee.3dsx
.venv\Scripts\python.exe scripts\build_release.py --tool tool   # 배포 묶음(workspace\build 아래 빌드 폴더 이름): release-<빌드>\sd(SD 맨 위 그대로)·zip, 안내서·고지·해시
.venv\Scripts\python.exe scripts\build_pack.py --help       # 만들어 설치용 팩(*.k3k)
.venv\Scripts\python.exe scripts\planb_archive.py collect   # 플랜 B: 받는 시스템 타이틀 원본을 workspace\planb에 모으기(check로 대조)
```

전체 시험은 병렬로 실행할 수 있습니다. 패키지 빌드와 시험용 호스트 빌드는
`tests/conftest.py`가 실행마다 한 번만 하고 작업자들이 함께 씁니다.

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
