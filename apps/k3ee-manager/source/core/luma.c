#include "luma.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include "ips.h"
#include "manifest.h"
#include "sha256.h"
#include "util.h"

static KLogFn g_log;
static KTickFn g_tick;

void k_set_log(KLogFn fn)
{
    g_log = fn;
}

void k_set_tick(KTickFn fn)
{
    g_tick = fn;
}

void k_tick(const char *what, int done, int total)
{
    if (g_tick)
        g_tick(what, done, total);
}

void k_log(const char *fmt, ...)
{
    if (!g_log)
        return;
    char line[256];
    va_list args;
    va_start(args, fmt);
    vsnprintf(line, sizeof(line), fmt, args);
    va_end(args);
    g_log(line);
}

void k_title_dir(const KEnv *env, u64 luma_tid, char *out)
{
    snprintf(out, K_PATH_MAX, "%s/luma/titles/%016llX", env->sd_root, (unsigned long long)luma_tid);
}

static void module_dir(const KEnv *env, const KModule *m, char *out)
{
    if (m->sysmodule)
        snprintf(out, K_PATH_MAX, "%s/luma/sysmodules", env->sd_root);
    else
        k_title_dir(env, m->luma_tid, out);
}

static void module_file(const KModule *m, const char *dir, const char *name, char *out)
{
    if (!m->sysmodule)
        k_join(out, dir, name);
    else if (!strcmp(name, K_MANIFEST_NAME))
        snprintf(out, K_PATH_MAX, "%s/.k3ee-%016llX.json", dir, (unsigned long long)m->luma_tid);
    else
        snprintf(out, K_PATH_MAX, "%s/%016llX%s", dir, (unsigned long long)m->luma_tid, name + 4);
}

static void titles_root(const KEnv *env, char *out)
{
    snprintf(out, K_PATH_MAX, "%s/luma/titles", env->sd_root);
}

static long file_size(const char *path)
{
    struct stat st;
    if (stat(path, &st) != 0 || S_ISDIR(st.st_mode))
        return -1;
    return (long)st.st_size;
}

static void free_frags(KIps *frag, int count)
{
    for (int i = 0; i < count; i++)
        k_ips_free(&frag[i]);
}

// 패키지의 코드 조각을 모두 읽는다. 색인의 해시와 다르면 패키지가 손상된 것이다.
static int load_frags(const KPackage *pkg, const KModule *m, KIps *frag)
{
    char path[K_PATH_MAX];
    memset(frag, 0, sizeof(KIps) * K_MAX_FRAGS);
    for (int k = 0; k < m->frag_count; k++) {
        u8 *data, sha[32];
        size_t size;
        k_pkg_frag_path(pkg, m, k, path);
        if (k_read_file(path, &data, &size, 1024 * 1024) != K_OK) {
            free_frags(frag, k);
            return K_ERR;
        }
        k_sha256(data, size, sha);
        int result = K_ERR;
        if (size != m->frag[k].size || memcmp(sha, m->frag[k].sha, 32))
            k_set_error("패키지가 손상됐습니다(%s의 %s 조각)", m->name, m->frag[k].name);
        else
            result = k_ips_parse(data, size, &frag[k]);
        free(data);
        if (result != K_OK) {
            free_frags(frag, k);
            return K_ERR;
        }
    }
    return K_OK;
}

static int union_frags(const KIps *frag, int count, u32 mask, KIps *out)
{
    memset(out, 0, sizeof(*out));
    for (int k = 0; k < count; k++) {
        if (!(mask >> k & 1))
            continue;
        if (k_ips_merge(out, &frag[k], NULL) != K_OK) {     // 조각끼리는 빌드 때 겹치지 않음을 확인했다
            k_ips_free(out);
            return K_ERR;
        }
    }
    return K_OK;
}

static int copy_ips(const KIps *src, KIps *dst)
{
    memset(dst, 0, sizeof(*dst));
    return k_ips_merge(dst, src, NULL);
}

static u32 recorded_frags(const KModule *m, const KManifest *man)
{
    u32 mask = 0;
    for (int i = 0; i < man->fragment_count; i++)
        for (int k = 0; k < m->frag_count; k++)
            if (!strcmp(man->fragment[i], m->frag[k].name))
                mask |= 1u << k;
    return mask;
}

