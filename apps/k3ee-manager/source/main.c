// k3ee 관리 앱 — 3DS 한국판 기능 복원의 통합 관리 도구.
//
// 하는 일
// - 기능별로 켜기·끄기: 필요한 순정 타이틀을 닌텐도 업데이트 CDN에서 받아(또는 SD의 CIA로) 설치하고, Luma 패치 파일을 SD에 올린다
// - 다른 프로젝트(Nimbus 등)의 code.ips와 자동 병합, 상대가 업데이트·제거됐을 때 다시 맞추기
// - 설치 전 확인: 본체 지역·기종, 패치 대상 타이틀의 버전, 로더를 멈추게 하는 파일, 배터리·빈 공간
// - 직접 만든 CIA(엇갈림 Mii 광장 후기 버전 등) 설치·되돌리기, 전체 원복
// 패치 묶음(패키지)은 이 앱의 RomFS에 들어 있다(scripts/build_manager.py). 로직은 core/에 있고 PC에서 시험한다.
#include <3ds.h>
#include <citro2d.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "core/backups.h"
#include "core/companion.h"
#include "core/feature.h"
#include "core/prepare.h"
#include "core/runmode.h"
#include "core/savebak.h"
#include "core/util.h"
#include "plat.h"

u32 __stacksize__ = 0x10000;        // 경로 버퍼를 여럿 쓰는 함수가 있어 기본(32KB)보다 넉넉히 잡는다

#define COLOR(r, g, b) C2D_Color32(r, g, b, 0xFF)
#define INK COLOR(0x20, 0x20, 0x20)
#define DIM COLOR(0x66, 0x66, 0x66)
#define GREEN COLOR(0x1E, 0x8C, 0x3C)
#define ORANGE COLOR(0xC8, 0x78, 0x00)
#define RED COLOR(0xB4, 0x20, 0x20)
#define BLUE COLOR(0x1C, 0x5C, 0xB8)
#define PAPER_TOP COLOR(0xF4, 0xF4, 0xF0)
#define PAPER_BOTTOM COLOR(0xFF, 0xFF, 0xFF)
#define HILITE COLOR(0xD8, 0xE8, 0xF8)

#define BTN_A "\xEE\x80\x80"
#define BTN_B "\xEE\x80\x81"
#define BTN_X "\xEE\x80\x82"
#define BTN_Y "\xEE\x80\x83"

static KPackage g_pkg;
static KState g_state;
static PlatInfo g_info;
static C3D_RenderTarget *g_top, *g_bottom;
static C2D_TextBuf g_buf;
static bool g_quit;                 // 시스템이 종료를 요청했다
static bool g_dirty;                // 본체를 다시 켜야 적용되는 변경이 있었다
static bool g_to_launcher;          // 별도 앱을 열려고 Homebrew Launcher로 돌아간다(다시 시작을 묻지 않는다)
static char g_fatal[256];

// ── 글자 그리기 ─────────────────────────────────────────────────────────
// citro2d는 글꼴의 칸 높이를 30으로 맞춰 그린다(지역마다 공유 글꼴의 칸 높이가 다르다). 폭·줄 높이 계산도 같은 배율을 쓴다.
static float font_scale(void)
{
    static float scale;
    if (scale == 0) {
        u8 cell = fontGetGlyphInfo(NULL)->cellHeight;
        scale = cell ? 30.0f / cell : 1.0f;
    }
    return scale;
}

static float line_height(float size)
{
    return fontGetInfo(NULL)->lineFeed * size * font_scale();
}

static float glyph_width(u32 code, float size)
{
    charWidthInfo_s *info = fontGetCharWidthInfo(NULL, fontGlyphIndexFromCodePoint(NULL, code));
    return info ? info->charWidth * size * font_scale() : 0;
}

static float text_width(const char *text, float size)
{
    float width = 0;
    const u8 *p = (const u8 *)text;
    while (*p) {
        u32 code;
        ssize_t units = decode_utf8(&code, p);
        if (units <= 0)
            break;
        width += glyph_width(code, size);
        p += units;
    }
    return width;
}

static void draw_span(float x, float y, float size, u32 color, const char *text, size_t length)
{
    char line[320];
    if (length >= sizeof(line))
        length = sizeof(line) - 1;
    memcpy(line, text, length);
    line[length] = 0;
    C2D_Text parsed;
    if (!C2D_TextParse(&parsed, g_buf, line))
        return;                      // 글자 버퍼가 찼다: 이 줄은 건너뛴다
    C2D_TextOptimize(&parsed);
    C2D_DrawText(&parsed, C2D_WithColor, x, y, 0.5f, size, size, color);
}

// 너비에 맞춰 줄을 바꿔 그린다(공백에서, 낱말이 너무 길면 글자에서). 다음 줄의 y를 돌려준다. max_y를 넘는 줄은 그리지 않는다.
static float draw_wrapped(float x, float y, float width, float size, u32 color, float max_y, const char *text)
{
    const u8 *p = (const u8 *)text;
    float step = line_height(size);
    while (*p) {
        const u8 *start = p, *last_space = NULL, *end = p;
        float used = 0;
        bool newline = false;
        while (*end) {
            u32 code;
            ssize_t units = decode_utf8(&code, end);
            if (units <= 0) {
                units = 1;
                code = '?';
            }
            if (code == '\n') {
                newline = true;
                break;
            }
            float w = glyph_width(code, size);
            if (used + w > width && end > start) {
                if (last_space)
                    end = last_space;
                break;
            }
            if (code == ' ')
                last_space = end;
            used += w;
            end += units;
        }
        if (y + step <= max_y)
            draw_span(x, y, size, color, (const char *)start, (size_t)(end - start));
        y += step;
        p = end;
        if (newline)
            p++;
        while (*p == ' ')
            p++;
    }
    return y;
}

static void draw_text(float x, float y, float size, u32 color, const char *fmt, ...) __attribute__((format(printf, 5, 6)));
static void draw_text(float x, float y, float size, u32 color, const char *fmt, ...)
{
    char line[320];
    va_list args;
    va_start(args, fmt);
    vsnprintf(line, sizeof(line), fmt, args);
    va_end(args);
    draw_span(x, y, size, color, line, strlen(line));
}

static bool frame_begin(void)
{
    if (!C3D_FrameBegin(C3D_FRAME_SYNCDRAW))
        return false;
    C2D_TextBufClear(g_buf);
    return true;
}

static void scene(C3D_RenderTarget *target, u32 color)
{
    C2D_TargetClear(target, color);
    C2D_SceneBegin(target);
}

static void frame_end(void)
{
    C3D_FrameEnd(0);
}

static bool keep_running(void)
{
    if (!g_quit && !aptMainLoop())
        g_quit = true;
    return !g_quit;
}

// ── 목록(위 화면) ───────────────────────────────────────────────────────
typedef enum { ROW_FEATURE, ROW_CIA, ROW_SAVE, ROW_TOOL, ROW_ACTION } RowKind;
typedef enum { ACT_RECOMMENDED, ACT_REPAIR, ACT_REMOVE_ALL, ACT_INFO, ACT_BACKUPS, ACT_PREPARE, ACT_COUNT } Action;
typedef enum { VIEW_LIST, VIEW_TILES, VIEW_ICONS } View;

static const char *ACTION_LABEL[ACT_COUNT] = {
    "권장 기능 모두 켜기", "점검하고 손보기", "모두 끄기(원래대로)", "본체·환경 정보", "백업 관리", "업데이트·추가 콘텐츠 만들기",
};
static const char *const ACTION_ICON[ACT_COUNT] = {"recommended", "repair", "remove-all", "environment", "backups", "manual"};

static int g_selected;
static View g_view;
static KCompanionState g_comp[K_MAX_COMPANIONS];    // 별도 앱(배지 시험 앱)을 SD에서 찾은 결과. 읽기만 한다

static void check_companions(void)
{
    for (int i = 0; i < g_pkg.companion_count; i++)
        k_companion_check(g_state.env.sd_root, &g_pkg.companion[i], &g_comp[i]);
}

static int row_count(void)
{
    return g_pkg.feature_count + g_pkg.cia_count + g_pkg.save_count + g_pkg.companion_count + ACT_COUNT;
}

static RowKind row_kind(int row, int *index)
{
    if (row < g_pkg.feature_count) {
        *index = row;
        return ROW_FEATURE;
    }
    row -= g_pkg.feature_count;
    if (row < g_pkg.cia_count) {
        *index = row;
        return ROW_CIA;
    }
    row -= g_pkg.cia_count;
    if (row < g_pkg.save_count) {
        *index = row;
        return ROW_SAVE;
    }
    row -= g_pkg.save_count;
    if (row < g_pkg.companion_count) {
        *index = row;
        return ROW_TOOL;
    }
    *index = row - g_pkg.companion_count;
    return ROW_ACTION;
}

static const char *status_mark(KStatus status)
{
    return status == K_ST_ON ? "●" : status == K_ST_PARTIAL ? "△" : status == K_ST_BLOCKED ? "×" : "○";
}

static u32 status_color(KStatus status)
{
    return status == K_ST_ON ? GREEN : status == K_ST_PARTIAL ? ORANGE : DIM;
}

static const char *status_word(KStatus status, bool enabled)
{
    switch (status) {
    case K_ST_ON: return "켜짐";
    case K_ST_PARTIAL: return "손볼 곳 있음";
    case K_ST_BLOCKED: return enabled ? "못 씀(꺼야 함)" : "이 본체에서 못 씀";
    default: return "꺼짐";
    }
}

static const char *preparation_word(KStatus status)
{
    return status == K_ST_ON ? "버전 확인" : status == K_ST_PARTIAL ? "일부 확인" : "준비 필요";
}

static const char *feature_word(const KFeatState *st)
{
    if (g_pkg.patch_only && st->status == K_ST_BLOCKED && !st->enabled &&
        (st->titles_missing || st->titles_wrong))
        return "준비 필요";
    return status_word(st->status, st->enabled);
}

static const char *cia_word(const KCiaState *st)
{
    if (g_pkg.patch_only)
        return preparation_word(st->status);
    if (st->held)
        return st->held_present ? "지우기 필요" : "확인 중";
    return st->status == K_ST_ON ? "설치됨" : st->status == K_ST_PARTIAL ? "손볼 곳 있음"
           : st->status == K_ST_BLOCKED ? "설치 불가" : "설치 안 됨";
}

