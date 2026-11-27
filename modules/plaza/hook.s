@ 후기 변수 치환 함수의 마지막 `ldr r0, [r7, #8]`를 `bl plaza_particle_hook`로 바꾼다.
@ 조사 처리를 한 뒤 원래 명령과 같은 값을 r0에 돌려준다. r4-r11은 C 규약대로 보존된다.
    .arm
    .section .text.entry, "ax"
    .global plaza_particle_hook
plaza_particle_hook:
    push {r4, lr}
    mov r0, r7
    bl plaza_fix_particles
    ldr r0, [r7, #8]
    pop {r4, pc}
