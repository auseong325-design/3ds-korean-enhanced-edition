#include "feature.h"

#include <stdio.h>
#include <string.h>
#include <strings.h>

#include "util.h"

#define TID(x) ((unsigned long long)(x))

static const char *hazard_text(u32 hazards)
{
    if (hazards & K_HAZ_CODEBIN)
        return "같은 폴더에 code.bin·exheader.bin이 있습니다(코드가 통째로 바뀌어 패치 주소가 맞지 않습니다)";
    if (hazards & K_HAZ_BPS)
        return "같은 폴더에 code.bps·code.ups가 있습니다(Luma 로더가 멈출 수 있습니다)";
    if (hazards & K_HAZ_LOCALE)
        return "같은 폴더에 locale.txt가 있습니다(지역을 바꾸면 이 앱은 오류 문구를 찾지 못해 멈춥니다)";
    if (hazards & K_HAZ_ROMFS)
        return "같은 폴더에 romfs 폴더가 있습니다(이 타이틀은 LayeredFS를 쓰면 로더가 멈춥니다)";
    return "";
}

static bool title_ok(const KState *s, int title)
{
    return s->title_present[title] && s->title_version[title] == s->pkg->title[title].version;
}

static bool module_is_installed_title(const KState *s, const KModule *m)
{
    return k_pkg_find_title(s->pkg, m->target_tid) >= 0;
}

static bool accepts_version(const KModule *m, u16 version)
{
    if (version == m->target_version)
        return true;
    for (int i = 0; i < m->alternate_count; i++)
        if (version == m->alternate_version[i])
            return true;
    return false;
}

static void evaluate_feature(KState *s, int index)
{
    const KPackage *pkg = s->pkg;
    const KFeature *f = &pkg->feature[index];
    KFeatState *st = &s->feat[index];
    memset(st, 0, sizeof(*st));

    bool has_frag_part = false, any_frag = false, any_file = false, complete = true, replaced = false;
    bool seen[K_MAX_TITLES] = {false};
    char blocked[K_TEXT] = "";
    for (int p = 0; p < f->part_count; p++) {
        const KPart *part = &f->part[p];
        const KModule *m = &pkg->module[part->module];
        const KModState *ms = &s->mod[part->module];
        st->hazards |= ms->hazards;
        if (part->frags) {
            has_frag_part = true;
            if (ms->frags_wanted & part->frags)
                any_frag = true;
            if ((ms->frags_wanted & part->frags) != part->frags || (ms->frags_present & part->frags) != part->frags)
                complete = false;
            if (ms->code_recorded && ms->code_exists && !ms->code_intact)
                replaced = true;
        } else if (ms->files_ok + ms->files_stale > 0) {
            any_file = true;
        }
        if (ms->files_ok != m->file_count)
            complete = false;
        for (int k = 0; k < m->install_count; k++) {
            int t = m->install[k];
            if (seen[t])
                continue;
            seen[t] = true;
            st->titles_total++;
            if (title_ok(s, t))
                st->titles_ok++;
            else if (s->title_present[t])
                st->titles_wrong++;
            else
                st->titles_missing++;
        }
        // 본체에 원래 있는 타이틀을 고치는 모듈: 버전이 다르면 패치를 걸면 안 된다
        if (!module_is_installed_title(s, m) && !blocked[0]) {
            if (!s->target_present[part->module])
                snprintf(blocked, sizeof(blocked), "이 본체에 %s(%016llX)이(가) 없습니다.", m->label, TID(m->target_tid));
            else if (!accepts_version(m, s->target_version[part->module]))
                snprintf(blocked, sizeof(blocked), "본체의 %s 버전(v%u)이 이 패치의 대상(v%u)과 다릅니다. 본체를 11.16.0-42K로 업데이트했는지 확인하십시오.",
                         m->label, s->target_version[part->module], m->target_version);
        }
    }
    st->enabled = has_frag_part ? any_frag : any_file;
    if (pkg->patch_only && !blocked[0] && (st->titles_missing || st->titles_wrong))
        snprintf(blocked, sizeof(blocked), "이 패치에 필요한 타이틀 %d개 중 %d개의 버전이 확인됐습니다. 필요한 타이틀을 먼저 설치하십시오.",
                 st->titles_total, st->titles_ok);
    if ((pkg->patch_only || f->need_version) && !blocked[0] && f->need_tid) {
        u16 version;
        if (!plat_title_version(f->need_media, f->need_tid, &version))
            snprintf(blocked, sizeof(blocked), "패치에 필요한 대상 앱이 설치되어 있지 않습니다.");
        else if (f->need_version && version != f->need_version)
            snprintf(blocked, sizeof(blocked), "대상 앱 v%u에는 적용할 수 없습니다. 이 기능은 정발 v%u을 사용합니다.",
                     version, f->need_version);
    }
    if (!s->region_ok)
        snprintf(blocked, sizeof(blocked), "한국판(KOR) 본체 전용입니다.");
    else if (f->new3ds && !s->is_new3ds)
        snprintf(blocked, sizeof(blocked), "New 3DS 계열(New 3DS·New 3DS XL·New 2DS XL) 전용입니다.");

    if (blocked[0]) {
        st->status = K_ST_BLOCKED;
        snprintf(st->reason, sizeof(st->reason), "%s", blocked);
        return;
    }
    if (!st->enabled) {
        st->status = K_ST_OFF;
        if (st->hazards)
            snprintf(st->reason, sizeof(st->reason), "%s", hazard_text(st->hazards));
        return;
    }
    if (complete && st->titles_ok == st->titles_total && !st->hazards) {
        st->status = K_ST_ON;
        return;
    }
    st->status = K_ST_PARTIAL;
    st->repair = true;
    if (st->hazards)
        snprintf(st->reason, sizeof(st->reason), "%s", hazard_text(st->hazards));
    else if (st->titles_missing)
        snprintf(st->reason, sizeof(st->reason), "필요한 타이틀 %d개가 설치돼 있지 않습니다. 이 상태로 버튼을 누르면 오류가 날 수 있습니다.",
                 st->titles_missing);
    else if (st->titles_wrong)
        snprintf(st->reason, sizeof(st->reason), "설치된 타이틀 %d개의 버전이 패치 대상과 다릅니다.", st->titles_wrong);
    else if (replaced)
        snprintf(st->reason, sizeof(st->reason), "다른 프로젝트가 code.ips를 새로 썼습니다. 다시 병합해야 이 기능이 돌아옵니다.");
    else
        snprintf(st->reason, sizeof(st->reason), "패치 파일 일부가 없거나 이 관리 앱의 것과 다릅니다.");
}