enum { TILE_COLS = 3, TILE_ROWS = 3, ICON_COLS = 4, ICON_ROWS = 2 };
enum { ICON_SLOTS = ICON_COLS * ICON_ROWS, ICON_TEX_SIZE = 64, ICON_PIXELS = ICON_TEX_SIZE * ICON_TEX_SIZE };

static struct {
    C3D_Tex texture;
    bool ready;
} g_icons[ICON_SLOTS];
static u8 g_icon_bytes[ICON_PIXELS * 4];
static int g_icon_first = -1, g_icon_next;
static const Tex3DS_SubTexture ICON_SUB = {
    // 48×48 아이콘은 64×64 GPU 텍스처의 아래쪽 Y 영역에 들어간다.
    .width = 48, .height = 48, .left = 0.0f, .top = 0.75f, .right = 0.75f, .bottom = 0.0f,
};

static const char *row_label(RowKind kind, int index)
{
    switch (kind) {
    case ROW_FEATURE: return g_pkg.feature[index].label;
    case ROW_CIA: return g_pkg.cia[index].label;
    case ROW_SAVE: return g_pkg.save[index].label;
    case ROW_TOOL: return g_pkg.companion[index].label;
    case ROW_ACTION: return ACTION_LABEL[index];
    }
    return "";
}

static const char *icon_id(RowKind kind, int index)
{
    switch (kind) {
    case ROW_FEATURE: return g_pkg.feature[index].id;
    case ROW_CIA: return g_pkg.cia[index].id;
    case ROW_SAVE: return g_pkg.save[index].id;
    case ROW_TOOL: return g_pkg.companion[index].id;
    case ROW_ACTION: return ACTION_ICON[index];
    }
    return "fallback";
}

static bool read_icon_file(const char *id, const char *extension, size_t size)
{
    char path[K_PATH_MAX];
    int length = snprintf(path, sizeof(path), "%s/icons/%s.%s", g_pkg.root, id, extension);
    if (length < 0 || (size_t)length >= sizeof(path))
        return false;
    FILE *file = fopen(path, "rb");
    if (!file)
        return false;
    bool ok = fread(g_icon_bytes, 1, size, file) == size && fgetc(file) == EOF && !ferror(file);
    fclose(file);
    return ok;
}

static int read_icon(int row)
{
    int index;
    RowKind kind = row_kind(row, &index);
    const char *id = icon_id(kind, index);
    if (read_icon_file(id, "565", ICON_PIXELS * 2))
        return 2;
    if (read_icon_file(id, "rgba", ICON_PIXELS * 4) || read_icon_file("fallback", "rgba", ICON_PIXELS * 4))
        return 4;
    return 0;
}

static bool upload_icon(C3D_Tex *texture, int bytes_per_pixel)
{
    if (!texture->data) {
        if (!C3D_TexInit(texture, ICON_TEX_SIZE, ICON_TEX_SIZE, GPU_RGBA8))
            return false;
        C3D_TexSetFilter(texture, GPU_NEAREST, GPU_NEAREST);
        C3D_TexSetWrap(texture, GPU_CLAMP_TO_EDGE, GPU_CLAMP_TO_EDGE);
    }
    if (bytes_per_pixel == 4) {
        C3D_TexUpload(texture, g_icon_bytes);
    } else {
        // 픽셀 순서는 유지하고 RGB565를 GPU의 리틀 엔디언 RGBA8로 넓힌다.
        u8 *rgba = C3D_Tex2DGetImagePtr(texture, 0, NULL);
        for (int i = 0; i < ICON_PIXELS; i++) {
            u16 color = g_icon_bytes[2 * i] | (g_icon_bytes[2 * i + 1] << 8);
            u8 r = color >> 11, g = (color >> 5) & 63, b = color & 31;
            rgba[4 * i] = 255;
            rgba[4 * i + 1] = (b << 3) | (b >> 2);
            rgba[4 * i + 2] = (g << 2) | (g >> 4);
            rgba[4 * i + 3] = (r << 3) | (r >> 2);
        }
    }
    C3D_TexFlush(texture);
    return true;
}

static bool list_frame_begin(void)
{
    bool pending = false;
    int format = 0;
    if (g_view == VIEW_ICONS) {
        int first = g_selected / ICON_SLOTS * ICON_SLOTS;
        if (first != g_icon_first) {
            g_icon_first = first;
            g_icon_next = 0;
        }
        pending = g_icon_next < ICON_SLOTS && first + g_icon_next < row_count();
        if (pending)
            format = read_icon(first + g_icon_next);
    }
    // 읽기는 GPU 프레임 밖에서 한 장씩 하고, 이전 GPU 작업이 끝난 뒤에만 덮어쓴다.
    if (!frame_begin())
        return false;
    if (pending) {
        g_icons[g_icon_next].ready = format && upload_icon(&g_icons[g_icon_next].texture, format);
        g_icon_next++;
    }
    return true;
}

static void draw_icons(float top)
{
    const int first = g_icon_first;
    const int rows = row_count();
    float height = (218.0f - top) / ICON_ROWS;
    for (int row = first; row < rows && row < first + ICON_SLOTS; row++) {
        int offset = row - first, index;
        RowKind kind = row_kind(row, &index);
        float x = 7.0f + (offset % ICON_COLS) * 98.0f;
        float y = top + (offset / ICON_COLS) * height;
        bool selected = row == g_selected;
        C2D_DrawRectSolid(x, y, 0.30f, 92, height - 4, selected ? HILITE : PAPER_BOTTOM);
        if (selected)
            C2D_DrawRectSolid(x, y, 0.35f, 3, height - 4, BLUE);
        if (offset < g_icon_next && g_icons[offset].ready) {
            C2D_Image image = { &g_icons[offset].texture, &ICON_SUB };
            C2D_DrawImageAt(image, x + 22, y + 3, 0.55f, NULL, 1.0f, 1.0f);
        }
        draw_wrapped(x + 6, y + 52, 80, 0.34f, INK, y + height - 4, row_label(kind, index));
    }
}

static void draw_tiles(float top)
{
    int rows = row_count();
    int per_page = TILE_COLS * TILE_ROWS;
    int first = g_selected / per_page * per_page;
    float height = (216.0f - top) / TILE_ROWS;
    for (int row = first; row < rows && row < first + per_page; row++) {
        int offset = row - first, index;
        RowKind kind = row_kind(row, &index);
        float x = 8.0f + (offset % TILE_COLS) * 129.0f;
        float y = top + (offset / TILE_COLS) * height;
        const char *label = row_label(kind, index), *state = NULL;
        u32 state_color = DIM;
        switch (kind) {
        case ROW_FEATURE: {
            const KFeatState *st = &g_state.feat[index];
            state = feature_word(st);
            state_color = status_color(st->status);
            break;
        }
        case ROW_CIA:
            state = cia_word(&g_state.cia[index]);
            state_color = status_color(g_state.cia[index].status);
            break;
        case ROW_SAVE:
            state = "백업";
            break;
        case ROW_TOOL:
            state = "별도 앱";
            break;
        default:
            break;
        }
        C2D_DrawRectSolid(x, y, 0.30f, 122, height - 5, row == g_selected ? HILITE : PAPER_BOTTOM);
        if (row == g_selected)
            C2D_DrawRectSolid(x, y, 0.35f, 3, height - 5, BLUE);
        draw_wrapped(x + 9, y + 6, 105, 0.43f, INK, y + height - 16, label);
        if (state)
            draw_text(x + 9, y + height - 20, 0.34f, state_color, "%s", state);
    }
}

// 화면에 쓸 짧은 경로: luma/titles/<TID>/code.ips → <TID>/code.ips, luma/sysmodules/<파일> → <파일>
static const char *short_luma_path(const char *path)
{
    static const char *prefixes[] = {"luma/titles/", "luma/sysmodules/"};
    for (size_t i = 0; i < sizeof(prefixes) / sizeof(prefixes[0]); i++)
        if (!strncmp(path, prefixes[i], strlen(prefixes[i])))
            return path + strlen(prefixes[i]);
    return path;
}

// 지금 Luma 버전이 패키지 색인의 ｢실기에서 확인한 버전｣(V 줄)에 있는가. Luma가 아니면 따지지 않는다.
static bool luma_tested(void)
{
    return !g_info.luma || k_luma_tested(&g_pkg, K_LUMA_VERSION(g_info.luma_major, g_info.luma_minor, g_info.luma_build));
}

#define READ_ONLY_TEXT "설치형(HOME 메뉴에서 연 관리 앱)은 이 본체에서 설치된 타이틀을 읽지 못해 기능 상태를 확인할 수 없습니다. " \
                       "기능 켜기·끄기·설치는 Homebrew Launcher에서 k3ee.3dsx로 하십시오."

// 설치형인데 AM으로 타이틀을 읽지 못한다: 보기만 한다(docs/MANAGER.md 10절)
static bool read_only(void)
{
    return g_info.installed && !g_info.am_read;
}

static const char *banner(void)
{
    static char text[320];
    if (!g_info.region_ok)
        return "한국판(KOR) 본체가 아닙니다. 보기만 할 수 있습니다. (KOR region consoles only)";
    if (read_only()) {
        snprintf(text, sizeof(text), "설치형: 설치된 타이틀을 읽지 못해(AM %08lX) 보기만 합니다. 바꾸는 작업은 Homebrew Launcher의 k3ee.3dsx로 하십시오.",
                 (unsigned long)g_info.am_read_result);
        return text;
    }
    if (!g_info.luma)
        return "Luma3DS가 아닙니다. 패치는 Luma3DS에서만 적용됩니다.";
    if (g_info.game_patching == 0)
        return "Luma 설정의 ｢Enable game patching｣이 꺼져 있습니다. 켜야 패치가 적용됩니다(SELECT를 누른 채 켜기).";
    if (g_state.ips.count > 0) {
        snprintf(text, sizeof(text), "지금 Luma가 읽지 못하는 IPS가 %d개 있습니다(%s 등). 그 타이틀을 켜면 멈춥니다. 목록 끝 ｢본체·환경 정보｣를 보세요.",
                 g_state.ips.count, short_luma_path(g_state.ips.issue[0].path));
        return text;
    }
    if (!luma_tested()) {
        snprintf(text, sizeof(text), "Luma3DS v%u.%u.%u는 이 패키지가 실기에서 확인하지 않은 버전입니다. 이상하면 이전 boot.firm으로 되돌려 주세요.",
                 g_info.luma_major, g_info.luma_minor, g_info.luma_build);
        return text;
    }
    if (g_info.installed)
        return "설치형(개발판): 타이틀 설치·삭제, 인터넷 받기, 세이브 백업은 하지 않습니다. 그런 일은 Homebrew Launcher의 k3ee.3dsx로 하십시오.";
    return NULL;
}

