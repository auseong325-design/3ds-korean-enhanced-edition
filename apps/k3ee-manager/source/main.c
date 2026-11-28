// k3ee 관리 앱 — 뼈대(읽기 전용).
// 모듈마다 SD의 Luma 패치 파일(배포 도구가 남긴 .k3ee-manifest.json)과 필요한 순정 타이틀의 설치 여부·버전을 보여 준다.
// 엇갈림 Mii 광장 업데이트·DLC 버전과, 함께 쓰는 다른 프로젝트의 시스템 모듈 패치 파일도 보여 준다.
// 설치·삭제·병합은 아직 하지 않는다(PC의 scripts/deploy_sd.py가 한다). 글자는 본체 공유 글꼴로 그리므로 한국 본체에서 한글이 나온다.
#include <3ds.h>
#include <citro2d.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>

typedef struct {
    const char *name;
    const char *label;
    u64 luma_tid;
    const u64 *installs;        // 앞 install_count개: CDN 순정 타이틀(NAND), 뒤 user_count개: 소유자가 직접 설치(SD)
    int install_count;
    int user_count;
    bool new3ds_only;
} K3eeModule;

#include "modules_gen.h"   // scripts/build_manager.py가 modules/*/module.json에서 만든다

#define PLAZA_UPDATE 0x0004000E00027800ULL
#define PLAZA_DLC    0x0004008C00027800ULL
#define PLAZA_LATE_VERSION 14464
#define PLAZA_STOCK_VERSION 9216

typedef enum { ST_NONE, ST_PARTIAL, ST_OK } Status;

typedef struct {
    bool patch;          // luma/titles/<TID>/.k3ee-manifest.json
    bool merged;         // code.ips.before-k3ee (다른 프로젝트 패치와 병합됨)
    int installed;       // 설치된 순정 타이틀 수
    u16 versions[8];     // 설치 버전 (없으면 0xFFFF)
    Status status;
} ModuleState;

static ModuleState g_state[K3EE_MODULE_COUNT];
static u16 g_plaza_update = 0xFFFF, g_plaza_dlc = 0xFFFF;
static bool g_new3ds;

static const struct { const char *file; const char *what; } SYSMODULE_PATCHES[] = {
    {"0004013000003802", "act"},
    {"0004013000003202", "friends"},
    {"0004013000002902", "http"},
    {"0004013000002E02", "socket"},
    {"0004013000002F02", "ssl"},
    {"0004013000003402", "boss"},
};
#define SYSMODULE_PATCH_COUNT (sizeof(SYSMODULE_PATCHES) / sizeof(SYSMODULE_PATCHES[0]))
static bool g_sysmodule[SYSMODULE_PATCH_COUNT];

static bool file_exists(const char *path)
{
    struct stat st;
    return stat(path, &st) == 0;
}

static bool sysmodule_patch_exists(const char *tid)
{
    static const char *exts[] = {"ips", "bps", "ups", "cxi"};
    char path[96];
    for (int i = 0; i < 4; i++) {
        snprintf(path, sizeof(path), "sdmc:/luma/sysmodules/%s.%s", tid, exts[i]);
        if (file_exists(path))
            return true;
    }
    return false;
}

static u16 title_version(FS_MediaType media, u64 tid)
{
    AM_TitleEntry entry;
    if (R_FAILED(AM_GetTitleInfo(media, 1, &tid, &entry)))
        return 0xFFFF;
    return entry.version;
}

static void scan(void)
{
    char path[128];
    for (int i = 0; i < K3EE_MODULE_COUNT; i++) {
        const K3eeModule *m = &K3EE_MODULES[i];
        ModuleState *s = &g_state[i];
        memset(s, 0, sizeof(*s));
        snprintf(path, sizeof(path), "sdmc:/luma/titles/%016llX/.k3ee-manifest.json", m->luma_tid);
        s->patch = file_exists(path);
        snprintf(path, sizeof(path), "sdmc:/luma/titles/%016llX/code.ips.before-k3ee", m->luma_tid);
        s->merged = file_exists(path);
        int total = m->install_count + m->user_count;
        for (int k = 0; k < total && k < 8; k++) {
            FS_MediaType media = k < m->install_count ? MEDIATYPE_NAND : MEDIATYPE_SD;
            s->versions[k] = title_version(media, m->installs[k]);
            if (s->versions[k] != 0xFFFF)
                s->installed++;
        }
        bool titles_ok = s->installed == total;
        if (s->patch && titles_ok)
            s->status = ST_OK;
        else if (s->patch || s->installed)
            s->status = ST_PARTIAL;
        else
            s->status = ST_NONE;
    }
    g_plaza_update = title_version(MEDIATYPE_SD, PLAZA_UPDATE);
    g_plaza_dlc = title_version(MEDIATYPE_SD, PLAZA_DLC);
    for (unsigned i = 0; i < SYSMODULE_PATCH_COUNT; i++)
        g_sysmodule[i] = sysmodule_patch_exists(SYSMODULE_PATCHES[i].file);
}

