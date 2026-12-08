// 관리 앱 핵심 로직(source/core)을 PC에서 돌려 보는 시험용 실행 파일. tests/test_manager_core.py가 WSL의 gcc로 빌드해 쓴다.
// 본체의 타이틀 목록(AM)은 폴더로 흉내 낸다: <titledb>/<N|S>/<TID>.ver(버전 숫자), 설치한 CIA는 <titledb>/<N|S>/<TID>.cia.
//
//   host <SD 폴더> <패키지 폴더> <titledb 폴더> [--new3ds 0|1] [--region 0|1] [--force] [--deep] [--cdn 호스트:포트]
//        [--luma 13.5.0] [--deny system|extdata] [--fail-read N] [--cancel-after 바이트] [--sd-free 바이트] [--running TID] [--installed] <명령> [인자…]
//   명령: status | enable <기능> | disable <기능> [titles] | recommended | repair | remove-all [titles]
//         | cia <CIA 기능> [rollback] | aside <CIA 기능> | clear-hazards <모듈> | savebackup <세이브 묶음>
//         | ips-merge <a> <b> <out> | ips-rewrite <in> <out> | sha <파일> | manifest-rewrite <in> <out> | ips-luma <파일>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../source/core/backups.h"
#include "../source/core/feature.h"
#include "../source/core/companion.h"
#include "../source/core/ips.h"
#include "../source/core/manifest.h"
#include "../source/core/prepare.h"
#include "../source/core/runmode.h"
#include "../source/core/savebak.h"
#include "../source/core/sha256.h"
#include "../source/core/util.h"

static char g_titledb[K_PATH_MAX];
static KPackage g_pkg;
static KState g_state;
static u32 g_luma;                 // --luma로 흉내 낸 Luma 버전(0이면 없음)

static void db_path(char media, u64 tid, const char *ext, char *out)
{
    snprintf(out, K_PATH_MAX, "%s/%c/%016llX.%s", g_titledb, media, (unsigned long long)tid, ext);
}

bool plat_title_version(char media, u64 tid, u16 *version)
{
    char path[K_PATH_MAX];
    u8 *data;
    size_t size;
    db_path(media, tid, "ver", path);
    if (!k_exists(path) || k_read_file(path, &data, &size, 64) != K_OK)
        return false;
    char text[65] = {0};
    memcpy(text, data, size < 64 ? size : 64);
    free(data);
    *version = (u16)atoi(text);
    return true;
}

// 설치된 크기: 설치해 둔 CIA 머리의 콘텐츠 크기 합(Azahar AM과 같은 값). <titledb>/<m>/<tid>.size가 있으면 그 값(정발 흉내)
bool plat_title_size(char media, u64 tid, u64 *size)
{
    char path[K_PATH_MAX];
    u8 *data;
    size_t len;
    u16 version;
    if (!plat_title_version(media, tid, &version))
        return false;
    db_path(media, tid, "size", path);
    if (k_exists(path) && k_read_file(path, &data, &len, 64) == K_OK) {
        char text[65] = {0};
        memcpy(text, data, len < 64 ? len : 64);
        free(data);
        *size = strtoull(text, NULL, 10);
        return *size != 0;
    }
    db_path(media, tid, "cia", path);
    FILE *f = fopen(path, "rb");
    if (!f)
        return false;
    u8 head[0x20];
    bool ok = fread(head, 1, sizeof(head), f) == sizeof(head);
    fclose(f);
    if (!ok)
        return false;
    *size = 0;
    for (int i = 7; i >= 0; i--)
        *size = *size << 8 | head[0x18 + i];
    return *size != 0;
}

// 티켓: <titledb>/tickets/<tid>.none 이 있으면 그 타이틀의 티켓이 이 본체에 없는 것으로 친다(다른 NAND에서 설치한 SD 타이틀 흉내)
bool plat_title_ticket(u64 tid)
{
    char path[K_PATH_MAX];
    snprintf(path, sizeof(path), "%s/tickets/%016llX.none", g_titledb, (unsigned long long)tid);
    return !k_exists(path);
}

static int g_fail_version = -1;    // --fail-install-version: 이 버전의 CIA는 설치 마무리에서 실패한다(지운 뒤 실패하는 경우 흉내)

