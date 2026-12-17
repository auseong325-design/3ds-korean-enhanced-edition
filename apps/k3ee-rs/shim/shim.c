// libctru·citro2d 접착 코드(shim.h). 판단·상태·화면 구성은 모두 Rust에 있다.
#include "shim.h"

#include <arpa/inet.h>
#include <citro2d.h>
#include <errno.h>
#include <fcntl.h>
#include <malloc.h>
#include <netdb.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>

u32 __stacksize__ = 0x20000; // 주 스레드 스택(기본 32 KiB보다 넉넉히)

// ── 화면 ────────────────────────────────────────────────────────────────
enum { ICON_SLOTS = 8, ICON_TEX = 64, ICON_PIXELS = ICON_TEX * ICON_TEX };

static C3D_RenderTarget *g_top, *g_bottom;
static C2D_TextBuf g_buf;
static float g_font_scale;
static struct {
    C3D_Tex texture;
    bool made;
} g_icons[ICON_SLOTS];
// 48×48 아이콘은 64×64 GPU 텍스처의 아래쪽 영역에 들어간다
static const Tex3DS_SubTexture ICON_SUB = {.width = 48, .height = 48, .left = 0.0f, .top = 0.75f, .right = 0.75f, .bottom = 0.0f};

int ks_gfx_init(void)
{
    gfxInitDefault();
    if (!C3D_Init(C3D_DEFAULT_CMDBUF_SIZE) || !C2D_Init(C2D_DEFAULT_MAX_OBJECTS))
        return 0;
    C2D_Prepare();
    g_top = C2D_CreateScreenTarget(GFX_TOP, GFX_LEFT);
    g_bottom = C2D_CreateScreenTarget(GFX_BOTTOM, GFX_LEFT);
    g_buf = C2D_TextBufNew(4096);
    if (!g_top || !g_bottom || !g_buf || R_FAILED(fontEnsureMapped()))
        return 0;
    // citro2d는 글꼴의 칸 높이를 30으로 맞춰 그린다(지역마다 공유 글꼴의 칸 높이가 다르다)
    u8 cell = fontGetGlyphInfo(NULL)->cellHeight;
    g_font_scale = cell ? 30.0f / cell : 1.0f;
    return 1;
}

void ks_gfx_exit(void)
{
    // 프레임 시작은 이전 GPU 큐를 비울 때까지 기다린다(텍스처를 지우기 전에 큐를 비운다)
    if (C3D_FrameBegin(0))
        C3D_FrameEnd(0);
    for (int i = 0; i < ICON_SLOTS; i++)
        if (g_icons[i].made)
            C3D_TexDelete(&g_icons[i].texture);
    if (g_buf)
        C2D_TextBufDelete(g_buf);
    C2D_Fini();
    C3D_Fini();
    gfxExit();
}

int ks_frame_begin(void)
{
    if (!C3D_FrameBegin(C3D_FRAME_SYNCDRAW))
        return 0;
    C2D_TextBufClear(g_buf);
    return 1;
}

void ks_scene(int bottom, u32 color)
{
    C3D_RenderTarget *target = bottom ? g_bottom : g_top;
    C2D_TargetClear(target, color);
    C2D_SceneBegin(target);
}

void ks_frame_end(void)
{
    C3D_FrameEnd(0);
}

void ks_rect(float x, float y, float z, float w, float h, u32 color)
{
    C2D_DrawRectSolid(x, y, z, w, h, color);
}

void ks_gradient(float x, float y, float z, float w, float h, u32 top, u32 bottom)
{
    C2D_DrawRectangle(x, y, z, w, h, top, top, bottom, bottom);
}

void ks_text(float x, float y, float size, u32 color, const char *text, u32 length)
{
    char line[320];
    if (length >= sizeof(line))
        length = sizeof(line) - 1;
    memcpy(line, text, length);
    line[length] = 0;
    C2D_Text parsed;
    if (!C2D_TextParse(&parsed, g_buf, line))
        return; // 글자 버퍼가 찼다: 이 줄은 건너뛴다
    C2D_TextOptimize(&parsed);
    C2D_DrawText(&parsed, C2D_WithColor, x, y, 0.5f, size, size, color);
}

float ks_glyph_width(u32 code)
{
    charWidthInfo_s *info = fontGetCharWidthInfo(NULL, fontGlyphIndexFromCodePoint(NULL, code));
    return info ? info->charWidth * g_font_scale : 0;
}

float ks_line_feed(void)
{
    return fontGetInfo(NULL)->lineFeed * g_font_scale;
}

int ks_icon_upload(int slot, const u8 *bytes, int bytes_per_pixel)
{
    if (slot < 0 || slot >= ICON_SLOTS)
        return 0;
    C3D_Tex *texture = &g_icons[slot].texture;
    if (!g_icons[slot].made) {
        if (!C3D_TexInit(texture, ICON_TEX, ICON_TEX, GPU_RGBA8))
            return 0;
        C3D_TexSetFilter(texture, GPU_NEAREST, GPU_NEAREST);
        C3D_TexSetWrap(texture, GPU_CLAMP_TO_EDGE, GPU_CLAMP_TO_EDGE);
        g_icons[slot].made = true;
    }
    if (bytes_per_pixel == 4) {
        C3D_TexUpload(texture, bytes);
    } else {
        // 픽셀 순서는 유지하고 RGB565를 GPU의 리틀 엔디언 RGBA8로 넓힌다
        u8 *rgba = C3D_Tex2DGetImagePtr(texture, 0, NULL);
        for (int i = 0; i < ICON_PIXELS; i++) {
            u16 color = bytes[2 * i] | (bytes[2 * i + 1] << 8);
            u8 r = color >> 11, g = (color >> 5) & 63, b = color & 31;
            rgba[4 * i] = 255;
            rgba[4 * i + 1] = (b << 3) | (b >> 2);
            rgba[4 * i + 2] = (g << 2) | (g >> 4);
            rgba[4 * i + 3] = (r << 3) | (r >> 2);
        }
    }
    C3D_TexFlush(texture);
    return 1;
}

void ks_icon_draw(int slot, float x, float y)
{
    if (slot < 0 || slot >= ICON_SLOTS || !g_icons[slot].made)
        return;
    C2D_Image image = {&g_icons[slot].texture, &ICON_SUB};
    C2D_DrawImageAt(image, x, y, 0.55f, NULL, 1.0f, 1.0f);
}

// ── 입력·루프 ───────────────────────────────────────────────────────────
int ks_main_loop(void)
{
    return aptMainLoop();
}

u32 ks_scan_keys(u32 *held)
{
    hidScanInput();
    *held = hidKeysHeld();
    return hidKeysDown();
}

void ks_wait_vblank(void)
{
    gspWaitForVBlank();
}

void ks_allow_sleep(int allow)
{
    aptSetSleepAllowed(allow);
    aptSetHomeAllowed(allow);
}

u64 ks_time_ms(void)
{
    return osGetTime();
}

void ks_sleep_ms(u32 ms)
{
    svcSleepThread((s64)ms * 1000000);
}

// ── 본체 ────────────────────────────────────────────────────────────────
static bool g_am, g_ptmu, g_cfgu;

// 32단계 두 번의 빛. 마지막 단계는 꺼짐으로 유지해 덮개를 다시 열 필요가 없다.
static bool notify_light(int result)
{
    Handle handle;
    if (R_FAILED(srvGetServiceHandle(&handle, "ptm:sysm")))
        return false;
    u32 *cmd = getThreadCommandBuffer();
    cmd[0] = IPC_MakeHeader(0x801, 25, 0);
    cmd[1] = 32 | (32 << 8) | (0xff << 16);
    u8 *rgb = (u8 *)&cmd[2];
    for (int i = 0; i < 32; ++i) {
        int t = i % 16;
        int v = t < 3 ? 80 * (t + 1) : t < 8 ? 240 : (15 - t) * 30;
        rgb[i] = result == 1 ? 0 : v;
        rgb[32 + i] = result == 3 ? 0 : result == 2 ? v * 3 / 4 : v;
        rgb[64 + i] = 0;
    }
    bool ok = R_SUCCEEDED(svcSendSyncRequest(handle)) && R_SUCCEEDED((Result)cmd[1]);
    svcCloseHandle(handle);
    return ok;
}