// ── 그리기 ──
static C2D_TextBuf g_buf;

static void text(float x, float y, float size, u32 color, const char *fmt, ...)
{
    char line[256];
    va_list args;
    va_start(args, fmt);
    vsnprintf(line, sizeof(line), fmt, args);
    va_end(args);
    C2D_Text t;
    C2D_TextParse(&t, g_buf, line);
    C2D_TextOptimize(&t);
    C2D_DrawText(&t, C2D_WithColor, x, y, 0.5f, size, size, color);
}

static const char *status_mark(Status s)
{
    return s == ST_OK ? "●" : s == ST_PARTIAL ? "△" : "○";
}

static u32 status_color(Status s)
{
    return s == ST_OK ? C2D_Color32(0x1E, 0x8C, 0x3C, 0xFF)
         : s == ST_PARTIAL ? C2D_Color32(0xC8, 0x82, 0x00, 0xFF)
         : C2D_Color32(0x80, 0x80, 0x80, 0xFF);
}

#define ROW_PLAZA K3EE_MODULE_COUNT          // 목록 끝의 엇갈림 Mii 광장 줄
#define ROW_OTHERS (K3EE_MODULE_COUNT + 1)    // 다른 프로젝트 패치 줄
#define ROW_COUNT (K3EE_MODULE_COUNT + 2)

static Status plaza_status(void)
{
    if (g_plaza_update == PLAZA_LATE_VERSION && g_plaza_dlc != 0xFFFF)
        return ST_OK;
    return g_plaza_update == 0xFFFF && g_plaza_dlc == 0xFFFF ? ST_NONE : ST_PARTIAL;
}

static void draw_top(int selected)
{
    const u32 ink = C2D_Color32(0x20, 0x20, 0x20, 0xFF);
    text(12, 8, 0.6f, ink, "3DS 한국판 기능 복원 — 설치 상태");
    for (int i = 0; i < ROW_COUNT; i++) {
        float y = 32 + i * 18;        // 줄 10개까지 바닥 안내(y=222) 위에 들어간다
        if (i == selected)
            C2D_DrawRectSolid(6, y - 1, 0.4f, 388, 18, C2D_Color32(0xD8, 0xE8, 0xF8, 0xFF));
        if (i < K3EE_MODULE_COUNT) {
            const K3eeModule *m = &K3EE_MODULES[i];
            text(14, y, 0.5f, status_color(g_state[i].status), "%s", status_mark(g_state[i].status));
            text(34, y, 0.5f, ink, "%s%s", m->label, m->new3ds_only && !g_new3ds ? " (New 3DS 전용)" : "");
        } else if (i == ROW_PLAZA) {
            Status s = plaza_status();
            text(14, y, 0.5f, status_color(s), "%s", status_mark(s));
            text(34, y, 0.5f, ink, "엇갈림 Mii 광장 후기 버전");
        } else {
            text(34, y, 0.5f, ink, "함께 쓰는 다른 프로젝트의 패치");
        }
    }
    text(12, 222, 0.45f, C2D_Color32(0x60, 0x60, 0x60, 0xFF), "● 설치됨  △ 일부만  ○ 없음        ↑↓ 고르기  START 끝내기");
}