int plat_delete_title(char media, u64 tid)
{
    if (k_installed_refuse(K_LIMIT_INSTALL) != K_OK)
        return K_ERR;
    char path[K_PATH_MAX];
    db_path(media, tid, "ver", path);
    if (k_remove_file(path) != K_OK)
        return K_ERR;
    db_path(media, tid, "cia", path);
    return k_remove_file(path);
}

int plat_install_ready(char media, u64 bytes)
{
    if (k_installed_refuse(K_LIMIT_INSTALL) != K_OK)
        return K_ERR;
    (void)media;
    (void)bytes;
    return K_OK;
}

int plat_net_ready(void)
{
    if (k_installed_refuse(K_LIMIT_NETWORK) != K_OK)
        return K_ERR;
    return K_OK;
}

// ── 세이브 백업(savebak.h): 아카이브는 <titledb>/save/system/<ID 8자리>/, <titledb>/save/extdata/<ID 8자리>/ 폴더로 흉내 낸다.
// 시험용 옵션: --deny system|extdata(열기 거부), --fail-read N(N번째 파일 읽기에서 실패), --sd-free 바이트, --running <TID>
static char g_deny[16];
static int g_fail_read, g_read_calls;
static long long g_sd_free = -1;
static u64 g_running;
static long long g_cancel_after = -1;       // --cancel-after 바이트: 그만큼 쓴 뒤 멈춤을 고른 것처럼
static u64 g_save_done;

static void save_progress(void *ctx, u64 done, u64 total)
{
    (void)ctx;
    (void)total;
    g_save_done = done;
}

static bool save_cancelled(void *ctx)
{
    (void)ctx;
    return g_cancel_after >= 0 && g_save_done >= (u64)g_cancel_after;
}

int plat_save_open(KSaveKind kind, u32 id, void **archive)
{
    if (k_installed_refuse(K_LIMIT_SAVE) != K_OK)
        return K_ERR;
    const char *name = kind == K_SAVE_SYSTEM ? "system" : "extdata";
    const char *api = kind == K_SAVE_SYSTEM ? "FSUSER_OpenArchive(ARCHIVE_SYSTEM_SAVEDATA)" : "FSUSER_OpenArchive(ARCHIVE_EXTDATA)";
    if (!strcmp(g_deny, name)) {
        k_set_error("%s 거부: 결과 0xD8E06406(시험)", api);
        return K_ERR;
    }
    char *path = malloc(K_PATH_MAX);
    snprintf(path, K_PATH_MAX, "%s/save/%s/%08X", g_titledb, name, (unsigned)id);
    if (!k_is_dir(path)) {
        k_set_error("%s 실패: 결과 0xC8804478(시험, 아카이브 없음 %08X)", api, (unsigned)id);
        free(path);
        return K_ERR;
    }
    *archive = path;
    return K_OK;
}

void plat_save_close(void *archive)
{
    free(archive);
}

int plat_save_list(void *archive, const char *dir, KDirFn fn, void *ctx)
{
    char path[K_PATH_MAX];
    snprintf(path, sizeof(path), "%s%s", (const char *)archive, strcmp(dir, "/") ? dir : "");
    if (k_list_dir(path, fn, ctx) != K_OK) {
        k_set_error("FSUSER_OpenDirectory 실패(시험): %s", dir);
        return K_ERR;
    }
    return K_OK;
}

int plat_save_read(void *archive, const char *path, int (*fn)(void *ctx, const u8 *data, size_t size), void *ctx)
{
    if (g_fail_read && ++g_read_calls == g_fail_read) {
        k_set_error("FSFILE_Read 실패: 결과 0xC8804464(시험): %s", path);
        return K_ERR;
    }
    char full[K_PATH_MAX];
    snprintf(full, sizeof(full), "%s%s", (const char *)archive, path);
    FILE *f = fopen(full, "rb");
    if (!f) {
        k_set_error("FSUSER_OpenFile 실패(시험): %s", path);
        return K_ERR;
    }
    u8 *buf = malloc(K_IO_CHUNK);
    int result = K_OK;
    for (;;) {
        size_t got = fread(buf, 1, K_IO_CHUNK, f);
        if (got && fn(ctx, buf, got) != K_OK) {
            result = K_ERR;
            break;
        }
        if (got < K_IO_CHUNK)
            break;
    }
    free(buf);
    fclose(f);
    return result;
}

bool plat_title_running(u64 tid)
{
    return g_running && g_running == tid;
}

