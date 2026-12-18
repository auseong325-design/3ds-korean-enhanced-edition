# 마리오와 함께 사진(Photos with Mario) 한국어화 (2군)

정발 3DS에 들어 있는 마리오 AR 카드를 비추면 마리오·친구들 모형이 카드 위에 나타나고, 그 장면을 사진으로 찍어 SD 카드(닌텐도 3DS 카메라)에 저장하는 작은 앱이다.
서버가 필요 없어 오프라인에서 전부 쓸 수 있다. 한국에는 나오지 않았다([GROUP2.md](GROUP2.md) 0절 후보 2).

## 1. 받은 것과 기준판 (2026-11-29)

소유자 CIA(`workspace/dumps/<지역>/`, 풀어 둔 곳 `workspace/extracted/<지역>/<TID>_v0/`). 셋 다 TMD 버전 0, 콘텐츠 0(본편)·1(전자 설명서).

| 지역 | 타이틀 ID | 제품 코드 | 빌드 정보(`DebugData/BuildInfo.txt`) | SMDH 지역 | 암호화 | 언어 폴더 |
|---|---|---|---|---|---|---|
| 일본 | `00040000000B4600` | CTR-N-NACJ | 2013-02-25, r1888, Pilot | 일본(0x1) | 일반 | JpJapanese·UsEnglish |
| 미국 | `0004000000130500` | CTR-N-NACE | 2014-04-21, r2034, Pilot | 북미(0x2) | 일반 | Jp·Us 3·Eu 5 |
| 유럽 | `0004000000130600` | CTR-N-NACP | 2015-06-19, r2061, Develop | 유럽·호주(0xC) | **시드** | Jp·Us 3·Eu 8 |

원본 CIA 해시(SHA-256): 일본 `56a27380…`, 미국 `8d836407cd31c4723b4b542e7e4a3eee31c08ef401f0f69be4ca122411f03e0b`, 유럽 `773acbf9…`(전체 값은 각 `info.json`).
미국판 풀린 코드 `exefs/code.bin` = `e9c20f36296b92d61054ec54b68dc4d026131f320cdc79fe33fac6dfb6b407f2`(1,617,920바이트).

**기준판: 미국판 v0.**
- 미국판과 유럽판의 실행 코드는 **4바이트만 다르다**: 빌드 지역 문자열(`0x10055C`, ｢Us｣/｢Eu｣)과 타이틀 ID 하위 바이트(`0x115674`·`0x1156F4`). 같은 프로그램이다.
  RomFS도 언어 폴더 수만 다르다(유럽판에 네덜란드어·포르투갈어·러시아어가 더 있다). 일본판은 그보다 앞선 빌드(r1888)이고 일본어 하나만 고른다.
- 미국판은 시드 암호화가 아니어서 **소유자 원본 CIA를 한국 본체에 그대로 설치·실행할 수 있다**. 유럽판은 시드가 필요해(한국 본체에는 그 시드가 없다)
  일러스트 교환 일기처럼 다시 묶은 CIA가 있어야 한다. SMDH 지역 잠금은 Luma의 HOME 패치가 푼다(배지 뽑기 센터 미국판이 한국 본체에서 실행됨, TESTING T13).
  배지 뽑기 센터처럼 앱 안에서 본체 지역을 보고 일본으로 바꾸는 처리는 이 앱에서 찾지 못했다(3절 — 지역은 빌드 문자열로만 정한다).
- 미국판을 쓰면 닌텐도 타이틀은 사용자가 가진 원본 그대로, 이 프로젝트는 LayeredFS 파일 3개만 낸다(AGENTS 3절의 기본 후보와 같은 꼴).

## 2. 순정판 구성

- RomFS(미국판 68개): `LayoutData/*.szs`(레이아웃 16개), `LocalizedData/<지역언어>/{LayoutData/Font.szs, MessageData/LayoutMessage.szs, SystemMessage.szs}`,
  `ObjectData/*.szs`(마리오·루이지·피치·쿠파·키노피오 등 모형), `EffectData`, `SoundData`(BCSAR), `DebugData`.
  `*.szs`는 Yaz0로 압축한 **NARC**다(`k3ee/narc.py`, 세 판의 183개가 원본과 같은 바이트로 다시 묶인다).
- 문구: MSBT 11개, 레이블 22개(셔터·타이머·카메라 안내·저장 확인·휴식 권고·SD 카드 오류 3개). 언어마다 따로 있다.
- 글꼴: 언어마다 `Font.szs` 안에 **그 언어 문구에 쓰인 글자만 담은** bcfnt 셋 — `MarioFont32`(LA4, 흰 획 + 검은 테두리, 제목·버튼),
  `MessageFont14`·`MessageFont18`(A4, 시스템 글꼴과 같은 서체). 미국 영어판은 21·39·40자.
  버튼 그림 글자(`\ue000` Ⓐ, `\ue001` Ⓑ, `\ue073` HOME)는 이 글꼴에 없고 실행 중 본체 공유 글꼴에서 그린다(에뮬레이터에서 확인).
- 첫 진입: 제목 화면(｢Press the R Button!｣) → R → 카메라 화면(AR 카드 안내). 처음 실행 때 따로 동의·설정 화면은 없다.
  R은 바로 촬영, Y는 10초 타이머 촬영이다(카드 없이도 동작, 에뮬레이터 확인). 카드를 인식한 뒤의 잡기·놓기 버튼과 안쪽·바깥쪽 카메라 안내는
  문구·레이아웃으로만 알고 화면으로는 보지 못했다(6절).
