#include "lumacheck.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "util.h"

bool k_luma_tested(const KPackage *pkg, u32 version)
{
    if (pkg->luma_tested_count == 0)
        return true;
    for (int i = 0; i < pkg->luma_tested_count; i++)
        if (pkg->luma_tested[i] == version)
            return true;
    return false;
}

void k_luma_version_text(u32 version, char *out, size_t size)
{
    snprintf(out, size, "%u.%u.%u", (unsigned)(version >> 16 & 0xFF), (unsigned)(version >> 8 & 0xFF), (unsigned)(version & 0xFF));
}

static u32 be(const u8 *p, int n)
{
    u32 v = 0;
    for (int i = 0; i < n; i++)
        v = v << 8 | p[i];
    return v;
}

const char *k_ips_luma_check(const u8 *data, size_t size)
{
    if (size < 5 || memcmp(data, "PATCH", 5))
        return "PATCH 머리가 없다";
    size_t pos = 5;
    for (;;) {
        if (pos + 3 > size)
            return "EOF 표시 없이 끝난다";
        if (!memcmp(data + pos, "EOF", 3)) {
            size_t tail = size - (pos + 3);
            if (tail != 0 && tail != 3)
                return "EOF 뒤 꼬리가 0·3바이트가 아니다(Luma 13.5부터 로더가 멈춤)";
            return NULL;
        }
        if (pos + 5 > size)
            return "레코드 길이가 잘렸다";
        u32 length = be(data + pos + 3, 2);
        pos += 5;
        if (length == 0) {
            if (pos + 3 > size)
                return "RLE 레코드가 잘렸다";
            pos += 3;
        } else {
            if (pos + length > size)
                return "레코드 내용이 잘렸다";
            pos += length;
        }
    }
}

typedef struct {
    const char *sd_root;
    const char *sub;            // "luma/titles" 또는 "luma/sysmodules"
    KIpsReport *out;
} ScanCtx;

static void check_one(ScanCtx *ctx, const char *rel)
{
    char path[K_PATH_MAX];
    k_join(path, ctx->sd_root, rel);
    if (!k_exists(path) || k_is_dir(path))
        return;                         // 코드 패치가 없는 타이틀 폴더가 대부분이다
    // 읽기에 실패해도 마지막 오류 문구(k_error)를 바꾸지 않는다: 이 점검은 다른 작업 뒤의 다시 읽기에서도 돈다
    char saved[256];
    snprintf(saved, sizeof(saved), "%s", k_error());
    u8 *data;
    size_t size;
    if (k_read_file(path, &data, &size, 4 * 1024 * 1024) != K_OK) {
        k_set_error("%s", saved);
        return;
    }
    ctx->out->checked++;
    const char *why = k_ips_luma_check(data, size);
    free(data);
    if (!why)
        return;
    if (ctx->out->count < K_MAX_IPS_ISSUES) {
        KIpsIssue *issue = &ctx->out->issue[ctx->out->count];
        snprintf(issue->path, sizeof(issue->path), "%s", rel);
        issue->reason = why;
    }
    ctx->out->count++;
}

static bool ends_with(const char *s, const char *suffix)
{
    size_t a = strlen(s), b = strlen(suffix);
    return a >= b && !strcmp(s + a - b, suffix);
}

static void title_entry(void *p, const char *name, bool is_dir)
{
    ScanCtx *ctx = p;
    if (!is_dir || strlen(name) != 16)
        return;
    char rel[96];
    snprintf(rel, sizeof(rel), "%s/%s/code.ips", ctx->sub, name);
    check_one(ctx, rel);
}

static void sysmodule_entry(void *p, const char *name, bool is_dir)
{
    ScanCtx *ctx = p;
    if (is_dir || !ends_with(name, ".ips") || strlen(name) > 40)
        return;
    char rel[96];
    snprintf(rel, sizeof(rel), "%s/%s", ctx->sub, name);
    check_one(ctx, rel);
}

void k_luma_scan_ips(const char *sd_root, KIpsReport *out)
{
    memset(out, 0, sizeof(*out));
    char dir[K_PATH_MAX];
    ScanCtx ctx = {sd_root, "luma/titles", out};
    k_join(dir, sd_root, ctx.sub);
    k_list_dir(dir, title_entry, &ctx);
    ctx.sub = "luma/sysmodules";
    k_join(dir, sd_root, ctx.sub);
    k_list_dir(dir, sysmodule_entry, &ctx);
}
