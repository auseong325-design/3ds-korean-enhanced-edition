#include "prepare.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <zlib.h>

#include "luma.h"
#include "sha256.h"
#include "util.h"

#define PREP_CIA_HEADER 0x2020u
#define PREP_TMD_RECORDS 0xB04u
#define PREP_MAX_TMD (64 * 1024u)
#define PREP_MAX_SOURCES 6u
#define PREP_MAX_BODY 0x70000000u
#define PREP_STREAM_BUFFER (64 * 1024u)

typedef struct {
    FILE *file;
    KCiaLayout layout;
    u64 tid;
    u32 size;
    u8 sha[32];
} Source;

static u32 le32(const u8 *p)
{
    return (u32)p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24;
}

static u32 be16(const u8 *p)
{
    return (u32)p[0] << 8 | p[1];
}

static u64 read64(const u8 *p, bool little)
{
    u64 v = 0;
    for (int i = 0; i < 8; i++)
        v = v << 8 | p[little ? 7 - i : i];
    return v;
}

static void put32(u8 *p, u32 v)
{
    for (int i = 0; i < 4; i++)
        p[i] = (u8)(v >> (8 * i));
}

static u32 pad64(u32 n)
{
    return (64 - n % 64) % 64;
}

static bool read_exact(FILE *f, void *data, size_t size)
{
    return fread(data, 1, size, f) == size;
}

static int transfer(FILE *in, FILE *out, u32 left, u8 *buffer, KSha256 *sha,
                    const KWatch *watch, u64 *done, u64 total)
{
    while (left) {
        if (watch && watch->cancelled && watch->cancelled(watch->ctx))
            return K_CANCELLED;
        u32 count = left < K_IO_CHUNK ? left : K_IO_CHUNK;
        if (in) {
            if (!read_exact(in, buffer, count)) {
                k_set_error("원본 또는 차이 패키지를 끝까지 읽지 못했습니다.");
                return K_ERR;
            }
        } else {
            memset(buffer, 0, count);
        }
        if (out && fwrite(buffer, 1, count, out) != count) {
            k_set_error("SD에 설치 파일을 쓰지 못했습니다.");
            return K_ERR;
        }
        if (sha)
            k_sha256_update(sha, buffer, count);
        left -= count;
        *done += count;
        if (watch && watch->progress)
            watch->progress(watch->ctx, *done, total);
    }
    return K_OK;
}

static int open_source(Source *source, const char *path)
{
    source->file = fopen(path, "rb");
    if (!source->file) {
        k_set_error("원본 CIA를 찾을 수 없습니다: %s", path);
        return K_ERR;
    }
    u8 identity[8];
    KCiaLayout *lay = &source->layout;
    FILE *f = source->file;
    if (k_cia_layout(f, path, lay) != K_OK)
        return K_ERR;
    if (lay->content_len != source->size || fseek(f, lay->tmd_off + 0x18C, SEEK_SET) ||
        !read_exact(f, identity, sizeof(identity)) || read64(identity, false) != source->tid ||
        fseek(f, lay->content_off, SEEK_SET)) {
        k_set_error("원본 CIA의 타이틀 또는 콘텐츠 크기가 다릅니다: %s", path);
        return K_ERR;
    }
    return K_OK;
}

static bool make_header(u8 *header, u32 body, const u8 *tmd, u32 size, u64 tid,
                        u32 version, const KCiaLayout *source)
{
    u32 count = be16(tmd + 0x1DE);
    if (le32(tmd) != 0x04000100u || read64(tmd + 0x18C, false) != tid ||
        be16(tmd + 0x1DC) != version || size != PREP_TMD_RECORDS + count * 0x30u)
        return false;
    memset(header, 0, PREP_CIA_HEADER);
    u64 total = 0;
    for (u32 i = 0; i < count; i++) {
        const u8 *chunk = tmd + PREP_TMD_RECORDS + i * 0x30;
        unsigned index = be16(chunk + 4);
        u8 *bits = header + 0x20 + index / 8;
        u8 mask = (u8)(0x80 >> (index % 8));
        u64 length = read64(chunk + 8, false);
        if (*bits & mask || (be16(chunk + 6) & 1u) || length > body - total)
            return false;
        *bits |= mask;
        total += length;
    }
    put32(header, PREP_CIA_HEADER);
    put32(header + 8, source->cert_len);
    put32(header + 12, source->tik_len);
    put32(header + 16, size);
    put32(header + 24, body);
    return total == body;
}

