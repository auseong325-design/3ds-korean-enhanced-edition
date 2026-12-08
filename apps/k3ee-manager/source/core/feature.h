// 기능 단위의 상태 보기와 켜기·끄기. 화면(ui)과 PC 시험(host)이 같이 쓴다.
#pragma once
#include "install.h"
#include "ktypes.h"
#include "luma.h"
#include "lumacheck.h"
#include "pkg.h"

// ── 본체 쪽(plat_3ds.c) 또는 PC 시험 쪽(host)이 채우는 것 ──
bool plat_title_version(char media, u64 tid, u16 *version);     // 설치돼 있으면 true
bool plat_title_size(char media, u64 tid, u64 *size);           // 설치된 타이틀 크기(AM). 알 수 없으면 false
bool plat_title_ticket(u64 tid);                                 // 이 본체(지금 켠 NAND)에 그 타이틀의 티켓이 있다(알 수 없으면 true)
int plat_delete_title(char media, u64 tid);
extern const KSink plat_sink;                                    // 설치 창구(본체: AM)
int plat_install_ready(char media, u64 bytes);                  // 설치 전 확인(배터리·빈 공간). 안 되면 K_ERR + k_error()
int plat_net_ready(void);                                       // 인터넷으로 받기 전 확인(무선 연결·소켓 준비)

typedef enum { K_ST_OFF, K_ST_ON, K_ST_PARTIAL, K_ST_BLOCKED } KStatus;

typedef struct {
    KStatus status;
    bool enabled;               // 이 기능의 패치가 SD에 올라가 있다(일부만이라도)
    bool repair;                // 켜 둔 상태인데 손볼 곳이 있다
    int titles_total, titles_ok, titles_missing, titles_wrong;
    u32 hazards;                // 구성 모듈들의 K_HAZ_* 합
    char reason[K_TEXT];        // 쓸 수 없거나 손볼 곳이 있는 까닭
} KFeatState;

typedef struct {
    KStatus status;
    bool base_present;
    bool found[K_MAX_CIA_ITEMS];            // SD에 CIA 파일이 있다
    char file[K_MAX_CIA_ITEMS][K_PATH_MAX];
    u16 file_version[K_MAX_CIA_ITEMS];
    u64 file_size[K_MAX_CIA_ITEMS];
    bool installed[K_MAX_CIA_ITEMS];
    u16 installed_version[K_MAX_CIA_ITEMS];
    bool no_ticket;                         // SD에는 설치돼 있는데 이 본체에 티켓이 없는 타이틀이 있다(다른 NAND에서 설치한 것)
    bool stale[K_MAX_STALE];                // 남아 있으면 안 되는 luma/titles 폴더가 있다
    bool can_install, can_rollback;
    bool held;                              // 설치 보류 항목(패키지의 H 줄): 설치는 막고, 이미 설치된 것만 되돌린다
    bool held_present;                      // 보류 항목인데 업데이트가 본체에 설치돼 있다
    char reason[K_TEXT];
} KCiaState;

typedef struct {
    KEnv env;
    KPackage *pkg;
    KCdn cdn;
    bool is_new3ds;
    bool region_ok;             // 한국판 본체
    // k_scan이 채운다
    KModState mod[K_MAX_MODULES];
    bool target_present[K_MAX_MODULES];
    u16 target_version[K_MAX_MODULES];
    bool title_present[K_MAX_TITLES];
    u16 title_version[K_MAX_TITLES];
    KFeatState feat[K_MAX_FEATURES];
    KCiaState cia[K_MAX_CIA_FEATURES];
    bool other_present[K_MAX_OTHERS];
    KIpsReport ips;             // SD의 모든 IPS를 지금 Luma 규칙으로 읽어 본 결과(lumacheck.h)
} KState;

int k_scan(KState *s, bool deep);
// 기능을 켠다(먼저 필요한 기능 포함). 필요한 타이틀을 설치하고 패치를 올린다. *conflicts = 충돌로 건너뛴 파일 수
int k_feature_enable(KState *s, int feature, const KWatch *watch, int *conflicts);
// 기능을 끈다(이 기능에 기대는 기능 포함). delete_titles면 다른 켠 기능이 쓰지 않는 설치 타이틀도 지운다
int k_feature_disable(KState *s, int feature, bool delete_titles, int *conflicts);
KSet k_feature_dependents(const KState *s, int feature);          // 함께 꺼질 기능 비트(자기 포함)
KSet k_feature_closure(const KState *s, int feature);             // 함께 켜질 기능 비트(자기 포함)
u64 k_feature_download_size(const KState *s, KSet features);      // 새로 받아야 할 타이틀 크기 합
int k_install_recommended(KState *s, const KWatch *watch, int *conflicts);
bool k_feature_can_recommend(const KState *s, int feature);
int k_repair(KState *s, const KWatch *watch, int *conflicts);
int k_remove_all(KState *s, bool delete_titles, int *conflicts);
int k_module_clear_hazards(KState *s, int module);               // 위험 파일을 백업 폴더로 치운다

int k_cia_install(KState *s, int cia, bool rollback, const KWatch *watch);
int k_stale_set_aside(KState *s, int cia);                       // 남은 luma/titles 폴더를 백업 폴더로 옮긴다
