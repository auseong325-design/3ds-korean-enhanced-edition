# 실기 근접 에뮬레이터 환경 (2026-11-30~)

실기에 손댈 수 없는 동안 쓰는 격리 Azahar 환경이다(소유자 지시, 2026-11-30: 정책을 확인할 수 없어도 Pretendo 접속까지 진행).
**에뮬레이터 통과는 실기 통과가 아니다.** 여기서 본 것도 문서에는 계속 ｢실기 미검증｣으로 적는다.

## 1. 구성

| 항목 | 값 |
|---|---|
| 위치 | `workspace/private/real-azahar/`(Azahar 2126.2 사본 + `user/`). 기존 `home-azahar`를 복사해 만들었고 그쪽은 건드리지 않는다 |
| NAND | 소유자 한국 본체(New 3DS) NAND 사본, 본체 고유 자료(OTP·SecureInfo·LocalFriendCodeSeed·movable.sed) 포함 |
| 실제 모듈(LLE) | `enable_required_online_lle_modules=true` → act·friends·boss·cecd·nim이 NAND의 실제 모듈로 돈다. http·ssl·socket·ac·fs·am·ns 등은 Azahar 구현(HLE) |
| Luma `sysmodules` 대신 | `user/load/mods/<타이틀 ID>/code.ips` — Azahar가 실제 모듈을 올릴 때 이 IPS를 적용한다(로그 `ApplyCodePatch`로 확인) |
| Nimbus | 소유자가 받아 둔 소스(`external/nimbus`)의 act·friends·http·socket 패치를 고치지 않고 빌드(`workspace/build/real-azahar/build_nimbus.py`). 지금은 act·friends만 넣었다. ssl 패치는 하위 저장소라 소스가 없다 |
| 계정 상태 | 소유자 NAND 백업(`261128 emunand`)에서 act(`00010038`)·friends(`00010032`) 시스템 세이브를 풀어 넣었다(`nand_sysdata.py`, 읽기만). 실기와 같이 친구 계정 2(Pretendo)가 선택돼 있고 PNID가 연결된 계정이 있다 |

| Azahar 전용 수정 | `patch_azahar.py`가 `azahar.exe` 안 NS 애플릿 표(`applet_manager.cpp`의 `applet_titleids`)의 한국 열 두 칸을 한국 실기 NS 표대로 고친다: 미버스 `…9502`→`…BC02`, 미버스 게시 `…BA02`→`…8302`. 소스의 같은 두 칸을 바꿔 빌드한 것과 같다(Windows에 빌드 도구가 없어 실행 파일을 직접 고쳤다). 원본은 `azahar.orig.exe`, `--restore`로 되돌린다. 소스는 `external/azahar`(2126.2) |
| SD의 Nimbus 파일 | `sdmc/3ds/juxt-prod.pem` — 실기에서 Nimbus가 SD에 두는 Juxtaposition 인증서. 소유자가 받아 둔 Nimbus 소스(`external/nimbus/patches/miiverse/`)의 것을 격리 환경 SD에만 넣었다 |

도구는 `workspace/build/real-azahar/`: `set_profile.py`(설정 바꾸기), `build_nimbus.py`, `nand_sysdata.py`, `install_nus.py`, `patch_azahar.py`.
본체 고유 자료·세이브·로그는 모두 `workspace/private/` 안에만 둔다(로그에 일련번호·인증서·IP가 찍힌다).

## 2. 확인한 것 (2026-11-30)

- 한국 HOME 메뉴가 실제 act·friends·boss·cecd·nim 모듈과 함께 부팅된다.
- **친구 서버**: HOME의 친구 목록을 열면 실제 friends 모듈이 `https://nasc.pretendo.cc/ac/`로 LOGIN을 보내고(servertype L1, lang 07, region 05) **HTTP 200**을 받은 뒤
  친구 서버용 소켓을 연다. 친구 카드에 실기의 Pretendo 계정(Mii·친구 코드)이 나온다. 공개 서버 첫 접속이었다.
