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

#include "core/feature.h"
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

static void frame_begin(void)
{
    C2D_TextBufClear(g_buf);
    C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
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
typedef enum { ROW_FEATURE, ROW_CIA, ROW_ACTION } RowKind;
typedef enum { ACT_RECOMMENDED, ACT_REPAIR, ACT_REMOVE_ALL, ACT_INFO, ACT_COUNT } Action;

static const char *ACTION_LABEL[ACT_COUNT] = {
    "권장 기능 모두 켜기", "점검하고 손보기", "모두 끄기(원래대로)", "본체·환경 정보",
};

static int g_selected;

static int row_count(void)
{
    return g_pkg.feature_count + g_pkg.cia_count + ACT_COUNT;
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
    *index = row - g_pkg.cia_count;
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

static const char *banner(void)
{
    if (!g_info.region_ok)
        return "한국판(KOR) 본체가 아닙니다. 보기만 할 수 있습니다. (KOR region consoles only)";
    if (!g_info.luma)
        return "Luma3DS가 아닙니다. 패치는 Luma3DS에서만 적용됩니다.";
    if (g_info.game_patching == 0)
        return "Luma 설정의 ｢Enable game patching｣이 꺼져 있습니다. 켜야 패치가 적용됩니다(SELECT를 누른 채 켜기).";
    static char text[320];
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
    return NULL;
}

static void draw_list(void)
{
    scene(g_top, PAPER_TOP);
    draw_text(10, 6, 0.55f, INK, "3DS 한국판 기능 복원 - 관리");
    draw_text(392 - text_width(g_pkg.build, 0.38f), 10, 0.38f, DIM, "%s", g_pkg.build);
    const char *warning = banner();
    float y0 = 28;
    if (warning)
        y0 = draw_wrapped(10, 26, 380, 0.42f, RED, 60, warning) + 2;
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
            draw_text(288, y + 1, 0.42f, status_color(st->status), "%s", status_word(st->status, st->enabled));
        } else if (kind == ROW_CIA) {
            const KCiaState *st = &g_state.cia[index];
            draw_text(12, y, 0.47f, status_color(st->status), "%s", status_mark(st->status));
            draw_text(30, y, 0.47f, st->status == K_ST_BLOCKED ? DIM : INK, "%s", g_pkg.cia[index].label);
            draw_text(288, y + 1, 0.42f, status_color(st->status), "%s",
                      st->status == K_ST_ON ? "설치됨" : st->status == K_ST_PARTIAL ? "손볼 곳 있음"
                      : st->status == K_ST_BLOCKED ? "설치 불가" : "설치 안 됨");
        } else {
            draw_text(12, y, 0.47f, BLUE, "→");
            draw_text(30, y, 0.47f, BLUE, "%s", ACTION_LABEL[index]);
        }
    }
    draw_text(10, 225, 0.4f, DIM, "↑↓ 고르기   " BTN_A " 실행   " BTN_Y " 다시 읽기   START 끝내기");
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
        draw_text(8, y, 0.45f, status_color(st->status), "%s %s", status_mark(st->status), status_word(st->status, st->enabled));
        y += line_height(0.45f) + 3;
        y = draw_wrapped(8, y, 304, 0.43f, INK, 210, f->summary) + 2;
        if (f->note[0])
            y = draw_wrapped(8, y, 304, 0.41f, DIM, 210, f->note) + 2;
        if (st->titles_total) {
            u64 need = k_feature_download_size(&g_state, k_feature_closure(&g_state, index));
            char size[24];
            format_size(need, size, sizeof(size));
            if (need)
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
        draw_text(8, 224, 0.42f, DIM, BTN_A " 설치·되돌리기");
    } else {
        static const char *help[ACT_COUNT] = {
            "이 본체에서 쓸 수 있는 권장 기능을 한 번에 켭니다. 필요한 순정 타이틀은 닌텐도 업데이트 서버에서 받아 설치합니다(무선 통신 필요).",
            "SD의 패치 파일을 하나하나 다시 확인하고, 켜 둔 기능에 손볼 곳이 있으면 맞춥니다. Nimbus 등을 업데이트·제거한 뒤에 쓰십시오.",
            "이 프로젝트가 SD에 올린 패치를 모두 지우고, 병합했던 다른 프로젝트의 파일은 원래대로 되돌립니다.",
            "기종·지역·펌웨어·Luma3DS 설정과 함께 쓰는 다른 프로젝트의 파일을 보여 줍니다.",
        };
        y = draw_wrapped(8, y, 304, 0.52f, INK, 240, ACTION_LABEL[index]) + 4;
        draw_wrapped(8, y, 304, 0.43f, INK, 220, help[index]);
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
        frame_begin();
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
    frame_begin();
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
        snprintf(footer, sizeof(footer), "멈췄습니다. 설치하던 타이틀은 남기지 않았습니다.  " BTN_A " 확인");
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
static void list_features(u32 set, int except, char *out, size_t size)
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
    u32 closure = k_feature_closure(&g_state, index);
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
    int used = snprintf(body, sizeof(body), "｢%s｣ 기능을 켭니다.", f->label);
    if (others[0])
        used += snprintf(body + used, sizeof(body) - (size_t)used, "\n함께 켜는 기능: %s", others);
    if (need)
        used += snprintf(body + used, sizeof(body) - (size_t)used,
                         "\n순정 타이틀 %s를 닌텐도 업데이트 서버에서 받아 본체 저장 메모리에 설치합니다(무선 통신 필요). NAND 백업이 있는지 확인하십시오.", size);
    snprintf(body + used, sizeof(body) - (size_t)used, "\n패치는 본체를 다시 켠 뒤 적용됩니다.");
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
    u32 dependents = k_feature_dependents(&g_state, index);
    for (int i = 0; i < g_pkg.feature_count; i++)
        if (!g_state.feat[i].enabled)
            dependents &= ~(1u << i);            // 켜져 있는 것만 알린다
    list_features(dependents, index, others, sizeof(others));
    int used = snprintf(body, sizeof(body), "%s", st->reason[0] ? st->reason : "이 기능은 켜져 있습니다.");
    if (st->status == K_ST_BLOCKED)
        used += snprintf(body + used, sizeof(body) - (size_t)used, "\n이 본체와 맞지 않는 패치가 올라가 있습니다. 끄는 것을 권합니다.");
    if (others[0])
        snprintf(body + used, sizeof(body) - (size_t)used, "\n끄면 이 기능에 기대는 %s도 함께 꺼집니다.", others);
    const char *options[4];
    int count = 0, repair = -1, off = -1, off_titles = -1;
    if (st->status == K_ST_PARTIAL)
        options[repair = count++] = "손보기(다시 맞추기)";
    options[off = count++] = "끄기";
    if (st->titles_total && g_info.region_ok)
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
    const KCiaFeature *a = &g_pkg.cia[index];
    const KCiaState *st = &g_state.cia[index];
    bool stale = false;
    for (int i = 0; i < a->stale_count; i++)
        stale = stale || st->stale[i];
    if (st->status == K_ST_BLOCKED || (!st->can_install && !st->can_rollback && !stale)) {
        message(a->label, st->reason[0] ? st->reason : "설치할 CIA 파일이 SD에 없습니다.", RED);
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
    snprintf(body, sizeof(body), "%s%s%s", a->summary, a->note[0] ? "\n" : "", a->note);
    int choice = dialog(a->label, body, options, count, INK);
    if (choice < 0 || choice == count - 1)
        return;
    if (choice == install) {
        snprintf(body, sizeof(body),
                 "SD의 CIA를 검사한 뒤 설치합니다. 있던 버전은 지우고 설치하므로, 중간에 전원이 꺼지면 다시 설치해야 합니다.%s\n%s%sNAND 백업이 있는지 확인하십시오.",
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

static void do_recommended(void)
{
    char names[500] = "", body[900], size[24];
    u32 set = 0;
    for (int i = 0; i < g_pkg.feature_count; i++) {
        const KFeature *f = &g_pkg.feature[i];
        u16 version;
        if (!f->recommended || g_state.feat[i].status == K_ST_BLOCKED || g_state.feat[i].status == K_ST_ON)
            continue;
        if (f->need_tid && !plat_title_version(f->need_media, f->need_tid, &version))
            continue;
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
    int used = snprintf(body, sizeof(body), "켤 기능: %s", names);
    if (need)
        used += snprintf(body + used, sizeof(body) - (size_t)used,
                         "\n순정 타이틀 %s를 닌텐도 업데이트 서버에서 받아 본체 저장 메모리에 설치합니다(무선 통신 필요). NAND 백업이 있는지 확인하십시오.", size);
    snprintf(body + used, sizeof(body) - (size_t)used, "\n패치는 본체를 다시 켠 뒤 적용됩니다.");
    if (!confirm("권장 기능 모두 켜기", body, "켜기"))
        return;
    int conflicts = run_op("권장 기능 모두 켜기", op_recommended, NULL);
    offer_force("권장 기능 모두 켜기", op_recommended, NULL, conflicts);
}

static void do_remove_all(void)
{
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

static void show_info(void)
{
    while (keep_running()) {
        hidScanInput();
        if (hidKeysDown() & (KEY_A | KEY_B))
            return;
        frame_begin();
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

static void rescan(bool deep)
{
    if (k_scan(&g_state, deep) != K_OK)
        message("읽기 실패", k_error(), RED);
}

static void fatal_screen(void)
{
    while (keep_running()) {
        hidScanInput();
        if (hidKeysDown() & (KEY_START | KEY_A | KEY_B))
            break;
        frame_begin();
        scene(g_top, PAPER_TOP);
        draw_text(10, 6, 0.55f, INK, "3DS 한국판 기능 복원 - 관리");
        draw_wrapped(12, 60, 376, 0.5f, RED, 220, g_fatal);
        draw_text(10, 225, 0.4f, DIM, BTN_A " 끝내기");
        scene(g_bottom, PAPER_BOTTOM);
        frame_end();
    }
}

int main(void)
{
    gfxInitDefault();
    C3D_Init(C3D_DEFAULT_CMDBUF_SIZE);
    C2D_Init(C2D_DEFAULT_MAX_OBJECTS);
    C2D_Prepare();
    g_top = C2D_CreateScreenTarget(GFX_TOP, GFX_LEFT);
    g_bottom = C2D_CreateScreenTarget(GFX_BOTTOM, GFX_LEFT);
    g_buf = C2D_TextBufNew(4096);

    plat_init(&g_info);
    bool romfs = R_SUCCEEDED(romfsInit());
    const char *root = romfs ? "romfs:/pkg" : "sdmc:/k3ee/pkg";     // RomFS를 못 열면 SD에 풀어 둔 패키지를 쓴다
    if (!g_buf || !g_top || !g_bottom)
        snprintf(g_fatal, sizeof(g_fatal), "화면을 준비하지 못했습니다.");
    else if (!g_info.am)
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
        k_cdn_default(&g_state.cdn);
        k_set_log(log_line);
        k_set_tick(tick_line);
        frame_begin();                              // 처음 읽는 동안 빈 화면이 아니라 안내를 보여 준다
        scene(g_top, PAPER_TOP);
        draw_text(10, 6, 0.55f, INK, "3DS 한국판 기능 복원 - 관리");
        draw_text(12, 100, 0.5f, DIM, "SD 카드와 설치된 타이틀을 읽는 중…");
        scene(g_bottom, PAPER_BOTTOM);
        frame_end();
        if (k_scan(&g_state, false) != K_OK)
            snprintf(g_fatal, sizeof(g_fatal), "SD 카드의 상태를 읽지 못했습니다. %s", k_error());
    }

    if (g_fatal[0]) {
        fatal_screen();
    } else {
        while (keep_running()) {
            hidScanInput();
            u32 down = hidKeysDown();
            int rows = row_count();
            if (down & KEY_START)
                break;
            if (down & KEY_DOWN)
                g_selected = (g_selected + 1) % rows;
            if (down & KEY_UP)
                g_selected = (g_selected + rows - 1) % rows;
            if (down & KEY_Y)
                rescan(false);
            if (down & KEY_A) {
                int index;
                switch (row_kind(g_selected, &index)) {
                case ROW_FEATURE:
                    manage_feature(index);
                    break;
                case ROW_CIA:
                    manage_cia(index);
                    break;
                case ROW_ACTION:
                    if (index == ACT_RECOMMENDED)
                        do_recommended();
                    else if (index == ACT_REPAIR)
                        run_op("점검하고 손보기", op_repair, NULL);
                    else if (index == ACT_REMOVE_ALL)
                        do_remove_all();
                    else
                        show_info();
                    break;
                }
                continue;
            }
            frame_begin();
            draw_list();
            draw_detail();
            frame_end();
        }
        if (g_dirty && !g_quit &&
            confirm("끝내기", "바뀐 패치와 타이틀은 본체를 다시 켠 뒤 적용됩니다. 지금 다시 시작할까요?", "다시 시작")) {
            plat_reboot();
            for (int i = 0; i < 600 && aptMainLoop(); i++)      // 다시 시작될 때까지 기다린다
                gspWaitForVBlank();
        }
    }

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