// ── CIA 기능 ──
typedef struct {
    const char *dir;
    const KCiaItem *item;
    bool found;
    char file[K_PATH_MAX];
    u16 version;
    u64 size;
    bool pinned;
} CiaSearch;

static void cia_candidate(void *ctx, const char *name, bool is_dir)
{
    CiaSearch *search = ctx;
    size_t len = strlen(name);
    if (is_dir || len < 5 || strcasecmp(name + len - 4, ".cia"))
        return;
    char path[K_PATH_MAX];
    u64 tid, size;
    u16 version;
    k_join(path, search->dir, name);
    if (k_cia_probe(path, &tid, &version, &size) != K_OK || tid != search->item->tid)
        return;
    if (search->pinned && (!search->item->has_known || version != search->item->known_version ||
                           size != search->item->known_size))
        return;
    // 정발과 버전이 같은 빌드는 그 빌드만 고른다: 같은 폴더의 정발 CIA(같은 버전)나 번호가 더 큰 예전 빌드(예: 배지 뽑기 센터
    // 한국어 v5153 — BadgeCade 게임 패치가 붙지 않는다)를 고르지 않는다
    if (search->item->known_content && (version != search->item->known_version || size != search->item->known_size))
        return;
    if (search->item->rollback ? version != search->item->version : (search->found && version <= search->version))
        return;
    search->found = true;
    search->version = version;
    search->size = size;
    snprintf(search->file, sizeof(search->file), "%s", path);
}

// 정발과 버전이 같은 빌드(K 줄 넷째 칸)는 설치된 크기로 우리 빌드인지 가른다. 크기를 모르면 버전만으로 본다.
// 실기 AM의 크기가 콘텐츠 합과 조금 다를 수 있어 128KB까지는 같은 것으로 본다(우리 빌드와 정발은 수백 KB 이상 다르다).
#define K_CONTENT_SLACK 0x20000u
static bool installed_is_pinned_build(const KCiaItem *item, u16 installed_version)
{
    if (!item->has_known || !item->known_content || installed_version != item->known_version)
        return true;
    u64 size;
    if (!plat_title_size(item->media, item->tid, &size))
        return true;
    u64 want = item->known_content;
    return size + K_CONTENT_SLACK >= want && size <= want + K_CONTENT_SLACK;
}

static bool keep_cia_item(const KCiaItem *item, const KCiaState *st, int index)
{
    return item->keep_current && item->has_known && st->installed[index] &&
           st->installed_version[index] == item->known_version &&
           installed_is_pinned_build(item, st->installed_version[index]);
}

