// 함께 쓰는 별도 홈브류(지금은 배지 시험 앱 k3ee-badge.3dsx) 찾기. docs/MANAGER.md 9절.
// SD의 정해진 자리에서 3DSX 머리와 SMDH 이름만 읽어 이 프로젝트의 그 앱인지 본다. 아무것도 쓰거나 실행하지 않는다.
// libctru 2.7.0에는 홈브류에서 다른 3dsx를 바로 여는 API가 없어(envSetNextLoad 없음, aptSetChainloader는 설치된 타이틀만),
// 관리 앱은 그 앱을 직접 열지 않고 Homebrew Launcher에서 고르도록 안내한다.
#pragma once
#include "pkg.h"

typedef enum { K_COMP_MISSING = 0, K_COMP_OTHER = 1, K_COMP_OK = 2 } KCompStatus;

typedef struct {
    KCompStatus status;
    char path[K_PATH_MAX];      // 찾은 파일(sd_root 포함). MISSING이면 첫 후보 자리
    u64 size;
    char reason[200];           // OTHER일 때 까닭
} KCompanionState;

// 후보 자리를 앞에서부터 본다. 맞는 앱이 하나라도 있으면 OK, 파일은 있는데 다른 것뿐이면 OTHER, 없으면 MISSING.
void k_companion_check(const char *sd_root, const KCompanion *app, KCompanionState *out);
