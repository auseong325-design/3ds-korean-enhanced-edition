// 세이브 백업(savebak.h).
#include "savebak.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "luma.h"
#include "sha256.h"

typedef struct {
    void *archive;
    const char *prefix;         // "system" / "extdata"
    char dir[K_PATH_MAX];       // 지금 훑는 아카이브 안 폴더("/" 또는 "/user")
    KSaveReport *report;
    bool overflow;
    int error;
} Walk;

static void walk_dir(Walk *w, const char *dir);

static void walk_entry(void *ctx, const char *name, bool is_dir)
{
    Walk *w = ctx;
    if (w->error)
        return;
    char path[K_PATH_MAX];
    snprintf(path, sizeof(path), "%s%s%s", w->dir, strcmp(w->dir, "/") ? "/" : "", name);
    if (is_dir) {
        char saved[K_PATH_MAX];
        snprintf(saved, sizeof(saved), "%s", w->dir);
        walk_dir(w, path);
        snprintf(w->dir, sizeof(w->dir), "%s", saved);
        return;
    }
    if (w->report->count >= K_SAVE_MAX_FILES) {
        w->overflow = true;
        return;
    }
    KSaveFile *f = &w->report->file[w->report->count++];
    memset(f, 0, sizeof(*f));
    snprintf(f->path, sizeof(f->path), "%s%s", w->prefix, path);      // system/meet.dat (path는 "/"로 시작)
}

static void walk_dir(Walk *w, const char *dir)
{
    snprintf(w->dir, sizeof(w->dir), "%s", dir);
    if (plat_save_list(w->archive, dir, walk_entry, w) != K_OK)
        w->error = 1;
}

typedef struct {
    FILE *out;
    KSha256 sha;
    u64 size;
    const KWatch *watch;
    u64 done, total;            // 진행 표시(모든 파일 합)
} Sink;

static bool cancelled(const KWatch *watch)
{
    return watch && watch->cancelled && watch->cancelled(watch->ctx);
}

static int sink_write(void *ctx, const u8 *data, size_t size)
{
    Sink *s = ctx;
    k_sha256_update(&s->sha, data, size);
    s->size += size;
    if (fwrite(data, 1, size, s->out) != size) {
        k_set_error("SD 카드에 쓰지 못했습니다(빈 공간·카드 상태를 확인하십시오)");
        return K_ERR;
    }
    s->done += size;
    if (s->watch && s->watch->progress)
        s->watch->progress(s->watch->ctx, s->done, s->total);
    if (cancelled(s->watch)) {
        k_set_error("멈췄습니다");
        return K_CANCELLED;
    }
    return K_OK;
}

typedef struct {
    KSha256 sha;
    u64 size;
} Measure;

static int measure(void *ctx, const u8 *data, size_t size)
{
    Measure *m = ctx;
    k_sha256_update(&m->sha, data, size);
    m->size += size;
    return K_OK;
}

// 아카이브 하나를 훑어 보고서에 파일을 더한다(크기·SHA-256은 아직 0)
static int list_archive(KSaveKind kind, u32 id, KSaveReport *report, void **archive)
{
    if (plat_save_open(kind, id, archive) != K_OK)
        return K_ERR;
    Walk w = {*archive, kind == K_SAVE_SYSTEM ? "system" : "extdata", "/", report, false, 0};
    walk_dir(&w, "/");
    if (w.error)
        return K_ERR;
    if (w.overflow) {
        k_set_error("세이브 파일이 너무 많습니다(%d개 넘음)", K_SAVE_MAX_FILES);
        return K_ERR;
    }
    return K_OK;
}

static const char *inner_path(const KSaveFile *f)
{
    return strchr(f->path, '/');            // "system/meet.dat" → "/meet.dat"
}

