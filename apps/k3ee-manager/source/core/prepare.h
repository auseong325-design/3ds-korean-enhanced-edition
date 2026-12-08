#pragma once
#include "install.h"

// SD의 recipe.k3p와 input1.cia …를 읽어 검증된 설치 파일 하나를 같은 폴더에 만든다.
int k_prepare_cia(const char *directory, u64 free_bytes, const KWatch *watch);
