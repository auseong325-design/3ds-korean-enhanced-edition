// k3ee 배지 시험 — HOME 메뉴 배지 기능(한국판 패치)을 서버 없이 확인하기 위한 홈브류.
//  A: 시험 배지 6개 넣기   X: 이 본체의 배지 파일을 SD로 내보내기   Y: SD의 배지 파일을 이 본체로 가져오기
//  B: 처음 상태로 되돌리기(첫 쓰기 전에 SD에 받아 둔 원본)   START: 끝내기
// 배지 파일은 HOME 메뉴 extdata 0x14D1에 있고, BadgeMngFile.dat의 NNID 번호가 지금 계정과 같아야 HOME 메뉴가 받아들인다.
// 가져오기와 시험 배지는 그 번호를 act 서비스의 지금 계정 번호(PNID)로 맞춘다.
#include <3ds.h>
#include <citro2d.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include "badge.h"

#define DIR_ROOT   "sdmc:/3ds/k3ee"
#define DIR_BACKUP DIR_ROOT "/badge-backup"
#define DIR_EXPORT DIR_ROOT "/badge-export"
#define BACKUP_DONE DIR_BACKUP "/done.txt"
#define CHUNK 0x40000
#define LAYOUT_SIZE (360 * 0x18)

static const char *const NAMES[2] = {"BadgeData.dat", "BadgeMngFile.dat"};
static const u32 SIZES[2] = {BADGE_DATA_SIZE, BADGE_MNG_SIZE};

static char g_status[6][160];
static int g_lines;

static void status(const char *fmt, ...)
{
    if (g_lines == 6) {
        memmove(g_status[0], g_status[1], sizeof(g_status[0]) * 5);
        g_lines = 5;
    }
    va_list args;
    va_start(args, fmt);
    vsnprintf(g_status[g_lines++], sizeof(g_status[0]), fmt, args);
    va_end(args);
}

// ── act: 지금 계정의 PrincipalId(NNID/PNID 번호). 연결 안 된 계정이면 0 ──
static bool g_act;

static u32 act_principal(void)
{
    u32 pid = 0;
    if (!g_act || R_FAILED(ACT_GetAccountInfo(&pid, sizeof(pid), ACT_DEFAULT_ACCOUNT, INFO_TYPE_PRINCIPAL_ID)))
        return 0;
    return pid;
}

// ── extdata 파일 ──
static Result open_extdata(FS_Archive *arch)
{
    static const u32 path[3] = {MEDIATYPE_SD, BADGE_EXTDATA_ID, 0};
    return FSUSER_OpenArchive(arch, ARCHIVE_EXTDATA, (FS_Path){PATH_BINARY, sizeof(path), path});
}

// 저장 공간 자체를 만든다. HOME 메뉴는 없어진 0x14D1을 스스로 다시 만들지 않았다(2026-11-28 실기).
// extdata에는 아이콘(SMDH)이 꼭 있어야 해서 내용이 빈 SMDH를 넣는다. 폴더·파일 수 한도는 넉넉히 준다.
static Result create_extdata(void)
{
    static u8 smdh[0x36C0] = {'S', 'M', 'D', 'H'};
    FS_ExtSaveDataInfo info = {.mediaType = MEDIATYPE_SD, .saveId = BADGE_EXTDATA_ID};
    return FSUSER_CreateExtSaveData(info, 10, 10, (u64)-1, sizeof(smdh), smdh);
}

static Result delete_extdata(void)
{
    FS_ExtSaveDataInfo info = {.mediaType = MEDIATYPE_SD, .saveId = BADGE_EXTDATA_ID};
    return FSUSER_DeleteExtSaveData(info);
}

static FS_Path ext_path(int which, char *buf, size_t size)
{
    snprintf(buf, size, "/%s", NAMES[which]);
    return fsMakePath(PATH_ASCII, buf);
}

#define RC_SHORT ((Result)0xFFFF0001)   // 이 앱의 표시용: 파일이 정해진 크기보다 작다
// 배지가 있는 동안 HOME 메뉴는 BadgeData.dat를 열어 둔다. 그때 다른 프로세스가 열면 이 값이 온다(2026-11-28 T14 실기).
// BadgeMngFile.dat는 열어 두지 않는다.
#define RC_BUSY ((Result)0xC92044E6)

static u64 g_last_size;                  // 마지막으로 연 extdata 파일의 크기(오류 표시용)

