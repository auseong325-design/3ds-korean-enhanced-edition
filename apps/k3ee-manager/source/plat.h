// 본체 쪽 기능: 기기 정보, 타이틀 설치(AM), 네트워크. 핵심 로직(core/)이 부르는 plat_* 함수도 여기서 채운다.
#pragma once
#include "core/feature.h"

typedef struct {
    u8 model;                   // CFG_MODEL_*
    const char *model_name;
    bool is_new3ds;
    u8 region;                  // 5 = 한국
    bool region_ok;
    char firmware[32];          // "11.16.0-42K"
    bool luma;                  // Luma3DS(Rosalina)에서 돌고 있다
    u8 luma_major, luma_minor, luma_build;
    int game_patching;          // 1 켜짐, 0 꺼짐, -1 알 수 없음
    bool am;                    // AM 서비스를 열었다
    bool installed;             // 설치형(CIA)으로 실행됐다(Homebrew Launcher가 아님). core/runmode.h
    bool am_read;               // AM으로 설치된 타이틀을 읽을 수 있다(설치형은 자기 타이틀로 시험해 본다)
    u32 am_read_result;         // 그 시험의 결과 코드(실패했을 때 보여 준다)
    bool sd_ok;                 // SD 카드에 쓸 수 있다
    u64 sd_free, nand_free;     // 0이면 알 수 없음
} PlatInfo;

void plat_init(PlatInfo *info);
void plat_exit(void);
void plat_refresh_space(PlatInfo *info);
void plat_backup_stamp(char *out, size_t size);     // "20261128-213000"
void plat_reboot(void);
