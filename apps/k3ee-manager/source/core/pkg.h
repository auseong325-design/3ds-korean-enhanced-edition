// 패키지 색인(pkg/index.txt) — k3ee/package.py가 만든다. 형식 설명도 거기 있다.
#pragma once
#include "ktypes.h"
#include "manifest.h"

#define K_MAX_TITLES 24
#define K_MAX_CONTENTS 8
#define K_MAX_MODULES 48
#define K_MAX_INSTALLS 6
#define K_MAX_FEATURES 48
#define K_MAX_PARTS 6
#define K_MAX_REQUIRES 4
#define K_MAX_CIA_FEATURES 16
#define K_MAX_CIA_ITEMS 6
#define K_MAX_STALE 4
#define K_MAX_TARGET_VERSIONS 4
#define K_MAX_OTHERS 12
#define K_MAX_LUMA 8
#define K_MAX_SAVES 4
#define K_MAX_COMPANIONS 2
#define K_COMPANION_PATHS 2
#define K_LABEL 96
#define K_TEXT 400

// 기능 집합: 비트 번호 = features[] 색인. 조각 집합(u32, K_MAX_FRAGS까지)과 섞어 쓰지 않는다.
typedef u64 KSet;
#define K_BIT(i) ((KSet)1 << (i))
_Static_assert(K_MAX_FEATURES <= 64, "기능 집합은 64비트다");
_Static_assert(K_MAX_FRAGS <= 32, "조각 집합은 32비트다");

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
    u16 alternate_version[K_MAX_TARGET_VERSIONS];
    int alternate_count;
    char target_media;
    bool sysmodule;
    char compatible_locale[7];  // 확인된 Luma 지역·언어 조합, 비어 있으면 허용하지 않는다.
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
    u16 need_version;           // 0이면 설치 여부만 검사한다
} KFeature;

typedef struct {
    u64 tid;
    char media;
    bool rollback;
    bool keep_current;          // 알려진 버전이 설치돼 있으면 다시 설치하지 않는다
    bool remove;                // rollback: CIA를 설치하지 않고 이 타이틀을 지운다(업데이트를 지우면 정발로 돌아가는 경우)
    u16 version;                // rollback: 골라야 할 버전
    u16 alternate_version;      // 공개용 준비 확인에서만 허용하는 두 번째 버전
    char dir[64];               // SD 폴더(루트 기준)
    char label[K_LABEL];
    bool has_known;             // 알려진 빌드(버전·크기·해시)
    u16 known_version;
    u64 known_size;
    u8 known_sha[32];
    u64 known_content;          // 콘텐츠 크기 합(0이면 쓰지 않음). 정발과 버전이 같은 빌드는 설치된 크기로 정발과 가른다
} KCiaItem;

typedef struct {
    char id[K_FRAG_NAME];
    char label[K_LABEL];
    char summary[K_TEXT], note[K_TEXT];
    char rollback_note[K_TEXT]; // 되돌리기 확인 문구(없으면 기본 문구)
    bool new3ds;                // New 닌텐도 3DS 전용
    bool pinned;
    bool required;              // 첫 공개 필수 (설치된 버전을 읽기만 한다)
    int patch_feature;         // 설치 후 적용할 기능 색인. 없으면 -1
    bool patch_optional;       // 이 본체에서 선행 타이틀을 지원할 때만 함께 적용한다
    char hold[K_LABEL];         // 설치 보류 상태(예: 실기 적용 경로 확인 중). 있으면 설치하지 않고 되돌리기만 둔다
    char hold_note[K_TEXT];     // 보류 근거
    u64 base_tid;
    char base_media;
    KCiaItem item[K_MAX_CIA_ITEMS];
    int item_count;
    u64 stale[K_MAX_STALE];
    bool stale_ours[K_MAX_STALE];   // true: 우리 매니페스트가 있을 때만 예전 패치로 본다(다른 프로젝트 파일은 그대로 둔다)
    int stale_count;
} KCiaFeature;

typedef struct {
    char path[64];
    char label[K_LABEL];
} KOther;

// 세이브 백업 대상(색인의 Y 줄, docs/MANAGER.md 8절). 확장 헤더 저장 정보의 시스템 세이브 ID·확장 데이터 ID
typedef struct {
    char id[K_FRAG_NAME];       // 백업 폴더 이름(sdmc:/k3ee/save-backup/<id>/…)
    char label[K_LABEL];
    u64 title;                  // 이 세이브를 쓰는 타이틀(한국판 본편)
    u32 system_save;            // NAND 시스템 세이브 ID(0이면 없음)
    u32 extdata;                // SD 확장 데이터 ID(0이면 없음)
} KSaveSet;

// 함께 쓰는 별도 홈브류(색인의 Z·z 줄). 관리 앱은 SD에 있는지·맞는 앱인지 읽어 보기만 하고, 실행·데이터 변경은 그 앱이 한다
typedef struct {
    char id[K_FRAG_NAME];
    char label[K_LABEL];
    char path[K_COMPANION_PATHS][64];   // SD 안 경로(sdmc: 뒤), 앞의 것부터 찾는다
    int path_count;
    char title[K_LABEL];                // 3DSX SMDH의 짧은 이름(이것이 들어 있어야 이 앱으로 본다)
} KCompanion;

typedef struct {
    char root[K_PATH_MAX];      // 패키지 폴더(…/pkg)
    char build[40];
    bool patch_only;
    unsigned manual_system, manual_all;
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
    KSaveSet save[K_MAX_SAVES];
    int save_count;
    KCompanion companion[K_MAX_COMPANIONS];
    int companion_count;
    u32 luma_tested[K_MAX_LUMA];    // 실기에서 확인한 Luma 버전(K_LUMA_VERSION), 색인의 V 줄
    int luma_tested_count;
} KPackage;

int k_pkg_load(const char *root, KPackage *pkg);
void k_pkg_free(KPackage *pkg);
int k_pkg_find_title(const KPackage *pkg, u64 tid);          // 없으면 -1
void k_pkg_frag_path(const KPackage *pkg, const KModule *m, int frag, char *out);
void k_pkg_file_path(const KPackage *pkg, const KModule *m, const KFile *f, char *out);