static bool ext_exists(FS_Archive arch, int which)
{
    char name[40];
    Handle f;
    if (R_FAILED(FSUSER_OpenFile(&f, arch, ext_path(which, name, sizeof(name)), FS_OPEN_READ, 0)))
        return false;
    FSFILE_Close(f);
    return true;
}

// 16MB를 한 번에 읽으면 실기에서 실패했다(2026-11-28 T14). 쓰기처럼 나눠 읽는다.
static Result ext_read(FS_Archive arch, int which, u8 *buf)
{
    char name[40];
    Handle f;
    Result rc = FSUSER_OpenFile(&f, arch, ext_path(which, name, sizeof(name)), FS_OPEN_READ, 0);
    if (R_FAILED(rc))
        return rc;
    g_last_size = 0;
    FSFILE_GetSize(f, &g_last_size);
    if (g_last_size < SIZES[which]) {
        FSFILE_Close(f);
        return RC_SHORT;
    }
    for (u32 at = 0; at < SIZES[which] && R_SUCCEEDED(rc); at += CHUNK) {
        u32 n = SIZES[which] - at < CHUNK ? SIZES[which] - at : CHUNK, done = 0;
        rc = FSFILE_Read(f, &done, at, buf + at, n);
        if (R_SUCCEEDED(rc) && done != n)
            rc = RC_SHORT;
    }
    FSFILE_Close(f);
    return rc;
}

static Result ext_write(FS_Archive arch, int which, const u8 *buf)
{
    char name[40];
    FS_Path p = ext_path(which, name, sizeof(name));
    Handle f;
    Result rc = FSUSER_OpenFile(&f, arch, p, FS_OPEN_WRITE, 0);
    if (rc == RC_BUSY)
        return rc;
    if (R_FAILED(rc)) {   // 없으면 정해진 크기로 만든다(extdata 파일은 나중에 크기를 바꿀 수 없다)
        rc = FSUSER_CreateFile(arch, p, 0, SIZES[which]);
        if (R_SUCCEEDED(rc))
            rc = FSUSER_OpenFile(&f, arch, p, FS_OPEN_WRITE, 0);
        if (R_FAILED(rc))
            return rc;
    }
    u32 done = 0;
    for (u32 at = 0; at < SIZES[which] && R_SUCCEEDED(rc); at += CHUNK) {
        u32 n = SIZES[which] - at < CHUNK ? SIZES[which] - at : CHUNK;
        rc = FSFILE_Write(f, &done, at, buf + at, n, FS_WRITE_FLUSH);
    }
    FSFILE_Close(f);
    return rc;
}

static Result ext_write_both(FS_Archive arch, u8 *const bufs[2])
{
    Result rc = ext_write(arch, 0, bufs[0]);
    return R_SUCCEEDED(rc) ? ext_write(arch, 1, bufs[1]) : rc;
}

// ── SD 파일 ──
static bool sd_exists(const char *path)
{
    struct stat st;
    return stat(path, &st) == 0;
}

static void sd_name(char *buf, size_t size, const char *dir, int which)
{
    snprintf(buf, size, "%s/%s", dir, NAMES[which]);
}

static bool sd_write(const char *dir, int which, const u8 *buf)
{
    char path[96];
    mkdir("sdmc:/3ds", 0777);
    mkdir(DIR_ROOT, 0777);
    mkdir(dir, 0777);
    sd_name(path, sizeof(path), dir, which);
    FILE *f = fopen(path, "wb");
    if (!f)
        return false;
    bool ok = fwrite(buf, 1, SIZES[which], f) == SIZES[which];
    return fclose(f) == 0 && ok;
}

static bool sd_read(const char *dir, int which, u8 *buf)
{
    char path[96];
    sd_name(path, sizeof(path), dir, which);
    FILE *f = fopen(path, "rb");
    if (!f)
        return false;
    bool ok = fread(buf, 1, SIZES[which], f) == SIZES[which];
    fclose(f);
    return ok;
}

static u8 *g_buf[2];        // [0] BadgeData, [1] BadgeMngFile

static void busy_status(void)
{
    status("HOME 메뉴가 배지 그림 파일을 쓰는 중입니다.");
    status("B로 되돌리고 본체를 다시 켠 뒤에 하세요.");
}

