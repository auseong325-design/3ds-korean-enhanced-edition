; 일본판 v5200 SDK의 아카이브 등록 함수(0x2B80F4).
; Luma의 레지스터 패턴을 만족시키고 바로 순정 값으로 복구한다.
.3ds
.open "code.bin", "patched_code.bin", 0x100000
.org 0x2B815C
    orr r7, lr, r7             ; 다음 비교에서 사용할 주소 상단을 r7에 보관
    cmp r0, #8
    orr r12, r1, r12, lsl #8
    orr lr, r0, r1, asr #31   ; Luma가 인식하는 명령열
    b RestoreArchiveRegister

; 미국판 실기에서 확인한 대화 그림 모델 확인을 같은 순정 분기가 있는 일본판에도 둔다.
.org 0x247AA4
    b CheckTalkPictureModel

; 한국 본체 글꼴(cbf_ko-Hang-KR)에 없는 한자로 그리는 날짜·가격 서식을 한글로 바꾼다(2026-12-07 점검: ｢12?31?｣·｢90?｣로 나옴).
; 날짜: 서식 함수 0x2568A8이 일본 지역에서 쓰는 UTF-16 문자열. 쓰는 곳은 머리를 가리키는 ADR 둘뿐이다(0x256900 → 0x256BDC,
; 0x256930 → 0x256BE8). 각 문자열 뒤 4바이트 맞춤 여백(널 2바이트)까지 쓰면 띄어쓰기 하나가 들어간다. 다음 문자열(｢US｣ 0x256BF8)은 그대로다.
.org 0x256BDC
    .halfword 0x0078, 0xC6D4, 0x0020, 0x0078, 0xC77C, 0x0000                    ; "x월 x일" (순정 "x月x日")
.org 0x256BE8
    .halfword 0x0025, 0x0064, 0xC6D4, 0x0020, 0x0025, 0x0064, 0xC77C, 0x0000    ; "%d월 %d일" (순정 "%d月%d日")
; 가격: 통화 표(0x3D85C4)의 일본 엔 기호. 통화를 찾는 열쇠는 옆의 ｢JPY｣ 문자열이라 기호만 바꾼다.
.org 0x422934
    .halfword 0xC5D4                                                             ; "엔" (순정 "円")

; 추가 코드의 자리: 순정에서 어디서도 부르지 않는 함수 FUN_00153BC0(0x153BC0~0x1540D3)의 본문. 미국판 v5136과 같은 함수·같은 자리다
; (근거는 modules/badge-arcade/patch/code.s와 docs/SHOP.md ｢코드 자리｣). 2026-12-07까지는 코드 끝 여백 0x3D7C60·0x3D7C70에 두었는데,
; 그 여백은 Luma LayeredFS와 사용자가 따로 설치하는 BadgeCade의 게임 패치가 쓰는 자리라 옮겼다(docs/TESTING.md T63).
DeadFunc equ 0x153BC0
DeadFuncEnd equ 0x1540D4
.org DeadFunc
    bx lr                      ; 혹시 불려도 아무것도 하지 않고 돌아간다(원래 함수 머리 자리)
RestoreArchiveRegister:
    orr lr, r7, r1, asr #31
    blt 0x2B8144
    b 0x2B8170

CheckTalkPictureModel:
    cmp r8, #0
    beq 0x247B24
    ldr r0, [r8, #0x38]
    cmp r0, #0
    beq 0x247B24
    b 0x247AA8
.if . > DeadFuncEnd
    .error "추가 코드가 빈 함수 자리를 넘는다"
.endif
.close
