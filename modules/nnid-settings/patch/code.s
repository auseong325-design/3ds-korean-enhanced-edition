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

.close