// 첫 쓰기 전에 원본을 SD에 받아 둔다. 이미 받아 둔 것이 있으면 그대로 둔다(그때가 "처음 상태").
// 원본이 없던 파일은 백업이 없고, 되돌리기 때 0으로 채운 파일로 둔다.
static bool backup_once(FS_Archive arch)
{
    if (sd_exists(BACKUP_DONE))
        return true;
    int saved = 0;
    for (int i = 0; i < 2; i++) {
        Result rc = ext_read(arch, i, g_buf[i]);
        if (rc == RC_BUSY) {
            busy_status();
            return false;
        }
        if (R_FAILED(rc) && ext_exists(arch, i)) {      // 있는데 못 읽은 원본은 건너뛰지 않고 멈춘다
            status("원본 %s를 읽지 못해 멈췄습니다(%08lX, 크기 %llu).", NAMES[i], (u32)rc, g_last_size);
            return false;
        }
        if (R_FAILED(rc))
            continue;
        if (!sd_write(DIR_BACKUP, i, g_buf[i])) {
            status("SD에 백업하지 못해 멈췄습니다.");
            return false;
        }
        saved++;
    }
    mkdir(DIR_BACKUP, 0777);
    FILE *f = fopen(BACKUP_DONE, "w");
    if (!f) {
        status("SD에 백업 표시를 쓰지 못해 멈췄습니다.");
        return false;
    }
    fputs("k3ee badge backup\n", f);
    fclose(f);
    status("원본 %d개를 %s에 백업했습니다.", saved, DIR_BACKUP);
    return true;
}

// 지금 계정 번호. act를 못 쓰면 HOME 메뉴가 만든 파일의 번호를 쓴다.
static u32 current_principal(FS_Archive arch, u8 *scratch)
{
    u32 pid = act_principal();
    if (!pid && R_SUCCEEDED(ext_read(arch, 1, scratch)))
        pid = badge_principal(scratch);
    if (!pid)
        status("NNID(PNID) 번호를 알 수 없습니다. 먼저 PNID를 연결하세요.");
    return pid;
}

static void do_test(FS_Archive arch)
{
    u32 pid = current_principal(arch, g_buf[1]);
    if (!pid || !backup_once(arch))
        return;
    static u8 layout[LAYOUT_SIZE];
    bool have = R_SUCCEEDED(ext_read(arch, 1, g_buf[1]));
    if (have)
        memcpy(layout, g_buf[1] + BM_LAYOUT, LAYOUT_SIZE);   // HOME 메뉴가 만든 배치 칸 목록은 그대로 쓴다
    memset(g_buf[0], 0, SIZES[0]);
    memset(g_buf[1], 0, SIZES[1]);
    if (have)
        memcpy(g_buf[1] + BM_LAYOUT, layout, LAYOUT_SIZE);
    badge_make_test_set(g_buf[0], g_buf[1], pid);
    Result rc = ext_write_both(arch, g_buf);   // 그림 파일이 먼저: 그것이 막히면 관리 파일도 그대로 둔다
    if (R_SUCCEEDED(rc))
        status("시험 배지 6개를 넣었습니다. HOME 메뉴에서 확인하세요.");
    else if (rc == RC_BUSY)
        busy_status();
    else
        status("쓰기 실패: %08lX", (u32)rc);
}

static void do_export(FS_Archive arch)
{
    for (int i = 0; i < 2; i++) {
        Result rc = ext_read(arch, i, g_buf[i]);
        if (rc == RC_BUSY) {
            status("HOME 메뉴가 배지 그림 파일을 쓰는 중이라");
            status("내보낼 수 없습니다(GodMode9로 꺼내기).");
            return;
        }
        if (R_FAILED(rc)) {
            status("내보내기 실패: %s (%08lX, 크기 %llu)", NAMES[i], (u32)rc, g_last_size);
            return;
        }
        if (!sd_write(DIR_EXPORT, i, g_buf[i])) {
            status("내보내기 실패: SD에 %s를 쓰지 못함", NAMES[i]);
            return;
        }
    }
    status("배지 %lu종을 %s에 내보냈습니다.", badge_count(g_buf[1]), DIR_EXPORT);
}

