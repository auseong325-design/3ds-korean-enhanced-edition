// 시험용 배지 세트 만들기. 숫자가 그려진 색깔 동그라미 배지 6개와 세트 1개를 빈 배지 파일에 넣는다.
#include <string.h>
#include "badge.h"

#define TEST_COUNT 6
#define TEST_SET_ID 0x6B330001u          // 이 도구가 쓰는 세트 ID(임의 값)
#define TEST_BADGE_ID_BASE 0x6B330100u

static void put32(u8 *p, u32 v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }
static void put16(u8 *p, u16 v) { p[0] = v; p[1] = v >> 8; }
static u32 get32(const u8 *p) { return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24; }

// 3DS 텍스처 타일(8x8, Z 순서) 안의 화소 번호
static u32 tiled_index(int x, int y, int width)
{
    static const u8 morton[64] = {
        0, 1, 4, 5, 16, 17, 20, 21, 2, 3, 6, 7, 18, 19, 22, 23, 8, 9, 12, 13, 24, 25, 28, 29, 10, 11, 14, 15, 26, 27, 30, 31,
        32, 33, 36, 37, 48, 49, 52, 53, 34, 35, 38, 39, 50, 51, 54, 55, 40, 41, 44, 45, 56, 57, 60, 61, 42, 43, 46, 47, 58, 59, 62, 63};
    u32 tile = (y / 8) * (width / 8) + x / 8;
    return tile * 64 + morton[(y % 8) * 8 + (x % 8)];
}

// 5x7 숫자 글꼴(1~6)
static const u8 digits[7][7] = {
    {0}, {0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E}, {0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F},
    {0x1F, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0E}, {0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02},
    {0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E}, {0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E}};

static const u16 colors[TEST_COUNT] = {0xF800, 0xFD20, 0xFFE0, 0x07E0, 0x001F, 0x781F};   // RGB565

// 크기 size의 배지 그림(RGB565 + A4)을 rgb, alpha에 쓴다. 동그라미 + 흰 숫자.
static void draw_badge(u8 *rgb, u8 *alpha, int size, int n, bool with_alpha)
{
    float r = size / 2.0f - 1, c = size / 2.0f - 0.5f;
    int scale = size / 12;
    if (scale < 1)
        scale = 1;
    int gx = size / 2 - 5 * scale / 2, gy = size / 2 - 7 * scale / 2;
    for (int y = 0; y < size; y++)
        for (int x = 0; x < size; x++) {
            float dx = x - c, dy = y - c, d2 = dx * dx + dy * dy;
            bool inside = d2 <= r * r;
            bool rim = inside && d2 >= (r - size / 16.0f) * (r - size / 16.0f);
            u16 color = rim ? 0x0000 : colors[n % TEST_COUNT];
            int fx = (x - gx) / scale, fy = (y - gy) / scale;
            if (x >= gx && y >= gy && fx < 5 && fy < 7 && (digits[n % 7 ? n % 7 : 1][fy] >> (4 - fx) & 1))
                color = 0xFFFF;
            u32 i = tiled_index(x, y, size);
            put16(rgb + i * 2, inside ? color : 0xFFFF);
            if (with_alpha) {
                u8 a = inside ? 15 : 0;
                if (i & 1)
                    alpha[i / 2] = (alpha[i / 2] & 0x0F) | a << 4;
                else
                    alpha[i / 2] = (alpha[i / 2] & 0xF0) | a;
            }
        }
}

static void put_title(u8 *dest, const char *utf8)
{
    // 짧은 한글·ASCII만 쓰므로 간단한 UTF-8 → UTF-16 변환
    u16 out[BD_TITLE_SIZE / 2] = {0};
    int n = 0;
    for (const u8 *s = (const u8 *)utf8; *s && n < BD_TITLE_SIZE / 2 - 1;) {
        u32 cp;
        if (*s < 0x80) cp = *s++;
        else if ((*s & 0xE0) == 0xC0) { cp = (s[0] & 0x1F) << 6 | (s[1] & 0x3F); s += 2; }
        else { cp = (s[0] & 0x0F) << 12 | (s[1] & 0x3F) << 6 | (s[2] & 0x3F); s += 3; }
        out[n++] = cp;
    }
    for (int lang = 0; lang < 16; lang++)
        memcpy(dest + lang * BD_TITLE_SIZE, out, BD_TITLE_SIZE);
}

