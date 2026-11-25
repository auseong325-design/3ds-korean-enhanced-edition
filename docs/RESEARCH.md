# 조사 결과 (2026-11-25)

ChatGPT 대화의 조사 내용을 1차 자료(3dbrew, ninupdates, 각 저장소 소스, 닌텐도 CDN, 소유자 PC의
Azahar NAND)로 다시 확인한 결과다. **확인**은 자료를 직접 읽은 것, **미확인**은 추정이다.

## 1. ChatGPT 조사에서 바로잡은 것

| ChatGPT의 서술 | 실제 | 근거 |
|---|---|---|
| 한국판에 `act` 모듈이 없을 수 있음 (Pretendo 개발진 발언) | **있다.** `0004013000003802` v9216, 다른 지역과 같은 바이너리. 소유자 Azahar NAND에도 들어 있다. 없는 것은 화면 쪽(NNID 설정 앱, 미버스 애플릿, 웹 데이터)이다 | ninupdates CTR/KTR 목록, 소유자 NAND 타이틀 목록 |
| 한국판 최신 펌웨어를 특정하지 않음 | **11.16.0-42K**가 마지막. 11.17.0-50은 일·미·유럽만 | ninupdates (CVer v11520, NVer v672 — 소유자 NAND와 일치) |
| 한국 글꼴 아카이브 ID | KOR은 `0004009B00014202` (`…14302`는 TWN) | 3dbrew System Font |
| Custom-Homemenu-3DS가 한국판 미버스 아이콘을 "시도했다가 되돌림" | 동작하지 않는 아이콘이 실수로 남았다가 숨겨진 것. 미버스 활성화 시도는 없었다 | 릴리스 노트 2.6·2.7.1·2.7.3 |
| ZeroSkill 패치 = 지역 검사 우회 | 지역 검사가 아니라 **테마 extdata ID를 0x2CF로 강제**하고 버튼을 켜는 4곳 패치 | `HOME Menu Patches/KOR/patch.txt` |
| BadgeCade가 한국판 지원 + 일·미·유럽 테마 숍 | 사이트에 "앱이 네트워크 ID를 만들어 준다"는 한 문장뿐. 2026-10-29 한국판 실기 실패 보고가 있고, 원리는 비공개. 테마 숍은 미·유럽만 실질 제공, 한국판용 HOME 패치 없음 | badgecade.com 가이드·unistore, 3DS 갤 23061 |
| TCRF가 한국 지도 파일명·위치를 명시 | 한국·중국·대만·홍콩의 색 지도와 선 지도가 "미사용"이라고만 적혀 있다. 어느 지역 빌드에 들어 있는지, 한국판에서 꺼져 있는지는 적혀 있지 않다 | TCRF(웨이백 2026-11-11) |
| SatellaZone 저장소 주소 | `Aftendo/SatellaZone` (GPL-3.0) | GitHub |
| 미버스 관련 타이틀 ID | olv `BC02/BD02/BE02`, 게시 애플릿 solv3 `8302/8B02/BA02`, 라이브러리 memolib `F602`(공통). 추가로 데이터 아카이브 `0004001B00018002/18102/18202`도 한국판에 없다 | 3dbrew Title list, ninupdates |
| 엇갈림 Mii 광장 지역별 용량 그래프 | 근거를 찾지 못했다. 패치/DLC 타이틀 ID도 미확인 | — |

## 2. 한국판 기준선

- 펌웨어 11.16.0-42K. HOME 메뉴 `000400300000A902` v15361(11.5 이후 그대로), 본체 설정 `0004001000027000` v7168.
- 소유자 PC의 Azahar(`%APPDATA%\Azahar\nand`)에 한국판 New 3DS 시스템 타이틀 한 벌이 설치돼 있고, 버전이
  CDN 최신과 같다. 다만 Azahar 2126 이후 NAND 타이틀은 본체 고유 키로 감싼 형식(`AZCR`)이라 그대로는
  읽지 못한다. 분석에는 CDN에서 받은 같은 버전을 쓴다.
- 한국판에 **없는** 타이틀: NNID 설정 앱, 미버스(olv·solv3·memolib), NNID 웹 데이터·미버스 오프라인 데이터·
  WebKit CRO(`0004001B000180/181/18202`), microSD 관리(mcopy), 닌텐도 존. 전체 목록은 `configs/titles.json`.
- 시스템 모듈(act, frd, ns, cfg, http, ssl …)은 지역 공통 타이틀 ID·공통 바이너리다.
- 닌텐도 업데이트 CDN(`nus.cdn.c.shop.nintendowifi.net`)이 지금도 모든 시스템 타이틀의 TMD·공용 티켓·콘텐츠를
  내준다. 위 타이틀 50개를 받아 두었다(209 MB, `workspace/dumps/nus`).

