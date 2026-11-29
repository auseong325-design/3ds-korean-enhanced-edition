// SD의 luma/titles/<TID>/ 폴더 한 개(= 모듈 하나)를 살피고, 원하는 상태로 맞춘다.
//
// 원칙(PC 배포 도구 k3ee/deploy.py와 같다)
// - 올린 파일은 .k3ee-manifest.json에 적는다. 거기 적힌 파일만 우리 것이다.
// - 다른 프로젝트의 code.ips는 지우지 않는다. code.ips.before-k3ee로 보관하고, 켠 조각과 합친 것을 code.ips로 쓴다.
//   같은 자리를 다르게 고치면 아무것도 쓰지 않고 알린다.
// - 병합한 뒤 다른 프로젝트가 code.ips를 새로 덮어쓰면(업데이트) 그것을 새 보관본으로 삼아 다시 합친다.
//   지웠으면(제거) 보관본도 치우고 우리 조각만 쓴다.
// - 우리 것이 아닌 RomFS 파일과 겹치면 덮어쓰지 않는다(force일 때만 백업 후 덮어쓴다).
// - 지우거나 덮어쓰는 남의 파일은 <SD>/k3ee/backup/<시각>/ 아래 같은 경로에 먼저 복사한다.
#pragma once
#include "ktypes.h"
#include "pkg.h"

#define K_BASE_SUFFIX ".before-k3ee"

// 켜면 로더가 멈추거나 패치가 어긋날 수 있는, 같은 폴더의 다른 파일들
#define K_HAZ_BPS 1u        // code.bps / code.ups: Luma가 자체 패치를 거는 타이틀에서 로더가 멈춘다(TESTING T1)
#define K_HAZ_CODEBIN 2u    // code.bin / exheader.bin: 코드가 통째로 바뀌어 IPS 주소가 맞지 않는다
#define K_HAZ_LOCALE 4u     // locale.txt: 지역을 속이면 오류 문구 아카이브를 못 찾아 죽는다(ANALYSIS 4절)
#define K_HAZ_ROMFS 8u      // 이 모듈은 RomFS 파일이 없는데 romfs 폴더가 있다(LayeredFS를 못 쓰는 타이틀이면 로더가 멈춘다, TESTING T9)

typedef struct {
    char sd_root[K_PATH_MAX];       // "sdmc:" 또는 시험 폴더
    char backup_dir[K_PATH_MAX];    // 이번 실행의 백업 폴더
    bool force;
} KEnv;

typedef struct {
    bool manifest_bad;          // 매니페스트가 깨져 읽을 수 없다
    bool code_exists;           // SD에 code.ips가 있다
    bool code_recorded;         // 매니페스트에 code.ips가 적혀 있다
    bool code_intact;           // 있고, 적힌 해시와 같다
    bool code_unreadable;       // 있지만 IPS로 읽을 수 없다
    bool base_exists;           // code.ips.before-k3ee가 있다
    bool foreign_bytes;         // code.ips(또는 보관본)에 다른 프로젝트의 바이트가 있다
    u32 frags_wanted;           // 켜 둔 조각(매니페스트에 적힌 것 ∪ 지금 들어 있는 것)
    u32 frags_present;          // 지금 code.ips에 실제로 들어 있는 조각
    int files_total, files_ok, files_missing, files_stale, files_foreign;
    int files_recorded;         // 매니페스트에 적힌 파일 수(code.ips 제외)
    u32 hazards;
} KModState;

typedef void (*KLogFn)(const char *line);
void k_set_log(KLogFn fn);
// 파일을 하나 처리할 때마다 불린다(화면 갱신용). what은 하고 있는 일
typedef void (*KTickFn)(const char *what, int done, int total);
void k_set_tick(KTickFn fn);
void k_tick(const char *what, int done, int total);
void k_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

void k_title_dir(const KEnv *env, u64 luma_tid, char *out);
int k_module_scan(const KEnv *env, const KPackage *pkg, int module, bool deep, KModState *out);
// 모듈 폴더를 원하는 상태로 맞춘다. 충돌이 있어 일부를 건너뛰었으면 *conflicts에 그 수를 더한다.
int k_module_apply(const KEnv *env, const KPackage *pkg, int module, u32 want_frags, bool want_files, int *conflicts);
