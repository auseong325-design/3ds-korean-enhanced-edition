# 닌텐도 비디오(Nintendo Video) — 오프라인 열람 가능성 조사와 한국어화 (2군 후보 3)

**2026-12-01 갱신**: 소유자 결정으로 볼 영상이 없어도 앱 안 문구·로고를 한국어로 만들었다(5절, 모듈 `modules/nintendo-video`, 실기 미검증).
아래 1~4절은 2026-11-29 조사 기록이다.

결론(2026-11-29): **지금 가진 자료만으로는 되살릴 영상이 없다.** 앱에는 영상·인트로가 들어 있지 않고, 영상은 전부 SpotPass(BOSS)로
닌텐도 CDN에서 받아 SD 확장 데이터에 쌓던 것이다. 작업공간과 격리 에뮬레이터 어디에도 받아 둔 확장 데이터가 없어, 한국어화·빌드는 하지 않고 막히는 곳과
필요한 입력만 기록한다(GROUP2 0절 ｢받아 둔 영상만｣의 판정).

## 1. 받은 것

소유자 CIA(`workspace/dumps/<지역>/`, 풀어 둔 곳 `workspace/extracted/<지역>/<TID>_v<버전>/`). 세 CIA 모두 이미 평문 NCCH(플래그 `…0004`)다.

| 지역 | 타이틀 ID | 버전 | 제품 코드 | CIA SHA-256 | code.bin SHA-256 | 확장 데이터 | SpotPass 앱 ID |
|---|---|---|---|---|---|---|---|
| 일본 | `000400000004A900` | v3072 (3.0.0) | CTR-N-JESJ | `af656190…a464b` | `7f8ed66e…c9b4` | `0x4A9` | `aOJyK9TocYWjxMRR` |
| 미국 | `000400000004AA00` | v0 (0.0.0) | CTR-N-JESE | `6882c3f6…bba8` | `b431517e…d0c7` | `0x4AA` | `lhz3HfuATBPF4EdY` |
| 유럽 | `000400000004AB00` | v3072 (3.0.0) | CTR-N-JESP | `891cb311…4e0d` | `0f09611d…aa93` | `0x4AB` | `vlru9ZBRLJNiPwcm` |

전체 해시는 각 `info.json`과 `workspace/build/nintendo-video/make_cxi.py` 출력. 세 판 모두 콘텐츠 1은 전자 설명서(`Manual.bcma`: 일 115,649·미 344,745·유 676,513바이트).
세이브 크기 0x80000, 시스템 세이브·접근 권한 없음.

## 2. 앱 구성

- RomFS(35–37개): 레이아웃 묶음(`boot`·`reception`·`birth`·`gender`·`setting(_jp)`·`newsNotify`·`w_movieSelect`·`w_moviePlay`·`w_common`·`logo`·`banner`·`w_sdMessage` `.arc`),
  문구 `message/<JP|US|EU>/…/EasterWorld.msbt`(미국 영어 142개, 세 판 모두 `message/JP/JapanOnly.msbt` 포함), 소리 `EasterSound.bcsar`, 셰이더, 아이콘.
  **영상(moflex)·인트로 영상은 없다.** 문구 `introMovie`도 빈칸이다. 코드는 `rom:/dammy.moflex`를 가리키지만 세 판 모두 RomFS에 그 파일이 없다
  (같은 이름의 파일은 어느새 TV `0004000000034700`의 RomFS에만 있다).
- 메뉴·재생 경로: 첫 실행 때 저장 데이터·확장 데이터 만들기(SD 2,439블록 필요) → 중요 정보(EULA) → 생년월일(13세 미만 제한) → 지역 확인 →
  SpotPass 자동 받기·HOME 알림 설정 → 영상 목록(`w_movieSelect`) → 재생(`w_moviePlay`, moflex). 영상과 목록은 확장 데이터(`est:` 아카이브,
  `%s/ESTW<JP|US|EU>SaveData`)에서 읽는다.
