; 한국판 HOME 메뉴 000400300000A902 v15361 — 미버스 버튼
; 근거: docs/ANALYSIS.md 3절. 실기 미검증.
; 한국판 빌드에는 미버스 버튼의 터치 처리·커서 칸·실행 호출이 빠져 있어, 쓰이지 않는 미국 지역 분기 자리에 넣는다.
; 미버스는 커서 7번 칸이다: 터치·십자키로 고르고, 다시 터치하거나 A를 누르면 실행한다(일본판과 같은 흐름).
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

; 기능별 묶음. 관리 앱이 기능을 따로 켜고 끌 수 있게, 빌더가 묶음마다 하나씩만 켠 조각 IPS를 만든다
; (module.json의 fragments, k3ee/build.py build_fragments). 모두 1이면 지금까지의 code.ips와 같다.
OPT_MIIVERSE  equ 1           ; H1~H7·H10~H19: 미버스 버튼(터치·십자키·실행·배너)
OPT_GUARD     equ 1           ; H9: microSD 관리 실행 중 전원 버튼 크래시 가드
OPT_THEME     equ 1           ; T1·T2(·T3·T4): 테마·배지·마이 HOME 메뉴
OPT_MSET_BANNER equ 1        ; 정발 본체 설정 HOME 배너 선택 적용
OPT_TITLE_MEDIA equ 1        ; 해외 타이틀의 HOME 배너와 표시 이름
OPT_SAVE_SAFE equ 1           ; 0이면 H16·H17을 뺀다
OPT_BANNER    equ 1           ; 0이면 H18(위 화면의 미버스 배너·제목)을 뺀다
OPT_LAUNCH_FX equ 1           ; 0이면 H19(실행 연출의 시작 위치)를 뺀다
; 1-C 선택(아래 "1-C 준비" 절). 동굴 코드에서도 쓰므로 여기서 정한다.
OPT_BADGE_ARCADE equ 1        ; 배지 뽑기 센터 타이틀: 0 순정(한국 0004000000153700, 발매되지 않음) 1 미국 2 유럽 3 일본
                              ; 기본은 미국판: modules/badge-arcade가 미국판에 한국어를 넣는다(2026-11-28)
OPT_THEME_SHOP   equ 1        ; 테마숍 지역: 0 순정(한국은 앱 ID가 빈 문자열 → 목록 없음) 1 미국 2 유럽(영국) 3 일본
                              ; 기본은 미국: 미국판 목록·상세 자료가 닌텐도 CDN에 남아 있다(2026-11-28 확인, docs/SHOP.md 3절)
OPT_THEME_SHOP_LIST equ 0     ; 1이면 S4(판매 목록 요청의 c·l도 고른 지역으로). 실기 T15 3차에서 004-1104가 004-6001로 바뀌었을 뿐
                              ; 목록은 안 나와 기본은 끈다(다음 단계인 e숍 계정 확인에서 막히는 것으로 봄)

.if OPT_MSET_BANNER
.include "mset-banner-target.s"
; HOME의 배너 열기만 가로챈다. 다른 타이틀 또는 SD 파일 누락은 순정 ExeFS를 연다.
.org 0x161E70
    bl OpenMsetBanner

; .text 끝 여백(0x304E74~0x304FFF)은 Luma LayeredFS가 앞 0x114바이트를 쓰고 남는 자리가 0x78뿐이라
; (2026-12-04까지 0x304F94에 두어 틈이 0xC였다) 쓰지 않는다. 지역 분기 FUN_002254CC의 중국 본체 분기
; (0x225990~0x225AD3, 표 0x2254F8에서만 들어온다)는 한국 본체에서 실행되지 않으므로 그 자리에 둔다.
.org 0x2254F8
    .word 0x00225E88            ; 지역 4(중국) → "없음"으로(H15의 미국 분기와 같은 처리)
