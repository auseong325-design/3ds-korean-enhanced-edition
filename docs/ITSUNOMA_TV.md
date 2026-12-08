# 어느새 TV(いつの間にテレビ) — 오프라인 시청 가능성 조사와 한국어화 (2군 후보 5)

**2026-12-01 갱신**: 소유자 결정으로 볼 영상이 없어도 앱 안 문구·로고를 한국어로 만들었다(7절, 모듈 `modules/itsunoma-tv`, 실기 미검증).
아래 1~6절은 2026-11-30 조사 기록이다(4절 4의 ｢한국어화는 되살리기가 아니다｣는 이 결정으로 바뀌었다).

결론(2026-11-30): **보류.** 소유자 원본과 작업공간 보존 자료만으로는 볼 수 있는 영상이 없다. 앱에 든 영상은 `dammy.moflex` 하나인데
이것은 시청 자료가 아니라 **재생기의 자리 채움(3.6초 로고·효과음)**이다. 영상·목록은 모두 SpotPass로 받아 SD 확장 데이터에 쌓던 것이고,
작업공간 어디에도 그 확장 데이터가 없다. 그래서 오프라인 실행·한국어화·산출물은 만들지 않았다(닌텐도 비디오와 같은 판정, [NINTENDO_VIDEO.md](NINTENDO_VIDEO.md)).
정적 조사만 했고 에뮬레이터·실기(구형·New 모두)는 **미검증**이다.

## 1. 받은 것

| 항목 | 값 |
|---|---|
| 원본 | 소유자 CIA `workspace/dumps/jpn/0004000000034700 いつの間にテレビ (CTR-N-JERJ) (v3.0.0) (J)…cia`, SHA-256 `44c611cc0edf800c33d10af80f34472fa951b3d98add1b91af3e84d426a53afa` |
| 타이틀 | `0004000000034700` v3072(3.0.0, 확장 헤더 remaster 3), CTR-N-JERJ, 일본 전용 |
| 풀어 둔 곳 | `workspace/extracted/jpn/0004000000034700_v3072/`(평문 NCCH), `code.bin` SHA-256 `40427af2…1309`(압축 없음) |
| SMDH | 지역 잠금 일본(0x1), 한국어 이름 칸 비어 있음(한국 HOME에서 이름 빈칸, Luma 지역 패치 필요 — 배지 뽑기 센터와 같음) |
| 저장 | 세이브 0x80000, 확장 데이터 ID `0x347`(`extdata/00000000/00000347`), 콘텐츠 1 = 전자 설명서 |

## 2. `dammy.moflex`는 무엇인가 — 자리 채움

- 파일: `romfs/dammy.moflex` 539,016바이트, SHA-256 `0af6083e93952ed9e3fa2744567d6d8296a3793567b0c639a514dbea4774afc6`. 이름도 ｢dummy｣의 오기다.
- 내용(WSL의 ffmpeg로 읽기만, `workspace/build/itsunoma-tv/probe_dammy.sh` → `dammy/`): MobiClip 400×240 60fps **218프레임(3.6초)**,
  ADPCM 스테레오 44.1kHz(평균 −21.7dB, 최대 −3.1dB의 짧은 효과음). 화면은 밝은 바탕에 ｢いつの間にテレビ｣ 로고가 안테나와 함께 떠오르는 것뿐이다
  (`dammy/sheet.png`, 프레임 PNG 218장·`frames.md5`). 방송 영상·안내 영상이 아니다.
- 순정 참조(`dammy_use.txt`): 재생기 준비 함수 0x1A5D9C가 스트림 칸마다 돌며, 칸의 원본(`[칸+0x5D8]`)이 **비어 있을 때만** 0x1A5E04의
  `add r1, pc, #…`(→ 0x1A6088 ｢rom:/dammy.moflex｣)로 경로를 넘겨 0x123F80(경로로 열기)을 부른다. 원본이 있으면 0x124218로 아카이브 핸들과 64비트 위치에서 연다
  (받은 영상). 이 문자열을 가리키는 곳은 이 한 곳뿐이다. → 받은 영상이 없는 칸을 채우는 자리 채움이다.
- RomFS·설명서 안에 다른 MobiClip 자료(`L2 AA AB`)는 없다(magic 3번은 모두 `dammy.moflex` 안).

## 3. 앱 진입·목록·재생, 확장 데이터·SpotPass, 지역·언어

- 코드 기반은 닌텐도 비디오와 같은 ｢EASTER｣다(문구 파일 `EasterWorld.msbt`, 소리 `EasterSound.bcsar`, 이용 안내 문구 ｢EASTER enables you to enjoy video content…｣).
  이 판은 일본 전용 화면(`commercialMenu`·`commercialView`·`commercialThumb2`)이 더 있다.
