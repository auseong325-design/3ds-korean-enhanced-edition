; 한국판 HOME 메뉴 000400300000A902 v15361 — 미버스 버튼
; 근거: docs/ANALYSIS.md 3절. 실기 미검증.
; 한국판 빌드에는 미버스 버튼의 터치 처리·커서 칸·실행 호출이 빠져 있어, 쓰이지 않는 미국 지역 분기 자리에 넣는다.
; 미버스는 커서 7번 칸이다: 터치·십자키로 고르고, 다시 터치하거나 A를 누르면 실행한다(일본판과 같은 흐름).
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

OPT_SAVE_SAFE equ 1           ; 0이면 H16·H17을 뺀다
OPT_BANNER    equ 1           ; 0이면 H18(위 화면의 미버스 배너·제목)을 뺀다
OPT_LAUNCH_FX equ 1           ; 0이면 H19(실행 연출의 시작 위치)를 뺀다

; H1. 위쪽 막대의 MvsToggle 애니메이션: 지역이 한국이어도 아이콘을 보이게 한다.
.org 0x002B12F4
    moveq r1, #1

; H2~H5. 지역별 애플릿 표의 한국 분기: 미버스(4번)와 게시 애플릿(5번)을 일본판 분기와 같은 곳으로 보낸다.
; NS의 한국 표(0x117 → …BC02, 0x118 → …8302)와 같은 값이 된다.
.org 0x00225AF0
    .word 0x002255B0        ; mov r4,#0xBC
    .word 0x002255B8        ; mov r4,#0x83
.org 0x0021E350
    .word 0x0021E44C        ; variation 0x02
    .word 0x0021E44C

; H6. 터치 처리: 브라우저 버튼이 아니면 미버스 버튼인지 본다.
.org 0x002A4414
    bne cave_touch

; H7. 상태 0xD3(실행) 처리에 애플릿 시작 호출을 끼운다.
.org 0x002B7ED8
    b cave_start

; H10~H15. 십자키·슬라이드 패드로 미버스 아이콘 고르기 (근거: workspace/build/analysis/home_dpad.md)
; 한국판의 커서 칸은 0 Lgt, 1 Memo, 2 Frd, 3 News, 4 Web, 5 Dw, 6 Up 일곱 개다. 미버스를 **7번 칸**으로 더한다.
; 화면 순서(왼쪽→오른쪽)는 0,1,2,3,4,[7],5,6 이다.

