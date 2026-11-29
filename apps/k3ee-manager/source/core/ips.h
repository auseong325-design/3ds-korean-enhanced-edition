// IPS(code.ips) 읽기·합치기·쓰기. Luma3DS는 압축을 푼 code.bin에 code.ips를 적용한다.
// 패치를 "고칠 바이트의 집합"으로 다룬다: 합치기는 합집합이고, 같은 자리를 다른 값으로 고치면 충돌이다.
// 원본 code.bin 없이 본체에서 할 수 있고, 결과는 PC 도구(k3ee/ips.py merge_ips)가 만든 것과 같은 바이트를 고친다.
#pragma once
#include "ktypes.h"

#define K_IPS_MAX_BYTES (256 * 1024)     // 한 패치가 고치는 바이트 수의 한계(코드 패치는 보통 수 KB 이하)

typedef struct {
    u32 *off;       // 오름차순, 중복 없음
    u8 *val;
    size_t n;
} KIps;

void k_ips_free(KIps *ips);
int k_ips_parse(const u8 *data, size_t size, KIps *out);
int k_ips_load(const char *path, KIps *out);                         // 파일이 없으면 K_ERR
int k_ips_merge(KIps *dst, const KIps *add, u32 *conflict);          // dst ∪= add. 충돌이면 K_ERR, *conflict = 그 오프셋
bool k_ips_contains(const KIps *whole, const KIps *part);            // part의 모든 바이트가 whole에 같은 값으로 있다
void k_ips_subtract(KIps *dst, const KIps *known);                   // known과 자리·값이 같은 바이트를 dst에서 뺀다
int k_ips_serialize(const KIps *ips, u8 **data, size_t *size);       // *data는 free()