// DSP 펌웨어 파일 없이 두 음을 한 번 재생한다. 본체 음량은 바꾸지 않는다.
static bool notify_sound(int result)
{
    if (R_FAILED(csndInit()))
        return false;
    enum { RATE = 16000, NOTE = 2560, COUNT = NOTE * 2 };
    s16 *pcm = linearAlloc(COUNT * sizeof(s16));
    u32 available = csndChannels & 0xffffff00u;
    bool ok = false;
    if (pcm && available) {
        int channel = __builtin_ctz(available);
        for (int i = 0; i < COUNT; ++i) {
            int t = i % NOTE;
            int hz = i < NOTE ? 660 : result == 1 ? 990 : result == 2 ? 660 : 440;
            int phase = (t * hz * 256 / RATE) & 255;
            int wave = 64 - abs(phase - 128);
            int envelope = t < 80 ? t : (NOTE - t) * 80 / (NOTE - 80);
            pcm[i] = wave * envelope * 3;
        }
        const u32 size = COUNT * sizeof(s16);
        u8 open = 1;
        if (R_SUCCEEDED(GSPGPU_FlushDataCache(pcm, size)) &&
            R_SUCCEEDED(PTMU_GetShellState(&open)) && !open &&
            R_SUCCEEDED(csndPlaySound(channel, SOUND_FORMAT_16BIT | SOUND_ONE_SHOT, RATE, 0.65f, 0.0f, pcm, pcm, size))) {
            svcSleepThread(350000000);
            CSND_SetPlayStateR(channel, 0);
            ok = R_SUCCEEDED(csndExecCmds(true));
        }
    }
    csndExit();
    if (pcm)
        linearFree(pcm);
    return ok;
}

int ks_notify(int result, int flags)
{
    u8 open = 1;
    if (!flags || !g_ptmu || R_FAILED(PTMU_GetShellState(&open)) || open)
        return 0;
    int failed = 0;
    if ((flags & 1) && !notify_light(result))
        failed |= 1;
    if ((flags & 2) && !notify_sound(result))
        failed |= 2;
    return failed;
}

void ks_sys_init(KsInfo *out)
{
    memset(out, 0, sizeof(*out));
    out->model = out->region = 0xFF;
    g_cfgu = R_SUCCEEDED(cfguInit());
    if (g_cfgu) {
        CFGU_GetSystemModel(&out->model);
        CFGU_SecureInfoGetRegion(&out->region);
    }
    // 기종은 두 가지로 본다: APT의 New 3DS 여부(실패할 수 있다)와 기종 번호
    bool apt_new = false;
    if (R_SUCCEEDED(APT_CheckNew3DS(&apt_new)))
        out->is_new3ds = apt_new;
    if (out->model == CFG_MODEL_N3DS || out->model == CFG_MODEL_N3DSXL || out->model == CFG_MODEL_N2DSXL)
        out->is_new3ds = 1;
    if (out->is_new3ds)
        osSetSpeedupEnable(true); // New 계열: 804 MHz와 L2 캐시를 쓴다(해시·압축 풀기가 빨라진다)
    OS_VersionBin nver, cver;
    if (R_FAILED(osGetSystemVersionDataString(&nver, &cver, out->firmware, sizeof(out->firmware))))
        out->firmware[0] = 0;
    s64 value = 0;
    if (R_SUCCEEDED(svcGetSystemInfo(&value, 0x10000, 0)) && value != 0) {
        out->luma = 1;
        out->luma_major = GET_VERSION_MAJOR((u32)value);
        out->luma_minor = GET_VERSION_MINOR((u32)value);
        out->luma_build = GET_VERSION_REVISION((u32)value);
        s64 boot = 0;
        if (R_SUCCEEDED(svcGetSystemInfo(&boot, 0x10000, 5)))
            out->boot_config = (u32)boot;
    }
    g_am = R_SUCCEEDED(amInit());
    out->am = g_am;
    u32 device = 0;
    s32 inner = 0;
    if (g_am && R_SUCCEEDED(AM_GetDeviceId(&inner, &device)) && inner == 0)
        out->device_id = device;
    g_ptmu = R_SUCCEEDED(ptmuInit());
}

static FS_Archive g_sdmc;
static bool g_sdmc_open;

void ks_net_down(void);

void ks_sys_exit(void)
{
    ks_net_down(); // 받다가 끝내도 소켓 서비스를 닫는다
    if (g_sdmc_open)
        FSUSER_CloseArchive(g_sdmc);
    g_sdmc_open = false;
    if (g_ptmu)
        ptmuExit();
    if (g_am)
        amExit();
    if (g_cfgu)
        cfguExit();
    romfsExit();
}

int ks_romfs_init(void)
{
    return R_SUCCEEDED(romfsInit());
}

u64 ks_free_space(int nand)
{
    FS_ArchiveResource resource;
    if (R_FAILED(FSUSER_GetArchiveResource(&resource, nand ? SYSTEM_MEDIATYPE_CTR_NAND : SYSTEM_MEDIATYPE_SD)))
        return UINT64_MAX;
    return (u64)resource.clusterSize * resource.freeClusters;
}

int ks_battery_low(void)
{
    u8 level = 5, charging = 1;
    return g_ptmu && R_SUCCEEDED(PTMU_GetBatteryLevel(&level)) && R_SUCCEEDED(PTMU_GetBatteryChargeState(&charging)) && level <= 1 &&
           !charging;
}

void ks_reboot(void)
{
    APT_HardwareResetAsync();
}

// ── 타이틀(AM) ──────────────────────────────────────────────────────────
static FS_MediaType media_type(int nand)
{
    return nand ? MEDIATYPE_NAND : MEDIATYPE_SD;
}

// 타이틀 정보를 묻는다. 성공이라고 답해도 돌려준 정보의 타이틀 ID가 물은 것과 같을 때만 믿는다
// (없는 타이틀에 성공을 돌려주며 정보를 채우지 않는 구현이 있다 — Azahar의 업데이트·추가 콘텐츠 조회에서 겪음).
static bool query_title(int kind, FS_MediaType type, u64 tid, AM_TitleInfo *out)
{
    AM_TitleInfo info;
    memset(&info, 0, sizeof(info));
    Result rc = kind == 0 ? AM_GetTitleInfo(type, 1, &tid, &info)
                : kind == 1 ? AMAPP_GetDLCTitleInfos(&info, &tid, 1, type) : AMAPP_GetPatchTitleInfos(&info, &tid, 1, type);
    if (R_FAILED(rc) || info.titleID != tid)
        return false;
    *out = info;
    return true;
}

int ks_title_version(int nand, u64 tid)
{
    AM_TitleInfo info;
    if (!g_am)
        return -1;
    FS_MediaType type = media_type(nand);
    u32 high = (u32)(tid >> 32);
    // 업데이트·추가 콘텐츠는 전용 조회만 받는 본체가 있을 수 있어 한 번 더 물어본다
    if (query_title(0, type, tid, &info) || (high == 0x0004008C && query_title(1, type, tid, &info)) ||
        (high == 0x0004000E && query_title(2, type, tid, &info)))
        return info.version;
    return -1;
}

// 설치·삭제 판단에는 조회 실패를 '없음'으로 쓰지 않는다. 버전을 읽지 못했다면 AM 목록에서 부재를 확인한다.
s32 ks_title_state(int nand, u64 tid, int *version)
{
    if (!g_am)
        return -1;
    *version = ks_title_version(nand, tid);
    if (*version >= 0)
        return 0;

    FS_MediaType type = media_type(nand);
    u32 count = 0, read = 0;
    Result rc = AM_GetTitleCount(type, &count);
    if (R_FAILED(rc) || count == 0)
        return rc;
    if (count > SIZE_MAX / sizeof(u64))
        return -1;
    u64 *ids = malloc(count * sizeof(*ids));
    if (!ids)
        return -1;
    rc = AM_GetTitleList(&read, type, count, ids);
    if (R_SUCCEEDED(rc)) {
        if (read != count)
            rc = -1;
        else
            for (u32 i = 0; i < read; i++)
                if (ids[i] == tid) {
                    rc = -1; // 있다. 버전은 알 수 없다.
                    break;
                }
    }
    free(ids);
    return rc;
}

// 이 본체(지금 켠 NAND)의 티켓 목록. 다른 NAND에서 설치한 SD 타이틀은 목록에는 보여도 티켓이 없다.
static u64 *g_tickets;
static u32 g_ticket_count;
static bool g_tickets_known;

// am:net에서 목록 명령을 받지 않는 환경에서는 게임이 쓰는 am:app에 같은 조회를 보낸다.
// 설치용 libctru 세션은 교체하지 않는다.
static bool app_dlc_list(u64 tid, AM_ContentInfo *info, u32 count)
{
    Handle app;
    if (R_FAILED(srvGetServiceHandle(&app, "am:app"))) return false;
    u32 *cmd = getThreadCommandBuffer();
    cmd[0] = IPC_MakeHeader(0x1003, 5, 2);
    cmd[1] = count;
    cmd[2] = MEDIATYPE_SD;
    cmd[3] = (u32)tid;
    cmd[4] = (u32)(tid >> 32);
    cmd[5] = 0;
    cmd[6] = IPC_Desc_Buffer(count * sizeof(*info), IPC_BUFFER_W);
    cmd[7] = (u32)info;
    Result rc = svcSendSyncRequest(app);
    bool ok = R_SUCCEEDED(rc) && R_SUCCEEDED((Result)cmd[1]) && cmd[2] == count;
    svcCloseHandle(app);
    return ok;
}

