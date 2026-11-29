#include "install.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sha256.h"
#include "util.h"

#define TICKET_SIZE 0x350u
#define CERT_CA 0x400u
#define CERT_SMALL 0x300u
#define CIA_HEADER 0x2020u
#define TMD_BODY(count) (0xB04u + 0x30u * (count))
#define SMALL_MAX (64 * 1024)

static u32 align64(u32 n)
{
    return (n + 63u) & ~63u;
}

static u32 be16(const u8 *p)
{
    return (u32)p[0] << 8 | p[1];
}

static u64 be64(const u8 *p)
{
    u64 v = 0;
    for (int i = 0; i < 8; i++)
        v = v << 8 | p[i];
    return v;
}

static u32 le32(const u8 *p)
{
    return (u32)p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24;
}

static void put_le32(u8 *p, u32 v)
{
    p[0] = (u8)v; p[1] = (u8)(v >> 8); p[2] = (u8)(v >> 16); p[3] = (u8)(v >> 24);
}

void k_cdn_default(KCdn *cdn)
{
    snprintf(cdn->host, sizeof(cdn->host), "nus.cdn.c.shop.nintendowifi.net");
    cdn->port = 80;
    snprintf(cdn->prefix, sizeof(cdn->prefix), "/ccs/download");
}

static bool is_cancelled(const KWatch *watch)
{
    return watch && watch->cancelled && watch->cancelled(watch->ctx);
}

static void report(const KWatch *watch, u64 done, u64 total)
{
    if (watch && watch->progress)
        watch->progress(watch->ctx, done, total);
}

// 0으로 채워 64바이트 경계까지 맞춰 쓴다
static int write_padded(const KSink *sink, const u8 *data, u32 size)
{
    static const u8 zero[64];
    if (sink->write(sink->ctx, data, size) != K_OK)
        return K_ERR;
    u32 pad = align64(size) - size;
    return pad ? sink->write(sink->ctx, zero, pad) : K_OK;
}

// ── 작은 파일(TMD, 티켓)을 메모리로 받기 ──
typedef struct {
    u8 *data;
    size_t size, cap;
} Buffer;

static int buffer_body(void *ctx, const u8 *data, size_t size)
{
    Buffer *b = ctx;
    if (b->size + size > b->cap) {
        k_set_error("서버의 파일이 예상보다 큽니다");
        return K_ERR;
    }
    memcpy(b->data + b->size, data, size);
    b->size += size;
    return K_OK;
}