- 저장: 촬영하면 ｢Save to Nintendo 3DS Camera?｣ → Ⓐ로 SD `DCIM/<번호>NIN03/HNI_####.JPG`(+입체 사진 `.MPO`)에 저장한다.
  SD 카드 오류는 `SystemMessage/GuideLine.msbt`의 3개 문구(빈 용량 부족·사진 수 한도·처리 실패).
- HOME 메뉴: SMDH 이름(｢Photos with Mario｣)은 언어 칸 0–5·8–10의 9칸에만 있고 **한국어 칸(7)이 비어 있다** → 한국 HOME 메뉴에서 이름이 빈칸(배지 뽑기 센터와 같은 현상).
  배너는 영어 로고(언어 칸 없음).
- 전자 설명서: 콘텐츠 1 `Manual.bcma`(미국판 407,711바이트, 영어·프랑스어·스페인어). 한국어 설명서는 7절(설명서 업데이트 CIA, 실기 미검증).

## 3. 한국 본체에서 고르는 폴더 (코드 분석, unicorn으로 확인)

- `0x10101C`: 빌드 지역 문자열(`0x10055C`)을 ｢Eu｣·｢Jp｣·｢Us｣·｢Cn｣·｢Kr｣·｢Tw｣와 견주어 지역 바이트 `[0x2776C0]` = 0x00·0x10·0x20·0x30·0x40·0x50.
- `0x100C38`: 본체 언어(`0x102514` = 본체 설정 블록 0xA0002)와 지역 바이트로 폴더 코드 `[0x2776C1]`를 정한다.
  지역 0x20(미국판)은 언어 2 → 0x22(UsFrench), 5 → 0x25(UsSpanish), **그 밖(한국어 7 포함) → 0x21(UsEnglish)**.
- `0x107E2C`: 폴더 코드를 표 `0x2558B4`(16쌍)에서 찾아 `LocalizedData/%s/%s`의 폴더 이름을 얻는다. 표에 `KrKorean`(0x47)·`CnSimpChinese`·`TwTradChinese`도 있어
  엔진은 한국어 자리를 알지만, 미국판 빌드는 지역이 ｢Us｣로 고정이라 쓰지 않는다. 표에 없으면 `JpJapanese`.
- 결론: 한국 본체에서 미국판은 `rom:/LocalizedData/UsEnglish/`를 읽는다. 막히는 지역·언어 처리가 없으므로 **코드 패치 없이** 그 자리 파일 3개만 한국어로 바꾼다
  (일러스트 교환 일기 `JP_English`와 같은 방식). 다른 언어 폴더·코드·ExeFS는 그대로다. `tests/test_mario_photo.py`가 코드를 unicorn으로 돌려 확인한다.

## 4. 만든 것

- 모듈 `modules/mario-photo/`(`module.json`, `strings/messages.json`) → `k3ee/mario_photo.py:romfs_files`.
- 문구 22개: 일본어판을 기준으로 옮기고 용어는 기존 한국어화와 맞췄다(안쪽·바깥쪽 카메라, 닌텐도 3DS 카메라, ｢\ue073을 누르면 HOME 메뉴로 돌아갑니다｣, ｢그만두기｣).
  저작권 줄 ｢© 2013-2014 Nintendo｣는 미국판 그대로. 레이블·버튼 그림 글자는 원본과 같다.
- 글꼴: 원래 글리프는 그대로 두고, 그 글꼴로 그려지는 문구(레이아웃 글 칸 → 글꼴, `PANE_OF`·`FONT_OF`)의 한글을 **한국 본체 공유 글꼴**
  `cbf_ko-Hang-KR`(닌텐도 CDN `0004009B00014202` v1024, `scripts/fetch_nus.py --group fonts`)에서 만들어 덧붙인다(엇갈림 Mii 광장 글꼴과 같은 방식).
  MessageFont14·18은 라틴 대문자 높이로 배율(0.600·0.783)을 재 그대로 줄이고, MarioFont32는 0.955배에 획을 1화소 굵게, 원래 글자와 같은 2화소 검은 테두리를 두른다.
  셀 밖으로 나가지 않게 배율을 줄이고 아래로 넘치면 올린다. 더한 글자: MarioFont32 14자, MessageFont14 62자, MessageFont18 54자.
  `Font.szs`는 41,600 → 77,312바이트(압축 10,866 → 28,268). 다른 언어(일본어 44,800)와 같은 자릿수다.
- 글 칸: 레이아웃 BCLYT의 글 칸 폭·높이와 글꼴 크기로 한국어 줄 폭을 계산해 21곳 모두 칸 안(가장 넓은 것: HOME 안내 251/310, 버튼 ｢Ⓑ 그만두기｣ 100/120).
- 시험용 CIA: `scripts/build_mario_photo_cia.py` — SMDH 한국어 칸에 ｢마리오와 함께 사진｣을 넣고 암호화하지 않은 NCCH로 다시 묶는다(그 밖은 원본 그대로).
  HOME 메뉴 이름이 빈칸이어도 괜찮으면 소유자 원본 CIA로 충분하다.
- 분석 도구: `workspace/build/mario-photo/clyt_panes.py`(레이아웃 글 칸), `font_preview.py`(글리프 그림), `verify_cia.py`(CIA 대조).

## 5. 빌드·적용·되돌리기

```
.venv\Scripts\python.exe scripts\build_modules.py mario-photo        # 결과: workspace/build/dist/sd/luma/titles/0004000000130500/romfs
.venv\Scripts\python.exe scripts\build_mario_photo_cia.py            # (선택) HOME 메뉴 한국어 이름을 넣은 시험용 CIA + 에뮬레이터용 CXI
.venv\Scripts\python.exe workspace\build\mario-photo\verify_cia.py   # CIA를 다시 읽어 원본과 대조
.venv\Scripts\python.exe scripts\deploy_sd.py D:\ mario-photo        # SD의 luma/titles/0004000000130500/romfs에 올린다(백업은 workspace/private/sd-backup)
.venv\Scripts\python.exe scripts\deploy_sd.py D:\ mario-photo --remove   # 되돌리기(이 모듈이 올린 파일만 지운다)
```