- SpotPass 경계: BOSS 작업 `task1/WORLD-1`~`4`(영상), `ES?_CNF/WORLD-CFG`(서비스 설정), 미국·유럽판 `ES?_NWS/NEWS_…`(HOME 알림),
  주소 `https://npdl.c.app.nintendowifi.net/p01/nsa/<SpotPass 앱 ID>/…`. 그 밖에 접속 확인(`…/CHECK`)과 로그 서버 업로드 주소 틀이 있다.
  문구에 ｢서비스 지역이 아님｣(`OutOfService*`), ｢서비스가 종료되었습니다｣(`serviceEndMessage`) 화면이 있다 — 서비스 지역·종료 여부도 서버 설정(CNF)에 기댄다.
- 언어(미국판 v0, `0x1ABEDC`): 본체 언어 0–5는 그대로, 6–10(중국어·**한국어**·네덜란드어·포르투갈어·러시아어)은 ‘지원 밖’ 표시(+0x1031)를 켜고, 11 이상은 영어.
  나라 코드가 0xFF면 미국(0x31)으로 둔다. 한국 본체에서 이 표시가 어느 화면으로 이어지는지는 끝까지 따라가지 않았다(아래 3절 이유).

## 3. 재현 결과 — 어디서 막히는가

1. **보존 자료 없음**: `workspace/` 전체(덤프·추출물·`workspace/private`의 SD 조사 결과·격리 Azahar SD)에 확장 데이터 `000004A9`/`4AA`/`4AB`나 moflex 파일이 없다.
   (`workspace/private/sdprobe/scan*.txt`에도 닌텐도 비디오 항목이 없다.) 실물 SD(D:)는 이번 지시대로 읽지 않았다.
2. **앱 안 영상 없음**: 세 판 RomFS에 영상·인트로가 없다(`tests/test_nintendo_video.py`가 고정).
3. **새 영상은 서버에서만**: 영상·서비스 설정 모두 닌텐도 CDN의 BOSS 작업이다. 그 자료가 지금도 남아 있는지는 공개 서버 접속이 필요해 확인하지 않았다.
4. **에뮬레이터 실행을 하지 않은 이유**: 격리 Azahar의 HLE BOSS·HTTP는 실제 네트워크로 요청을 보낼 수 있다(실행 파일에 httplib·BOSS 작업 처리 포함).
   앱 첫 실행의 SpotPass 등록·접속 확인이 공개 서버(npdl)에 닿을 수 있어, 바깥 접속을 막지 않고는 실행하지 않았다. 막으려면 Windows 방화벽에 격리 `azahar.exe` 차단 규칙을
   넣어야 하는데, 이는 시스템 보안 설정 변경이라 소유자 허락이 필요하다. 실행용 복호화 CXI는 만들어 두었다(`workspace/build/nintendo-video/{jpn,usa,eur}.cxi`, 내용은 원본 그대로).

그래서 이번에는 한국어 문구·글꼴·모듈·적용 절차를 만들지 않았다. 영상이 하나도 없는 상태에서 고칠 수 있는 것은 빈 목록과 ｢서비스 지역 아님/종료｣ 안내뿐이다.

## 4. 다시 시작하려면 필요한 입력 (소유자)

- **보존된 확장 데이터**: 예전에 영상을 받아 둔 본체 SD의 `Nintendo 3DS/<ID0>/<ID1>/extdata/00000000/000004A9`(일본)·`000004AA`(미국)·`000004AB`(유럽)
  폴더 사본(암호화된 채로 괜찮다 — 본체 movable.sed로 풀 수 있다). 한 지역분만 있어도 그 판을 기준판으로 열람·재생을 시험할 수 있다.
