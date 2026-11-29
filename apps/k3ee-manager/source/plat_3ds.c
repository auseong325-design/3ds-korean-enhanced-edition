#include "plat.h"

#include <3ds.h>
#include <malloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "core/util.h"

#define SOC_BUFFER_SIZE 0x100000
#define REGION_KOR 5

static bool g_am, g_region_ok, g_soc, g_ac, g_ptmu, g_cfgu;
static u32 *g_soc_buffer;

static FS_MediaType media_type(char media)
{
    return media == 'N' ? MEDIATYPE_NAND : MEDIATYPE_SD;
}

static const char *model_name(u8 model)
{
    switch (model) {
    case CFG_MODEL_3DS: return "닌텐도 3DS";
    case CFG_MODEL_3DSXL: return "닌텐도 3DS XL";
    case CFG_MODEL_N3DS: return "New 닌텐도 3DS";
    case CFG_MODEL_2DS: return "닌텐도 2DS";
    case CFG_MODEL_N3DSXL: return "New 닌텐도 3DS XL";
    case CFG_MODEL_N2DSXL: return "New 닌텐도 2DS XL";
    default: return "알 수 없는 기종";
    }
}

// luma/config.ini의 "enable_game_patching = 1". Luma3DS 13부터 이 형식이다. 못 읽으면 -1.
static int read_game_patching(void)
{
    u8 *data;
    size_t size;
    if (k_read_file("sdmc:/luma/config.ini", &data, &size, 256 * 1024) != K_OK)
        return -1;
    int value = -1;
    char *text = realloc(data, size + 1);
    if (!text) {
        free(data);
        return -1;
    }
    text[size] = 0;
    char *key = strstr(text, "enable_game_patching");
    if (key) {
        char *equals = strchr(key, '=');
        char *line_end = strchr(key, '\n');
        if (equals && (!line_end || equals < line_end)) {
            equals++;
            while (*equals == ' ' || *equals == '\t')
                equals++;
            if (*equals == '0' || *equals == '1')
                value = *equals - '0';
        }
    }
    free(text);
    return value;
}

void plat_refresh_space(PlatInfo *info)
{
    FS_ArchiveResource resource;
    info->sd_free = info->nand_free = 0;
    if (R_SUCCEEDED(FSUSER_GetArchiveResource(&resource, SYSTEM_MEDIATYPE_SD)))
        info->sd_free = (u64)resource.clusterSize * resource.freeClusters;
    if (R_SUCCEEDED(FSUSER_GetArchiveResource(&resource, SYSTEM_MEDIATYPE_CTR_NAND)))
        info->nand_free = (u64)resource.clusterSize * resource.freeClusters;
}

void plat_init(PlatInfo *info)
{
    memset(info, 0, sizeof(*info));
    info->game_patching = -1;
    info->model = 0xFF;
    info->region = 0xFF;

    g_cfgu = R_SUCCEEDED(cfguInit());
    if (g_cfgu) {
        CFGU_GetSystemModel(&info->model);
        CFGU_SecureInfoGetRegion(&info->region);
    }
    info->model_name = model_name(info->model);
    // 기종은 두 가지로 본다: APT의 New 3DS 여부(권한 문제로 실패할 수 있다)와 기종 번호
    bool apt_new = false;
    if (R_SUCCEEDED(APT_CheckNew3DS(&apt_new)))
        info->is_new3ds = apt_new;
    if (info->model == CFG_MODEL_N3DS || info->model == CFG_MODEL_N3DSXL || info->model == CFG_MODEL_N2DSXL)
        info->is_new3ds = true;
    info->region_ok = info->region == REGION_KOR;
    g_region_ok = info->region_ok;

    OS_VersionBin nver, cver;
    if (R_FAILED(osGetSystemVersionDataString(&nver, &cver, info->firmware, sizeof(info->firmware))))
        snprintf(info->firmware, sizeof(info->firmware), "알 수 없음");

    s64 value = 0;
    if (R_SUCCEEDED(svcGetSystemInfo(&value, 0x10000, 0)) && value != 0) {
        info->luma = true;
        info->luma_major = GET_VERSION_MAJOR((u32)value);
        info->luma_minor = GET_VERSION_MINOR((u32)value);
        info->luma_build = GET_VERSION_REVISION((u32)value);
    }
    info->game_patching = read_game_patching();

    g_am = R_SUCCEEDED(amInit());
    info->am = g_am;
    g_ptmu = R_SUCCEEDED(ptmuInit());
    info->sd_ok = k_mkdirs("sdmc:/k3ee") == K_OK;
    plat_refresh_space(info);
}