- **PNID(계정 서버)**: 본체 설정(우리 `mset` 패치)에 ｢닌텐도 네트워크 ID 설정｣ 버튼이 뜨고, 누르면 미국판 설정 앱이 우리 한국어 자료로 열려
  연결된 PNID와 Mii를 보여 준다. 이때 실제 act 모듈(Nimbus 패치 + 우리 act 패치 병합)이 `account.pretendo.cc`에서
  `oauth20/access_token/generate` 200, `people/@me/profile` 200, `people/@me/emails` 200, `content/time_zones/KR/ko` 200을 받았다
  (`devices/@current/attributes`만 404). 로그 사본은 `workspace/private/real-azahar-sysdata/log-pnid-20261130.txt`.
  프로필 설정은 비밀번호 입력을 요구해 거기서 멈췄다(비밀번호는 소유자가 직접 넣는다).
- **미버스(Juxtaposition)**: HOME의 미버스 버튼(우리 패치) → 시작 → 일본판 미버스 애플릿이 우리 한국어 자료로 열려 소유자 PNID의 닉네임을 보여 준 뒤
  Juxtaposition 커뮤니티 화면(한국어: ｢커뮤니티｣·｢인기 커뮤니티｣·｢모든 커뮤니티｣)까지 들어간다. 닫기 버튼으로 HOME에 정상 복귀.
  통신: `account.pretendo.cc`의 토큰·프로필·서비스 토큰 200, `discovery.olv.pretendo.cc/v1/endpoint` 200, 그 뒤 애플릿 안 브라우저가 포털을 연다.
  화면만 열어 봤고 게시·공감 등 서버에 쓰는 동작은 하지 않았다. 로그 사본 `workspace/private/real-azahar-sysdata/log-miiverse-20261130.txt`.
  여기까지 오며 걸린 것 셋(실기 준비에도 그대로 해당):
  1. Azahar의 NS 표가 한국 미버스를 `…9502`로 잘못 가리켜 ｢Could not load title｣ → `patch_azahar.py`로 고침(에뮬레이터만의 문제. 실기 NS는 `…BC02`).
  2. `romfs/message/KR_Hangeul/cave.msbt`가 없으면 로고 직후 치명 오류(RSL `0xC8804471`) — 모드 폴더에 `code.ips`만 넣고 `romfs/`를 빠뜨렸었다. ANALYSIS.md에 적힌 그대로 재현됐다.
  3. SD에 `3ds/juxt-prod.pem`이 없으면 인증서 경고(012-1511)가 뜨고, 허용해도 ｢통신 에러｣(000-0000)로 끝난다 → Nimbus가 설치돼 있어야 하는 이유.
- 넣어 둔 것: CDN 원본 타이틀(`install_nus.py` — NNID 설정 `…2C000`, 자료 `…18002`·`…18202`·`…18102`, 미버스 `…BC02`, 미버스 게시 `…8302`, 미버스 라이브러리 `…F602`),
  우리 모듈 산출물 전부(`workspace/build/dist/sd`와 `sd-merged`의 `luma/titles/*`를 `load/mods/`에 `code.ips`·`romfs/`째로), act 병합본, Nimbus friends.

### 앱 설치 (2026-11-30, `install_apps.py`)