| 산출물 | 경로 | 크기 | SHA-256 |
|---|---|---|---|
| 글꼴 | `luma/titles/0004000000130500/romfs/LocalizedData/UsEnglish/LayoutData/Font.szs` | 28,268 | `1f13ae60386cef9ef9b84d8e9b92be342a0c6f29790f2aba5677a1a133ac5a2d` |
| 화면 문구 | `…/UsEnglish/MessageData/LayoutMessage.szs` | 1,448 | `10740ca4e31a5c5e592f71bfaf9bfcfcdbe25d7d9db2a3b760a5c6c4e81a59d2` |
| 시스템 문구 | `…/UsEnglish/MessageData/SystemMessage.szs` | 462 | `a42060c57bed11393f0085d131025e7fc6a97969c51d9c8e5730541c44cae5e5` |
| 시험용 CIA | `workspace/build/mario-photo/cia/mario-photo-usa-kor-v0.cia` | 7,915,840 | `d6737168248c229c6720740465dd04d80aa82d794444305b83922ba19817e498` |
| 에뮬레이터용 CXI | `workspace/build/mario-photo/mario-photo-usa.cxi` | — | `72c3f5650c268411447ac43b230e3baee84ec6669d42a4c496cd22e41149359f` |

모듈 빌드 결과는 두 번 만들어도 같은 바이트다(2026-11-29 확인). 원본(미국판 UsEnglish) 해시: Font `1b8eacaa…`, LayoutMessage `4a04ac67…`, SystemMessage `52272e04…`.
가짜 SD 폴더에 `deploy_sd.py`로 올리고 `--remove`로 지워 적용·되돌리기가 이 모듈의 파일 3개(+목록 파일)만 건드리는 것을 확인했다. 소유자 SD(D:)에는 아직 올리지 않았다.

## 6. 남은 것

1. 실기 확인(TESTING T26). 구형 3DS·2DS와 New 3DS 모두 **미검증**(카메라 입력은 구형·New 공통 기능이고, New 전용 기능은 쓰지 않는다).
2. AR 카드 인식 뒤 화면(잡기·놓기·촬영 버튼, 안쪽·바깥쪽 카메라 안내, ｢조금 떨어져 주세요!｣, 휴식 권고 창)은 에뮬레이터에 카드 입력 자료가 없어 화면으로 못 봤다(칸 계산으로만 확인).
3. ~~제목 로고와 HOME 메뉴 배너는 영어 그대로다.~~ → 8절(2026-11-30): 시작 화면 제목은 LayeredFS 그림 교체, 배너는 한국 칸만 더한 시험용 CIA. 실기 미검증.
4. ~~한국어 전자 설명서(콘텐츠 1)는 아직 없다.~~ → 7절(2026-11-30). 실기 미검증.

## 7. 한국어 전자 설명서 (2026-11-30, 실기 미검증)

### 원본과 만든 것

- 미국판 v0 콘텐츠 1의 `Manual.bcma`(407,711바이트): 언어 USA_en·USA_fr·USA_es, 공통 그림 묶음 `Common_texture.arc`(33장), 6쪽(분류 3개), 큰 글자·작은 글자.
  언어 그림 5장(화면 사진 4장 `pict_step_1~4`, 거리 그림 `illust_AR_4`).
- 영어 쪽(USA_en)의 글을 그 자리에서 한국어로 바꾼다(`k3ee/mario_photo_manual.py`, 글 `modules/mario-photo/manual/pages.json`, 그림 `pictures.json`). 쪽·조각 수·그림 자리는 원본과 같다.
- **언어 자리**: 일러스트 교환 일기·Flipnote v17과 같이 묶음 이름을 `KOR_ko_*`로 바꾸고 BcmaInfo는 정발 한국판 본체 설정 설명서(v7168)의 것을 바이트 그대로 쓴다(MANUAL.md 2절).
  그 BcmaInfo는 KOR_ko의 그림 묶음을 `KOR_ko_texture.arc` 하나만 적는다. 처음에 공통 그림 묶음을 따로 두었더니 격리 Azahar에서 공통 그림(맨 위 사진, AR 마크)이 회색·빈칸으로 나왔다.
  그래서 공통 그림 33장을 `KOR_ko_texture.arc`에 합쳤다(이름이 겹치지 않고 바이트는 원본 그대로, Flipnote v17과 같은 처리). 결과 묶음은 BcmaInfo + KOR_ko 넷.
- 용어: 앱 한국어 문구(잡기·놓기·촬영·타이머 촬영·닌텐도 3DS 카메라·안쪽 카메라·그만두기·저장, ｢AR 카드가 화면 안에 들어오도록 비춰 주세요.｣)와 정발 한국판 설명서
  (안전을 위한 주의사항, 본체 설정 설명서의 쪽 이름 ｢외부 카메라 오차 수정｣). 버튼 그림 글자(R·Ⓐ·L·Ⓐ·Ⓑ·Ⓧ·Ⓨ·십자 버튼·슬라이드 패드)와 글 줄의 아이콘(⚠·HOME 단추·카메라 바꾸기)은 원본과 같은 쪽·같은 수.
- 목차: 중요한 정보 / [사용 방법] 소프트웨어 소개·사진 찍기·여러 가지 놀이 / [중요한 정보] AR 카드에 대하여 / [곤란할 때는] 문의처.
  2쪽 제목은 처음에 ｢『마리오와 함께 사진』이란?｣이었는데 목차 단추에서 ｢…이…｣로 잘려(격리 Azahar) ｢소프트웨어 소개｣로 바꿨다(목차 폭 시험 280 이하).