void plat_exit(void)
{
    if (g_soc) {
        socExit();
        g_soc = false;
    }
    free(g_soc_buffer);
    g_soc_buffer = NULL;
    if (g_ac)
        acExit();
    if (g_ptmu)
        ptmuExit();
    if (g_am)
        amExit();
    if (g_cfgu)
        cfguExit();
}

void plat_backup_stamp(char *out, size_t size)
{
    time_t now = time(NULL);
    struct tm *tm = localtime(&now);
    if (!tm || strftime(out, size, "%Y%m%d-%H%M%S", tm) == 0)
        snprintf(out, size, "backup");
}

void plat_reboot(void)
{
    APT_HardwareResetAsync();
}

// ── core가 부르는 것 ──

// 타이틀 정보를 묻는다. 성공이라고 답해도 돌려준 정보의 타이틀 ID가 물은 것과 같을 때만 믿는다
// (없는 타이틀에 성공을 돌려주며 정보를 채우지 않는 구현이 있다 — Azahar의 업데이트·추가 콘텐츠 조회에서 겪음).
static bool query_title(Result (*query)(FS_MediaType, u64 *, AM_TitleInfo *), FS_MediaType type, u64 tid, u16 *version)
{
    AM_TitleInfo info;
    memset(&info, 0, sizeof(info));
    if (R_FAILED(query(type, &tid, &info)) || info.titleID != tid)
        return false;
    *version = info.version;
    return true;
}

static Result query_program(FS_MediaType type, u64 *tid, AM_TitleInfo *info)
{
    return AM_GetTitleInfo(type, 1, tid, info);
}

static Result query_dlc(FS_MediaType type, u64 *tid, AM_TitleInfo *info)
{
    return AMAPP_GetDLCTitleInfos(info, tid, 1, type);
}

static Result query_patch(FS_MediaType type, u64 *tid, AM_TitleInfo *info)
{
    return AMAPP_GetPatchTitleInfos(info, tid, 1, type);
}

bool plat_title_version(char media, u64 tid, u16 *version)
{
    if (!g_am)
        return false;
    FS_MediaType type = media_type(media);
    if (query_title(query_program, type, tid, version))
        return true;
    // 업데이트·추가 콘텐츠는 전용 조회만 받는 본체가 있을 수 있어 한 번 더 물어본다
    u32 high = (u32)(tid >> 32);
    if (high == 0x0004008C)
        return query_title(query_dlc, type, tid, version);
    if (high == 0x0004000E)
        return query_title(query_patch, type, tid, version);
    return false;
}

int plat_delete_title(char media, u64 tid)
{
    if (!g_am || !g_region_ok) {
        k_set_error("이 본체에서는 타이틀을 지울 수 없습니다");
        return K_ERR;
    }
    Result result = AM_DeleteTitle(media_type(media), tid);
    if (R_FAILED(result)) {
        k_set_error("타이틀을 지우지 못했습니다(%016llX, %08lX)", (unsigned long long)tid, (unsigned long)result);
        return K_ERR;
    }
    AM_DeleteTicket(tid);       // 티켓이 없으면 실패해도 된다
    return K_OK;
}

