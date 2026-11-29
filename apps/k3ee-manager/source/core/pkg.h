// 패키지 색인(pkg/index.txt) — k3ee/package.py가 만든다. 형식 설명도 거기 있다.
#pragma once
#include "ktypes.h"
#include "manifest.h"

#define K_MAX_TITLES 24
#define K_MAX_CONTENTS 8
#define K_MAX_MODULES 16
#define K_MAX_INSTALLS 6
#define K_MAX_FEATURES 16
#define K_MAX_PARTS 6
#define K_MAX_REQUIRES 4
#define K_MAX_CIA_FEATURES 6
#define K_MAX_CIA_ITEMS 6
#define K_MAX_STALE 4
#define K_MAX_OTHERS 12
#define K_MAX_LUMA 8
#define K_LABEL 96
#define K_TEXT 400

typedef struct {
    char id[9];
    u16 index;
    u64 size;
    u8 sha[32];
} KContent;

typedef struct {
    u64 tid;
    u16 version;
    char media;                 // 'N' NAND, 'S' SD
    u64 total;                  // 콘텐츠 크기 합
    char name[K_LABEL];
    u32 tmd_size, cetk_size;
    u8 tmd_sha[32], cetk_sha[32];
    int content_count;
    KContent content[K_MAX_CONTENTS];
} KTitle;

typedef struct {
    u32 size;
    u8 sha[32];
    char *path;                 // luma/titles/<Luma 폴더>/ 아래 경로
} KFile;

typedef struct {
    char name[K_FRAG_NAME];
    u32 size;
    u8 sha[32];
} KFrag;

typedef struct {
    char name[K_FRAG_NAME];
    u64 luma_tid;               // SD의 luma/titles 폴더 이름(프로그램 ID)
    u64 target_tid;             // 패치 대상 타이틀
    u16 target_version;
    char target_media;
    char label[K_LABEL];
    KFile *file;
    int file_count, file_cap;
    KFrag frag[K_MAX_FRAGS];
    int frag_count;
    int install[K_MAX_INSTALLS];   // titles[] 색인
    int install_count;
} KModule;

typedef struct {
    int module;
    u32 frags;                  // 조각 비트(모듈의 frag[] 색인)
} KPart;

typedef struct {
    char id[K_FRAG_NAME];
    char label[K_LABEL];
    char summary[K_TEXT], note[K_TEXT];
    bool recommended, new3ds;
    KPart part[K_MAX_PARTS];
    int part_count;
    int require[K_MAX_REQUIRES];   // features[] 색인
    int require_count;
    u64 need_tid;               // 0이 아니면: 이 타이틀이 있을 때만 뜻이 있다
    char need_media;
} KFeature;

typedef struct {
    u64 tid;
    char media;
    bool rollback;
    bool remove;                // rollback: CIA를 설치하지 않고 이 타이틀을 지운다(업데이트를 지우면 정발로 돌아가는 경우)
    u16 version;                // rollback: 골라야 할 버전
    char dir[64];               // SD 폴더(루트 기준)
    char label[K_LABEL];
    bool has_known;             // 알려진 빌드(버전·크기·해시)
    u16 known_version;
    u64 known_size;
    u8 known_sha[32];
} KCiaItem;

typedef struct {
    char id[K_FRAG_NAME];
    char label[K_LABEL];
    char summary[K_TEXT], note[K_TEXT];
    char rollback_note[K_TEXT]; // 되돌리기 확인 문구(없으면 기본 문구)
    bool new3ds;                // New 닌텐도 3DS 전용
    u64 base_tid;
    char base_media;
    KCiaItem item[K_MAX_CIA_ITEMS];
    int item_count;
    u64 stale[K_MAX_STALE];
    int stale_count;
} KCiaFeature;

typedef struct {
    char path[64];
    char label[K_LABEL];
} KOther;

typedef struct {
    char root[K_PATH_MAX];      // 패키지 폴더(…/pkg)
    char build[40];
    KTitle title[K_MAX_TITLES];
    int title_count;
    KModule module[K_MAX_MODULES];
    int module_count;
    KFeature feature[K_MAX_FEATURES];
    int feature_count;
    KCiaFeature cia[K_MAX_CIA_FEATURES];
    int cia_count;
    KOther other[K_MAX_OTHERS];
    int other_count;
    u32 luma_tested[K_MAX_LUMA];    // 실기에서 확인한 Luma 버전(K_LUMA_VERSION), 색인의 V 줄
    int luma_tested_count;
} KPackage;

int k_pkg_load(const char *root, KPackage *pkg);
void k_pkg_free(KPackage *pkg);
int k_pkg_find_title(const KPackage *pkg, u64 tid);          // 없으면 -1
void k_pkg_frag_path(const KPackage *pkg, const KModule *m, int frag, char *out);
void k_pkg_file_path(const KPackage *pkg, const KModule *m, const KFile *f, char *out);