- 1쪽: 원본이 검은 글자로 강조한 글 상자(작은 글자는 두 줄에 걸친 ｢Health and Safety / Information｣, 둘 다 ｢Open｣)에 ｢안전을 위한 주의사항｣·｢열기｣만 들어가게 줄을 정했다
  (처음에는 강조 상자에 다른 말이 들어가 굵게 보였다 — 시험으로 막는다). 미국판의 법적 고지(무허가 기기, DMCA·EU 지침, 지식재산권 방침)는 내용 그대로 옮기고 주소는 한 줄에 둔다.
- 5쪽 문의처는 미국판 내용 그대로(｢닌텐도 고객 서비스(미국)｣, 미국/캐나다·중남미 전화). 한국 문의처를 지어내지 않는다.
- 줄: 화면 사진 왼쪽의 짧은 줄은 줄마다 정했다. 빌드가 글과 화면 사진(가로세로 40 이상)·사진의 흰 틀(`wnd1`, 사진보다 몇 화소 크다)이 2화소 넘게 겹치면 멈춘다.
  처음 기준(사진 칸만)으로는 ｢? AR 카드와｣가 틀에 걸친 것을 못 잡았다(격리 Azahar에서 봄). 한글 폭 추정은 화면과 맞았고(｢평소와 다른 애니메이션을｣ 248/251), 라틴·기호가 섞인 줄은 화면에서 7화소쯤 더 넓었다.

### 그림 (5장)

| 그림 | 처리 |
|---|---|
| `pict_step_1`(제목 화면), `pict_step_2`(AR 카드 비추기 안내), `pict_step_4`(저장 확인 창) | 한국어 LayeredFS를 올린 앱을 격리 Azahar에서 찍은 아래 화면(320×240, `도구 → 캡쳐 스크린숏`)을 156×117로 줄이고, **글자 부분만** 원본 위에 옮겼다(사진은 원본 그대로). 앱 화면: `workspace/build/mario-photo-manual/app-shots/`, 원본 크기 `emu-shots/` |
| `pict_step_3`(카드 인식 뒤의 버튼 화면) | 에뮬레이터에 AR 카드 입력이 없어 이 화면은 띄울 수 없다. ｢잡기｣·｢촬영｣·｢타이머 촬영｣을 앱의 한국어 MarioFont32를 만든 방법(본체 공유 글꼴 + 굵게 + 테두리)으로 그리고, 줄무늬 바탕은 8화소 주기의 깨끗한 띠를 이어 붙여 되살렸다. HOME 안내 띠는 1의 앱 화면에서 옮겼다 |
| `illust_AR_4`(거리·각도) | 미국판 ｢14"(35 cm)｣ 자리에 일본판 설명서(`00040000000B4600` v0)의 ｢35cm｣를 옮겼다(한국도 미터법). ｢30°｣는 미국판 그대로 |

### 설명서 업데이트와 순정 NS 조회 적격성

| 확인 | 결과 |
|---|---|
| 업데이트 ID | HOME 메뉴 식(0x2262A4)·NS 식(0x111368) 모두 `0004000E00130500`(`configs/titles.json`에 추가). 닌텐도가 낸 적 없는 업데이트다 |
| NS 0x111454(unicorn, `k3ee.manual_route.ns_lock_uses_update`) | 고유 ID 0x1305(보통 게임)라 업데이트를 SD에서 찾는다. **업데이트 실행 파일의 확장 헤더 remaster 버전(SCI +0x0E)이 본편보다 높을 때만** 업데이트의 설명서를 쓴다(`pm:app` GetTitleExheaderFlags, TMD 버전은 비교하지 않음 — FLIPNOTE.md 7절). **(2026-11-30 정정)** 처음 만든 v1024는 TMD만 높고 remaster가 본편과 같은 0이라 쓰이지 않는다(처음 보고의 ｢v1024 > v0 → 씀｣은 TMD 버전을 넣은 잘못된 재현이었다). 그래서 **v1025(1.0.1, remaster 1)**로 다시 만들었다 |
| 컨테이너(`workspace/build/mario-photo-manual/compare_cia.txt`, 실기 확인된 광장 v14465와 대조) | (v1024 기준, v1025도 버전·remaster 말고 같다) TMD·티켓 `0004000E00130500` v1024, 인증서 사슬 같음. 콘텐츠 0 CXI(파티션·프로그램 = 업데이트 ID, 플래그 `0000000001030004`, 확장 헤더 0x400, NCCH v2), 콘텐츠 1 CFA(프로그램 = 업데이트 ID, 플래그 `0000000001090004`, NCCH v0), 종류 0·암호화 표시 없음, 해시는 TMD와 같다 — 광장과 같은 꼴 |
| 광장과 다른 한 곳 | 설명서 CFA의 **파티션 ID**가 본편 설명서의 것 그대로 `0005000000130500`(광장·일러스트 교환 일기는 공통값 `000400000FF3FF00`). 규칙은 광장과 같다(본편 설명서 CFA에서 프로그램 ID만 바꾼다). 설명서 보기는 타이틀 ID로 콘텐츠를 열므로 영향이 없을 것으로 보지만 **실기 미검증** |
| 실행 파일(콘텐츠 0) | 시험용 본편 CIA(`mario-photo-usa-kor-v0.cia`)의 실행 파일과 ExeFS·RomFS가 같고 확장 헤더는 점프 ID(0x1C8)만 업데이트 ID. ARM11 프로그램 ID(0x200)는 본편 ID라 `luma/titles/0004000000130500/romfs`의 한국어 LayeredFS가 그대로 걸린다. 빌드가 시험용 본편 CIA와 콘텐츠 0을 바이트 대조한다 |