int plat_install_ready(char media, u64 bytes)
{
    if (!g_am || !g_region_ok) {
        k_set_error("이 본체에서는 타이틀을 설치할 수 없습니다");
        return K_ERR;
    }
    u8 level = 5, charging = 1;
    if (g_ptmu && R_SUCCEEDED(PTMU_GetBatteryLevel(&level)) && R_SUCCEEDED(PTMU_GetBatteryChargeState(&charging)) &&
        level <= 1 && !charging) {
        k_set_error("배터리가 얼마 남지 않았습니다. 충전기를 꽂은 뒤 다시 하십시오(설치 중 전원이 꺼지면 위험합니다)");
        return K_ERR;
    }
    FS_ArchiveResource resource;
    FS_SystemMediaType where = media == 'N' ? SYSTEM_MEDIATYPE_CTR_NAND : SYSTEM_MEDIATYPE_SD;
    if (R_SUCCEEDED(FSUSER_GetArchiveResource(&resource, where))) {
        u64 free_bytes = (u64)resource.clusterSize * resource.freeClusters;
        u64 margin = media == 'N' ? 2 * 1024 * 1024 : 16 * 1024 * 1024;
        if (free_bytes < bytes + margin) {
            k_set_error("%s의 빈 공간이 모자랍니다(필요 %llu KB, 남음 %llu KB)", media == 'N' ? "본체 저장 메모리" : "SD 카드",
                        (unsigned long long)((bytes + margin) / 1024), (unsigned long long)(free_bytes / 1024));
            return K_ERR;
        }
    }
    return K_OK;
}

int plat_net_ready(void)
{
    if (!g_ac)
        g_ac = R_SUCCEEDED(acInit());
    u32 wifi = 0;
    if (!g_ac || R_FAILED(ACU_GetWifiStatus(&wifi)) || wifi == 0) {
        k_set_error("인터넷에 연결돼 있지 않습니다. 무선 통신을 켜고 본체 설정의 인터넷 설정을 확인하십시오");
        return K_ERR;
    }
    if (!g_soc) {
        if (!g_soc_buffer)
            g_soc_buffer = memalign(0x1000, SOC_BUFFER_SIZE);
        if (!g_soc_buffer) {
            k_set_error("메모리가 모자랍니다(네트워크)");
            return K_ERR;
        }
        Result result = socInit(g_soc_buffer, SOC_BUFFER_SIZE);
        if (R_FAILED(result)) {
            k_set_error("네트워크를 준비하지 못했습니다(%08lX)", (unsigned long)result);
            return K_ERR;
        }
        g_soc = true;
    }
    return K_OK;
}

// 설치 창구: AM의 CIA 설치. 같은 타이틀이 있으면 먼저 지운다 — AM은 있는 타이틀 위에 다른 버전을 받지 않는다(FBI와 같은 순서).
static Handle g_cia;
static u64 g_cia_offset;
static bool g_cia_open;

static int sink_begin(void *ctx, char media, u64 tid)
{
    (void)ctx;
    if (!g_am || !g_region_ok || g_cia_open) {
        k_set_error("설치를 시작할 수 없습니다");
        return K_ERR;
    }
    FS_MediaType type = media_type(media);
    u16 version;
    if (plat_title_version(media, tid, &version)) {
        AM_DeleteTitle(type, tid);
        AM_DeleteTicket(tid);
        if (type == MEDIATYPE_SD)
            AM_QueryAvailableExternalTitleDatabase(NULL);
    }
    Result result = AM_StartCiaInstall(type, &g_cia);
    if (R_FAILED(result)) {
        k_set_error("설치를 시작하지 못했습니다(%08lX)", (unsigned long)result);
        return K_ERR;
    }
    g_cia_offset = 0;
    g_cia_open = true;
    return K_OK;
}

static int sink_write(void *ctx, const void *data, u32 size)
{
    (void)ctx;
    u32 written = 0;
    Result result = FSFILE_Write(g_cia, &written, g_cia_offset, data, size, 0);
    if (R_FAILED(result) || written != size) {
        k_set_error("설치 중 쓰기에 실패했습니다(%08lX)", (unsigned long)result);
        return K_ERR;
    }
    g_cia_offset += size;
    return K_OK;
}

static void sink_cancel(void *ctx)
{
    (void)ctx;
    if (g_cia_open)
        AM_CancelCIAInstall(g_cia);
    g_cia_open = false;
}

static int sink_finish(void *ctx)
{
    (void)ctx;
    Result result = AM_FinishCiaInstall(g_cia);
    g_cia_open = false;
    if (R_FAILED(result)) {
        k_set_error("설치를 마치지 못했습니다(%08lX). Luma3DS의 서명 패치가 켜져 있는지 확인하십시오", (unsigned long)result);
        return K_ERR;
    }
    return K_OK;
}

const KSink plat_sink = {sink_begin, sink_write, sink_finish, sink_cancel, NULL};