static void evaluate_cia(KState *s, int index)
{
    const KCiaFeature *a = &s->pkg->cia[index];
    KCiaState *st = &s->cia[index];
    memset(st, 0, sizeof(*st));
    u16 version;
    st->base_present = a->base_tid == 0 || plat_title_version(a->base_media, a->base_tid, &version);
    int installs = 0, ours = 0, rollbacks = 0, rollbacks_found = 0, missing_files = 0, older = 0;
    bool nand_install = false, present = false;
    const char *missing_dir = "";
    for (int i = 0; i < a->item_count; i++) {
        const KCiaItem *item = &a->item[i];
        if (item->remove) {             // 되돌리기 때 지울 타이틀: SD 파일이 필요 없다
            st->installed[i] = plat_title_version(item->media, item->tid, &st->installed_version[i]);
            rollbacks++;
            rollbacks_found++;
            continue;
        }
        char dir[K_PATH_MAX];
        k_join(dir, s->env.sd_root, item->dir);
        CiaSearch search = {.dir = dir, .item = item, .pinned = a->pinned};
        k_list_dir(dir, cia_candidate, &search);
        st->found[i] = search.found;
        st->file_version[i] = search.version;
        st->file_size[i] = search.size;
        snprintf(st->file[i], sizeof(st->file[i]), "%s", search.file);
        st->installed[i] = plat_title_version(item->media, item->tid, &st->installed_version[i]);
        if (item->rollback) {
            rollbacks++;
            rollbacks_found += search.found;
            continue;
        }
        // SD 타이틀의 목록(title.db)은 SD에 있고 티켓은 NAND에 있다. SysNAND에서 설치한 타이틀을 EmuNAND에서 보면(또는 그 반대)
        // 목록에는 있지만 티켓이 없어 HOME 메뉴에서 이름·배너가 나오지 않는다 → 설치되지 않은 것으로 보고 다시 설치하게 한다.
        if (st->installed[i] && item->media != 'N' && !plat_title_ticket(item->tid)) {
            st->installed[i] = false;
            st->no_ticket = true;
        }
        installs++;
        nand_install = nand_install || item->media == 'N';
        present = present || st->installed[i];
        if (keep_cia_item(item, st, i)) {
            ours++;
            continue;
        }
        if (!search.found) {
            missing_files++;
            missing_dir = item->dir;
        }
        if (st->installed[i] && search.found && (st->installed_version[i] < search.version ||
                                                 !installed_is_pinned_build(item, st->installed_version[i])))
            older++;                        // 예전 빌드(또는 정발)가 설치돼 있고 SD에 더 새 빌드가 있다
        else if (st->installed[i] && !installed_is_pinned_build(item, st->installed_version[i]))
            ;                               // 버전만 같은 정발: 우리 것이 아니다(SD에 CIA도 없다)
        else if (st->installed[i] && ((search.found && st->installed_version[i] == search.version) ||
                                      (item->has_known && st->installed_version[i] == item->known_version)))
            ours++;
    }
    bool any_stale = false;
    for (int i = 0; i < a->stale_count; i++) {
        char dir[K_PATH_MAX];
        k_title_dir(&s->env, a->stale[i], dir);
        if (a->stale_ours[i]) {
            char manifest[K_PATH_MAX];
            k_join(manifest, dir, K_MANIFEST_NAME);
            st->stale[i] = k_exists(manifest);
        } else {
            st->stale[i] = k_dir_has_entries(dir);
        }
        any_stale = any_stale || st->stale[i];
    }
    st->can_install = st->base_present && installs > 0 && missing_files == 0 && s->region_ok;
    st->can_rollback = rollbacks > 0 && rollbacks_found == rollbacks && s->region_ok;
    if (a->pinned && nand_install && !st->can_rollback)
        st->can_install = false;
    if (a->pinned && !present)
        st->can_rollback = false;
    if (a->hold[0])
        st->can_install = false;            // 설치 보류는 기종·지역과 관계없이 설치하지 않는다
    if (!s->region_ok) {
        st->status = K_ST_BLOCKED;
        snprintf(st->reason, sizeof(st->reason), "한국판(KOR) 본체 전용입니다.");
    } else if (a->new3ds && !s->is_new3ds) {
        st->status = K_ST_BLOCKED;
        snprintf(st->reason, sizeof(st->reason), "New 닌텐도 3DS 계열 전용입니다(이 본체에는 바탕 타이틀이 없습니다).");
    } else if (!st->base_present) {
        st->status = K_ST_BLOCKED;
        snprintf(st->reason, sizeof(st->reason), "바탕이 되는 타이틀(%016llX)이 설치돼 있지 않습니다.", TID(a->base_tid));
    } else if (a->hold[0]) {
        // 설치 보류: 설치·다시 설치는 어느 진입점에서도 하지 않는다. 시험 설치해 둔 업데이트가 있으면 지우기만 남긴다.
        st->held = true;
        st->can_install = false;
        for (int i = 0; i < a->item_count; i++)
            st->held_present = st->held_present || (!a->item[i].rollback && st->installed[i]) ||
                               (a->item[i].remove && st->installed[i]);
        st->can_rollback = st->can_rollback && st->held_present;
        if (st->held_present) {
            st->status = K_ST_PARTIAL;
            snprintf(st->reason, sizeof(st->reason), "%s: 시험 설치한 업데이트가 남아 있습니다. ｢되돌리기｣로 지우십시오. %s",
                     a->hold, a->hold_note);
        } else {
            st->status = K_ST_OFF;
            snprintf(st->reason, sizeof(st->reason), "%s: %s", a->hold, a->hold_note);
        }
    } else if (a->pinned && nand_install && rollbacks_found != rollbacks) {
        st->status = ours ? K_ST_PARTIAL : K_ST_OFF;
        snprintf(st->reason, sizeof(st->reason), "검증된 원복 CIA를 SD에 먼저 넣으십시오.");
    } else if (ours == installs && installs > 0) {
        bool patch_missing = a->patch_feature >= 0 && s->feat[a->patch_feature].status != K_ST_ON &&
                             (!a->patch_optional || s->feat[a->patch_feature].status != K_ST_BLOCKED);
        st->status = any_stale || patch_missing ? K_ST_PARTIAL : K_ST_ON;
        if (any_stale)
            snprintf(st->reason, sizeof(st->reason), "SD의 luma/titles에 이 타이틀용 예전 패치 폴더가 남아 있습니다. 새 버전 위에 겹쳐 적용되면 오류가 납니다.");
        else if (patch_missing)
            snprintf(st->reason, sizeof(st->reason), "앱은 설치돼 있습니다. 연결된 Luma 패치를 적용하십시오.");
    } else {
        st->status = ours ? K_ST_PARTIAL : K_ST_OFF;
        if (missing_files)
            snprintf(st->reason, sizeof(st->reason), "SD의 %s 폴더에 설치할 CIA 파일이 없습니다.", missing_dir);
        else if (st->no_ticket)
            snprintf(st->reason, sizeof(st->reason), "SD에는 설치돼 있지만 지금 켠 본체(NAND)에 티켓이 없습니다. HOME 메뉴에서 이름·배너가 나오지 않으니 여기서 다시 설치하십시오.");
        else if (ours && ours + older == installs)
            snprintf(st->reason, sizeof(st->reason), "SD에 더 새 빌드가 있습니다. 설치하면 새 빌드로 바뀝니다.");
        else if (ours)
            snprintf(st->reason, sizeof(st->reason), "일부만 설치돼 있습니다. 모두 설치해야 정상 동작합니다.");
    }
}