static int copy_one(void *archive, KSaveFile *f, const char *folder, const KWatch *watch, u64 *done, u64 total)
{
    char dst[K_PATH_MAX];
    k_join(dst, folder, f->path);
    if (k_mkdirs_for(dst) != K_OK)
        return K_ERR;
    Sink sink;
    memset(&sink, 0, sizeof(sink));
    sink.out = fopen(dst, "wb");
    sink.watch = watch;
    sink.done = *done;
    sink.total = total;
    if (!sink.out) {
        k_set_error("백업 파일을 만들 수 없습니다: %s", dst);
        return K_ERR;
    }
    k_sha256_init(&sink.sha);
    int result = plat_save_read(archive, inner_path(f), sink_write, &sink);
    if (fclose(sink.out) != 0 && result == K_OK) {
        k_set_error("SD 카드에 쓰지 못했습니다: %s", dst);
        result = K_ERR;
    }
    if (result != K_OK)
        return cancelled(watch) ? K_CANCELLED : K_ERR;
    *done = sink.done;
    k_sha256_final(&sink.sha, f->sha);
    f->size = sink.size;
    // 다시 읽기: SD에 쓴 것이 원본에서 읽은 바이트와 같은가
    u8 written[32];
    u64 written_size = 0;
    if (k_sha_file(dst, written, &written_size) != K_OK || written_size != f->size || memcmp(written, f->sha, 32)) {
        k_set_error("백업한 파일을 다시 읽어 보니 원본과 다릅니다: %s", f->path);
        return K_ERR;
    }
    // 원본도 한 번 더 읽어 같은지 본다(읽는 사이 바뀌었으면 실패로 둔다)
    Measure again;
    k_sha256_init(&again.sha);
    again.size = 0;
    u8 again_sha[32];
    if (plat_save_read(archive, inner_path(f), measure, &again) != K_OK)
        return K_ERR;
    k_sha256_final(&again.sha, again_sha);
    if (again.size != f->size || memcmp(again_sha, f->sha, 32)) {
        k_set_error("원본 세이브가 읽는 사이 바뀌었습니다(게임을 끈 상태에서 다시 하십시오): %s", f->path);
        return K_ERR;
    }
    return K_OK;
}

