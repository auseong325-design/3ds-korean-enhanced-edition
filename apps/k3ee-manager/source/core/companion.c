// 별도 홈브류 찾기(companion.h). 읽기만 한다.
#include "companion.h"

#include <stdio.h>
#include <string.h>

#include "util.h"

// 3DSX 머리(devkitPro 3dsxtool 형식): "3DSX", u16 머리 크기, u16 재배치 머리 크기, u32 형식 판, u32 플래그,
// u32 코드·읽기 전용·데이터 크기, u32 bss 크기(여기까지 0x20) + 확장 머리 u32 SMDH 위치, u32 SMDH 크기, u32 RomFS 위치(0x2C)
#define X3DSX_EXT_HEADER 0x2C
#define SMDH_SIZE 0x36C0
#define SMDH_TITLES 0x8          // 16개 언어 × 0x200(짧은 이름 0x80, 긴 이름 0x100, 만든 이 0x80), UTF-16LE
#define SMDH_LANGS 16

static u32 rd32(const u8 *p)
{
    return (u32)p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24;
}

// UTF-8(BMP만) → UTF-16LE. 넣을 수 없으면 -1, 아니면 글자 수
static int utf16(const char *text, u16 *out, int cap)
{
    const u8 *s = (const u8 *)text;
    int n = 0;
    while (*s) {
        u32 c;
        if (*s < 0x80)
            c = *s++;
        else if ((*s & 0xE0) == 0xC0 && (s[1] & 0xC0) == 0x80) {
            c = (u32)(*s & 0x1F) << 6 | (s[1] & 0x3F);
            s += 2;
        } else if ((*s & 0xF0) == 0xE0 && (s[1] & 0xC0) == 0x80 && (s[2] & 0xC0) == 0x80) {
            c = (u32)(*s & 0x0F) << 12 | (u32)(s[1] & 0x3F) << 6 | (s[2] & 0x3F);
            s += 3;
        } else
            return -1;
        if (n >= cap)
            return -1;
        out[n++] = (u16)c;
    }
    return n;
}

// 이 파일이 그 앱인가. 아니면 false와 까닭
static bool is_app(FILE *f, u64 size, const char *title, char *reason, size_t reason_size)
{
    u8 head[X3DSX_EXT_HEADER];
    if (size < sizeof(head) || fread(head, 1, sizeof(head), f) != sizeof(head) || memcmp(head, "3DSX", 4)) {
        snprintf(reason, reason_size, "3DSX 파일이 아닙니다");
        return false;
    }
    u32 header_size = (u32)head[4] | (u32)head[5] << 8;
    u32 smdh_at = rd32(head + 0x20), smdh_size = rd32(head + 0x24);
    if (header_size < X3DSX_EXT_HEADER || smdh_size < SMDH_SIZE || smdh_at > size || size - smdh_at < SMDH_SIZE) {
        snprintf(reason, reason_size, "이름(SMDH)이 없는 3DSX입니다");
        return false;
    }
    static u8 smdh[SMDH_SIZE];
    if (fseek(f, (long)smdh_at, SEEK_SET) != 0 || fread(smdh, 1, sizeof(smdh), f) != sizeof(smdh) || memcmp(smdh, "SMDH", 4)) {
        snprintf(reason, reason_size, "이름(SMDH)을 읽지 못했습니다");
        return false;
    }
    u16 want[64];
    int len = utf16(title, want, 63);
    if (len <= 0) {
        snprintf(reason, reason_size, "찾을 이름이 잘못되었습니다");
        return false;
    }
    for (int lang = 0; lang < SMDH_LANGS; lang++) {
        const u8 *name = smdh + SMDH_TITLES + lang * 0x200;
        bool same = true;
        for (int i = 0; i <= len && same; i++) {            // 끝의 0까지 같아야 한다
            u16 got = (u16)(name[i * 2] | name[i * 2 + 1] << 8);
            same = got == (i < len ? want[i] : 0);
        }
        if (same)
            return true;
    }
    snprintf(reason, reason_size, "이름이 ｢%s｣이 아닌 다른 앱입니다", title);
    return false;
}

void k_companion_check(const char *sd_root, const KCompanion *app, KCompanionState *out)
{
    memset(out, 0, sizeof(*out));
    out->status = K_COMP_MISSING;
    for (int i = 0; i < app->path_count; i++) {
        char path[K_PATH_MAX];
        k_join(path, sd_root, app->path[i]);
        if (i == 0)
            snprintf(out->path, sizeof(out->path), "%s", path);
        FILE *f = fopen(path, "rb");
        if (!f)
            continue;
        u64 size = 0;
        if (fseek(f, 0, SEEK_END) == 0) {
            long end = ftell(f);
            size = end > 0 ? (u64)end : 0;
        }
        rewind(f);
        char reason[sizeof(out->reason)];
        bool ok = is_app(f, size, app->title, reason, sizeof(reason));
        fclose(f);
        if (ok) {
            out->status = K_COMP_OK;
            snprintf(out->path, sizeof(out->path), "%s", path);
            out->size = size;
            out->reason[0] = 0;
            return;
        }
        if (out->status == K_COMP_MISSING) {       // 다른 파일은 첫 것만 알린다
            out->status = K_COMP_OTHER;
            snprintf(out->path, sizeof(out->path), "%s", path);
            out->size = size;
            snprintf(out->reason, sizeof(out->reason), "%s", reason);
        }
    }
}
