# 닌텐도 존 뷰어 한국어화 (2군)

2026-11-29 시작. 대상은 일본판 **`0004001000020B00` v1034**(닌텐도 CDN, 티켓 공개, 원본 그대로 설치)이다.
모듈은 `modules/nintendo-zone`, 그림 생성은 `k3ee/zone_pics.py`, 시험은 `tests/test_nintendo_zone.py`.
코드 패치는 없다. 상태: PC 검증·에뮬레이터 부분 확인, **실기 미검증**(TESTING T22).

## 1. 왜 일본판인가

미·일·유럽판 v1034는 코드가 서로 다르고, 각자 자기 지역의 페이지 폴더만 갖고 있다(`OFFLINE_JP`·`BOSS_JP` 등).
아래 2절처럼 지역 판단에서 한국(5)은 일본 쪽 페이지를 고르므로, 페이지가 실제로 있는 판은 일본판뿐이다.
일본판은 메시지를 13개 언어 모두 갖고 있다(한국어는 없음).

## 2. 한국 본체에서 읽는 파일 (일본판 code.bin, unicorn으로 확인)

| 무엇 | 함수 | 지역 판단 | 한국(지역 5·언어 7) |
|---|---|---|---|
| 메시지 `rom:/messages/<폴더>/mars.msbt`·`RI.mstl` | `FUN_001006f8` | 0 → JP_Japanese, 1 → US_*(언어별), 2·3 → EU_*, 그 밖 → **US_English** | `US_English` |
| 오프라인 페이지 `rom:/www/included_html/offline_mode/<지역>/<언어 코드>/` | `FUN_0018ad74` | 1 → OFFLINE_US, 2·3 → OFFLINE_EU, 그 밖 → **OFFLINE_JP**. 언어 코드는 표 `0x2E750C`(7 → `ko`) | `OFFLINE_JP/ko/` — **원본에 없다** |
| 안내 페이지 `boss_page/BOSS_JP/<언어>/` | `FUN_001e2654` | 지역 무관, 언어 코드는 항상 0(`ja`) | `BOSS_JP/ja/` |
| 위 화면 배너 | `FUN_0018776c` | SpotPass로 받은 `ext:/boss_page/3dbanner.nwcla`가 없으면 `3dbanner_JP.nwcla` | `3dbanner_JP.nwcla` |
| 레이아웃 언어 번호 | `FUN_001f33b0` | 한국은 1(미국 영어)과 같은 번호 | 영어 배치 |
| SpotPass 오프라인 자료 주소 | `FUN_001eb3fc` | 1 → 미국, 2·3 → 유럽, 그 밖 → 일본 앱 ID `HpRhWfgZE0SoEiJ6` | 일본 주소 |

결론: 지역을 속이지 않고, 한국 본체가 실제로 읽는 자리를 채운다(PLAN D3).
- `messages/US_English/mars.msbt`를 한국어로 바꾼다(한국 본체에서 이 파일은 한국어 자리다).
- `offline_mode/OFFLINE_JP/ko/`를 새로 둔다(원본 `ja` 폴더의 HTML 두 개 + 한국어 그림).
- `BOSS_JP/ja/images/*.jpg`와 배너의 로고 텍스처를 한국어로 바꾼다.

원본 상태(이 모듈 없이)에서는 한국 본체의 오프라인 페이지 폴더가 비어 있다. 그때 앱이 어떻게 되는지는 확인하지 않았다.

## 3. 한국어화한 것

### 문구 (`strings/mars.json`, 276개)

영어 원문이 있는 레이블 276개를 모두 옮겼다(원문이 빈 53개는 그대로). 용어는 한국판 순정 문구에서 가져왔다:
SpotPass → ｢어느새 통신｣, Parental Controls → ｢청소년 보호 기능｣, 고객지원 안내 → ｢■증상이 해결되지 않을 경우에는 본체 사용설명서에 기재된 한국닌텐도 고객지원센터로 문의해 주십시오.｣,
｢무선 스위치를 슬라이드하여 무선 통신 기능을 켜 주십시오.｣ 등. 앱 이름은 HOME 메뉴 모듈과 같은 ｢닌텐도 존(뷰어)｣.

