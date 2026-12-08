// 세이브 백업: 게임의 시스템 세이브·확장 데이터를 표준 FS 아카이브로 **읽기만** 해서 SD의 새 폴더로 복사한다(docs/MANAGER.md 8절).
// 원본(세이브·확장 데이터·title.db·SecureInfo)에는 쓰지 않고, 복원 기능은 없다(복원은 JKSV 등으로 사람이 한다, PLAZA-INSTALL.md).
#pragma once
#include "feature.h"
#include "install.h"
#include "pkg.h"
#include "util.h"

typedef enum { K_SAVE_SYSTEM = 0, K_SAVE_EXTDATA = 1 } KSaveKind;

// ── 본체 쪽(plat_3ds.c) 또는 PC 시험 쪽(host)이 채우는 것 ──
// 읽기 전용으로 연다. 없거나 권한이 없으면 K_ERR + k_error()(어느 API·결과 코드에서 막혔는지 적는다).
int plat_save_open(KSaveKind kind, u32 id, void **archive);
void plat_save_close(void *archive);
int plat_save_list(void *archive, const char *dir, KDirFn fn, void *ctx);        // dir은 "/"로 시작, 이름만 넘긴다
// path 파일을 처음부터 끝까지 K_IO_CHUNK 이하 덩어리로 읽어 fn에 넘긴다. fn이 K_ERR이면 멈춘다.
int plat_save_read(void *archive, const char *path, int (*fn)(void *ctx, const u8 *data, size_t size), void *ctx);
bool plat_title_running(u64 tid);                                                  // 그 타이틀이 지금 실행 중(일시 정지 포함)이면 true
int plat_sd_ready(u64 bytes);                                                      // SD 빈 공간 확인. 모자라면 K_ERR + k_error()

#define K_SAVE_MAX_FILES 64

typedef struct {
    char path[K_PATH_MAX];      // 백업 폴더 안 상대 경로(system/… 또는 extdata/…)
    u64 size;
    u8 sha[32];
} KSaveFile;

typedef struct {
    char folder[K_PATH_MAX];    // 만든 백업 폴더(성공했을 때)
    KSaveFile file[K_SAVE_MAX_FILES];
    int count;
    u64 bytes;
} KSaveReport;

// set의 세이브를 sd_root/k3ee/save-backup/<set.id>/<stamp>(같은 이름이 있으면 -2, -3 …)에 복사한다.
// 순서: 원본 목록·크기 → SD 빈 공간 → <폴더>.partial에 덩어리 복사(원본 SHA-256을 읽으며 계산) → 쓴 파일을 다시 읽어 대조 →
// manifest.txt(파일·크기·SHA-256) → 이름을 바꿔 끝낸다. 실패하면 이번에 만든 .partial만 지운다(전에 만든 백업은 건드리지 않는다).
// watch(없어도 됨): 진행(바이트)을 알리고, 멈춤을 고르면 .partial을 지우고 K_CANCELLED.
int k_save_backup(const char *sd_root, const KSaveSet *set, const char *stamp, const KWatch *watch, KSaveReport *report);

// 백업해도 되는지: 한국판 본체, 타이틀이 본체(NAND)에 있음, 그 타이틀이 실행 중이 아님. 안 되면 K_ERR + k_error()
int k_save_check(const KState *state, const KSaveSet *set);