static void draw_list(void)
{
    scene(g_top, PAPER_TOP);
    draw_text(10, 6, 0.55f, INK, "%s", g_pkg.patch_only ? "3DS 한국판 패치"
              : g_info.installed ? "한국판 기능 복원 - 관리 (설치형)" : "3DS 한국판 기능 복원 - 관리");
    draw_text(392 - text_width(g_pkg.build, 0.38f), 10, 0.38f, DIM, "%s", g_pkg.build);
    const char *warning = banner();
    float y0 = 28;
    if (warning)
        y0 = draw_wrapped(10, 26, 380, 0.42f, RED, 60, warning) + 2;
    if (g_view != VIEW_LIST) {
        if (g_view == VIEW_ICONS)
            draw_icons(y0);
        else
            draw_tiles(y0);
        draw_text(10, 225, 0.4f, DIM, "십자 이동   " BTN_A " 선택   " BTN_X " %s   " BTN_Y " 다시 읽기   START 끝내기",
                  g_view == VIEW_TILES ? "아이콘 보기" : "목록 보기");
        return;
    }
    int rows = row_count();
    float step = 15.0f;
    int visible = (int)((225 - y0) / step);
    int first = 0;
    if (g_selected >= visible)
        first = g_selected - visible + 1;
    for (int row = first; row < rows && row < first + visible; row++) {
        float y = y0 + (row - first) * step;
        int index;
        RowKind kind = row_kind(row, &index);
        if (row == g_selected)
            C2D_DrawRectSolid(6, y, 0.4f, 388, step, HILITE);
        if (kind == ROW_FEATURE) {
            const KFeatState *st = &g_state.feat[index];
            draw_text(12, y, 0.47f, status_color(st->status), "%s", status_mark(st->status));
            draw_text(30, y, 0.47f, st->status == K_ST_BLOCKED ? DIM : INK, "%s", g_pkg.feature[index].label);
            draw_text(288, y + 1, 0.42f, status_color(st->status), "%s", feature_word(st));
        } else if (kind == ROW_CIA) {
            const KCiaState *st = &g_state.cia[index];
            draw_text(12, y, 0.47f, status_color(st->status), "%s", status_mark(st->status));
            draw_text(30, y, 0.47f, st->status == K_ST_BLOCKED ? DIM : INK, "%s", g_pkg.cia[index].label);
            draw_text(288, y + 1, 0.42f, status_color(st->status), "%s", cia_word(st));
        } else if (kind == ROW_SAVE) {
            draw_text(12, y, 0.47f, BLUE, "→");
            draw_text(30, y, 0.47f, INK, "%s 백업", g_pkg.save[index].label);
            draw_text(288, y + 1, 0.42f, DIM, "SD로 복사");
        } else if (kind == ROW_TOOL) {
            KCompStatus cs = g_comp[index].status;
            draw_text(12, y, 0.47f, BLUE, "→");
            draw_text(30, y, 0.47f, INK, "%s (별도 앱)", g_pkg.companion[index].label);
            draw_text(288, y + 1, 0.42f, cs == K_COMP_OK ? GREEN : cs == K_COMP_OTHER ? ORANGE : DIM, "%s",
                      cs == K_COMP_OK ? "SD에 있음" : cs == K_COMP_OTHER ? "다른 파일" : "파일 없음");
        } else {
            draw_text(12, y, 0.47f, BLUE, "→");
            draw_text(30, y, 0.47f, BLUE, "%s", ACTION_LABEL[index]);
        }
    }
    draw_text(10, 225, 0.4f, DIM, "↑↓ 고르기   " BTN_A " 선택   " BTN_X " 타일 보기   " BTN_Y " 다시 읽기   START 끝내기");
}

static void format_size(u64 bytes, char *out, size_t size)
{
    if (bytes >= 1024 * 1024)
        snprintf(out, size, "%.1f MB", (double)bytes / (1024.0 * 1024.0));
    else
        snprintf(out, size, "%llu KB", (unsigned long long)((bytes + 1023) / 1024));
}

static void draw_detail(void)
{
    scene(g_bottom, PAPER_BOTTOM);
    int index;
    RowKind kind = row_kind(g_selected, &index);
    float y = 6;
    char text[K_TEXT + 160];
    if (kind == ROW_FEATURE) {
        const KFeature *f = &g_pkg.feature[index];
        const KFeatState *st = &g_state.feat[index];
        y = draw_wrapped(8, y, 304, 0.52f, INK, 240, f->label);
        draw_text(8, y, 0.45f, status_color(st->status), "%s %s", status_mark(st->status), feature_word(st));
        y += line_height(0.45f) + 3;
        if (!strcmp(f->id, "manual")) {
            draw_text(8, y, 0.44f, INK, "시스템 메뉴 설명서  %u%%", g_pkg.manual_system);
            y += line_height(0.44f);
            draw_text(8, y, 0.44f, INK, "전체 설명서  %u%%", g_pkg.manual_all);
            y += line_height(0.44f) + 3;
        }
        y = draw_wrapped(8, y, 304, 0.43f, INK, 210, f->summary) + 2;
        if (f->note[0])
            y = draw_wrapped(8, y, 304, 0.41f, DIM, 210, f->note) + 2;
        if (st->titles_total) {
            u64 need = k_feature_download_size(&g_state, k_feature_closure(&g_state, index));
            char size[24];
            format_size(need, size, sizeof(size));
            if (g_pkg.patch_only)
                snprintf(text, sizeof(text), "필요한 타이틀 %d개 중 %d개 확인", st->titles_total, st->titles_ok);
            else if (need)
                snprintf(text, sizeof(text), "필요한 순정 타이틀 %d개 중 %d개 설치됨 (받을 양 %s)", st->titles_total, st->titles_ok, size);
            else
                snprintf(text, sizeof(text), "필요한 순정 타이틀 %d개 모두 설치됨", st->titles_total);
            y = draw_wrapped(8, y, 304, 0.41f, DIM, 210, text) + 2;
        }
        if (st->reason[0])
            y = draw_wrapped(8, y, 304, 0.42f, st->status == K_ST_BLOCKED ? RED : ORANGE, 220, st->reason);
        draw_text(8, 224, 0.42f, DIM, "%s", st->status == K_ST_OFF ? BTN_A " 켜기"
                  : st->status == K_ST_BLOCKED && !st->enabled ? BTN_A " 까닭 보기" : BTN_A " 관리(손보기·끄기)");
    } else if (kind == ROW_CIA) {
        const KCiaFeature *a = &g_pkg.cia[index];
        const KCiaState *st = &g_state.cia[index];
        y = draw_wrapped(8, y, 304, 0.52f, INK, 240, a->label) + 2;
        y = draw_wrapped(8, y, 304, 0.43f, INK, 210, a->summary) + 2;
        if (g_pkg.patch_only) {
            for (int i = 0; i < a->item_count && y < 196; i++) {
                const KCiaItem *item = &a->item[i];
                char found[20] = "미설치", expected[24];
                if (st->installed[i])
                    snprintf(found, sizeof(found), "v%u", st->installed_version[i]);
                if (item->alternate_version)
                    snprintf(expected, sizeof(expected), "v%u / v%u", item->version, item->alternate_version);
                else
                    snprintf(expected, sizeof(expected), "v%u", item->version);
                snprintf(text, sizeof(text), "%s  본체 %s  확인 대상 %s", item->label, found, expected);
                y = draw_wrapped(8, y, 304, 0.40f, INK, 220, text) + 2;
            }
            if (st->reason[0])
                draw_wrapped(8, y + 2, 304, 0.42f, ORANGE, 220, st->reason);
            draw_text(8, 224, 0.42f, DIM, BTN_A " 준비 상태 보기");
            return;
        }
        if (a->note[0])
            y = draw_wrapped(8, y, 304, 0.41f, DIM, 210, a->note) + 2;
        for (int i = 0; i < a->item_count && y < 196; i++) {
            const KCiaItem *item = &a->item[i];
            if (item->rollback)
                continue;
            char installed[24] = "없음", file[24] = "SD에 파일 없음";
            if (st->installed[i])
                snprintf(installed, sizeof(installed), "v%u", st->installed_version[i]);
            if (st->found[i])
                snprintf(file, sizeof(file), "SD의 CIA v%u", st->file_version[i]);
            draw_text(8, y, 0.41f, INK, "%s: 설치 %s / %s", item->label, installed, file);
            y += line_height(0.41f);
        }
        if (st->reason[0])
            y = draw_wrapped(8, y + 2, 304, 0.42f, st->status == K_ST_BLOCKED ? RED : ORANGE, 220, st->reason);
        draw_text(8, 224, 0.42f, DIM, "%s", st->held ? (st->can_rollback ? BTN_A " 되돌리기" : BTN_A " 까닭 보기")
                                                     : BTN_A " 설치·되돌리기");
    } else if (kind == ROW_SAVE) {
        const KSaveSet *set = &g_pkg.save[index];
        snprintf(text, sizeof(text), "%s 백업", set->label);
        y = draw_wrapped(8, y, 304, 0.52f, INK, 240, text) + 4;
        snprintf(text, sizeof(text),
                 "본체의 세이브(시스템 세이브 %08lX)와 SD의 확장 데이터(%08lX)를 읽기만 해서 SD의 k3ee/save-backup/%s/<날짜> 새 폴더에 "
                 "복사합니다. 파일마다 크기·SHA-256을 manifest.txt에 적고, 쓴 뒤 다시 읽어 대조합니다. 기존 백업은 지우거나 덮어쓰지 않습니다.",
                 (unsigned long)set->system_save, (unsigned long)set->extdata, set->id);
        y = draw_wrapped(8, y, 304, 0.43f, INK, 220, text) + 2;
        draw_wrapped(8, y, 304, 0.41f, DIM, 220, "복원 기능은 없습니다. 소프트를 닫은 상태에서 하십시오.");
        draw_text(8, 224, 0.42f, DIM, BTN_A " 백업");
    } else if (kind == ROW_TOOL) {
        const KCompanion *app = &g_pkg.companion[index];
        const KCompanionState *cs = &g_comp[index];
        snprintf(text, sizeof(text), "%s (별도 앱)", app->label);
        y = draw_wrapped(8, y, 304, 0.52f, INK, 240, text) + 4;
        y = draw_wrapped(8, y, 304, 0.43f, INK, 220,
                         "HOME 메뉴 배지 장식을 서버 없이 확인하는 시험 배지 앱(｢k3ee 배지 시험｣)입니다. "
                         "이 관리 앱은 배지 파일을 읽거나 바꾸지 않습니다. 배지는 그 앱 안에서 버튼을 두 번 눌러 고를 때만 바뀝니다.") + 4;
        const char *where = cs->path;
        if (!strncmp(where, "sdmc:", 5))
            where += 5;
        if (cs->status == K_COMP_OK)
            snprintf(text, sizeof(text), "SD에 있음: %s", where);
        else if (cs->status == K_COMP_OTHER)
            snprintf(text, sizeof(text), "%s에 다른 파일이 있습니다(%s).", where, cs->reason);
        else
            snprintf(text, sizeof(text), "SD에 없습니다. PC에서 k3ee-badge.3dsx를 SD의 3ds 폴더에 넣으십시오.");
        draw_wrapped(8, y, 304, 0.42f, cs->status == K_COMP_OK ? GREEN : cs->status == K_COMP_OTHER ? ORANGE : DIM, 220, text);
        draw_text(8, 224, 0.42f, DIM, BTN_A " 여는 법");
    } else {
        static const char *help[ACT_COUNT] = {
            "이 본체에서 쓸 수 있는 권장 기능을 한 번에 켭니다. 필요한 순정 타이틀은 닌텐도 업데이트 서버에서 받아 설치합니다(무선 통신 필요).",
            "SD의 패치 파일을 하나하나 다시 확인하고, 켜 둔 기능에 손볼 곳이 있으면 맞춥니다. Nimbus 등을 업데이트·제거한 뒤에 쓰십시오.",
            "이 프로젝트가 SD에 올린 패치를 모두 지우고, 병합했던 다른 프로젝트의 파일은 원래대로 되돌립니다.",
            "기종·지역·펌웨어·Luma3DS 설정과 함께 쓰는 다른 프로젝트의 파일을 보여 줍니다.",
            "SD 카드에 저장된 패치 백업과 세이브 백업을 찾아보고 복제하거나 삭제합니다.",
            "본체에서 덤프한 원본과 차이 패키지로 SD에 설치용 CIA를 만듭니다.",
        };
        y = draw_wrapped(8, y, 304, 0.52f, INK, 240, ACTION_LABEL[index]) + 4;
        draw_wrapped(8, y, 304, 0.43f, INK, 220,
                     g_pkg.patch_only && index == ACT_RECOMMENDED
                     ? "준비된 타이틀에 적용할 수 있는 권장 패치를 한 번에 켭니다." : help[index]);
        draw_text(8, 224, 0.42f, DIM, BTN_A " 실행");
    }
}

