#include "util.h"

#include <dirent.h>
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "sha256.h"

static char g_error[256];
static u8 g_chunk[K_IO_CHUNK];

const char *k_error(void)
{
    return g_error;
}

void k_set_error(const char *fmt, ...)
{
    va_list args;
    va_start(args, fmt);
    vsnprintf(g_error, sizeof(g_error), fmt, args);
    va_end(args);
}

void k_join(char *out, const char *a, const char *b)
{
    size_t la = strlen(a);
    while (la && a[la - 1] == '/')
        la--;
    while (*b == '/')
        b++;
    snprintf(out, K_PATH_MAX, "%.*s/%s", (int)la, a, b);
}

bool k_exists(const char *path)
{
    struct stat st;
    return stat(path, &st) == 0;
}

bool k_is_dir(const char *path)
{
    struct stat st;
    return stat(path, &st) == 0 && S_ISDIR(st.st_mode);
}

int k_list_dir(const char *dir, KDirFn fn, void *ctx)
{
    DIR *d = opendir(dir);
    if (!d)
        return K_ERR;
    struct dirent *e;
    char path[K_PATH_MAX];
    while ((e = readdir(d)) != NULL) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, ".."))
            continue;
#ifdef DT_DIR
        // 본체의 readdir은 항목 종류를 함께 준다. 항목마다 stat을 부르면 SD를 한 번씩 더 읽어 구형 본체에서 느리다.
        if (e->d_type == DT_DIR || e->d_type == DT_REG) {
            fn(ctx, e->d_name, e->d_type == DT_DIR);
            continue;
        }
#endif
        k_join(path, dir, e->d_name);
        fn(ctx, e->d_name, k_is_dir(path));
    }
    closedir(d);
    return K_OK;
}

static void count_entry(void *ctx, const char *name, bool is_dir)
{
    (void)name;
    (void)is_dir;
    ++*(int *)ctx;
}

bool k_dir_has_entries(const char *path)
{
    int count = 0;
    return k_list_dir(path, count_entry, &count) == K_OK && count > 0;
}

int k_read_file(const char *path, u8 **data, size_t *size, size_t max)
{
    *data = NULL;
    *size = 0;
    FILE *f = fopen(path, "rb");
    if (!f) {
        k_set_error("파일을 열 수 없습니다: %s", path);
        return K_ERR;
    }
    size_t cap = 4096, len = 0;
    u8 *buf = malloc(cap);
    while (buf) {
        size_t got = fread(buf + len, 1, cap - len, f);
        len += got;
        if (got == 0)
            break;
        if (len > max) {
            free(buf);
            fclose(f);
            k_set_error("파일이 너무 큽니다: %s", path);
            return K_ERR;
        }
        if (len == cap) {
            cap *= 2;
            u8 *grown = realloc(buf, cap);
            if (!grown)
                free(buf);
            buf = grown;
        }
    }
    bool failed = ferror(f) != 0;
    fclose(f);
    if (!buf) {
        k_set_error("메모리가 모자랍니다: %s", path);
        return K_ERR;
    }
    if (failed) {
        free(buf);
        k_set_error("파일을 읽지 못했습니다: %s", path);
        return K_ERR;
    }
    *data = buf;
    *size = len;
    return K_OK;
}

int k_sha_file(const char *path, u8 sha[32], u64 *size)
{
    FILE *f = fopen(path, "rb");
    if (!f) {
        k_set_error("파일을 열 수 없습니다: %s", path);
        return K_ERR;
    }
    KSha256 ctx;
    k_sha256_init(&ctx);
    u64 total = 0;
    size_t got;
    while ((got = fread(g_chunk, 1, sizeof(g_chunk), f)) > 0) {
        k_sha256_update(&ctx, g_chunk, got);
        total += got;
    }
    bool failed = ferror(f) != 0;
    fclose(f);
    if (failed) {
        k_set_error("파일을 읽지 못했습니다: %s", path);
        return K_ERR;
    }
    k_sha256_final(&ctx, sha);
    if (size)
        *size = total;
    return K_OK;
}

int k_mkdirs(const char *dir)
{
    char path[K_PATH_MAX];
    snprintf(path, sizeof(path), "%s", dir);
    size_t len = strlen(path);
    while (len > 1 && path[len - 1] == '/')
        path[--len] = 0;
    if (len == 0 || k_is_dir(path))
        return K_OK;
    // 장치 이름("sdmc:")이나 루트 다음부터 한 단계씩 만든다
    char *start = strchr(path, ':');
    start = start ? start + 1 : path;
    for (char *p = start + 1; *p; p++) {
        if (*p != '/')
            continue;
        *p = 0;
        if (!k_is_dir(path))
            mkdir(path, 0777);
        *p = '/';
    }
    if (!k_is_dir(path) && mkdir(path, 0777) != 0 && !k_is_dir(path)) {
        k_set_error("폴더를 만들 수 없습니다: %s", path);
        return K_ERR;
    }
    return K_OK;
}

