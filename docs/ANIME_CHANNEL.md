# 닌텐도 애니메이션 채널(Nintendo Anime Channel) — 오프라인 재생 가능성 조사와 한국어화 (2군 후보 4)

**2026-12-01 갱신**: 소유자 결정으로 볼 영상이 없어도 앱 안 문구·글꼴·그림을 한국어로 만들었다(7절, 모듈 `modules/anime-channel`, 실기 미검증).
아래 1~6절은 2026-11-30 조사 기록이다.

결론(2026-11-30): **보류.** 이 앱은 목록(카탈로그)·썸네일·영상을 모두 서버에서 받아 그때그때 재생하는 **스트리밍 전용**이고, 앱 안에 영상이 하나도 없으며
받은 영상을 저장하지 않는다. 작업공간에도 보존된 자료가 없다. 네트워크가 없으면 시작 화면 다음에 ｢인터넷에 연결해 주십시오｣ 알림만 되풀이된다.
로컬로 완결되는 의미 있는 기능이 없어 한국어화·산출물은 만들지 않았다(닌텐도 비디오·어느새 TV와 같은 판정). 정적 조사만 했고 에뮬레이터·실기(구형·New 모두)는 **미검증**이다.

## 1. 받은 것과 실제 버전

| 항목 | 값 |
|---|---|
| 원본 | 소유자 CIA `workspace/dumps/eur/0004000000141200 Nintendo Anime Channel (CTR-N-KLTP) (v0.1.0) (W)…cia`, SHA-256 `e246dbc39ee9b41d592f2126e6afdf641c6749852f84bc4739a0e9ad81f38ec3` |
| 타이틀 | `0004000000141200` **v16(0.1.0)**, 확장 헤더 remaster 0, CTR-N-KLTP. 유럽·호주 전용(SMDH 지역 0xC) |
| 풀어 둔 곳 | `workspace/extracted/eur/0004000000141200_v16/`(평문 NCCH, 코드 압축), RomFS 169개, 콘텐츠 1 = 전자 설명서(1,136,571바이트) |
| 엔진 | Mobiclip ｢Lightning/Reed｣ 플레이어 + Lua 스크립트(`romfs/bootapp/resources/scripts`, `init.json`의 `buildName: "RC1"`, 2015-02-03 내보냄) |
| 저장 | `config.json`: 확장 데이터 ID 5138(0x1412), `useSDCard: false`. 저장하는 것은 이어 보기 위치(`currentlyPlaying.txt`)와 보호자 PIN뿐(`savehelper.lua`, `currentlyplaying.lua`) |

## 2. 앱 안에 무엇이 있나 — 영상·페이지 없음

- RomFS: Lua 스크립트, 장면(`scenes/*.scene`)·부품(`prefabs`), 스프라이트 묶음 4개, 글꼴(BMFont 비트맵 `nintendo_14/18`), 효과음·메뉴 배경음, 문구 `strings/eur_<언어>/strings.json`(103개),
  인증서 5개. **MobiClip 영상(.moflex)·내장 웹 페이지·카탈로그 사본이 없다.**
- `scripts/content/debugcatalog.lua`: 개발용 견본 카탈로그(이나즈마 일레븐 26화의 제목·설명)가 코드에 들어 있지만 `useDebugCatalog = false`로 꺼져 있다.
  켜더라도 영상 52개·썸네일 28개 주소는 모두 원격(`https://dm13bvvnwveun.cloudfront.net/…moflex`·`.3dst`, `lightning-server.ext.mobiclip.com`)이고,
  나이 등급 머리 영상 `rom:/data/age-preroll-video/GB-6.moflex`는 RomFS에 없다. 즉 목록 글자만 나오고 볼 수 있는 것은 없다 — 순정 동작도 아니다.

## 3. 시작·목록·재생 흐름과 스트리밍·저장 경계

1. `bootstrap.lua` → `splashpage.lua`(시작 화면) → `lightningplayer.lua`.
2. 보호자 제한 확인(PIN, `pcpincode.lua`) 뒤 `connectingToNetworkFlow()`: `ReedPlayer_isNetworkAvailable()`이 거짓이면 `MSG_NO_NETWORK`
   (｢Please connect your system to the internet to access the Nintendo Anime Channel.｣)을 띄우고 **while 문으로 다시 묻는다**.