// ── 창(아래 화면) ───────────────────────────────────────────────────────
// 고르기 창. options가 없으면 알림(Ⓐ 확인), 있으면 ↑↓로 고르고 Ⓐ. Ⓑ나 종료 요청은 -1.
static int dialog(const char *title, const char *body, const char *const *options, int count, u32 body_color)
{
    int choice = 0;
    while (keep_running()) {
        hidScanInput();
        u32 down = hidKeysDown();
        if (down & KEY_B)
            return -1;
        if (down & KEY_A)
            return choice;
        if (count && (down & KEY_DOWN))
            choice = (choice + 1) % count;
        if (count && (down & KEY_UP))
            choice = (choice + count - 1) % count;
        if (!list_frame_begin())
            continue;
        draw_list();
        scene(g_bottom, PAPER_BOTTOM);
        C2D_DrawRectSolid(0, 0, 0.4f, 320, 24, COLOR(0x2C, 0x4A, 0x78));
        draw_text(8, 4, 0.5f, COLOR(0xFF, 0xFF, 0xFF), "%s", title);
        float limit = 222 - (count ? count * 17.0f + 4 : 0);
        draw_wrapped(8, 30, 304, 0.43f, body_color, limit, body);
        for (int i = 0; i < count; i++) {
            float y = limit + 2 + i * 17.0f;
            if (i == choice)
                C2D_DrawRectSolid(6, y, 0.4f, 308, 17, HILITE);
            draw_text(12, y + 1, 0.45f, INK, "%s %s", i == choice ? "→" : "   ", options[i]);
        }
        draw_text(8, 224, 0.42f, DIM, "%s", count ? BTN_A " 선택   " BTN_B " 취소" : BTN_A " 확인");
        frame_end();
    }
    return -1;
}

static void message(const char *title, const char *body, u32 color)
{
    dialog(title, body, NULL, 0, color);
}

static bool confirm(const char *title, const char *body, const char *yes)
{
    const char *options[2] = {yes, "취소"};
    return dialog(title, body, options, 2, INK) == 0;
}

// ── 작업 실행(진행 화면) ────────────────────────────────────────────────
#define LOG_LINES 40
static char g_log[LOG_LINES][200];
static int g_log_count;
static const char *g_op_title = "";
static u64 g_done, g_total, g_last_draw;
static char g_tick_text[160];
static bool g_cancel;
static bool g_in_op;                 // 진행 화면이 떠 있는 동안만 다시 그린다

static void draw_progress(const char *footer)
{
    if (!frame_begin())
        return;
    scene(g_top, PAPER_TOP);
    draw_text(10, 6, 0.55f, INK, "%s", g_op_title);
    float y = 30;
    int first = g_log_count > 11 ? g_log_count - 11 : 0;
    for (int i = first; i < g_log_count && y < 222; i++)
        y = draw_wrapped(10, y, 380, 0.42f, strncmp(g_log[i % LOG_LINES], "충돌", 6) ? INK : ORANGE, 236, g_log[i % LOG_LINES]);
    scene(g_bottom, PAPER_BOTTOM);
    if (g_total) {
        float ratio = (float)((double)g_done / (double)g_total);
        if (ratio > 1)
            ratio = 1;
        char done[24], total[24];
        format_size(g_done, done, sizeof(done));
        format_size(g_total, total, sizeof(total));
        C2D_DrawRectSolid(20, 96, 0.4f, 280, 18, COLOR(0xE0, 0xE0, 0xE0));
        C2D_DrawRectSolid(20, 96, 0.5f, 280 * ratio, 18, GREEN);
        draw_text(20, 120, 0.45f, INK, "%s / %s", done, total);
    }
    if (g_tick_text[0])
        draw_wrapped(20, 60, 280, 0.45f, INK, 96, g_tick_text);
    draw_wrapped(8, 190, 304, 0.42f, DIM, 240, footer);
    frame_end();
}

static void redraw_if_due(void)
{
    u64 now = osGetTime();
    if (now - g_last_draw < 120)
        return;
    g_last_draw = now;
    keep_running();                 // 슬립·HOME 요청을 받아 준다
    draw_progress("전원을 끄거나 SD 카드를 빼지 마십시오.  " BTN_B " 멈추기");
}

static void log_line(const char *line)
{
    snprintf(g_log[g_log_count % LOG_LINES], sizeof(g_log[0]), "%s", line);
    g_log_count++;
    if (!g_in_op)
        return;
    g_last_draw = 0;
    redraw_if_due();
}

static void tick_line(const char *what, int done, int total)
{
    if (!g_in_op)
        return;
    snprintf(g_tick_text, sizeof(g_tick_text), "%s: %d / %d", what, done + 1, total);
    redraw_if_due();
}

static void watch_progress(void *ctx, u64 done, u64 total)
{
    (void)ctx;
    g_done = done;
    g_total = total;
    g_tick_text[0] = 0;
    redraw_if_due();
}

static bool watch_cancelled(void *ctx)
{
    (void)ctx;
    hidScanInput();
    if (hidKeysHeld() & KEY_B)
        g_cancel = true;
    return g_cancel || g_quit;
}

static const KWatch WATCH = {watch_progress, watch_cancelled, NULL};

typedef int (*OpFn)(void *arg, int *conflicts);

// 작업을 돌리고 결과를 보여 준다. 충돌 수를 돌려준다(실패·취소는 -1).
static int run_op(const char *title, OpFn fn, void *arg)
{
    g_op_title = title;
    g_log_count = 0;
    g_done = g_total = 0;
    g_tick_text[0] = 0;
    g_cancel = false;
    g_last_draw = 0;
    aptSetSleepAllowed(false);
    aptSetHomeAllowed(false);
    draw_progress("준비하는 중…");
    int conflicts = 0;
    g_in_op = true;
    int result = fn(arg, &conflicts);
    g_in_op = false;
    aptSetSleepAllowed(true);
    aptSetHomeAllowed(true);
    g_dirty = true;
    plat_refresh_space(&g_info);
    g_total = 0;
    g_tick_text[0] = 0;

    char footer[400];
    if (result == K_OK && conflicts == 0)
        snprintf(footer, sizeof(footer), "끝났습니다.  " BTN_A " 확인");
    else if (result == K_OK)
        snprintf(footer, sizeof(footer), "끝났지만 겹치는 파일 %d개는 바꾸지 않았습니다(위 화면).  " BTN_A " 확인", conflicts);
    else if (result == K_CANCELLED)
        snprintf(footer, sizeof(footer), "멈췄습니다. 하던 작업(설치하던 타이틀·만들던 백업)은 남기지 않았습니다.  " BTN_A " 확인");
    else
        snprintf(footer, sizeof(footer), "실패: %s  " BTN_A " 확인", k_error());
    if (result != K_OK && result != K_CANCELLED)
        log_line(k_error());
    while (keep_running()) {
        hidScanInput();
        if (hidKeysDown() & KEY_A)
            break;
        draw_progress(footer);
    }
    return result == K_OK ? conflicts : -1;
}

