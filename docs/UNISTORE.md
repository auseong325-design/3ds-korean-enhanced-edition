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

<img src="screenshots/20261215-164507/k3ee-unistore.png" alt="Universal-Updater에서 k3ee.cia 선택" width="300">

목록에서 **L**로 밝은 모드와 다크 모드를 바꾸고 **X**로 보기 방식을 바꿉니다.
실기에서의 QR 등록과 CIA 설치·실행은 미검증입니다.

## 다음 버전 받기

K3EE 스토어를 새로 고친 뒤 표시된 빌드 번호를 확인하고 기존에 사용한 형식을 다시 설치합니다.
CIA판은 같은 타이틀에 업데이트됩니다. 기존 앱을 지울 필요가 없습니다.
3DSX판은 `/3ds/k3ee.3dsx`에 설치되며 다른 폴더에 복사해 둔 파일은 남습니다.
두 형식 모두 `/k3ee/packs/`의 광장 팩을 함께 갱신합니다. 테마 설정과 세이브 백업은 공유합니다.

도구를 업데이트해도 현재 적용한 패치나 설치된 광장 타이틀은 자동으로 바뀌지 않습니다.
새 도구의 **점검하고 손보기**에서 기존 패치를 확인하세요.
다운로드나 압축 해제 중 끊겼다면 SD의 여유 공간을 확인하고 같은 버전을 끝까지 다시 설치하세요.
설치형은 ZIP, 압축 해제한 자료, 설치할 앱이 들어갈 공간을 고려해 200 MiB 이상을 권장합니다.

## 배포 파일 만들기

개발 환경에서 다음 명령을 실행합니다. 새 빌드마다 예시의 출력 폴더명과 CIA 버전 번호를 바꾸세요.
`--packs`는 광장 설치·복원 팩 4개가 있는 폴더로 지정합니다.

```powershell
.venv\Scripts\python.exe scripts/build_tool.py --out tool-next --cia-version 8
.venv\Scripts\python.exe scripts/build_release.py --tool tool-next --packs workspace/build/tool-rs/packs --out release-next --cia --unistore
```

- 첫 명령으로 같은 Rust 빌드의 3DSX와 `workspace/build/tool-next/cia/k3ee.cia`를 만듭니다. 이전 설치형보다 큰 번호(1~65535)를 사용합니다. 기존 C 관리 앱과는 다른 타이틀입니다.
- 두 번째 명령은 `workspace/build/release-next/`에 일반 ZIP과 설치형 ZIP을 따로 만듭니다. CIA는 아이콘·배너·내부 자료를 되읽고 같은 빌드인지 대조합니다. CIA 설치 후에는 Universal-Updater가 임시 설치 파일을 지웁니다. 수동 설치 시에는 설치형 ZIP 전체를 SD에 풀고 `/k3ee/installer/`의 해당 CIA만 설치하세요.
- 같은 릴리즈에 **일반 ZIP, `-cia.zip`, `k3ee.unistore`, `k3ee.t3x`, `k3ee-qr.png`**를 이름 그대로 첨부하세요. 단독 CIA에는 광장 팩이 없습니다. 해당 명령은 업로드하지 않습니다.
- `--tag`를 두 번째 명령에 지정하면 ZIP과 아이콘을 해당 릴리즈로 고정합니다. 스토어 갱신 주소는 항상 최신 정식 릴리즈를 가리킵니다. 스토어 개정 번호는 빌드 시각으로 만듭니다. 새 버전에는 이전 번호를 재사용하는 `--no-package`를 쓰지 마세요.
- HOME 배너는 직접 만든 3D 모델과 합성 효과음입니다. 그와 별개로 CIA에 포함된 표준 기동 로고는 한국판 본체 설정에서 가져온 닌텐도 자료입니다. 공개 전 재배포 권한을 확인하세요. 설치형을 제외하려면 첫 명령의 `--cia-version 8`와 두 번째 명령의 `--cia`를 모두 생략합니다.

[Universal-Updater 설명서](https://github.com/Universal-Team/Universal-Updater/wiki/userguide) · [UniStore 정보](https://github.com/Universal-Team/Universal-Updater/wiki/storeInfo) · [압축 해제](https://github.com/Universal-Team/Universal-Updater/wiki/extractFile) · [CIA 설치](https://github.com/Universal-Team/Universal-Updater/wiki/installCia)