공유 도구 `k3ee.home_manual.build_manual_update_cia`는 설명서 CFA 파티션을 ｢공통값이어야 한다｣에서 ｢입력 본편 설명서의 값 그대로(공통값 또는 `0005` + 본편 하위)｣로 넓혔다. 이전 설명서들은 입력이 공통값이라 결과가 같다.

### 산출물과 재현·적용·되돌리기

```
.venv\Scripts\python.exe scripts\build_mario_photo_manual.py          설명서만 → workspace\build\mario-photo-manual\Manual.bcma
.venv\Scripts\python.exe scripts\build_mario_photo_manual.py --cia    + 설명서 업데이트 CIA(이미 있으면 멈춤, 덮어쓰려면 --force)
```

| 산출물 | 경로 | 크기 | SHA-256 |
|---|---|---|---|
| 설명서 | `workspace/build/mario-photo-manual/Manual.bcma` | 185,476 | `809a38f5…`(전체 값은 TESTING.md T29) |
| **설명서 업데이트 CIA v1025(실기용)** | `workspace/build/mario-photo-manual/cia/mario-photo-manual-kor-v1025.cia` | 7,694,656 | `bcba21cfebd44b531cc4bdbd94d34057a5e956fccdac61e18c6078a452ef71ec` |
| 설명서 업데이트 CIA v1024(remaster 0, 쓰이지 않음, 보존) | `workspace/build/mario-photo-manual/cia/mario-photo-manual-kor.cia` | 7,694,656 | `f1141983…` |
| 에뮬레이터 확인 전용 CIA | `workspace/build/mario-photo-manual/emu/mario-photo-emu-kormanual.cia` | 7,694,656 | 실기용 아님(아래) |

- 기존 산출물은 그대로다(빌드 전후 해시 같음): 시험용 본편 CIA `d6737168…`, 에뮬레이터용 CXI `72c3f565…`, LayeredFS 3개(`out/luma/…`).
- 적용(실기, 미검증): 미국판 본편(소유자 원본 CIA 또는 시험용 CIA)을 설치한 본체에 FBI → Install CIA로 설명서 업데이트를 설치한다. 서명이 맞지 않아 Luma 서명 패치가 필요하다.
  업데이트의 실행 파일은 본편과 같은 코드라 앱 동작·LayeredFS는 바뀌지 않는다.
- 되돌리기: FBI → Titles → `0004000E00130500` → Delete Title(또는 본체 설정 → 데이터 관리). 본편·LayeredFS·사진은 그대로, 설명서만 영어로 돌아간다.
- 닌텐도 실행 파일이 들어 있어 배포물이 아니다(시험용). 배포 형태는 배포 준비 단계에서 정한다.

### 확인한 것과 못 본 것

- PC: `tests/test_mario_photo_manual.py` 9개 — KOR_ko·정발 BcmaInfo·공통 그림 합침(바이트 원본), 목차 6쪽·제목 폭, 두 크기 모든 쪽의 남은 영어·글 상자 폭·사진/틀 겹침,
  버튼 글자 수, 강조 상자, 그림 5장 형식, 업데이트 ID 식, NS 적격성(remaster 비교 포함), 업데이트 CIA 짜임. 버전 조건 공통 회귀는 `tests/test_update_version.py`.
- **격리 Azahar(소유자 NAND 사본, 한국 HOME, New 3DS)에서 본 것은 ｢설명서 화면｣뿐이다**: Azahar는 업데이트의 설명서를 읽지 않고 본편 설명서만 연다.
  그래서 시험용 본편 CIA의 설명서 콘텐츠를 이 설명서 CFA(프로그램 ID만 본편 ID)로 바꾼 에뮬레이터 전용 CIA(`emu_cia.py`)를 격리 SD에 설치해
  HOME → 선물 상자 ｢마리오와 함께 사진｣(시험용 CIA의 한국어 이름) → ｢설명서｣로 열었다. 목차 6쪽·분류 3개, 1~6쪽을 작은 글자·큰 글자로 끝까지 스크롤,
  공통 그림·화면 사진 5장·버튼 글자·아이콘·강조 글자를 봤다. 화면에서 잡은 것(공통 그림 빠짐, 목차 잘림, 강조 상자, 사진 틀 겹침, 낱말·괄호 줄 끝 남음 다섯 곳)을 고친 뒤 고친 곳을 다시 봤다.
  화면 사진: `workspace/build/mario-photo-manual/screens/`(99장).
- **실기에 실제로 적용되는 것은 SD 업데이트 `0004000E00130500`의 설명서다.** 이것이 쓰인다는 근거는 NS 정적 분석(위 표)과 광장(T17 실기 확인)과의 컨테이너 대조뿐이고 **실기 미검증**이다.
- 격리 환경 복원: 시험 전 `workspace/private/home-azahar/user`(로그·셰이더 제외 744파일)를 `workspace/private/emu-snapshots/mario-photo-manual/`에 떠 두고
  시험 뒤 되돌려 해시 목록이 같음을 확인했다(`workspace/build/mario-photo-manual/emu_env.py verify`, `qt-config.ini` `47328b34…`). 저장한 사진은 없다(촬영 뒤 ｢그만두기｣).
- 앱의 AR 카드 인식은 여전히 **미검증**이다(소유자 AR 카드 사진이 작업 공간에 없다, 6절 2). 설명서의 카드 관련 쪽은 글·그림만 확인했다.
- 구형 3DS·2DS와 New 3DS 실기 모두 미검증. 에뮬레이터는 New 프로필로만 봤다.

### v1025 (2026-11-30)