- 또는 **공개 서버 첫 접속 허락**: npdl의 위 SpotPass 주소(세 앱 ID × `task1/WORLD-1~4`, `ES?_CNF/WORLD-CFG`)에 자료가 남아 있는지 한 번씩만 확인(자동 재시도 없음, AGENTS 2절).
- 첫 실행 화면만이라도 에뮬레이터로 재현하려면 **격리 Azahar의 바깥 접속 차단(방화벽 규칙) 허락**.

자료가 생기면: 기준판은 그 자료의 지역판으로 고르고(미국판은 시드가 없어 원본 CIA 그대로 설치 가능), 한국 본체 언어 7 처리(2절)와 문구 142개·글꼴을 마리오와 함께 사진과 같은 방식(LayeredFS)으로 맞춘다.

## 5. 한국어화 (2026-12-01, 소유자 결정, 실기 미검증)

소유자 결정(2026-12-01): 서비스가 끝나 대체 서비스가 없어도 앱의 기본 문구·그림은 한국어로 만들어 둔다. 기준판은 ｢유럽판은 빼고, 미국판과 일본판 중
기능상 후기 판인 일본판에 기능이 더 있으면 일본판｣으로 정했다.

### 기준판: 일본판 v3072

| 비교 | 미국판 v0 | 일본판 v3072 |
|---|---|---|
| 실행 코드 | 1,064,960바이트 | 1,130,496바이트(유럽판 v3072와 같은 빌드 계열) |
| 나이 확인 문구 | ｢13세 이상｣ 고정 문구 | 생년월일 입력 안내로 바뀐 개정 문구(같은 RomFS의 미국 영어 문구로 비교) |
| RomFS | — | 유럽 스포츠 채널 아이콘 2개가 더 있다. 레이아웃·소리 묶음은 크기가 같다 |
| 문구 경로 | 언어별 6개(`message/US/…`, `EU/…`) | `rom:/message/JP/EasterWorld.msbt` **하나**(본체 언어와 상관없음) |

일본판이 후기 판이고 문구 파일이 하나뿐이라 코드 패치가 필요 없다. 세 CIA 모두 평문 NCCH라 소유자 원본 CIA에서 HOME 이름·배너·설명서만 바꾼 본편 CIA를 다시 묶어 설치한다(아래, 지역 잠금은 Luma가 푼다).

### 만든 것 — `modules/nintendo-video`

- 문구: `message/JP/EasterWorld.msbt` 142개 레이블 중 원문이 있는 118개(`strings/EasterWorld.json`). 원문이 빈 24개는 일본판에서 쓰이지 않아 두지 않는다.
  용어는 정발 한국판 본체 설정·HOME 메뉴에서 가져왔다: ｢어느새 통신｣, 추가 데이터, 저장 데이터, 배포 동영상 시청(配信動画の視聴), 알림 목록, 비밀번호, 슬립 모드, 본체 사용설명서, 이용 약관.
  이용 안내(약관) 글은 원문 줄 폭 안에서 띄어쓰기 단위로 다시 나눴다.
- 글꼴: 이 앱은 RomFS에 글꼴이 없고 레이아웃의 `font_24px.bcfnt`를 본체 공유 글꼴로 그린다(원본을 한국 본체에서 켜면 한자가 ｢?｣). 한국 공유 글꼴은
  KS X 1001 완성형 2,350자만 있으므로 `k3ee/easter.py`가 번역 글자를 모두 확인한다. 줄 폭은 원문 가장 넓은 줄과 레이아웃의 가장 좁은 글 칸
  (여러 줄 본문 416, 한 줄 130 글꼴 화소 — `workspace/build/group2-survey/video_panes.txt`) 중 큰 쪽 안에 둔다. 위 화면 제목 세 개만 제목 칸(333)으로 따로 적었다.
- 로고: `logo.arc`의 `logo/timg/logo_jp.bclim`(일본판이 고르는 `logo_jp`·`logo_upper_jp` 레이아웃의 그림, 324×80 RGBA8)에서 ｢Nintendo Video｣는 화소 그대로 두고
  아래 줄 ｢ニンテンドービデオ｣만 한국 공유 글꼴로 그린 ｢닌텐도 비디오｣(원래 색·높이·왼쪽 끝, 획을 굵게)로 바꿨다(`k3ee/nintendo_video.py`).