| 묶음 | 넣은 것 | 방법 | HOME에서 실행 |
|---|---|---|---|
| 광장 | 업데이트 v14465, 추가 콘텐츠 v32 | Azahar `-i`(AM 설치) | 소유자 광장 세이브 사본을 넣은 뒤: 엇갈림 통신 등록 질문 → ｢엇갈림 Mii 광장이… 새롭게 바뀌었어요!｣ 안내까지 한국어로 진행(어느새 통신 등록 질문 앞에서 멈춤). 세이브가 없을 때는 아래 참고 |
| 배지 뽑기 센터 | 미국판 본편(풀어 둔 CXI를 CIA로 쌈. 지금은 배너만 v5152의 것으로 바꾼 에뮬레이터 전용 본편 — SHOP.md ｢HOME 배너의 한국 칸｣) + 한국어 업데이트 v5152 | `-i` | 닉네임 → 확정 로고의 제목 화면 → 서버 단계에서 에러 022-2482(서버가 없어 예상된 결과). ｢업데이트 손상｣ 없음 |
| Flipnote Studio 3D | 미국판 본편(같은 방식) + 한국어 업데이트 v3073 | `-i` | 한국어 첫 화면까지 오류 없음. 처음 넣은 v3072는 시작 때 ｢업데이트 데이터가 손상｣(009-8401) — 아래 참고. HOME 이름 칸은 비어 보였다 |
| 마리오와 함께 사진 | 한국어 본편 v0 + 설명서 업데이트 v1025 | `-i` | HOME 이름 ｢마리오와 함께 사진｣, 한국어 시작 화면까지 오류 없음. 2026-11-30 저녁: 새 로고의 배너 CIA(`f2f245fa…`)로 다시 설치하고 모드 폴더에 `LayoutData/TitleLogo.szs`를 넣음 — HOME 배너와 시작 화면 제목이 새 한국어 로고로 나옴(MARIO_PHOTO.md 8절) |
| 일러스트 교환 일기 | 본편 v4176, 추가 콘텐츠 v48, 설명서 업데이트 v5120 | `-i` | HOME 이름 ｢일러스트 교환 일기｣, 한국어로 시작해 ｢1통 도착했습니다!｣ 화면까지 오류 없음 |
| 닌텐도 존 | `nintendo-zone-kor.cia` v1036 | NCCH 암호가 걸려 있어 풀어서 폴더에 직접 | HOME 이름·로고 ｢닌텐도 존｣, 아래 화면 ｢뒤로·메뉴·저장｣ 한국어. 접속 지점을 찾는 화면에서 대기(접속 지점이 없어 그 뒤는 못 봄) |
| 관리 앱 | `sdmc/3ds/k3ee.3dsx` | 복사 | `azahar.exe <3dsx>`로 실행: 목록·설명 화면 정상, ｢Luma3DS가 아닙니다｣ 안내, 광장 ｢설치됨｣. Luma 기능은 모두 ｢꺼짐｣(이 환경은 `luma/` 대신 `load/mods`를 쓴다). 아래 참고 |

- Azahar의 `-i`는 NCCH 암호가 걸린 CIA를 막으면서 **이미 설치된 같은 타이틀의 content 폴더를 지운다**(닌텐도 존에서 겪음, home-azahar 사본으로 복구). 그래서 스크립트가 암호 유무를 먼저 본다.
- `-i`는 끝나면 결과 창(Success/Failure)을 띄운 채 기다린다 → 스크립트가 창을 찾아 프로세스를 끝낸다. `--help`도 같은 창을 띄운다.
- **광장 세이브가 없으면 멈춘다**: 처음에는 ｢준비하고 있습니다. 전원을 끄지 마십시오｣에서 예외(svcBreak, PANIC)가 났다. 이 NAND 사본에 광장 시스템 세이브(`sysdata/00020278`)가 없어서
  앱이 그것을 열다 실패한 직후다. 소유자 세이브 사본(`workspace/private/plaza-save-20261127`: `meet.dat`, 확장 데이터, BOSS 파일)을 넣으니 진행됐다.
  광장을 한 번도 켜지 않은 실기에서 같은지는 가리지 못했다(Azahar가 돌려주는 오류 값이 실기와 다를 수 있다) — **미확인**.
  엇갈림 통신 등록 질문이 나온 것은 cecd 세이브가 새것이라서다(실기에는 등록돼 있다).
