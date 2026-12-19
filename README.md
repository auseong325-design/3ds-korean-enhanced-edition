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
처음에는 전체 설치용 `k3ee-빌드번호.zip` 또는 `k3ee-빌드번호-cia.zip` 한 개를 받고, 압축을 푼 폴더 안의 `k3ee-안내서.txt`를 열어 주세요.

1. Luma3DS가 있는 한국판 본체에서 NAND와 SD 카드 백업을 확인합니다.
   SELECT를 누른 채 전원을 켜고 **Enable game patching**을 켜세요.
   Nimbus나 시스템 모듈 패치를 쓰면 **Enable loading external FIRMs and modules**도 켜고 START로 저장하세요.
2. 광장 기본 팩이 든 `k3ee` 폴더를 포함해 ZIP 전체를 SD 카드 맨 위에 풀고 기존 폴더는 합치세요.
   - **HOME 설치형** (`-cia.zip`)은 FBI 등에서 `SD:/k3ee/installer/` 안의 해당 빌드 CIA 한 개를 설치하고 HOME에서 파란색 **한** 아이콘을 여세요.
   - **3DSX판** (일반 ZIP)은 Homebrew Launcher에서 **k3ee 패치**를 여세요.
3. 도구에서 원하는 기능을 A로 고릅니다.
   처음에는 기능을 하나씩 켜고 재시작해 확인하세요.

목록에서 **L**을 누르면 밝은 모드와 다크 모드가 바뀝니다.
**X**로 타일·아이콘·목록을 전환할 수 있습니다.
목록 끝의 **알림 설정**에서 LED와 완료 소리를 따로 끌 수 있습니다. 둘 다 기본으로 켜져 있습니다.
본체를 닫은 채 설치나 손보기 등이 끝나면 녹색은 완료, 노란색은 충돌·주의, 빨간색은 오류를 뜻합니다.
소리는 본체 음량을 따릅니다. 작업을 취소하거나 목록을 새로 읽을 때는 알리지 않습니다.
실기에서의 발광과 소리 재생은 미검증입니다.

릴리즈에 `k3ee.unistore`가 있으면 [Universal-Updater로 설치·업데이트](docs/UNISTORE.md)할 수도 있습니다.
RC9는 광장 업데이트 팩이 새것으로 바뀌어 **전체 설치만** 있습니다. 팩이 그대로인 버전에서는 **빠른 업데이트**로 도구만 받을 수 있습니다.

전체 ZIP(약 46MB)에는 광장 **기본 팩**이 들어 있습니다. 도구가 「설치된 정발판을 읽을 수 없습니다」라고 알리는 본체에서만
**광장 복원 팩**(`k3ee-빌드번호-restore.zip`, 약 154MB)을 더 받아 SD 카드 맨 위에 풀면 됩니다. 이 안내는 설치를 시작하기 전 계획 화면에서 나옵니다.

<img src="docs/screenshots/20261215-164507/k3ee-banner.png" width="300" alt="Azahar의 한국판 HOME 메뉴에서 3DS 한국판 패치를 선택한 모습">

**HOME 설치형은 실기 미검증입니다.** 위 화면은 Azahar에서 촬영했습니다.
아이콘을 선택할 때의 입체 배너와 효과음은 자체 제작했습니다. 실행할 때는 한국판 본체 설정에서 가져온 닌텐도 표준 기동 로고가 표시됩니다. 비공식 홈브류입니다.

Pretendo 연결에 쓰는 Nimbus와 NetPass·BadgeCade·Anemone3DS 등은 따로 설치합니다.
이 도구는 그 프로젝트들의 파일을 덮어쓰지 않고 병합합니다.
[RC9의 변경 사항과 화면](release/20261220-005358.md) · [RC8](release/20261219-171844.md) · [RC7](release/20261219-003305.md) · [RC6](release/20261217-234728.md) · [RC3부터 RC5까지](release/20261216-161959.md) · [RC4](release/20261215-195613.md) · [RC3](release/20261213-122849.md)

<img src="docs/screenshots/20261215-214139/light.png" alt="밝은 모드 타일 보기" width="300"> <img src="docs/screenshots/20261215-214139/dark.png" alt="다크 모드 아이콘 보기" width="300">

Azahar에서 촬영한 화면입니다. 상단의 빨간 경고는 Luma3DS가 없는 시험 환경에서 표시됐습니다.

<img src="docs/screenshots/20261209-101021/plaza-tool.png" alt="정발 광장이 업데이트를 반복해서 요구할 때 도구에 표시되는 안내" width="320">