static void do_import(FS_Archive arch)
{
    char path[96];
    for (int i = 0; i < 2; i++) {
        sd_name(path, sizeof(path), DIR_EXPORT, i);
        if (!sd_exists(path)) {
            status("%s가 없습니다.", path);
            return;
        }
    }
    u32 pid = current_principal(arch, g_buf[1]);
    if (!pid || !backup_once(arch))
        return;
    for (int i = 0; i < 2; i++)
        if (!sd_read(DIR_EXPORT, i, g_buf[i])) {
            status("%s 크기가 맞지 않습니다.", NAMES[i]);
            return;
        }
    badge_set_principal(g_buf[1], pid);
    Result rc = ext_write_both(arch, g_buf);
    if (R_SUCCEEDED(rc))
        status("배지 %lu종을 가져왔습니다.", badge_count(g_buf[1]));
    else if (rc == RC_BUSY)
        busy_status();
    else
        status("쓰기 실패: %08lX", (u32)rc);
}

static void do_restore(FS_Archive arch)
{
    if (!sd_exists(BACKUP_DONE)) {
        status("백업이 없습니다. 이 도구로 바꾼 적이 없습니다.");
        return;
    }
    // 관리 파일(배지 수·배치)을 먼저 되돌린다. 그것만으로 HOME 메뉴에는 원래 상태가 된다.
    // 그림 파일은 배지가 있는 동안 HOME 메뉴가 열어 두므로 못 쓸 수 있다. 그때는 그대로 둔다(배지 0개면 읽히지 않는다).
    char path[96];
    bool data_kept = false;
    for (int i = 1; i >= 0; i--) {
        sd_name(path, sizeof(path), DIR_BACKUP, i);
        Result rc;
        if (sd_exists(path))
            rc = sd_read(DIR_BACKUP, i, g_buf[i]) ? ext_write(arch, i, g_buf[i]) : -1;
        else {
            // 백업이 없는 파일은 지우지 않고 빈(0) 파일로 둔다. 한국판 HOME이 만든 빈 배지 파일도 전부 0이었다(T14).
            memset(g_buf[i], 0, SIZES[i]);
            rc = ext_write(arch, i, g_buf[i]);
        }
        if (i == 0 && rc == RC_BUSY) {
            data_kept = true;
            continue;
        }
        if (R_FAILED(rc)) {
            status("되돌리기 실패(%s): %08lX", NAMES[i], (u32)rc);
            return;
        }
    }
    if (data_kept) {
        status("배지 수·배치를 처음 상태로 되돌렸습니다.");
        status("그림 파일은 HOME 메뉴가 쓰는 중이라 그대로 둡니다.");
        status("다른 조작 없이 바로 본체를 다시 켜세요.");
    } else
        status("처음 상태로 되돌렸습니다. 본체를 다시 켜면 반영됩니다.");
    // HOME 메뉴는 배지를 한 번 본 뒤로 설정 데이터에 표시를 남겨 ｢배지 장식하기｣ 버튼을 계속 보인다(FUN_001CB2E4, 순정 동작. T14).
    status("｢배지 장식하기｣ 버튼은 HOME 메뉴가 기억해 남습니다(순정 동작).");
}

// ── 화면 ──
static C2D_TextBuf g_text;

static void text(float x, float y, float size, u32 color, const char *fmt, ...)
{
    char line[256];
    va_list args;
    va_start(args, fmt);
    vsnprintf(line, sizeof(line), fmt, args);
    va_end(args);
    C2D_Text t;
    C2D_TextParse(&t, g_text, line);
    C2D_TextOptimize(&t);
    C2D_DrawText(&t, C2D_WithColor, x, y, 0.5f, size, size, color);
}