int plat_sd_ready(u64 bytes)
{
    if (g_sd_free >= 0 && bytes > (u64)g_sd_free) {
        k_set_error("SD 카드 빈 공간이 모자랍니다(필요 %llu바이트, 남은 %lld바이트)", (unsigned long long)bytes, g_sd_free);
        return K_ERR;
    }
    return K_OK;
}

static int find_save(const char *id)
{
    for (int i = 0; i < g_pkg.save_count; i++)
        if (!strcmp(g_pkg.save[i].id, id))
            return i;
    return -1;
}

static int save_backup_command(int index)
{
    KSaveReport *report = malloc(sizeof(*report));
    const KSaveSet *set = &g_pkg.save[index];
    KWatch watch = {save_progress, save_cancelled, NULL};
    int result = k_save_check(&g_state, set);
    if (result == K_OK)
        result = k_save_backup(g_state.env.sd_root, set, "20261130-120000", &watch, report);
    if (result == K_OK) {
        printf("SAVEBACKUP %s files=%d bytes=%llu\n", report->folder, report->count, (unsigned long long)report->bytes);
        for (int i = 0; i < report->count; i++) {
            char hex[65];
            k_hex(report->file[i].sha, 32, hex);
            printf("SAVEFILE %s %llu %s\n", report->file[i].path, (unsigned long long)report->file[i].size, hex);
        }
    }
    free(report);
    return result;
}

static int backup_command(const char *cmd, const char *group, const char *name)
{
    KBackup *items = NULL;
    size_t count = 0;
    if (k_backup_list(g_state.env.sd_root, &g_pkg, &items, &count) != K_OK)
        return K_ERR;
    int result = K_OK;
    if (!strcmp(cmd, "backups")) {
        for (size_t i = 0; i < count; i++)
            printf("BACKUP %s %s%s\n", *items[i].set ? items[i].set : "patch", items[i].name,
                   items[i].deleting ? ".deleting" : "");
    } else {
        result = K_ERR;
        k_set_error("선택한 백업이 없습니다");
        for (size_t i = 0; i < count; i++) {
            KBackup *item = &items[i];
            char match[K_BACKUP_NAME + 12];
            snprintf(match, sizeof(match), "%s%s", item->name, item->deleting ? ".deleting" : "");
            if (strcmp(group, *item->set ? item->set : "patch") || strcmp(name, match))
                continue;
            if (!strcmp(cmd, "backup-delete")) {
                result = k_backup_delete(g_state.env.sd_root, item);
            } else {
                KBackup copied;
                KWatch watch = {save_progress, save_cancelled, NULL};
                result = k_backup_copy(g_state.env.sd_root, item, "20261130-120000", &watch, &copied);
                if (result == K_OK)
                    printf("BACKUP_COPY %s\n", copied.name);
            }
            break;
        }
    }
    free(items);
    return result;
}

static struct {
    FILE *file;
    char media;
    u64 tid;
    char temp[K_PATH_MAX];
} g_sink;

static int sink_begin(void *ctx, char media, u64 tid)
{
    (void)ctx;
    if (k_installed_refuse(K_LIMIT_INSTALL) != K_OK)
        return K_ERR;
    plat_delete_title(media, tid);          // 본체 쪽과 같은 순서: 있던 것을 지우고 설치한다
    g_sink.media = media;
    g_sink.tid = tid;
    db_path(media, tid, "part", g_sink.temp);
    if (k_mkdirs_for(g_sink.temp) != K_OK)
        return K_ERR;
    g_sink.file = fopen(g_sink.temp, "wb");
    if (!g_sink.file) {
        k_set_error("설치 창구를 열 수 없습니다");
        return K_ERR;
    }
    return K_OK;
}

static int sink_write(void *ctx, const void *data, u32 size)
{
    (void)ctx;
    if (fwrite(data, 1, size, g_sink.file) != size) {
        k_set_error("설치 창구에 쓰지 못했습니다");
        return K_ERR;
    }
    return K_OK;
}

static void sink_cancel(void *ctx)
{
    (void)ctx;
    if (g_sink.file)
        fclose(g_sink.file);
    g_sink.file = NULL;
    remove(g_sink.temp);
}