- `scripts\build_mario_photo_manual.py --bump`(v1024 → v1025)와 `--cia`(새로 만듦, 이제 remaster 1)가 **바이트까지 같은** CIA를 낸다.
- `scripts\check_update_bump.py mario-photo`: TMD·티켓 v1025, 인증서·콘텐츠 ID 그대로, 설명서 CFA 바이트 그대로(Manual.bcma `809a38f5…`),
  실행 파일은 remaster(0x20E)와 NCCH 확장 헤더 해시만 다르다. NS 재현: v1024 거부(0 vs 0), v1025 선택(1 vs 0).
- 화면 근거: 설명서 바이트가 v1024와 같아 위 격리 Azahar 설명서 확인이 그대로 해당한다. 실기는 미검증.

## 8. 시작 화면 제목과 HOME 메뉴 배너 (2026-11-30, 실기 미검증)

### 재현(격리 Azahar, 한국 HOME, 이전 상태)

- HOME 이름: 시험용 CIA의 SMDH 한국어 칸 ｢마리오와 함께 사진｣이 HOME 아래 화면에 그대로 나온다(소유자 원본 CIA는 빈칸, 2절).
- HOME 배너(위 화면): 영어 로고 ｢PHOTOS WITH MARIO｣. 시작 화면 위쪽도 같은 영어 로고 그림(`LayoutData/TitleLogo.szs`의 `Im_Title`)이었다.

### 시작 화면 — 자원 교체만으로

- `LayoutData/TitleLogo.szs`(Yaz0 NARC)에서 `timg/Im_Title.bclim`(512×144 RGBA8) 한 장만 바꾼다. 레이아웃·애니메이션·다른 그림은 바이트 그대로라
  코드 패치 없이 LayeredFS 파일 하나(모듈의 4번째 파일)로 된다. 이 묶음은 언어 폴더 밖의 공용 레이아웃이지만, 한국어 LayeredFS를 올린 본체에서만 쓰인다.
- 그림(`k3ee/mario_photo_title.py`, 2026-11-30 두 번 다시 만듦 — 소유자 지시):
  - **배치**: 첫 줄 ｢[마리오]와 함께｣, 둘째 줄 ｢[사진기] 사진｣. 조사 ｢와｣를 ｢마리오｣에서 떼어 다음 줄로 내리지 않는다. 줄은 곧게 쓰고 글자를 돌리거나 둥글리지 않는다.
  - **｢마리오｣**: Wii 마리오 파티 8 한국판 로고(소유자가 준 그림, 글자 높이 약 38화소)의 한글 글자 채움 윤곽이다. 글자 색과 흰 속테의 차이로
    16배 부화소 윤곽을 딴 뒤(빨강 `R−max(G,B)`, 초록 `G−max(R,B)`, 주황 `min(R,G)−B`를 채움 가운데값의 절반에서 자름) 긴 변을 이어 꼭짓점을 정했다
    (`MARIO_GLYPHS`: 마 3개·리 2개·오 2개 윤곽, 그 로고의 화소 단위). 글자마다 조금씩 비뚠 것은 그 로고의 모양 그대로다.
    그 로고처럼 **흰 속테**(2.6화소)를 두르고 바깥은 원본 처리(검은 테두리 3화소 + 오른쪽 아래 그림자)다. 파란 입체 틀·줄무늬는 옮기지 않았고
    색은 원본 ｢MARIO｣의 빨강·초록·노랑(마리오 파티 로고의 빨강·초록·주황과 같은 차례), 글자 사이는 틀이 빠진 만큼 좁혔다.
  - **흰 글자**: **Black Han Sans**(SIL OFL 1.1, Google Fonts `ofl/blackhansans/BlackHanSans-Regular.ttf`, sha256 `31960809…`, `workspace/fonts/`에 둠 — Git 밖.
    `K3EE_TITLE_FONT`로 바꿀 수 있음). Jua·Do Hyeon·Noto Sans KR 900과 나란히 놓고 골랐다(획이 굵고 끝이 모나 각진 ｢마리오｣와 맞는다).
    ｢와 함께｣는 41화소로 ｢마리오｣ 아래 끝에 맞추고, ｢사진｣은 54화소로 첫 줄 가운데 아래에 둔다.
  - **사진기**: 원본은 양옆이 ｢S｣·｢W｣의 테두리에 먹혀 있어, 원본 치수(몸통 위 53·아래 54×37.5, 혹 위 14·아래 28×8, 렌즈 반지름 12, 회색 187·189·191)로
    한 덩어리로 다시 그려 ｢사진｣ 앞에 둔다.
  - **모자**: 원본 모자는 ｢P｣ 테두리의 왼쪽 위 모서리(112, 29)에 얹혀 있고 그 아래는 글자에 잘려 있다. ｢마｣는 윗변이 넓고 평평해 같은 자리에 두면
    모자 오른쪽 아래 끝(보이던 화소의 약 14%)을 더 가렸다. 그래서 모자를 글자 위로 8화소(배너 11화소) 올려 두고, 그만큼 비는 띠(모자 안쪽 그늘과 뒤쪽 아랫단)는
    끊긴 자리 바로 위의 색을 내려 채운다(`whole_hat`). 원본에서 보이던 모자 화소의 97% 넘게 그대로 보인다(나머지는 테두리 모서리에 닿는 챙 끝, 시험).
    **이어 그린 띠는 원본에 없는 화소다**(색을 아래로 늘인 것).
  - ™는 뺐다. 그림 범위 x 76–441, y 3–142(512×144 안, 가운데 x 258 — 원본은 95–416).
  - 비교 그림: `workspace/build/mario-photo-title/compare_logo_20261130b.png`(원본 / 처음 판 / 새 판, 아래는 배너), 확대 `title_kor_x5_20261130.png`.
  - **에뮬레이터 확인**(2026-11-30, real-azahar — docs/EMULATOR.md, 실기 미검증): 새 `TitleLogo.szs`를 모드 폴더에 넣고 배너 CIA를 다시 설치한 뒤
    한국 HOME 메뉴로 부팅했다. HOME 위 화면 배너에 새 로고가 모자와 함께 나오고(`workspace/build/real-azahar/shots/mario-photo-banner-kor-20261130.jpg`),
    아이콘 아래 이름은 ｢마리오와 함께 사진｣이다. Ⓐ로 시작하면 시작 화면 위쪽에 새 제목이 잘리지 않고 나온다(`…/mario-photo-title-kor-20261130.jpg`,
    왼쪽 끝 모자와 오른쪽 끝 ｢께｣ 모두 화면 안). 에뮬레이터에서는 카메라 영상이 없어 제목 뒤가 검정이라 검은 테두리·그림자는 보이지 않는다
    (실기에서는 카메라 영상 위에 놓인다 — 미검증). 시작 화면 이후(촬영)는 다시 보지 않았다.
  - 버린 시안(같은 날): 첫 줄 ｢마리오｣ / 둘째 줄 ｢와 함께 [사진기] 사진｣에 글자마다 기울기·둥글림을 준 것 — 조사가 줄 머리에 오고, 비뚤비뚤하고,
    손으로 어림한 다각형이라 마리오 파티 글자로 보이지 않고, 모자가 가려진다는 지적으로 버렸다.

