; act 시스템 모듈 0004013000003802 v9216 (지역 공통)
; 근거: docs/ANALYSIS.md 11절. 실기 미검증.
.3ds
.open "code.bin", "patched_code.bin", 0x00100000
.thumb

; A1. 0x1167D0: 계정 정보 XML에 <language>를 쓰는 함수(본체에서 새 계정을 만들 때의 person 등).
; 인자 r1이 본체 언어 번호(0 일본어 … 7 한국어 …)이고, 0x10EF70이 표 0x12830C에서 ｢ko｣ 같은 두 글자를 찾아 넣는다.
; Pretendo 계정 서버는 계정 언어로 ja·en·fr·de·it·es·nl·pt·ru만 받아(｢ko｣는 아직 없음) 한국어 본체의 새 계정 만들기를
; ｢language format is invalid｣로 거절한다. 이 XML에서만 한국어(7)를 영어(1)로 보낸다.
; 요청 머리의 Accept-Language, 약관·시간대 주소(같은 표를 쓰는 다른 두 곳)는 그대로 ｢ko｣다.
.org 0x001167D2
    bl      language_for_xml        ; 원래: mov r2, r1 / mov r4, r0  (4바이트)

; 코드 끝(.text 0x125A50)과 쪽 끝(0x126000) 사이의 빈 곳. 뒤쪽을 쓴다.
.org 0x00125F80
language_for_xml:
    mov     r4, r0
    mov     r2, r1
    cmp     r2, #7
    bne     @@keep
    mov     r2, #1
@@keep:
    bx      lr

.close