static int sink_finish(void *ctx)
{
    (void)ctx;
    fclose(g_sink.file);
    g_sink.file = NULL;
    u64 tid, size;
    u16 version;
    char path[K_PATH_MAX], text[16];
    if (k_cia_probe(g_sink.temp, &tid, &version, &size) != K_OK || tid != g_sink.tid) {
        remove(g_sink.temp);
        k_set_error("설치한 CIA가 올바르지 않습니다");
        return K_ERR;
    }
    if ((int)version == g_fail_version) {
        remove(g_sink.temp);
        k_set_error("설치를 마치지 못했습니다(시험).");
        return K_ERR;
    }
    snprintf(path, sizeof(path), "%s/tickets/%016llX.none", g_titledb, (unsigned long long)tid);
    remove(path);                           // 설치하면 이 본체에 티켓이 생긴다
    db_path(g_sink.media, tid, "size", path);
    remove(path);                           // 설치한 크기는 이제 이 CIA 머리의 값이다
    db_path(g_sink.media, tid, "cia", path);
    if (k_move(g_sink.temp, path) != K_OK)
        return K_ERR;
    db_path(g_sink.media, tid, "ver", path);
    snprintf(text, sizeof(text), "%u", version);
    return k_write_file(path, text, strlen(text));
}

const KSink plat_sink = {sink_begin, sink_write, sink_finish, sink_cancel, NULL};

static void log_line(const char *line)
{
    printf("LOG %s\n", line);
}

static const char *status_name(KStatus status)
{
    return status == K_ST_ON ? "on" : status == K_ST_OFF ? "off" : status == K_ST_PARTIAL ? "partial" : "blocked";
}

static void print_status(void)
{
    const KPackage *pkg = &g_pkg;
    for (int i = 0; i < pkg->feature_count; i++) {
        const KFeatState *st = &g_state.feat[i];
        printf("F %s %s enabled=%d repair=%d titles=%d/%d hazards=%u reason=%s\n", pkg->feature[i].id, status_name(st->status),
               st->enabled, st->repair, st->titles_ok, st->titles_total, st->hazards, st->reason);
    }
    for (int i = 0; i < pkg->module_count; i++) {
        const KModState *ms = &g_state.mod[i];
        printf("M %s wanted=%u present=%u code=%d recorded=%d intact=%d base=%d foreign=%d files=%d/%d missing=%d stale=%d other=%d hazards=%u\n",
               pkg->module[i].name, ms->frags_wanted, ms->frags_present, ms->code_exists, ms->code_recorded, ms->code_intact,
               ms->base_exists, ms->foreign_bytes, ms->files_ok, ms->files_total, ms->files_missing, ms->files_stale,
               ms->files_foreign, ms->hazards);
    }
    for (int i = 0; i < pkg->cia_count; i++) {
        const KCiaState *st = &g_state.cia[i];
        printf("A %s %s install=%d rollback=%d held=%d reason=%s\n", pkg->cia[i].id, status_name(st->status), st->can_install,
               st->can_rollback, st->held, st->reason);
    }
    for (int i = 0; i < pkg->other_count; i++)
        printf("O %s %d\n", pkg->other[i].path, g_state.other_present[i]);
    for (int i = 0; i < pkg->companion_count; i++) {
        KCompanionState cs;
        k_companion_check(g_state.env.sd_root, &pkg->companion[i], &cs);
        static const char *const NAME[] = {"missing", "other", "ok"};
        printf("Z %s %s size=%llu path=%s reason=%s\n", pkg->companion[i].id, NAME[cs.status], (unsigned long long)cs.size, cs.path, cs.reason);
    }
    for (int i = 0; i < pkg->save_count; i++)
        printf("Y %s %016llX %08X %08X\n", pkg->save[i].id, (unsigned long long)pkg->save[i].title, (unsigned)pkg->save[i].system_save,
               (unsigned)pkg->save[i].extdata);
    if (g_luma) {
        char text[16];
        k_luma_version_text(g_luma, text, sizeof(text));
        printf("LUMA %s tested=%d known=%d\n", text, k_luma_tested(pkg, g_luma), pkg->luma_tested_count);
    }
    printf("IPS checked=%d bad=%d\n", g_state.ips.checked, g_state.ips.count);
    for (int i = 0; i < g_state.ips.count && i < K_MAX_IPS_ISSUES; i++)
        printf("IPSBAD %s %s\n", g_state.ips.issue[i].path, g_state.ips.issue[i].reason);
}

static int find_feature(const char *id)
{
    for (int i = 0; i < g_pkg.feature_count; i++)
        if (!strcmp(g_pkg.feature[i].id, id))
            return i;
    return -1;
}