enum { PLAZA_ENTRIES = 13 };

// 목록과 인덱스 지정 조회 모두 13개의 서로 다른 응답을 요구한다.
static int plaza_masks(const AM_ContentInfo *info, u16 *installed, u16 *owned)
{
    u16 seen = 0, files = 0, rights = 0;
    for (unsigned i = 0; i < PLAZA_ENTRIES; ++i) {
        if (info[i].index >= PLAZA_ENTRIES || (seen & BIT(info[i].index)) || info[i].flags == 0xff)
            return 0;
        u16 bit = BIT(info[i].index);
        seen |= bit;
        if (info[i].flags & AM_CONTENT_INSTALLED) files |= bit;
        if (info[i].flags & AM_CONTENT_OWNED) rights |= bit;
    }
    if (!(files & 1)) return 0; // 공통 자료조차 확인되지 않으면 재설치 근거로 쓰지 않는다.
    *installed = files;
    *owned = rights;
    return 1;
}

int ks_plaza_contents(u64 tid, u16 *installed, u16 *owned)
{
    if (!g_am) return 0;
    AM_ContentInfo info[PLAZA_ENTRIES];
    // 채우지 않은 0번을 공통 자료로 오인하지 않도록 인덱스도 범위 밖으로 초기화한다.
    memset(info, 0xff, sizeof(info));
    u32 got = 0;
    if (R_SUCCEEDED(AMAPP_ListDLCContentInfos(&got, MEDIATYPE_SD, tid, PLAZA_ENTRIES, 0, info))
        && got == PLAZA_ENTRIES && plaza_masks(info, installed, owned)) return 1;
    memset(info, 0xff, sizeof(info));
    return app_dlc_list(tid, info, PLAZA_ENTRIES) && plaza_masks(info, installed, owned);
}

// 설치에 쓴 세션의 목록과 별개로 게임용 am:app 세션에서 인덱스를 지정한다.
int ks_plaza_find(u64 tid, u16 *installed, u16 *owned)
{
    Handle app;
    if (!g_am || R_FAILED(srvGetServiceHandle(&app, "am:app"))) return 0;
    u16 indices[PLAZA_ENTRIES];
    AM_ContentInfo info[PLAZA_ENTRIES];
    for (unsigned i = 0; i < PLAZA_ENTRIES; ++i) indices[i] = i;
    memset(info, 0xff, sizeof(info));
    u32 *cmd = getThreadCommandBuffer();
    cmd[0] = IPC_MakeHeader(0x1002, 4, 4); // AMAPP_FindDLCContentInfos
    cmd[1] = MEDIATYPE_SD;
    cmd[2] = (u32)tid;
    cmd[3] = (u32)(tid >> 32);
    cmd[4] = PLAZA_ENTRIES;
    cmd[5] = IPC_Desc_Buffer(sizeof(indices), IPC_BUFFER_R);
    cmd[6] = (u32)indices;
    cmd[7] = IPC_Desc_Buffer(sizeof(info), IPC_BUFFER_W);
    cmd[8] = (u32)info;
    Result rc = svcSendSyncRequest(app);
    bool ok = R_SUCCEEDED(rc) && R_SUCCEEDED((Result)cmd[1]);
    svcCloseHandle(app);
    return ok && plaza_masks(info, installed, owned);
}

int ks_ticket_known(u64 tid)
{
    if (!g_am)
        return -1;
    if (!g_tickets_known) {
        free(g_tickets);
        g_tickets = NULL;
        g_ticket_count = 0;
        u32 count = 0, read = 0;
        if (R_FAILED(AM_GetTicketCount(&count)) || count == 0)
            return -1;
        g_tickets = malloc(count * sizeof(u64));
        if (!g_tickets)
            return -1;
        if (R_FAILED(AM_GetTicketList(&read, count, 0, g_tickets)) || read == 0 || read > count) {
            free(g_tickets);
            g_tickets = NULL;
            return -1;
        }
        g_ticket_count = read;
        g_tickets_known = true;
    }
    for (u32 i = 0; i < g_ticket_count; i++)
        if (g_tickets[i] == tid)
            return 1;
    return 0;
}

// 권한을 목록의 설치 비트나 파일 열기 성공으로 추측하지 않는다.
int ks_plaza_rights(u64 tid)
{
    if (ks_ticket_known(tid) != 1) return -1;
    int rights = 0;
    for (u16 i = 1; i < PLAZA_ENTRIES; ++i) {
        u8 owned = 0xff;
        if (R_FAILED(AM_CheckContentRights(&owned, tid, i)) || owned > 1) return -1;
        if (owned) rights |= BIT(i);
    }
    return rights;
}

// 타이틀만 지운다. 티켓은 남긴다(본체 설정의 소프트 삭제와 같다): e숍에서 받은 티켓은 다시 만들 수 없다.
s32 ks_title_delete(int nand, u64 tid, int expected)
{
    if (nand || expected < 0)
        return -1;
    int have;
    Result rc = ks_title_state(nand, tid, &have);
    if (R_FAILED(rc))
        return rc;
    if (have != expected)
        return -1;
    return AM_DeleteTitle(MEDIATYPE_SD, tid);
}

// ── 티켓 ────────────────────────────────────────────────────────────────
// 타이틀의 티켓 ID 목록. 돌려주는 값: 0 = 성공(*count에 장수), 음수 = 이 본체에서는 알 수 없다(am:net이 아님 등).
s32 ks_ticket_ids(u64 tid, u64 *out, u32 max, u32 *count)
{
    *count = 0;
    if (!g_am)
        return -1;
    int known = ks_ticket_known(tid);
    u32 total = 0;
    Result rc = AMNET_GetTitleNumTicketIds(&total, tid);
    if (R_FAILED(rc))
        return known == 0 ? 0 : rc; // 티켓이 하나도 없는 타이틀에는 오류로 답할 수 있다
    if (total == 0)
        return 0;
    if (total > max)
        return -1;
    u32 got = 0;
    rc = AMNET_GetTitleTicketIds(&got, out, total, tid, false);
    if (R_FAILED(rc))
        return rc;
    *count = got < total ? got : total;
    return 0;
}

// 이 본체에만 발급된 티켓의 (타이틀 ID, 티켓 ID) 쌍. 돌려주는 값: 0 = 성공, 음수 = 알 수 없다.
s32 ks_personal_tickets(u64 *pairs, u32 max, u32 *count)
{
    *count = 0;
    if (!g_am)
        return -1;
    AM_TicketInfo *infos = malloc(max * sizeof(AM_TicketInfo));
    if (!infos)
        return -1;
    u32 got = 0;
    Result rc = AM_GetPersonalizedTicketInfos(&got, infos, max);
    if (R_SUCCEEDED(rc)) {
        if (got > max)
            got = max;
        for (u32 i = 0; i < got; i++) {
            pairs[2 * i] = infos[i].titleId;
            pairs[2 * i + 1] = infos[i].ticketId;
        }
        *count = got;
    }
    free(infos);
    return R_FAILED(rc) ? rc : 0;
}

s32 ks_ticket_delete(u64 tid, u64 id)
{
    g_tickets_known = false;
    return AMNET_DeleteTicket(tid, id);
}

s32 ks_ticket_delete_all(u64 tid)
{
    g_tickets_known = false;
    if (ks_ticket_known(tid) == 0)
        return 0; // 없는 것을 지우라고 하면 오류로 답한다
    g_tickets_known = false;
    return AM_DeleteTicket(tid);
}

// 티켓 한 장을 넣는다(SD에 떠 둔 사본을 되돌릴 때).
s32 ks_ticket_install(const void *data, u32 size)
{
    Handle handle = 0;
    g_tickets_known = false;
    Result rc = AMNET_InstallTicketBegin(&handle);
    if (R_FAILED(rc))
        return rc;
    u32 written = 0;
    rc = FSFILE_Write(handle, &written, 0, data, size, 0);
    if (R_SUCCEEDED(rc) && written != size)
        rc = -1;
    if (R_FAILED(rc)) {
        AMNET_InstallTicketAbort(handle);
        return rc;
    }
    return AMNET_InstallTicketFinish(handle);
}

static Handle g_cia;
static u64 g_cia_offset;
static bool g_cia_open;