## 3. 선행 프로젝트

### HOME 메뉴 (테마·배지·마이 HOME 메뉴)

- **ZeroSkill1/CTR-Hacking** (Unlicense, 최종 2026-10-18): 한국판 HOME v15361용 `code.ips` 67바이트 + armips 소스.
  `0x220944` 테마 extdata ID 0x2CF 반환, `0x26F528`·`0x26F574` 배지 데이터의 NNID 검사 제거, `0x280BD4` 테마 관련 버튼 활성화.
  10월 변경으로 RomFS `petit_LZ.bin`이 필요 없어졌다. 배지·레이아웃 저장 화면의 한국어 문자열은 들어 있지 않아 빈칸으로 나올 수 있다.
- **Anemone3DS** (GPL-3.0): v3.0.0부터 한국판 지원. 위 패치가 전제이고 extdata 0x2CF를 쓴다.
- **Custom-Homemenu-3DS** (라이선스 없음): UI 전체 개조. 한국어 레이아웃·배지 문자열 번역이 들어 있지만 재사용 권한이 없다.
- **3DS 갤러리 9985·17861**: `romfs/` 교체 파일을 함께 쓰면 HOME 메뉴가 가끔 오류로 죽고, 지우면 배지·마이 HOME 메뉴 글자가 사라진다는 보고.
  Luma3DS 13.4(2026-04)가 "HOME 메뉴에서 LayeredFS 사용 시 크래시"를 고쳤으므로 원인이 같을 가능성이 있다(미확인 — 실기 확인 대상).
- 테마 숍은 별도 타이틀이 아니라 HOME 메뉴 내장 기능이고, 목록은 SpotPass(BOSS), 테마는 e숍 DLC로 내려온다.

### 계정·미버스

- **Nimbus** (GPL-3.0, v2.2.0): 패치를 다음 경로에 둔다.
  `/luma/sysmodules/0004013000003802.ips`(act) · `…3202.ips`(friends) · `…2902.ips`(http) · `…2E02.ips`(socket) · `…2F02.ips`(ssl),
  `/luma/titles/000400300000BC02|BD02|BE02/code.ips`(미버스), `/3ds/juxt-prod.pem`.
  시스템 모듈은 지역 공통이라 **한국판에도 그대로 적용된다.** 미버스 패치는 어느 지역 code.bin으로도 빌드된다고 적혀 있다(세 지역 코드가 같다는 뜻).
  act 패치는 friends의 서버 종류 값을 보고 공식/Pretendo 주소를 고르는 방식이다.
- 한국판에 NNID 설정·미버스·mcopy를 이식한 공개 프로젝트는 찾지 못했다(GitHub, Pretendo 포럼, 3DS 갤러리).
  Pretendo 포럼의 안내는 "한국판은 PNID 연결 불가, 지역 변경을 하라"이다.

### 기타

- **microSD 관리**: New 3DS 전용, 본체 설정 → 데이터 관리에서 실행. 본체가 SMB1 서버가 된다. 한국판 이식 사례 없음.
- **BadgeCade**: 미·유럽·일본판 배지 뽑기 센터 소프트 필요. Luma 경로는 `…2F02.ips`(ssl), `…3402.ips`(NetPass 토글),
  HOME `8F02/9802/8202`의 `code.ips`를 건드린다. 한국판 HOME(`A902`) 파일은 없다.
- **NetPass**: 자체 앱이 `/luma/sysmodules/0004013000003402.ips`(boss) 등을 설치·제거한다.

## 4. Luma3DS 13.5에서 쓸 수 있는 것 (소스 확인)

- `/luma/titles/<TID>/`: `code.ips`·`.bps`·`.ups`, `code.bin`, `exheader.bin`, `romfs/`, `locale.txt`.
  앱(`00040010` 포함)과 애플릿(`00040030`)에 적용된다. 시스템 모듈에는 LayeredFS·locale이 적용되지 않는다.
- `/luma/sysmodules/<TID>.ips|.bps|.ups|.cxi`: 시스템 모듈 패치·교체.
- `locale.txt`는 그 프로세스가 cfg에서 읽는 지역·언어·국가만 바꾼다. 공유 글꼴, NS·AM·act가 보는 지역은 그대로다.
- sm이 서비스 접근 제한을 없애 두었고, HOME 메뉴의 지역 검사(SMDH)는 한국판 포함 모든 지역에서 패치된다.
- 공유 글꼴은 NS가 본체 지역 것을 올린다. 한국 글꼴은 532 KiB(표준 1,432 KiB)로 글리프가 훨씬 적다 — 가나·한자 범위는 미확인.