static int write_manifest(const char *folder, const KSaveSet *set, const char *stamp, const KSaveReport *r)
{
    size_t cap = 512 + (size_t)r->count * (K_PATH_MAX + 96);
    char *text = malloc(cap);
    if (!text) {
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    int n = snprintf(text, cap,
                     "# k3ee 세이브 백업(읽기만 한 원본의 사본). 복원은 이 앱이 하지 않는다.\n"
                     "set %s\ntitle %016llX\nsystem_save %08X\nextdata %08X\nstamp %s\nfiles %d\nbytes %llu\n",
                     set->id, (unsigned long long)set->title, (unsigned)set->system_save, (unsigned)set->extdata, stamp,
                     r->count, (unsigned long long)r->bytes);
    for (int i = 0; i < r->count && n > 0 && (size_t)n < cap; i++) {
        char sha[65];
        k_hex(r->file[i].sha, 32, sha);
        n += snprintf(text + n, cap - (size_t)n, "file %s %llu %s\n", r->file[i].path, (unsigned long long)r->file[i].size, sha);
    }
    char path[K_PATH_MAX];
    k_join(path, folder, "manifest.txt");
    int result = (n > 0 && (size_t)n < cap) ? k_write_file(path, text, (size_t)n) : K_ERR;
    free(text);
    return result;
}

int k_save_check(const KState *state, const KSaveSet *set)
{
    u16 version;
    if (!state->region_ok) {
        k_set_error("한국판 본체가 아닙니다. 이 세이브 백업은 한국판 ｢%s｣ 기준입니다", set->label);
        return K_ERR;
    }
    if (!plat_title_version('N', set->title, &version)) {
        k_set_error("본체에 타이틀 %016llX이 없습니다", (unsigned long long)set->title);
        return K_ERR;
    }
    if (plat_title_running(set->title)) {
        k_set_error("그 소프트가 실행 중입니다. HOME 메뉴에서 소프트를 닫은 뒤 다시 하십시오");
        return K_ERR;
    }
    return K_OK;
}

int k_save_backup(const char *sd_root, const KSaveSet *set, const char *stamp, const KWatch *watch, KSaveReport *report)
{
    memset(report, 0, sizeof(*report));
    for (const char *c = set->id; *c; c++)     // 폴더 이름으로 쓰므로 영숫자·-·_만
        if (!((*c >= 'a' && *c <= 'z') || (*c >= '0' && *c <= '9') || *c == '-' || *c == '_')) {
            k_set_error("세이브 백업 이름이 잘못되었습니다: %s", set->id);
            return K_ERR;
        }
    void *system = NULL, *extdata = NULL;
    int result = K_ERR;
    char base[K_PATH_MAX], final_dir[K_PATH_MAX], partial[K_PATH_MAX];
    bool made_partial = false;
    int system_count = 0;

    if (set->system_save) {
        if (list_archive(K_SAVE_SYSTEM, set->system_save, report, &system) != K_OK)
            goto done;
        system_count = report->count;
    }
    if (set->extdata && list_archive(K_SAVE_EXTDATA, set->extdata, report, &extdata) != K_OK)
        goto done;
    if (report->count == 0) {
        k_set_error("백업할 세이브 파일이 없습니다");
        goto done;
    }
    // 크기를 먼저 재서 빈 공간을 본다(쓰기 전에 멈춘다)
    for (int i = 0; i < report->count; i++) {
        Measure m;
        k_sha256_init(&m.sha);
        m.size = 0;
        if (plat_save_read(i < system_count ? system : extdata, inner_path(&report->file[i]), measure, &m) != K_OK)
            goto done;
        report->bytes += m.size;
    }
    if (plat_sd_ready(report->bytes + 64 * 1024) != K_OK)
        goto done;

    // 새 폴더 이름: 같은 이름(완성본이든 남은 .partial이든)이 있으면 -2, -3 … 으로 피한다
    snprintf(base, sizeof(base), "%s/k3ee/save-backup/%s", sd_root, set->id);
    for (int n = 1; n < 1000; n++) {
        if (n == 1)
            snprintf(final_dir, sizeof(final_dir), "%s/%s", base, stamp);
        else
            snprintf(final_dir, sizeof(final_dir), "%s/%s-%d", base, stamp, n);
        snprintf(partial, sizeof(partial), "%s.partial", final_dir);
        if (!k_exists(final_dir) && !k_exists(partial))
            break;
        final_dir[0] = 0;
    }
    if (!final_dir[0]) {
        k_set_error("백업 폴더 이름을 정하지 못했습니다");
        goto done;
    }
    if (k_mkdirs(partial) != K_OK)
        goto done;
    made_partial = true;
    u64 done_bytes = 0;
    for (int i = 0; i < report->count; i++) {
        int copied = cancelled(watch) ? K_CANCELLED : copy_one(i < system_count ? system : extdata, &report->file[i], partial, watch,
                                                               &done_bytes, report->bytes);
        if (copied != K_OK) {
            if (copied == K_CANCELLED) {
                k_set_error("멈췄습니다. 만들던 백업 폴더는 지웠고 이전 백업은 그대로입니다");
                result = K_CANCELLED;
            }
            goto done;
        }
        k_log("백업: %s (%llu바이트)", report->file[i].path, (unsigned long long)report->file[i].size);
    }
    u64 total = 0;
    for (int i = 0; i < report->count; i++)
        total += report->file[i].size;
    if (total != report->bytes) {
        k_set_error("원본 세이브 크기가 읽는 사이 바뀌었습니다(게임을 끈 상태에서 다시 하십시오)");
        goto done;
    }
    if (write_manifest(partial, set, stamp, report) != K_OK)
        goto done;
    if (rename(partial, final_dir) != 0) {      // 폴더 이름 바꾸기(sdmc는 같은 카드 안이라 복사 없이 된다)
        k_set_error("백업 폴더 이름을 바꾸지 못했습니다: %s", final_dir);
        goto done;
    }
    made_partial = false;
    snprintf(report->folder, sizeof(report->folder), "%s", final_dir);
    result = K_OK;
done:
    if (made_partial)
        k_remove_tree(partial);                 // 이번에 만든 것만 지운다
    if (system)
        plat_save_close(system);
    if (extdata)
        plat_save_close(extdata);
    return result;
}
