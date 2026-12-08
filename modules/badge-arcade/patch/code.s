; 배지 뽑기 센터 미국판 업데이트 0004000E00153500 v5136(프로그램 0004000000153500) — 한국 본체에서 미국 자료 + 한국어 문구
; 근거: docs/SHOP.md 2절.
;
; 2026-11-28 실기(T13 1차): 앞 판(A1: FUN_002572B8의 "그 밖 지역 → 0"을 2로)은 효과가 없었다. 앱 초기화 FUN_0033B460이
; 본체 지역(cfg, FUN_0012D338)이 일·미·유럽이 아니면 시스템 정보 객체의 지역(+0x11)을 0(일본), 언어(+0x12)를 0으로 바꿔 넣으므로
; 그 뒤의 함수들은 한국을 일본으로만 본다. 그래서 한국 본체는 일본 자료(바ッジとれ～るセンター, 일본어)로 실행됐다.
.3ds
.open "code.bin", "patched_code.bin", 0x00100000
OPT_EXTENDED_BOSS equ 0          ; 개발용 CIA의 데이터 섹션 끝에 받은 문구의 전체 번역표를 둔다.
OPT_INSTALLED equ 0              ; 순정 설치본은 USen 경로와 SD의 문구 표를 사용한다.

; A1. 초기화(FUN_0033B460)의 지역 분기. 순정: 0 일본(언어 0만), 1 미국(언어 1만), 2 유럽(언어 1~5), 그 밖 → 지역 0·언어 0.
; 한국(5)이면 지역을 1(미국)로 바꾸고 미국 분기(언어 → 1 영어)로 보낸다. 그러면 자료(region_USA, boss_USA, 날짜 형식 등)가
; 미국판이 된다. 다른 지역 본체(중국·대만 포함)의 동작은 그대로다.
.org 0x0033B498
    b kr_region                 ; 원본: cmp r1, #1 (다음 줄 beq 0x33B4B8은 이제 닿지 않는다)

; A2. 언어 코드(FUN_0025E1AC, 'message/%s/%s/'·'message/rom/%s/LayoutMsg.sarc'를 만드는 두 곳이 쓴다).
; 늘 "KRko"를 돌려준다(아래 kr_lang).
; KRko는 업데이트·본편 RomFS 어디에도 없는 폴더라서 Luma LayeredFS가 SD의 message/rom/KRko/, message/boss_USA/KRko/(한국어)를 읽는다.
.org 0x0025E1AC
    b kr_lang                   ; 원본: mov r1, r0
.if OPT_INSTALLED
; v5136 SDK의 아카이브 등록 루틴은 누적 레지스터가 다른 형태다. Luma가 찾는
; 진입점을 이미 대체한 언어 함수의 본문에 둔다. 등록은 순정 SDK가 그대로 처리한다.
.org 0x0025E1B0
    push {r4,lr}
    pop {r4,lr}
    b 0x002B801C
    .word 0xE3500008, 0xE181C40C, 0xE1800FC0
.endif

; A2b. 문구 관리자(MessageMgr) 뿌리 'message/%s/%s/'(FUN_0025E1AC를 부르는 두 곳 중 하나). 뿌리 폴더가 boss_로 시작하면
; (SpotPass 자료: message/boss_USA/<언어>/boss/slotX/…) 언어를 USen으로 둔다. BadgeCade 서버가 주는 SpotPass 문구는 USen뿐이라
; KRko로 찾으면 파일이 없고, 앱은 결과를 확인하지 않아 널 포인터(주소 0x3C)를 읽고 멈춘다(2026-12-01 실기 crash_dump_00000032,
; PC 0x247FD0, 경로 message/boss_USA/KRko/boss/slotD/07/Emergency.msbt). 기본 문구 Center_DefaultRomfs.sarc는 한국어판을
; 업데이트 RomFS의 USen 자리에 넣는다(modules/badge-arcade/module.json).
.org 0x0025E2A4
    bl kr_pick                  ; 원본: mov r3, r5 (r2 = 뿌리 폴더 이름, r5 = 언어 코드)

; A4. 대화 그림을 모델에 연결한다. 실기 덤프 33에서 모델(r8)이 비어 있어 [r8 + 0x38]을 읽다가 멈췄다.
; 모델이나 텍스처 목록이 없으면 순정의 '해당 텍스처 없음' 분기로 보낸다. 다음 그림의 처리는 계속한다.
.org 0x00247AA4
    b talkpic_model