static int find_cia(const char *id)
{
    for (int i = 0; i < g_pkg.cia_count; i++)
        if (!strcmp(g_pkg.cia[i].id, id))
            return i;
    return -1;
}

static int find_module(const char *name)
{
    for (int i = 0; i < g_pkg.module_count; i++)
        if (!strcmp(g_pkg.module[i].name, name))
            return i;
    return -1;
}

static int fail(const char *what)
{
    printf("ERR %s: %s\n", what, k_error());
    return 1;
}

static int unit_command(int argc, char **argv)
{
    if (!strcmp(argv[0], "sha") && argc == 2) {
        u8 sha[32];
        char hex[65];
        u64 size;
        if (k_sha_file(argv[1], sha, &size) != K_OK)
            return fail("sha");
        k_hex(sha, 32, hex);
        printf("%s %llu\n", hex, (unsigned long long)size);
        return 0;
    }
    if (!strcmp(argv[0], "ips-merge") && argc == 4) {
        KIps a, b;
        u8 *data;
        size_t size;
        u32 where = 0;
        if (k_ips_load(argv[1], &a) != K_OK || k_ips_load(argv[2], &b) != K_OK)
            return fail("load");
        if (k_ips_merge(&a, &b, &where) != K_OK) {
            printf("CONFLICT %u\n", (unsigned)where);
            k_ips_free(&a);
            k_ips_free(&b);
            return 2;
        }
        if (k_ips_serialize(&a, &data, &size) != K_OK || k_write_file(argv[3], data, size) != K_OK)
            return fail("write");
        printf("contains=%d bytes=%zu\n", k_ips_contains(&a, &b), a.n);
        free(data);
        k_ips_free(&a);
        k_ips_free(&b);
        return 0;
    }
    if (!strcmp(argv[0], "ips-rewrite") && argc == 3) {
        KIps a;
        u8 *data;
        size_t size;
        if (k_ips_load(argv[1], &a) != K_OK || k_ips_serialize(&a, &data, &size) != K_OK ||
            k_write_file(argv[2], data, size) != K_OK)
            return fail("ips-rewrite");
        free(data);
        k_ips_free(&a);
        return 0;
    }
    if (!strcmp(argv[0], "ips-luma") && argc == 2) {
        u8 *data;
        size_t size;
        if (k_read_file(argv[1], &data, &size, 16 * 1024 * 1024) != K_OK)
            return fail("read");
        const char *why = k_ips_luma_check(data, size);
        printf("%s\n", why ? why : "OK");
        free(data);
        return 0;
    }
    if (!strcmp(argv[0], "manifest-rewrite") && argc == 3) {
        KManifest m;
        if (k_manifest_load(argv[1], &m) != K_OK || k_manifest_save(argv[2], &m) != K_OK)
            return fail("manifest");
        printf("entries=%d fragments=%d has=%d\n", m.count, m.fragment_count, m.has_fragments);
        k_manifest_free(&m);
        return 0;
    }
    return -1;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (argc >= 2) {
        int unit = unit_command(argc - 1, argv + 1);
        if (unit >= 0)
            return unit;
    }
    if (argc < 5) {
        fprintf(stderr, "usage: host <sd> <pkg> <titledb> [options] <command> [args]\n");
        return 64;
    }
    bool deep = false;
    snprintf(g_state.env.sd_root, K_PATH_MAX, "%s", argv[1]);
    snprintf(g_state.env.backup_dir, K_PATH_MAX, "%s/k3ee/backup/test", argv[1]);
    snprintf(g_titledb, sizeof(g_titledb), "%s", argv[3]);
    g_state.is_new3ds = true;
    g_state.region_ok = true;
    k_cdn_default(&g_state.cdn);
    snprintf(g_state.cdn.host, sizeof(g_state.cdn.host), "127.0.0.1");
    g_state.cdn.port = 1;                              // 시험에서는 --cdn을 주지 않으면 어디에도 붙지 않는다
    int arg = 4;
    for (; arg < argc && !strncmp(argv[arg], "--", 2); arg++) {
        if (!strcmp(argv[arg], "--force"))
            g_state.env.force = true;
        else if (!strcmp(argv[arg], "--deep"))
            deep = true;
        else if (!strcmp(argv[arg], "--new3ds") && arg + 1 < argc)
            g_state.is_new3ds = atoi(argv[++arg]) != 0;
        else if (!strcmp(argv[arg], "--region") && arg + 1 < argc)
            g_state.region_ok = atoi(argv[++arg]) != 0;
        else if (!strcmp(argv[arg], "--cdn") && arg + 1 < argc) {
            char *colon = strchr(argv[++arg], ':');
            if (!colon)
                return 64;
            *colon = 0;
            snprintf(g_state.cdn.host, sizeof(g_state.cdn.host), "%s", argv[arg]);
            g_state.cdn.port = atoi(colon + 1);
        } else if (!strcmp(argv[arg], "--luma") && arg + 1 < argc) {
            unsigned major, minor, build;
            if (sscanf(argv[++arg], "%u.%u.%u", &major, &minor, &build) != 3)
                return 64;
            g_luma = K_LUMA_VERSION(major, minor, build);
        } else if (!strcmp(argv[arg], "--deny") && arg + 1 < argc)
            snprintf(g_deny, sizeof(g_deny), "%s", argv[++arg]);
        else if (!strcmp(argv[arg], "--fail-read") && arg + 1 < argc)
            g_fail_read = atoi(argv[++arg]);
        else if (!strcmp(argv[arg], "--fail-install-version") && arg + 1 < argc)
            g_fail_version = atoi(argv[++arg]);
        else if (!strcmp(argv[arg], "--installed"))
            k_set_installed(true);
        else if (!strcmp(argv[arg], "--cancel-after") && arg + 1 < argc)
            g_cancel_after = atoll(argv[++arg]);
        else if (!strcmp(argv[arg], "--sd-free") && arg + 1 < argc)
            g_sd_free = atoll(argv[++arg]);
        else if (!strcmp(argv[arg], "--running") && arg + 1 < argc)
            g_running = strtoull(argv[++arg], NULL, 16);
        else
            return 64;
    }
    if (arg >= argc)
        return 64;
    k_set_log(log_line);
    if (k_pkg_load(argv[2], &g_pkg) != K_OK)
        return fail("pkg");
    g_state.pkg = &g_pkg;
    if (k_scan(&g_state, deep) != K_OK)
        return fail("scan");

    const char *cmd = argv[arg];
    const char *param = arg + 1 < argc ? argv[arg + 1] : "";
    bool extra = arg + 2 < argc;
    int conflicts = 0, result = K_OK;
    if (!strcmp(cmd, "status")) {
        result = K_OK;
    } else if (!strcmp(cmd, "enable") && find_feature(param) >= 0) {
        result = k_feature_enable(&g_state, find_feature(param), NULL, &conflicts);
    } else if (!strcmp(cmd, "disable") && find_feature(param) >= 0) {
        result = k_feature_disable(&g_state, find_feature(param), extra, &conflicts);
    } else if (!strcmp(cmd, "recommended")) {
        result = k_install_recommended(&g_state, NULL, &conflicts);
    } else if (!strcmp(cmd, "repair")) {
        result = k_repair(&g_state, NULL, &conflicts);
    } else if (!strcmp(cmd, "remove-all")) {
        result = k_remove_all(&g_state, arg + 1 < argc, &conflicts);
    } else if (!strcmp(cmd, "cia") && find_cia(param) >= 0) {
        result = k_cia_install(&g_state, find_cia(param), extra, NULL);
    } else if (!strcmp(cmd, "aside") && find_cia(param) >= 0) {
        result = k_stale_set_aside(&g_state, find_cia(param));
    } else if (!strcmp(cmd, "prepare-cia") && *param) {
        KWatch watch = {save_progress, save_cancelled, NULL};
        result = k_prepare_cia(param, (u64)g_sd_free, &watch);
    } else if (!strcmp(cmd, "clear-hazards") && find_module(param) >= 0) {
        result = k_module_clear_hazards(&g_state, find_module(param));
    } else if (!strcmp(cmd, "savebackup") && find_save(param) >= 0) {
        result = save_backup_command(find_save(param));
    } else if (!strcmp(cmd, "backups") ||
               (extra && (!strcmp(cmd, "backup-copy") || !strcmp(cmd, "backup-delete")))) {
        result = backup_command(cmd, param, extra ? argv[arg + 2] : "");
    } else {
        fprintf(stderr, "unknown command\n");
        return 64;
    }
    if (result != K_OK)
        printf("ERR %s\n", k_error());
    printf("CONFLICTS %d\n", conflicts);
    print_status();
    k_pkg_free(&g_pkg);
    return result == K_OK ? 0 : 1;
}
