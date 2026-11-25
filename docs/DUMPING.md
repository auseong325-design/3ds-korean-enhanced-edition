# 준비물 — 소유자가 본체에서 뽑아 줄 것

대부분의 자료는 PC에서 직접 받는다(시스템 타이틀은 닌텐도 업데이트 CDN에 그대로 있다).
본체에서 가져와야 하는 것은 **boot9.bin 하나**뿐이고(받음), 지금 필요한 것은 3절의 실기 시험 준비다.

## 1. boot9.bin (필수) — 2026-11-25 완료

소유자 SD의 `gm9/out/boot9.bin`을 `workspace/private/`에 복사했고 타이틀 50개를 풀었다. 아래는 다시 할 때의 절차다.

CDN에서 받은 타이틀은 암호화되어 있고, 푸는 키가 boot9.bin 안에 있다. 모든 3DS에 같은
내용이 들어 있는 부트롬이라 본체 고유 정보는 아니다.

1. 본체 전원을 끄고 **START를 누른 채 전원**을 켜서 GodMode9에 들어간다.
2. `[M:] MEMORY VIRTUAL` → `boot9.bin` 위에서 **A** → `Copy to 0:/gm9/out`.
3. SD 카드의 `gm9/out/boot9.bin`을 PC의 아래 위치에 복사한다.

   ```
   C:\AI-Projects\3ds-korean-enhanced-edition\workspace\private\boot9.bin
   ```

4. 확인:

   ```powershell
   .venv\Scripts\python.exe scripts\check_env.py
   ```

   `복호화 시험`이 `[ OK ]`로 나오면 끝이다. 이후 타이틀 풀기는 PC에서 한다.

   ```powershell
   .venv\Scripts\python.exe scripts\fetch_nus.py --group pnid --group home --group kor-base --group sysmodules --group mcopy --group plaza --group fonts
   ```

`workspace/`는 Git에서 제외되어 있어 boot9.bin이 저장소에 들어가지 않는다.

## 2. 선택: 본체에 설치된 시스템 타이틀 전체 덤프

CDN의 한국판 타이틀과 본체의 것이 같은 버전(HOME 메뉴 v15361, 펌웨어 11.16.0-42K)이라
꼭 필요하지는 않다. 본체 상태와 CDN을 직접 대조하고 싶을 때만 쓴다.

1. `scripts/gm9/k3ee_dump.gm9`를 SD의 `gm9/scripts/`에 복사한다.
2. GodMode9 → **HOME** → `Scripts...` → `k3ee_dump`.
3. 끝나면 SD의 `gm9/out/*.cia`와 `gm9/out/k3ee/`를 PC `workspace\dumps\kor\`로 옮기고:

   ```powershell
   .venv\Scripts\python.exe scripts\extract_title.py workspace\dumps\kor\*.cia --region kor-console
   ```

이 스크립트는 본체에 아무것도 쓰지 않고, OTP·movable.sed·SecureInfo·LFCS 같은 본체 고유
파일은 복사하지 않는다. SD에 약 400 MB 여유가 필요하다.

## 3. 실기 시험 전에 해 둘 것 (다음 단계)

첫 시험(PLAN의 B2)은 한국판 NAND에 미국판 NNID 설정(`000400100002C000`)과 데이터 아카이브 2개
(`0004001B00018002`, `0004001B00018202`)를 원본 그대로 설치하고, SD의 `luma/titles/`에 파일 3개를 더하는 것이다.
서버에는 붙지 않는다. 소유자가 정해 줄 것:

- **어디에 설치할지.** 지금 EmuNAND는 미국판이라 한국판 시험에 쓸 수 없다. 선택지는 (가) SysNAND에 바로,
  (나) 미국판 EmuNAND의 엇갈림 Mii 광장 세이브를 백업한 뒤 EmuNAND를 SysNAND 복제본(한국판)으로 다시 만들어 거기서 먼저.
- SysNAND 백업이 PC에 있는지.
- 기존 HOME 메뉴 패치(`luma/titles/000400300000A902/`)는 건드리지 않는다. HOME 메뉴 문자열 모듈은 같은 파일을 바꾸므로 나중에 병합한다.


이 프로젝트의 계정·미버스 작업은 NAND에 시스템 타이틀을 추가 설치한다. 그 전에:

| 항목 | 이유 |
|---|---|
| **SysNAND 전체 백업** (3ds.hacks.guide의 Finalizing Setup에서 하는 것과 같은 절차: GodMode9 → HOME → Scripts → GM9Megascript → Backup Options → SysNAND Backup) | NAND에 쓰는 실험의 유일한 복구 수단. PC에도 사본을 둔다 |
| Luma3DS 13.4 이상 (소유자 SD: 13.4) | 타이틀용 `code.bps`는 13.4에서 된다. 시스템 모듈에 BPS를 쓰게 되면 13.5 이상이 필요하다 |
| Luma 설정: `Enable game patching`, `Enable loading external FIRMs and modules` 둘 다 켬 | 타이틀 패치와 시스템 모듈 패치에 각각 필요 |
| **GodMode9 2.2.3 이상** | CDN 콘텐츠 설치·타이틀 관리 |
| (권장) EmuNAND | NAND 타이틀 추가를 SysNAND 대신 먼저 시험할 수 있다 |

## 4. 알려 주면 좋은 정보

실기 단계 계획을 맞추는 데 쓴다. 아는 만큼만.

- 본체 설정에 표시되는 버전 (예: `11.16.0-42K`)과 Luma3DS 버전 (SELECT 누른 채 전원 → 설정 화면 상단)
- Nimbus(Pretendo) 설치 여부, 그리고 pretendo.network에서 만든 **PNID 계정이 있는지**
- 이미 쓰고 있는 패치: SD의 `luma/titles/`와 `luma/sysmodules/` 폴더 목록 (HOME 메뉴 테마 패치, NetPass, BadgeCade 등)
- EmuNAND 사용 여부
- Old 3DS 계열 한국판 본체도 시험용으로 쓸 수 있는지 (microSD 관리는 New 3DS 전용)