### HOME 배너 — 한국 칸만 더한다

- CBMD 지역 칸: 0x0C–0x3C 유럽·일본·미국 13칸, 0x40 중국·**0x44 한국**·0x48 대만(일러스트 교환 일기 12절에서 정발 한국판 배너로 확인).
  이 배너는 공통(영어 로고)과 일본 칸(0x2C, 일본어 로고)만 있어 한국 본체는 공통 모델을 쓴다 → 한국어 표시가 필요하다.
- 로고 = 색 텍스처(ETC1, 바탕 검정) × 알파 마스크(L4). 마스크 안의 검정이 글자 윤곽, 오른쪽 아래로 더 나온 부분이 그림자다.
  일본 칸 모델(로고 텍스처 두 장만 다른 작은 CGFX)을 본떠 같은 한국어 그림(배너 크기, 공통 로고의 모자)을 넣은 **한국 칸**을 CWAV 앞에 더했다.
  지역 모델 텍스처 이름은 정발 한국판 어느새 교환 일기 배너처럼 공통과 같은 `COMMON1`·`COMMON2`(일본 칸의 `JPN_JP1`·`JPN_JP2`와 길이가 같아 그 자리에서 바꿈).
  **공통 모델·일본 칸·소리(CWAV)는 바이트 그대로**이고 머리에서 바뀐 것은 한국 칸 위치(0x44)와 CWAV 위치(0x84)뿐이다(시험).
- 배너는 ExeFS라 LayeredFS로 못 바꾼다. `scripts\build_mario_photo_cia.py --korean-banner`가 **따로** 만든다(기존 시험용 CIA는 그대로):

| 산출물 | 경로 | 크기 | SHA-256 |
|---|---|---|---|
| 시작 화면 제목(LayeredFS) | `workspace/build/mario-photo-title/out/luma/titles/0004000000130500/romfs/LayoutData/TitleLogo.szs` | 48,517 | `22345653a256055bb788ac4757e5b3e5cc00462c4fc59a7d89ba475721a2c576` |
| 한국 칸 배너 본편 CIA(시험용) | `workspace/build/mario-photo-title/cia/mario-photo-usa-kor-v0-banner.cia` | 7,932,224 | `f2f245fab3fe670d8d8015190f3bdbb4da51b47e9b46716cea99e2c14f70dc80` |
| 같은 실행 파일 CXI(에뮬레이터용) | `workspace/build/mario-photo-title/mario-photo-usa-banner.cxi` | — | `52c814d8af48d8ce8ef0d0ded0e35eed0ac920e3fc64221fffdd0f9d252c53b1` |

(2026-11-30 로고를 다시 만들어 세 파일이 바뀌었다. 이전 판은 `TitleLogo-20261129-noto.szs` `c6570b93…`, `mario-photo-usa-kor-v0-banner-20261129-noto.cia` `c804a28e…`로 같은 폴더에 남겼다. **아래 에뮬레이터 확인 기록은 맨 처음 판(Noto)의 것이다. 새 판은 위 ｢에뮬레이터 확인｣대로 HOME 배너와 시작 화면만 봤고, 실기는 미검증이다.**)

- 그대로 둔 것(빌드 전후 해시 같음, `workspace/build/mario-photo-title/before-hashes.txt` 10개): 기존 시험용 본편 CIA `d6737168…`·CXI `72c3f565…`,
  LayeredFS 3개(`Font.szs` `1f13ae60…`, `LayoutMessage.szs` `10740ca4…`, `SystemMessage.szs` `a42060c5…`), 설명서 업데이트 v1024·**v1025 `bcba21cf…`**.
- PC 대조(`tests/test_mario_photo_title.py`): 제목 묶음은 `Im_Title`만 다르고 형식·크기 같음(다시 만들어도 같은 바이트), 모듈의 다른 세 파일 해시 고정,
  배너는 한국 칸만 더함, 배너 CIA는 시험용 본편 CIA와 설명서 콘텐츠(1)·RomFS·확장 헤더(remaster 0)·SMDH(한국어 이름)가 같고 ExeFS의 배너만 다르다.