- 목록·영상: `%s/ESTSaveData`(확장 데이터 `est:` 아카이브)에서 읽는다. 받기는 BOSS(SpotPass) 작업 `task1/AX1~3`·`CX1~3`(콘텐츠), `NTD`, `DCM`, `DBN`,
  서비스 설정 `0ER_CNF`(`CFG-TEST`), 주소 `https://a248.e.akamai.net/f/248/103046/10m/npdl.c.app.nintendowifi.net/p01/nsa/G0VUurQf4EVYe37v/…`
  (SpotPass 앱 ID `G0VUurQf4EVYe37v`). 접속 확인 `http://…/CHECK`·로그 업로드(`logtv-*`), 호스트 꼬리 `.est.c.app.nintendowifi.net`.
- 서비스 지역·종료: `JapanOnly.msbt`에 ｢サービス対象外地域です｣(OutOfServiceArea), ｢『いつの間にテレビ』のサービスは終了しました｣(serviceEndMessage) 화면이 있다.
  판단 자료는 서버 설정(CNF)이다. 서비스는 끝났다(2012).
- 언어: 이 판은 본체 언어와 상관없이 `rom:/message/JP/JapanOnly.msbt` 하나만 연다(경로가 고정, 언어 폴더 고르기 없음). 한국 본체(언어 7)에서도
  일본어로 뜰 것이다 — Flipnote처럼 없는 언어 폴더로 멈추는 문제는 없을 것으로 본다(정적, 미검증). 한글 표시는 문구를 바꿀 때 글꼴 확인이 필요하다(지금은 하지 않음).
- 지역: SMDH가 일본 전용이라 한국 HOME에서는 Luma의 지역 패치가 있어야 아이콘이 뜬다. 서버 쪽 ｢서비스 대상 지역｣ 판정은 CNF라 지금은 재현할 수 없다.

## 4. 왜 보류인가 — 막힌 조건

1. **시청 자료 없음**: 앱 안 영상은 자리 채움 로고뿐(2절). 작업공간 전체(`workspace/dumps`·`extracted`·`private`의 SD 조사 결과·격리 Azahar SD)에
   확장 데이터 `00000347`이나 받은 영상이 없다.
2. **새 자료는 서버에서만**: 위 SpotPass 작업이 유일한 공급원이다. 자료가 지금 남아 있는지는 공개 서버 접속이 필요해 확인하지 않았다(지시).
3. **목록 화면까지도 서버 설정에 기댄다**: 첫 실행은 확장 데이터를 만들고 SpotPass를 등록하며, 서비스 지역·종료 판정이 CNF 자료다.
   격리 Azahar의 HLE BOSS·HTTP가 실제 네트워크로 나갈 수 있어(닌텐도 비디오 3절과 같은 이유) 바깥 접속을 막는 방화벽 규칙 없이 에뮬레이터 실행을 하지 않았다.
4. 자리 채움 로고만으로 한국어화할 대상은 첫 실행 안내·빈 목록·서비스 종료 안내 정도라, 볼 영상이 없는 앱을 한국어화하는 것은 이 프로젝트의 ｢되살리기｣가 아니다.

## 5. 다시 시작하려면 필요한 소유자 자료

- **보존된 확장 데이터**: 예전에 어느새 TV를 쓰던 본체 SD의 `Nintendo 3DS/<ID0>/<ID1>/extdata/00000000/00000347` 폴더 사본(암호화된 채로, 그 본체의 movable.sed로 푼다).
  받아 둔 영상·목록이 그 안에 있으면 그것을 기준으로 오프라인 재생을 시험한다.
- 또는 **공개 서버 첫 확인 허락**: 위 SpotPass 주소(`G0VUurQf4EVYe37v`의 `task1/*`, `0ER_CNF`)에 자료가 남았는지 한 번씩만(자동 재시도 없음, AGENTS 2절).
- 에뮬레이터로 첫 실행 화면만 보려면 **격리 Azahar 바깥 접속 차단(방화벽 규칙) 허락**.

## 6. 남긴 것

- 고정 시험 `tests/test_itsunoma_tv.py`: RomFS에 MobiClip 자료가 `dammy.moflex` 하나뿐(해시·400×240·60fps 머리), 그 문자열의 유일한 사용처가 ｢원본 없는 칸｣ 분기,
  확장 데이터 ID 0x347, 문구 경로 고정, SpotPass 앱 ID, SMDH 일본 잠금·한국어 이름 빈칸.
- 조사 산출물(재현용, 저장소 밖): `workspace/build/itsunoma-tv/`(`probe_dammy.sh`, `dammy/` 프레임·소리·ffprobe, `dammy_use.txt` 디스어셈블, `messages.txt` 문구 446줄).
- 전체 pytest 387 passed, 8 warnings(505.97s, 2026-11-30, 이 시험 3개 포함).
- 만들지 않은 것: 모듈·LayeredFS·CIA·관리 앱 항목. 실제 SD·NAND에 쓰지 않았고 외부에서 받은 것·서버 접속 없음.

