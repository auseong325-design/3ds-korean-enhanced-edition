// 실행 방식(runmode.h).
#include "runmode.h"

static bool g_installed;

void k_set_installed(bool installed)
{
    g_installed = installed;
}

bool k_installed(void)
{
    return g_installed;
}

int k_installed_refuse(KLimit what)
{
#ifdef K3EE_RELEASE
    if (what == K_LIMIT_INSTALL || what == K_LIMIT_NETWORK) {
        k_set_error("패치 대상 타이틀은 본체에서 직접 준비하십시오.");
        return K_ERR;
    }
#endif
    if (!g_installed)
        return K_OK;
    static const char *const WHAT[] = {
        "타이틀 설치·삭제",
        "인터넷 연결(닌텐도 업데이트 서버에서 받기)",
        "다른 소프트의 세이브 읽기",
    };
    k_set_error("설치형(HOME 메뉴에서 연 관리 앱)은 %s 권한을 선언하지 않아 하지 않습니다. "
                "Homebrew Launcher에서 k3ee.3dsx로 실행해 하십시오",
                WHAT[what]);
    return K_ERR;
}
