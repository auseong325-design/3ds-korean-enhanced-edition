// SD에 이미 저장된 관리 앱의 백업 사본을 다룬다.
#pragma once
#include "savebak.h"

#define K_BACKUP_NAME 32

typedef struct {
    char set[K_FRAG_NAME];  // 세이브 묶음 ID. 패치 백업은 빈 문자열.
    char name[K_BACKUP_NAME];
    bool deleting;
} KBackup;

int k_backup_list(const char *sd, const KPackage *pkg, KBackup **items, size_t *count);
int k_backup_path(const char *sd, const KBackup *item, char out[K_PATH_MAX]);
int k_backup_copy(const char *sd, const KBackup *item, const char *stamp, const KWatch *watch, KBackup *copy);
int k_backup_delete(const char *sd, const KBackup *item);