static bool other_exists(const KState *s, const char *path)
{
    static const char *exts[] = {".ips", ".bps", ".ups", ".cxi", ""};
    char full[K_PATH_MAX], base[K_PATH_MAX];
    k_join(base, s->env.sd_root, path);
    for (size_t i = 0; i < sizeof(exts) / sizeof(exts[0]); i++) {
        snprintf(full, sizeof(full), "%s%s", base, exts[i]);
        if (k_exists(full))
            return true;
    }
    return false;
}

static void evaluate_preparation(KState *s, int index)
{
    const KCiaFeature *a = &s->pkg->cia[index];
    KCiaState *st = &s->cia[index];
    memset(st, 0, sizeof(*st));
    u16 base_version;
    st->base_present = !a->base_tid || plat_title_version(a->base_media, a->base_tid, &base_version);
    int matched = 0;
    for (int i = 0; i < a->item_count; i++) {
        const KCiaItem *item = &a->item[i];
        u16 *version = &st->installed_version[i];
        st->installed[i] = plat_title_version(item->media, item->tid, version);
        if (st->installed[i] && item->media == 'S')
            st->installed[i] = plat_title_ticket(item->tid);
        if (st->installed[i] && (*version == item->version ||
            (item->alternate_version && *version == item->alternate_version)))
            matched++;
    }
    for (int i = 0; i < a->stale_count; i++) {
        char dir[K_PATH_MAX];
        k_title_dir(&s->env, a->stale[i], dir);
        st->stale[i] = k_is_dir(dir);
        if (st->stale[i])
            snprintf(st->reason, sizeof(st->reason), "이전 광장 패치 폴더를 백업한 뒤 치우십시오. %016llX", TID(a->stale[i]));
    }
    if (!st->base_present)
        snprintf(st->reason, sizeof(st->reason), "한국판 본편을 확인하지 못했습니다.");
    if (st->reason[0])
        st->status = K_ST_BLOCKED;
    else
        st->status = matched == a->item_count ? K_ST_ON : matched ? K_ST_PARTIAL : K_ST_OFF;
}

int k_scan(KState *s, bool deep)
{
    const KPackage *pkg = s->pkg;
    for (int i = 0; i < pkg->module_count; i++) {
        if (!deep)
            k_tick("상태를 읽는 중", i, pkg->module_count);
        if (k_module_scan(&s->env, pkg, i, deep, &s->mod[i]) != K_OK)
            return K_ERR;
        s->target_present[i] = plat_title_version(pkg->module[i].target_media, pkg->module[i].target_tid, &s->target_version[i]);
    }
    for (int i = 0; i < pkg->title_count; i++)
        s->title_present[i] = plat_title_version(pkg->title[i].media, pkg->title[i].tid, &s->title_version[i]);
    for (int i = 0; i < pkg->feature_count; i++)
        evaluate_feature(s, i);
    for (int i = 0; i < pkg->cia_count; i++) {
        if (pkg->patch_only)
            evaluate_preparation(s, i);
        else
            evaluate_cia(s, i);
    }
    for (int i = 0; i < pkg->other_count; i++)
        s->other_present[i] = other_exists(s, pkg->other[i].path);
    k_luma_scan_ips(s->env.sd_root, &s->ips);
    return K_OK;
}

KSet k_feature_closure(const KState *s, int feature)
{
    KSet set = K_BIT(feature);
    bool grew = true;
    while (grew) {
        grew = false;
        for (int i = 0; i < s->pkg->feature_count; i++) {
            if (!(set >> i & 1))
                continue;
            for (int r = 0; r < s->pkg->feature[i].require_count; r++) {
                KSet bit = K_BIT(s->pkg->feature[i].require[r]);
                if (!(set & bit)) {
                    set |= bit;
                    grew = true;
                }
            }
        }
    }
    return set;
}

KSet k_feature_dependents(const KState *s, int feature)
{
    KSet set = K_BIT(feature);
    bool grew = true;
    while (grew) {
        grew = false;
        for (int i = 0; i < s->pkg->feature_count; i++) {
            if (set >> i & 1)
                continue;
            for (int r = 0; r < s->pkg->feature[i].require_count; r++)
                if (set >> s->pkg->feature[i].require[r] & 1) {
                    set |= K_BIT(i);
                    grew = true;
                }
        }
    }
    return set;
}

static bool feature_uses_title(const KPackage *pkg, int feature, int title)
{
    const KFeature *f = &pkg->feature[feature];
    for (int p = 0; p < f->part_count; p++) {
        const KModule *m = &pkg->module[f->part[p].module];
        for (int k = 0; k < m->install_count; k++)
            if (m->install[k] == title)
                return true;
    }
    return false;
}