; A5. SpotPass에서 내려받은 확인된 튜토리얼 문구만 표시할 때 한국어로 바꾼다.
; 텍스트와 길이 양쪽을 같은 판정으로 처리한다. 받아 둔 자료는 읽기만 한다.
.org 0x002297FC
    b boss_text_pointer
.org 0x0010D61C
    b boss_text_length

; A3. 이용 약관 판 검사(FUN_002AE1D4: 본체가 동의한 판 < 앱 SMDH의 판이면 0). 한국 본체의 약관 판 번호는 미국판 앱이 바라는
; 판보다 낮아, 실행할 때마다 약관 동의 화면이 다시 나오고 접속 전에 에러 003-4199(실제 통신 실패가 아님)로 끝난다(T13 6차 실기).
; 미국판 NNID 설정의 N1(0x135DE4)과 같은 함수·같은 고침이다.
.org 0x002AE240
    movlo r0, #1                ; 원본: movlo r0, #0

; 추가 코드의 자리: 순정에서 어디서도 부르지 않는 함수 FUN_00153BC0(0x153BC0~0x1540D3, 네트워크 송수신 스레드의 작업 루프)의 본문.
; 근거(docs/SHOP.md ｢코드 자리｣, 2026-12-07): code.bin 전체(.text·.rodata·.data)에 이 범위를 가리키는 분기·호출(ARM·Thumb)·
; 주소 값·PC 기준 읽기·ADR이 없고, 앞 함수는 bx lr로 끝나 흘러 들어오지 않는다. 일본판 v5200에도 같은 자리에 같은 함수가 그대로 있다.
; 코드 끝 여백(0x3D799C~0x3D7FFF)은 쓰지 않는다: 앞쪽은 Luma LayeredFS가 쓰고, 나머지(0x3D7B20~)는 사용자가 따로 설치하는
; BadgeCade의 게임 패치(luma/titles code.ips)가 자리를 넓혀 가며 쓴다(2026-12-07 studio-stamp-usa가 0x3D7DE0~0x3D7F33을 씀).
; 2026-12-01까지는 0x3D7F80, 2026-12-07까지는 0x3D7C00~0x3D7F3F에 두었다(docs/SHOP.md ｢BadgeCade와 함께 쓰기｣, docs/TESTING.md T63).
DeadFunc equ 0x00153BC0
DeadFuncEnd equ 0x001540D4
.org DeadFunc
    bx lr                       ; 혹시 불려도 아무것도 하지 않고 돌아간다(원래 함수 머리 자리)