검사(`tests/test_nintendo_zone.py`):
- 서식(`%d`·`%6d`)과 HOME 버튼 글리프(`\ue073`)가 영어 원문과 같은 수로 있다. 제어 표시는 글자 크기(`<0.2:…>`)만, 원문(영·일)과 같은 묶음.
- 모든 글자가 한국 공유 글꼴(`cbf_ko-Hang-KR`)에 있다.
- 줄 폭: 한국 공유 글꼴로 잰 가장 긴 줄이 같은 레이블의 영어·일본어 원문 가장 긴 줄(일본·영어 공유 글꼴)보다 넓지 않다.
  버튼 이름은 이 때문에 짧게 했다(｢뒤로｣·｢취소｣·｢다 지우기｣).
- 도움말 아이콘: `App_PluginBanner_HelpModeExplain`의 영어 ｢Tap␣␣␣␣␣｣ 빈칸 위에 아이콘이 따로 그려진다(한국은 영어 배치).
  줄은 **가운데 정렬**이고 아이콘은 영어 줄 기준의 고정 자리다. 처음 문구(첫 줄 ｢먼저␣␣␣␣를 터치하면 화면의｣, 영어보다 짧음)는
  Azahar에서 아이콘이 ｢먼｣과 ｢저｣ 사이에 겹쳤다(2026-11-29, 7절 확인 중 발견). 계산(줄 폭 차의 절반만큼 시작이 밀림)과 화면 위치가 맞았다.
  첫 줄을 영어와 거의 같은 폭으로 바꿔(｢먼저␣␣␣␣를 터치하면 화면의 버튼과 / 아이콘에 대한 설명이 나옵니다.｣) 빈칸이 줄 가운데 기준으로
  영어 빈칸과 0.1 이내로 겹치게 했고, 에뮬레이터에서 아이콘이 빈칸에 들어가는 것을 봤다. 테스트도 가운데 정렬 모형으로 고쳤다.

### 그림 (`k3ee/zone_pics.py`, 빌드할 때 생성)

| 파일 | 내용 |
|---|---|
| `offline_mode/OFFLINE_JP/ko/offline_mode.gif` | ｢닌텐도 존 찾기｣, ｢닌텐도 존이란｣, ｢Ⓗ을 누르면 HOME 메뉴로 돌아갑니다｣ |
| `boss_page/BOSS_JP/ja/images/info.jpg` | ｢어디에 있나요?｣, ｢닌텐도 존 공식 홈페이지｣, ｢인터넷에 접속해야 합니다.｣, ｢무엇을 할 수 있나요?｣, 말풍선 |
| `…/info_top.jpg` (위 화면) | ｢닌텐도 존이란?｣, ｢닌텐도 존에 대한 안내입니다.｣ |
| `…/no_content.jpg` | ｢현재 배포 중인 정보가 없습니다.｣와 어느새 통신 안내, 말풍선 |
| `…/info_content.jpg` (320×978) | 제목·본문·세 항목 머리 띠, 사진 속 단추(신작 소프트웨어 등)·아래 막대(뒤로·메뉴·저장)·｢다운로드｣ 단추 |
| `3dbanner_JP.nwcla` 안 `timg/zone_rogo_J.bclim` | 로고 밑 ｢ニンテンドーゾーン｣ → ｢닌텐도 존｣(LA4, Noto Sans KR 350) |

- 지우기: 바탕이 12화소 격자 무늬면 같은 열의 12의 배수만큼 떨어진 깨끗한 행을 복사, 흰 단추·말풍선은 단색이나 면 맞추기,
  사진 속 단추는 같은 행 좌우를 잇는다. 쓰기는 한국 공유 글꼴(`k3ee/shotedit.TextPainter`).
- 사진 속 소프트웨어 이름·로고(トモダチコレクション 등)는 실제 상품 화면이라 그대로 두었다.
- JPEG는 원본처럼 기준선·4:4:4, GIF는 256색. 크기는 원본과 같다.
- 배너 darc는 로고 텍스처 바이트만 바뀌고 모든 항목의 오프셋·길이·정렬이 원본과 같다(텍스처 정렬 크래시 점검).

## 4. 확인한 것과 모르는 것