static bool locale_matches(const KModule *m, const char *path)
{
    u8 *data;
    size_t size;
    if (!m->compatible_locale[0] || k_read_file(path, &data, &size, 8) != K_OK)
        return false;
    bool ending = size == 6 || (size == 7 && data[6] == '\n') ||
                  (size == 8 && data[6] == '\r' && data[7] == '\n');
    bool matches = ending && !memcmp(data, m->compatible_locale, 6);
    free(data);
    return matches;
}

static u32 scan_hazards(const KModule *m, const char *dir)
{
    if (m->sysmodule) {
        char path[K_PATH_MAX];
        module_file(m, dir, "code.cxi", path);
        if (k_exists(path))
            return K_HAZ_CODEBIN;
        module_file(m, dir, "code.bps", path);
        if (k_exists(path))
            return K_HAZ_BPS;
        module_file(m, dir, "code.ups", path);
        return k_exists(path) ? K_HAZ_BPS : 0;
    }
    static const struct {
        const char *name;
        u32 bit;
    } table[] = {
        {"code.bps", K_HAZ_BPS}, {"code.ups", K_HAZ_BPS}, {"code.bin", K_HAZ_CODEBIN},
        {"exheader.bin", K_HAZ_CODEBIN},
    };
    u32 hazards = 0;
    char path[K_PATH_MAX];
    for (size_t i = 0; i < sizeof(table) / sizeof(table[0]); i++) {
        k_join(path, dir, table[i].name);
        if (k_exists(path))
            hazards |= table[i].bit;
    }
    k_join(path, dir, "locale.txt");
    if (k_exists(path) && !locale_matches(m, path))
        hazards |= K_HAZ_LOCALE;
    k_join(path, dir, "romfs");
    if (m->file_count == 0 && k_is_dir(path))
        hazards |= K_HAZ_ROMFS;
    return hazards;
}