// 지난번에 이 타이틀을 설치하다 전원이 꺼졌으면 AM에 미완 설치(pending title)가 남아 있을 수 있다.
// 목록에 이 타이틀이 있을 때만 그것 하나를 치운다(다른 타이틀의 미완 설치는 건드리지 않는다).
// 목록을 못 읽거나 못 치우면 그대로 둔다: 설치는 전과 같이 시도한다. 실기 미검증(docs/TESTING.md T75).
static void drop_pending_install(FS_MediaType type, u64 tid)
{
    u32 count = 0;
    if (R_FAILED(AM_GetNumPendingTitles(&count, type)) || count == 0 || count > 1024)
        return;
    u64 *ids = malloc(count * sizeof(u64));
    if (!ids)
        return;
    u32 read = 0;
    if (R_SUCCEEDED(AM_GetPendingTitleList(&read, ids, count, type))) {
        for (u32 i = 0; i < read && i < count; i++) {
            if (ids[i] == tid) {
                AM_DeletePendingTitle(type, tid);
                break;
            }
        }
    }
    free(ids);
}

s32 ks_cia_begin(int nand, u64 tid, int expected)
{
    if (!g_am || g_cia_open)
        return -1;
    FS_MediaType type = media_type(nand);
    if (type == MEDIATYPE_SD)
        AM_QueryAvailableExternalTitleDatabase(NULL);
    int have;
    Result rc = ks_title_state(nand, tid, &have);
    if (R_FAILED(rc))
        return rc;
    if (have != expected || (nand && have >= 0))
        return -1;
    // 기존 SD 타이틀은 호출자가 복원 가능한 상태를 확인한 뒤에만 바꾼다. 티켓은 여기서 지우지 않는다.
    if (have >= 0) {
        rc = AM_DeleteTitle(type, tid);
        if (R_FAILED(rc))
            return rc;
    }
    g_tickets_known = false;
    drop_pending_install(type, tid);
    rc = AM_StartCiaInstall(type, &g_cia);
    if (R_FAILED(rc))
        return rc;
    g_cia_offset = 0;
    g_cia_open = true;
    return 0;
}

s32 ks_cia_write(const void *data, u32 size)
{
    u32 written = 0;
    Result rc = FSFILE_Write(g_cia, &written, g_cia_offset, data, size, 0);
    if (R_FAILED(rc))
        return rc;
    if (written != size)
        return -1;
    g_cia_offset += size;
    return 0;
}

s32 ks_cia_finish(void)
{
    Result rc = AM_FinishCiaInstall(g_cia);
    g_cia_open = false;
    g_tickets_known = false;
    return rc;
}

void ks_cia_cancel(void)
{
    if (g_cia_open)
        AM_CancelCIAInstall(g_cia);
    g_cia_open = false;
}

int ks_title_running(u64 tid)
{
    // 응용 프로그램 칸에 그 타이틀이 올라 있고(일시 정지 포함) 이 앱 자신이 아니면 실행 중으로 본다
    u64 app = 0, self = 0;
    u8 media = 0;
    bool registered = false, loaded = false;
    APT_AppletAttr attr = 0;
    if (R_FAILED(APT_GetAppletInfo(APPID_APPLICATION, &app, &media, &registered, &loaded, &attr)) || !registered)
        return 0;
    if (R_SUCCEEDED(APT_GetProgramID(&self)) && self == tid)
        return 0;
    return app == tid;
}

// ── 설치된 타이틀의 RomFS ───────────────────────────────────────────────
s32 ks_resource_mount(u64 tid)
{
    return romfsMountFromTitle(tid, MEDIATYPE_SD, "k3src");
}

void ks_resource_unmount(void)
{
    romfsUnmount("k3src");
}

// 본체가 풀어 주는 RomFS(레벨 3)를 연다: 아카이브 {타이틀 ID 아래·위, 미디어, 0}, 파일 {0, 콘텐츠 번호, 0(RomFS), 이름 8바이트}.
s32 ks_content_open(int nand, u64 tid, u32 index, u32 *handle)
{
    u32 archive[4] = {(u32)tid, (u32)(tid >> 32), media_type(nand), 0};
    u32 file[5] = {0, index, 0, 0, 0};
    return FSUSER_OpenFileDirectly(handle, ARCHIVE_SAVEDATA_AND_CONTENT, (FS_Path){PATH_BINARY, sizeof(archive), archive},
                                   (FS_Path){PATH_BINARY, sizeof(file), file}, FS_OPEN_READ, 0);
}

// 설치된 타이틀의 ExeFS 구역(이름 8바이트까지, 예: ".code"). 본체는 저장된 그대로(코드는 압축된 채) 준다.
// 경로 꼴은 Luma 로더가 코드를 읽을 때와 같다: {0, 0, 2(ExeFS), 이름 8바이트}
s32 ks_exefs_open(int nand, u64 tid, const char *name, u32 *handle)
{
    u32 archive[4] = {(u32)tid, (u32)(tid >> 32), media_type(nand), 0};
    u32 file[5] = {0, 0, 2, 0, 0};
    size_t length = strlen(name);
    if (length == 0 || length > 8)
        return -1;
    memcpy(&file[3], name, length);
    return FSUSER_OpenFileDirectly(handle, ARCHIVE_SAVEDATA_AND_CONTENT, (FS_Path){PATH_BINARY, sizeof(archive), archive},
                                   (FS_Path){PATH_BINARY, sizeof(file), file}, FS_OPEN_READ, 0);
}

s32 ks_file_size(u32 handle, u64 *size)
{
    return FSFILE_GetSize(handle, size);
}

s32 ks_file_read(u32 handle, u64 offset, void *buffer, u32 size, u32 *got)
{
    return FSFILE_Read(handle, got, offset, buffer, size);
}

s32 ks_file_write(u32 handle, u64 offset, const void *buffer, u32 size)
{
    u32 written = 0;
    Result rc = FSFILE_Write(handle, &written, offset, buffer, size, FS_WRITE_FLUSH);
    return R_FAILED(rc) ? rc : written == size ? 0 : -1;
}

void ks_file_close(u32 handle)
{
    FSFILE_Close(handle);
}

// ── 세이브 아카이브 ─────────────────────────────────────────────────────
s32 ks_save_open(int extdata, u32 id, u64 *archive)
{
    if (extdata) { // 바이너리 경로 {미디어(SD), ID 아래 32비트, 위 32비트}
        u32 path[3] = {MEDIATYPE_SD, id, 0};
        return FSUSER_OpenArchive(archive, ARCHIVE_EXTDATA, (FS_Path){PATH_BINARY, sizeof(path), path});
    }
    u32 path[2] = {MEDIATYPE_NAND, id}; // 바이너리 경로 {미디어(NAND), 세이브 ID}
    return FSUSER_OpenArchive(archive, ARCHIVE_SYSTEM_SAVEDATA, (FS_Path){PATH_BINARY, sizeof(path), path});
}

void ks_save_close(u64 archive)
{
    FSUSER_CloseArchive(archive);
}

enum { WIDE_MAX = 256 };

static FS_Path utf16_path(const char *path, u16 *buf)
{
    ssize_t n = utf8_to_utf16(buf, (const u8 *)path, WIDE_MAX - 1);
    if (n < 0)
        n = 0;
    if (n > WIDE_MAX - 1)
        n = WIDE_MAX - 1;
    buf[n] = 0;
    return (FS_Path){PATH_UTF16, (u32)((n + 1) * 2), buf};
}

// 본체 NAND(CTRNAND)의 파일을 읽기 전용으로 연다. 쓰기로는 열지 않는다.
// 아카이브를 따로 열고 그 안의 파일을 연다(FSUSER_OpenFileDirectly와 같은 일). 아카이브가 없는 환경에서는 여기서 결과 코드만 돌아온다:
// Azahar는 없는 아카이브에 OpenFileDirectly를 부르면 응답을 두 번 써서 죽는다. 한 번에 한 파일만 연다.
static FS_Archive nand_archive;
static bool nand_archive_open;

void ks_nand_done(void)
{
    if (nand_archive_open)
        FSUSER_CloseArchive(nand_archive);
    nand_archive_open = false;
}

s32 ks_nand_open(const char *path, u32 *handle)
{
    u16 wide[WIDE_MAX];
    ks_nand_done();
    Result rc = FSUSER_OpenArchive(&nand_archive, ARCHIVE_NAND_CTR_FS, (FS_Path){PATH_EMPTY, 1, ""});
    if (R_FAILED(rc))
        return rc;
    nand_archive_open = true;
    rc = FSUSER_OpenFile(handle, nand_archive, utf16_path(path, wide), FS_OPEN_READ, 0);
    if (R_FAILED(rc))
        ks_nand_done();
    return rc;
}

