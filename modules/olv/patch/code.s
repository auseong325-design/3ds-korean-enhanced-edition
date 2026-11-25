; 미버스 애플릿 일본판 000400300000BC02 v4096
; 근거: docs/ANALYSIS.md 8절. 실기 미검증.
; code.ips로 낸다. Nimbus가 같은 타이틀에 code.ips를 두므로 설치할 때 병합한다(k3ee.ips.merge_ips).
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

; O1·O2. 소프트웨어 키보드 종류: ID 칸 4 → 3, 비밀번호 칸 5 → 3.
; 한국판 키보드 애플릿(v1025)은 종류 4 이상을 받지 못한다. NNID 설정의 N2·N3과 같은 패치.
.org 0x001E7548
    mov r0, #3
.org 0x001E77B0
    mov r0, #3

; O3. WebKit 글꼴을 데이터 아카이브(dll:/font/nintendo.ttf) 대신 rom:/font/nintendo.ttf에서 읽는다.
; 원본 글꼴에는 한글이 없어 Juxtaposition의 한국어가 전부 네모로 나온다(docs/TESTING.md T2 3차).
; rom:은 LayeredFS 대상이라 한글이 든 대체 글꼴(scripts/build_font.py)을 넣을 수 있다.
.org 0x00209118
    mov r1, #0

; 상태 표시줄(HUD) 글꼴을 dll:/font/Hud.bcfnt 대신 rom:/font/Hud.bcfnt에서 읽는다.
; 원본 Hud 글꼴에는 한글이 없어 한국 본체에서 요일 글자가 비어 보인다(docs/TESTING.md T3).
.org 0x001AA260
    mov r2, #0

.close