int k_module_scan(const KEnv *env, const KPackage *pkg, int module, bool deep, KModState *out)
{
    const KModule *m = &pkg->module[module];
    char dir[K_PATH_MAX], path[K_PATH_MAX];
    memset(out, 0, sizeof(*out));
    module_dir(env, m, dir);
    out->files_total = m->file_count;
    if (!k_is_dir(dir)) {               // 폴더가 없으면 파일마다 물어볼 것 없이 모두 없는 것이다
        out->files_missing = m->file_count;
        return K_OK;
    }

    KManifest man;
    module_file(m, dir, K_MANIFEST_NAME, path);
    if (k_manifest_load(path, &man) != K_OK) {
        out->manifest_bad = true;
        memset(&man, 0, sizeof(man));
    }

    module_file(m, dir, "code.ips" K_BASE_SUFFIX, path);
    out->base_exists = k_exists(path);
    out->foreign_bytes = out->base_exists;
    const char *recorded = k_manifest_get(&man, "code.ips");
    out->code_recorded = recorded != NULL;
    module_file(m, dir, "code.ips", path);
    out->code_exists = file_size(path) >= 0;

    int result = K_OK;
    if (m->frag_count) {
        KIps frag[K_MAX_FRAGS], all, current;
        if (load_frags(pkg, m, frag) != K_OK) {
            k_manifest_free(&man);
            return K_ERR;
        }
        if (out->code_exists) {
            u8 *data, sha[32];
            size_t size;
            char hex[65];
            if (k_read_file(path, &data, &size, 4 * 1024 * 1024) == K_OK) {
                k_sha256(data, size, sha);
                k_hex(sha, 32, hex);
                out->code_intact = recorded && !strcmp(hex, recorded);
                if (k_ips_parse(data, size, &current) == K_OK) {
                    for (int k = 0; k < m->frag_count; k++)
                        if (k_ips_contains(&current, &frag[k]))
                            out->frags_present |= 1u << k;
                    if (union_frags(frag, m->frag_count, (1u << m->frag_count) - 1, &all) == K_OK) {
                        k_ips_subtract(&current, &all);
                        // 우리가 쓴 그대로인 파일은 남의 바이트가 있어도 보관본으로 알 수 있다(예전 PC 빌드는 사이 바이트도 적었다)
                        if (current.n && !out->code_intact)
                            out->foreign_bytes = true;
                        k_ips_free(&all);
                    } else {
                        result = K_ERR;
                    }
                    k_ips_free(&current);
                } else {
                    out->code_unreadable = true;
                    out->foreign_bytes = true;
                }
                free(data);
            } else {
                out->code_unreadable = true;
            }
        }
        // 켜 둔 조각 = 적어 둔 것 ∪ 지금 들어 있는 것.
        // 적어 둔 것만 보면 PC 도구가 전체를 다시 올린 경우를 놓치고, 들어 있는 것만 보면 다른 프로젝트가 code.ips를
        // 덮어쓴 경우(다시 병합해야 함)와 패키지의 조각이 새로워진 경우를 놓친다.
        out->frags_wanted = out->frags_present | (man.has_fragments ? recorded_frags(m, &man) : 0);
        free_frags(frag, m->frag_count);
    }

    for (int i = 0; i < m->file_count && result == K_OK; i++) {
        const KFile *file = &m->file[i];
        k_join(path, dir, file->path);
        if (deep)
            k_tick(m->label, i, m->file_count);
        long size = file_size(path);
        if (size < 0) {
            out->files_missing++;
            continue;
        }
        const char *rec = k_manifest_get(&man, file->path);
        char want[65];
        k_hex(file->sha, 32, want);
        bool same;
        if (!deep && rec && !strcmp(rec, want) && (u32)size == file->size) {
            same = true;                      // 빠른 확인: 크기와 매니페스트 기록이 패키지와 같다
        } else {
            u8 sha[32];
            same = (u32)size == file->size && k_sha_file(path, sha, NULL) == K_OK && !memcmp(sha, file->sha, 32);
        }
        if (same)
            out->files_ok++;
        else if (rec)
            out->files_stale++;
        else
            out->files_foreign++;
    }
    for (int i = 0; i < man.count; i++)
        if (strcmp(man.entry[i].path, "code.ips"))
            out->files_recorded++;
    out->hazards = scan_hazards(m, dir);
    k_manifest_free(&man);
    return result;
}

static int backup_file(const KEnv *env, const KModule *m, const char *dir, const char *rel)
{
    char src[K_PATH_MAX], dst[K_PATH_MAX];
    module_file(m, dir, rel, src);
    if (!k_exists(src))
        return K_OK;
    if (m->sysmodule) {
        char backup[K_PATH_MAX];
        snprintf(backup, sizeof(backup), "%s/luma/sysmodules", env->backup_dir);
        module_file(m, backup, rel, dst);
    } else {
        snprintf(dst, sizeof(dst), "%s/luma/titles/%016llX/%s", env->backup_dir, (unsigned long long)m->luma_tid, rel);
    }
    if (k_exists(dst))
        return K_OK;
    if (k_copy_file(src, dst, NULL) != K_OK)
        return K_ERR;
    k_log("백업: %s/%s", m->name, rel);
    return K_OK;
}