static int fetch_small(const KCdn *cdn, const char *path, u32 size, const u8 sha[32], const KWatch *watch, u8 **out)
{
    *out = NULL;
    if (size == 0 || size > SMALL_MAX) {
        k_set_error("패키지 색인의 크기가 이상합니다: %s", path);
        return K_ERR;
    }
    Buffer b = {malloc(size), 0, size};
    if (!b.data) {
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    int result = k_http_get(cdn->host, cdn->port, path, size, buffer_body, &b, watch);
    u8 got[32];
    if (result == K_OK) {
        k_sha256(b.data, b.size, got);
        if (b.size != size || memcmp(got, sha, 32)) {
            k_set_error("서버의 파일이 예상과 다릅니다(해시 불일치): %s", path);
            result = K_ERR;
        }
    }
    if (result != K_OK) {
        free(b.data);
        return result;
    }
    *out = b.data;
    return K_OK;
}

// ── 콘텐츠를 받으면서 해시를 내고 설치 창구에 쓴다 ──
typedef struct {
    const KSink *sink;
    const KWatch *watch;
    KSha256 sha;
    u64 done, base, total;
} Stream;

static int stream_body(void *ctx, const u8 *data, size_t size)
{
    Stream *s = ctx;
    k_sha256_update(&s->sha, data, size);
    if (s->sink->write(s->sink->ctx, data, (u32)size) != K_OK)
        return K_ERR;
    s->done += size;
    report(s->watch, s->base + s->done, s->total);
    return K_OK;
}

// TMD 파일(인증서가 붙은 CDN 형태)과 티켓 파일로 CIA의 앞부분(머리·인증서·티켓·TMD)을 쓴다.
static int write_cia_head(const KTitle *title, const u8 *tmd_file, const u8 *cetk, const KSink *sink)
{
    if (le32(tmd_file) != 0x04000100u) {             // 서명 종류 00 01 00 04 (RSA-2048 SHA-256)
        k_set_error("TMD 형식이 예상과 다릅니다");
        return K_ERR;
    }
    u32 count = be16(tmd_file + 0x140 + 0x9E);
    u32 tmd_len = TMD_BODY(count);
    if ((int)count != title->content_count || tmd_len + CERT_SMALL + CERT_CA != title->tmd_size ||
        title->cetk_size != TICKET_SIZE + CERT_SMALL + CERT_CA) {
        k_set_error("TMD·티켓의 구성이 예상과 다릅니다");
        return K_ERR;
    }
    const u8 *cp_cert = tmd_file + tmd_len;
    const u8 *ca_cert = cp_cert + CERT_SMALL;
    const u8 *xs_cert = cetk + TICKET_SIZE;
    if (memcmp(xs_cert + CERT_SMALL, ca_cert, CERT_CA)) {
        k_set_error("TMD와 티켓의 CA 인증서가 다릅니다");
        return K_ERR;
    }
    if (be64(tmd_file + 0x18C) != title->tid || be16(tmd_file + 0x1DC) != title->version ||
        be64(cetk + 0x1DC) != title->tid) {
        k_set_error("받은 TMD·티켓이 다른 타이틀의 것입니다");
        return K_ERR;
    }
    u8 *header = calloc(1, CIA_HEADER);
    if (!header) {
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    u64 total = 0;
    int result = K_OK;
    for (u32 i = 0; i < count; i++) {
        const u8 *chunk = tmd_file + 0xB04 + 0x30 * i;
        u32 index = be16(chunk + 4);
        u64 size = be64(chunk + 8);
        const KContent *pin = &title->content[i];
        char id[9];
        snprintf(id, sizeof(id), "%02x%02x%02x%02x", chunk[0], chunk[1], chunk[2], chunk[3]);
        if (strcmp(id, pin->id) || index != pin->index || size != pin->size || index >= 0x2000 * 8) {
            k_set_error("TMD의 콘텐츠 목록이 패키지 색인과 다릅니다");
            result = K_ERR;
            break;
        }
        header[0x20 + index / 8] |= (u8)(0x80 >> (index % 8));
        total += size;
    }
    if (result == K_OK) {
        put_le32(header, CIA_HEADER);
        put_le32(header + 8, CERT_CA + 2 * CERT_SMALL);
        put_le32(header + 12, TICKET_SIZE);
        put_le32(header + 16, tmd_len);
        put_le32(header + 24, (u32)total);
        put_le32(header + 28, (u32)(total >> 32));
        result = write_padded(sink, header, CIA_HEADER);
    }
    free(header);
    if (result != K_OK)
        return K_ERR;
    // 인증서 순서: CA, XS(티켓), CP(TMD)
    u8 *chain = malloc(CERT_CA + 2 * CERT_SMALL);
    if (!chain) {
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    memcpy(chain, ca_cert, CERT_CA);
    memcpy(chain + CERT_CA, xs_cert, CERT_SMALL);
    memcpy(chain + CERT_CA + CERT_SMALL, cp_cert, CERT_SMALL);
    result = write_padded(sink, chain, CERT_CA + 2 * CERT_SMALL);
    free(chain);
    if (result == K_OK)
        result = write_padded(sink, cetk, TICKET_SIZE);
    if (result == K_OK)
        result = write_padded(sink, tmd_file, tmd_len);
    return result;
}

int k_install_cdn(const KCdn *cdn, const KTitle *title, const KSink *sink, const KWatch *watch)
{
    char path[256];
    u8 *tmd = NULL, *cetk = NULL;
    report(watch, 0, title->total);
    snprintf(path, sizeof(path), "%s/%016llX/tmd.%u", cdn->prefix, (unsigned long long)title->tid, title->version);
    int result = fetch_small(cdn, path, title->tmd_size, title->tmd_sha, watch, &tmd);
    if (result == K_OK) {
        snprintf(path, sizeof(path), "%s/%016llX/cetk", cdn->prefix, (unsigned long long)title->tid);
        result = fetch_small(cdn, path, title->cetk_size, title->cetk_sha, watch, &cetk);
    }
    if (result != K_OK) {
        free(tmd);
        free(cetk);
        return result;
    }
    if (sink->begin(sink->ctx, title->media, title->tid) != K_OK) {
        free(tmd);
        free(cetk);
        return K_ERR;
    }
    result = write_cia_head(title, tmd, cetk, sink);
    free(tmd);
    free(cetk);
    Stream stream = {sink, watch, {{0}, 0, {0}, 0}, 0, 0, title->total};
    for (int i = 0; result == K_OK && i < title->content_count; i++) {
        const KContent *content = &title->content[i];
        if (is_cancelled(watch)) {
            result = K_CANCELLED;
            break;
        }
        k_sha256_init(&stream.sha);
        stream.done = 0;
        snprintf(path, sizeof(path), "%s/%016llX/%s", cdn->prefix, (unsigned long long)title->tid, content->id);
        result = k_http_get(cdn->host, cdn->port, path, content->size, stream_body, &stream, watch);
        if (result == K_OK) {
            u8 got[32];
            k_sha256_final(&stream.sha, got);
            if (stream.done != content->size || memcmp(got, content->sha, 32)) {
                k_set_error("받은 콘텐츠가 예상과 다릅니다(해시 불일치): %s", content->id);
                result = K_ERR;
            }
        }
        stream.base += content->size;
    }
    if (result != K_OK) {
        sink->cancel(sink->ctx);
        return result;
    }
    return sink->finish(sink->ctx);
}

// ── SD의 CIA 파일 ──
static u8 g_block[K_IO_CHUNK];

typedef struct {
    u32 cert_len, tik_len, tmd_len;
    u64 content_len;
    u32 cert_off, tik_off, tmd_off, content_off;
} CiaLayout;

static int read_at(FILE *f, long offset, u8 *out, size_t size)
{
    if (fseek(f, offset, SEEK_SET) != 0 || fread(out, 1, size, f) != size)
        return K_ERR;
    return K_OK;
}

static int cia_layout(FILE *f, const char *path, CiaLayout *lay)
{
    u8 head[0x20];
    if (read_at(f, 0, head, sizeof(head)) != K_OK || le32(head) != CIA_HEADER) {
        k_set_error("CIA 파일이 아닙니다: %s", path);
        return K_ERR;
    }
    lay->cert_len = le32(head + 8);
    lay->tik_len = le32(head + 12);
    lay->tmd_len = le32(head + 16);
    lay->content_len = (u64)le32(head + 24) | (u64)le32(head + 28) << 32;
    if (lay->cert_len > 0x4000 || lay->tik_len > 0x4000 || lay->tmd_len < 0xB04 || lay->tmd_len > 0x100000) {
        k_set_error("CIA 머리가 이상합니다: %s", path);
        return K_ERR;
    }
    lay->cert_off = align64(CIA_HEADER);
    lay->tik_off = lay->cert_off + align64(lay->cert_len);
    lay->tmd_off = lay->tik_off + align64(lay->tik_len);
    lay->content_off = lay->tmd_off + align64(lay->tmd_len);
    return K_OK;
}

int k_cia_probe(const char *path, u64 *tid, u16 *version, u64 *size)
{
    FILE *f = fopen(path, "rb");
    if (!f) {
        k_set_error("파일을 열 수 없습니다: %s", path);
        return K_ERR;
    }
    CiaLayout lay;
    u8 part[0x1E0];
    int result = cia_layout(f, path, &lay);
    if (result == K_OK && read_at(f, (long)lay.tmd_off, part, sizeof(part)) != K_OK) {
        k_set_error("CIA 파일이 잘렸습니다: %s", path);
        result = K_ERR;
    }
    if (result == K_OK && le32(part) != 0x04000100u) {
        k_set_error("CIA의 TMD 형식이 예상과 다릅니다: %s", path);
        result = K_ERR;
    }
    if (result == K_OK) {
        *tid = be64(part + 0x18C);
        *version = (u16)be16(part + 0x1DC);
        if (size) {
            fseek(f, 0, SEEK_END);
            long end = ftell(f);
            *size = end < 0 ? 0 : (u64)end;
            if (*size < lay.content_off + lay.content_len) {
                k_set_error("CIA 파일이 잘렸습니다: %s", path);
                result = K_ERR;
            }
        }
    }
    fclose(f);
    return result;
}

// 파일의 지금 위치부터 size 바이트를 읽어 해시에 넣고, sink가 있으면 흘려 넣는다(없으면 읽기만).
static int pump(FILE *f, u64 size, const KSink *sink, const KWatch *watch, KSha256 *sha, KSha256 *whole, u64 *done, u64 total)
{
    while (size) {
        if (is_cancelled(watch))
            return K_CANCELLED;
        size_t want = size < sizeof(g_block) ? (size_t)size : sizeof(g_block);
        size_t got = fread(g_block, 1, want, f);
        if (got != want) {
            k_set_error("CIA 파일을 읽지 못했습니다(파일이 잘렸거나 SD 카드 오류)");
            return K_ERR;
        }
        if (sha)
            k_sha256_update(sha, g_block, got);
        if (whole)
            k_sha256_update(whole, g_block, got);
        if (sink && sink->write(sink->ctx, g_block, (u32)got) != K_OK)
            return K_ERR;
        size -= got;
        *done += got;
        report(watch, *done, total);
    }
    return K_OK;
}

// CIA 안의 티켓·TMD·인증서로 CDN 파일 형태(tmd+CP+CA, 티켓+XS+CA)를 다시 만들어 색인의 해시와 대조한다.
static int check_pins(FILE *f, const char *path, const CiaLayout *lay, const KTitle *pins)
{
    if (lay->cert_len != CERT_CA + 2 * CERT_SMALL || lay->tik_len != TICKET_SIZE ||
        pins->cetk_size != TICKET_SIZE + CERT_SMALL + CERT_CA ||
        lay->tmd_len + CERT_SMALL + CERT_CA != pins->tmd_size || lay->content_len != pins->total) {
        k_set_error("CIA가 닌텐도 CDN 원본과 다릅니다(구성): %s", path);
        return K_ERR;
    }
    u8 *chain = malloc(lay->cert_len), *tmd = malloc(pins->tmd_size), *cetk = malloc(pins->cetk_size);
    int result = K_ERR;
    if (!chain || !tmd || !cetk) {
        k_set_error("메모리가 모자랍니다");
    } else if (read_at(f, (long)lay->cert_off, chain, lay->cert_len) != K_OK ||
               read_at(f, (long)lay->tmd_off, tmd, lay->tmd_len) != K_OK ||
               read_at(f, (long)lay->tik_off, cetk, TICKET_SIZE) != K_OK) {
        k_set_error("CIA 파일이 잘렸습니다: %s", path);
    } else {
        u8 sha[32];
        memcpy(tmd + lay->tmd_len, chain + CERT_CA + CERT_SMALL, CERT_SMALL);       // CP
        memcpy(tmd + lay->tmd_len + CERT_SMALL, chain, CERT_CA);                     // CA
        memcpy(cetk + TICKET_SIZE, chain + CERT_CA, CERT_SMALL);                    // XS
        memcpy(cetk + TICKET_SIZE + CERT_SMALL, chain, CERT_CA);                    // CA
        k_sha256(tmd, pins->tmd_size, sha);
        bool same = !memcmp(sha, pins->tmd_sha, 32);
        k_sha256(cetk, pins->cetk_size, sha);
        same = same && !memcmp(sha, pins->cetk_sha, 32);
        if (same)
            result = K_OK;
        else
            k_set_error("CIA가 닌텐도 CDN 원본과 다릅니다(티켓·TMD): %s", path);
    }
    free(chain);
    free(tmd);
    free(cetk);
    return result;
}


// 검사(읽기만): 설치 창구를 열기 전에 파일을 처음부터 끝까지 읽어 확인한다.
// 설치 창구는 여는 순간 있던 타이틀을 지우므로(본체에서는 AM이 덮어 설치를 받지 않는다), 깨진 파일로는 열지 않는다.
// - pins가 있으면: 콘텐츠마다 색인의 해시(CDN의 암호화된 바이트)와 대조
// - 없으면: 암호화되지 않은 콘텐츠(이 프로젝트가 만든 CIA)는 TMD에 적힌 SHA-256과 대조
// - whole_sha가 있으면: 파일 전체 해시와 대조
static int verify_cia(FILE *f, const char *path, const CiaLayout *lay, u64 file_size, const KTitle *pins, const u8 *whole_sha,
                      u64 tid, const KWatch *watch, u64 *done, u64 total)
{
    u8 *tmd = malloc(lay->tmd_len), *bits = malloc(0x2000);
    int result = K_ERR;
    KSha256 whole, part;
    k_sha256_init(&whole);
    if (!tmd || !bits) {
        k_set_error("메모리가 모자랍니다");
        goto done;
    }
    if (read_at(f, 0x20, bits, 0x2000) != K_OK || read_at(f, (long)lay->tmd_off, tmd, lay->tmd_len) != K_OK) {
        k_set_error("CIA 파일이 잘렸습니다: %s", path);
        goto done;
    }
    u32 count = be16(tmd + 0x140 + 0x9E);
    if (le32(tmd) != 0x04000100u || TMD_BODY(count) > lay->tmd_len || be64(tmd + 0x18C) != tid) {
        k_set_error("CIA의 TMD가 예상과 다릅니다(다른 타이틀의 파일일 수 있습니다): %s", path);
        goto done;
    }
    if (fseek(f, 0, SEEK_SET) != 0)
        goto done;
    result = pump(f, lay->content_off, NULL, watch, NULL, &whole, done, total);
    u64 seen = 0;
    int pin = 0;
    for (u32 i = 0; result == K_OK && i < count; i++) {
        const u8 *chunk = tmd + 0xB04 + 0x30 * i;
        u32 index = be16(chunk + 4), type = be16(chunk + 6);
        u64 size = be64(chunk + 8);
        if (index >= 0x2000 * 8 || !(bits[index / 8] & (0x80 >> (index % 8))))
            continue;                                   // 이 CIA에 담기지 않은 콘텐츠(DLC 일부)
        if (seen + size > lay->content_len) {
            k_set_error("CIA의 콘텐츠 크기가 맞지 않습니다: %s", path);
            result = K_ERR;
            break;
        }
        u8 got[32];
        k_sha256_init(&part);
        result = pump(f, size, NULL, watch, &part, &whole, done, total);
        if (result != K_OK)
            break;
        k_sha256_final(&part, got);
        seen += size;
        if (pins) {
            if (pin >= pins->content_count || size != pins->content[pin].size || memcmp(got, pins->content[pin].sha, 32)) {
                k_set_error("CIA가 닌텐도 CDN 원본과 다릅니다(콘텐츠 %u): %s", (unsigned)index, path);
                result = K_ERR;
            }
            pin++;
        } else if (!(type & 1) && memcmp(got, chunk + 0x10, 32)) {
            k_set_error("CIA 파일이 손상됐습니다(콘텐츠 %u의 해시가 TMD와 다름): %s", (unsigned)index, path);
            result = K_ERR;
        }
    }
    if (result == K_OK && (seen != lay->content_len || (pins && pin != pins->content_count))) {
        k_set_error("CIA의 콘텐츠 구성이 맞지 않습니다: %s", path);
        result = K_ERR;
    }
    if (result == K_OK)
        result = pump(f, file_size - (lay->content_off + lay->content_len), NULL, watch, NULL, &whole, done, total);   // 메타
    if (result == K_OK && whole_sha) {
        u8 got[32];
        k_sha256_final(&whole, got);
        if (memcmp(got, whole_sha, 32)) {
            k_set_error("CIA 파일이 손상됐습니다(알려진 빌드와 해시가 다름): %s", path);
            result = K_ERR;
        }
    }
done:
    free(tmd);
    free(bits);
    return result;
}

int k_install_cia_file(const char *path, const KTitle *pins, const u8 *whole_sha, char media, u64 tid, const KSink *sink,
                       const KWatch *watch)
{
    FILE *f = fopen(path, "rb");
    if (!f) {
        k_set_error("파일을 열 수 없습니다: %s", path);
        return K_ERR;
    }
    CiaLayout lay;
    int result = cia_layout(f, path, &lay);
    u64 file_size = 0, done = 0;
    if (result == K_OK) {
        fseek(f, 0, SEEK_END);
        long end = ftell(f);
        file_size = end < 0 ? 0 : (u64)end;
        if (file_size < lay.content_off + lay.content_len) {
            k_set_error("CIA 파일이 잘렸습니다: %s", path);
            result = K_ERR;
        }
    }
    if (result == K_OK && pins)
        result = check_pins(f, path, &lay, pins);
    report(watch, 0, file_size * 2);
    if (result == K_OK)
        result = verify_cia(f, path, &lay, file_size, pins, whole_sha, tid, watch, &done, file_size * 2);
    if (result != K_OK) {
        fclose(f);
        return result;
    }
    // 여기서부터 본체의 타이틀을 건드린다
    if (fseek(f, 0, SEEK_SET) != 0 || sink->begin(sink->ctx, media, tid) != K_OK) {
        fclose(f);
        return K_ERR;
    }
    result = pump(f, file_size, sink, watch, NULL, NULL, &done, file_size * 2);
    fclose(f);
    if (result != K_OK) {
        sink->cancel(sink->ctx);
        return result;
    }
    return sink->finish(sink->ctx);
}