.org 0x225990
.area 0x70
OpenMsetBanner:
    ldr r12, [sp, #4]
    ldr r12, [r12]
    cmp r12, #MSET_BANNER_LOW
    bne OpenStockBanner
    ldr r12, [sp, #4]
    ldr r12, [r12, #4]
    eor r12, r12, #MSET_BANNER_TYPE
    cmp r12, #MSET_BANNER_SUBTYPE
    bne OpenStockBanner
    push {r0-r6,lr}
    sub sp, sp, #32
    ldr r5, =MsetBannerPaths
    ldmia r5!, {r2-r4,r12}
    stmia sp, {r2-r4,r12}
    add r12, sp, #16
    ldmia r5, {r2-r4,r6}
    stmia r12, {r2-r4,r6}
    mov r2, #0
    mov r3, #9                 ; ARCHIVE_SDMC
    bl 0x228424
    add sp, sp, #32
    tst r0, #0x80000000
    addpl sp, sp, #4
    poppl {r1-r6,pc}
    pop {r0-r6,lr}
OpenStockBanner:
    b 0x228424
.pool
.endarea

; 사용하지 않는 .rodata 정렬 패딩. LayeredFS 경로의 0x328564~0x32858A와 분리한다.
; 0x328660부터는 해외 타이틀 표(OPT_TITLE_MEDIA)의 자리다. 경로가 길어져 넘으면 빌드가 멈춘다.
.org 0x328600
.area 0x60
MsetBannerPaths:
    .word 1, EmptyArchivePath, 1, 3
    .word MsetBannerPath, MsetBannerPathEnd - MsetBannerPath, 1, 0
EmptyArchivePath:
    .byte 0
MsetBannerPath:
    .incbin "mset-banner-path.bin"
MsetBannerPathEnd:
.endarea
.endif

.if OPT_TITLE_MEDIA
; 유럽판 타이틀 ID 표에는 지역 2로만 들어온다. 한국판에서는 이 분기를 비운다.
.org 0x2254F0
    .word 0x225E88
.org 0x22580C
.area 0x184
TITLE_ENTRY_PUSHED equ 1
TITLE_NATIVE_OPEN equ 0x228424
TITLE_NATIVE_RESUME equ 0x22842C
TITLE_FILE_TYPE equ 0x6E6E6162 ; bann
.include "title-media-open.s"

UpdateHomeSmdh:
    cmp r6, #0
    beq HomeSmdhContinue
    push {r0-r3,r12,lr}
    ldr r0, [r6]
    ldr r1, =0x48444D53        ; 이미 캐시에서 복사했거나 순정으로 다시 읽은 SMDH
    cmp r0, r1
    addeq r0, r6, #0xE00
    addeq r0, r0, #8
    ldreq r1, [r4, #8]
    ldreq r2, [r4, #12]
    bleq WriteKnownTitle
    pop {r0-r3,r12,lr}
HomeSmdhContinue:
    add r5, sp, #0x10         ; 밀려난 순정 표시 객체 인수
    bx lr
.pool
.include "title-media-name.s"
.endarea
.org 0x228428
    b OpenTitleMedia
.org 0x2206B0
    bl UpdateHomeSmdh
; 본체 설정 배너 경로(0x328600~0x32865F) 뒤의 .rodata 패딩. .rodata는 0x329000에서 끝나고 그 뒤는 HOME 메뉴의 변수(.data)다:
; 한도를 0x329000까지로 두어, 표가 커져 변수 구획을 덮게 되면 빌드가 멈추게 한다(2026-12-04: 한도가 0x329080까지라
; 표의 끝 0x1A바이트가 .data 첫머리를 덮고 있었다). 중국 본체 분기 0x225990~0x2259FF는 본체 설정 배너 코드가, 0x225A00~0x225AD3은 비어 있다.
.org 0x328660
.area 0x9A0
.include "title-media-paths.s"
.include "title-media-names.s"
.endarea
.endif

.if OPT_MIIVERSE
; H1. 위쪽 막대의 MvsToggle 애니메이션: 지역이 한국이어도 아이콘을 보이게 한다.
.org 0x002B12F4
    moveq r1, #1
; H1b. 새 알림 창(news_LZ.bin의 DlgN_Base_D_00)의 MvsToggle도 같은 프레임으로 맞춘다. 이 창의 화살표(P_Pnt_00)·그림자·
; N_CPos_News_00은 프레임 1에서 x가 24 옮겨 가 미버스가 있는 위쪽 막대의 알림 아이콘을 가리킨다. 한국 지역이면 프레임 0이라
; H1만 넣으면 화살표가 알림 아이콘 옆을 가리켰다(2026-12-06 촬영 중 발견, 소유자 지적). 지역이 한국이 아니면 원래 1이다.
.org 0x002BB1C0
    moveq r1, #1
; H20. 빈 칸을 골랐을 때 위 화면에 도는 다섯 큐브(3D/BannerDef_LZ.bin, 로더 FUN_001F9144). 순정 코드는 지역이 한국이면
; 재질 애니메이션 BannerDef_KR(mt_00의 Constant5 알파 0·Constant0 회색 → 집 모양 큐브)을, 다른 지역이면 BannerDef(알파 1·녹색 →
; 미버스 큐브)를 고른다. 모델 파일은 일본판과 바이트가 같고, 이 분기는 일본판(0x1F9408)에도 똑같이 있다. 비교 값을 없는 지역 번호로
; 바꿔 한국도 다른 지역과 같은 큐브가 돌게 한다(2026-12-19 제보: 아래 막대에는 미버스가 있는데 위 화면에는 집 큐브가 돈다).
.org 0x001F9230
    cmp r0, #0xFF               ; 원본: cmp r0, #5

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
.endif                          ; OPT_MIIVERSE (동굴까지)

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
.if OPT_MIIVERSE && OPT_SAVE_SAFE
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
.if OPT_GUARD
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
.endif                          ; OPT_GUARD

; ── 테마·배지·마이 HOME 메뉴: 순정(일·미·유럽판) 동작을 기준으로 직접 만든 것 ──
; 이 기능들의 코드는 한국판에도 모두 있고 지역 검사로만 꺼져 있다(docs/ANALYSIS.md 3절). 한국을 다른 지역처럼 다루게 한다.
; 검사를 없애지 않고 순정 구조를 남긴 채 한국 칸만 더한다.
OPT_STOCK_BADGE equ 1       ; 1: 배지 데이터의 NNID 검사를 순정 그대로 둔다(PNID 연결 필요). 0: 검사를 건너뛴다
.if OPT_THEME

; T1. 테마 extdata ID(0x220944). 순정: JPN 0x2CC, USA 0x2CD, EUR 0x2CE, 그 밖의 지역 0(테마 없음).
; 한국(지역 5)에 0x2CF를 더한다 — 다른 지역 값은 그대로다. 0x2CF는 기존 한국판 사용자의 테마 데이터가 이미 있는 자리다(소유자 SD에서 확인).
.org 0x00220944
    push {r4, r5, r6, lr}
    bl 0x002320BC           ; 지역
    mov r1, #0
    cmp r0, #2
    addls r0, r0, #0x2CC    ; 0~2 → 0x2CC~0x2CE (순정과 같음)
    popls {r4, r5, r6, pc}
    cmp r0, #5
    moveq r0, #0x2C0
    orreq r0, r0, #0x0F     ; 한국 → 0x2CF
    movne r0, #0            ; 그 밖 → 0 (순정과 같음)
    pop {r4, r5, r6, pc}
.if . > 0x00220994
    .error "T1이 원래 함수 크기를 넘는다"
.endif

; T2. 왼쪽 위 메뉴의 테마 관련 버튼(테마 변경, 마이 HOME 메뉴) 표시 스위치(0x280BD4).
; 순정 코드는 "지역 == 5이면 숨김"이다. 비교 값을 없는 지역 번호로 바꿔 한국도 다른 지역처럼 보이게 한다.
.org 0x00280BD4
    cmp r5, #0xFF

; 배지 버튼(0x280C14)은 순정 그대로 둔다: 일본은 항상, 그 밖의 지역(한국 포함)은 배지 데이터가 있을 때만 보인다.

.if OPT_STOCK_BADGE == 0
; T3·T4. 배지 데이터의 NNID(PrincipalId) 검사를 건너뛴다. 순정에서는 NNID가 연결돼 있어야 배지를 쓸 수 있다.
.org 0x0026F528
    mov r0, #0
    pop {r4-r6, pc}
.org 0x0026F574
    b 0x0026F594
.endif
.endif                          ; OPT_THEME

; ── 1-C 준비. 근거: docs/SHOP.md. 선택 값(OPT_BADGE_ARCADE·OPT_THEME_SHOP)은 파일 맨 위에서 정한다. 실기 미검증 ──

.if OPT_BADGE_ARCADE
; B1. FUN_00200AA0(지역 → 배지 뽑기 센터 타이틀 ID)의 한국 칸 리터럴. 높은 32비트(0x00040000)는 함수가 따로 넣는다.
; 일본 0x134600, 미국 0x153500, 유럽 0x153600, (호주 없음), 중국 0x153800, 한국 0x153700, 대만 0x153900.
.org 0x00200B24
  .if OPT_BADGE_ARCADE == 1
    .include "badge-target.s"
    .word BADGE_USA_LOW

; B1의 지역 분기를 같은 함수 안의 원래 리터럴 표 조회로 줄여 B2 자리를 확보한다.
; 3(호주)과 범위 밖은 0, 4~6은 호주 칸이 없는 표에서 하나 앞 칸이다.
.org 0x00200AA0
.area 0x74
    push {r4, lr}
    bl 0x002320BC
    cmp r0, #7
    movhs r0, #3
    cmp r0, #3
    subhi r0, r0, #1
    adr r1, BadgeRegions
    ldrne r0, [r1, r0, lsl #2]
    moveq r0, #0
    movne r1, #BADGE_USA_BASE
    moveq r1, #0
    pop {r4, pc}

; B2. 캐시 조회 뒤 HOME의 실행 정보에 약관 판을 옮길 때만 미국판 1.3을 1.0으로 맞춘다.
; 동의 필요 플래그 검사·본체 동의 기록·SMDH는 그대로 둔다. 복귀 직후 cmp가 플래그를 갱신한다.
BadgeAgreement:
    ldrh r0, [r5, #0x2C]
    push {r1, r12}
    sub r12, r0, #0x100
    cmp r12, #3
    bne BadgeAgreementDone
    ldr r12, [r4, #8]
    ldr r1, [BadgeRegions+4]
    cmp r12, r1
    bne BadgeAgreementDone
    ldr r12, [r4, #12]
    cmp r12, #BADGE_USA_BASE
    ldrne r1, =BADGE_USA_UPDATE
    cmpne r12, r1
    moveq r0, #0x100
BadgeAgreementDone:
    pop {r1, r12}
    b 0x002207A4
    .pool
.endarea
.org 0x00200B14
BadgeRegions:
    .org 0x00200B18
    .word BADGE_USA_LOW
.org 0x002207A0
    b BadgeAgreement
  .elseif OPT_BADGE_ARCADE == 2
    .word 0x00153600
  .else
    .word 0x00134600
  .endif
.endif

.if OPT_THEME_SHOP
; 테마숍은 한 지역의 자료 묶음(앱 ID·프로그램 ID·국가·언어)이 서로 맞아야 한다. 한국 본체는 앱 ID가 비어 있고,
; 프로그램 ID는 일본 칸을 쓰며, 국가·언어는 KR·ko라서 어느 지역 자료와도 맞지 않는다. 넷을 고른 지역으로 맞춘다.
; S1. SpotPass(BOSS) 작업 thmtop·thmlist·thmdtls·thmnews를 등록하는 세 함수에서 "일·미·유럽이 아닌 지역"의
; 앱 ID 리터럴(빈 문자열 0x314AEC)을 고른 지역의 문자열로 바꾼다. 주소 형식은
; https://npdl.cdn.nintendowifi.net/p01/nsa/<앱 ID>/<작업>/<국가>/<언어>/... 이다.
THEME_APP_ID equ 0x00314AB0 + (OPT_THEME_SHOP == 1) * 0x14 + (OPT_THEME_SHOP == 2) * 0x28
.org 0x001FB6F8
    .word THEME_APP_ID
.org 0x00244740
    .word THEME_APP_ID
.org 0x00244A80
    .word THEME_APP_ID
; S2. 테마숍 프로그램 ID(FUN_001FB8AC: 일본 0x000400100002CC00, 미국 …2CD00, 유럽 …2CE00)의 지역 분기표 한국(5) 칸.
; 순정은 일본 칸이다. SpotPass 자료 머리의 프로그램 ID가 고른 지역 것이므로 맞춘다. 부르는 곳 28곳은 모두 테마숍 SpotPass·알림 처리다.
.org 0x001FB8DC
    .word 0x001FB8E4 + (OPT_THEME_SHOP == 1) * 8 + (OPT_THEME_SHOP == 2) * 0x10
; S3. 주소를 만드는 FUN_001FB320 안에서만 국가·언어 칸을 고른 지역 값으로 바꾼다. 문자열은 순정 표에서 그대로 꺼낸다:
; 국가 = FUN_001FD24C(국가 번호, 표 0x32E9F4), 언어 = FUN_00216334(언어 번호, 표 0x32ECE4). 그 앞에서 번호를 읽던 명령을 고정 번호로 바꾼다.
; 국가 번호 1 JP, 49 US, 110 GB. 언어 번호 0 ja, 1 en. 이 함수 밖(본체 설정·e숍 등)의 국가·언어는 그대로 KR·ko다.
  .if OPT_THEME_SHOP == 1
TS_COUNTRY equ 49
TS_LANG    equ 1
  .elseif OPT_THEME_SHOP == 2
TS_COUNTRY equ 110
TS_LANG    equ 1
  .else
TS_COUNTRY equ 1
TS_LANG    equ 0
  .endif
.org 0x001FB370                 ; thmdtls 언어: 원본 bl FUN_0021DD2C(본체 언어 → 언어 번호)
    mov r0, #TS_LANG
.org 0x001FB380                 ; thmdtls 국가: 원본 ldrh r0, [r0](본체 국가 번호)
    mov r0, #TS_COUNTRY
.org 0x001FB41C                 ; thmnews 언어
    mov r0, #TS_LANG
.org 0x001FB48C                 ; thmtop 국가(있는지 확인용)
    mov r0, #TS_COUNTRY
.org 0x001FB4A8                 ; thmtop 언어(있는지 확인용)
    mov r0, #TS_LANG
.org 0x001FB4C4                 ; thmtop 언어
    mov r0, #TS_LANG
.org 0x001FB4D8                 ; thmtop 국가
    mov r0, #TS_COUNTRY
.org 0x001FB558                 ; thmlist 언어
    mov r0, #TS_LANG
.org 0x001FB570                 ; thmlist 국가
    mov r0, #TS_COUNTRY
; S4. 판매 목록(가격 포함) 요청 https://npfl.c.app.nintendowifi.net/p01/filelist/<앱 ID>/thmdtls?c=..&l=..&a3=..의 국가·언어.
; 이 주소는 FUN_00171F34가 "%s%s/%s"(기준 주소, 앱 ID, "thmdtls")로 만들고, 질의값 c·l은 BOSS 모듈이 본체 설정(KR·ko)으로 붙인다.
; 작업 설정 바이트(FUN_0016E4A0, 값 7)의 비트 0·1이 c·l이다(BOSS 0x1214F2 → 0x110156·0x11018C). 그래서
;  (1) FUN_00171F34를 부르는 두 곳(테마숍 전용)이 넘기는 작업 이름을 "thmdtls?c=US&l=en"으로 바꾸고
;  (2) 비트 0·1을 끈다(7 → 4). 주소에 '?'가 있으면 BOSS는 남은 a1~a3을 '&'로 잇는다(BOSS 0x1100AA strchr).
; 새 문자열은 한국 본체에서 쓰이지 않는 다른 지역 앱 ID 칸(20바이트)에 쓴다: 미국·일본 선택이면 유럽 칸, 유럽 선택이면 일본 칸.
; 그 칸을 가리키는 리터럴은 두 함수에 이미 있다(지역 분기의 그 지역 칸 — 한국은 지역 5라 그 분기를 타지 않는다).
.if OPT_THEME_SHOP_LIST
TS_QUERY_SLOT equ 0x00314AD8 - (OPT_THEME_SHOP == 2) * 0x28
TS_QUERY_POOL1 equ 0x00244744 - (OPT_THEME_SHOP == 2) * 0x0C
TS_QUERY_POOL2 equ 0x00244A84 - (OPT_THEME_SHOP == 2) * 0x0C
.org TS_QUERY_SLOT
  .if OPT_THEME_SHOP == 1
    .ascii "thmdtls?c=US&l=en"
  .elseif OPT_THEME_SHOP == 2
    .ascii "thmdtls?c=GB&l=en"
  .else
    .ascii "thmdtls?c=JP&l=ja"
  .endif
    .byte 0
.if . > TS_QUERY_SLOT + 0x14
    .error "S4 문자열이 앱 ID 칸(20바이트)을 넘는다"
.endif
.org 0x002445AC                 ; 원본: ldr r2, =0x314907 ("thmdtls")
    ldr r2, [TS_QUERY_POOL1]
.org 0x002448C4                 ; 원본: ldr r2, =0x314907 (같은 리터럴을 0x2449D4가 작업 이름으로도 쓰므로 리터럴은 두고 명령만 바꾼다)
    ldr r2, [TS_QUERY_POOL2]
.org 0x001722C8                 ; FUN_00171F34 안, 원본: mov r1, #7 → FUN_0016E4A0(작업 설정, 질의 플래그)
    mov r1, #4
.endif
.endif

.close
