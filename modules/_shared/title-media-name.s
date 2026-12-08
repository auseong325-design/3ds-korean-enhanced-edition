; r0 = SMDH 한국어 칸, r1·r2 = 타이틀 ID. 제조사가 비었으면 원본의 표기를 채운다.
WriteKnownTitle:
    push {r4-r8,lr}
    ldr r3, =TitleNames
TitleNameNext:
    ldmia r3!, {r4-r6}
    cmp r4, #0
    popeq {r4-r8,pc}
    cmp r4, r1
    cmpeq r5, r2
    bne TitleNameNext
    ldmia r6, {r1,r7,r8}
    mov r2, #0x80
    bl CopyTitleField
    mov r1, r7
    mov r2, #0x100
    bl CopyTitleField
    ldrh r3, [r0]
    cmp r3, #0
    moveq r1, r8
    moveq r2, #0x80
    bleq CopyTitleField
    pop {r4-r8,pc}

CopyTitleField:
    mov r3, #1
TitleFieldNext:
    cmp r3, #0
    ldrneh r3, [r1], #2
    strh r3, [r0], #2
    subs r2, r2, #2
    bne TitleFieldNext
    bx lr
.pool
