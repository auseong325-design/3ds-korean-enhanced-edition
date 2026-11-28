// HOME 메뉴 배지 파일 형식(3dbrew "Home Menu badge SD ExtData" 문서 기준). extdata 0x14D1의 두 파일.
#pragma once
#include <3ds.h>

#define BADGE_EXTDATA_ID   0x14D1
#define BADGE_DATA_SIZE    0xF4DF80     // BadgeData.dat: 이름·그림
#define BADGE_MNG_SIZE     0xD4A8       // BadgeMngFile.dat: 개수·NNID·항목·배치

// BadgeData.dat 위치
#define BD_SET_TITLES      0x0          // 100 세트 × 16 언어 × 0x8A (UTF-16)
#define BD_BADGE_TITLES    0x35E80      // 1000 배지 × 16 언어 × 0x8A
#define BD_SET_ICONS       0x250F80     // 100 × 0x2000 (RGB565 64x64, 타일)
#define BD_BADGE_ICONS     0x318F80     // 1000 × 0x2800 (RGB565 64x64 + A4 64x64)
#define BD_BADGE_SMALL     0xCDCF80     // 1000 × 0xA00 (RGB565 32x32 + A4 32x32)
#define BD_TITLE_SIZE      0x8A

// BadgeMngFile.dat 위치
#define BM_SET_COUNT       0x4
#define BM_UNIQUE_COUNT    0x8
#define BM_PLACED_COUNT    0xC
#define BM_SELECTED_SET    0x10
#define BM_SELECTED_COLUMN 0x14
#define BM_TOTAL_COUNT     0x18
#define BM_PRINCIPAL_ID    0x1C         // HOME 메뉴가 act의 PrincipalId와 비교한다(다르면 배지를 못 씀)
#define BM_USED_BADGES     0x358        // 1000비트
#define BM_USED_SETS       0x3D8        // 100비트
#define BM_BADGE_INFO      0x3E8        // 1000 × 0x28
#define BM_SET_INFO        0xA028       // 100 × 0x30
#define BM_LAYOUT          0xB2E8       // 360 × 0x18

Result badge_make_test_set(u8 *data, u8 *mng, u32 principal_id);
void badge_set_principal(u8 *mng, u32 principal_id);
u32 badge_principal(const u8 *mng);
u32 badge_count(const u8 *mng);