s32 ks_save_dir_open(u64 archive, const char *path, u32 *handle)
{
    u16 wide[WIDE_MAX];
    return FSUSER_OpenDirectory(handle, archive, utf16_path(path, wide));
}

s32 ks_save_dir_next(u32 handle, char *name, u32 size, int *is_dir, int *got)
{
    static FS_DirectoryEntry entry; // 큰 구조체라 스택에 두지 않는다(작업 스레드 하나만 부른다)
    u32 count = 0;
    *got = 0;
    Result rc = FSDIR_Read(handle, &count, 1, &entry);
    if (R_FAILED(rc) || !count)
        return rc;
    ssize_t n = utf16_to_utf8((u8 *)name, entry.name, size - 1);
    name[n > 0 && (u32)n < size ? n : 0] = 0;
    *is_dir = (entry.attributes & FS_ATTRIBUTE_DIRECTORY) != 0;
    *got = 1;
    return 0;
}

void ks_save_dir_close(u32 handle)
{
    FSDIR_Close(handle);
}

// ── SD 폴더 목록(크기까지 한 번에) ─────────────────────────────────────
// 실기 SD에서는 파일 하나를 묻는(stat: 파일 열기·크기·닫기) 데 수십 ms가 든다(2026-12-05 New 3DS 실기).
// 폴더를 한 번 열어 항목의 이름·종류·크기를 몰아 읽는다(FSDIR_Read는 크기를 함께 준다).
// `path`는 "sdmc:/…". `out`에 항목마다 [폴더면 1][크기 8바이트(LE)][이름 길이 2바이트(LE)][이름(UTF-8)]을 잇대 쓴다.
// 돌려주는 값: 쓴 바이트 수, 폴더가 없거나 읽을 수 없으면 -1, `cap`이 모자라면 -2, SD 아카이브를 열 수 없거나 SD 경로가 아니면 -3.
// SD 아카이브(g_sdmc)는 위 ks_sys_exit에서 닫는다.
enum { LIST_BATCH = 64 }; // 요청 하나에 64개(대부분의 폴더는 한 번에 끝난다)

s32 ks_sd_list(const char *path, u8 *out, u32 cap)
{
    if (strncmp(path, "sdmc:", 5) != 0)
        return -3;
    if (!g_sdmc_open) {
        if (R_FAILED(FSUSER_OpenArchive(&g_sdmc, ARCHIVE_SDMC, (FS_Path){PATH_EMPTY, 1, ""})))
            return -3;
        g_sdmc_open = true;
    }
    const char *inner = path[5] ? path + 5 : "/";
    u16 wide[WIDE_MAX];
    Handle dir;
    if (R_FAILED(FSUSER_OpenDirectory(&dir, g_sdmc, utf16_path(inner, wide))))
        return -1;
    // 큰 구조체라 스택에 두지 않는다(작업 스레드의 스택은 작다)
    FS_DirectoryEntry *entries = malloc(sizeof(FS_DirectoryEntry) * LIST_BATCH);
    if (!entries) {
        FSDIR_Close(dir);
        return -1;
    }
    u8 name[WIDE_MAX * 3];
    u32 used = 0;
    s32 result = 0;
    for (;;) {
        u32 count = 0;
        if (R_FAILED(FSDIR_Read(dir, &count, LIST_BATCH, entries))) {
            result = -1;
            break;
        }
        if (!count)
            break;
        for (u32 i = 0; i < count && result == 0; i++) {
            ssize_t n = utf16_to_utf8(name, entries[i].name, sizeof(name));
            if (n <= 0 || (size_t)n > sizeof(name))
                continue; // 읽을 수 없는 이름은 건너뛴다(이 도구가 쓰는 이름은 모두 ASCII다)
            if (used + 11 + (u32)n > cap) {
                result = -2;
                break;
            }
            out[used] = (entries[i].attributes & FS_ATTRIBUTE_DIRECTORY) ? 1 : 0;
            memcpy(out + used + 1, &entries[i].fileSize, 8);
            out[used + 9] = (u8)(n & 0xFF);
            out[used + 10] = (u8)(n >> 8);
            memcpy(out + used + 11, name, (size_t)n);
            used += 11 + (u32)n;
        }
        if (result != 0 || count < LIST_BATCH)
            break; // 덜 찼으면 끝이다(빈 읽기를 한 번 더 하지 않는다: 요청 하나하나가 느리다)
    }
    free(entries);
    FSDIR_Close(dir);
    return result != 0 ? result : (s32)used;
}

s32 ks_save_file_open(u64 archive, const char *path, int write, u32 *handle, u64 *size)
{
    u16 wide[WIDE_MAX];
    Result rc = FSUSER_OpenFile(handle, archive, utf16_path(path, wide), write ? FS_OPEN_WRITE : FS_OPEN_READ, 0);
    if (R_FAILED(rc))
        return rc;
    rc = FSFILE_GetSize(*handle, size);
    if (R_FAILED(rc))
        FSFILE_Close(*handle);
    return rc;
}

s32 ks_save_file_create(u64 archive, const char *path, u64 size)
{
    u16 wide[WIDE_MAX];
    return FSUSER_CreateFile(archive, utf16_path(path, wide), 0, size);
}

s32 ks_save_file_delete(u64 archive, const char *path)
{
    u16 wide[WIDE_MAX];
    return FSUSER_DeleteFile(archive, utf16_path(path, wide));
}

s32 ks_save_mkdir(u64 archive, const char *path)
{
    u16 wide[WIDE_MAX];
    return FSUSER_CreateDirectory(archive, utf16_path(path, wide), 0);
}

s32 ks_save_commit(u64 archive)
{
    return FSUSER_ControlArchive(archive, ARCHIVE_ACTION_COMMIT_SAVE_DATA, NULL, 0, NULL, 0);
}

// ── 내려받기(소켓) ──────────────────────────────────────────────────────
// 본체의 통신 서비스(http:C)를 쓰지 않고 소켓(soc:U)으로 평문 HTTP를 직접 주고받는다(HTTP 해석은 Rust의 core/http.rs).
// 까닭: Nimbus의 http 모듈 패치는 Pretendo 계정일 때 주소 안의 nintendowifi.net을 pretendo.cc로 바꾼다. http:C로 받으면
// PNID 상태에서 요청이 Pretendo로 간다. Nimbus의 socket 패치는 NAT 검사 주소 두 개(nncs1·nncs2)만 바꾸므로 NUS 주소는 그대로다.
// 소켓 서비스는 받을 때만 열고 받기가 끝나면 닫는다(도구를 켤 때는 건드리지 않는다). 연결은 한 번에 하나다.
// 기다림은 토막(ms)으로만 한다: 토막이 지나면 KS_NET_WAIT를 돌려주고, 멈춤 확인·시간 초과 판단은 Rust가 한다.
// 다시 시도하지 않는다: 실패는 그대로 Rust에 돌려주고, 다시 할지는 사용자가 정한다.
#define KS_SOC_SIZE 0x100000 // 소켓 서비스에 넘기는 공유 메모리(1 MiB, 0x1000 정렬)

static u32 *g_soc_buffer;
static s32 g_socket = -1;

// 무선 연결: 1 붙어 있음, 0 아님, -1 알 수 없음(막지 않는다)
int ks_net_status(void)
{
    if (R_FAILED(acInit()))
        return -1;
    u32 status = 0;
    Result result = ACU_GetWifiStatus(&status);
    acExit();
    return R_FAILED(result) ? -1 : status != 0;
}

// 본체 인터넷 설정의 프록시: 1 씀(host·port·user·pass를 채움), 0 안 씀, 음수 읽지 못함(결과 코드).
// host·user·pass는 0x200바이트 자리다. 끝은 늘 NUL로 막는다.
s32 ks_net_proxy(char *host, u16 *port, char *user, char *pass)
{
    host[0] = user[0] = pass[0] = 0;
    *port = 0;
    Result result = acInit();
    if (R_FAILED(result))
        return result < 0 ? result : -1;
    bool enabled = false;
    result = ACU_GetProxyEnable(&enabled);
    if (R_SUCCEEDED(result) && enabled) {
        result = ACU_GetProxyHost(host);
        if (R_SUCCEEDED(result))
            result = ACU_GetProxyPort(port);
        if (R_SUCCEEDED(result) && R_FAILED(ACU_GetProxyUserName(user)))
            user[0] = 0;
        if (R_SUCCEEDED(result) && R_FAILED(ACU_GetProxyPassword(pass)))
            pass[0] = 0;
    }
    acExit();
    host[0x1FF] = user[0x1FF] = pass[0x1FF] = 0;
    if (R_FAILED(result))
        return result < 0 ? result : -1;
    return enabled ? 1 : 0;
}

