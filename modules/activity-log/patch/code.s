; 한국판 발자취 수첩 v16. 읽은 SMDH에서 화면용 RAM 항목을 만들 때 복사한 이름만 교체한다.
.3ds
.open "code.bin", "patched_code.bin", 0x100000
.org 0x1B3F24
    bl WriteActivityName
.org 0x1DF480
.area 0x200
WriteActivityName:
    push {r4,lr}
    mov r4, r0                 ; 화면용 0x200바이트 언어 칸
    bl 0x17ED6C               ; 순정 memcpy
    mov r0, r4
    mov r1, r7                 ; 조회 중인 타이틀 ID
    mov r2, r8
    bl WriteKnownTitle
    mov r0, r4
    pop {r4,pc}
.include "title-media-name.s"
.endarea
.org 0x1DF680
.area 0x980
.include "title-media-names.s"
.endarea
.close