- **관리 앱의 배지 뽑기 센터 표시 → 해결**: 목록에 ｢설치 안 됨｣으로 나오던 것은 패키지에 배지 업데이트의 알려진 빌드가 없어서였다. v5151을 등록한 새 빌드에서는 ｢설치됨｣이다(MANAGER.md 11절).
  `sdmc/3ds/k3ee.3dsx`는 그 새 빌드(`manager-20261130-badgeknown`)다. 지금 소스의 3dsx는 Azahar에 파일로 넘기면 ｢설치형｣으로 판정돼 보기만 된다(Homebrew Launcher를 거치지 않아서. 에뮬레이터 쪽 차이).
- 새로 넣은 SD 앱은 HOME에 선물 상자로 뜬다(｢열기｣로 푼다). 십자 버튼 오른쪽은 `h` 키.
- **Flipnote 009-8401 → 해결**: 원인은 에뮬레이터가 아니라 업데이트였다. 앱이 업데이트의 주 버전(TMD 버전 >> 10)을 자기 상한 2와 비교하는데 v3072는 3이다.
  상한을 함께 올린 v3073을 설치하니 오류 없이 한국어 첫 화면으로 간다(FLIPNOTE.md 8절). 이 환경에는 v3073이 들어 있다.
- 배지 뽑기 센터 실행 때 `npdl.cdn.nintendowifi.net`(닌텐도 CDN)으로 요청이 2번 나갔다(순정 동작).
- `load/mods`에서 `0004000000153500`(features.json의 `stale_luma`)만 뺐다. Flipnote의 `00040000000C6600`은 배포 구성물(code.ips + 문구)이라 둔다.

### HOME 버튼 (2026-11-30)

Azahar의 HOME 버튼은 키보드 **B**(`qt-config.ini`의 `button_home`, 키 코드 66)다. File → 홈 메뉴 부팅으로 HOME을 띄우고 거기서 시작한 앱에서만 동작한다
(게임 목록에서 바로 실행하거나 3dsx를 파일로 넘기면 돌아갈 HOME 메뉴가 없다). 우리 패치가 걸린 한국 HOME 메뉴에서 본 것:

- 광장 실행 중 HOME → ｢소프트웨어를 중단했습니다｣ 안내, 위 화면 ｢중단 중인 소프트웨어 — 엇갈림 Mii 광장｣, 아래 ｢종료·설명서·계속｣. HOME을 다시 누르면 멈춘 그 화면으로 돌아간다.
- 중단 → ｢종료｣ → ｢이 소프트웨어를 종료하시겠습니까?｣ → OK → HOME으로 돌아와 다른 앱(발자취 수첩)을 시작. 에뮬레이션을 재시작하지 않고 앱을 바꿀 수 있다.
- 발자취 수첩을 중단한 채 HOME의 미버스 버튼 → 시작 → Juxtaposition 커뮤니티 화면까지 열림 → 닫기 → 중단 화면 → HOME → 발자취 수첩으로 복귀.

## 3. 아직 안 된 것·실기와 다른 것

- 미버스에서 글 쓰기·공감·손글씨(라이브러리 애플릿 `…F602`), 게임 안 게시 애플릿(`…8302`)은 열어 보지 않았다.
- NNID 설정·미버스가 낼 때 act 요청의 `X-Nintendo-Title-ID`가 한 번은 e숍 애플릿 ID로 나갔다(Azahar가 직전에 올린 프로세스를 가리키는 듯). 서비스 토큰 요청은 `…BC02`로 맞게 나갔다.
- 친구 서버(NEX) 접속이 끝까지 됐는지는 로그로 보지 못했다(NASC 200과 소켓 열림까지).
- 본체 이름이 `AZAHAR`, MAC이 에뮬레이터 값으로 나간다(실기 값이 아님). BSSID는 0.
- http·ssl·socket이 HLE라 Nimbus의 http·socket 패치(다른 앱의 주소 바꿔치기)는 걸리지 않는다. 인증서 검사도 실기와 다르다.
- boss·nim도 실제 모듈이라 SpotPass·업데이트 확인이 닌텐도 서버로 나갈 수 있다(실기도 같은 요청을 한다). 막고 싶으면 방화벽 규칙이 필요하다.
- NS가 HLE라 우리 NS 패치는 걸 수 없다(같은 효과를 `patch_azahar.py`가 Azahar 쪽 표에서 낸다). 본체 설정·HOME 설명서 업데이트(features.json에서 보류 중)는 넣지 않았다.
- CDN 타이틀은 Azahar가 암호화 CIA 설치를 막아 NCCH 암호를 푼 채로 폴더에 직접 넣었다 — AM 설치 과정 자체는 여기서 시험되지 않는다.
- GPU 정렬 오류로 인한 실기 정지, Luma 부팅 체인·Rosalina·서명 검사, 구형/New의 메모리·속도 차이는 재현되지 않는다.