static void tls_end(void);

void ks_net_close(void)
{
    tls_end();
    if (g_socket >= 0)
        closesocket(g_socket);
    g_socket = -1;
}

// 소켓 서비스를 닫는다(받기를 마쳤을 때, 도구를 끝낼 때). 연 적이 없으면 아무 일도 하지 않는다.
void ks_net_down(void)
{
    ks_net_close();
    if (g_soc_buffer) {
        socExit();
        free(g_soc_buffer);
    }
    g_soc_buffer = NULL;
}

// 소켓 서비스를 연다(이미 열려 있으면 그대로). 실패하면 결과 코드.
s32 ks_net_up(void)
{
    if (g_soc_buffer)
        return 0;
    u32 *buffer = memalign(0x1000, KS_SOC_SIZE);
    if (!buffer)
        return -1;
    Result result = socInit(buffer, KS_SOC_SIZE);
    if (R_FAILED(result)) {
        free(buffer);
        return result < 0 ? result : -1;
    }
    g_soc_buffer = buffer;
    return 0;
}

// 이름을 IPv4 주소로 푼다(*ip는 네트워크 순서). 성공 0, 실패는 getaddrinfo의 값(음수) 또는 -1.
s32 ks_net_resolve(const char *host, u32 *ip)
{
    *ip = 0;
    struct addrinfo hints, *found = NULL;
    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    int error = getaddrinfo(host, NULL, &hints, &found);
    if (error != 0)
        return error < 0 ? error : -error;
    s32 result = -1;
    for (struct addrinfo *at = found; at; at = at->ai_next) {
        if (at->ai_family == AF_INET && at->ai_addr) {
            *ip = ((struct sockaddr_in *)at->ai_addr)->sin_addr.s_addr;
            result = 0;
            break;
        }
    }
    freeaddrinfo(found);
    return result;
}

// 소켓 오류 번호. libctru는 소켓 함수의 결과를 newlib의 errno로 바꿔 주지만 SO_ERROR 값은 바꾸지 않는다:
// 실기의 SOC는 자기 번호를 음수로 준다(연결 중 = -26, 2026-12-06 실기에서 ｢연결 실패, 오류 -26｣으로 드러남).
// 그래서 libctru가 쓰는 변환표(soc_common.c, 공개 머리 파일에는 없음)로 같은 체계로 맞춘다.
// Azahar는 PC의 번호를 양수로 준다(Windows는 100xx) — 그대로 둔다.
s32 _net_convert_error(s32 sock_retval);

static int net_socket_error(int raw)
{
    return raw < 0 ? -_net_convert_error(raw) : raw;
}

// 아직 끝나지 않았다는 뜻의 번호: newlib 번호와 Azahar가 그대로 주는 Windows 번호(WSAEWOULDBLOCK·WSAEINPROGRESS·WSAEALREADY).
static bool net_pending(int error)
{
    return error == EINPROGRESS || error == EALREADY || error == EAGAIN || error == EWOULDBLOCK || error == 10035 ||
           error == 10036 || error == 10037;
}

// 기다림의 한 토막. 실기의 poll이 바로 돌아와도(연결 중인데 쓰기 가능으로 답하는 등) 토막 시간만큼은 기다린 뒤 KS_NET_WAIT를 낸다.
// 그렇지 않으면 Rust 쪽의 기다림 횟수(20초 분량)가 순식간에 차 버린다.
#define KS_NET_NAP_NS 10000000LL // 10ms

static struct sockaddr_in g_address; // 연결 중인 상대(연결이 끝났는지 connect를 다시 불러 확인한다)

// 연결을 시작한다(막지 않는 소켓). 0 연결됨, KS_NET_WAIT 연결 중(ks_net_connected로 기다린다), 음수 -errno.
s32 ks_net_connect(u32 ip, u16 port)
{
    ks_net_close();
    s32 fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        return -errno;
    g_socket = fd;
    int flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0)
        return -errno;
    memset(&g_address, 0, sizeof g_address);
    g_address.sin_family = AF_INET;
    g_address.sin_port = htons(port);
    g_address.sin_addr.s_addr = ip;
    if (connect(fd, (struct sockaddr *)&g_address, sizeof g_address) == 0)
        return 0;
    if (errno == EISCONN)
        return 0;
    if (net_pending(errno))
        return KS_NET_WAIT;
    return -errno;
}

static s32 net_poll(int events, s32 ms)
{
    if (g_socket < 0)
        return -EBADF;
    struct pollfd entry = {.fd = g_socket, .events = events, .revents = 0};
    int ready = poll(&entry, 1, ms);
    if (ready < 0)
        return -errno;
    if (ready == 0)
        return 0;
    return entry.revents ? entry.revents : events;
}

static s32 net_left(u64 deadline)
{
    u64 now = osGetTime();
    return now < deadline ? (s32)(deadline - now) : 0;
}

// 쓰기 가능으로 답한 소켓의 연결 상태: 0 연결됨, KS_NET_WAIT 아직, 음수 -errno.
static s32 net_connect_state(void)
{
    int error = 0;
    socklen_t size = sizeof error;
    if (getsockopt(g_socket, SOL_SOCKET, SO_ERROR, &error, &size) < 0)
        return -errno;
    error = net_socket_error(error);
    if (error && !net_pending(error))
        return -error;
    // SO_ERROR만으로는 끝났는지 알 수 없다(실기는 연결 중에 그 번호를 준다): connect를 다시 불러 본다.
    // 이미 연결됐으면 0 또는 EISCONN, 아직이면 EALREADY·EINPROGRESS.
    int again = connect(g_socket, (struct sockaddr *)&g_address, sizeof g_address) == 0 ? 0 : errno;
    if (again == 0 || again == EISCONN)
        return 0;
    if (error || net_pending(again)) // SO_ERROR가 ｢연결 중｣이면 다른 답이 와도 기다린다(20초면 끊긴 것으로 본다)
        return KS_NET_WAIT;
    return -again;
}

// 연결이 끝나기를 ms까지 기다린다. 0 연결됨, KS_NET_WAIT 아직, 음수 -errno(연결 거부 등).
s32 ks_net_connected(s32 ms)
{
    u64 deadline = osGetTime() + (u64)(ms > 0 ? ms : 0);
    for (;;) {
        s32 ready = net_poll(POLLOUT, net_left(deadline));
        if (ready < 0)
            return ready;
        if (ready > 0) {
            s32 state = net_connect_state();
            if (state != KS_NET_WAIT)
                return state;
        }
        if (net_left(deadline) == 0)
            return KS_NET_WAIT;
        svcSleepThread(KS_NET_NAP_NS);
    }
}

// 보낼 수 있으면 보낸다: 보낸 바이트(>0), KS_NET_WAIT(ms 동안 보낼 수 없음), 음수 -errno.
s32 ks_net_send(const void *data, u32 size, s32 ms)
{
    u64 deadline = osGetTime() + (u64)(ms > 0 ? ms : 0);
    for (;;) {
        s32 ready = net_poll(POLLOUT, net_left(deadline));
        if (ready < 0)
            return ready;
        if (ready > 0) {
            ssize_t sent = send(g_socket, data, size, 0);
            if (sent > 0)
                return (s32)sent;
            if (sent < 0 && !net_pending(errno))
                return -errno;
        }
        if (net_left(deadline) == 0)
            return KS_NET_WAIT;
        svcSleepThread(KS_NET_NAP_NS);
    }
}

// 받을 것이 있으면 받는다: 받은 바이트(>0), KS_NET_WAIT(ms 동안 오지 않음), KS_NET_CLOSED(상대가 닫음), 음수 -errno.
s32 ks_net_recv(void *buffer, u32 size, s32 ms)
{
    u64 deadline = osGetTime() + (u64)(ms > 0 ? ms : 0);
    for (;;) {
        s32 ready = net_poll(POLLIN, net_left(deadline));
        if (ready < 0)
            return ready;
        if (ready > 0) {
            ssize_t got = recv(g_socket, buffer, size, 0);
            if (got > 0)
                return (s32)got;
            if (got == 0)
                return KS_NET_CLOSED;
            if (!net_pending(errno))
                return -errno;
        }
        if (net_left(deadline) == 0)
            return KS_NET_WAIT;
        svcSleepThread(KS_NET_NAP_NS);
    }
}

