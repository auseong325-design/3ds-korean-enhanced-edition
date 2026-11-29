; 배지 뽑기 센터 미국판 업데이트 0004000E00153500 v5136(프로그램 0004000000153500) — 한국 본체에서 미국 자료 + 한국어 문구
; 근거: docs/SHOP.md 2절.
;
; 2026-11-28 실기(T13 1차): 앞 판(A1: FUN_002572B8의 "그 밖 지역 → 0"을 2로)은 효과가 없었다. 앱 초기화 FUN_0033B460이
; 본체 지역(cfg, FUN_0012D338)이 일·미·유럽이 아니면 시스템 정보 객체의 지역(+0x11)을 0(일본), 언어(+0x12)를 0으로 바꿔 넣으므로
; 그 뒤의 함수들은 한국을 일본으로만 본다. 그래서 한국 본체는 일본 자료(바ッジとれ～るセンター, 일본어)로 실행됐다.
.3ds
.open "code.bin", "patched_code.bin", 0x00100000

; A1. 초기화(FUN_0033B460)의 지역 분기. 순정: 0 일본(언어 0만), 1 미국(언어 1만), 2 유럽(언어 1~5), 그 밖 → 지역 0·언어 0.
; 한국(5)이면 지역을 1(미국)로 바꾸고 미국 분기(언어 → 1 영어)로 보낸다. 그러면 자료(region_USA, boss_USA, 날짜 형식 등)가
; 미국판이 된다. 다른 지역 본체(중국·대만 포함)의 동작은 그대로다.
.org 0x0033B498
    b kr_region                 ; 원본: cmp r1, #1 (다음 줄 beq 0x33B4B8은 이제 닿지 않는다)

; A2. 언어 코드(FUN_0025E1AC, 'message/%s/%s/'·'message/rom/%s/LayoutMsg.sarc'를 만드는 두 곳이 쓴다).
; 본체 지역(cfg)이 한국이면 "KRko"를 돌려준다. 객체의 지역 칸은 A1로 1이 되므로 cfg를 직접 묻는다.
; KRko는 업데이트·본편 RomFS 어디에도 없는 폴더라서 Luma LayeredFS가 SD의 message/rom/KRko/, message/boss_USA/KRko/(한국어)를 읽는다.
.org 0x0025E1AC
    b kr_lang                   ; 원본: mov r1, r0

; A3. 이용 약관 판 검사(FUN_002AE1D4: 본체가 동의한 판 < 앱 SMDH의 판이면 0). 한국 본체의 약관 판 번호는 미국판 앱이 바라는
; 판보다 낮아, 실행할 때마다 약관 동의 화면이 다시 나오고 접속 전에 에러 003-4199(실제 통신 실패가 아님)로 끝난다(T13 6차 실기).
; 미국판 NNID 설정의 N1(0x135DE4)과 같은 함수·같은 고침이다.
.org 0x002AE240
    movlo r0, #1                ; 원본: movlo r0, #0

; 코드 끝 여백(0x3D799C~0x3D7FFF)의 뒤쪽. 앞쪽은 Luma LayeredFS가 쓴다.
.org 0x003D7F80
kr_region:                      ; FUN_0033B460 안: r1 = 지역, r0 = 언어, r2 = 0, r4 = 객체, r5 = 1
    cmp r1, #1
    beq 0x0033B4B8              ; 미국: 원래 분기
    cmp r1, #5
    streqb r5, [r4, #0x11]      ; 한국 → 지역 1(미국)
    beq 0x0033B4B8              ; 미국 분기: 언어가 1이 아니면 1로
    b 0x0033B4A0                ; 원래 흐름(cmp r1, #2: 유럽, 그 밖 → 일본)
.if . > 0x003D7FC0
    .error "kr_region이 kr_lang 자리를 넘는다"
.endif

.org 0x003D7FC0
kr_lang:                        ; r0 = 시스템 정보 객체
    push {r0, lr}
    bl 0x0012D338               ; 본체 지역(cfg:u GetRegion)
    cmp r0, #5
    pop {r0, lr}                ; 플래그는 그대로
    addeq r0, pc, #(krko - . - 8)
    bxeq lr
    mov r1, r0                  ; 밀어낸 원래 명령
    b 0x0025E1B0
krko:
    .ascii "KRko"
    .byte 0
.if . > 0x003D8000
    .error "코드 끝 여백을 넘는다"
.endif

.close