// code.ips를 원하는 조각 구성으로 맞춘다. 충돌이면 아무것도 바꾸지 않고 *conflicts를 올린다.
static int apply_code(const KEnv *env, const KPackage *pkg, const KModule *m, const char *dir, u32 want,
                      KManifest *man, int *conflicts)
{
    char code_path[K_PATH_MAX], base_path[K_PATH_MAX];
    module_file(m, dir, "code.ips", code_path);
    module_file(m, dir, "code.ips" K_BASE_SUFFIX, base_path);

    KIps frag[K_MAX_FRAGS], all = {0}, wanted = {0}, foreign = {0}, current = {0};
    u8 *cur_data = NULL, *out_data = NULL;
    size_t cur_size = 0, out_size = 0;
    int result = K_ERR;
    if (load_frags(pkg, m, frag) != K_OK)
        return K_ERR;
    if (union_frags(frag, m->frag_count, (1u << m->frag_count) - 1, &all) != K_OK ||
        union_frags(frag, m->frag_count, want, &wanted) != K_OK)
        goto done;

    bool code_exists = file_size(code_path) >= 0;
    bool base_exists = file_size(base_path) >= 0;
    const char *recorded = k_manifest_get(man, "code.ips");
    bool intact = false;
    bool foreign_is_current = false;      // foreign이 지금의 code.ips 그대로다(뺀 바이트가 없다)
    bool foreign_is_base = false;         // foreign이 보관본 그대로다

    if (code_exists) {
        u8 sha[32];
        char hex[65];
        if (k_read_file(code_path, &cur_data, &cur_size, 4 * 1024 * 1024) != K_OK)
            goto done;
        k_sha256(cur_data, cur_size, sha);
        k_hex(sha, 32, hex);
        intact = recorded && !strcmp(hex, recorded);
        if (!intact) {
            if (k_ips_parse(cur_data, cur_size, &current) != K_OK) {
                // 읽을 수 없는 남의 파일: 건드리지 않는다
                k_log("충돌: %s의 code.ips를 읽을 수 없어 그대로 둡니다", m->name);
                ++*conflicts;
                result = K_OK;
                goto done;
            }
            if (copy_ips(&current, &foreign) != K_OK)
                goto done;
            k_ips_subtract(&foreign, &all);
            foreign_is_current = foreign.n == current.n;
        }
    }
    if ((intact || !code_exists || (foreign.n == 0 && !recorded)) && base_exists && !(recorded && !code_exists)) {
        // 우리 병합본이 그대로다(또는 기록이 사라졌다): 보관해 둔 남의 패치를 쓴다
        k_ips_free(&foreign);
        if (k_ips_load(base_path, &foreign) != K_OK) {
            k_log("충돌: %s의 보관본(code.ips%s)을 읽을 수 없어 그대로 둡니다", m->name, K_BASE_SUFFIX);
            ++*conflicts;
            result = K_OK;
            goto done;
        }
        foreign_is_current = false;
        foreign_is_base = true;
    }
    if (recorded && code_exists && !intact)
        k_log("%s: 다른 프로젝트가 code.ips를 바꿨습니다. 새 파일로 다시 병합합니다", m->name);
    if (recorded && !code_exists && base_exists)
        k_log("%s: 병합했던 code.ips가 지워졌습니다. 보관본을 치웁니다", m->name);

    if (want == 0) {
        // 끄기: 남의 패치만 남긴다
        if (foreign.n == 0) {
            if (code_exists && k_remove_file(code_path) != K_OK)
                goto done;
            if (code_exists)
                k_log("지움: %s/code.ips", m->name);
            if (base_exists && (backup_file(env, m, dir, "code.ips" K_BASE_SUFFIX) != K_OK || k_remove_file(base_path) != K_OK))
                goto done;
        } else if (foreign_is_base) {
            if (k_move(base_path, code_path) != K_OK)       // 보관해 둔 원래 파일을 바이트 그대로 되돌린다
                goto done;
            k_log("되돌림: %s/code.ips(보관해 둔 다른 프로젝트의 파일)", m->name);
        } else if (!foreign_is_current) {
            if (k_ips_serialize(&foreign, &out_data, &out_size) != K_OK || backup_file(env, m, dir, "code.ips") != K_OK ||
                k_write_file(code_path, out_data, out_size) != K_OK)
                goto done;
            k_log("씀: %s/code.ips(다른 프로젝트의 부분만)", m->name);
            if (base_exists && k_remove_file(base_path) != K_OK)
                goto done;
        } else if (base_exists && (backup_file(env, m, dir, "code.ips" K_BASE_SUFFIX) != K_OK || k_remove_file(base_path) != K_OK)) {
            goto done;                                       // code.ips는 이미 남의 것 그대로다. 낡은 보관본만 치운다
        }
        k_manifest_del(man, "code.ips");
        man->fragment_count = 0;
        result = K_OK;
        goto done;
    }

    // 켜기: 남의 패치 ∪ 원하는 조각
    KIps merged = {0};
    u32 where = 0;
    if (copy_ips(&foreign, &merged) != K_OK)
        goto done;
    if (k_ips_merge(&merged, &wanted, &where) != K_OK) {
        k_ips_free(&merged);
        k_log("충돌: %s의 code.ips - 다른 프로젝트의 패치와 같은 자리(0x%06X)를 다르게 고칩니다. 바꾸지 않았습니다",
              m->name, (unsigned)where);
        ++*conflicts;
        result = K_OK;
        goto done;
    }
    int serialized = k_ips_serialize(&merged, &out_data, &out_size);
    k_ips_free(&merged);
    if (serialized != K_OK)
        goto done;

    // 보관본을 먼저 맞춘다(중간에 꺼져도 남의 패치를 잃지 않게)
    if (foreign.n == 0) {
        if (base_exists && (backup_file(env, m, dir, "code.ips" K_BASE_SUFFIX) != K_OK || k_remove_file(base_path) != K_OK))
            goto done;
    } else if (!foreign_is_base) {
        if (base_exists && backup_file(env, m, dir, "code.ips" K_BASE_SUFFIX) != K_OK)
            goto done;
        if (foreign_is_current) {
            if (k_write_file(base_path, cur_data, cur_size) != K_OK)     // 남의 파일을 바이트 그대로 보관
                goto done;
        } else {
            u8 *base_data;
            size_t base_size;
            if (k_ips_serialize(&foreign, &base_data, &base_size) != K_OK)
                goto done;
            int wrote = k_write_file(base_path, base_data, base_size);
            free(base_data);
            if (wrote != K_OK)
                goto done;
        }
        k_log("보관: %s/code.ips%s(다른 프로젝트의 패치)", m->name, K_BASE_SUFFIX);
    }
    if (!code_exists || cur_size != out_size || memcmp(cur_data, out_data, out_size)) {
        if (k_write_file(code_path, out_data, out_size) != K_OK)
            goto done;
        k_log(foreign.n ? "병합: %s/code.ips" : "씀: %s/code.ips", m->name);
    }
    u8 sha[32];
    k_sha256(out_data, out_size, sha);
    if (k_manifest_set(man, "code.ips", sha) != K_OK)
        goto done;
    man->has_fragments = true;
    man->fragment_count = 0;
    for (int k = 0; k < m->frag_count; k++)
        if (want >> k & 1)
            strcpy(man->fragment[man->fragment_count++], m->frag[k].name);
    result = K_OK;

done:
    free(cur_data);
    free(out_data);
    k_ips_free(&all);
    k_ips_free(&wanted);
    k_ips_free(&foreign);
    k_ips_free(&current);
    free_frags(frag, m->frag_count);
    return result;
}