; H10. 오른쪽: 4→7→5 (나머지는 원본과 같다)
.org 0x001D82F8
    bl nav_right
    nop
    nop
    strh r0, [r5, #0x84]
; H11. 왼쪽: 5→7→4
.org 0x001D8480
    bl nav_left
    nop
    nop
; H12. 커서 좌표: 7번 칸이면 좌표 배열(7칸) 대신 레이아웃의 N_CPos_Mvs_00 패널에서 읽는다.
; pos_*는 기준 주소를 r12(ip)로 돌려주고, 뒤따르는 원본의 좌표 읽기 두 줄은 기준 레지스터만 r12로 바꾼다.
.org 0x001D8FD8                 ; FUN_001D8F9C (커서 위치 갱신)
    bl pos_a                    ; 원본: add r0, r0, #0x3C00
    ldr r2, [r12, #0x4C]         ; 원본: ldr r2, [r0, #0x4C]
    ldr r0, [r12, #0x50]         ; 원본: ldr r0, [r0, #0x50]
.org 0x001DE6BC                 ; FUN_001DE6A8 (떠난 자리의 잔상)
    bl pos_b                    ; 원본: add r3, r3, #0x3C00
.org 0x001DE6C4
    ldr r3, [r12, #0x4C]         ; 원본: ldr ip, [r3, #0x4C]
    str r3, [sp]                ; 원본: str ip, [sp]
    ldr r3, [r12, #0x50]         ; 원본: ldr r3, [r3, #0x50]
; H13. 위/아래: 7번 칸은 브라우저(4번) 칸의 열을 쓴다(표가 7열이라 7번째 열을 읽으면 안 된다).
.org 0x001D866C
    bl ud_fix
.org 0x001D8818
    bl ud_fix
; H14. A 버튼(선택 실행 분기): 1~4가 아니면 7인지 본다.
.org 0x002A15CC
    bne cave_a
.if OPT_BANNER
; H18. 위 화면 배너·제목(FUN_001E0D94의 칸 분기): 0~4가 아니면 7인지 본다.
.org 0x001E0EA4
    b cave_banner               ; 원본: b 0x001E0EEC
.endif
.if OPT_LAUNCH_FX
; H19. 실행 연출의 시작 위치(FUN_001D2D20): 7번 칸의 좌표를 읽을 수 있게 한다. 호출은 cave_start에서.
.org 0x001D2D64
    bl pos_c                    ; 원본: add r1, r1, #0x3C00
.org 0x001D2D6C
    ldr r2, [r12, #0x4C]         ; 원본: ldr r2, [r1, #0x4C]
    ldr r1, [r12, #0x50]         ; 원본: ldr r1, [r1, #0x50]
.endif

; H15. FUN_002254CC(지역별 타이틀 ID 표)의 미국 분기를 표에서 떼어 내고, 그 자리(0x225688~0x22580B, 388바이트)를 쓴다.
; 미국 분기는 지역 표의 1번 칸(0x2254EC)에서만 갈 수 있다. 한국 본체에서는 지역이 5라서 원래도 실행되지 않는다.
; 이제 코드 끝 패딩(0x304E74~)은 쓰지 않는다(Luma LayeredFS 페이로드와 겹칠 일이 없다).
.org 0x002254EC
    .word 0x00225E88            ; 지역 1(미국) → "없음"으로
.org 0x00225688
cave_touch:                     ; r4 = 메뉴, r8 = 눌린 버튼 객체
    ldr r2, [r4, #0xF2C]        ; 미버스 버튼 객체(한국판에서도 만들어진다)
    cmp r2, r8
    bne 0x002A4468              ; 원래 분기 대상
    mov r0, r4
    bl mvs_select
    b 0x002A3E9C                ; 처리 함수의 공통 끝부분
cave_a:                         ; r0 = 메뉴, r1 = 커서 칸
    cmp r1, #7
    bleq mvs_select
    b 0x002A1694                ; pop {r4-r6,pc}
mvs_select:                     ; FUN_001D5F64(메뉴, 7, mvs_cb): 커서가 7번에 있으면 mvs_cb 실행, 아니면 7번으로 옮긴다
    mov r1, #7
    add r2, pc, #(mvs_cb - . - 8)
    b 0x001D5F64
mvs_cb:                         ; 일본판 0x29FCDC + 0x2ABAF0에서 "타이틀 없음"·"요구 버전" 확인을 뺀 것
    push {r4, lr}
    ldr r4, =0x0032E1B0         ; 메뉴 객체 포인터
    ldr r4, [r4]
    bl 0x001D311C               ; APT:IsStandardMemoryLayout
    cmp r0, #0
    moveq r1, #0x5C             ; 중단 중인 소프트웨어와 함께 실행 불가
    movne r1, #0xD3             ; 실행
    ldr r0, =0x00346A10         ; 청소년 보호 기능 제한 비트
    ldr r0, [r0]
    tst r0, #0x400
    movne r1, #0x5D
    mov r0, r4
    pop {r4, lr}
    b 0x001E8D58                ; 상태 설정
cave_start:
    mov r2, #0
    mov r0, #0x100
    orr r0, r0, #0x17           ; AppID 0x117
    mov r1, r2
    bl 0x00224490               ; 애플릿 시작
.if OPT_LAUNCH_FX
    mov r1, #7                  ; 일본판 0x2B8188: FUN_001D2ED0(menu, 5)
    mov r0, r4
    bl 0x001D2D20
.endif
    ldr r2, [sp, #8]            ; 밀어낸 원래 명령
    b 0x002B7EDC
nav_right:                      ; r0 = 칸 → 다음 칸 (r1을 쓴다)
    add r0, r0, #8
nav_left:
    add r1, pc, #(nav_tbl - . - 8)
    ldrb r0, [r1, r0]
    bx lr
pos_a:                          ; r0 = 메뉴 + 칸*8, r5 = 메뉴 → ip = 기준 주소([ip+0x4C] = x, [ip+0x50] = y). r2를 쓴다
    sub r2, r0, r5
    cmp r2, #7*8
    add r12, r0, #0x3C00
    bxne lr
    mov r12, r5
    b mvs_base
pos_b:                          ; r3 = 메뉴 + 칸*8, r1 = 칸, r0 = 메뉴 → ip
    cmp r1, #7
    add r12, r3, #0x3C00
    bxne lr
    mov r12, r0
.if OPT_LAUNCH_FX
    b mvs_base
pos_c:                          ; r1 = 메뉴 + 칸*8, r6 = 칸, r4 = 메뉴 → ip
    cmp r6, #7
    add r12, r1, #0x3C00
    bxne lr
    mov r12, r4
.endif
mvs_base:                       ; ip = 메뉴 → ip = 미버스 칸의 기준 주소. r0~r3를 지키고 lr(훅 자리)로 돌아간다
    push {r0-r3, r4, lr}        ; r4는 스택 8바이트 정렬용
    ldr r0, [r12, #0x760]        ; LncBase_D_01 레이아웃 객체(초기화 전에는 0)
    cmp r0, #0
    addne r1, pc, #(mvs_name - . - 8)
    blne 0x00229148             ; 이름으로 패널 찾기(다른 일곱 칸을 채울 때 FUN_002B1034가 쓰는 함수)
    cmp r0, #0
    subne r12, r0, #0x24         ; 패널 +0x28/+0x2C = 이동값 x, y
    subeq r12, pc, #(. + 8 - (mvs_pos - 0x4C))   ; 레이아웃이나 패널이 없으면 고정 좌표
    pop {r0-r3, r4, pc}
mvs_pos:                        ; **고정 좌표(예비)**: N_CPos_Mvs_00 패널을 못 찾았을 때만 쓴다. 순정 레이아웃의 값 (84.0, 103.5).
                                ; 소유자 본체의 교체 레이아웃에서는 패널 값이 (140.0, 103.5)이고 손으로 맞춘 값은 141.0이었다.
    .word 0x42A80000, 0x42CF0000
mvs_name:
    .ascii "N_CPos_Mvs_00"
    .byte 0, 0, 0
ud_fix:                         ; 밀어낸 명령: ldr r0, [r1, r0, lsl #2]
    cmp r0, #7
    moveq r0, #4
    ldr r0, [r1, r0, lsl #2]
    bx lr
.if OPT_SAVE_SAFE
save_fix:                       ; 밀어낸 명령: ldrshne r8, [r0, #0x84]. 돌아갈 때 Z=0이어야 한다(다음 명령이 mvneq)
    ldrsh r8, [r0, #0x84]
    cmp r8, #7
    moveq r8, #4
    cmp r8, #7
    bx lr
.endif
.if OPT_BANNER
cave_banner:                    ; r0 = 커서 칸(0~4가 아님). 일본판 0x1E109C(5번 칸)에 해당
    cmp r0, #7
    bne 0x001E0EEC              ; 원래 분기 대상(배너 종류 2, 제목 없음)
    add r0, pc, #(mvs_title - . - 8)
    mov r5, #8                  ; 배너 종류 8 → BannerAppletMvs
    b 0x001E0EE8                ; str r0, [sp, #0x34]
.endif
.pool
nav_tbl:
    .byte 6, 0, 1, 2, 3, 7, 5, 4    ; 왼쪽
    .byte 1, 2, 3, 4, 7, 6, 0, 5    ; 오른쪽
.if OPT_BANNER
mvs_title:
    .ascii "lau_title_mvs_u"
    .byte 0
.endif
cave_end:
.if cave_end > 0x0022580C
    .error "cave overflows the USA block"
.endif

.macro restore_chain
    subs r1, r1, #0x12
    moveq r0, #2
    cmp r1, #1
    moveq r0, #1
    cmp r1, #2
    moveq r0, #4
    cmp r1, #4
    moveq r0, #3
    cmp r1, #5
    moveq r0, #7
    nop
.endmacro
.if OPT_SAVE_SAFE
; H16(선택). 세이브에는 7 대신 4(브라우저)를 적는다: 패치를 뺀 HOME 메뉴가 7을 읽는 일을 막는다.
.org 0x0021D05C
    blne save_fix
; H17(선택). 애플릿에서 돌아올 때 실행 중이던 AppID → 커서 칸 변환에 0x117 → 7을 더한다(세 곳, 같은 바이트).
.org 0x00295520
    restore_chain
.org 0x002B0874
    restore_chain
.org 0x002EBB80
    restore_chain
.endif

; H9. 그래픽 초기화 전에 "본체 설정으로 복귀" 처리가 돌 때의 널 포인터 접근을 막는다.
; microSD 관리 실행 중 전원 버튼을 누르면 HOME 메뉴가 시작 경로에서 이 분기로 들어오는데,
; 원본은 여기서만 초기화 여부(0x117D1C)를 보지 않고 GX 상태 함수 둘을 부른다(일본판도 같은 코드).
; 뒤따르던 nop 두 개 자리를 써서 제자리에서 가드를 넣는다. 초기화된 상태의 동작은 원본과 같다.
.org 0x0023313C
    bl 0x00117D1C
    cmp r0, #0
    beq @@skip
    ldr r0, [0x00233238]    ; =0x3FFF (원본이 쓰던 리터럴)
    bl 0x00117D2C
    mov r1, #1
    mov r0, #0x2000
    bl 0x00117E80
@@skip:
    bl 0x00233414
    cmp r0, #0
    movne r0, #1
    b 0x002331EC

; ── 테마·배지·마이 HOME 메뉴 (ZeroSkill1/CTR-Hacking "HOME Menu Patches" KOR, Unlicense) ──
; 원본: https://github.com/ZeroSkill1/CTR-Hacking — 같은 내용을 이 파일에 옮겨 적었다. 근거: docs/ANALYSIS.md 3절.

; Z1. 테마 extdata ID: 한국(지역 5)은 0을 돌려줘 테마를 열지 못한다. 항상 0x2CF(Anemone3DS 등과 같은 값).
.org 0x00220944
    mov r0, #0x200
    add r0, r0, #0xCF
    mov r1, #0
    bx lr

; Z2. 배지 데이터를 읽을 때 act의 PrincipalId와 파일의 값을 비교하는 검사를 건너뛴다(항상 성공).
.org 0x0026F528
    mov r0, #0
    pop {r4-r6, pc}

; Z3. 배지 데이터를 만들 때 PrincipalId가 0이면 실패하는 검사를 건너뛴다.
.org 0x0026F574
    b 0x0026F594

; Z4. 왼쪽 위 메뉴의 테마 관련 버튼(테마 변경, 마이 HOME 메뉴)이 한국(지역 5)에서 숨는 것을 푼다.
.org 0x00280BD4
    mov r1, #0
    nop
    nop

.close