3. 카탈로그: `cataloghandler.lua` `getRoot()` — 서비스 토큰(NNID 필요, 없으면 `MSG_NNID_REQUIRED`)을 받아 `https://front-lightning.nintendo.eu/front/service`에
   `vnd.nerd.nppmessage+json` POST. 목록 행·항목·썸네일(`getImageFromPathAdvanced(url)`)은 그 응답으로 만든다.
4. 재생: `playbackpage.lua`가 `VideoComponent`로 항목의 `mediaUrls[언어]`를 HTTP로 바로 연다(헤더 `X-LightningSesame`). 403은 ｢일회용 URL 만료｣로 처리한다.
   광고 배너(`eshopbanner.lua`)·통계(`googleanalytics.lua`)도 원격. **받은 영상을 파일로 남기는 코드가 없다**(저장은 1절의 두 가지뿐).
→ 네트워크·NNID·서버 응답이 모두 있어야 목록이 생긴다. 서비스는 2018년에 끝났고, 지금 서버가 응답하는지는 공개 서버 접속이 필요해 확인하지 않았다(지시).

## 4. 한국 지역·언어

- SMDH 지역 0xC(유럽·호주) → 한국 HOME에서는 Luma 지역 패치가 있어야 아이콘이 뜬다. SMDH 한국어 이름 칸은 비어 있다.
- UI 문구: `init.json`의 `localePathFormats`(`<LANGUAGE>_<COUNTRY>`, `<REGION>_<LANGUAGE>`, `<LANGUAGE>`)로 `strings/` 아래 폴더를 찾고 없으면 `strings.json`(= `eur_en`과 바이트가 같은 영어)을 쓴다.
  한국어(ko) 폴더가 없으므로 한국 본체에서는 영어로 뜰 것이다(정적, 미검증).
- 영상 언어: `languagepage.lua`가 항목의 `mediaUrls`에 있는 언어만 켠다(en·fr·de·es·it·nl·pt·ru). 본체 언어가 그중에 없으면 처음 고른 언어 또는 하나뿐인 언어를 쓴다.
- 글꼴: BMFont 비트맵(`nintendo_14` 342자·`nintendo_18` 324자, 라틴·키릴, **한글 0자**). 한국어 UI는 새 글꼴 그림(3dst)이 필요하다 — 보여 줄 목록이 없어 하지 않았다.

## 5. 보류 이유와 다시 시작하려면 필요한 입력

막힌 곳: (1) 앱 안 영상·카탈로그 없음, (2) 받은 영상을 저장하지 않는 구조라 본체 SD에도 남는 자료가 없다(확장 데이터 0x1412는 이어 보기 위치뿐),
(3) 목록은 서버 카탈로그 + NNID 서비스 토큰, 영상은 원격 스트리밍, (4) 작업공간에 `*.moflex`(어느새 TV의 자리 채움 말고)·`00001412`·카탈로그 사본이 없다.

필요한 입력(소유자):
- 예전에 받아 둔 **카탈로그 응답·영상 파일** 같은 자료가 따로 있다면 그 사본(앱 구조상 본체에는 남지 않는다 — 있다면 PC 녹화·캡처 등 앱 밖 자료).
- 또는 **공개 서버 첫 확인 허락**: `front-lightning.nintendo.eu/front/service`와 CloudFront 주소가 지금 응답하는지 한 번만(자동 재시도 없음, AGENTS 2절).
  응답하더라도 NNID 서비스 토큰이 필요해 Pretendo(PNID)로 되는지는 따로 확인해야 한다.
- 시작·｢인터넷 연결｣ 화면만이라도 에뮬레이터로 보려면 **격리 Azahar 바깥 접속 차단(방화벽 규칙) 허락**(닌텐도 비디오 3절과 같은 이유).

## 6. 남긴 것

- 고정 시험 `tests/test_anime_channel.py`: 원본·버전, RomFS에 MobiClip 자료 없음, 견본 카탈로그가 꺼져 있고 영상·썸네일이 모두 원격·머리 영상 경로가 RomFS에 없음,
  네트워크 없을 때 `MSG_NO_NETWORK` 반복, 저장 범위, 언어 폴더(한국어 없음·기본 = 영어), 글꼴에 한글 없음, SMDH 지역.
