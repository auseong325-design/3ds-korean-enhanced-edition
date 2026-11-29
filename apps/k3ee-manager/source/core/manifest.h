// luma/titles/<TID>/.k3ee-manifest.json — 이 프로젝트가 그 폴더에 올린 파일과 해시.
// PC 배포 도구(k3ee/deploy.py)와 같은 파일을 읽고 쓴다: {"files": {경로: sha256}}. 관리 앱은 켠 코드 조각 이름("fragments")도 적는다.
#pragma once
#include "ktypes.h"

#define K_MANIFEST_NAME ".k3ee-manifest.json"
#define K_MAX_FRAGS 8
#define K_FRAG_NAME 24

typedef struct {
    char *path;
    char sha[65];
} KManEntry;

typedef struct {
    KManEntry *entry;
    int count, cap;
    bool has_fragments;                       // "fragments" 키가 있었다(관리 앱이 쓴 매니페스트)
    char fragment[K_MAX_FRAGS][K_FRAG_NAME];
    int fragment_count;
} KManifest;

int k_manifest_load(const char *path, KManifest *m);      // 파일이 없으면 빈 매니페스트로 K_OK. 형식이 깨졌으면 K_ERR
int k_manifest_save(const char *path, const KManifest *m);  // 파일 목록이 비면 매니페스트 파일을 지운다
void k_manifest_free(KManifest *m);
const char *k_manifest_get(const KManifest *m, const char *path);   // 없으면 NULL
int k_manifest_set(KManifest *m, const char *path, const u8 sha[32]);
void k_manifest_del(KManifest *m, const char *path);