static bool write_prefix(FILE *out, const Source *issuer, u8 *buf, const u8 *header,
                         const u8 *tmd, u32 tmd_size)
{
    static const u8 zero[64];
    const KCiaLayout *lay = &issuer->layout;
    FILE *in = issuer->file;
    // 인증 자료는 같은 타이틀의 소유자 원본에서만 읽는다.
    if (lay->tik_len < 0x1E4 || fseek(in, lay->tik_off, SEEK_SET) ||
        !read_exact(in, buf, lay->tik_len) || read64(buf + 0x1DC, false) != issuer->tid)
        return false;
    if (fwrite(header, 1, PREP_CIA_HEADER, out) != PREP_CIA_HEADER ||
        fwrite(zero, 1, pad64(PREP_CIA_HEADER), out) != pad64(PREP_CIA_HEADER) ||
        fseek(in, lay->cert_off, SEEK_SET) || !read_exact(in, buf, lay->cert_len + pad64(lay->cert_len) + lay->tik_len))
        return false;
    u32 span = lay->cert_len + pad64(lay->cert_len) + lay->tik_len;
    return fwrite(buf, 1, span, out) == span &&
           fwrite(zero, 1, pad64(lay->tik_len), out) == pad64(lay->tik_len) &&
           fwrite(tmd, 1, tmd_size, out) == tmd_size &&
           fwrite(zero, 1, pad64(tmd_size), out) == pad64(tmd_size);
}

static int verify_existing(const char *path, const Source *issuer, const u8 *header, const u8 *tmd,
                           u32 tmd_size, u32 body, const u8 *sha, u8 *buffer, const KWatch *watch)
{
    FILE *file = fopen(path, "rb");
    if (!file) {
        k_set_error("기존 CIA를 열 수 없습니다.");
        return K_ERR;
    }
    const KCiaLayout *lay = &issuer->layout;
    u32 metadata_size = lay->cert_len + pad64(lay->cert_len) + lay->tik_len;
    bool match = read_exact(file, buffer, PREP_CIA_HEADER) && !memcmp(buffer, header, PREP_CIA_HEADER) &&
                 !fseek(file, pad64(PREP_CIA_HEADER), SEEK_CUR) &&
                 !fseek(issuer->file, lay->cert_off, SEEK_SET) &&
                 read_exact(issuer->file, buffer, metadata_size) &&
                 read_exact(file, buffer + 0x8000, metadata_size) &&
                 !memcmp(buffer, buffer + 0x8000, metadata_size) &&
                 !fseek(file, pad64(lay->tik_len), SEEK_CUR) &&
                 read_exact(file, buffer, tmd_size) && !memcmp(buffer, tmd, tmd_size) &&
                 !fseek(file, pad64(tmd_size), SEEK_CUR);
    int result = K_ERR;
    if (match) {
        KSha256 checksum;
        u8 digest[32];
        u64 done = 0;
        k_sha256_init(&checksum);
        result = transfer(file, NULL, body, buffer, &checksum, watch, &done, body);
        if (result == K_OK) {
            k_sha256_final(&checksum, digest);
            if (memcmp(digest, sha, sizeof(digest)) || fgetc(file) != EOF || ferror(file))
                result = K_ERR;
        }
    }
    fclose(file);
    if (result == K_ERR)
        k_set_error("같은 이름의 CIA가 있지만 이 패키지 결과와 일치하지 않습니다: %s", path);
    return result;
}