static const KFile *find_file(const KModule *m, const char *path)
{
    for (int i = 0; i < m->file_count; i++)
        if (!strcmp(m->file[i].path, path))
            return &m->file[i];
    return NULL;
}

static void prune_from(const KEnv *env, const char *dir, const char *rel)
{
    char path[K_PATH_MAX], root[K_PATH_MAX];
    k_join(path, dir, rel);
    char *slash = strrchr(path, '/');
    if (slash)
        *slash = 0;
    titles_root(env, root);
    k_prune_empty(path, root);
}

static int apply_files(const KEnv *env, const KPackage *pkg, const KModule *m, const char *dir, bool want_files,
                       KManifest *man, int *conflicts)
{
    char src[K_PATH_MAX], dst[K_PATH_MAX];
    int written = 0, kept = 0;
    for (int i = 0; want_files && i < m->file_count; i++) {
        const KFile *file = &m->file[i];
        k_join(dst, dir, file->path);
        k_tick(m->label, i, m->file_count);
        const char *rec = k_manifest_get(man, file->path);
        if (file_size(dst) >= 0) {
            u8 sha[32];
            char hex[65];
            if (k_sha_file(dst, sha, NULL) != K_OK)
                return K_ERR;
            if (!memcmp(sha, file->sha, 32)) {
                if (k_manifest_set(man, file->path, sha) != K_OK)   // 이미 같은 내용: 우리 것으로 적는다
                    return K_ERR;
                kept++;
                continue;
            }
            k_hex(sha, 32, hex);
            bool ours_unchanged = rec && !strcmp(rec, hex);          // 우리가 올린 그대로(패키지가 새로워졌다)
            if (!ours_unchanged) {
                if (!env->force) {
                    k_log("충돌: %s/%s - %s. 바꾸지 않았습니다", m->name, file->path,
                          rec ? "올린 뒤 내용이 바뀌었습니다" : "이 프로젝트가 올리지 않은 파일이 있습니다");
                    ++*conflicts;
                    continue;
                }
                if (backup_file(env, m, dir, file->path) != K_OK)
                    return K_ERR;
            }
        }
        k_pkg_file_path(pkg, m, file, src);
        if (k_copy_file(src, dst, file->sha) != K_OK)
            return K_ERR;
        if (k_manifest_set(man, file->path, file->sha) != K_OK)
            return K_ERR;
        written++;
    }
    if (written)
        k_log("씀: %s 파일 %d개", m->name, written);

    // 매니페스트에 있지만 이제 올리지 않는 파일을 지운다(올린 그대로일 때만)
    int removed = 0;
    for (int i = man->count - 1; i >= 0; i--) {
        char rel[K_PATH_MAX];
        snprintf(rel, sizeof(rel), "%s", man->entry[i].path);
        if (!strcmp(rel, "code.ips") || (want_files && find_file(m, rel)))
            continue;
        k_join(dst, dir, rel);
        if (file_size(dst) >= 0) {
            u8 sha[32];
            char hex[65];
            if (k_sha_file(dst, sha, NULL) != K_OK)
                return K_ERR;
            k_hex(sha, 32, hex);
            if (strcmp(hex, man->entry[i].sha)) {
                k_log("남김: %s/%s - 올린 뒤 내용이 바뀌었습니다", m->name, rel);
                ++*conflicts;
            } else {
                if (k_remove_file(dst) != K_OK)
                    return K_ERR;
                removed++;
                prune_from(env, dir, rel);
            }
        }
        k_manifest_del(man, rel);
    }
    if (removed)
        k_log("지움: %s 파일 %d개", m->name, removed);
    (void)kept;
    return K_OK;
}

