; 순정 업데이트 v5136. 확인된 문구의 길이와 지문으로 SD의 번역을 고른다.
; 자료는 처음 한 번만 읽는다. FS 오류나 유효하지 않은 항목은 순정 문구를 반환한다.
;
; ../badge-arcade/patch/code.s의 중복 함수 자리에서 센터 패치 뒤에 잇는다. HTTP 작업 스레드는 그대로 둔다(T89).
; 2026-12-07까지는 코드 끝 여백 0x3D7AF0·0x3D7DE0에 있었는데, BadgeCade의 게임 패치(studio-stamp-usa 0x3D7DE0~0x3D7F33,
; 그 예전 판 0x3D7B20~0x3D7BC7)가 같은 자리를 써서 두 패치가 섞였다(docs/TESTING.md T63).

BossDialogueCode:                 ; 코드 자리(아래 .org BossDialogueCode). armips의 equ는 쓰기 전에 정의돼야 해서 자료를 먼저 둔다
.org 0x423800                     ; LayeredFS 경로 뒤의 .rodata 여백
.include "catalog-data.s"
.align 4
BossOpenArgs:
    .word 1, BossEmptyArchive, 1, 3, CatalogPath, CatalogPathEnd - CatalogPath, 1, 0
BossEmptyArchive:
    .word 0
DailyKey:
    .ascii "TpOb_00ZZ_AutomaticStartUpFreePlay_256x192"
    .byte 0
DailyArc:
    .ascii "hallad"
    .byte 0
DailyPath:
    .ascii "talkpic/hallad/k3free"
    .byte 0
DailyPathEnd:
.if DailyPathEnd > 0x424000
    .error "안내 문구가 rodata 여백을 넘습니다"
.endif
; .bss는 .data 바로 뒤 0x4568F8에서 시작한다(시작 코드 0x100024가 0x4568F8~0x4CB960을 0으로 지운다).
; 0x4568F8~0x456903은 순정 SDK의 잠금 객체(0x2BA264/0x2BA23C가 +8의 잠금 횟수를 고친다)이고,
; 다음 객체는 페이지에 맞춘 0x457000의 버퍼다. 그 사이 0x456904~0x456FFF는 정렬용 빈 자리로,
; code.bin 전체에 이 범위를 가리키는 값이 없다. 잠금 객체와 겹치지 않게 그 안쪽을 쓴다.
BossCatalogStorage equ 0x456920
BossCatalogState equ 0x456924
.if BossCatalogStorage < 0x456904 || BossCatalogState < 0x456904 || BossCatalogState + 4 > 0x457000
    .error "번역표 상태 변수가 순정 bss 객체와 겹친다"
.endif
BossCatalogReserve equ (CatalogBytes + 0xfff) & ~0xfff

.org BossDialogueCode
boss_runtime_find:
    mov r8, r2                  ; 지문은 LoadBossCatalog가 보존하는 레지스터에 둔다.
    bl LoadBossCatalog
    cmp r0, #0
    beq boss_text_miss
    mov r4, r0
    mov r5, #0
    ldr r6, =CatalogEntries
