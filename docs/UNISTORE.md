# Universal-Updater에서 3DS 한국판 패치 받기

[최신 정식 릴리즈](https://github.com/auseong325-design/3ds-korean-enhanced-edition/releases/latest)에 `k3ee.unistore`가 올라온 뒤 사용할 수 있습니다. 미리 보기 릴리즈만 올리면 아래 주소가 바뀌지 않습니다.

## 처음 한 번 등록하기

1. [사용 전 준비](../README.md#사용하기)를 확인합니다. Universal-Updater의 **설정 → UniStore 선택 → 아래쪽 ＋**를 누릅니다.
2. QR 스캔을 선택해 릴리즈의 `k3ee-qr.png`를 비추거나 아래 주소를 입력합니다.
3. **K3EE → 3DS 한국판 패치**에서 두 형식 중 하나를 고릅니다. 작업 대기열이 비고 설치가 끝난 뒤 종료합니다.

| 항목 | 실행 방법 |
| --- | --- |
| **k3ee.cia** | HOME 메뉴로 돌아와 새 선물을 풀고 파란색 **한** 아이콘을 선택합니다. |
| **k3ee.3dsx** | Homebrew Launcher에서 **k3ee 패치**를 엽니다. |

```text
https://github.com/auseong325-design/3ds-korean-enhanced-edition/releases/latest/download/k3ee.unistore
```

<img src="screenshots/20261216-161959/unistore.png" alt="Universal-Updater의 전체 설치, 광장 팩, 빠른 업데이트 선택 화면" width="300">

위 화면은 RC5 때의 것입니다. RC7부터는 여기에 **광장 복원 팩** 항목이 하나 더 있습니다.
목록에서 **L**로 밝은 모드와 다크 모드를 바꾸고 **X**로 보기 방식을 바꿉니다.
실기에서의 QR 등록과 CIA 설치·실행은 미검증입니다.

## 다음 버전 받기

K3EE 스토어를 새로 고친 뒤 표시된 빌드 번호를 확인합니다. RC9에서는 아래에서 한 가지를 고르세요.

| 현재 상태 | Homebrew Launcher | HOME 설치형 |
| --- | --- | --- |
| 처음 설치하거나 RC8 이하에서 올라옴 | **k3ee.3dsx** (46.33MB) | **k3ee.cia** (46.75MB) |
| 도구가 「설치된 정발판을 읽을 수 없습니다」라고 알림 | **광장 복원 팩** (153.87MB) | **광장 복원 팩** (153.87MB) |

RC9는 광장 업데이트 팩이 새것(v14466)으로 바뀌어 **빠른 업데이트**와 **광장 팩만** 항목이 없습니다. 전체 설치를 선택하세요.
이 두 항목은 광장 팩이 앞 버전과 같은 릴리즈에서만 나옵니다. **빠른 업데이트**는 SD의 `/k3ee/packs/`를 그대로 두고,
**광장 팩만**은 SD에 기본 설치·복원용 파일 4개를 놓습니다. 광장을 설치하거나 세이브를 되돌리는 작업은 하지 않습니다.

**광장 복원 팩**은 선택 사항입니다. 광장의 **만들어 설치**를 골랐을 때
도구가 설치된 정발판을 읽을 수 없다고 알리면 받으세요. `/k3ee/packs/`에 `restore-`로 시작하는 파일 3개가 기본 팩 옆에 놓이고,
도구는 그 파일이 있으면 설치된 정발판을 읽지 않는 쪽을 씁니다. 받고 푸는 데 SD에 350MB 이상의 빈 공간을 두세요.
12월 18일에 나갔던 첫 RC7(20261218-224331)의 전체 ZIP을 받은 SD에는 같은 내용의 팩이 기본 팩 이름으로 들어 있습니다. 그대로 써도 됩니다.

CIA판은 같은 타이틀에 업데이트됩니다. 기존 앱을 지울 필요가 없습니다.
3DSX판은 `/3ds/k3ee.3dsx`에 설치되며 다른 폴더에 복사해 둔 파일은 남습니다.
두 형식은 테마 설정과 세이브 백업을 공유합니다.

도구를 업데이트해도 현재 적용한 패치나 설치된 광장 타이틀은 자동으로 바뀌지 않습니다.
새 도구의 **점검하고 손보기**에서 기존 패치를 확인하세요.
다운로드나 압축 해제 중 끊겼다면 SD의 여유 공간을 확인하고 같은 버전을 끝까지 다시 설치하세요.
설치형은 ZIP, 압축 해제한 자료, 설치할 앱이 들어갈 공간을 고려해 200 MiB 이상을 권장합니다.
광장을 설치하려면 그와 별도로 1.1GB 이상이 필요합니다.

## 배포 파일 만들기

개발 환경에서 다음 명령을 실행합니다. 새 빌드마다 예시의 출력 폴더명과 CIA 버전 번호를 바꾸세요.
`--packs`는 광장 기본 팩 4개가 있는 폴더로, `--restore-packs`는 설치된 정발판을 읽지 않는 팩(`scripts/build_plaza_packs.py`의 결과)이 있는 폴더로 지정합니다.

```powershell
.venv\Scripts\python.exe scripts/build_tool.py --out tool-next --cia-version 8
.venv\Scripts\python.exe scripts/build_release.py --tool tool-next --packs workspace/build/tool-rs/packs --restore-packs workspace/build/plaza-packs-20261220 --out release-next --cia --unistore
```

`plaza-packs-20261220`은 업데이트 v14466(T112)에 맞춘 복원 팩 원본입니다. RC7·RC8에 쓴 것은 `plaza-packs-20261218`(v14464)입니다. 기본 팩과 목표 버전이나 만드는 CIA가 다른 폴더를 주면 빌드가 멈춥니다.

- 첫 명령으로 같은 Rust 빌드의 3DSX와 `workspace/build/tool-next/cia/k3ee.cia`를 만듭니다. 이전 설치형보다 큰 번호(1~65535)를 사용합니다. 기존 C 관리 앱과는 다른 타이틀입니다.
- 두 번째 명령은 `workspace/build/release-next/`에 일반 ZIP과 설치형 ZIP을 따로 만듭니다. CIA는 아이콘·배너·내부 자료를 되읽고 같은 빌드인지 대조합니다. CIA 설치 후에는 Universal-Updater가 임시 설치 파일을 지웁니다. 수동 설치 시에는 설치형 ZIP 전체를 SD에 풀고 `/k3ee/installer/`의 해당 CIA만 설치하세요.
- 빌드할 때 광장 팩의 경로와 SHA-256을 [RC4 기준값](../configs/unistore-rc4-packs.json)과 대조합니다. 모두 같으면 빠른 업데이트용 `-tool-3dsx.zip`, 설치형의 `-tool-cia.zip`과 공통 `-plaza.zip`도 만듭니다. 팩이 달라지면 스토어에 전체 설치만 표시합니다. 사용자의 SD에 있는 팩 상태는 자동으로 검사하지 않습니다.
  업데이트 팩이 v14466으로 바뀐 T112 이후의 묶음은 기준값과 달라 전체 설치(와 복원 팩)만 나옵니다. 그 뒤로 팩이 그대로인 릴리즈부터 다시 나누려면 기준값 파일과 스토어 설명의 ｢RC4부터｣를 새 기준 릴리즈로 함께 바꿔야 합니다.
- `--restore-packs`를 주면 `-restore.zip`과 스토어의 **광장 복원 팩** 항목도 만듭니다. 기본 팩과 바이트가 다른 팩만 `k3ee/packs/restore-<이름>.k3k`로 담고, 만드는 CIA가 기본 팩과 같은지, 설치된 정발판을 읽지 않는지 확인합니다. 기본 팩과 같은 이름으로는 풀리지 않게 경로도 검사합니다(T110).
  12월 18일의 첫 RC7(T109)은 이 팩들을 기본 팩 자리에 넣어 전체 설치만 나갔고 186MB였습니다. 12월 19일에 기본 팩을 RC4 것으로 되돌리고 복원 팩을 따로 나눠 다시 냈습니다.
- 같은 릴리즈에 **생성된 ZIP 전부, `k3ee.unistore`, `k3ee.t3x`, `k3ee-qr.png`**를 이름 그대로 첨부하세요. 단독 CIA에는 광장 팩이 없습니다. 해당 명령은 업로드하지 않습니다.
- `--tag`를 두 번째 명령에 지정하면 ZIP과 아이콘을 해당 릴리즈로 고정합니다. 스토어 갱신 주소는 항상 최신 정식 릴리즈를 가리킵니다. 스토어 개정 번호는 빌드 시각으로 만듭니다. 새 버전에는 이전 번호를 재사용하는 `--no-package`를 쓰지 마세요.
- HOME 배너는 직접 만든 3D 모델과 합성 효과음입니다. 그와 별개로 CIA에 포함된 표준 기동 로고는 한국판 본체 설정에서 가져온 닌텐도 자료입니다. 공개 전 재배포 권한을 확인하세요. 설치형을 제외하려면 첫 명령의 `--cia-version 8`와 두 번째 명령의 `--cia`를 모두 생략합니다.

[Universal-Updater 설명서](https://github.com/Universal-Team/Universal-Updater/wiki/userguide) · [UniStore 정보](https://github.com/Universal-Team/Universal-Updater/wiki/storeInfo) · [압축 해제](https://github.com/Universal-Team/Universal-Updater/wiki/extractFile) · [CIA 설치](https://github.com/Universal-Team/Universal-Updater/wiki/installCia)