- 전체 pytest 391 passed(2026-11-30, 이 시험 4개 포함).
- 만들지 않은 것: 모듈·LayeredFS·CIA·관리 앱 항목. 외부에서 받은 것·서버 접속·실제 SD·NAND 쓰기 없음.

## 7. 한국어화 (2026-12-01, 소유자 결정, 실기 미검증)

- 문구: 한국 본체에는 맞는 언어 폴더가 없어 엔진이 기본 파일 `strings/strings.json`을 읽는다(격리 Azahar에서 이 파일만 바꿔 한국어가 나오는 것으로 확인).
  103개 중 100개를 옮겼다(`modules/anime-channel/strings/strings.json`; `MSG_ID`·시간 자리·화살표 그림 글자는 원문 그대로). 영어 원문에 남은 개발명
  ｢"LIGHTNING"｣은 앱 이름 ｢닌텐도 애니메이션 채널｣로 옮겼다. 나이 등급 문장은 `exploded_strings`의 변수(AGE)를 그대로 둔 채 한국어 어순으로 바꿨다.
  용어: 청소년 보호 기능, 비밀번호, 전체 이용가·12세 이상 이용가, 음성(Audio), 이어 보기, 이용 약관, 개인정보 처리방침.
- 글꼴: 화면 글자는 RomFS의 BMFont `fonts/nintendo_14`·`nintendo_18`(본체 글꼴 NTLG-DB를 구운 것, 한글 0자)로 그린다. `k3ee/bmfont.py`(BMFont 이진 v3·`.3dst` 텍스처
  읽기·쓰기, 원본과 바이트 왕복)와 `k3ee/anime_channel.py`가 번역에 쓴 글자 중 없는 256자(한글 등)를 한국 본체 공유 글꼴에서 ｢H｣ 높이 비로 줄여 그려 더한다.
  원래 글리프는 자리·화소 그대로 두고 쪽을 512×512로 넓혔다(쪽 하나 1MB, 같은 앱의 `atlas_2`도 512×512). 화소는 원본처럼 흰색×알파(R=G=B=A).
- e숍 안내 띠: 재생 화면의 ｢Learn more about this game on [Nintendo eShop]｣은 사용자 언어별 그림인데 한국어(ko) 칸이 없어 장면 기본값인 영어 띠가 쓰인다.
  `sprites/atlas_3`의 `LearnMore_en`만 ｢이 게임의 자세한 정보는 [Nintendo eShop]｣으로 바꿨다(단추·손 그림은 화소 그대로). 서버 없이는 재생 화면에 갈 수 없어 화면 확인은 못 했다.
- 시작 로고 ｢Nintendo Anime Channel｣은 유럽 8개 언어판도 영어 로고 하나를 쓰므로 그대로 둔다.
- **NNID 없음 에러 창(022-1021, 2026-12-01 소유자 요청)**: 앱은 처음에 act에서 서비스 토큰(클라이언트 ID `6bdab063…`)을 받는데, 못 받으면
  `cataloghandler.lua`가 act 에러 번호를 시스템 에러 창(`Application_displayErrorFromCode`)으로 띄운 뒤 자기 문구 `MSG_NNID_REQUIRED`를 낸다.
  격리 Azahar에서 그 번호를 찍어 보니 `221021`(숫자), 주 ID 0이었다. 022-1021은 ｢이 본체에 NNID가 등록되어 있지 않음｣이다(act 에러 표,
  일본판 에러 문구 자료 `0004009B00012202` v16384: ｢この本体にはニンテンドーネットワークIDが登録されていません｣). 그런데 한국 본체의 에러 문구 자료
  `0004009B00012502`(v12288, CDN)에는 같은 번호가 ｢고객님이 거주 중인 국가에서는 닌텐도 네트워크 ID를 사용하는 네트워크 서비스 이용이 불가능합니다｣로
  적혀 있어(한국은 NNID를 열지 않았으므로) 국가 차단처럼 보인다. **앱도 서버도 나라를 막은 것이 아니다**(앱의 나라 확인은 서버가 빈 목록을 줄 때의
  `MSG_COUNTRY_NOT_AVAILABLE`뿐이고, 그 서버는 이미 없다).
  - 고친 것: `cataloghandler.lua`의 그 조건에 `and errorcode ~= 221021` 하나만 더해, NNID 없음일 때는 시스템 에러 창 없이 앱 자기 문구
    ｢닌텐도 네트워크 ID를 확인할 수 없습니다. …유효한 ID가 필요합니다.｣만 나오게 했다(`k3ee/anime_channel.py` `catalog_handler`). 다른 에러 번호는 원래대로 띄운다.
    격리 Azahar(act가 빈 응답만 주는 HLE라 늘 NNID 없음)에서 시스템 에러 창이 사라진 것을 확인했다.
  - 한국 본체 에러 문구 자료 자체는 공유 데이터 타이틀이라 Luma LayeredFS로 바꿀 수 없어 그대로 두었다. 다른 NNID 소프트웨어(포켓몬 뱅크 등)에서는 같은 문구가 계속 나온다.
  - 실기에서 PNID가 연결된 본체라면 이 에러가 아예 나오지 않고, act가 연결된 계정 서버(Nimbus Pretendo 모드면 Pretendo)에 이 앱의 서비스 토큰을
    요청한다. 토큰을 받더라도 목록 서버는 이미 없으므로 ｢서버에 접속할 수 없습니다.｣(`MSG_CATALOG_DL_FAILED`)로 끝날 것으로 보인다(미검증). 공개 서버에 처음 붙는 일이므로 와이파이를 켜고 시험하기 전에 소유자에게 알린다.