int main(void)
{
    gfxInitDefault();
    C3D_Init(C3D_DEFAULT_CMDBUF_SIZE);
    C2D_Init(C2D_DEFAULT_MAX_OBJECTS);
    C2D_Prepare();
    C3D_RenderTarget *top = C2D_CreateScreenTarget(GFX_TOP, GFX_LEFT);
    g_text = C2D_TextBufNew(4096);
    g_buf[0] = malloc(BADGE_DATA_SIZE);
    g_buf[1] = malloc(BADGE_MNG_SIZE);
    g_act = R_SUCCEEDED(actInit(true));

    FS_Archive arch = 0;
    bool ready = g_buf[0] && g_buf[1];
    if (!ready)
        status("메모리가 모자랍니다.");
    else if (R_FAILED(open_extdata(&arch))) {
        status("HOME 메뉴 배지 저장 공간(extdata 0x14D1)이 없습니다.");
        status("A나 Y를 두 번 누르면 새로 만든 뒤 진행합니다.");
        arch = 0;
    } else {
        u32 pid = act_principal();
        status("지금 계정의 NNID(PNID) 번호: %s", pid ? "있음" : "없음");
        if (R_SUCCEEDED(ext_read(arch, 1, g_buf[1])))
            status("배지 파일: 배지 %lu종, 파일 계정 %s", badge_count(g_buf[1]),
                   !pid ? "확인 못 함" : badge_principal(g_buf[1]) == pid ? "= 지금 계정" : "≠ 지금 계정");
        else
            status("배지 파일이 아직 없습니다.");
        if (sd_exists(BACKUP_DONE))
            status("이전 백업이 있습니다(B로 되돌리기).");
    }

    u32 confirm = 0;   // 바꾸는 동작(A·Y·B)은 같은 버튼을 두 번 눌러야 실행
    while (aptMainLoop()) {
        hidScanInput();
        u32 down = hidKeysDown();
        if (down & KEY_START)
            break;
        u32 key = down & (KEY_A | KEY_X | KEY_Y | KEY_B | KEY_SELECT);
        if (ready && key && !(key & (key - 1))) {
            if (key == KEY_SELECT && key == confirm) {
                // 저장 공간을 통째로 지우고 새로 만든다(HOME 메뉴가 그림 파일을 잡고 있어 못 바꿀 때)
                if (arch)
                    FSUSER_CloseArchive(arch);
                arch = 0;
                Result rc = delete_extdata();
                if (R_SUCCEEDED(rc))
                    rc = create_extdata();
                if (R_SUCCEEDED(rc))
                    rc = open_extdata(&arch);
                if (R_SUCCEEDED(rc))
                    status("배지 저장 공간을 비워 새로 만들었습니다.");
                else {
                    status("저장 공간 새로 만들기 실패: %08lX", (u32)rc);
                    if (!arch)
                        open_extdata(&arch);
                }
                confirm = 0;
            } else if (!arch && (key == KEY_X || key == confirm) && key != KEY_A && key != KEY_Y) {
                status("배지 저장 공간이 없습니다.");
                confirm = 0;
            } else if (key == KEY_X || key == confirm) {
                if (!arch) {
                    Result rc = create_extdata();
                    if (R_SUCCEEDED(rc))
                        rc = open_extdata(&arch);
                    if (R_FAILED(rc)) {
                        status("저장 공간 만들기 실패: %08lX", (u32)rc);
                        arch = 0;
                        confirm = 0;
                        continue;
                    }
                    status("배지 저장 공간을 새로 만들었습니다.");
                }
                if (key == KEY_A) do_test(arch);
                else if (key == KEY_X) do_export(arch);
                else if (key == KEY_Y) do_import(arch);
                else do_restore(arch);
                confirm = 0;
            } else {
                confirm = key;
                status("본체의 배지 파일을 바꿉니다. 같은 버튼을 한 번 더 누르세요.");
            }
        }

        C2D_TextBufClear(g_text);
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C2D_TargetClear(top, C2D_Color32(0xF4, 0xF4, 0xF0, 0xFF));
        C2D_SceneBegin(top);
        const u32 ink = C2D_Color32(0x20, 0x20, 0x20, 0xFF), dim = C2D_Color32(0x70, 0x70, 0x70, 0xFF);
        text(10, 8, 0.6f, ink, "k3ee 배지 시험");
        text(10, 34, 0.48f, ink, "A  시험 배지 6개 넣기 (지금 배지를 바꿉니다)");
        text(10, 52, 0.48f, ink, "X  이 본체의 배지 파일을 SD로 내보내기");
        text(10, 70, 0.48f, ink, "Y  SD로 내보낸 배지 파일을 가져오기");
        text(10, 88, 0.48f, ink, "B  처음 상태로 되돌리기");
        text(10, 106, 0.48f, dim, "SELECT  저장 공간 새로 만들기   START  끝내기");
        for (int i = 0; i < g_lines; i++)
            text(10, 132 + i * 17, 0.45f, i == g_lines - 1 ? ink : dim, "%s", g_status[i]);
        C3D_FrameEnd(0);
    }

    if (arch)
        FSUSER_CloseArchive(arch);
    if (g_act)
        actExit();
    free(g_buf[0]);
    free(g_buf[1]);
    C2D_TextBufDelete(g_text);
    C2D_Fini();
    C3D_Fini();
    gfxExit();
    return 0;
}