u32 badge_principal(const u8 *mng) { return get32(mng + BM_PRINCIPAL_ID); }
u32 badge_count(const u8 *mng) { return get32(mng + BM_UNIQUE_COUNT); }
void badge_set_principal(u8 *mng, u32 principal_id) { put32(mng + BM_PRINCIPAL_ID, principal_id); }

// data·mng는 빈(0) 파일이어야 한다. 배치 칸(BM_LAYOUT)은 HOME 메뉴가 만든 빈 파일 그대로 둔다.
Result badge_make_test_set(u8 *data, u8 *mng, u32 principal_id)
{
    // 세트 이름·그림
    put_title(data + BD_SET_TITLES, "한국판 기능 복원 시험");
    draw_badge(data + BD_SET_ICONS, NULL, 64, 0, false);
    for (int i = 0; i < TEST_COUNT; i++) {
        char title[32];
        static const char *names[TEST_COUNT] = {"시험 배지 1", "시험 배지 2", "시험 배지 3", "시험 배지 4", "시험 배지 5", "시험 배지 6"};
        strcpy(title, names[i]);
        put_title(data + BD_BADGE_TITLES + i * 16 * BD_TITLE_SIZE, title);
        u8 *big = data + BD_BADGE_ICONS + i * 0x2800;
        draw_badge(big, big + 0x2000, 64, i + 1, true);
        u8 *small = data + BD_BADGE_SMALL + i * 0xA00;
        draw_badge(small, small + 0x800, 32, i + 1, true);

        u8 *info = mng + BM_BADGE_INFO + i * 0x28;
        put32(info + 0x0, 0);                          // BadgeIdentifier: 알 수 없음
        put32(info + 0x4, TEST_BADGE_ID_BASE + i);     // 배지 ID
        put32(info + 0x8, TEST_SET_ID);                // 세트 ID
        put16(info + 0xC, i);                          // 배지 번호(그림 칸)
        put16(info + 0xE, 0);                          // 한 칸짜리 배지
        put16(info + 0x10, 0);                         // 장식한 개수
        put16(info + 0x12, 1);                         // 가진 개수
        put32(info + 0x14, 0);
        memset(info + 0x18, 0xFF, 0x10);               // 바로가기 타이틀 없음
        mng[BM_USED_BADGES + i / 8] |= 1 << (i % 8);
    }
    u8 *set = mng + BM_SET_INFO;
    put32(set + 0x0, 0xFFFFFFFF);
    put32(set + 0x4, 0xFFFFFFFF);
    put32(set + 0x8, 0);
    put32(set + 0xC, 0x2710);
    put32(set + 0x10, TEST_SET_ID);
    put32(set + 0x14, 0);                              // 세트 번호(칸)
    put32(set + 0x18, 0xFFFFFFFF);
    put32(set + 0x1C, TEST_COUNT);
    put32(set + 0x20, TEST_COUNT);
    put32(set + 0x24, 0);                              // 첫 배지 번호
    mng[BM_USED_SETS] |= 1;

    put32(mng + 0x0, 0);
    put32(mng + BM_SET_COUNT, 1);
    put32(mng + BM_UNIQUE_COUNT, TEST_COUNT);
    put32(mng + BM_PLACED_COUNT, 0);
    put32(mng + BM_SELECTED_SET, 0xFFFFFFFF);
    put32(mng + BM_SELECTED_COLUMN, 0);
    put32(mng + BM_TOTAL_COUNT, TEST_COUNT);
    put32(mng + BM_PRINCIPAL_ID, principal_id);
    return 0;
}