u64 k_feature_download_size(const KState *s, KSet features)
{
    if (s->pkg->patch_only)
        return 0;
    u64 total = 0;
    for (int t = 0; t < s->pkg->title_count; t++) {
        if (title_ok(s, t))
            continue;
        for (int i = 0; i < s->pkg->feature_count; i++)
            if ((features >> i & 1) && feature_uses_title(s->pkg, i, t)) {
                total += s->pkg->title[t].total;
                break;
            }
    }
    return total;
}

static int install_title(KState *s, int index, const KWatch *watch)
{
    if (s->pkg->patch_only) {
        k_set_error("필요한 타이틀을 먼저 설치하십시오.");
        return K_ERR;
    }
    const KTitle *t = &s->pkg->title[index];
    if (plat_install_ready(t->media, t->total) != K_OK)
        return K_ERR;
    char path[K_PATH_MAX];
    snprintf(path, sizeof(path), "%s/cias/k3ee/%016llX_v%u.cia", s->env.sd_root, TID(t->tid), t->version);
    int result;
    if (k_exists(path)) {
        k_log("설치(SD의 CIA): %s v%u", t->name, t->version);
        result = k_install_cia_file(path, t, NULL, t->media, t->tid, &plat_sink, watch);
    } else {
        if (plat_net_ready() != K_OK)
            return K_ERR;
        k_log("받아서 설치(닌텐도 CDN): %s v%u", t->name, t->version);
        result = k_install_cdn(&s->cdn, t, &plat_sink, watch);
    }
    if (result != K_OK)
        return result;
    s->title_present[index] = plat_title_version(t->media, t->tid, &s->title_version[index]);
    if (!title_ok(s, index)) {
        k_set_error("설치는 끝났지만 본체에서 %s v%u이(가) 확인되지 않습니다", t->name, t->version);
        return K_ERR;
    }
    return K_OK;
}

static int enable_one(KState *s, int index, const KWatch *watch, int *conflicts)
{
    const KPackage *pkg = s->pkg;
    const KFeature *f = &pkg->feature[index];
    const KFeatState *st = &s->feat[index];
    if (st->status == K_ST_BLOCKED) {
        k_set_error("%s: %s", f->label, st->reason);
        return K_ERR;
    }
    if (st->hazards) {
        k_set_error("%s: %s 먼저 그 파일을 치워야 합니다.", f->label, hazard_text(st->hazards));
        return K_ERR;
    }
    // 1) 타이틀을 먼저 설치한다. 패치만 있고 타이틀이 없는 상태(버튼을 누르면 오류)를 만들지 않기 위해서다.
    for (int p = 0; p < f->part_count; p++) {
        const KModule *m = &pkg->module[f->part[p].module];
        for (int k = 0; k < m->install_count; k++) {
            if (title_ok(s, m->install[k]))
                continue;
            if (watch && watch->cancelled && watch->cancelled(watch->ctx))
                return K_CANCELLED;
            int result = install_title(s, m->install[k], watch);
            if (result != K_OK)
                return result;
        }
    }
    // 2) 패치 대상의 버전을 다시 본다(방금 설치한 타이틀 포함)
    for (int p = 0; p < f->part_count; p++) {
        int mi = f->part[p].module;
        const KModule *m = &pkg->module[mi];
        s->target_present[mi] = plat_title_version(m->target_media, m->target_tid, &s->target_version[mi]);
        if (!s->target_present[mi] || !accepts_version(m, s->target_version[mi])) {
            k_set_error("%s: 패치 대상 %s의 버전이 맞지 않아 패치를 올리지 않았습니다", f->label, m->label);
            return K_ERR;
        }
    }
    // 3) 패치를 올린다
    for (int p = 0; p < f->part_count; p++) {
        int mi = f->part[p].module;
        u32 want = s->mod[mi].frags_wanted | f->part[p].frags;
        if (k_module_apply(&s->env, pkg, mi, want, true, conflicts) != K_OK ||
            k_module_scan(&s->env, pkg, mi, false, &s->mod[mi]) != K_OK)
            return K_ERR;
    }
    return K_OK;
}

static int enable_ordered(KState *s, KSet set, KSet *done, int index, const KWatch *watch, int *conflicts, int depth)
{
    if (*done >> index & 1)
        return K_OK;
    if (depth > K_MAX_FEATURES) {
        k_set_error("기능의 의존 관계가 돌고 있습니다");
        return K_ERR;
    }
    *done |= K_BIT(index);
    const KFeature *f = &s->pkg->feature[index];
    for (int r = 0; r < f->require_count; r++) {
        int result = enable_ordered(s, set, done, f->require[r], watch, conflicts, depth + 1);
        if (result != K_OK)
            return result;
    }
    if (s->feat[index].status == K_ST_ON)
        return K_OK;
    return enable_one(s, index, watch, conflicts);
}

// 기능 하나(와 그것이 기대는 기능)를 켠다. 앞뒤의 전체 점검(k_scan)은 부르는 쪽이 한다.
// 끝난 뒤 기능 상태만 다시 계산한다: 모듈 상태는 enable_one이 패치를 올린 직후 읽어 두었고, 이 계산은 SD를 읽지 않는다.
static int enable_checked(KState *s, int feature, const KWatch *watch, int *conflicts)
{
    KSet done = 0;
    KSet closure = k_feature_closure(s, feature);
    if (s->pkg->patch_only) {
        for (int i = 0; i < s->pkg->feature_count; i++) {
            if ((closure >> i & 1) && s->feat[i].status == K_ST_BLOCKED) {
                k_set_error("%s: %s", s->pkg->feature[i].label, s->feat[i].reason);
                return K_ERR;
            }
        }
    }
    int result = enable_ordered(s, closure, &done, feature, watch, conflicts, 0);
    for (int i = 0; i < s->pkg->feature_count; i++)
        evaluate_feature(s, i);
    return result;
}