int k_mkdirs_for(const char *file)
{
    char dir[K_PATH_MAX];
    snprintf(dir, sizeof(dir), "%s", file);
    char *slash = strrchr(dir, '/');
    if (!slash)
        return K_OK;
    *slash = 0;
    return k_mkdirs(dir);
}

int k_remove_file(const char *path)
{
    if (!k_exists(path))
        return K_OK;
    if (remove(path) != 0 && k_exists(path)) {
        // 실행 중인 프로그램(HOME 메뉴 등)이 열어 둔 파일은 지우거나 바꿀 수 없다
        k_set_error("파일을 바꿀 수 없습니다(다른 프로그램이 쓰는 중일 수 있습니다. 본체를 다시 켠 직후에 다시 해 보십시오): %s", path);
        return K_ERR;
    }
    return K_OK;
}

// tmp에 다 쓴 뒤 dst로 바꾼다. FAT에서는 rename이 있는 파일을 덮어쓰지 못하므로 먼저 지운다.
static int commit_temp(const char *tmp, const char *dst)
{
    if (k_remove_file(dst) != K_OK) {
        remove(tmp);
        return K_ERR;
    }
    if (rename(tmp, dst) != 0) {
        remove(tmp);
        k_set_error("파일을 바꿔 놓지 못했습니다: %s", dst);
        return K_ERR;
    }
    return K_OK;
}

static void temp_name(char *out, const char *dst)
{
    snprintf(out, K_PATH_MAX, "%s.k3tmp", dst);
}

int k_write_file(const char *path, const void *data, size_t size)
{
    char tmp[K_PATH_MAX];
    if (k_mkdirs_for(path) != K_OK)
        return K_ERR;
    temp_name(tmp, path);
    FILE *f = fopen(tmp, "wb");
    if (!f) {
        k_set_error("파일을 만들 수 없습니다: %s", path);
        return K_ERR;
    }
    const u8 *p = data;
    size_t left = size;
    bool ok = true;
    while (left && ok) {
        size_t n = left < K_IO_CHUNK ? left : K_IO_CHUNK;
        ok = fwrite(p, 1, n, f) == n;
        p += n;
        left -= n;
    }
    ok = (fclose(f) == 0) && ok;
    u8 want[32], got[32];
    u64 written = 0;
    if (ok) {
        k_sha256(data, size, want);
        ok = k_sha_file(tmp, got, &written) == K_OK && written == size && !memcmp(want, got, 32);
    }
    if (!ok) {
        remove(tmp);
        k_set_error("파일을 쓰지 못했습니다(SD 카드 용량·상태 확인): %s", path);
        return K_ERR;
    }
    return commit_temp(tmp, path);
}

int k_copy_file_progress(const char *src, const char *dst, const u8 *expect_sha,
                         int (*copied)(void *ctx, size_t size), void *user)
{
    char tmp[K_PATH_MAX];
    if (k_mkdirs_for(dst) != K_OK)
        return K_ERR;
    temp_name(tmp, dst);
    FILE *in = fopen(src, "rb");
    if (!in) {
        k_set_error("파일을 열 수 없습니다: %s", src);
        return K_ERR;
    }
    FILE *out = fopen(tmp, "wb");
    if (!out) {
        fclose(in);
        k_set_error("파일을 만들 수 없습니다: %s", dst);
        return K_ERR;
    }
    KSha256 ctx;
    k_sha256_init(&ctx);
    bool ok = true;
    int result = K_OK;
    size_t got;
    u64 total = 0;
    while (ok && result == K_OK && (got = fread(g_chunk, 1, sizeof(g_chunk), in)) > 0) {
        k_sha256_update(&ctx, g_chunk, got);
        ok = fwrite(g_chunk, 1, got, out) == got;
        total += got;
        if (ok && copied)
            result = copied(user, got);
    }
    ok = !ferror(in) && ok;
    fclose(in);
    ok = (fclose(out) == 0) && ok;
    if (result != K_OK) {
        remove(tmp);
        return result;
    }
    u8 source_sha[32], written_sha[32];
    u64 written = 0;
    k_sha256_final(&ctx, source_sha);
    if (ok && expect_sha && memcmp(source_sha, expect_sha, 32)) {
        remove(tmp);
        k_set_error("원본 파일이 손상됐습니다: %s", src);
        return K_ERR;
    }
    if (ok)
        ok = k_sha_file(tmp, written_sha, &written) == K_OK && written == total && !memcmp(source_sha, written_sha, 32);
    if (!ok) {
        remove(tmp);
        k_set_error("파일을 쓰지 못했습니다(SD 카드 용량·상태 확인): %s", dst);
        return K_ERR;
    }
    return commit_temp(tmp, dst);
}

