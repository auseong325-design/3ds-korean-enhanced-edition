// 관리 앱 핵심 로직의 공통 형. core/ 아래 코드는 libctru 없이 PC에서도 빌드된다(tests/test_manager_core.py).
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __3DS__
#include <3ds/types.h>
#else
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
#endif

#define K_OK 0
#define K_ERR (-1)          // 실패. 사람이 읽을 까닭은 k_error()에 있다
#define K_CANCELLED (-2)    // 사용자가 멈춤

#define K_PATH_MAX 300

// 마지막 오류 문구(한국어). 성공한 호출은 건드리지 않는다.
const char *k_error(void);
void k_set_error(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