- 산출물(`scripts\build_modules.py anime-channel` → `luma/titles/0004000000141200/romfs/bootapp/resources/`): `strings/strings.json`, `fonts/nintendo_14.fnt`·`_0.3dst`·`_0.png`,
  `nintendo_18` 같은 셋, `sprites/atlas_3.3dst`·`.png`(PNG는 엔진이 쓰지 않을 수 있으나 짝을 맞춰 둔다), `scripts/content/cataloghandler.lua`(위 한 줄).
  실행 파일 코드 패치 없음.
- 격리 Azahar(TESTING T31): 시작 로고 → ｢닌텐도 애니메이션 채널 / 목록을 불러오고 있습니다...｣ → (에뮬레이터는 네트워크가 있다고 답해) 에러 022-5362 →
  ｢닌텐도 네트워크 ID를 확인할 수 없습니다.…｣가 더한 한글 글리프로 나온다. 실기에서 와이파이를 끄면 ｢인터넷에 접속해 주십시오｣ 문구가 나와야 한다(미검증).
- HOME 이름·전자 설명서: 닌텐도 비디오와 같은 방법으로 본편 CIA 하나를 다시 묶는다(`scripts\build_group2_cia.py anime-channel` →
  `workspace/build/group2-cia/anime-channel-kor-v16.cia`, 배포물 아님, 자세한 것은 [NINTENDO_VIDEO.md](NINTENDO_VIDEO.md) 5절 끝).
  - 이름: SMDH 한국어 칸에 ｢닌텐도 애니메이션 채널｣. 배너는 유럽 8개 언어판이 함께 쓰는 영어 로고라 그대로 둔다(시작 로고와 같음).
  - 전자 설명서: 유럽판 영어(EUR_en, 11쪽)에 한국어(`modules/anime-channel/manual/pages.json`). 공통 그림 묶음(`Common_texture.arc`·`07_01.arc`)은
    정발 한국판 BcmaInfo가 적는 `KOR_ko_texture.arc`에 합쳤다. 그림 5장(`pictures.json`: HOME 화면, 불러오기 화면은 한국어 앱 화면으로, 목록·재생·설정 화면은
    앱이 그리는 글자만 앱 한국어 문구로 — 시리즈 이름·영상은 서버 콘텐츠라 그대로). 9쪽 오픈 소스 라이선스 원문(LuaJIT·Lua·Easing Equations)과 운영사 주소는
    영어 그대로 두고, 한국 공유 글꼴의 라틴 글자가 넓어 넘치는 만큼 그 블록 글자 크기만 0.88배로 줄였다(`shrink`). 문의처는 유럽판 내용 그대로.
  - 격리 Azahar에 설치해 HOME 이름·설명서, HOME에서 시작한 앱의 한국어 문구 확인(TESTING T31). `tests/test_group2_cia.py`.
- 남은 것: 설정·보호자 확인·언어 선택 화면(서버 목록이 있어야 감), 실기.