// ── 기능 다루기 ─────────────────────────────────────────────────────────
// 안내문 이어 붙이기. snprintf는 잘린 경우에도 '썼어야 할 길이'를 돌려주므로 그대로 더하면 다음 쓰기가 버퍼를 벗어난다.
static int text_add(char *out, size_t size, int used, const char *fmt, ...)
{
    if (used < 0 || (size_t)used + 1 >= size)
        return (int)size - 1;
    va_list args;
    va_start(args, fmt);
    int n = vsnprintf(out + used, size - (size_t)used, fmt, args);
    va_end(args);
    if (n < 0)
        return used;
    return (size_t)used + (size_t)n >= size ? (int)size - 1 : used + n;
}

static void list_features(KSet set, int except, char *out, size_t size)
{
    out[0] = 0;
    for (int i = 0; i < g_pkg.feature_count; i++) {
        if (!(set >> i & 1) || i == except)
            continue;
        size_t used = strlen(out);
        snprintf(out + used, size - used, "%s｢%s｣", used ? ", " : "", g_pkg.feature[i].label);
    }
}

static int op_enable(void *arg, int *conflicts)
{
    return k_feature_enable(&g_state, *(int *)arg, &WATCH, conflicts);
}

static int op_disable(void *arg, int *conflicts)
{
    return k_feature_disable(&g_state, *(int *)arg, false, conflicts);
}

static int op_disable_titles(void *arg, int *conflicts)
{
    return k_feature_disable(&g_state, *(int *)arg, true, conflicts);
}

static int op_clear_hazards(void *arg, int *conflicts)
{
    (void)conflicts;
    const KFeature *f = &g_pkg.feature[*(int *)arg];
    for (int p = 0; p < f->part_count; p++)
        if (g_state.mod[f->part[p].module].hazards && k_module_clear_hazards(&g_state, f->part[p].module) != K_OK)
            return K_ERR;
    return K_OK;
}

// 충돌이 있었으면 덮어쓸지 묻고 다시 한다
static void offer_force(const char *title, OpFn fn, void *arg, int conflicts)
{
    if (conflicts <= 0)
        return;
    const char *options[2] = {"그대로 둔다", "백업하고 덮어쓴다"};
    char body[400];
    snprintf(body, sizeof(body),
             "이 프로젝트가 올리지 않은 파일 %d개가 같은 자리에 있어 바꾸지 않았습니다. 그 파일이 남아 있으면 이 기능이 온전히 동작하지 않을 수 있습니다.\n"
             "덮어쓰면 원래 파일은 SD의 k3ee/backup 폴더에 보관합니다. 같은 자리를 다르게 고치는 code.ips 충돌은 덮어쓰지 않습니다.", conflicts);
    if (dialog("겹치는 파일", body, options, 2, INK) != 1)
        return;
    g_state.env.force = true;
    run_op(title, fn, arg);
    g_state.env.force = false;
}

static void enable_feature(int index)
{
    const KFeature *f = &g_pkg.feature[index];
    const KFeatState *st = &g_state.feat[index];
    KSet closure = k_feature_closure(&g_state, index);
    char body[900], others[300], size[24];
    for (int i = 0; i < g_pkg.feature_count; i++) {
        if (!(closure >> i & 1) || g_state.feat[i].status != K_ST_BLOCKED)
            continue;
        snprintf(body, sizeof(body), "｢%s｣ - %s", g_pkg.feature[i].label, g_state.feat[i].reason);
        message("켤 수 없습니다", body, RED);
        return;
    }
    if (st->hazards) {
        snprintf(body, sizeof(body), "%s\n그 파일을 SD의 k3ee/backup 폴더로 옮긴 뒤 켭니다. 다른 프로젝트가 둔 파일일 수 있으니 확인하고 진행하십시오.", st->reason);
        if (!confirm("먼저 치울 파일이 있습니다", body, "옮기고 계속"))
            return;
        if (run_op("위험 파일 치우기", op_clear_hazards, &index) < 0)
            return;
    }
    list_features(closure, index, others, sizeof(others));
    u64 need = k_feature_download_size(&g_state, closure);
    format_size(need, size, sizeof(size));
    int used = text_add(body, sizeof(body), 0, "｢%s｣ 기능을 켭니다.", f->label);
    if (others[0])
        used = text_add(body, sizeof(body), used, "\n함께 켜는 기능: %s", others);
    if (need)
        used = text_add(body, sizeof(body), used,
                         "\n순정 타이틀 %s를 닌텐도 업데이트 서버에서 받아 본체 저장 메모리에 설치합니다(무선 통신 필요). NAND 백업이 있는지 확인하십시오.", size);
    text_add(body, sizeof(body), used, "\n패치는 본체를 다시 켠 뒤 적용됩니다.");
    if (!confirm("기능 켜기", body, "켜기"))
        return;
    int conflicts = run_op(f->label, op_enable, &index);
    offer_force(f->label, op_enable, &index, conflicts);
}

static void manage_feature(int index)
{
    const KFeature *f = &g_pkg.feature[index];
    const KFeatState *st = &g_state.feat[index];
    if (st->status == K_ST_OFF) {
        enable_feature(index);
        return;
    }
    if (st->status == K_ST_BLOCKED && !st->enabled) {
        message(f->label, st->reason, RED);
        return;
    }
    char body[900], others[300];
    KSet dependents = k_feature_dependents(&g_state, index);
    for (int i = 0; i < g_pkg.feature_count; i++)
        if (!g_state.feat[i].enabled)
            dependents &= ~K_BIT(i);            // 켜져 있는 것만 알린다
    list_features(dependents, index, others, sizeof(others));
    int used = text_add(body, sizeof(body), 0, "%s", st->reason[0] ? st->reason : "이 기능은 켜져 있습니다.");
    if (st->status == K_ST_BLOCKED)
        used = text_add(body, sizeof(body), used, "\n이 본체와 맞지 않는 패치가 올라가 있습니다. 끄는 것을 권합니다.");
    if (others[0])
        text_add(body, sizeof(body), used, "\n끄면 이 기능에 기대는 %s도 함께 꺼집니다.", others);
    const char *options[4];
    int count = 0, repair = -1, off = -1, off_titles = -1;
    if (st->status == K_ST_PARTIAL)
        options[repair = count++] = "손보기(다시 맞추기)";
    options[off = count++] = "끄기";
    if (!g_pkg.patch_only && st->titles_total && g_info.region_ok)
        options[off_titles = count++] = "끄고, 설치한 타이틀도 삭제";
    options[count++] = "취소";
    int choice = dialog(f->label, body, options, count, st->status == K_ST_ON ? INK : ORANGE);
    if (choice < 0 || choice == count - 1)
        return;
    if (choice == repair) {
        enable_feature(index);
    } else if (choice == off) {
        run_op(f->label, op_disable, &index);
    } else if (choice == off_titles) {
        if (confirm("타이틀 삭제", "이 기능만 쓰던 순정 타이틀을 본체 저장 메모리에서 지웁니다. 다른 켠 기능이 쓰는 타이틀과 본체에 원래 있던 타이틀은 지우지 않습니다. 다시 켜면 다시 받아 설치합니다.", "삭제"))
            run_op(f->label, op_disable_titles, &index);
    }
}

// ── CIA 기능 ────────────────────────────────────────────────────────────
static int op_cia_install(void *arg, int *conflicts)
{
    (void)conflicts;
    int index = *(int *)arg;
    for (int i = 0; i < g_pkg.cia[index].stale_count; i++)
        if (g_state.cia[index].stale[i]) {
            if (k_stale_set_aside(&g_state, index) != K_OK)
                return K_ERR;
            break;
        }
    return k_cia_install(&g_state, index, false, &WATCH);
}

static int op_cia_rollback(void *arg, int *conflicts)
{
    (void)conflicts;
    return k_cia_install(&g_state, *(int *)arg, true, &WATCH);
}

static int op_cia_aside(void *arg, int *conflicts)
{
    (void)conflicts;
    return k_stale_set_aside(&g_state, *(int *)arg);
}

static void manage_cia(int index)
{
    if (g_pkg.patch_only) {
        const KCiaFeature *a = &g_pkg.cia[index];
        const KCiaState *st = &g_state.cia[index];
        message(a->label, st->reason[0] ? st->reason : a->summary, a->required ? ORANGE : INK);
        return;
    }
    const KCiaFeature *a = &g_pkg.cia[index];
    const KCiaState *st = &g_state.cia[index];
    bool stale = false;
    for (int i = 0; i < a->stale_count; i++)
        stale = stale || st->stale[i];
    if (st->status == K_ST_BLOCKED || (!st->can_install && !st->can_rollback && !stale)) {
        message(a->label, st->reason[0] ? st->reason : "설치할 CIA 파일이 SD에 없습니다.", st->held ? ORANGE : RED);
        return;
    }
    const char *options[4];
    int count = 0, install = -1, rollback = -1, aside = -1;
    if (st->can_install)
        options[install = count++] = st->status == K_ST_ON ? "다시 설치" : "설치";
    if (st->can_rollback)
        options[rollback = count++] = "정발 버전으로 되돌리기";
    if (stale)
        options[aside = count++] = "남은 Luma 패치 폴더 치우기";
    options[count++] = "취소";
    char body[900];
    snprintf(body, sizeof(body), "%s%s%s%s%s", a->summary, a->note[0] ? "\n" : "", a->note, st->held ? "\n" : "",
             st->held ? st->reason : "");
    int choice = dialog(a->label, body, options, count, INK);
    if (choice < 0 || choice == count - 1)
        return;
    if (choice == install) {
        bool nand_test = false;
        for (int i = 0; i < a->item_count; i++)
            nand_test = nand_test || (a->pinned && !a->item[i].rollback && a->item[i].media == 'N');
        const char *method = nand_test
            ? "검증된 설치·원복 CIA를 확인한 뒤 현재 NAND에 교체 설치를 요청합니다."
            : "SD의 CIA를 검사한 뒤 설치합니다. 있던 버전은 지우고 설치하므로, 중간에 전원이 꺼지면 다시 설치해야 합니다.";
        snprintf(body, sizeof(body),
                 "%s%s\n%s%sNAND 백업이 있는지 확인하십시오.", method,
                 stale ? "\nSD의 luma/titles에 남은 예전 패치 폴더는 k3ee/backup으로 옮깁니다." : "", a->note, a->note[0] ? "\n" : "");
        if (confirm(a->label, body, "설치"))
            run_op(a->label, op_cia_install, &index);
    } else if (choice == rollback) {
        if (confirm(a->label, a->rollback_note[0] ? a->rollback_note
                    : "정발 버전의 CIA로 되돌립니다. 세이브가 새 형식으로 바뀐 뒤라면 정발 버전이 읽지 못할 수 있습니다. 설치 전에 백업해 둔 세이브를 되돌릴 준비가 됐는지 확인하십시오.", "되돌리기"))
            run_op(a->label, op_cia_rollback, &index);
    } else if (choice == aside) {
        run_op(a->label, op_cia_aside, &index);
    }
}