- 산출물(`scripts\build_modules.py nintendo-video` → `workspace/build/dist/sd/luma/titles/000400000004A900/romfs/`): `message/JP/EasterWorld.msbt`, `logo.arc`.

### 확인

- PC: `tests/test_easter_l10n.py`.
- 격리 Azahar(방화벽 차단, TESTING T31): 처음 실행 안내 → 이용 안내 → 성별 → 어느새 통신 → 알림 수신 → 안내 2장 → 빈 영상 목록·통신 체크 → 설정 화면들, 다시 켤 때 로고까지 한국어로 나온다.
  처음 실행 흐름에 생년월일 화면은 없었다(일본판).
- 남은 것: 실기(구형·New 모두).

### HOME 이름·배너·전자 설명서 — 한국어 본편 CIA (2026-12-01, 실기 미검증)

HOME 메뉴는 이름·배너를 본편 ExeFS에서, NS는 업데이트가 없으면 설명서를 본편 콘텐츠 1에서 읽는다. 그래서 소유자 원본 CIA(평문 NCCH)에서 세 가지만 바꾼
본편 CIA 하나를 다시 묶는다(`scripts\build_group2_cia.py nintendo-video` → `workspace/build/group2-cia/nintendo-video-kor-v3072.cia`, 닌텐도 파일이 들어 있어 배포물 아님).
실행 파일·확장 헤더·RomFS·TMD 버전은 원본 그대로다. 서명이 맞지 않으므로 Luma의 서명 패치가 있는 본체에서만 설치된다.

- 이름: SMDH 한국어 칸(언어 7, 원본은 빈칸)에 ｢닌텐도 비디오｣ / 만든 곳 ｢Nintendo｣.
- 배너: CBMD 한국 칸(0x44)이 비어 있어 한국 본체는 공통 모델(영어 로고)을 본다. 일본 칸(9) 모델을 복사해 로고 텍스처 `COMMON1`의 가타카나 줄만
  앱 로고와 같은 방법으로 ｢닌텐도 비디오｣로 바꾼 것을 한국 칸으로 더했다(`k3ee/nintendo_video.py` `korean_banner`, `k3ee/cbmd.py`). 다른 칸·소리는 바이트 그대로.
- 전자 설명서: 일본판 설명서(JPN_ja, 10쪽)의 자리·쪽 짜임 그대로 한국어를 채우고 언어 자리를 KOR_ko로, BcmaInfo는 정발 한국판 본체 설정(v7168) 것을 쓴다
  (`k3ee/group2_manual.py`, 글 `modules/nintendo-video/manual/pages.json`, 그림 9장 `pictures.json`). 법적 고지·문의처는 일본어 원문을 그대로 옮겼고
  한국 연락처를 지어내지 않았다. 영어 WARNING 문단은 원문 그대로(낱말 단위로 다시 나눔). 화면 사진은 격리 Azahar의 한국어 앱 화면(`app-shots`)으로 바꾸거나
  글자 부분만 고쳤다.
- 확인: `tests/test_group2_cia.py`(SMDH 한국어 칸만 바뀜, 배너 한국 칸만 더해지고 로고 텍스처만 다름, 설명서 KOR_ko 짜임·정발 BcmaInfo·바뀐 그림 = 목록,
  CIA에서 아이콘·배너·설명서 말고는 원본과 같음). 격리 Azahar에 CIA를 설치(AM)해 한국 HOME 메뉴에서 이름 ｢닌텐도 비디오｣, 위 화면 배너 아래 줄 ｢닌텐도 비디오｣,
  ｢설명서｣로 연 한국어 목차·본문을 확인했다(TESTING T31).