static void draw_bottom(int selected)
{
    const u32 ink = C2D_Color32(0x20, 0x20, 0x20, 0xFF);
    const u32 dim = C2D_Color32(0x60, 0x60, 0x60, 0xFF);
    if (selected < K3EE_MODULE_COUNT) {
        const K3eeModule *m = &K3EE_MODULES[selected];
        const ModuleState *s = &g_state[selected];
        text(8, 8, 0.55f, ink, "%s", m->label);
        text(8, 30, 0.45f, dim, "모듈 %s", m->name);
        text(8, 52, 0.45f, ink, "Luma 패치(luma/titles/%016llX): %s", m->luma_tid, s->patch ? "있음" : "없음");
        if (s->merged)
            text(8, 70, 0.45f, dim, "다른 프로젝트의 code.ips와 병합됨(원본은 code.ips.before-k3ee)");
        int total = m->install_count + m->user_count;
        text(8, 94, 0.45f, ink, m->user_count ? "필요한 타이틀(직접 설치, SD):" : "필요한 순정 타이틀(NAND):");
        for (int k = 0; k < total && k < 8; k++) {
            if (s->versions[k] == 0xFFFF)
                text(16, 112 + k * 17, 0.45f, dim, "%016llX  없음", m->installs[k]);
            else
                text(16, 112 + k * 17, 0.45f, ink, "%016llX  v%u", m->installs[k], s->versions[k]);
        }
        if (total == 0)
            text(16, 112, 0.45f, dim, "없음(본체에 이미 있는 타이틀을 고친다)");
    } else if (selected == ROW_PLAZA) {
        text(8, 8, 0.55f, ink, "엇갈림 Mii 광장 후기 버전");
        if (g_plaza_update == 0xFFFF)
            text(8, 36, 0.45f, dim, "업데이트: 없음");
        else
            text(8, 36, 0.45f, ink, "업데이트: v%u%s", g_plaza_update,
                 g_plaza_update == PLAZA_LATE_VERSION ? " (이 프로젝트의 후기 버전)"
                 : g_plaza_update == PLAZA_STOCK_VERSION ? " (정발)" : "");
        if (g_plaza_dlc == 0xFFFF)
            text(8, 56, 0.45f, dim, "추가 콘텐츠: 없음");
        else
            text(8, 56, 0.45f, ink, "추가 콘텐츠: v%u%s", g_plaza_dlc, g_plaza_dlc == 0 ? " (정발)" : "");
        text(8, 84, 0.45f, dim, "설치·되돌리기는 SD의 cias/k3ee-plaza/설치안내.txt");
    } else {
        text(8, 8, 0.55f, ink, "다른 프로젝트의 시스템 모듈 패치");
        text(8, 30, 0.45f, dim, "luma/sysmodules (Nimbus·NetPass 등). 이 앱은 읽기만 한다");
        for (unsigned i = 0; i < SYSMODULE_PATCH_COUNT; i++)
            text(16, 54 + i * 18, 0.45f, g_sysmodule[i] ? ink : dim, "%s (%s): %s",
                 SYSMODULE_PATCHES[i].what, SYSMODULE_PATCHES[i].file, g_sysmodule[i] ? "있음" : "없음");
    }
}

int main(void)
{
    gfxInitDefault();
    C3D_Init(C3D_DEFAULT_CMDBUF_SIZE);
    C2D_Init(C2D_DEFAULT_MAX_OBJECTS);
    C2D_Prepare();
    C3D_RenderTarget *top = C2D_CreateScreenTarget(GFX_TOP, GFX_LEFT);
    C3D_RenderTarget *bottom = C2D_CreateScreenTarget(GFX_BOTTOM, GFX_LEFT);
    g_buf = C2D_TextBufNew(8192);

    APT_CheckNew3DS(&g_new3ds);
    bool am = R_SUCCEEDED(amInit());
    if (am)
        scan();

    int selected = 0;
    while (aptMainLoop()) {
        hidScanInput();
        u32 down = hidKeysDown();
        if (down & KEY_START)
            break;
        if (down & KEY_DOWN)
            selected = (selected + 1) % ROW_COUNT;
        if (down & KEY_UP)
            selected = (selected + ROW_COUNT - 1) % ROW_COUNT;
        if ((down & KEY_Y) && am)
            scan();   // 다시 읽기

        C2D_TextBufClear(g_buf);
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C2D_TargetClear(top, C2D_Color32(0xF4, 0xF4, 0xF0, 0xFF));
        C2D_SceneBegin(top);
        if (am)
            draw_top(selected);
        else
            text(12, 100, 0.6f, C2D_Color32(0xB0, 0, 0, 0xFF), "am:u 서비스를 열 수 없습니다(Luma3DS 필요).");
        C2D_TargetClear(bottom, C2D_Color32(0xFF, 0xFF, 0xFF, 0xFF));
        C2D_SceneBegin(bottom);
        if (am)
            draw_bottom(selected);
        C3D_FrameEnd(0);
    }

    if (am)
        amExit();
    C2D_TextBufDelete(g_buf);
    C2D_Fini();
    C3D_Fini();
    gfxExit();
    return 0;
}
