; 순정 업데이트 v5136. 확인된 문구의 길이와 지문으로 SD의 번역을 고른다.
; 자료는 처음 한 번만 읽는다. FS 오류나 유효하지 않은 항목은 순정 문구를 반환한다.
;
; 코드는 ../badge-arcade/patch/code.s가 이 파일을 넣는 자리(빈 함수 FUN_00153BC0 본문의 센터 패치 뒤)에 이어 놓는다.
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
DialogueEnd:

; 같은 RootHeap 생성자에 들어가는 순정 초기화 경로들이다.
.org 0x106C5C
    bl ReserveBossCatalog
.org 0x106CFC
    bl ReserveBossCatalog
.org 0x1078E8
    bl ReserveBossCatalog