// ── TLS: 닌텐도 시드 서버(https)에서 받을 때만 쓴다(core/seed.rs) ─────────
// 본체의 ssl:C(시스템 TLS)를 이 도구가 연 소켓 위에 얹는다. http:C를 쓰지 않는 까닭은 위와 같다(Nimbus가 주소를 바꾼다).
// 서버 인증서는 본체에 든 루트 인증서로 확인한다: 시드 서버(*.cdn.nintendo.net)는 ｢Nintendo Class 2 CA - G3｣가 발급했다
// (2026-12-06 PC에서 확인. 그 서버는 3DS의 TLS 1.2·AES128-SHA도 받는다).
// ssl:C는 소켓을 직접 읽고 쓰므로 TLS를 시작하기 전에 소켓을 막는 소켓으로 바꾼다(16바이트 하나를 받는 데만 쓴다).
static sslcContext g_tls;
static u32 g_tls_chain;
static int g_tls_stage; // 0 없음, 1 ssl:C 열림, 2 루트 인증서 묶음, 3 연결 맥락

static void tls_end(void)
{
    if (g_tls_stage >= 3)
        sslcDestroyContext(&g_tls);
    if (g_tls_stage >= 2)
        sslcDestroyRootCertChain(g_tls_chain);
    if (g_tls_stage >= 1)
        sslcExit();
    g_tls_stage = 0;
}

// 연결된 소켓(ks_net_connect·ks_net_connected) 위에서 TLS를 시작한다. 0 성공, 실패는 결과 코드(음수).
s32 ks_tls_start(const char *host)
{
    tls_end();
    if (g_socket < 0)
        return -1;
    Result result = sslcInit(0);
    if (R_FAILED(result))
        return result;
    g_tls_stage = 1;
    result = sslcCreateRootCertChain(&g_tls_chain);
    if (R_FAILED(result))
        return result;
    g_tls_stage = 2;
    static const SSLC_DefaultRootCert roots[] = {SSLC_DefaultRootCert_Nintendo_Class2_CA_G3, SSLC_DefaultRootCert_Nintendo_CA_G3};
    for (size_t i = 0; i < sizeof roots / sizeof roots[0]; i++) {
        u32 cert = 0;
        result = sslcRootCertChainAddDefaultCert(g_tls_chain, roots[i], &cert);
        if (R_FAILED(result))
            return result;
    }
    int flags = fcntl(g_socket, F_GETFL, 0);
    if (flags < 0 || fcntl(g_socket, F_SETFL, flags & ~O_NONBLOCK) < 0)
        return -1;
    result = sslcCreateContext(&g_tls, g_socket, SSLCOPT_Default, host);
    if (R_FAILED(result))
        return result;
    g_tls_stage = 3;
    result = sslcContextSetRootCertChain(&g_tls, g_tls_chain);
    if (R_FAILED(result))
        return result;
    int internal = 0;
    u32 out = 0;
    result = sslcStartConnection(&g_tls, &internal, &out);
    return R_FAILED(result) ? result : 0;
}

// 보낸 바이트(>0) 또는 결과 코드(음수).
s32 ks_tls_send(const void *data, u32 size)
{
    if (g_tls_stage < 3)
        return -1;
    Result result = sslcWrite(&g_tls, data, size);
    return result == 0 ? KS_NET_WAIT : result;
}

// 받은 바이트(>0), KS_NET_CLOSED(상대가 닫음), 결과 코드(음수).
s32 ks_tls_recv(void *buffer, u32 size)
{
    if (g_tls_stage < 3)
        return -1;
    Result result = sslcRead(&g_tls, buffer, size, false);
    return result == 0 ? KS_NET_CLOSED : result;
}

// ── 시드(시드 암호화 앱, core/seed.rs) ─────────────────────────────────────
// FS:GetSeed(0x087B0080)·FS:AddSeed(0x087A0180), 3dbrew ｢Filesystem services｣. libctru에는 감싼 함수가 없다.
// 시드 DB(시스템 세이브)는 FS의 명령으로만 넣는다. 파일을 직접 고치지 않는다.
s32 ks_seed_get(u64 tid, u8 *seed)
{
    u32 *cmd = getThreadCommandBuffer();
    cmd[0] = IPC_MakeHeader(0x87B, 2, 0);
    cmd[1] = (u32)tid;
    cmd[2] = (u32)(tid >> 32);
    Result result = svcSendSyncRequest(*fsGetSessionHandle());
    if (R_FAILED(result))
        return result;
    result = (Result)cmd[1];
    if (R_FAILED(result))
        return result;
    memcpy(seed, &cmd[2], 16);
    return 0;
}

s32 ks_seed_add(u64 tid, const u8 *seed)
{
    u32 *cmd = getThreadCommandBuffer();
    cmd[0] = IPC_MakeHeader(0x87A, 6, 0);
    cmd[1] = (u32)tid;
    cmd[2] = (u32)(tid >> 32);
    memcpy(&cmd[3], seed, 16);
    Result result = svcSendSyncRequest(*fsGetSessionHandle());
    if (R_FAILED(result))
        return result;
    return (Result)cmd[1];
}

// ── 온라인 접속 진단(core/netdiag.rs) ───────────────────────────────────────
// 읽기만 한다: 인터넷 설정의 프록시(ac:u), friends 모듈의 상태(frd:u), 지금 계정의 서버 구분·국가(act:u).
// 계정 ID·메일·암호·토큰은 읽지 않거나(계정 ID는 있는지만 본다) 읽고 바로 지운다.
#define KS_FIRST(call, then)                                                                                                                         \
    do {                                                                                                                                             \
        Result ks_step = (call);                                                                                                                     \
        if (R_SUCCEEDED(ks_step)) {                                                                                                                  \
            then;                                                                                                                                    \
        } else if (!first) {                                                                                                                         \
            first = ks_step;                                                                                                                         \
        }                                                                                                                                            \
    } while (0)

void ks_online_state(KsOnline *out)
{
    memset(out, 0xFF, sizeof(*out)); // 읽지 못한 칸은 0xFF로 남는다
    out->proxy_port = 0;
    out->proxy_auth = 0;
    out->proxy_host[0] = out->act_country[0] = out->act_timezone[0] = 0;

    static char host[0x200], user[0x200], pass[0x200]; // 작업 스레드의 스택에 두지 않는다
    out->proxy = ks_net_proxy(host, &out->proxy_port, user, pass);
    if (out->proxy == 1) {
        strncpy(out->proxy_host, host, sizeof(out->proxy_host) - 1);
        out->proxy_host[sizeof(out->proxy_host) - 1] = 0;
        out->proxy_auth = user[0] != 0;
    }
    memset(user, 0, sizeof user);
    memset(pass, 0, sizeof pass);

    Result first = frdInit(true);
    if (R_SUCCEEDED(first)) {
        first = 0;
        bool flag = false;
        u8 a = 0, b = 0, c = 0;
        // HasLoggedIn(0x01)은 ｢이 세션이 Login을 불렀는가｣라서 읽지 않는다. IsOnline(0x02)이 모듈의 친구 서버 접속 상태다
        KS_FIRST(FRD_IsOnline(&flag), out->frd_online = flag);
        KS_FIRST(FRD_GetMyLocalAccountId(&a), out->frd_account = a);
        KS_FIRST(FRD_GetServerTypes(&a, &b, &c), (out->frd_nasc_env = a, out->frd_nfs_type = b, out->frd_nfs_no = c));
        frdExit();
    }
    out->frd = first;

    first = actInit(true);
    if (R_SUCCEEDED(first)) {
        first = 0;
        u8 value = 0;
        bool flag = false;
        KS_FIRST(ACT_GetCommonInfo(&value, sizeof value, INFO_TYPE_COMMON_NUM_ACCOUNTS), out->act_count = value);
        KS_FIRST(ACT_GetCommonInfo(&value, sizeof value, INFO_TYPE_COMMON_CURRENT_ACCOUNT_SLOT), out->act_slot = value);
        AccountId id;
        memset(id, 0, sizeof id);
        KS_FIRST(ACT_GetAccountInfo(id, sizeof id, ACT_DEFAULT_ACCOUNT, INFO_TYPE_ACCOUNT_ID), out->act_linked = id[0] != 0);
        memset(id, 0, sizeof id); // 있는지만 본다
        char country[2 + 1] = {0};
        KS_FIRST(ACT_GetAccountInfo(country, sizeof country, ACT_DEFAULT_ACCOUNT, INFO_TYPE_COUNTRY_NAME), memcpy(out->act_country, country, 2));
        out->act_country[2] = 0;
        static char zone[0x40 + 1];
        memset(zone, 0, sizeof zone);
        KS_FIRST(ACT_GetAccountInfo(zone, sizeof zone, ACT_DEFAULT_ACCOUNT, INFO_TYPE_TIMEZONE_ID), memcpy(out->act_timezone, zone, 0x40));
        out->act_timezone[0x40] = 0;
        AccountServerTypes types;
        memset(&types, 0, sizeof types);
        KS_FIRST(ACT_GetAccountInfo(&types, sizeof types, ACT_DEFAULT_ACCOUNT, INFO_TYPE_ACCOUNT_SERVER_TYPES),
                 (out->act_nnas_type = types.nnasType, out->act_nfs_type = types.nfsType, out->act_nfs_no = types.nfsNo));
        KS_FIRST(ACT_GetAccountInfo(&value, sizeof value, ACT_DEFAULT_ACCOUNT, INFO_TYPE_FP_LOCAL_ACCOUNT_ID), out->act_frd_account = value);
        KS_FIRST(ACT_GetAccountInfo(&flag, sizeof flag, ACT_DEFAULT_ACCOUNT, INFO_TYPE_IS_COMMITTED), out->act_committed = flag);
        Result last = 0;
        KS_FIRST(ACT_GetAccountInfo(&last, sizeof last, ACT_DEFAULT_ACCOUNT, INFO_TYPE_LAST_AUTHENTICATION_RESULT), out->act_last_auth = last);
        actExit();
    }
    out->act = first;
}

