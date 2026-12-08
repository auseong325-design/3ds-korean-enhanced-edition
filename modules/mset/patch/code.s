; 한국판 본체 설정(mset) 0004001000027000 v7168
; 근거: docs/ANALYSIS.md 2절.
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

; 기능별 묶음(관리 앱이 따로 켜고 끈다. module.json의 fragments).
OPT_NNID  equ 1               ; M1~M3: 닌텐도 네트워크 ID 설정 버튼·진입
OPT_MCOPY equ 1               ; C1~C4: microSD 관리 진입(New 3DS 계열 전용. 지역 검사 뒤의 순정 검사 0x194C24는 그대로 둔다. 관리 앱은 구형에 이 조각을 올리지 않는다)
OPT_MVS_PARENTAL equ 1       ; P1~P3: 청소년 보호 기능의 Miiverse 제한
OPT_RAKU equ 1               ; R1: 라쿠라쿠 무선 스타트
OPT_TITLE_MEDIA equ 1        ; 데이터 관리가 읽는 SMDH 한국어 이름

.if OPT_TITLE_MEDIA
.org 0x158034
    bl OpenTitleMedia
; .text 쪽 여백(0x2696B8~0x269FFF)의 맨 끝 0x200바이트. 여백 맨 앞은 Luma LayeredFS 페이로드(v13.5에서 0x2696B8~0x2697CB) 자리다.
; 2026-12-07까지는 0x269800(페이로드 끝에서 0x34바이트 뒤)에 두어, 페이로드가 커진 Luma 판에서는 덮일 수 있었다(docs/TESTING.md T64).
.org 0x269E00
.area 0x200
TITLE_ENTRY_PUSHED equ 0
TITLE_NATIVE_OPEN equ 0x1C6518
TITLE_FILE_TYPE equ 0x6E6F6369 ; icon
.include "title-media-open.s"
.endarea
.org 0x292560                  ; .rodata의 LayeredFS 경로 뒤
.area 0x880                    ; v7168 순정에서 이 전체 구간은 0으로 채워져 있다.
.include "title-media-paths.s"
.endarea
.endif

.if OPT_NNID

; M1. 맨 위 메뉴의 버튼 구성을 정하는 지역 분기(0x231760)의 한국 쪽 끝부분.
; 원래는 "top4btn"의 버튼 수를 5→4로, 레이아웃을 Top_D_02→Top_D_01로 바꿔
; ｢닌텐도 네트워크 ID 설정｣ 버튼을 없앤다. 그 부분(0x231C48~0x231C78)을 건너뛴다.
.org 0x00231C48
    b 0x00231E18

; 한국판 메뉴 초기화에서 건너뛴 명령 공간. 대상이 미국판 NNID 설정이고
; SMDH를 정상적으로 읽어 온 경우에만 M3의 약관 버전 예외를 적용한다.
.org 0x00231C4C
nnid_eula_prepare:
    ldr r12, [pc, #0x1C]       ; nnid_title_upper
    cmp r5, r12
    movne r4, #0
    mov r5, r0
    b 0x0019C060
nnid_eula:
    cmp r4, #0x0002C000
    beq 0x0019C074
    cmp r0, r5
    b 0x0019C074
nnid_title_upper:
    .word 0x00040010

; M2. 0x1D0E9C: 지역별 NNID 설정 앱 타이틀 ID를 돌려주는 함수의 한국용 리터럴.
; 한국(지역 5)은 배포된 적 없는 000400100002C200을 가리킨다.
; NS가 일본판 ID(2BF00)를 본체 지역 ID로 바꿔 버리므로(ANALYSIS 1절), NS를 건드리지 않아도 되는
; 미국판 000400100002C000을 가리키게 한다.
.org 0x001D0F18
    .word 0x0002C000

; M3. 0x19C014: "본체가 동의한 이용 약관 버전 >= 대상 앱의 약관 버전" 검사.
; 미국판 NNID 설정은 1.3을 요구하는데 한국 본체의 약관은 1.0까지라 영원히 통과하지 못하고
; "최신 버전의 이용 약관에 동의해 주십시오" 흐름으로 빠진다(실기 확인, docs/TESTING.md).
; ID 상위가 맞을 때만 r4에 하위를 남긴다. 두 바이트로 읽은 요구 버전은 r5에 옮긴다.
.org 0x0019C05C
    b nnid_eula_prepare
.org 0x0019C070
    b nnid_eula
.endif                          ; OPT_NNID

; C1~C4. microSD 관리(New 3DS 전용) 진입을 막는 지역 검사 4곳(cmp r0,#5; beq)의 분기를 없앤다.
; 타이틀 ID는 한국에서 이미 일본판 0004001020023100으로 떨어진다(0x104170).
.if OPT_MCOPY
.org 0x0023118C
    nop
.org 0x00231364
    nop
.org 0x00231648
    nop
.org 0x0023A2D8
    nop
.endif                          ; OPT_MCOPY

.if OPT_MVS_PARENTAL
; P1. 기종별 3D 항목 생략 뒤 한국에서만 Miiverse 행을 다시 건너뛰던 분기.
.org 0x00196344
    b 0x00196364
; P2. 제한 목록에서 Miiverse 한 행을 빼던 한국판 보정.
.org 0x002201D8
    nop
; P3. 저장할 기본 설정에서 Miiverse의 두 제한 비트를 지우던 분기.
.org 0x00222070
    b 0x00222080
.endif

.if OPT_RAKU
; R1. 한국판 지역 초기화에서 일본판과 같은 네트워크 화면 설정 루틴을 호출한다.
; 목록(net_new_set)과 안내 마법사(net_bln_set_nav2)에 함께 적용된다.
.org 0x0023177C
    .word raku_korean_init    ; 지역별 점프 표에서 한국 칸만 돌린다
.org 0x00231B28
    b raku_common_init       ; 중국판은 앞에서 이 자리로 순서대로 들어온다
raku_korean_init:
    bl 0x00232C7C
raku_common_init:
    bl 0x00193C70
    ldr r0, [pc, #-0x1C0]    ; 0x23197C: "user_info" 포인터
.endif

.close