Azahar에서 실행한 도구의 광장 화면입니다.
[세이브 복원 뒤 다시 열린 광장](docs/screenshots/20261209-101021/plaza-restored.png),
[일본판 배지 자료 적용 결과](docs/screenshots/20261209-002039/badge-jpn-result.png),
[테마·계정 설정·광장 화면](docs/screenshots/20261208-000630/README.md)도 볼 수 있습니다.

## 원본 준비와 광장 세이브

「준비 필요」에서 A를 누르면 필요한 소프트와 버전이 나옵니다. 「직접 준비」에 해당하는 소프트는
설치본을 쓰거나 원본 CIA를 `SD:/cias/`에 넣으세요. 파일 이름은 자유입니다.

광장은 일본판 업데이트 v14464와 추가 콘텐츠 v32가 필요합니다.
복호화된 원본 CIA를 `SD:/cias/k3ee-resources/`에 넣으면
**「만들어 설치」에서 3DS가 직접 제작합니다.** 일본판 자료는 읽기만 하며 PC 제작 도구는 필요 없습니다.
본체에 설치된 일본판을 읽을 수도 있지만, 본체가 설치본의 내용을 내주지 않을 때가 있어 CIA를 권합니다.

한국판 업데이트와 추가 콘텐츠는 설치된 그대로 두면 됩니다. 도구가 설치된 것을 읽어 새 버전과 되돌리기용 정발판 파일을 만들고
SHA-256을 확인합니다. SD에 1.1GB 이상을 비워 두세요.

본체가 설치된 소프트의 내용을 도구에 내주지 않을 때가 있습니다. 그러면 도구는 아무것도 바꾸지 않고
「설치된 정발판을 읽을 수 없습니다」라고 알립니다. 그때 **광장 복원 팩**을 받아 SD에 풀고 다시 하세요.
복원 팩은 설치된 정발판을 읽지 않고 같은 결과를 만듭니다. `k3ee/packs`에 기본 팩과 나란히 놓이므로 기본 팩을 지우지 마세요.
어느 본체가 여기에 해당하는지는 **실기 미검증**입니다.

> [!WARNING]
> **광장을 정발판으로 되돌리면 광장 세이브도 설치 직전으로 돌아갑니다.**
> 되돌리기 직전의 진행도 따로 백업하지만, 설치 후 진행한 내용은 정발판에 합쳐지지 않습니다.

## 문제가 생겼을 때