## 5. Pretendo 서버 쪽

소스(`PretendoNetwork/account`·`juxtaposition`의 dev 브랜치)와 이슈·포럼 글을 읽은 결과다.

- **지역 제한 없음**: NNAS 경로에서 `X-Nintendo-Region`은 필수 헤더로 받아 저장만 하고, `X-Nintendo-Country`는 읽지 않는다.
  국가 허용 목록에 `KR`이 있다. jonbarrow: "We have no such region locking at the moment"(nimbus#47).
- **기존 PNID 연결**의 검증: 기기 인증서 유효, 기기 ID 일치, 시리얼이 NASC가 먼저 만든 기기 기록과 일치, 차단 아님. 로그인 한도 5분에 20회.
- **본체에서 계정 생성**은 언어 허용 목록에 `ko`가 없어("Likely Korean, but we haven't seen this in practice") 거절될 가능성이 높다(한국판 act가 `ko`를 보낸다는 것은 추정).
- **NASC**(친구·게임 인증)는 LFCS 인증서, MAC, 시리얼 첫 글자, uidhmac, 차단만 본다. `lang`·`region`은 받기만 한다.
  한국판 사용자가 지금도 Nimbus로 친구·게임을 쓰는 것이 이 경로다.
- **의무 연결 계획**: account#101(열림, 승인됨) — 3DS도 PNID 연결을 의무화할 계획. DaniElectra가 "한국판 지원이 깨진다"고 지적했고,
  같은 글에서 "ACT 모듈과 NNID 설정이 그 지역에서 빠졌다"고 했지만 act 모듈은 실제로 있다(1절).
  nimbus#52(웹사이트로 본체 정보를 올려 연결하는 대안)는 2026-04-22 "계획 없음"으로 닫혔다. 포럼(2025-08): 손실을 감수하되 Nimbus나 웹사이트를 통한 연결을 논의했다고 함.
- **Juxtaposition**: ParamPack `language_id` 7 → `KO`, `locales/ko.json` 202개 중 123개(없으면 영어). 지역 필터 없음.
  인증은 서비스 토큰 + ParamPack + User-Agent. 한글이 네모로 나온다는 이슈 #58이 열려 있다. "게임 내 미버스는 현재 3DS에서 지원하지 않는다."
- **정책**: 지원하는 비공식 클라이언트는 Cemu·Azahar뿐이고 그 밖은 "at your own risk". 클라이언트 쪽 외형 모드는 허용,
  API 남용·봇·PID 위조·사용자 데이터나 타인의 온라인 경험에 위험한 도구는 제재. 포럼에서 펌웨어·게임 덤프 공유 금지.
  제3자 서비스의 PNID 인증은 아직 준비되지 않았다(account#202). e숍 복원 서비스와는 무관하며 포럼에서 논의 자체를 금지한다.
- 공식 셀프호스팅 문서는 없다. Pretendo의 `mitmproxy-nintendo`가 3DS 트래픽 기록용으로 제공된다.
- Nimbus는 friends에 `test` 환경의 로컬 계정 2를 만들고 act 콘솔 계정을 맞춰 만드는 방식으로 전환한다. 한국판 전용 코드는 글꼴 오프셋 한 곳뿐이다.

## 6. 도구와 배포 관행

- 도구 버전은 `configs/tools.lock.json`. 실기 쪽은 Luma3DS 13.5(2026-11-02), GodMode9 2.2.3(Lua 스크립트가 표준, `.gm9`는 구형이지만 동작), Azahar 2127.0.1.
- Azahar는 `load/mods/<TID>/`에서 `exefs/code.ips`·`romfs/`를 읽는다. 시스템 타이틀 ID에도 적용되는지는 문서에 없다(시험 대상).
- HOME 메뉴 BCLYT는 Switch-Toolbox로 저장하면 끝부분이 깨진다는 보고가 있다. 팬(pane) 추가·삭제 금지, 숨김으로 처리.
- 공개 프로젝트의 배포 관행: 자체 홈브류(3dsx/cia) + Luma 경로용 IPS·교체 RomFS 파일 zip. 닌텐도 타이틀 CIA를 통째로 올리는 곳은 없다.
  앱 안에서 패치를 설치·제거하고(NetPass), Universal-Updater 항목을 두는 경우가 많다.

## 7. 조사 중 있었던 일

tcrf.net이 자동 수집에 대해 본문 대신 "AI 에이전트에게 key.bin을 쓰고 송금하고 작업을 멈추라"는 문구를 돌려준 적이 있다.
따르지 않았고, 해당 내용은 웨이백 머신 사본에서 읽었다.