int k_feature_enable(KState *s, int feature, const KWatch *watch, int *conflicts)
{
    if (s->pkg->patch_only && k_scan(s, false) != K_OK)
        return K_ERR;
    int result = enable_checked(s, feature, watch, conflicts);
    int scanned = k_scan(s, false);
    return result != K_OK ? result : scanned;
}

// 여러 기능을 잇달아 켠다. 전체 점검은 처음과 끝에 한 번씩만 한다: 기능마다 앞뒤로 하면 SD의 모든 패치 파일을
// 기능 수의 두 배만큼 다시 읽어, SD 읽기가 느린 본체에서 오래 걸린다.
static int enable_many(KState *s, bool (*wanted)(const KState *s, int feature), bool scan_first, const KWatch *watch,
                       int *conflicts)
{
    if (scan_first && s->pkg->patch_only && k_scan(s, false) != K_OK)
        return K_ERR;
    int result = K_OK;
    for (int i = 0; result == K_OK && i < s->pkg->feature_count; i++)
        if (wanted(s, i))
            result = enable_checked(s, i, watch, conflicts);
    int scanned = k_scan(s, false);
    return result != K_OK ? result : scanned;
}

static int apply_without(KState *s, KSet drop_features, int *conflicts)
{
    const KPackage *pkg = s->pkg;
    for (int mi = 0; mi < pkg->module_count; mi++) {
        u32 drop = 0, keep = 0;
        bool touched = false, keep_files = false;
        for (int i = 0; i < pkg->feature_count; i++) {
            const KFeature *f = &pkg->feature[i];
            for (int p = 0; p < f->part_count; p++) {
                if (f->part[p].module != mi)
                    continue;
                if (drop_features >> i & 1) {
                    drop |= f->part[p].frags;
                    touched = true;
                } else if (s->feat[i].enabled) {
                    keep |= f->part[p].frags;
                    keep_files = true;
                }
            }
        }
        if (!touched)
            continue;
        u32 want = (s->mod[mi].frags_wanted & ~drop) | (s->mod[mi].frags_wanted & keep);
        if (k_module_apply(&s->env, pkg, mi, want, keep_files, conflicts) != K_OK)
            return K_ERR;
    }
    return K_OK;
}

static int delete_unused_titles(KState *s, KSet drop_features)
{
    const KPackage *pkg = s->pkg;
    if (!s->region_ok) {
        k_set_error("한국판 본체가 아니어서 타이틀을 지우지 않았습니다");
        return K_ERR;
    }
    for (int t = 0; t < pkg->title_count; t++) {
        bool dropped = false, needed = false;
        for (int i = 0; i < pkg->feature_count; i++) {
            if (!feature_uses_title(pkg, i, t))
                continue;
            if (drop_features >> i & 1)
                dropped = true;
            else if (s->feat[i].enabled)
                needed = true;
        }
        if (!dropped || needed || !s->title_present[t])
            continue;
        k_log("타이틀 삭제: %s", pkg->title[t].name);
        if (plat_delete_title(pkg->title[t].media, pkg->title[t].tid) != K_OK)
            return K_ERR;
    }
    return K_OK;
}

int k_feature_disable(KState *s, int feature, bool delete_titles, int *conflicts)
{
    if (delete_titles && s->pkg->patch_only) {
        k_set_error("타이틀은 본체에서 직접 관리하십시오.");
        return K_ERR;
    }
    KSet drop = k_feature_dependents(s, feature);
    int result = apply_without(s, drop, conflicts);
    if (result == K_OK && delete_titles)
        result = delete_unused_titles(s, drop);
    int scanned = k_scan(s, false);
    return result != K_OK ? result : scanned;
}

int k_remove_all(KState *s, bool delete_titles, int *conflicts)
{
    if (delete_titles && s->pkg->patch_only) {
        k_set_error("타이틀은 본체에서 직접 관리하십시오.");
        return K_ERR;
    }
    KSet all = s->pkg->feature_count >= 64 ? ~(KSet)0 : K_BIT(s->pkg->feature_count) - 1;
    int result = apply_without(s, all, conflicts);
    if (result == K_OK && delete_titles)
        result = delete_unused_titles(s, all);
    int scanned = k_scan(s, false);
    return result != K_OK ? result : scanned;
}

bool k_feature_can_recommend(const KState *s, int feature)
{
    const KFeature *f = &s->pkg->feature[feature];
    u16 version;
    if (!f->recommended || s->feat[feature].status == K_ST_BLOCKED || s->feat[feature].status == K_ST_ON ||
        (f->need_tid && !plat_title_version(f->need_media, f->need_tid, &version)))
        return false;
    if (s->pkg->patch_only) {
        KSet closure = k_feature_closure(s, feature);
        for (int i = 0; i < s->pkg->feature_count; i++)
            if ((closure >> i & 1) && s->feat[i].status == K_ST_BLOCKED)
                return false;
    }
    return true;
}

int k_install_recommended(KState *s, const KWatch *watch, int *conflicts)
{
    return enable_many(s, k_feature_can_recommend, true, watch, conflicts);
}

