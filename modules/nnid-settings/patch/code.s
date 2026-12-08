; 닌텐도 네트워크 ID 설정 미국판 000400100002C000 v3072
; 근거: docs/TESTING.md T1 4차, docs/ANALYSIS.md 4절. 실기 미검증.
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

; N1. 0x135D78: "본체가 동의한 이용 약관 버전(cfg 0xD0000) >= 이 앱 SMDH의 약관 버전(미국판 1.3)" 검사.
; 한국 본체는 1.0이라 실패하고, 앱은 접속 요청을 보내지도 않은 채 기본 오류 코드 003-4199를 띄운다.
; 버전이 낮을 때의 결과값을 0 → 1로 바꿔 항상 통과시킨다.
.org 0x00135DE4
    movlo r0, #1

; N2·N3. 소프트웨어 키보드 종류. 앱은 ID 칸에 type 4, 비밀번호 칸에 type 5를 요청하는데,
; 한국판 키보드 애플릿(000400300000DE02 v1025)은 type 4 이상을 받지 못하고 화면 없이 끝난다
; (미국·일본판 v4096에서 추가된 종류). 메일 칸과 같은 type 3으로 바꾼다.
; 허용 문자 검사는 앱이 따로 하므로 그대로 동작한다.
.org 0x0021DE24
    mov r0, #3
.org 0x0021E08C
    mov r0, #3

; 상태 표시줄(HUD) 글꼴을 dll:/font/Hud.bcfnt 대신 rom:/font/Hud.bcfnt에서 읽는다.
; 원본 Hud 글꼴에는 한글이 없어 한국 본체에서 요일 글자가 비어 보인다(docs/TESTING.md T3).
.org 0x0019BDD0
    mov r2, #0

; WebKit 글꼴을 rom:/font/nintendo.ttf에서 읽는다(미버스의 O3과 같은 패치). 웹 영역의 한글 표시용.
.org 0x0019C6A8
    mov r1, #0

; N6·N7. 본문(HTML·JS·CSS·이미지)을 데이터 아카이브(content:) 대신 rom:에서 읽는다.
; 본문은 LayeredFS 대상이 아닌 아카이브 0004001B00018002에 있어 그대로는 한국어로 바꿀 수 없다.
; 첫 페이지 주소의 접두사와, 허용 주소 목록의 한 항목을 rom:으로 바꾼다. 본문 파일 전체를
; luma/titles/<TID>/romfs/ 바로 아래에 둬야 한다(없으면 화면이 뜨지 않는다).
.org 0x0017A82C
    .ascii "file:///rom:/",0,0,0,0     ; 원래 "file:///content:/"
.org 0x001D5D74
    .ascii "file:///rom:",0,0,0,0      ; 원래 "file:///content:"

; N8. 에러 문구 읽기(0x1A9C28: "/<무리>.bin"으로 코드를 찾고 "/KR_Hangeul/<무리>_msbt_LZ.bin"에서 문구를 읽는다)가
; 공유 에러 문구 자료(msg: = 한국판 0004009B00012502, 022-2613 등 78개가 빈 문구) 대신 rom:을 읽게 한다.
; 이 이름은 그 읽기 전용 파일 객체(vtable 0x3C78D4, 코드 전체에서 그 한 곳만 쓴다)의 아카이브 이름 함수 0x385E58
; (`add r0, pc, #0; bx lr` 뒤의 "msg")가 돌려주는 것이라, 다른 msg: 읽기에는 영향이 없다. 아카이브를 마운트하지는 않는다.
; rom:에는 빈 문구를 채운 사본 전체가 들어간다(k3ee/errmsg.py, module.json generated). 사본이 없으면 읽기가 0번지를 읽으므로
; (0x1A9D88, 순정은 msg:가 늘 있어 생기지 않는 일) 코드와 파일은 함께 있어야 한다(module.json code_needs_files).
; 이 읽기는 페이지 안 문구(error_getMessage)와 아래 N9가 쓴다. 실기 미검증(docs/TESTING.md T69).
.org 0x00385E60
    .ascii "rom"                       ; 원래 "msg"(뒤의 0은 그대로)

; N9. 에러 표시(error_callErrorViewer 0x1E7D50, error_callErrorViewerWithCheckingHoldKey 0x1E7CE4)가 에러 애플릿에 코드만 넘겨
; 애플릿이 자기 공유 자료(위의 빈 문구)를 읽어 본문이 빈 창이 뜬다(실기 2026-12-07 022-2613, 에뮬레이터에서 같게 재현).
; 두 곳의 0x1EFA24(관리자, 코드, 0) 호출을, N8의 읽기로 rom: 사본의 문구를 읽어 세 번째 인자로 넘기는 함수로 바꾼다.
; 세 번째 인자는 순정 error_callFreeErrorViewer(0x1E7C68)가 쓰는 자리이고(UTF-16 문구), 0x1EFA24는 애플릿이 닫힌 뒤에
; 돌아오므로(키 확인 판이 돌려받는 값을 쓴다) 돌아온 뒤 읽은 문구를 정리한다(error_getMessage 0x1E7C20과 같은 0x1A9F6C).
; 문구가 없거나 비면 순정처럼 0을 넘긴다. 문맥(r3 = 바인딩 등록 때의 [등록자+0x328])의 +0x4C가 에러 관리자, +0x54가 문구 읽기 객체다.
; 자리: 어디에서도 부르지 않는 복사 생성자 0x1DD6B8~0x1DD7EF(T63의 배지 센터와 같은 기준으로 확인, tests/test_nnid_errmsg.py).
; 코드 끝 여백은 Luma LayeredFS 자리와 그 틈(k3ee/placement.py)이 거의 다 차지한다. 실기 미검증(docs/TESTING.md T69).
.org 0x001E7D7C
    blne ErrorViewerTextR4             ; 원래 blne 0x1EFA24 (error_callErrorViewer, 문맥이 r4)
.org 0x001E7D30
    bl ErrorViewerTextR5               ; 원래 bl 0x1EFA24 (WithCheckingHoldKey, 문맥이 r5)

.org 0x001DD6B8
.area 0x001DD7F0-0x001DD6B8
    bx lr                              ; 순정에서 불리지 않는 자리. 혹시 불려도 바로 돌아간다
ErrorViewerTextR4:
    mov r3, r4
    b ErrorViewerText
ErrorViewerTextR5:
    mov r3, r5
ErrorViewerText:                       ; r0 = 에러 관리자, r1 = 코드, r3 = 문맥. 돌려주는 값은 0x1EFA24의 것
    push {r4-r8, lr}
    mov r6, r0
    mov r7, r1
    ldr r8, [r3, #0x54]                ; 문구 읽기 객체(error_getMessage와 같은 것)
    mov r0, r8
    mov r1, r7
    bl 0x001A9C28                      ; r0 = 문구(UTF-16, 0으로 끝남) 또는 0
    movs r2, r0
    ldrneh r3, [r2]
    cmpne r3, #0
    moveq r2, #0                       ; 없거나 빈 문구면 코드만(순정 동작)
    mov r0, r6
    mov r1, r7
    bl 0x001EFA24
    mov r4, r0
    mov r0, r8
    bl 0x001A9F6C                      ; 읽은 문구 정리
    mov r0, r4
    pop {r4-r8, pc}
.endarea

.close
