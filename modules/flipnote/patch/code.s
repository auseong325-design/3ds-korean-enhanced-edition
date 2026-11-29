; Flipnote Studio 3D 미국판 00040000000C6600 v2128
; 근거: docs/FLIPNOTE.md 2절.
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

; F1. 0x102E24: 자원 지역을 정하는 함수. 본체 지역(CFG:SecureInfoGetRegion, 0x10E9DC)이 1이면 US, 2면 EU, 그 밖은 JP 자원
; (messageData/JP_Japanese, TexturePack/JP, SampleMemo/JP_Japanese)을 고른다. 미국판에는 JP 자원이 없고 일본판 전용
; 화면(제목 Title·시어터)으로 가므로, 한국(5)만 미국(1)으로 읽게 한다. 0x10E9DC를 직접 바꾸지 않는 것은 다른 호출처
; 0x2DB46C(키보드 언어 고르기)가 한국+한국어를 따로 처리하기 때문이다(그쪽은 순정대로 한국어 키보드).
.org 0x00102E2C
    bl      resource_region         ; 원래: bl 0x10E9DC

; 코드 끝 빈 공간(0x35B530~0x35C000). 앞쪽은 Luma LayeredFS가 쓰므로 뒤쪽에 둔다(PLAN D2).
.org 0x0035BFE0
resource_region:
    push    {r4, lr}
    bl      0x0010E9DC              ; 본체 지역
    cmp     r0, #5                  ; 한국
    moveq   r0, #1                  ; → 미국 자원
    pop     {r4, pc}

.close
