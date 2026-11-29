; 한국판 본체 설정(mset) 0004001000027000 v7168
; 근거: docs/ANALYSIS.md 2절. 실기 미검증.
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

; 기능별 묶음(관리 앱이 따로 켜고 끈다. module.json의 fragments). 모두 1이면 지금까지의 code.ips와 같다.
OPT_NNID  equ 1               ; M1~M3: 닌텐도 네트워크 ID 설정 버튼·진입
OPT_MCOPY equ 1               ; C1~C4: microSD 관리 진입(New 3DS 계열 전용. 지역 검사 뒤의 순정 검사 0x194C24는 그대로 둔다. 관리 앱은 구형에 이 조각을 올리지 않는다)

.if OPT_NNID

; M1. 맨 위 메뉴의 버튼 구성을 정하는 지역 분기(0x231760)의 한국 쪽 끝부분.
; 원래는 "top4btn"의 버튼 수를 5→4로, 레이아웃을 Top_D_02→Top_D_01로 바꿔
; ｢닌텐도 네트워크 ID 설정｣ 버튼을 없앤다. 그 부분(0x231C48~0x231C78)을 건너뛴다.
.org 0x00231C48
    b 0x00231E18

; M2. 0x1D0E9C: 지역별 NNID 설정 앱 타이틀 ID를 돌려주는 함수의 한국용 리터럴.
; 한국(지역 5)은 배포된 적 없는 000400100002C200을 가리킨다.
; NS가 일본판 ID(2BF00)를 본체 지역 ID로 바꿔 버리므로(ANALYSIS 1절), NS를 건드리지 않아도 되는
; 미국판 000400100002C000을 가리키게 한다.
.org 0x001D0F18
    .word 0x0002C000

; M3. 0x19C014: "본체가 동의한 이용 약관 버전 >= 대상 앱의 약관 버전" 검사.
; 미국판 NNID 설정은 1.3을 요구하는데 한국 본체의 약관은 1.0까지라 영원히 통과하지 못하고
; "최신 버전의 이용 약관에 동의해 주십시오" 흐름으로 빠진다(실기 확인, docs/TESTING.md).
; 버전이 낮을 때의 결과값을 0 → 1로 바꿔 항상 통과시킨다.
.org 0x0019C078
    movlo r0, #1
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

.close
