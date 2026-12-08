// 실행 방식: Homebrew Launcher의 3dsx인가, 설치형(CIA, HOME 메뉴에서 실행)인가. docs/MANAGER.md 10절.
// 설치형은 보통 응용 프로그램의 권한만 선언한다(apps/k3ee-manager/cia/k3ee.rsf). 그래서 선언하지 않은 권한이 필요한 일은
// 시도하지 않고 여기서 까닭을 적어 거절한다: 타이틀 설치·삭제(am:net), 네트워크(ac·soc·http), 다른 타이틀의 세이브 읽기.
#pragma once
#include "ktypes.h"

typedef enum { K_LIMIT_INSTALL = 0, K_LIMIT_NETWORK = 1, K_LIMIT_SAVE = 2 } KLimit;

void k_set_installed(bool installed);
bool k_installed(void);
// 설치형이면 k_error()에 까닭을 적고 K_ERR, 아니면 K_OK
int k_installed_refuse(KLimit what);