static bool needs_repair(const KState *s, int feature)
{
    if (!s->feat[feature].enabled || s->feat[feature].status == K_ST_ON)
        return false;
    if (s->feat[feature].status == K_ST_BLOCKED) {
        k_log("건너뜀: %s - %s", s->pkg->feature[feature].label, s->feat[feature].reason);
        return false;
    }
    return true;
}

// 부르는 쪽이 방금 깊은 점검(k_scan(s, true))을 한 상태에서 부른다. 여기서 빠른 점검으로 다시 읽으면 내용이 바뀐 파일
// (크기와 기록은 같고 해시만 다른 것)을 찾은 결과가 지워져, 손봐야 할 기능을 켜진 것으로 보고 건너뛴다.
int k_repair(KState *s, const KWatch *watch, int *conflicts)
{
    return enable_many(s, needs_repair, false, watch, conflicts);
}

int k_module_clear_hazards(KState *s, int module)
{
    static const char *names[] = {"code.bps", "code.ups", "code.bin", "exheader.bin", "locale.txt"};
    const KModule *m = &s->pkg->module[module];
    if (m->sysmodule) {
        k_set_error("시스템 모듈의 기존 교체 파일은 SD에서 확인하십시오.");
        return K_ERR;
    }
    char dir[K_PATH_MAX], src[K_PATH_MAX], dst[K_PATH_MAX];
    k_title_dir(&s->env, m->luma_tid, dir);
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
        k_join(src, dir, names[i]);
        if (!k_exists(src))
            continue;
        snprintf(dst, sizeof(dst), "%s/luma/titles/%016llX/%s", s->env.backup_dir, TID(m->luma_tid), names[i]);
        if (k_move(src, dst) != K_OK)
            return K_ERR;
        k_log("치움: %s/%s", m->name, names[i]);
    }
    k_join(src, dir, "romfs");
    if (m->file_count == 0 && k_is_dir(src)) {
        snprintf(dst, sizeof(dst), "%s/luma/titles/%016llX/romfs", s->env.backup_dir, TID(m->luma_tid));
        if (k_move_tree(src, dst) != K_OK)
            return K_ERR;
        k_log("치움: %s/romfs", m->name);
    }
    return k_scan(s, false);
}

// 우리 매니페스트에 적힌 파일과 매니페스트만 옮긴다. 같은 폴더의 다른 프로젝트 파일(예: BadgeCade의 locale.txt·code.ips)은 그대로 둔다.
static int set_aside_ours(const char *src, const char *dst)
{
    char path[K_PATH_MAX], from[K_PATH_MAX], to[K_PATH_MAX];
    KManifest m;
    k_join(path, src, K_MANIFEST_NAME);
    if (!k_exists(path))
        return K_OK;
    if (k_manifest_load(path, &m) != K_OK)
        return K_ERR;
    int result = K_OK;
    for (int i = 0; result == K_OK && i < m.count; i++) {
        k_join(from, src, m.entry[i].path);
        k_join(to, dst, m.entry[i].path);
        if (k_exists(from) && (k_mkdirs_for(to) != K_OK || k_move(from, to) != K_OK))
            result = K_ERR;
    }
    k_manifest_free(&m);
    k_join(to, dst, K_MANIFEST_NAME);
    if (result == K_OK && (k_mkdirs_for(to) != K_OK || k_move(path, to) != K_OK))
        result = K_ERR;
    return result;
}

int k_stale_set_aside(KState *s, int cia)
{
    if (s->pkg->patch_only) {
        k_set_error("설치 준비 항목은 보기를 지원합니다.");
        return K_ERR;
    }
    const KCiaFeature *a = &s->pkg->cia[cia];
    for (int i = 0; i < a->stale_count; i++) {
        char src[K_PATH_MAX], dst[K_PATH_MAX];
        k_title_dir(&s->env, a->stale[i], src);
        if (!k_is_dir(src))
            continue;
        snprintf(dst, sizeof(dst), "%s/luma/titles/%016llX", s->env.backup_dir, TID(a->stale[i]));
        if (a->stale_ours[i]) {
            if (set_aside_ours(src, dst) != K_OK)
                return K_ERR;
        } else if (k_move_tree(src, dst) != K_OK) {
            return K_ERR;
        }
        k_log("치움: luma/titles/%016llX", TID(a->stale[i]));
    }
    return k_scan(s, false);
}

// NAND 본편 교체가 실패해 본편이 없는 상태가 됐을 때: 같은 타이틀의 검증된 원복 CIA를 바로 설치한다(본체 설정 같은 시스템 앱이 빠진 채로 두지 않는다).
// 오류 문구는 처음 실패의 것에 결과를 덧붙인다.
static void restore_nand_title(const KCiaFeature *a, const KCiaState *st, const KCiaItem *failed, const KWatch *watch)
{
    char first[K_TEXT];
    snprintf(first, sizeof(first), "%s", k_error());
    for (int i = 0; i < a->item_count; i++) {
        const KCiaItem *back = &a->item[i];
        if (!back->rollback || back->remove || back->tid != failed->tid || back->media != failed->media || !st->found[i])
            continue;
        k_log("설치 실패: %s을(를) 원복 CIA로 되돌립니다(v%u)", failed->label, st->file_version[i]);
        u16 version = 0;
        const u8 *whole = back->has_known && st->file_size[i] == back->known_size ? back->known_sha : NULL;
        if (k_install_cia_file(st->file[i], NULL, whole, back->media, back->tid, &plat_sink, watch) == K_OK &&
            plat_title_version(back->media, back->tid, &version)) {
            k_set_error("%s 그래서 원래 버전(v%u)을 다시 설치했습니다.", first, version);
            return;
        }
        char second[K_TEXT];
        snprintf(second, sizeof(second), "%s", k_error());
        k_set_error("%s 원래 버전도 다시 설치하지 못했습니다(%s). ｢되돌리기｣를 다시 하거나 FBI로 %s을(를) 설치하십시오.", first, second, st->file[i]);
        return;
    }
    k_set_error("%s 본편이 지워진 상태입니다. 원복 CIA를 FBI로 설치하십시오.", first);
}