- 설명서 경로: 배너 CIA의 본편 remaster는 0 그대로, v1025는 1이라 순정 NS 판단(7절, 업데이트 > 본편)이 바뀌지 않는다. 설명서 콘텐츠도 바이트가 같다.

### 격리 Azahar 확인(소유자 NAND 사본, 한국 HOME, New 3DS)

- 배너 CIA 설치 → HOME: 위 화면 배너가 **한국 칸의 한국어 로고**, 아래 이름 ｢마리오와 함께 사진 / Nintendo｣.
- ｢시작｣ → 시작 화면 위쪽 ｢마리오와 함께 / 사진｣ + ｢R 버튼으로 시작!｣·HOME 안내 한국어 → R → 카메라 안내 → R 촬영 → ｢닌텐도 3DS 카메라에 저장하시겠습니까?｣
  → Ⓐ 저장(격리 SD `DCIM/100NIN03/HNI_0002.JPG`·`.MPO`, 사본 `workspace/build/mario-photo-title/emu/saved_HNI_0002.JPG`).
- v1025 설명서 업데이트를 더 깔고 HOME을 다시 켜도 배너·이름이 같고, 시작 화면 제목도 같다(로그: 본편 ID로 실행하며 업데이트 NCCH도 연다).
  ｢설명서｣는 Azahar가 업데이트 설명서를 읽지 않아 본편의 영어 설명서가 열린다(7절과 같은 한계 — 실기는 NS가 v1025를 고른다는 정적 근거뿐).
- 화면: `workspace/build/mario-photo-title/emu/01~14.jpg`. 격리 환경은 시험 전 스냅숏(`workspace/private/emu-snapshots/mario-photo-title/`)으로 되돌려
  744파일 해시가 같다(`qt-config.ini` `47328b34…`, 시험 중 넣은 mods의 `TitleLogo.szs`도 지워짐).
- 못 본 것: 실기 HOME이 업데이트를 깐 뒤 어느 ExeFS(본편/업데이트)의 배너를 쓰는지(v1025의 실행 파일에는 한국 칸이 없다 — 실기에서 영어 배너가 보이면
  배너 칸을 넣은 업데이트를 따로 만들어야 한다), AR 카드 인식, 구형·New 실기 전부.
- 마지막 변경 뒤 전체 pytest 395 passed, 8 warnings(518.04s, 2026-11-30).
- 크래시 원인 점검표: 코드 패치 없음(IPS·BPS·페이로드 해당 없음), Luma 폴더 이름은 본편 ID 그대로, 바꾼 그림은 원래 bclim과 같은 형식·크기(텍스처 자리 그대로),
  NARC 파일 목록·순서 그대로, 배너는 공통·다른 칸을 건드리지 않음, SD 타이틀이라 NoCrypto 해당 없음.

## 9. 일본판(`mario-photo-jpn`)의 글꼴 (2026-12-18, 실기 미검증)

일본판 v0(`00040000000B4600`)은 모듈 `modules/mario-photo-jpn/` → `k3ee/mario_photo.py:romfs_files_jpn`으로 만든다(대상·교체 내용은 TESTING T44).
`LocalizedData/JpJapanese`와 `UsEnglish` 두 폴더에 같은 한국어 문구·글꼴을 넣고 제목 묶음은 미국판 것과 같다.

- **글 칸의 글꼴이 미국판과 다른 곳이 셋 있다.** `WindowConfirm/TxtMessage`(저장 확인), `GuideCamera/TxtInCamera`, `GuideCamera/TxtOutCamera`를
  미국판은 MessageFont14(16×18)로, 일본판은 MessageFont18(20×23)로 그린다. 4절의 `FONT_OF`는 미국판 레이아웃 기준이라, 그 표로 만든 글꼴을
  일본판에 그대로 쓰면 이 세 문구의 글자가 빠진다(RC6까지의 일본판: 저장 확인 창이 ｢DS 카 에 / 저장 습니｣. TESTING T107).
- `romfs_files_jpn`은 일본판 레이아웃에서 글 칸 → 글꼴을 읽어(`fonts_by_layout`) 미국판의 글꼴별 문구에 더한 뒤 글꼴을 만든다. 바탕은 미국판 원본 글꼴이다.
  MessageFont18에 15자(｢3?겠까깥닌도라메바시안쪽텐하｣)가 더해져 109자, 시트 13장이 된다. 다른 두 글꼴과 기존 글리프는 미국판 빌드와 같다.
- 산출물: 두 폴더의 `LayoutData/Font.szs` 29,991바이트, SHA-256 `18178e7110b29d0006377b4f8788d130465e3d09a786a19d47f0f2d5b716c7fd`.
  `LayoutMessage.szs` `ffe02fac…`, `SystemMessage.szs` `a42060c5…`, `LayoutData/TitleLogo.szs` `22345653…`은 전과 같다. 미국판 산출물(5절 표)은 바뀌지 않는다.
- 일본판 레이아웃 기준 칸 계산: 저장 확인 186/278, 안쪽 카메라 101/128, 바깥쪽 카메라 120/128.
- 격리 Azahar(`workspace/private/mp-azahar`, 일본판 복호화 CXI)에서 저장 확인 창과 타이머 촬영 창을 화면으로 확인했다.
  안쪽·바깥쪽 카메라 안내는 AR 카드 인식 뒤에만 나와 화면으로 못 봤다(계산과 게임 메모리의 문자열로만 확인).
- 저작권 줄은 미국판 문구 ｢© 2013-2014 Nintendo｣를 그대로 쓴다(일본판 원본은 ｢© 2013 Nintendo｣). 바꾸지 않았다.
- 새 판을 지원할 때는 그 판의 레이아웃으로 글꼴별 문구를 다시 뽑는다. 같은 글 칸이 판마다 다른 글꼴을 쓸 수 있다.
