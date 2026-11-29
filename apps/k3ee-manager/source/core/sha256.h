#pragma once
#include "ktypes.h"

typedef struct {
    u32 state[8];
    u64 length;       // 지금까지 넣은 바이트 수
    u8 block[64];
    u32 fill;
} KSha256;

void k_sha256_init(KSha256 *ctx);
void k_sha256_update(KSha256 *ctx, const void *data, size_t size);
void k_sha256_final(KSha256 *ctx, u8 out[32]);
void k_sha256(const void *data, size_t size, u8 out[32]);

void k_hex(const u8 *data, size_t size, char *out);          // out은 size*2+1 바이트
bool k_unhex(const char *text, u8 *out, size_t size);        // text는 정확히 size*2 글자