// ── 묶음 작업 ───────────────────────────────────────────────────────────
static int op_recommended(void *arg, int *conflicts)
{
    (void)arg;
    return k_install_recommended(&g_state, &WATCH, conflicts);
}

static int op_repair(void *arg, int *conflicts)
{
    (void)arg;
    if (k_scan(&g_state, true) != K_OK)
        return K_ERR;
    int result = k_repair(&g_state, &WATCH, conflicts);
    if (result == K_OK)
        k_log("확인을 마쳤습니다.");
    return result;
}

static int op_remove_all(void *arg, int *conflicts)
{
    return k_remove_all(&g_state, *(bool *)arg, conflicts);
}

typedef struct {
    int count;
    char paths[2][K_PATH_MAX];
} PrepareJob;

static int op_prepare_cia(void *arg, int *conflicts)
{
    (void)conflicts;
    PrepareJob *job = arg;
    for (int i = 0; i < job->count; i++) {
        char recipe[K_PATH_MAX];
        k_join(recipe, job->paths[i], "recipe.k3p");
        if (!k_exists(recipe)) {
            k_set_error("준비 폴더에 차이 패키지가 없습니다: %s", job->paths[i]);
            return K_ERR;
        }
    }
    for (int i = 0; i < job->count; i++) {
        plat_refresh_space(&g_info);
        int result = k_prepare_cia(job->paths[i], g_info.sd_free, &WATCH);
        if (result != K_OK)
            return result;
    }
    return K_OK;
}

static void prepare_cia(void)
{
    static const char *const names[] = {
        "엇갈림 Mii 광장 후기 묶음", "엇갈림 Mii 광장 업데이트", "엇갈림 Mii 광장 추가 콘텐츠",
        "일러스트 교환 일기 추가 콘텐츠 (일본판)", "취소",
    };
    static const char *const folders[] = {"plaza-update", "plaza-dlc", "swapdoodle-jpn-dlc"};
    int choice = dialog(ACTION_LABEL[ACT_PREPARE], "만들 설치 파일을 고르십시오.", names, 5, INK);
    if (choice < 0 || choice == 4)
        return;
    PrepareJob job = {.count = choice == 0 ? 2 : 1};
    int first = choice == 0 ? 0 : choice - 1;
    char relative[64], body[600];
    for (int i = 0; i < job.count; i++) {
        snprintf(relative, sizeof(relative), "k3ee/prepare/%s", folders[first + i]);
        k_join(job.paths[i], g_state.env.sd_root, relative);
        if (k_mkdirs(job.paths[i]) != K_OK) {
            message(names[choice], "SD에 준비 폴더를 만들 수 없습니다.", RED);
            return;
        }
    }
    if (choice == 0)
        snprintf(body, sizeof(body),
                 "SD의 k3ee/prepare/plaza-update와 plaza-dlc에 recipe.k3p와 정발 원본(input1.cia)을 각각 넣으십시오.\n\n"
                 "정발 업데이트 v9216과 DLC v0을 사용합니다. 이미 만든 파일은 검사 뒤 이어서 진행합니다.");
    else
        snprintf(body, sizeof(body),
                 "SD의 %s 폴더에 recipe.k3p와 복호화 원본(input1.cia)을 넣으십시오.\n\n"
                 "검증한 CIA가 같은 폴더에 생성됩니다. 설치는 별도 작업입니다.", relative);
    if (!confirm(names[choice], body, "만들기"))
        return;
    bool dirty = g_dirty;
    run_op(names[choice], op_prepare_cia, &job);
    g_dirty = dirty;
}

static void do_recommended(void)
{
    char names[500] = "", body[900], size[24];
    KSet set = 0;
    for (int i = 0; i < g_pkg.feature_count; i++) {
        if (k_feature_can_recommend(&g_state, i))
            set |= k_feature_closure(&g_state, i);
    }
    if (!set) {
        message("권장 기능", "이 본체에서 쓸 수 있는 권장 기능이 이미 모두 켜져 있습니다.", INK);
        return;
    }
    for (int i = 0; i < g_pkg.feature_count; i++)
        if ((set >> i & 1) && g_state.feat[i].hazards) {
            snprintf(body, sizeof(body), "｢%s｣ - %s\n이 기능을 따로 골라 켜면 그 파일을 치울 수 있습니다.", g_pkg.feature[i].label, g_state.feat[i].reason);
            message("먼저 치울 파일이 있습니다", body, ORANGE);
            return;
        }
    list_features(set, -1, names, sizeof(names));
    u64 need = k_feature_download_size(&g_state, set);
    format_size(need, size, sizeof(size));
    int used = text_add(body, sizeof(body), 0, "켤 기능: %s", names);
    if (need)
        used = text_add(body, sizeof(body), used,
                         "\n순정 타이틀 %s를 닌텐도 업데이트 서버에서 받아 본체 저장 메모리에 설치합니다(무선 통신 필요). NAND 백업이 있는지 확인하십시오.", size);
    text_add(body, sizeof(body), used, "\n패치는 본체를 다시 켠 뒤 적용됩니다.");
    if (!confirm("권장 기능 모두 켜기", body, "켜기"))
        return;
    int conflicts = run_op("권장 기능 모두 켜기", op_recommended, NULL);
    offer_force("권장 기능 모두 켜기", op_recommended, NULL, conflicts);
}

static void do_remove_all(void)
{
    if (g_pkg.patch_only) {
        bool titles = false;
        if (confirm("패치 모두 해제", "이 도구가 적용한 패치를 해제하고, 병합했던 다른 프로젝트의 파일을 되돌립니다.", "모두 해제"))
            run_op("패치 모두 해제", op_remove_all, &titles);
        return;
    }
    const char *options[3] = {"패치만 끄기", "패치를 끄고, 설치한 타이틀도 삭제", "취소"};
    int choice = dialog("모두 끄기", "이 프로젝트가 SD에 올린 패치를 모두 지웁니다. 병합했던 다른 프로젝트의 code.ips는 원래 파일로 되돌립니다.\n"
                        "엇갈림 Mii 광장 같은 CIA 기능은 여기서 건드리지 않습니다(각 항목의 ｢되돌리기｣를 쓰십시오).", options, 3, INK);
    if (choice != 0 && choice != 1)
        return;
    bool titles = choice == 1 && g_info.region_ok;
    if (titles && !confirm("타이틀 삭제", "이 프로젝트가 설치한 순정 타이틀(닌텐도 네트워크 ID 설정, 미버스 등)을 본체 저장 메모리에서 지웁니다. 본체에 원래 있던 타이틀은 지우지 않습니다.", "삭제"))
        return;
    run_op("모두 끄기", op_remove_all, &titles);
}

// ── 별도 앱(core/companion.h): 찾기·안내만. libctru 2.7.0에는 홈브류에서 다른 3dsx를 바로 여는 API가 없다 ──
static void open_companion(int index)
{
    check_companions();                  // 고르기 직전에 SD를 다시 본다(읽기만)
    const KCompanion *app = &g_pkg.companion[index];
    const KCompanionState *cs = &g_comp[index];
    char body[700];
    if (cs->status != K_COMP_OK) {
        snprintf(body, sizeof(body),
                 "%s\n\nPC에서 이 관리 앱과 함께 빌드된 k3ee-badge.3dsx를 SD의 3ds 폴더(%s)에 넣은 뒤 " BTN_Y "로 다시 읽으십시오.\n"
                 "관리 앱은 이 파일을 만들거나 받지 않습니다.",
                 cs->status == K_COMP_OTHER ? "같은 자리에 다른 파일이 있습니다." : "SD에 배지 시험 앱이 없습니다.", app->path[0]);
        message(app->label, body, cs->status == K_COMP_OTHER ? ORANGE : INK);
        return;
    }
    const char *where = cs->path;
    if (!strncmp(where, "sdmc:", 5))
        where += 5;
    snprintf(body, sizeof(body),
             "%s에 있습니다.\n"
             "%s ｢%s｣을 고르면 열립니다(이 관리 앱이 직접 열지는 않습니다).\n"
             "%s",
             where,
             g_info.installed ? "관리 앱을 끝내면 HOME 메뉴로 돌아갑니다. Homebrew Launcher를 연 뒤 목록에서"
                              : "관리 앱을 끝내고 Homebrew Launcher 목록에서",
             app->title,
             g_dirty ? "이번에 바꾼 패치·타이틀은 본체를 다시 켜야 적용됩니다. 배지 시험 앱을 쓴 뒤 다시 켜십시오."
                     : "배지 시험 앱에서 START를 누르면 Homebrew Launcher로 돌아옵니다.");
    const char *options[2] = {"관리 앱 끝내기", "취소"};
    if (dialog(app->label, body, options, 2, INK) == 0)
        g_to_launcher = true;
}

// ── 세이브 백업(core/savebak.h): 읽기만 하고 SD의 새 폴더에 복사한다. 복원은 없다 ──
static KSaveReport g_save_report;

static int op_save_backup(void *arg, int *conflicts)
{
    (void)conflicts;
    const KSaveSet *set = &g_pkg.save[*(int *)arg];
    if (k_save_check(&g_state, set) != K_OK)
        return K_ERR;
    char stamp[32];
    plat_backup_stamp(stamp, sizeof(stamp));
    return k_save_backup(g_state.env.sd_root, set, stamp, &WATCH, &g_save_report);
}

