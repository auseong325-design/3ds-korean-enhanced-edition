// Luma3DS 호환 점검 — PC의 k3ee/luma_compat.py(scripts/check_luma.py)와 같은 규칙.
//
// Luma를 올리면(Universal-Updater 등) 이 프로젝트가 기대는 동작이 바뀔 수 있다. 실제로 v13.5는 IPS 해석을 엄격하게 바꿔,
// EOF 뒤 꼬리가 0바이트(없음)·3바이트(새 코드 크기)가 아니거나 EOF가 없으면 패치 실패로 loader가 멈춘다(svcBreak).
// - 패키지 색인의 V 줄(실기에서 확인한 Luma 버전)과 지금 Luma 버전을 견준다. 목록에 없으면 알리기만 한다.
// - SD의 luma/titles/*/code.ips와 luma/sysmodules/*.ips(다른 프로젝트 것 포함)를 v13.5 규칙으로 읽어 본다.
#pragma once
#include "ktypes.h"
#include "pkg.h"

#define K_LUMA_VERSION(major, minor, build) ((u32)(major) << 16 | (u32)(minor) << 8 | (u32)(build))
#define K_MAX_IPS_ISSUES 6

typedef struct {
    char path[80];              // SD 기준 경로(luma/…)
    const char *reason;
} KIpsIssue;

typedef struct {
    int checked;                // 읽어 본 IPS 수
    int count;                  // 문제 있는 IPS 수(issue에는 앞의 K_MAX_IPS_ISSUES개만)
    KIpsIssue issue[K_MAX_IPS_ISSUES];
} KIpsReport;

// 색인에 확인한 버전 목록이 없으면(옛 패키지) true. version은 K_LUMA_VERSION.
bool k_luma_tested(const KPackage *pkg, u32 version);
// "13.5.0" 꼴. out은 16바이트 이상.
void k_luma_version_text(u32 version, char *out, size_t size);
// Luma v13.5 규칙으로 읽어 본다. 괜찮으면 NULL, 아니면 까닭(정적 문자열).
const char *k_ips_luma_check(const u8 *data, size_t size);
// sd_root 아래 luma/titles/*/code.ips, luma/sysmodules/*.ips를 모두 읽어 본다.
void k_luma_scan_ips(const char *sd_root, KIpsReport *out);
