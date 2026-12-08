.3ds
.open "code.bin", "patched_code.bin", 0x100000
.arm

; 뷰어 SDK의 확장 세이브 마운트를 LayeredFS에서도 쓸 수 있게 한다.
; 순정 호출은 r1에 8바이트 경로 포인터를 넘긴다. Luma는 r1에 SD 아카이브 번호 9를 넘긴다.
; 두 입력 모두 순정 FS IPC, 아카이브 객체 할당 및 정리를 사용한다.
.org 0x12F7D0
.area 0x120
MountArchive:
    push {r4-r11,lr}
    sub sp, sp, #0x14
    mov r10, r0
    mov r4, r1
    ldr r7, [0x12F8F0]
    mov r6, #0
    mov r11, #0
    str r11, [r10]
MountTry:
    ldr r0, [r7, #0x10]
    str r0, [sp, #0x10]
    add r0, sp, #0x10
    add r1, sp, #8
    cmp r4, #9
    movne r2, #8
    movne r3, #2
    strne r4, [sp]
    strne r2, [sp, #4]
    moveq r2, r4
    moveq r3, #1
    streq r3, [sp, #4]
    addeq r12, sp, #0xC
    streq r11, [sp, #0xC]
    streq r12, [sp]
    bl 0x165FD0
    mov r8, r0
    and r1, r8, #0x3FC00
    cmp r1, #0x4400
    bne MountCheckResult
    lsl r0, r8, #22
    lsr r0, r0, #22
    sub r0, r0, #0x180
    sub r0, r0, #6
    cmp r0, #10
    bhs MountCheckResult
    mul r0, r6, r6
    ldr r3, [0x12F8F4]
    add r1, r0, r0, lsl #2
    umull r0, r2, r1, r3
    mov r1, r2
    bl 0x135160
    add r6, r6, #1
    cmp r6, #10
    blt MountTry
    mov r0, r8
    b MountReturn
MountCheckResult:
    tst r8, #0x80000000
    movne r0, r8
    bne MountReturn
    ldr r4, [r7, #0x10]
    add r0, sp, #8
    ldmia r0, {r5,r6}
    ldr r0, [0x12F8F8]
    bl 0x1776B8
    cmp r0, #0
    beq MountAllocationFailed
    ldr r1, [0x12F8FC]
    str r1, [r0]
    str r4, [r0, #4]
    add r2, r0, #8
    stmia r2, {r5,r6}
    str r0, [r10]
    mov r0, #0
    b MountReturn
MountAllocationFailed:
    ; Luma가 SDK 마운트 함수에서 찾는 순정과 동등한 종료 명령 배열.
    ldr r0, [r7, #0x10]
    .word 0xE1CD20D8             ; ldrd r2, r3, [sp, #8]
    str r0, [sp]
    mov r0, sp
    bl 0x166030
    ; 원본 오류 결과 리터럴.
    ldr r0, [0x12F900]
MountReturn:
    add sp, sp, #0x14
    pop {r4-r11,pc}
.endarea

; 설명서의 순정 마운트 및 해제는 뷰어가 맡는다.
.org 0x1482A4
    bl LoadKoreanManual

; 순정 사전 검사의 고정 ASCII 경로(man:/Manual.bcma)를 UTF-16으로 옮긴다.
; 원본 변환 루프는 다국어 입력을 지원하지만 이 호출에서는 고정 문자열만 쓴다.
.org 0x1480E4
CopyStockPath:
    ldrb r0, [r5], #1
    cmp r0, #0
    strneh r0, [r4], #2
    bne CopyStockPath
    strh r9, [r4]
    b 0x148138

.thumb
.area 0x3C
MakeKoreanPath:
    ldr r1, [ContextPtr]
    ldr r1, [r1]
    ldr r1, [r1, #4]
    ldr r1, [r1]
    ldr r2, [PathWord1]
    ldr r3, [PathWord2]
    stmia r0!, {r2,r3}
    mov r3, #8
HexDigit:
    lsr r2, r1, #28
    cmp r2, #10
    blo DecimalDigit
    add r2, #7
DecimalDigit:
    add r2, #0x30
    strb r2, [r0]
    add r0, #1
    lsl r1, r1, #4
    sub r3, #1
    bne HexDigit
    strb r3, [r0]
    bx lr
    .align 4
ContextPtr: .word 0x1CE788
PathWord1:  .ascii "rom:"
PathWord2:  .ascii "/k3/"
.endarea

; v6144의 .text 마지막 페이지 안에 남은 0x50 바이트.
.arm
.org 0x1ADFB0
.area 0x50
LoadKoreanManual:
    push {r4,r5,r6,lr}
    sub sp, #24
    mov r4, r0
    mov r5, r1
    mov r0, sp
    blx MakeKoreanPath
    mov r0, r4
    mov r1, sp
    bl 0x147980
    cmp r0, #0
    moveq r0, r4
    moveq r1, r5
    bleq 0x147980
    add sp, #24
    pop {r4,r5,r6,pc}
.endarea
.close