static void backup_save(int index)
{
    if (k_installed_refuse(K_LIMIT_SAVE) != K_OK) {     // 설치형은 다른 소프트의 세이브 권한을 선언하지 않았다
        message("세이브 백업", k_error(), ORANGE);
        return;
    }
    const KSaveSet *set = &g_pkg.save[index];
    char body[600];
    snprintf(body, sizeof(body),
             "대상: ｢%s｣\nSD 카드의 k3ee/save-backup/%s 아래 새 폴더로 복사합니다.\n"
             "본체의 세이브는 읽기만 하고 바꾸지 않습니다. 이전 백업은 그대로 둡니다.\n"
             "소프트를 HOME 메뉴에서 닫은 상태인지 확인하십시오.",
             set->label, set->id);
    if (!confirm("세이브 백업", body, "백업"))
        return;
    bool dirty = g_dirty;               // 패치·타이틀은 바뀌지 않으므로 끝낼 때 다시 시작을 권하지 않는다
    memset(&g_save_report, 0, sizeof(g_save_report));
    int result = run_op("세이브 백업", op_save_backup, &index);
    g_dirty = dirty;
    if (result < 0)
        return;
    char size[24];
    format_size(g_save_report.bytes, size, sizeof(size));
    const char *folder = g_save_report.folder;
    if (!strncmp(folder, "sdmc:", 5))
        folder += 5;
    snprintf(body, sizeof(body), "SD 카드 %s\n파일 %d개, %s. 파일마다 다시 읽어 크기·SHA-256이 원본과 같은지 확인했고, 목록은 그 폴더의 manifest.txt에 있습니다.",
             folder, g_save_report.count, size);
    message("세이브 백업 끝", body, INK);
}

static int op_backup_copy(void *arg, int *conflicts)
{
    (void)conflicts;
    char stamp[K_BACKUP_NAME];
    KBackup copy;
    plat_backup_stamp(stamp, sizeof(stamp));
    int result = k_backup_copy(g_state.env.sd_root, arg, stamp, &WATCH, &copy);
    if (result == K_OK) {
        char path[K_PATH_MAX];
        if (k_backup_path(g_state.env.sd_root, &copy, path) == K_OK)
            log_line(path);
    }
    return result;
}

static const char *backup_label(const KBackup *item)
{
    for (int i = 0; i < g_pkg.save_count; i++)
        if (!strcmp(item->set, g_pkg.save[i].id))
            return g_pkg.save[i].label;
    return "패치 백업";
}

static void manage_backups(void)
{
    enum { VISIBLE = 8 };
    KBackup *items = NULL;
    size_t count = 0, selected = 0;
    bool reload = true;
    while (keep_running()) {
        if (reload) {
            if (frame_begin()) {
                scene(g_top, PAPER_TOP);
                draw_text(10, 7, 0.55f, INK, "백업 관리");
                draw_text(12, 42, 0.46f, DIM, "SD 카드에서 백업 목록을 읽는 중…");
                scene(g_bottom, PAPER_BOTTOM);
                frame_end();
            }
            free(items);
            if (k_backup_list(g_state.env.sd_root, &g_pkg, &items, &count) != K_OK) {
                message("백업 관리", k_error(), ORANGE);
                break;
            }
            if (selected >= count)
                selected = count ? count - 1 : 0;
            reload = false;
        }
        hidScanInput();
        u32 down = hidKeysDown();
        if (down & (KEY_B | KEY_START))
            break;
        if (down & KEY_Y)
            reload = true;
        if (count && (down & KEY_UP) && selected > 0)
            selected--;
        if (count && (down & KEY_DOWN) && selected + 1 < count)
            selected++;
        if (count && (down & KEY_LEFT))
            selected = selected >= VISIBLE ? selected - VISIBLE : 0;
        if (count && (down & KEY_RIGHT))
            selected = selected + VISIBLE >= count ? count - 1 : selected + VISIBLE;
        const KBackup *item = count ? &items[selected] : NULL;
        if (item && (down & KEY_A)) {
            char path[K_PATH_MAX], body[420];
            if (k_backup_path(g_state.env.sd_root, item, path) != K_OK) {
                message("백업 관리", k_error(), ORANGE);
                continue;
            }
            snprintf(body, sizeof(body), "%s\n%s", backup_label(item), path);
            const char *const options[] = {"복제", "삭제"};
            int choice = dialog("백업 관리", body, item->deleting ? options + 1 : options, item->deleting ? 1 : 2, INK);
            if (choice == 0 && !item->deleting) {
                KBackup chosen = *item;
                run_op("백업 복제", op_backup_copy, &chosen);
                reload = true;
            } else if (choice >= 0) {
                snprintf(body, sizeof(body), "%s\n%s\n\n이 백업을 SD 카드에서 삭제합니다. 삭제한 백업은 되돌릴 수 없습니다.",
                         backup_label(item), path);
                const char *const deletion[] = {"취소", "삭제"};
                if (dialog("백업 삭제", body, deletion, 2, ORANGE) == 1) {
                    if (k_backup_delete(g_state.env.sd_root, item) == K_OK)
                        message("백업 삭제", "선택한 백업을 삭제했습니다.", INK);
                    else
                        message("백업 삭제", k_error(), ORANGE);
                    reload = true;
                }
            }
            continue;
        }
        if (!frame_begin())
            continue;
        scene(g_top, PAPER_TOP);
        draw_text(10, 7, 0.55f, INK, "백업 관리");
        draw_text(306, 9, 0.42f, DIM, "%u개", (unsigned)count);
        if (!count)
            draw_text(12, 43, 0.47f, DIM, "저장된 백업이 없습니다.");
        size_t first = (selected / VISIBLE) * VISIBLE;
        for (size_t i = first; i < count && i < first + VISIBLE; i++) {
            float y = 35 + (i - first) * 22.0f;
            if (i == selected)
                C2D_DrawRectSolid(7, y - 1, 0.3f, 386, 21, HILITE);
            draw_text(13, y, 0.45f, INK, "%s", items[i].name);
            draw_text(151, y, 0.43f, items[i].deleting ? ORANGE : DIM, "%s",
                      items[i].deleting ? "삭제 재시도" : backup_label(&items[i]));
        }
        scene(g_bottom, PAPER_BOTTOM);
        if (item) {
            char path[K_PATH_MAX];
            draw_text(8, 8, 0.52f, INK, "%s", backup_label(item));
            if (k_backup_path(g_state.env.sd_root, item, path) == K_OK)
                draw_wrapped(8, 39, 304, 0.43f, DIM, 145, path);
            draw_wrapped(8, 151, 304, 0.43f, DIM, 207, item->deleting
                         ? "삭제가 끝나지 않은 백업입니다. 이 백업의 삭제를 다시 시도할 수 있습니다."
                         : "복제하면 새 폴더에 백업이 더 생깁니다. 삭제는 고른 백업 하나에 적용됩니다.");
        }
        draw_text(8, 221, 0.44f, DIM, item ? BTN_A " 선택  " BTN_Y " 새로 읽기  " BTN_B " 돌아가기"
                                            : BTN_Y " 새로 읽기  " BTN_B " 돌아가기");
        frame_end();
    }
    free(items);
}

static void show_info(void)
{
    while (keep_running()) {
        hidScanInput();
        if (hidKeysDown() & (KEY_A | KEY_B))
            return;
        if (!frame_begin())
            continue;
        scene(g_top, PAPER_TOP);
        draw_text(10, 6, 0.55f, INK, "본체·환경 정보");
        float y = 32;
        char sd[24], nand[24];
        format_size(g_info.sd_free, sd, sizeof(sd));
        format_size(g_info.nand_free, nand, sizeof(nand));
        draw_text(12, y, 0.45f, INK, "기종: %s%s", g_info.model_name, g_info.is_new3ds ? " (New 계열)" : " (구형 계열)");
        y += 16;
        draw_text(12, y, 0.45f, g_info.region_ok ? INK : RED, "지역: %s", g_info.region_ok ? "한국(KOR)" : "한국판이 아님");
        y += 16;
        draw_text(12, y, 0.45f, INK, "시스템 버전: %s", g_info.firmware);
        y += 16;
        if (g_info.luma)
            draw_text(12, y, 0.45f, luma_tested() ? INK : ORANGE, "Luma3DS: v%u.%u.%u%s", g_info.luma_major, g_info.luma_minor,
                      g_info.luma_build, luma_tested() ? " (실기 확인된 버전)" : " (실기에서 확인하지 않은 버전)");
        else
            draw_text(12, y, 0.45f, RED, "Luma3DS: 확인되지 않음");
        y += 16;
        if (g_state.ips.checked == 0)
            draw_text(12, y, 0.45f, INK, "IPS 점검: SD에 IPS 패치 없음");
        else if (g_state.ips.count == 0)
            draw_text(12, y, 0.45f, INK, "IPS 점검: SD의 %d개 모두 지금 Luma 규칙에 맞음", g_state.ips.checked);
        else
            draw_text(12, y, 0.45f, RED, "IPS 점검: %d개 중 %d개 문제 - %s", g_state.ips.checked, g_state.ips.count,
                      short_luma_path(g_state.ips.issue[0].path));
        y += 16;
        draw_text(12, y, 0.45f, g_info.game_patching == 0 ? RED : INK, "Enable game patching: %s",
                  g_info.game_patching == 1 ? "켜짐" : g_info.game_patching == 0 ? "꺼짐" : "알 수 없음(luma/config.ini 없음)");
        y += 16;
        draw_text(12, y, 0.45f, INK, "빈 공간: SD %s / 본체 저장 메모리 %s", g_info.sd_free ? sd : "?", g_info.nand_free ? nand : "?");
        y += 16;
        draw_text(12, y, 0.45f, INK, "패키지: %s   백업 폴더: SD의 k3ee/backup", g_pkg.build);
        y += 16;
        if (g_info.installed) {
            draw_text(12, y, 0.45f, g_info.am_read ? INK : ORANGE, "실행 방식: 설치형(CIA), 타이틀 읽기 %s", g_info.am_read ? "됨" : "안 됨");
            y += 16;
            draw_text(12, y, 0.45f, INK, "설치형은 설치·삭제, 인터넷 받기, 세이브 백업을 하지 않습니다");
        } else
            draw_text(12, y, 0.45f, INK, "실행 방식: Homebrew Launcher(3dsx)");
        y += 20;
        if (g_info.luma && (g_info.luma_major < 13 || (g_info.luma_major == 13 && g_info.luma_minor < 4)))
            y = draw_wrapped(12, y, 376, 0.42f, ORANGE, 222, "Luma3DS 13.4 이상을 권합니다(HOME 메뉴에서 교체 파일을 쓸 때의 오류가 고쳐진 버전).");
        draw_wrapped(12, y, 376, 0.42f, DIM, 222,
                     "타이틀 설치·삭제는 지금 켜져 있는 NAND(sysNAND 또는 EmuNAND)에 합니다. 패치 파일은 SD의 luma/titles에 있어 두 NAND에 함께 적용됩니다. "
                     "문제가 생기면 SELECT를 누른 채 켜서 ｢Enable game patching｣을 끄면 모든 패치가 꺼집니다.");
        draw_text(10, 225, 0.4f, DIM, BTN_A " 돌아가기");
        scene(g_bottom, PAPER_BOTTOM);
        draw_text(8, 6, 0.5f, INK, "함께 쓰는 다른 프로젝트의 파일");
        y = 30;
        for (int i = 0; i < g_pkg.other_count; i++, y += 15)
            draw_text(10, y, 0.42f, g_state.other_present[i] ? INK : DIM, "%s %s", g_state.other_present[i] ? "●" : "○", g_pkg.other[i].label);
        y += 4;
        for (int i = 0; i < g_pkg.module_count && y < 212; i++) {
            const KModState *ms = &g_state.mod[i];
            if (!ms->foreign_bytes && !ms->files_foreign)
                continue;
            char line[200];
            snprintf(line, sizeof(line), "%s: %s%s", g_pkg.module[i].label, ms->foreign_bytes ? "다른 프로젝트의 code.ips와 병합됨 " : "",
                     ms->files_foreign ? "(겹치는 RomFS 파일 있음)" : "");
            y = draw_wrapped(10, y, 300, 0.42f, INK, 222, line);
        }
        draw_wrapped(8, 196, 304, 0.4f, DIM, 240, "이 앱은 다른 프로젝트의 파일을 지우지 않습니다. code.ips는 병합하고, 원래 파일은 code.ips.before-k3ee로 보관합니다.");
        frame_end();
    }
}