int k_module_apply(const KEnv *env, const KPackage *pkg, int module, u32 want_frags, bool want_files, int *conflicts)
{
    const KModule *m = &pkg->module[module];
    char dir[K_PATH_MAX], path[K_PATH_MAX], root[K_PATH_MAX];
    module_dir(env, m, dir);
    KManifest man;
    module_file(m, dir, K_MANIFEST_NAME, path);
    if (k_manifest_load(path, &man) != K_OK) {
        // 깨진 매니페스트: 백업해 두고 빈 것으로 시작한다(파일은 내용으로 다시 알아본다)
        if (backup_file(env, m, dir, K_MANIFEST_NAME) != K_OK)
            return K_ERR;
        memset(&man, 0, sizeof(man));
    }
    int result = K_OK;
    // 끌 때는 교체 파일(romfs)을 먼저 치우고 코드 패치를 나중에 뺀다. 거꾸로 하다 중간에 멈추면 romfs만 남는데,
    // 전자 설명서 뷰어는 우리 코드 패치가 있어야 Luma가 romfs를 쓸 수 있어 그 상태로 설명서를 열면 Luma 로더가 멈춘다(docs/TESTING.md T64)
    if (!want_files && !m->sysmodule)
        result = apply_files(env, pkg, m, dir, false, &man, conflicts);
    if (result == K_OK && m->frag_count)
        result = apply_code(env, pkg, m, dir, want_frags, &man, conflicts);
    if (result == K_OK && want_files && !m->sysmodule)
        result = apply_files(env, pkg, m, dir, true, &man, conflicts);
    if (result == K_OK) {
        if (man.count == 0) {
            man.fragment_count = 0;
            result = k_remove_file(path);
        } else {
            result = k_manifest_save(path, &man);
        }
    }
    k_manifest_free(&man);
    if (!m->sysmodule) {
        titles_root(env, root);
        k_prune_empty(dir, root);
    }
    return result;
}