int k_copy_file(const char *src, const char *dst, const u8 *expect_sha)
{
    return k_copy_file_progress(src, dst, expect_sha, NULL, NULL);
}

int k_move(const char *src, const char *dst)
{
    if (k_mkdirs_for(dst) != K_OK || k_remove_file(dst) != K_OK)
        return K_ERR;
    if (rename(src, dst) == 0)
        return K_OK;
    if (k_copy_file(src, dst, NULL) != K_OK)
        return K_ERR;
    return k_remove_file(src);
}

void k_prune_empty(const char *dir, const char *stop)
{
    char path[K_PATH_MAX];
    snprintf(path, sizeof(path), "%s", dir);
    size_t stop_len = strlen(stop);
    while (strlen(path) > stop_len && !strncmp(path, stop, stop_len)) {
        if (k_is_dir(path)) {
            if (k_dir_has_entries(path) || rmdir(path) != 0)
                return;
        }
        char *slash = strrchr(path, '/');
        if (!slash)
            return;
        *slash = 0;
    }
}

typedef struct {
    char names[64][256];        // 본체의 파일 이름은 UTF-8로 255바이트까지 온다
    bool dirs[64];
    int count;
    bool overflow;              // 64개를 넘어 남은 항목이 있다(이번 묶음을 처리한 뒤 다시 훑는다)
    bool too_long;              // 담을 수 없는 이름이 있다(다시 훑어도 그대로이므로 멈춘다)
} DirBatch;

static void collect_entry(void *ctx, const char *name, bool is_dir)
{
    DirBatch *batch = ctx;
    if (strlen(name) >= sizeof(batch->names[0])) {
        batch->too_long = true;
        return;
    }
    if (batch->count >= 64) {
        batch->overflow = true;
        return;
    }
    snprintf(batch->names[batch->count], sizeof(batch->names[0]), "%s", name);
    batch->dirs[batch->count++] = is_dir;
}

// 폴더를 훑는 동안 그 폴더를 바꾸지 않도록 이름을 묶음으로 모은 뒤 처리한다. dst가 NULL이면 지우기만 한다.
static int walk_tree(const char *src, const char *dst, int depth)
{
    if (depth > 16) {
        k_set_error("폴더가 너무 깊습니다: %s", src);
        return K_ERR;
    }
    DirBatch *batch = malloc(sizeof(*batch));
    if (!batch) {
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    int result = K_OK;
    do {
        batch->count = 0;
        batch->overflow = false;
        batch->too_long = false;
        if (k_list_dir(src, collect_entry, batch) != K_OK)
            break;
        char from[K_PATH_MAX], to[K_PATH_MAX];
        for (int i = 0; i < batch->count && result == K_OK; i++) {
            // 잘린 경로로 다른 파일을 건드리거나, 못 지운 항목 때문에 같은 폴더를 끝없이 다시 훑지 않게 한다
            size_t name_len = strlen(batch->names[i]);
            if (strlen(src) + name_len + 2 > K_PATH_MAX || (dst && strlen(dst) + name_len + 2 > K_PATH_MAX)) {
                batch->too_long = true;
                continue;
            }
            k_join(from, src, batch->names[i]);
            if (dst)
                k_join(to, dst, batch->names[i]);
            if (batch->dirs[i])
                result = walk_tree(from, dst ? to : NULL, depth + 1);
            else
                result = dst ? k_move(from, to) : k_remove_file(from);
        }
        if (result == K_OK && batch->too_long) {
            k_set_error("이름이나 경로가 너무 긴 파일이 있어 폴더를 정리하지 못했습니다: %s", src);
            result = K_ERR;
        }
    } while (result == K_OK && batch->overflow);
    free(batch);
    if (result == K_OK && rmdir(src) != 0 && k_exists(src)) {
        k_set_error("폴더를 지울 수 없습니다: %s", src);
        result = K_ERR;
    }
    return result;
}

int k_remove_tree(const char *dir)
{
    return k_is_dir(dir) ? walk_tree(dir, NULL, 0) : K_OK;
}

int k_move_tree(const char *src, const char *dst)
{
    if (!k_is_dir(src))
        return K_OK;
    if (k_mkdirs(dst) != K_OK)
        return K_ERR;
    return walk_tree(src, dst, 0);
}