BossCatalogSearch:
    cmp r5, r6
    bhs boss_text_miss
    add r0, r5, r6
    lsr r0, r0, #1
    add r1, r0, r0, lsl #1
    add r1, r4, r1, lsl #2
    ldr r2, [r1, #8]
    cmp r2, r8
    addlo r5, r0, #1
    movhi r6, r0
    bne BossCatalogSearch
    ldr r0, [r1, #12]
    cmp r0, r7
    bne boss_text_miss
    ldr r0, [r1, #16]
    ldr r2, =CatalogDataStart
    cmp r0, r2
    blo boss_text_miss
    ldr r2, =CatalogBytes - 4
    cmp r0, r2
    bhi boss_text_miss
    tst r0, #1
    bne boss_text_miss
    add r1, r4, r0
    ldrh r2, [r1], #2
    cmp r2, #2
    blo boss_text_miss
    tst r2, #1
    bne boss_text_miss
    add r0, r0, r2
    ldr r3, =CatalogBytes - 2
    cmp r0, r3
    bhi boss_text_miss
    add r0, r4, r0
    ldrh r0, [r0]
    cmp r0, #0
    bne boss_text_miss
    mov r0, r1
    pop {r4-r8,pc}

LoadBossCatalog:
    push {r4-r8,lr}
    sub sp, sp, #40
    ldr r5, =BossCatalogState
    ldr r0, =BossCatalogStorage
    ldr r8, [r0]
    cmp r8, #0
    moveq r6, #0
    beq BossCatalogReturn
BossCatalogClaim:
    .word 0xE1956F9F           ; ldrex r6, [r5] (ARMv6K)
    cmp r6, #0
    bne BossCatalogReturn
    mov r6, #1
    .word 0xE1850F96           ; strex r0, r6, [r5]
    cmp r0, #0
    bne BossCatalogClaim
    mov r6, #0
    ldr r0, =0x42DD78           ; 순정 SDK의 FS 세션 핸들 주소
    ldr r1, [r0]
    cmp r1, #0
    streq r6, [r5]             ; FS 초기화 전이면 이후 호출에서 다시 확인한다.
    beq BossCatalogReturn
    ldr r7, =BossOpenArgs
    ldmia r7, {r1-r4,r7,r12,lr}
    stmia sp, {r1-r4,r7,r12,lr}
    mov r1, #0
    str r1, [sp, #28]
    add r1, sp, #32             ; FS 파일 핸들 출력
    mov r2, #0
    mov r3, #9                 ; SDMC
    bl 0x2B81DC
    cmp r0, #0
    bmi BossCatalogReturn

    ldr r7, =CatalogBytes
    str r8, [sp]
    str r7, [sp, #4]
    add r0, sp, #32
    add r1, sp, #36
    mov r2, #0
    mov r3, #0
    bl 0x128560                ; FSFILE_Read(핸들, 읽은 크기, 오프셋 0, 버퍼, 크기)
    cmp r0, #0
    ldrpl r0, [sp, #36]
    cmppl r0, r7
    bne BossCatalogClose
    mov r0, r8
    mov r1, r7
    bl CheckBossCatalog
    cmp r0, #1
    moveq r6, r8
BossCatalogClose:
    add r0, sp, #32
    bl 0x1285B8
    ldr r0, [sp, #32]
    .word 0xEF000023           ; svc 0x23: CloseHandle
    cmp r6, #0
    mcr p15, 0, r6, c7, c10, 5
    strne r6, [r5]
BossCatalogReturn:
    cmp r6, #1
    mcrhi p15, 0, r6, c7, c10, 5
    movhi r0, r6
    movls r0, #0
    add sp, sp, #40
    pop {r4-r8,pc}

CheckBossCatalog:
    ldr r2, =0x811C9DC5
    ldr r3, =0x01000193
BossCatalogHash:
    ldrb r12, [r0], #1
    eor r2, r2, r12
    mul r2, r3, r2
    subs r1, r1, #1
    bne BossCatalogHash
    ldr r0, =CatalogChecksum
    cmp r2, r0
    moveq r0, #1
    movne r0, #0
    bx lr
ReserveBossCatalog:
    cmp r0, #0
    cmpne r1, #0x100000
    subhi r1, r1, #BossCatalogReserve
    addhi r12, r0, r1
    pushhi {r4}
    ldrhi r4, =BossCatalogStorage
    strhi r12, [r4]
    pophi {r4}
    b 0x2B82F8                ; 순정 생성 함수
.pool

; r1 = TXT2 원문, r6 = 끝의 널까지 포함한 바이트 수. 색 지정(0.3)과 공백만 건너뛴다.
; SD 표를 처음 읽는 중에도 쓸 인사·안내 다섯 문장과 게시자 안내 두 종류를 내장한다.
MatchNotice:
    push {r1-r7,lr}
    cmp r6, #38
    blo NoticeMiss
    cmp r6, #256
    bhi NoticeMiss
    tst r6, #1
    bne NoticeMiss
    add r6, r1, r6
    ldrh r0, [r6, #-2]
    cmp r0, #0
    bne NoticeMiss
    ldr r2, =0x811C9DC5
    ldr r3, =0x01000193
    mov r4, #0
NoticeNext:
    cmp r1, r6
    bhs NoticeMiss
    ldrh r0, [r1], #2
    cmp r0, #0
    beq NoticeNull
    cmp r0, #14
    beq NoticeControl
    cmp r0, #32
    cmpne r0, #10
    cmpne r0, #13
    beq NoticeNext
    cmp r0, #127
    bhi NoticeMiss
    eor r2, r2, r0
    mul r2, r3, r2
    add r4, r4, #1
    cmp r4, #19
    ldreq r0, =0x94937304    ; Here's a HOME Menu from
    cmpeq r2, r0
    ldreq r5, =Post0
    beq PostName
    cmp r4, #17
    ldreq r0, =0xB032BC00    ; Thanks for the post,
    cmpeq r2, r0
    ldreq r5, =Post1
    beq PostName
    b NoticeNext
PostName:
    ; 공백 또는 줄바꿈 + 본체 이름 1~10자 + ! + 표정 명령 하나 + 널만 처리한다.
    ldrh r0, [r1], #2
    cmp r0, #10
    cmpne r0, #32
    bne NoticeMiss
    sub r6, r6, r1
    sub r0, r6, #18
    cmp r0, #18
    bhi NoticeMiss
    sub r0, r6, #16
    mov r2, r1
PostScan:
    ldrh r3, [r2], #2
    cmp r3, #32
    blo NoticeMiss
    subs r0, r0, #2
    bne PostScan
    ldrh r0, [r2]
    cmp r0, #33
    ldreqh r0, [r2, #2]
    cmpeq r0, #14
    ldreqh r0, [r2, #4]
    cmpeq r0, #2
    ldreqh r0, [r2, #6]
    cmpeq r0, #0
    ldreqh r0, [r2, #8]
    cmpeq r0, #4
    bne NoticeMiss
    ldmia r5, {r7,r12,lr}
    b NoticeCopy
NoticeControl:
    sub r0, r6, r1
    cmp r0, #8
    blo NoticeMiss
    ldrh r0, [r1]
    cmp r0, #2
    beq NoticeCommands
    cmp r0, #0
    ldreqh r0, [r1, #2]
    cmpeq r0, #3
    ldreqh r0, [r1, #4]
    cmpeq r0, #4
    bne NoticeMiss
    add r1, r1, #10
    b NoticeNext
NoticeCommands:
    ; 그룹 2인 후속 제어 태그만 허용한다. 뒷문장이 있으면 문구 전체를 원래 경로로 돌린다.
    sub r5, r1, #2
NoticeCheck:
    sub r0, r6, r5
    cmp r0, #2
    beq NoticeEnd
    cmp r0, #10
    blo NoticeMiss
    ldrh r0, [r5]
    cmp r0, #14
    ldreqh r0, [r5, #2]
    cmpeq r0, #2
    bne NoticeMiss
    ldrh r0, [r5, #6]
    tst r0, #1
    bne NoticeMiss
    add r5, r5, #8
    add r5, r5, r0
    cmp r5, r6
    blo NoticeCheck
    b NoticeMiss
NoticeNull:
    cmp r1, r6
    bne NoticeMiss
NoticeEnd:
    sub r1, r1, #2
    sub r6, r6, r1
    cmp r6, #128
    bhi NoticeMiss
    ldr r5, =NoticeTable
NoticeFind:
    ldr r0, [r5], #4
    cmp r0, #0
    beq NoticeMiss
    ldmia r5!, {r3,r7,r12,lr}
    cmp r0, r2
    cmpeq r3, r4
    bne NoticeFind
NoticeCopy:
    ; 문장별 독립 버퍼(0x456A00~0x456FFF). 원문의 후속 명령과 널을 함께 붙인다.
    mov r0, lr
NoticeBody:
    ldrh r2, [r7], #2
    strh r2, [lr], #2
    subs r12, r12, #2
    bne NoticeBody
NoticeTail:
    ldrh r2, [r1], #2
    strh r2, [lr], #2
    subs r6, r6, #2
    bne NoticeTail
    pop {r1-r7,pc}
NoticeMiss:
    mov r0, #0
    pop {r1-r7,pc}

; XML 해석 뒤 항목을 등록하기 직전. Key와 규격이 같은 무료 플레이 그림만
; 복사된 Arc·Path 버퍼 안에서 바꾼다. 수신한 XML과 다른 광고의 경로는 그대로 둔다.
DailyRoute:
    push {r0-r5,lr}
    ldr r1, [r0, #4]
    ldr r1, [r1, #4]
    ldr r2, =DailyKey
DailyCompare:
    ldrb r3, [r1], #1
    ldrb r4, [r2], #1
    cmp r3, r4
    bne DailyDone
    cmp r3, #0
    bne DailyCompare
    ldr r1, [r0, #0x10]
    ldr r2, =0x01000100
    cmp r1, r2
    ldreqb r1, [r0, #0x14]
    cmpeq r1, #11
    ldreqb r1, [r0, #0x15]
    cmpeq r1, #1              ; 0x247178: Type='256x192'의 여섯 번째 문자 '9'
    bne DailyDone
    ldr r4, [r0, #8]
    ldr r5, [r0, #12]
    ldr r1, [r4, #8]
    cmp r1, #(DailyPath - DailyArc)
    ldrhs r1, [r5, #8]
    cmphs r1, #(DailyPathEnd - DailyPath)
    blo DailyDone
    ldr r1, [r4, #4]
    ldr r2, =DailyArc
    bl DailyCopy
    ldr r1, [r5, #4]
    bl DailyCopy
DailyDone:
    pop {r0-r5,lr}
    ldr r1, [r0, #4]
    b 0x2470F0
DailyCopy:
    ldrb r3, [r2], #1
    strb r3, [r1], #1
    cmp r3, #0
    bne DailyCopy
    bx lr
.pool
DialogueEnd:

.org 0x2470EC
    b DailyRoute

; 사진 4의 홀 시계와 공통 시각 문구. 미국 리소스 경로는 유지하고 순정 24시간 표시를 쓴다.
.org 0x002F7788
    b 0x002F7924
.org 0x00256454
    b 0x002564E0

; 같은 RootHeap 생성자에 들어가는 순정 초기화 경로들이다.
.org 0x106C5C
    bl ReserveBossCatalog
.org 0x106CFC
    bl ReserveBossCatalog
.org 0x1078E8
    bl ReserveBossCatalog
