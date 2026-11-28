; 배지 뽑기 센터 미국판 업데이트 0004000E00153500 v5136(프로그램 0004000000153500) — 한국 본체에서 미국 자료 + 한국어 문구
; 근거: docs/SHOP.md 2절. 실기 미검증.
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

; A1. 지역 → 언어 번호(FUN_002572B8). 순정: 일본 1, 미국 2, 유럽 3~7(본체 언어로), 그 밖(한국 5 등) 0.
; 0번 칸은 일본 자료(JPja, region_JPN, boss_JPN)인데 미국판 RomFS에는 region_JPN이 없어 한국 본체에서 자료를 못 찾는다.
; 그 밖의 지역을 2번(미국: region_USA, boss_USA, 미국식 날짜 등)으로 보낸다. 일·미·유럽 본체의 동작은 그대로다.
.org 0x002572DC
    movne r1, #2                ; 원본: movne r1, #0

; A2. 언어 코드(FUN_0025E1AC, 'message/%s/%s/'·'message/rom/%s/LayoutMsg.sarc'를 만드는 두 곳이 쓴다).
; 본체 지역이 한국이면 "KRko"를 돌려준다. 업데이트·본편 RomFS 어디에도 없는 폴더라서 Luma LayeredFS가 SD의
; message/rom/KRko/, message/boss_USA/KRko/ 파일(한국어)을 읽게 된다. 미국판 USen 파일은 그대로 남는다.
.org 0x0025E1AC
    b kr_lang                   ; 원본: mov r1, r0

; 코드 끝 여백(0x3D799C~0x3D7FFF)의 뒤쪽. 앞쪽은 Luma LayeredFS가 쓴다.
.org 0x003D7FC0
kr_lang:                        ; r0 = 시스템 정보 객체(+0x11 = 본체 지역)
    ldrb r1, [r0, #0x11]
    cmp r1, #5
    addeq r0, pc, #(krko - . - 8)
    bxeq lr
    mov r1, r0                  ; 밀어낸 원래 명령
    b 0x0025E1B0
krko:
    .ascii "KRko"
    .byte 0
.if . > 0x003D8000
    .error "코드 끝 여백을 넘는다"
.endif

.close