- PC: `tests/test_nintendo_zone.py` 22개(경로 판단 unicorn, 문구, 빌드 산출물).
- 에뮬레이터(Azahar, 소유자 NAND 사본·한국 지역·New 3DS, 2026-11-29): 복호화 CXI를 직접 실행. LayeredFS가 교체 파일 9개를 모두 걸었고(새 `ko` 폴더 포함),
  앱은 메시지를 읽은 뒤(읽기 실패는 치명 오류 경로) 저장 데이터를 만들고 SpotPass 확장 데이터를 찾는 단계까지 크래시 없이 갔다.
  **화면은 보지 못했다**(화면 제어 허가 없음). 그림·문구가 실제로 어떻게 보이는지, 첫 실행 안내·오프라인 페이지까지 가는지는 미확인.
- 실기 미검증: Luma LayeredFS가 이 앱의 내장 브라우저(NetFront)가 여는 `rom:` 파일, 특히 **새로 만든 `ko` 폴더**에도 걸리는지.
  배지 뽑기 센터에서는 업데이트 RomFS(`patch:`)의 새 폴더가 실기에서 안 읽혔다(이 앱은 본편 RomFS라 경우가 다르다).
- HOME 메뉴의 앱 이름: 일본판 SMDH에는 일본어·영어 칸만 있어 한국 HOME 메뉴에서 이름이 빈칸일 것이다(배지 뽑기 센터와 같은 현상).
  고치려면 SMDH를 바꾼 자작 CIA가 필요하다(LayeredFS로는 ExeFS 아이콘을 못 바꾼다). 지역 잠금은 Luma의 HOME 패치가 푼다(RESEARCH).
- SpotPass 오프라인 자료(`…/NZOffPg/JP/nzvBossContent_<값>.arc`): 가운데 값이 실행 중에 정해져(0x3ECC4C) 이름을 못 맞췄다. 몇 가지 추측은 404.
  자료가 살아 있어 받아지면 배너(`ext:`)가 일본어 것으로 바뀔 수 있다.
- 닌텐도 존 AP(매장 무선)가 없으면 존 검색은 ｢찾을 수 없었습니다｣로 끝난다(순정 동작). 이 앱만으로 지금 쓸 수 있는 것은 안내 페이지 열람 정도다.
  옛 존 화면을 SD에 담아 다시 보여 주는 SatellaZone을 사용자가 따로 설치하면 그것도 한국 본체에서 쓸 수 있게 맞춘다(7절).
- 구형 3DS: 코드 패치가 없고 바꾼 그림 크기가 원본과 같아 차이가 없을 것으로 본다(미검증).

## 5. 만들고 올리기

```
.venv\Scripts\python.exe scripts\build_modules.py nintendo-zone      SD 경로로 빌드(workspace/build/dist/sd)
.venv\Scripts\python.exe scripts\deploy_sd.py D:\ nintendo-zone       SD에 올리기 + 설치용 CIA(cias/k3ee/0004001000020B00_v1034.cia)
```

설치하는 타이틀은 닌텐도 CDN의 일본판 그대로다(서명 유지, FBI로 설치). 관리 앱 기능 목록(`configs/features.json`)에는 실기 확인 뒤에 넣는다.

## 6. 한국어 본편 CIA (HOME 메뉴 배너·이름, 2026-11-29)

실기(T22)에서 앱 안은 한국어로 나왔지만, HOME 메뉴에서 고를 때의 위 화면 3D 배너가 일본어(｢ニンテンドーゾーン｣)였고 이름 칸이 비어 있었다.
둘 다 ExeFS(배너·아이콘)에 있어 LayeredFS로 못 바꾸므로 본편을 다시 묶은 자작 CIA를 만든다(`k3ee/zone_cia.py`, `scripts/build_zone_cia.py`).

- 배너(CBMD): 한국 칸이 없어 한국 본체는 공통 모델을 쓴다. 공통 모델(LZ11 CGFX)의 텍스처 `JPN_JP`(256×32 ETC1A4)를
  원본처럼 회색 글자 + 흰 테두리의 ｢닌텐도 존｣으로 다시 그렸다. 다른 텍스처·지역 모델 13개·소리(CWAV)는 바이트 그대로이고 위치만 다시 매겼다(CWAV 0x20 정렬).
