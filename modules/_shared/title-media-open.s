; FSUSER_OpenFileDirectly의 NCCH/ExeFS 읽기만 대상으로 삼는다.
; 지역·버전별 호출 주소와 경로 표는 각 타이틀이 공급한다.
OpenTitleMedia:
.if TITLE_ENTRY_PUSHED == 0
    push {r0-r12,lr}
.endif
    ldr r12, =0x2345678A
    cmp r3, r12
    bne TitleOpenStock
    ldr r4, [sp, #56]
    cmp r4, #2                 ; 이진 NCCH 경로
    ldreq r4, [sp, #64]
    cmpeq r4, #0x10
    ldreq r4, [sp, #68]
    cmpeq r4, #2               ; 이진 ExeFS 경로
    ldreq r4, [sp, #76]
    cmpeq r4, #0x14
    bne TitleOpenStock
    ldr r4, [sp, #72]          ; 원래 sp+16: 20바이트 파일 경로
    ldr r5, [r4, #8]
    cmp r5, #2                 ; ExeFS 구역
    ldreq r5, [r4, #12]
    ldreq r6, =TITLE_FILE_TYPE
    cmpeq r5, r6
    bne TitleOpenStock
    ldr r4, [sp, #60]          ; 원래 sp+4: 타이틀 ID가 든 NCCH 경로
    ldmia r4, {r5,r6}
    ldr r4, =TitlePaths
TitleOpenNext:
    ldmia r4!, {r0-r2}
    cmp r0, #0
    beq TitleOpenStock
    cmp r0, r5
    cmpeq r1, r6
    bne TitleOpenNext
    ldr r4, =TitleOpenArgs
    ldmia r4, {r3-r9,r12}
    mov r7, r2                 ; r7 = 파일 경로 포인터, 다섯째 스택 워드
    push {r3-r9,r12}
    ldr r0, [sp, #32]
    ldr r1, [sp, #36]
    mov r2, #0
    mov r3, #9
    bl TITLE_NATIVE_OPEN
    add sp, sp, #32
    cmp r0, #0
    strpl r0, [sp]
    poppl {r0-r12,pc}
TitleOpenStock:
.if TITLE_ENTRY_PUSHED
    ldmia sp, {r0-r12}
    add r4, sp, #0x40           ; HOME의 FSUSER 함수에서 밀려난 명령
    b TITLE_NATIVE_RESUME
.else
    pop {r0-r12,lr}
    b TITLE_NATIVE_OPEN
.endif
.pool