<a id="t90"></a>

## T90. 배지 뽑기 센터 전용 환경 (2026-12-15)

기존 환경과 분리해 WSL Ubuntu에서 Azahar 2127.1(`b354888d`)을 빌드했다. 한국판 NAND 사본으로 시작했고
기존 계정이나 실기 세이브를 가져오지 않았다. 일반 HLE에서 발생한 `act:a` 미구현과 022-5362를 피하기 위해
ACT·BOSS·CECD·FRD·NIM·HTTP·SSL은 본체 모듈로 실행했다. SOC와 AC는 에뮬레이터가 처리한다.

- 시험 프로필에서만 세 개의 가상 접속 설정을 유지한다. 공식 앱이 지정한 프록시를 AC에서 조회할 수 있게 했다.
  본체 HTTP 모듈이 기본 프록시를 요청하면 같은 설정값을 명시한 프록시 명령으로 넘긴다.
  공개 서버 접속에 앞서 로컬 시험용 계정으로 프록시 인증과 GET·POST 내용을 대조했다.
- 앱이 가상 SD에 설치한 IPS와 한글 패치의 겹침을 검사하고, 본체에서 적용한 바이트와 같도록
  Azahar의 `load/mods`로 옮겼다. 한국판 HOME에서 게임을 여는 순서로 진행했다.
  시험 계정은 앱에서 만들었으며 인증·저장 응답은 실제 서비스가 보낸 값이다.
- 디버그 제어는 로컬 루프백으로 제한했다. 추가 기록에는 프로세스·스레드 번호, IPC 명령과 결과, 시각, HTTP 상태와 길이만 남긴다.
  인증 정보, HTTP 본문·헤더, 실제 접속 주소를 공개하지 않는다. 가상 접속 설정, 계정 화면, 전체 로그는 `workspace/private/`에 보관한다.
- 수정 내용은 개발 PC의 `workspace/build/t90/azahar-2127.1-local.patch`에 보관한다. 이 빌드의 제어 도구와
  에뮬레이터 변경은 본체 도구에 포함되지 않는다. [게임과 HOME에서 확인한 범위](TESTING.md#t90)를 참고한다.

미국판의 두 실기 조합과 일본판의 부팅 대조에는 별도의 가상 본체를 썼다. 네트워크를 루프백으로 한정하고
본체 모듈 구성을 유지했다. 일본판은 본편 v1040과 업데이트 v5200을 각각 준비해 본편에서 시작한다.
업데이트만 부팅하거나 ACT를 HLE로 대체한 시험에서는 한글 환영 대사까지 도달하지 못했다.

**새 가상 본체는 한국판 HOME부터 한 번 부팅한다.** HOME 실행 이력이 없는 가상 본체에서
SD 게임을 먼저 열고 그 상태에서 HOME을 처음 부르면 순정 센터에서도 `CardRemoved`가 발생했다.
[첫 부팅 전후의 대조 결과](TESTING.md#t90-home)를 참고한다.