- 아이콘(SMDH): 한국어 칸(7)에 ｢닌텐도 존｣/｢닌텐도 존｣/｢Nintendo｣, 지역 비트에 한국(0x20)을 더했다(원래 일본만 0x1).
- RomFS: 이 모듈의 교체 파일 9개(문구·그림)를 미리 넣었다. SD의 `luma/titles/0004001000020B00/`는 같은 내용이라 있어도 되고 없어도 된다.
- 실행 코드(.code)·logo·확장 헤더는 원본 바이트 그대로. 타이틀 ID는 같고 버전만 1034 → 1036. TMD·티켓은 원본 것을 고쳐 서명이 맞지 않으므로 서명 패치가 있는 본체에서만 설치된다.
- **NCCH는 원본처럼 암호화한다**(같은 플래그·키Y·카운터, `k3ee/plaza_cia.encrypt_ncch_like`). 처음 빌드(v1035)는 NoCrypto로 묶었다가 실기에서
  HOME 메뉴 배너가 안 뜨고 실행 때 Luma loader가 멈췄다: Process9이 NoCrypto NCCH의 ExeFS 파일을 통째로 읽으면 0xE0C046F8을 돌려주는 버그
  ([Luma3DS PR #1829](https://github.com/LumaTeam/Luma3DS/pull/1829))가 NAND 타이틀에도 걸린다(TESTING T22 2차). SD에 설치되는 업데이트 CIA(광장 등)는 해당 없다.
- 닌텐도 실행 파일이 들어 있으므로 배포물이 아니다(시험용). 출력 `workspace/build/zone/cia/nintendo-zone-kor.cia`(약 4.7MB), SD `cias/k3ee-zone/`.
- 확인: 다시 풀어 .code·logo·확장 헤더 동일, 배너·SMDH·RomFS 교체 파일 대조(스크립트), `tests/test_zone_cia.py`(배너 구조·텍스처 하나만 바뀜, SMDH 다른 칸 그대로).
  Azahar의 HOME 메뉴는 이 일본판 시스템 앱을 목록에 올리지 않아(설치는 됨) 배너를 에뮬레이터에서 보지 못했다. 암호화한 뒤로는 Azahar가 NCCH를 읽지 못한다.
  원본 복호화본을 같은 함수로 암호화하면 CDN 원본과 바이트까지 같다는 것, 한국어 CIA를 풀면 ExeFS 해시·RomFS가 맞는다는 것을 테스트로 확인했다.
  실기(2026-11-29, 소유자): v1036 설치 뒤 앱이 잘 작동한다(TESTING T22 3차). 배너 글자 등 세부 항목은 따로 보고되지 않았다.

### HOME 메뉴와 앱 로고 맞춤 (2026-12-01, v1037)

일본판 v1034를 일본 HOME 메뉴에서 골라 실행했다. 두 화면의 가타카나는 모두 영문 로고 오른쪽 끝에 정렬된다.
HOME 배너에는 흰 테두리가 있고 앱 안 로고에는 테두리가 없다. 비교 화면은 `workspace/build/zone/logo-qa/zone-logo-comparison.png`에 있다.

- Azahar 위 화면(400×240)에서 기존 v1036의 한글 오른쪽 끝은 HOME에서 약 x=300, 앱에서 x=349였다. v1037은 두 화면 모두 x=349다.
- 두 화면에 같은 Noto Sans KR 350 글자 모양과 자간을 쓴다. HOME과 앱 텍스처에서 각각 높이 24·34화소를 써서 화면에 표시되는 높이를 맞췄다. HOME의 흰 테두리는 순정과 같이 넣었다.
- 공통 배너 모델은 `JPN_JP` 텍스처 오른쪽 가장자리를 영문 로고에도 참조한다. 오른쪽 8화소를 비우고 자막 삼각형의 U 좌표만 옮겼다.
  다른 공통 모델 데이터, 지역 모델, 배너 소리는 바이트가 같다. v1036과 v1037을 풀어 비교한 결과 ExeFS는 배너, RomFS는 `3dbanner_JP.nwcla`만 바뀌었다.
- 새 CIA는 `workspace/build/zone/cia/nintendo-zone-kor.cia`다. HOME이 배너를 다시 읽도록 버전을 v1037로 올렸다.
  SD에 이전 LayeredFS 로고가 있으면 CIA 내부 로고보다 먼저 읽히므로, 같은 빌드의 `3dbanner_JP.nwcla`로 교체한다.
  교체 파일은 `workspace/build/dist/sd`의 닌텐도 존 모듈 경로에 있다.
- Azahar의 구형·New 3DS 설정에서 모두 v1037의 HOME 배너와 앱 첫 로고를 확인했다. 구형 설정에서는 새 LayeredFS 로고를 읽는 로그도 확인했다. v1037 실기 미검증.

## 7. SatellaZone 공존 (2026-11-29)

[SatellaZone](https://github.com/Aftendo/SatellaZone)(Aftendo, 2.2.1)은 서버가 아니라 옛 닌텐도 존 화면(매장별 존·게임 소개·동영상)을
SD에 담아 이 앱의 내장 브라우저로 보여 주는 LayeredFS 팩이다. 사용자가 릴리스의 `romfs` 폴더를 `luma/titles/0004001000020B00/`에 풀어 넣는다.
판은 라이트(`SatellaZone.zip`, 약 11MB, 동영상 없음)·Local(`LocalSatellaZone.zip`, 약 237MB)·LocalHQ(`LocalSatellaZoneHQ.zip`, 약 441MB)가 있다.
세 판을 모두 받아 비교했다(2.2.1, 저장소 밖 `external/satellazone-2.2.1/`): Local은 라이트판에 동영상 42개(`www/SatellaZone/media/*.moflex`, 400×240)를 더하고
문구 파일·다른 지역 오프라인 그림만 다르다. LocalHQ는 Local과 동영상 파일만 다르다(같은 이름·해상도, 비트레이트 약 2배). 페이지(HTML)는 세 판이 같다.
이 프로젝트는 SatellaZone을 배포하거나 고치지 않는다(AGENTS 2절). 사용자가 설치한 것을 SD에서 찾아 **우리 파일만** 거기에 맞춘다.

### 한국 본체에서 그대로는 안 되는 이유

| 그쪽이 하는 것(일본판 기준) | 한국 본체 |
|---|---|
| `offline_mode/OFFLINE_JP/ja/offline_mode.html`의 존 찾기 요소를 `rom:/www/SatellaZone/index_top.html,…/index.html` 링크로 바꿈 | 한국 본체는 `OFFLINE_JP/ko`를 연다(2절) → 입구가 없다 |
| `messages/<13개 언어>/mars.msbt`를 모두 EU_English 사본 + 레이블 4개 바꾼 것으로 덮음 | `US_English`가 덮여 앱 문구가 다시 영어가 된다 |
| 그 밖의 페이지는 모두 `rom:/www/SatellaZone/…` 절대 경로 | 지역과 무관 — 그대로 된다 |

그쪽이 바꾼 레이블:

| 레이블 | 라이트판 | Local·LocalHQ |
|---|---|---|
| `App_ERR_Comm_WirelessDisconnect` | 환영 + ｢동영상 없는 라이트판, 보려면 Local을 받으라｣ | 짧은 환영 안내 |
| `App_ERR_SD_GeneralReadError` | ｢이 판은 동영상을 볼 수 없다｣ | 닌텐도 원문(SD 카드 읽기 오류) |
| `App_ERR_Comm_WirelessSwitchOff`·`App_ERR_Comm_Wired` | 원문 첫 문단만 남김 | 같음 |

겹치는 경로는 세 판 모두 `messages/US_English/mars.msbt` 하나뿐이다(테스트).

### 하는 것 (`k3ee/zone_compat.py`, 설정 `modules/nintendo-zone/companions/satellazone.json`)

배포 도구(`scripts/deploy_sd.py` → `k3ee/deploy.py`)가 SD에 `romfs/www/SatellaZone/index.html`이 있으면:

- **입구**: `OFFLINE_JP/ko/offline_mode.html`을 닌텐도 원본 HTML에서 존 찾기 요소 하나만 SatellaZone 시작 페이지 링크로 바꿔 쓴다(단추 위치·크기는 원본 그대로).
  그림은 원본 단추에 ｢SatellaZone 시작하기｣를 다시 그린 것(｢닌텐도 존이란｣·HOME 안내는 한국어 그대로). 그쪽 그림·HTML은 쓰지 않는다.
- **문구**: 그쪽 `US_English/mars.msbt`를 같은 자리의 `mars.msbt.before-k3ee`로 보관하고, 한국어판을 바탕으로 그쪽이 바꾼 레이블만 바꾼 병합본을 쓴다.
  - 닌텐도 원문(US·EU) 그대로인 레이블 → 한국어 그대로
  - 아는 문구(영어 원문 SHA-256 앞 16자리가 설정에 있음) → 우리가 쓴 한국어(세 판의 환영 안내 둘, 라이트판의 동영상 없음 안내)
  - 원문의 앞 문단만 남긴 것 → 한국어의 같은 수 문단(｢통신 에러가 발생했습니다.｣ 등)
  - 모르는 문구(다른 판·새 판) → 그쪽 문구를 그대로 두고 배포 결과에 ｢알림｣으로 레이블 이름을 보여 준다
  그쪽 문장은 저장소에 넣지 않는다(해시로만 알아본다).
- 그쪽을 **다시 설치·업데이트**해 문구 파일이 덮이면 다음 배포 때 새 파일을 보관본으로 삼아 다시 병합한다.
  그쪽 페이지(`www/SatellaZone`)를 **지우면** 다음 배포 때 표준 한국어 파일로 돌아가고 보관본을 치운다.
- **되돌리기**(`--remove`): 우리 파일을 지우고 보관본을 `mars.msbt`로 돌려놓는다(그쪽이 그 뒤에 다시 썼으면 그 파일을 그대로 둔다). SatellaZone 설치 상태가 바이트 그대로 돌아간다(테스트).
- SatellaZone이 없으면 아무것도 달라지지 않는다. 다른 사람 파일이 `US_English/mars.msbt`에 있는데 SatellaZone이 아니면 전처럼 충돌로 알리고 건너뛴다.

### 본체 도구(배포판, 2026-12-06)

배포하는 본체 도구(`apps/k3ee-rs`, 기능 ｢닌텐도 존 (일본판)｣, 모듈 이름 ｢닌텐도 존 뷰어｣)도 같은 일을 한다. 본체에는 MSBT 병합 코드를 두지 않고, 빌드 때 미리 만든다.

- 설정의 `variants`: 아는 판마다 그쪽 `US_English/mars.msbt` 파일 전체의 SHA-256 → 레이블별 판단(`key:<위 문구 키>`·`para:<문단 수>`,
  `k3ee.zone_compat.decide`의 결과). 지금은 2.2.1 라이트, Local·LocalHQ(두 판의 문구 파일이 같다) 두 줄. 그쪽 문장은 들어 있지 않다.
  `tests/test_zone_compat.py`가 받아 둔 실제 판에서 다시 뽑은 판단과 표가 같은지, 표로 만든 병합본이 PC 배포기의 병합본과 바이트까지 같은지 본다.
- 본체 도구 패키지(`k3ee/package.py`, `tool` 빌드만): 모듈 줄 아래 `x <감지 경로> SatellaZone`과
  `a <그쪽 SHA-256 | -> <크기> <SHA-256> <경로>` — 입구 페이지 두 파일(`-`, 언제나)과 판마다의 문구 병합본. 파일은 `alt/nintendo-zone/<SHA-256>`.
- 도구(`core/luma.rs`): 모듈 폴더에 감지 경로가 있으면 입구 페이지를 바꿔 쓰고, 문구 자리에 우리 것이 아닌 파일이 있으면 그것을
  `mars.msbt.before-k3ee`로 옮긴 뒤 그 해시에 맞는 병합본을 쓴다. **모르는 판**이면 그쪽 파일을 그대로 둔다(앱 문구가 그쪽 영어, 입구는 한국어).
  다시 설치·업데이트(문구 파일이 덮임)는 상태가 ｢손볼 곳 있음｣이 되고 ｢점검하고 손보기｣가 다시 맞춘다. 그쪽 시작 페이지 폴더를 지우면 같은 방법으로
  표준 한국어 파일로 돌아가고 보관본을 치운다. 끄면(｢모두 끄기｣ 포함) 우리 파일을 지우고 보관본을 바이트 그대로 되돌린다.
  ｢함께 쓰는 다른 프로젝트｣ 화면에 ｢SatellaZone 설치됨(그에 맞춘 파일을 씁니다)｣이 나온다.
- 시험: `apps/k3ee-rs/src/tests.rs`의 공존 시험 4개(그쪽 먼저 설치 → 켜기 → 끄기 바이트 복원, 켠 뒤 설치·다른 판으로 다시 설치·제거를 점검이 따라감,
  모르는 판은 그쪽 파일 유지, 색인 줄 검사). 개발 중 PC 배포기로 맞춰 둔 SD(소유자 SD)도 같은 기록이라 본체 도구가 그대로 알아보고 끈다.
  **실기 미검증.**

### 사용자 순서

1. SatellaZone 릴리스에서 받은 `romfs` 폴더를 SD의 `luma/titles/0004001000020B00/`에 넣는다(덮어쓰기). 이 프로젝트 파일이 먼저 있어도 된다.
2. 본체 도구에서 ｢닌텐도 존 (일본판)｣을 켠다. 이미 켜 두었으면 ｢점검하고 손보기｣를 한다.
3. SatellaZone을 업데이트·제거한 뒤에도 2의 ｢점검하고 손보기｣를 한다.

(개발 중에는 PC에서 `.venv\Scripts\python.exe scripts\deploy_sd.py D:\ nintendo-zone`로도 같은 결과를 낸다 — 결과에 ｢(SatellaZone에 맞춤)｣ 세 줄이 나온다.)

한국어 본편 CIA(6절)의 RomFS에는 표준 한국어 파일이 들어 있어, CIA만 있고 2를 하지 않으면 SatellaZone 입구가 없고 문구가 영어다(LayeredFS가 본편보다 앞선다).

### 확인한 것

- `tests/test_zone_compat.py` 20개: 한국어 문구 글리프·줄 폭(원문 칸 이하), 병합 규칙, 실제 2.2.1 세 판 모두 바꾼 문구가 전부 한국어(영어로 남는 것 없음),
  본체 도구용 판별 표가 세 판과 일치·본체 도구 패키지의 x·a 줄과 미리 만든 파일,
  세 판 모두 우리와 겹치는 경로는 문구 파일 하나·동영상 링크는 모두 `rom:/www/SatellaZone/media/`,
  입구 HTML이 원본과 한 요소만 다름·그림은 큰 단추 글자 줄만 다름, 설치 순서(그쪽 먼저·우리 먼저)·그쪽 업데이트·제거·되돌리기,
  실제 2.2.1 위에 올리고 되돌리면 그쪽 파일 589개가 바이트 그대로.
- Azahar(소유자 NAND 사본, 한국 지역·한국어, New 3DS, 일본판 v1034 CXI + 2.2.1 라이트판 + 이 배포): 첫 실행 안내(한국어) → 본체 업데이트 권유 취소 →
  오프라인 페이지 ｢SatellaZone 시작하기｣ → Zone Select → satellazone 존 → Explore Games → 마리오 카트 7 → Videos → 동영상 재생을 누르면
  ｢에러 코드: 013-9803 / 죄송합니다. 이 SatellaZone은 동영상이 없는 라이트판이라…｣(한국어), OK 뒤 원래 페이지로 돌아옴. 화면 사진 `workspace/build/zone/satellazone-azahar/`.
- 같은 환경에 **LocalHQ** 판: 같은 길로 마리오 카트 7 예고편이 재생됐다(동영상 플레이어, 00:11/01:56 진행, 한국 지역에서 문제없음).
  플레이어 도움말(?)은 한국어(｢이 화면의 사용법｣ 등). 여기서 도움말 아이콘 겹침을 찾아 고쳤다(3절). Local 판은 LocalHQ와 동영상 비트레이트만 달라 따로 돌리지 않았다.
- 그쪽 묶음 자체의 빈 곳(모든 본체 같음): 페이지가 부르는 동영상 중 3개(`kidicarus_4`·`streetfighter2`·`streetfighter3.moflex`)는 Local·LocalHQ에도 없어
  누르면 닌텐도 원문의 SD 카드 읽기 오류(한국어)가 뜬다. `BOSS_JP/ja/news.html`이 10초 뒤 여는 `rom:/www/localization/…`은 세 판 모두 없다.
- 못 본 것: 환영 안내(`WirelessDisconnect`)는 에뮬레이터에서 무선 연결로 처리돼 뜨지 않았다(파일로만 확인). LocalHQ 동영상이 구형 3DS에서 끊김 없이 나오는지는
  에뮬레이터로 알 수 없다(비트레이트가 Local의 약 2배). **실기 미검증.**
