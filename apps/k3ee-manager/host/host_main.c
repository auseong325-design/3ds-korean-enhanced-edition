// 관리 앱 핵심 로직(source/core)을 PC에서 돌려 보는 시험용 실행 파일. tests/test_manager_core.py가 WSL의 gcc로 빌드해 쓴다.
// 본체의 타이틀 목록(AM)은 폴더로 흉내 낸다: <titledb>/<N|S>/<TID>.ver(버전 숫자), 설치한 CIA는 <titledb>/<N|S>/<TID>.cia.
//
//   host <SD 폴더> <패키지 폴더> <titledb 폴더> [--new3ds 0|1] [--region 0|1] [--force] [--deep] [--cdn 호스트:포트]
//        [--luma 13.5.0] <명령> [인자…]
//   명령: status | enable <기능> | disable <기능> [titles] | recommended | repair | remove-all [titles]
//         | cia <CIA 기능> [rollback] | aside <CIA 기능> | clear-hazards <모듈>
//         | ips-merge <a> <b> <out> | ips-rewrite <in> <out> | sha <파일> | manifest-rewrite <in> <out> | ips-luma <파일>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../source/core/feature.h"
#include "../source/core/ips.h"
#include "../source/core/manifest.h"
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

int plat_delete_title(char media, u64 tid)
{
    char path[K_PATH_MAX];
    db_path(media, tid, "ver", path);
    if (k_remove_file(path) != K_OK)
        return K_ERR;
    db_path(media, tid, "cia", path);
    return k_remove_file(path);
}

int plat_install_ready(char media, u64 bytes)
{
    (void)media;
    (void)bytes;
    return K_OK;
}

int plat_net_ready(void)
{
    return K_OK;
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
        printf("A %s %s install=%d rollback=%d reason=%s\n", pkg->cia[i].id, status_name(st->status), st->can_install,
               st->can_rollback, st->reason);
    }
    for (int i = 0; i < pkg->other_count; i++)
        printf("O %s %d\n", pkg->other[i].path, g_state.other_present[i]);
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
        } else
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
    } else if (!strcmp(cmd, "clear-hazards") && find_module(param) >= 0) {
        result = k_module_clear_hazards(&g_state, find_module(param));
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
