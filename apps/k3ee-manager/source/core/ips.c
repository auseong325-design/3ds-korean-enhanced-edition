#include "ips.h"

#include <stdlib.h>
#include <string.h>

#include "util.h"

#define EOF_OFFSET 0x454F46u      // "EOF"로 읽히는 오프셋. 이 자리에서 시작하는 레코드는 쓸 수 없다
#define MAX_OFFSET 0xFFFFFFu
#define MAX_RECORD 0xFFFFu

void k_ips_free(KIps *ips)
{
    free(ips->off);
    free(ips->val);
    ips->off = NULL;
    ips->val = NULL;
    ips->n = 0;
}

static int compare_u64(const void *a, const void *b)
{
    u64 x = *(const u64 *)a, y = *(const u64 *)b;
    return x < y ? -1 : x > y;
}

int k_ips_parse(const u8 *data, size_t size, KIps *out)
{
    memset(out, 0, sizeof(*out));
    if (size < 8 || memcmp(data, "PATCH", 5)) {
        k_set_error("IPS 파일이 아닙니다");
        return K_ERR;
    }
    // (오프셋 << 32 | 순번 << 8 | 값)으로 모아 정렬한다. 같은 자리를 여러 번 쓰면 뒤 레코드가 이긴다(적용 순서와 같다).
    size_t cap = 1024, count = 0;
    u64 *items = malloc(cap * sizeof(u64));
    size_t pos = 5;
    bool ended = false;
    while (items) {
        if (pos + 3 > size)
            break;
        if (!memcmp(data + pos, "EOF", 3)) {
            ended = true;
            break;
        }
        if (pos + 5 > size)
            break;
        u32 offset = (u32)data[pos] << 16 | (u32)data[pos + 1] << 8 | data[pos + 2];
        u32 len = (u32)data[pos + 3] << 8 | data[pos + 4];
        pos += 5;
        const u8 *src = NULL;
        u8 fill = 0;
        if (len) {
            if (pos + len > size)
                break;
            src = data + pos;
            pos += len;
        } else {                      // RLE: 길이 2바이트 + 값 1바이트
            if (pos + 3 > size)
                break;
            len = (u32)data[pos] << 8 | data[pos + 1];
            fill = data[pos + 2];
            pos += 3;
        }
        if (count + len > K_IPS_MAX_BYTES) {
            free(items);
            k_set_error("IPS가 너무 큽니다(고치는 바이트가 %d를 넘음)", K_IPS_MAX_BYTES);
            return K_ERR;
        }
        if (count + len > cap) {
            while (count + len > cap)
                cap *= 2;
            u64 *grown = realloc(items, cap * sizeof(u64));
            if (!grown) {
                free(items);
                items = NULL;
                break;
            }
            items = grown;
        }
        for (u32 i = 0; i < len; i++, count++)
            items[count] = (u64)(offset + i) << 32 | (u64)count << 8 | (src ? src[i] : fill);
    }
    if (!items) {
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    if (!ended) {
        free(items);
        k_set_error("IPS 파일이 잘렸거나 형식이 다릅니다");
        return K_ERR;
    }
    qsort(items, count, sizeof(u64), compare_u64);
    out->off = malloc((count ? count : 1) * sizeof(u32));
    out->val = malloc(count ? count : 1);
    if (!out->off || !out->val) {
        free(items);
        k_ips_free(out);
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    size_t n = 0;
    for (size_t i = 0; i < count; i++) {
        u32 offset = (u32)(items[i] >> 32);
        if (n && out->off[n - 1] == offset) {
            out->val[n - 1] = (u8)items[i];      // 순번이 큰 것이 뒤에 온다
            continue;
        }
        out->off[n] = offset;
        out->val[n++] = (u8)items[i];
    }
    out->n = n;
    free(items);
    return K_OK;
}

int k_ips_load(const char *path, KIps *out)
{
    u8 *data;
    size_t size;
    memset(out, 0, sizeof(*out));
    if (k_read_file(path, &data, &size, 4 * 1024 * 1024) != K_OK)
        return K_ERR;
    int result = k_ips_parse(data, size, out);
    free(data);
    if (result != K_OK) {
        char reason[160];
        strncpy(reason, k_error(), sizeof(reason) - 1);
        reason[sizeof(reason) - 1] = 0;
        k_set_error("%s: %s", path, reason);
    }
    return result;
}

int k_ips_merge(KIps *dst, const KIps *add, u32 *conflict)
{
    size_t total = dst->n + add->n;
    u32 *off = malloc((total ? total : 1) * sizeof(u32));
    u8 *val = malloc(total ? total : 1);
    if (!off || !val) {
        free(off);
        free(val);
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    size_t i = 0, j = 0, n = 0;
    while (i < dst->n || j < add->n) {
        if (j >= add->n || (i < dst->n && dst->off[i] < add->off[j])) {
            off[n] = dst->off[i];
            val[n++] = dst->val[i++];
        } else if (i >= dst->n || add->off[j] < dst->off[i]) {
            off[n] = add->off[j];
            val[n++] = add->val[j++];
        } else {
            if (dst->val[i] != add->val[j]) {
                if (conflict)
                    *conflict = dst->off[i];
                free(off);
                free(val);
                k_set_error("두 패치가 같은 자리(0x%06X)를 다르게 고칩니다", (unsigned)dst->off[i]);
                return K_ERR;
            }
            off[n] = dst->off[i];
            val[n++] = dst->val[i];
            i++;
            j++;
        }
    }
    free(dst->off);
    free(dst->val);
    dst->off = off;
    dst->val = val;
    dst->n = n;
    return K_OK;
}

bool k_ips_contains(const KIps *whole, const KIps *part)
{
    size_t i = 0;
    for (size_t j = 0; j < part->n; j++) {
        while (i < whole->n && whole->off[i] < part->off[j])
            i++;
        if (i >= whole->n || whole->off[i] != part->off[j] || whole->val[i] != part->val[j])
            return false;
    }
    return true;
}

void k_ips_subtract(KIps *dst, const KIps *known)
{
    size_t j = 0, n = 0;
    for (size_t i = 0; i < dst->n; i++) {
        while (j < known->n && known->off[j] < dst->off[i])
            j++;
        if (j < known->n && known->off[j] == dst->off[i] && known->val[j] == dst->val[i])
            continue;
        dst->off[n] = dst->off[i];
        dst->val[n++] = dst->val[i];
    }
    dst->n = n;
}

int k_ips_serialize(const KIps *ips, u8 **data, size_t *size)
{
    *data = NULL;
    *size = 0;
    // 최악의 경우(모든 바이트가 따로 떨어짐) 바이트마다 레코드 머리 5바이트가 붙는다
    u8 *out = malloc(8 + ips->n * 6);
    if (!out) {
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    size_t pos = 0;
    memcpy(out, "PATCH", 5);
    pos = 5;
    size_t i = 0;
    while (i < ips->n) {
        size_t end = i + 1;
        while (end < ips->n && ips->off[end] == ips->off[end - 1] + 1 && end - i < MAX_RECORD)
            end++;
        // 이어지는 줄을 자를 때 다음 레코드가 "EOF" 오프셋에서 시작하지 않게 한 바이트 덜 담는다
        if (end < ips->n && ips->off[end] == EOF_OFFSET && ips->off[end - 1] + 1 == EOF_OFFSET && end - i > 1)
            end--;
        u32 offset = ips->off[i];
        if (offset == EOF_OFFSET || ips->off[end - 1] > MAX_OFFSET) {
            free(out);
            k_set_error("IPS로 쓸 수 없는 오프셋입니다(0x%X)", (unsigned)offset);
            return K_ERR;
        }
        size_t len = end - i;
        out[pos++] = (u8)(offset >> 16);
        out[pos++] = (u8)(offset >> 8);
        out[pos++] = (u8)offset;
        out[pos++] = (u8)(len >> 8);
        out[pos++] = (u8)len;
        memcpy(out + pos, ips->val + i, len);
        pos += len;
        i = end;
    }
    memcpy(out + pos, "EOF", 3);
    pos += 3;
    *data = out;
    *size = pos;
    return K_OK;
}