// 게임 서버 인증 요청(frd:u 0x28 RequestGameAuthentication). 게임이 NEX에 로그인하기 전에 friends 모듈에 맡기는 그 요청이다:
// friends 모듈이 NASC에 LOGIN을 한 번 보내 게임 서버 주소와 토큰을 받아 둔다. 명령은 게임(배지 뽑기 센터 v5136의 0x1A7B98)이
// 보내는 모양 그대로 짠다: 이름은 빈 0x16바이트, SDK 버전 0·0. libctru의 감싼 함수는 이름 자리를 13바이트만 지워서 쓰지 않는다.
// 게임은 frd:u를 열자마자 앱의 SDK 버전을 알린다(0x32 SetClientSdkVersion, 그 게임은 0x0B0002C8). 이것도 같이 해야 한다:
// 알리지 않은 세션(버전 0)은 friends 모듈(v21504의 0x12677C)이 3.1 앞의 옛 앱으로 보고, Login을 부르지 않았으면 요청을 0xD8A0C402로
// 바로 거절한다. libctru의 frdInit은 알리지 않는다(2026-12-14 실기: 알리지 않고 보냈다가 그 값을 받았다).
// 한 번만 보낸다. 다시 보낼지는 사용자가 정한다.
static Handle g_auth_event;
static bool g_auth_frd;

void ks_game_auth_end(void)
{
    if (g_auth_event)
        svcCloseHandle(g_auth_event);
    g_auth_event = 0;
    if (g_auth_frd)
        frdExit();
    g_auth_frd = false;
}

// 요청이 바로 돌려준 결과 코드(0 이상이면 받아들여졌다: ks_game_auth_wait로 기다린다).
// SDK 버전을 알리지 못하면 요청을 보내지 않고 그 결과 코드를 돌려준다(게임과 다른 모양의 요청이 되기 때문이다).
s32 ks_game_auth_begin(u32 server_id, u32 sdk_version)
{
    ks_game_auth_end();
    Result result = frdInit(true);
    if (R_FAILED(result))
        return result;
    g_auth_frd = true;
    result = FRD_SetClientSdkVersion(sdk_version);
    if (R_FAILED(result))
        return result;
    result = svcCreateEvent(&g_auth_event, RESET_ONESHOT);
    if (R_FAILED(result)) {
        g_auth_event = 0;
        return result;
    }
    u32 *cmd = getThreadCommandBuffer();
    cmd[0] = IPC_MakeHeader(0x28, 9, 4); // 0x00280244
    cmd[1] = server_id;
    memset(&cmd[2], 0, 6 * sizeof(u32)); // 게임 안 이름(UTF-16 11자 자리): 게임과 같이 비운다
    cmd[8] = 0;                          // SDK 버전(큰 자리)
    cmd[9] = 0;                          // SDK 버전(작은 자리)
    cmd[10] = IPC_Desc_CurProcessId();
    cmd[11] = 0;
    cmd[12] = IPC_Desc_SharedHandles(1);
    cmd[13] = g_auth_event;
    result = svcSendSyncRequest(*frdGetSessionHandle());
    if (R_SUCCEEDED(result))
        result = (Result)cmd[1];
    return result;
}

// 끝났으면 0, 토막(ms) 동안 끝나지 않았으면 KS_NET_WAIT, 기다리지 못하면 결과 코드(음수).
s32 ks_game_auth_wait(s32 ms)
{
    if (!g_auth_event)
        return -1;
    Result result = svcWaitSynchronization(g_auth_event, (s64)ms * 1000000);
    if (result == 0)
        return 0;
    if (R_DESCRIPTION(result) == RD_TIMEOUT)
        return KS_NET_WAIT;
    return result < 0 ? result : -1;
}

// 받아 둔 답(frd:u 0x29 GetGameAuthenticationData). 토큰은 길이만 세고 지운다.
s32 ks_game_auth_data(KsGameAuth *out)
{
    memset(out, 0, sizeof(*out));
    static GameAuthenticationData data;
    memset(&data, 0, sizeof data);
    Result result = FRD_GetGameAuthenticationData(&data);
    if (R_SUCCEEDED(result)) {
        out->nasc_result = data.nascResult;
        out->http_status = data.httpStatusCode;
        out->port = data.serverPort;
        memcpy(out->address, data.serverAddress, sizeof data.serverAddress);
        out->address[sizeof data.serverAddress] = 0;
        out->token_len = (u16)strnlen(data.authToken, sizeof data.authToken);
    }
    memset(&data, 0, sizeof data);
    return result;
}

// 결과 코드를 화면에 나오는 오류 번호(XXXYYYY)로 바꾼다(frd:u 0x27, 게임도 이것을 쓴다). 못 바꾸면 0.
// ks_game_auth_begin과 ks_game_auth_end 사이에서만 부른다.
u32 ks_game_auth_error_code(s32 result)
{
    u32 code = 0;
    if (!g_auth_frd || R_FAILED(FRD_ResultToErrorCode(&code, (Result)result)))
        return 0;
    return code;
}

// ── 스레드 ──────────────────────────────────────────────────────────────
void *ks_thread_start(void (*entry)(void *), void *arg, u32 stack)
{
    // 화면을 그리는 주 스레드보다 한 단계 낮은 우선순위: 주 스레드가 수직 동기를 기다리는 동안 작업이 돈다
    s32 priority = 0x30;
    svcGetThreadPriority(&priority, CUR_THREAD_HANDLE);
    return threadCreate(entry, arg, stack, priority + 1, -2, false);
}

void ks_thread_join(void *thread)
{
    threadJoin(thread, U64_MAX);
    threadFree(thread);
}

// SD/AM 응답을 기다리는 시간에 직전 블록을 검사한다. 작업 스레드만 파일을 다룬다.
typedef struct {
    void *thread, *state;
    void (*update)(void *, const void *, u32);
    LightEvent ready, idle;
    u32 size;
    bool pending;
    u8 block[512 * 1024];
} HashJob;

static void hash_entry(void *arg)
{
    HashJob *job = arg;
    for (;;) {
        LightEvent_Wait(&job->ready);
        if (!job->size) return;
        job->update(job->state, job->block, job->size);
        LightEvent_Signal(&job->idle);
    }
}

void *ks_hash_start(void *state, void (*update)(void *, const void *, u32))
{
    HashJob *job = malloc(sizeof(*job));
    if (!job) return NULL;
    job->state = state;
    job->update = update;
    job->pending = false;
    LightEvent_Init(&job->ready, RESET_ONESHOT);
    LightEvent_Init(&job->idle, RESET_ONESHOT);
    job->thread = ks_thread_start(hash_entry, job, 0x8000);
    if (job->thread) return job;
    free(job);
    return NULL;
}

void ks_hash_send(void *arg, const void *data, u32 size)
{
    HashJob *job = arg;
    const u8 *src = data;
    while (size) {
        if (job->pending) LightEvent_Wait(&job->idle);
        u32 take = size > sizeof(job->block) ? sizeof(job->block) : size;
        memcpy(job->block, src, take);
        job->size = take;
        job->pending = true;
        LightEvent_Signal(&job->ready);
        src += take;
        size -= take;
    }
}

void ks_hash_end(void *arg)
{
    HashJob *job = arg;
    if (job->pending) LightEvent_Wait(&job->idle);
    job->size = 0;
    LightEvent_Signal(&job->ready);
    ks_thread_join(job->thread);
    free(job);
}

u32 ks_thread_id(void)
{
    u32 id = 0;
    svcGetThreadId(&id, CUR_THREAD_HANDLE);
    return id;
}