## 7. 한국어화 (2026-12-01, 소유자 결정, 실기 미검증)

- 문구: `message/JP/JapanOnly.msbt` 126개 레이블 중 원문이 있는 103개(`modules/itsunoma-tv/strings/JapanOnly.json`). 엔진이 닌텐도 비디오와 같아(EASTER)
  용어·문장은 닌텐도 비디오 한국어와 맞췄다. 소프트웨어 이름은 『어느새 TV』, コンテンツ는 ｢콘텐츠｣, 광고 갤러리·광고 보기·쿠폰 보기.
  글자·줄 폭 확인은 닌텐도 비디오와 같은 방법(`k3ee/easter.py`, 이 앱의 레이아웃 글 칸은 `workspace/build/group2-survey/itsunoma_panes.txt`).
- 로고: `logo.arc`의 `logo/timg/logo.bclim`(324×68). 원래 로고는 둥근 고딕 ｢いつの間にテレビ｣의 ｢レ｣ 세로획이 위로 솟아 초록 안테나 전파가 나온다.
  한국어는 ｢어느새 TV｣를 둥근 글꼴 **Jua**(SIL OFL 1.1, Google Fonts, `workspace/fonts/Jua-Regular.ttf` — Git 밖, `K3EE_ITSUNOMA_FONT`로 바꿀 수 있음)로
  원래 글자 색·높이·획 굵기(5화소)에 맞춰 가운데에 쓰고, ｢새｣의 오른쪽 세로획을 원래 기둥 높이까지 늘려 원래 초록 전파(화소 그대로)를 얹었다. ™도 원래 그림.
  세로획은 따로 그린 기둥을 붙이지 않고 획 자체를 늘린다(4배 크기 마스크에서 곧은 부분 한 줄을 위로 채우고 원래 둥근 윗끝을 새 윗끝으로 옮긴 뒤 한꺼번에 줄임).
  처음에는 둥근 기둥을 따로 그려 붙여서 획 끝과 만나는 곳에 이음새가 보였다(소유자 지적, 2026-12-01 고침 — HOME 배너·앱 로고 모두,
  미리보기 `workspace/build/group2-survey/logo_both1.png`, 격리 Azahar HOME 배너 `shots/t2.png`).
  비교 그림 `workspace/build/group2-survey/itsunoma_logo_compare.png`. **글꼴·배치는 시안이다(소유자 검토 전).**
- 산출물(`scripts\build_modules.py itsunoma-tv` → `luma/titles/0004000000034700/romfs/`): `message/JP/JapanOnly.msbt`, `logo.arc`. 코드 패치 없음.
- 격리 Azahar(TESTING T31): 처음 실행 안내 → 이용 안내 → 생년월일 → 성별 → 어느새 통신 → 알림 수신 → 안내 → 빈 목록·통신 체크 → 설정, 다시 켤 때 로고까지 한국어.
- HOME 이름·배너·전자 설명서: 닌텐도 비디오와 같은 방법으로 본편 CIA 하나를 다시 묶는다(`scripts\build_group2_cia.py itsunoma-tv` →
  `workspace/build/group2-cia/itsunoma-tv-kor-v3072.cia`, 배포물 아님, 자세한 것은 [NINTENDO_VIDEO.md](NINTENDO_VIDEO.md) 5절 끝).
  - 이름: SMDH 한국어 칸에 ｢어느새 TV｣.
  - 배너: 지역 칸 없이 공통 모델만 있다. 공통 모델을 복사해 로고 텍스처 `COMMON1`(512×128)을 앱 로고와 같은 방법(Jua, 흰 테두리, `BANNER` 자리값)으로
    ｢어느새 TV｣로 바꾼 것을 한국 칸(0x44)으로 더했다(`k3ee/itsunoma_tv.py` `korean_banner`). **앱 로고와 같은 시안이다(소유자 검토 전).**
  - 전자 설명서: 일본판(JPN_ja, 11쪽)에 한국어(`modules/itsunoma-tv/manual/pages.json`), 그림 11장(`pictures.json` — 생년월일·설정·SpotPass·알림 화면은
    격리 Azahar에서 원본과 같은 선택 상태로 다시 찍었다). 법적 고지·문의처는 일본어 원문 그대로 옮김.
  - 격리 Azahar에 설치해 HOME 이름·배너·설명서 확인(TESTING T31). `tests/test_group2_cia.py`.
- 남은 것: 광고 갤러리 안쪽 화면(받은 광고가 없어 못 봄), 로고·배너 시안 검토, 실기.