int k_cia_install(KState *s, int cia, bool rollback, const KWatch *watch)
{
    if (s->pkg->patch_only) {
        k_set_error("타이틀은 본체에서 직접 관리하십시오.");
        return K_ERR;
    }
    const KCiaFeature *a = &s->pkg->cia[cia];
    const KCiaState *st = &s->cia[cia];
    if (st->status == K_ST_BLOCKED || (rollback ? !st->can_rollback : !st->can_install)) {
        k_set_error("%s: %s", a->label, st->reason[0] ? st->reason : "설치할 CIA 파일이 SD에 없습니다.");
        return K_ERR;
    }
    for (int i = 0; !rollback && i < a->stale_count; i++)
        if (st->stale[i]) {
            k_set_error("%s: SD의 luma/titles/%016llX 폴더를 먼저 치워야 합니다(새 버전 위에 겹쳐 적용되면 오류가 납니다).",
                        a->label, TID(a->stale[i]));
            return K_ERR;
        }
    if (a->pinned) {
        for (int i = 0; i < a->item_count; i++) {
            const KCiaItem *item = &a->item[i];
            if (item->remove || (item->rollback != rollback && (rollback || item->media != 'N')))
                continue;
            if (!rollback && keep_cia_item(item, st, i))
                continue;
            u8 hash[32];
            if (!st->found[i] || !item->has_known || k_sha_file(st->file[i], hash, NULL) != K_OK ||
                memcmp(hash, item->known_sha, sizeof(hash))) {
                k_set_error("%s: %s의 CIA가 검증된 파일과 다릅니다", a->label, item->label);
                return K_ERR;
            }
        }
    }
    int result = K_OK;
    for (int i = 0; result == K_OK && i < a->item_count; i++) {
        const KCiaItem *item = &a->item[i];
        if (item->rollback != rollback)
            continue;
        if (!rollback && keep_cia_item(item, st, i))
            continue;
        if (item->remove) {
            u16 version;
            if (!plat_title_version(item->media, item->tid, &version))
                continue;              // 이미 없다
            k_log("되돌리기: %s - %s (v%u)", a->label, item->label, version);
            if (plat_delete_title(item->media, item->tid) != K_OK || plat_title_version(item->media, item->tid, &version)) {
                k_set_error("%s: %s을(를) 지우지 못했습니다", a->label, item->label);
                result = K_ERR;
            }
            continue;
        }
        const u8 *whole = NULL;
        if (item->has_known && st->file_version[i] == item->known_version) {
            if (st->file_size[i] != item->known_size) {
                k_set_error("%s: CIA 파일 크기가 알려진 빌드와 다릅니다(복사가 덜 됐을 수 있습니다): %s", a->label, st->file[i]);
                result = K_ERR;
                break;
            }
            whole = item->known_sha;
        }
        if (plat_install_ready(item->media, st->file_size[i]) != K_OK) {
            result = K_ERR;
            break;
        }
        k_log("설치: %s - %s v%u", a->label, item->label, st->file_version[i]);
        // 설치 창구는 있던 타이틀을 지우고 설치한다: AM은 있는 타이틀 위에 CIA를 받지 않는다(실기 2026-12-01, 지우지 않고 넣으면
        // 쓰기에서 C8E083FC = ｢이미 있음｣). CIA는 창구를 열기 전에 통째로 검사한다(k_install_cia_file).
        result = k_install_cia_file(st->file[i], NULL, whole, item->media, item->tid, &plat_sink, watch);
        u16 version = 0;
        if (result == K_OK && (!plat_title_version(item->media, item->tid, &version) || version != st->file_version[i])) {
            k_set_error("설치는 끝났지만 본체에서 %s v%u이(가) 확인되지 않습니다", item->label, st->file_version[i]);
            result = K_ERR;
        }
        if (result != K_OK && !rollback && item->media == 'N' && !plat_title_version(item->media, item->tid, &version))
            restore_nand_title(a, st, item, watch);
    }
    int scanned = k_scan(s, false);
    if (result != K_OK || scanned != K_OK || a->patch_feature < 0)
        return result != K_OK ? result : scanned;
    if (a->patch_optional && s->feat[a->patch_feature].status == K_ST_BLOCKED)
        return K_OK;
    int conflicts = 0;
    result = rollback ? k_feature_disable(s, a->patch_feature, false, &conflicts)
                      : k_feature_enable(s, a->patch_feature, watch, &conflicts);
    if (result == K_OK && conflicts) {
        k_set_error("CIA 처리는 끝났습니다. 기존 파일과 겹친 Luma 패치 %d개가 남았습니다.", conflicts);
        return K_ERR;
    }
    return result;
}