int k_prepare_cia(const char *directory, u64 free_bytes, const KWatch *watch)
{
    char path[K_PATH_MAX], dest[K_PATH_MAX], temp[K_PATH_MAX] = "";
    k_join(path, directory, "recipe.k3p");
    FILE *recipe = fopen(path, "rb"), *out = NULL;
    Source sources[PREP_MAX_SOURCES] = {0};
    u8 lead[68], *tmd = NULL, *buffer = NULL, *header = NULL, *packed = NULL;
    // 묶음에는 짧은 명령이 많아 기본 stdio 버퍼에서는 SD 호출이 잦다.
    char *stream_buffers = recipe ? malloc(2 * PREP_STREAM_BUFFER) : NULL;
    if (stream_buffers)
        setvbuf(recipe, stream_buffers, _IOFBF, PREP_STREAM_BUFFER);
    int result = K_ERR;
    k_set_error("설치 파일 생성용 차이 패키지가 없거나 형식이 올바르지 않습니다.");
    if (!recipe || !read_exact(recipe, lead, sizeof(lead)) || memcmp(lead, "K3EECIA", 7) ||
        (lead[7] != '1' && lead[7] != '2'))
        goto cleanup;

    u64 tid = read64(lead + 8, true);
    u32 version = le32(lead + 16), count = le32(lead + 20), issuer = le32(lead + 24);
    u32 tmd_size = le32(lead + 28), body = le32(lead + 32);
    if ((tid >> 32 != 0x0004000E && tid >> 32 != 0x0004008C) || version > 0xffff ||
        !count || count > PREP_MAX_SOURCES || issuer >= count ||
        tmd_size < PREP_TMD_RECORDS || tmd_size > PREP_MAX_TMD || !body || body > PREP_MAX_BODY)
        goto cleanup;

    u64 done = 0, total = body;
    for (u32 i = 0; i < count; i++) {
        u8 description[44];
        if (!read_exact(recipe, description, sizeof(description)))
            goto cleanup;
        sources[i].tid = read64(description, true);
        sources[i].size = le32(description + 8);
        if (!sources[i].size || sources[i].size > PREP_MAX_BODY)
            goto cleanup;
        memcpy(sources[i].sha, description + 12, 32);
        total += sources[i].size;
    }
    if (sources[issuer].tid != tid)
        goto cleanup;
    tmd = malloc(tmd_size);
    header = malloc(PREP_CIA_HEADER);
    buffer = malloc(K_IO_CHUNK);
    if (!tmd || !header || !buffer) {
        k_set_error("설치 파일을 만들 메모리가 부족합니다.");
        goto cleanup;
    }
    if (!read_exact(recipe, tmd, tmd_size))
        goto cleanup;
    for (u32 i = 0; i < count; i++) {
        char name[16];
        snprintf(name, sizeof(name), "input%u.cia", (unsigned)i + 1);
        k_join(path, directory, name);
        if (open_source(&sources[i], path) != K_OK)
            goto cleanup;
    }
    const KCiaLayout *lay = &sources[issuer].layout;
    u64 output_size = (u64)body + PREP_CIA_HEADER + pad64(PREP_CIA_HEADER) +
        lay->cert_len + pad64(lay->cert_len) + lay->tik_len + pad64(lay->tik_len) + tmd_size + pad64(tmd_size);
    if (!make_header(header, body, tmd, tmd_size, tid, version, lay))
        goto cleanup;
    char name[48];
    snprintf(name, sizeof(name), "%016llX-v%lu.cia", (unsigned long long)tid, (unsigned long)version);
    k_join(dest, directory, name);
    if (k_exists(dest)) {
        result = verify_existing(dest, &sources[issuer], header, tmd, tmd_size, body, lead + 36, buffer, watch);
        if (result == K_OK)
            k_log("기존 파일 확인: %s", dest);
        goto cleanup;
    }
    if (free_bytes && free_bytes < output_size) {
        k_set_error("설치 파일을 만들 SD 여유 공간이 부족합니다.");
        goto cleanup;
    }

    for (u32 i = 0; i < count; i++) {
        KSha256 sha;
        u8 digest[32];
        k_sha256_init(&sha);
        result = transfer(sources[i].file, NULL, sources[i].size, buffer, &sha, watch, &done, total);
        if (result != K_OK)
            goto cleanup;
        k_sha256_final(&sha, digest);
        if (memcmp(digest, sources[i].sha, sizeof(digest))) {
            k_set_error("원본 %u의 콘텐츠 해시가 다릅니다. 지정 버전의 복호화 CIA를 사용하십시오.", (unsigned)i + 1);
            result = K_ERR;
            goto cleanup;
        }
    }

    result = K_ERR;
    char staging_name[48];
    // 본체를 강제로 끈 뒤에도 이전 실행의 임시 이름을 다시 고르지 않는다.
    snprintf(staging_name, sizeof(staging_name), ".prepare-%08lx-XXXXXX", (unsigned long)time(NULL));
    k_join(path, directory, staging_name);
    int fd = mkstemp(path);
    if (fd < 0) {
        k_set_error("SD에 임시 파일을 만들 수 없습니다.");
        goto cleanup;
    }
    snprintf(temp, sizeof(temp), "%s", path);
    out = fdopen(fd, "wb");
    if (!out) {
        close(fd);
        k_set_error("임시 파일을 열 수 없습니다.");
        goto cleanup;
    }
    if (stream_buffers)
        setvbuf(out, stream_buffers + PREP_STREAM_BUFFER, _IOFBF, PREP_STREAM_BUFFER);
    if (!write_prefix(out, &sources[issuer], buffer, header, tmd, tmd_size)) {
        k_set_error("원본 티켓을 확인하거나 CIA 머리를 쓰지 못했습니다.");
        goto cleanup;
    }

    KSha256 sha;
    k_sha256_init(&sha);
    for (u32 left = body; left;) {
        u8 command[9];
        if (!read_exact(recipe, command, sizeof(command)))
            goto invalid_data;
        unsigned kind = command[0];
        u32 offset = le32(command + 1), length = le32(command + 5);
        if (!length || length > left)
            goto invalid_data;
        FILE *in = recipe;
        if (kind < count) {
            Source *source = &sources[kind];
            if (offset > source->size || length > source->size - offset ||
                fseek(source->file, source->layout.content_off + offset, SEEK_SET))
                goto invalid_data;
            in = source->file;
        } else if (kind == 0xFD && lead[7] == '2') {
            if (!offset || offset > K_IO_CHUNK || length > K_IO_CHUNK)
                goto invalid_data;
            if (watch && watch->cancelled && watch->cancelled(watch->ctx)) {
                result = K_CANCELLED;
                goto cleanup;
            }
            if (!packed)
                packed = malloc(K_IO_CHUNK);
            if (!packed) {
                k_set_error("압축을 풀 메모리가 부족합니다.");
                result = K_ERR;
                goto cleanup;
            }
            uLongf raw_size = length;
            uLong packed_size = offset;
            if (!read_exact(recipe, packed, offset) ||
                uncompress2(buffer, &raw_size, packed, &packed_size) != Z_OK ||
                raw_size != length || packed_size != offset)
                goto invalid_data;
            if (fwrite(buffer, 1, length, out) != length) {
                k_set_error("SD에 설치 파일을 쓰지 못했습니다.");
                result = K_ERR;
                goto cleanup;
            }
            k_sha256_update(&sha, buffer, length);
            left -= length;
            done += length;
            if (watch && watch->progress)
                watch->progress(watch->ctx, done, total);
            continue;
        } else if (kind == 0xFE && !offset) {
            in = NULL;
        } else if (kind != 0xFF || offset) {
            goto invalid_data;
        }
        result = transfer(in, out, length, buffer, &sha, watch, &done, total);
        if (result != K_OK)
            goto cleanup;
        left -= length;
    }
    u8 digest[32];
    k_sha256_final(&sha, digest);
    if (fgetc(recipe) != EOF || ferror(recipe) || memcmp(lead + 36, digest, sizeof(digest)))
        goto invalid_data;
    int close_error = fclose(out);
    out = NULL;
    if (close_error) {
        k_set_error("임시 CIA의 쓰기를 마치지 못했습니다.");
        result = K_ERR;
        goto cleanup;
    }
    result = k_install_cia_file(temp, NULL, NULL, 'S', tid, NULL, watch);
    if (result != K_OK)
        goto cleanup;
    if (k_exists(dest) || rename(temp, dest)) {
        k_set_error("검사한 CIA를 최종 이름으로 옮기지 못했습니다.");
        result = K_ERR;
        goto cleanup;
    }
    temp[0] = 0;
    k_log("생성됨: %s", dest);
    goto cleanup;

invalid_data:
    k_set_error("차이 패키지의 콘텐츠 범위 또는 결과 해시가 맞지 않습니다.");
    result = K_ERR;
cleanup:
    if (out)
        fclose(out);
    if (temp[0])
        remove(temp);
    if (recipe)
        fclose(recipe);
    for (u32 i = 0; i < PREP_MAX_SOURCES; i++)
        if (sources[i].file)
            fclose(sources[i].file);
    free(tmd);
    free(header);
    free(buffer);
    free(packed);
    free(stream_buffers);
    return result;
}
