; e숍 애플릿(mint) 한국판 000400300000E302 v22530
; 근거: docs/TESTING.md T69. 실기 미검증.
; 한국판 mint.msbt는 닌텐도 네트워크 ID 화면의 문구가 비어 있다(410개 중 203개가 빈 문구. 한국에는 NNID가 없었다).
; PNID로 미버스에 들어갈 때 이 애플릿이 비밀번호를 묻는데 ｢잊어버렸을 때｣ 버튼과 안내 글이 비어 보인다(실기, 2026-12-07).
; Luma의 LayeredFS는 이 애플릿에 걸리지 않는다(아카이브 마운트 함수의 꼴이 달라 진입점을 못 찾는다) → RomFS 파일을 바꾸지 않고,
; 문구 찾기에서 빈 문구가 나오면 코드에 넣은 한국어(modules/mint/strings/mint.json, k3ee/mint_text.py)를 돌려준다.
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

; M1. 레이블로 문구를 찾는 함수(0x186A84: r0 = 레이블 → UTF-16 문구 또는 0)의 끝 꼬리 호출.
; 순정: `b 0x1221F4`(메시지 객체, 레이블). 0x1221F4를 부르는 곳은 여기 하나뿐이다(시험이 확인한다).
.org 0x00186A90
    b MintTextLookup

; .text 끝 여백 0x2018A8~0x201FFF(0x758바이트, 원래 전부 0). LayeredFS가 걸리지 않는 타이틀이라 Luma가 이 여백을 쓰지 않는다.
.org 0x002018B0
.area 0x00202000 - 0x002018B0
MintTextLookup:
    push {r4-r6, lr}
    mov r4, r1                      ; 레이블(ASCII)
    bl 0x001221F4                   ; 순정 찾기: r0 = 문구 또는 0
    cmp r0, #0
    beq MintTextSearch
    ldrh r1, [r0]
    cmp r1, #0
    bne MintTextDone                ; 정발 문구가 있으면 그대로 쓴다
MintTextSearch:
    mov r5, r0                      ; 표에 없으면 돌려줄 순정 결과
    cmp r4, #0
    beq MintTextNotFound
    add r6, pc, #(MintTextTable - (. + 8))
MintTextNext:
    ldr r2, [r6], #8                ; 표 항목: 레이블, 문구
    cmp r2, #0
    beq MintTextNotFound
    mov r3, r4
MintTextCompare:
    ldrb r0, [r2], #1
    ldrb r1, [r3], #1
    cmp r0, r1
    bne MintTextNext
    cmp r0, #0
    bne MintTextCompare
    ldr r0, [r6, #-4]               ; 같은 레이블: 코드에 넣은 한국어
    b MintTextDone
MintTextNotFound:
    mov r0, r5
MintTextDone:
    pop {r4-r6, pc}

.include "mint-table.s"
.endarea

; .rodata 끝 여백 0x21281C~0x212FFF(0x7E4바이트, 원래 전부 0). 문구는 읽기만 한다.
.org 0x00212820
.area 0x00213000 - 0x00212820
.include "mint-texts.s"
.endarea

.close
