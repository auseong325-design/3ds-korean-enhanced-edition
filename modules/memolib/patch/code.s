; 미버스 손글씨 입력 애플릿(memolib) 000400300000F602 v3072
; 근거: docs/TESTING.md T9. 실기 미검증.
; 이 애플릿에서는 Luma의 LayeredFS가 동작하지 않는다(아카이브 마운트 함수 패턴을 못 찾아 로더가 멈춘다).
; 그래서 한국어 문자열 파일을 코드 끝 패딩에 넣고, 해석 함수에 그 주소를 넘긴다.
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

; L1. 한국(지역 5 또는 언어 7)이면 rom:/mes/KR_Hangeul/memo3ds.msbt를 여는데 RomFS에 없어 오류로 끝난다.
; 길이가 같은 US_English로 바꿔 파일 열기·읽기가 성공하게 한다(읽은 내용은 L2에서 쓰지 않는다).
.org 0x001037C8
    .dh 'U','S','_','E','n','g','l','i','s','h'   ; UTF-16 10글자. 원래 문자열의 끝 NUL은 그대로 남는다

; L2. 읽은 버퍼를 MSBT 해석 함수(0x109330)에 넘기는 자리. 대신 코드에 넣은 한국어 MSBT의 주소를 넘긴다.
; 해석 함수는 버퍼를 읽기만 하고(포인터만 저장) 쓰지 않으므로 읽기 전용 코드 영역에 둬도 된다.
; 읽은 버퍼 자체([r6,#4])는 그대로 남아 원래대로 해제된다.
.org 0x00103770
    bl kr_msbt_addr          ; 원래: ldr r0, [r6, #4]

; 코드 끝 패딩 0x156A0C~0x156FFF(1524바이트, 원래 전부 0). romfs 폴더가 없으므로 Luma가 쓰지 않는다.
.org 0x00156A10
kr_msbt_addr:
    add r0, pc, #(kr_msbt - (. + 8))
    bx lr
.align 16
kr_msbt:
    .incbin "memo3ds_kr.msbt"
kr_msbt_end:
.if kr_msbt_end > 0x00157000
    .error "한국어 MSBT가 코드 끝 패딩을 넘는다"
.endif

.close