kr_region:                      ; FUN_0033B460 안: r1 = 지역, r0 = 언어, r2 = 0, r4 = 객체, r5 = 1
    cmp r1, #1
    beq 0x0033B4B8              ; 미국: 원래 분기
    cmp r1, #5
    streqb r5, [r4, #0x11]      ; 한국 → 지역 1(미국)
    beq 0x0033B4B8              ; 미국 분기: 언어가 1이 아니면 1로
    b 0x0033B4A0                ; 원래 흐름(cmp r1, #2: 유럽, 그 밖 → 일본)

kr_lang:                        ; r0 = 시스템 정보 객체 → 언어 코드 문자열
    ; 이 패치는 한국어 업데이트 CIA에만 들어가고, 그 CIA는 한국 본체에만 설치한다(관리 앱은 다른 지역에서 막는다).
    ; 그래서 본체 지역을 묻지 않고 늘 KRko를 돌려준다. 2026-12-01까지는 cfg 지역이 한국(5)일 때만 KRko였는데,
    ; BadgeCade의 지역 맞춤(luma/titles/0004000000153500/locale.txt = "USA EN")이 있으면 Luma가 cfg 답을 미국으로 바꿔
    ; 한국 본체에서도 영어로 나왔다.
.if OPT_INSTALLED
    add r0, pc, #(usen - . - 8)
.else
    add r0, pc, #(krko - . - 8)
.endif
    bx lr
krko:
    .ascii "KRko"
    .byte 0

.align 4
kr_pick:                        ; r2 = 뿌리 폴더 이름(rom, boss_USA …), r5 = 언어 코드 → r3. r3·플래그만 바꾼다
    ldrb r3, [r2]
    cmp r3, #0x62               ; b
    ldreqb r3, [r2, #1]
    cmpeq r3, #0x6F             ; o
    ldreqb r3, [r2, #2]
    cmpeq r3, #0x73             ; s
    ldreqb r3, [r2, #3]
    cmpeq r3, #0x73             ; s
    addeq r3, pc, #(usen - . - 8)
    movne r3, r5
    bx lr
usen:
    .ascii "USen"
    .byte 0
.align 4
talkpic_model:
    cmp r8, #0
    beq 0x00247B24
    ldr r0, [r8, #0x38]
    cmp r0, #0
    beq 0x00247B24
    b 0x00247AA8

boss_text_pointer:              ; r0 = TXT2, r1 = 항목 인덱스, r2 = 항목 수
    push {r0-r2, lr}
    bl boss_text_lookup
    cmp r0, #0
    pop {r1-r3, lr}
    addeq r2, r2, #1
    ldreq r0, [r1,r2,lsl #2]
    addeq r0, r0, r1
    bx lr

boss_text_length:               ; r0 = 메시지 객체, r1 = 인덱스, r2 = TXT2, r3 = 항목 수
    push {r0-r3,r12,lr}
    mov r0, r2
    mov r2, r3
    bl boss_text_lookup
    cmp r0, #0
    strne r0, [sp, #4]
    pop {r0-r3,r12,lr}
    bne 0x0010D62C               ; 번역 주소로 순정 길이 계산을 계속한다.
    add r1, r1, #1
    ldr r1, [r2,r1,lsl #2]
    adds r1, r1, r2
    b 0x0010D62C

boss_text_lookup:               ; TXT2 구역 안의 항목을 길이·원문 바이트 지문으로 찾아 번역한다.
    push {r4-r8,lr}
    cmp r1, r2
    bhs boss_text_miss
    ldr r3, [r0,#-12]            ; TXT2 본문 바로 앞 구역 머리의 크기
    add r1, r1, #1
    ldr r4, [r0,r1,lsl #2]
    mov r5, r3
    cmp r1, r2
    addlo r1, r1, #1
    ldrlo r5, [r0,r1,lsl #2]
    cmp r5, r3
    bhi boss_text_miss
    subs r6, r5, r4
    bls boss_text_miss
    cmp r6, #0x800
    bhi boss_text_miss
    mov r7, r6
    add r1, r0, r4
    ldr r2, =0x811C9DC5
    ldr r3, =0x01000193
boss_text_hash:
    ldrb r12, [r1], #1
    eor r2, r2, r12
    mul r2, r3, r2
    subs r6, r6, #1
    bne boss_text_hash
.if OPT_INSTALLED
    b boss_runtime_find
.else
.if OPT_EXTENDED_BOSS
    ldr r4, =0x004CD000
.else
    ldr r4, =boss_text_table
.endif
    ldr r5, [r4], #4
    cmp r5, #0
    beq boss_text_miss
boss_text_next:
    ldmia r4!, {r3,r6,r8}       ; 길이, FNV-1a, 번역 주소
    cmp r7, r3
    cmpeq r2, r6
    moveq r0, r8
    popeq {r4-r8,pc}
    subs r5, r5, #1
    bne boss_text_next
.endif
boss_text_miss:
    mov r0, #0
    pop {r4-r8,pc}
.pool

; 받은 문구의 번역(설치본: SD의 번역표를 읽는 코드, 한국어 업데이트: 작은 번역표)도 같은 함수 자리에 잇는다.
.align 4
.if OPT_INSTALLED
.include "badge-dialogue.s"     ; 코드를 여기 잇고 DialogueEnd를 둔 뒤, .rodata 자료와 힙 고리를 제자리에 쓴다
.else
.if OPT_EXTENDED_BOSS == 0
boss_text_table:
    .dw 3
    .dw 142, 0x33526B54, boss_020
    .dw 134, 0xCE2BFDEC, boss_352
    .dw 140, 0xBE140315, boss_358
boss_020:
    .incbin "boss_020.bin"
boss_352:
    .incbin "boss_352.bin"
boss_358:
    .incbin "boss_358.bin"
.endif
DialogueEnd:
.endif
.if DialogueEnd > DeadFuncEnd
    .error "추가 코드가 빈 함수 자리(0x153BC0~0x1540D3)를 넘는다"
.endif

.close