static void draw_scanning(void)
{
    if (!frame_begin())
        return;
    scene(g_top, PAPER_TOP);
    draw_text(10, 6, 0.55f, INK, "3DS 한국판 기능 복원 - 관리");
    draw_text(12, 100, 0.5f, DIM, "SD 카드와 설치된 타이틀을 읽는 중…");
    scene(g_bottom, PAPER_BOTTOM);
    frame_end();
}

static void rescan(bool deep)
{
    g_icon_first = -1;
    draw_scanning();
    if (k_scan(&g_state, deep) != K_OK)
        message("읽기 실패", k_error(), RED);
    check_companions();
}

static void move_selection(u32 down)
{
    int rows = row_count();
    if (g_view == VIEW_LIST) {
        if (down & KEY_DOWN)
            g_selected = (g_selected + 1) % rows;
        else if (down & KEY_UP)
            g_selected = (g_selected + rows - 1) % rows;
        return;
    }
    int cols = g_view == VIEW_ICONS ? ICON_COLS : TILE_COLS;
    if (down & KEY_RIGHT)
        g_selected = (g_selected + 1) % rows;
    else if (down & KEY_LEFT)
        g_selected = (g_selected + rows - 1) % rows;
    else if (down & KEY_DOWN) {
        g_selected += cols;
        if (g_selected >= rows)
            g_selected %= cols;
    } else if (down & KEY_UP) {
        g_selected -= cols;
        if (g_selected < 0)
            g_selected += ((rows + cols - 1) / cols) * cols;
        if (g_selected >= rows)
            g_selected = rows - 1;
    }
}

static void fatal_screen(void)
{
    while (keep_running()) {
        hidScanInput();
        if (hidKeysDown() & (KEY_START | KEY_A | KEY_B))
            break;
        if (!frame_begin())
            continue;
        scene(g_top, PAPER_TOP);
        draw_text(10, 6, 0.55f, INK, "3DS 한국판 기능 복원 - 관리");
        draw_wrapped(12, 60, 376, 0.5f, RED, 220, g_fatal);
        draw_text(10, 225, 0.4f, DIM, BTN_A " 끝내기");
        scene(g_bottom, PAPER_BOTTOM);
        frame_end();
    }
}

static bool init_screen(void)
{
    if (!C3D_Init(C3D_DEFAULT_CMDBUF_SIZE) || !C2D_Init(C2D_DEFAULT_MAX_OBJECTS))
        return false;
    C2D_Prepare();
    g_top = C2D_CreateScreenTarget(GFX_TOP, GFX_LEFT);
    g_bottom = C2D_CreateScreenTarget(GFX_BOTTOM, GFX_LEFT);
    if (!g_top || !g_bottom || R_FAILED(fontEnsureMapped()))
        return false;
    g_buf = C2D_TextBufNew(4096);
    return g_buf != NULL;
}

int main(void)
{
    gfxInitDefault();
    if (!init_screen()) {
        C2D_Fini();
        C3D_Fini();
        // 공유 글꼴을 읽지 못해도 기본 콘솔에서 종료를 안내한다.
        consoleInit(GFX_TOP, NULL);
        puts("Could not initialize the patch manager display.\nPress A, B or START to exit.");
        while (keep_running()) {
            hidScanInput();
            if (hidKeysDown() & (KEY_A | KEY_B | KEY_START))
                break;
            gspWaitForVBlank();
        }
        gfxExit();
        return 1;
    }

    plat_init(&g_info);
    bool romfs = R_SUCCEEDED(romfsInit());
#ifdef K3EE_RELEASE
    const char *root = "romfs:/pkg";
#else
    const char *root = romfs ? "romfs:/pkg" : "sdmc:/k3ee/pkg";
#endif
#ifdef K3EE_RELEASE
    if (!romfs)
        snprintf(g_fatal, sizeof(g_fatal), "내장 패치 묶음을 열 수 없습니다. SD 카드의 3dsx 파일을 확인하십시오.");
    else
#endif
    if (!g_info.am && !g_info.installed)
        snprintf(g_fatal, sizeof(g_fatal), "타이틀 관리 서비스(am)를 열 수 없습니다. Luma3DS의 Homebrew Launcher에서 실행하십시오.");
    else if (!g_info.sd_ok)
        snprintf(g_fatal, sizeof(g_fatal), "SD 카드에 쓸 수 없습니다. SD 카드의 쓰기 방지 스위치와 남은 용량을 확인하십시오.");
    else if (k_pkg_load(root, &g_pkg) != K_OK)
        snprintf(g_fatal, sizeof(g_fatal), "패치 묶음을 읽지 못했습니다(%s). %s", root, k_error());

    if (!g_fatal[0]) {
        char stamp[32];
        plat_backup_stamp(stamp, sizeof(stamp));
        snprintf(g_state.env.sd_root, sizeof(g_state.env.sd_root), "sdmc:");
        snprintf(g_state.env.backup_dir, sizeof(g_state.env.backup_dir), "sdmc:/k3ee/backup/%s", stamp);
        g_state.pkg = &g_pkg;
        g_state.is_new3ds = g_info.is_new3ds;
        g_state.region_ok = g_info.region_ok;
        g_view = g_pkg.patch_only ? VIEW_TILES : VIEW_LIST;
        if (!g_pkg.patch_only)
            k_cdn_default(&g_state.cdn);
        k_set_log(log_line);
        k_set_tick(tick_line);
        draw_scanning();
        if (k_scan(&g_state, false) != K_OK)
            snprintf(g_fatal, sizeof(g_fatal), "SD 카드의 상태를 읽지 못했습니다. %s", k_error());
        check_companions();
    }

    if (g_fatal[0]) {
        fatal_screen();
    } else {
        while (keep_running() && !g_to_launcher) {
            hidScanInput();
            u32 down = hidKeysDown();
            if (down & KEY_START)
                break;
            if (down & KEY_X)
                g_view = (View)((g_view + 1) % 3);
            move_selection(down);
            if (down & KEY_Y)
                rescan(false);
            if (down & KEY_A) {
                int index;
                RowKind kind = row_kind(g_selected, &index);
                // 설치형에서 타이틀을 읽지 못하면(am:app으로 막힘) 상태를 믿을 수 없으므로 바꾸는 작업은 하지 않는다
                if (read_only() && kind != ROW_TOOL &&
                    !(g_pkg.patch_only && kind == ROW_CIA) &&
                    !(kind == ROW_ACTION && (index == ACT_INFO || index == ACT_BACKUPS || index == ACT_PREPARE))) {
                    message("설치형: 보기만 합니다", READ_ONLY_TEXT, ORANGE);
                    continue;
                }
                switch (kind) {
                case ROW_FEATURE:
                    manage_feature(index);
                    break;
                case ROW_CIA:
                    manage_cia(index);
                    break;
                case ROW_SAVE:
                    backup_save(index);
                    break;
                case ROW_TOOL:
                    open_companion(index);
                    break;
                case ROW_ACTION:
                    if (index == ACT_RECOMMENDED)
                        do_recommended();
                    else if (index == ACT_REPAIR)
                        run_op("점검하고 손보기", op_repair, NULL);
                    else if (index == ACT_REMOVE_ALL)
                        do_remove_all();
                    else if (index == ACT_BACKUPS)
                        manage_backups();
                    else if (index == ACT_PREPARE)
                        prepare_cia();
                    else
                        show_info();
                    break;
                }
                continue;
            }
            if (!list_frame_begin())
                continue;
            draw_list();
            draw_detail();
            frame_end();
        }
        if (g_dirty && !g_quit && !g_to_launcher &&
            confirm("끝내기", "바뀐 패치와 타이틀은 본체를 다시 켠 뒤 적용됩니다. 지금 다시 시작할까요?", "다시 시작")) {
            plat_reboot();
            for (int i = 0; i < 600 && aptMainLoop(); i++)      // 다시 시작될 때까지 기다린다
                gspWaitForVBlank();
        }
    }

    // 프레임 시작은 이전 GPU 큐를 비울 때까지 기다린다. 종료 시 VBlank는 기다리지 않는다.
    if (C3D_FrameBegin(0))
        C3D_FrameEnd(0);
    for (int i = 0; i < ICON_SLOTS; i++)
        if (g_icons[i].texture.data)
            C3D_TexDelete(&g_icons[i].texture);
    k_pkg_free(&g_pkg);
    if (romfs)
        romfsExit();
    plat_exit();
    C2D_TextBufDelete(g_buf);
    C2D_Fini();
    C3D_Fini();
    gfxExit();
    return 0;
}