- 패치를 새 버전으로 바꾸거나 Nimbus 등을 업데이트·제거한 뒤 기능이 작동하지 않으면
  **「k3ee 패치」 → [「점검하고 손보기」](https://youtu.be/Aredg5SZx0U?t=220)** 를 실행하세요.
- **HOME에서 미버스를 열어도 배지 갤러리만 나올 때**는 [BadgeCade의 미버스 전환 안내](https://badgecade.com/guide/full/)를 확인하세요.
  배지 뽑기 센터를 닫아도 BadgeCade 연결이 켜져 있으면 갤러리가 열립니다. 일반 미버스(Juxtaposition)를 쓰려면
  BadgeCade에서 **Pretendo와 BadgeCade Off**를 함께 선택하고 **Confirm and restart**로 재시작하세요.
  이미 꺼져 있다면 현재 사용하는 Wi-Fi 접속처에 BadgeCade 프록시가 남아 있는지 확인하세요.
  계속 갤러리가 열리면 「점검하고 손보기」를 실행하세요. 도구는 꺼짐 상태와 SD의 복원 자료가 일치할 때만 미버스 주소를 복원합니다.
  계정이나 인증서, 세이브는 지우지 마세요.
- 광장 설치나 복원이 중단되면 광장을 닫고 중단된 메뉴를 다시 선택하세요.
  남은 단계부터 이어서 진행합니다. 백업과 복원 자료가 있는 `SD:/k3ee/` 폴더는 지우지 마세요.
- **「정발 업데이트 필요」** 가 뜨면 취소하세요. 현재 세이브를 열려면 예전에 쓰던 정발 광장 업데이트가 필요합니다.
  본체 전원을 끄고 원래 사용하던 SD 카드와 백업을 확인하세요. 일본판 자료용 CIA를 직접 설치하지 마세요.
- **광장에서 게임이 보이지 않을 때**는 광장 안의 **「설정」 → 「엇갈림 통신」** 을 확인하세요. 꺼져 있으면 「플레이」가 잠깁니다.
  엇갈림 통신으로 Mii와 플레이 정보를 공유하려는 경우에만 켜고, 처음이라면 Mii와 인사말을 설정하세요.
  **「플레이」** 에 들어가 게임별 「다운로드 완료」 안내를 마친 뒤 아래 화면 오른쪽의 ▲·▼로 목록을 넘겨 **게임 그림**을 선택하세요.
  등록 뒤 토끼가 「구입해 주셔서 감사합니다!」라고 말하기도 합니다. 이 대사만으로 결제가 이뤄진 것은 아닙니다.
- **구입이나 다시 다운로드를 권할 때**는 취소하세요. 「1개 무료」와 가격 조회도 e숍을 거칩니다.
  빈 자리에서 토끼가 나오거나 게임이 시작되지 않으면 광장을 완전히 닫고 도구에서 **「엇갈림 Mii 광장 후기 콘텐츠」** 를 확인하세요.
  - **「손볼 곳 있음」** 이고 자료 누락이 표시되면 그 항목의 「만들어 설치(손보기)」를 선택하세요. 전체 「점검하고 손보기」로는 추가 콘텐츠를 다시 설치하지 않습니다.
  - **「손볼 곳 있음」** 이고 「추가 게임이 지워질 수 있습니다」가 표시되면 광장을 열지 말고 그 항목의 「만들어 설치(손보기)」를 선택하세요.
    업데이트만 새 판(v14466)으로 바꾸며 일본판 업데이트 CIA가 다시 필요합니다. 추가 콘텐츠·세이브·티켓은 그대로 둡니다.
    한국판 추가 콘텐츠를 e숍에서 받았거나 CIA로 설치한 적이 있는 본체에서 나옵니다. **【미검증】** 실기에서의 이 손보기.
  - **「점검 필요」** 가 뜨면 광장을 열거나 재설치하지 마세요. 본체를 다시 켜고 도구의 목록에서 **Y로 다시 읽기**를 해 주세요.
    계속 뜨면 같은 항목에서 **「실기 점검 보고서」 → 「읽기만」** 을 선택하세요. 제보할 때는 오류가 뜬 화면과
    보고서의 **[광장 후기 콘텐츠]** 부분만 보내 주세요. 계정 정보나 티켓 파일은 필요 없습니다.
  - **자료 13/13, 권한 12/12** 인데도 안 되면 「본체·환경 정보」에서 Y → 「읽기만」으로 보고서를 만들고 게임 이름과 오류 번호를 알려 주세요.
    세이브·티켓을 지우지 마세요. **「원래대로 되돌리기」는 설치 전 세이브로 복원**하므로 단순 점검용으로 쓰지 마세요.
- **배지 뽑기 센터에서 접속·자동 저장 중 006-0112가 뜨면** 센터를 완전히 닫고 수정판 도구에서 **「점검하고 손보기」** 를 실행하세요.
  이전 한글 패치에서 게임의 송수신이 멈추던 문제를 미국판과 일본판에서 고쳤습니다. 손보기가 끝나면 본체를 다시 시작하세요.
  계정이나 저장 데이터를 지우지 마세요. 계속되면 [BadgeCade 연결 점검 안내](https://badgecade.com/errors/)를 확인하고 오류 번호와 발생 단계를 알려 주세요.

## 확인 범위

- **배지 뽑기 센터 수정판**은 [별도 Azahar 시험 환경](docs/TESTING.md#t90)에서 미국판 v5136과 BadgeCade 3.0.4로
  온라인 플레이, 자동 저장, 재접속 후 배지 유지, 한국판 HOME의 배지 장식을 확인했습니다.
  수정판의 구형·New 실기 저장과 일본판의 온라인 저장은 **미검증**입니다.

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
- **광장 복원 팩**(한국판 설치본을 읽지 않는 설치, 팩만으로 만드는 정발판 복원 파일)은 PC 모의 본체와
  Azahar에서 설치와 되돌리기를 확인했습니다([T109](docs/TESTING.md#t109)·[T110](docs/TESTING.md#t110)). **실기 미검증**입니다.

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
배포용 ZIP에는 형식별 실행 파일(3DSX 또는 CIA), 광장 설치·원복 팩, 한국어 안내서, 라이선스와 해시 목록이 들어갑니다. 따로 받는 광장 복원 팩 ZIP의 원복 팩 둘에는 정발 한국판 광장 업데이트 v9216과 추가 콘텐츠 v0의 CIA 전체가 압축돼 들어 있습니다(소유자 결정, 2026-12-18·19). 배지 뽑기 센터의 경품·분류 자료는 설치된 업데이트 또는 SD의 복호화된 업데이트 CIA에서 읽어 본체에서 한글 파일을 만듭니다. HOME 테마 아이콘은 프로젝트에서 그린 그림을 사용합니다.
[덤프 안내](docs/DUMPING.md)에서 필요한 원본을 확인하세요. 설치형과 스토어를 함께 만들 때는 [HOME 설치형 빌드와 UniStore 생성](docs/UNISTORE.md#배포-파일-만들기)을 참고하세요.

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
