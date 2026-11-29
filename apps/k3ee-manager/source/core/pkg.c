#include "pkg.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sha256.h"
#include "util.h"

// 한 줄을 공백으로 나눈다. 마지막 칸(want번째)은 줄 끝까지다. 칸 수를 돌려준다.
static int split(char *line, char **field, int want)
{
    int n = 0;
    char *p = line;
    while (n < want) {
        while (*p == ' ')
            p++;
        if (!*p)
            break;
        field[n++] = p;
        if (n == want)
            break;
        while (*p && *p != ' ')
            p++;
        if (*p)
            *p++ = 0;
    }
    return n;
}

static bool parse_u64(const char *text, int base, u64 *out)
{
    char *end;
    if (!*text)
        return false;
    *out = strtoull(text, &end, base);
    return *end == 0;
}

static bool parse_tid(const char *text, u64 *out)
{
    return strlen(text) == 16 && parse_u64(text, 16, out);
}

static bool parse_media(const char *text, char *out)
{
    if ((text[0] != 'N' && text[0] != 'S') || text[1])
        return false;
    *out = text[0];
    return true;
}

static void copy_text(char *dst, size_t cap, const char *src)
{
    snprintf(dst, cap, "%s", src);
}

int k_pkg_find_title(const KPackage *pkg, u64 tid)
{
    for (int i = 0; i < pkg->title_count; i++)
        if (pkg->title[i].tid == tid)
            return i;
    return -1;
}

static int find_module(const KPackage *pkg, const char *name)
{
    for (int i = 0; i < pkg->module_count; i++)
        if (!strcmp(pkg->module[i].name, name))
            return i;
    return -1;
}

static int find_feature(const KPackage *pkg, const char *id)
{
    for (int i = 0; i < pkg->feature_count; i++)
        if (!strcmp(pkg->feature[i].id, id))
            return i;
    return -1;
}

void k_pkg_free(KPackage *pkg)
{
    for (int i = 0; i < pkg->module_count; i++) {
        KModule *m = &pkg->module[i];
        for (int k = 0; k < m->file_count; k++)
            free(m->file[k].path);
        free(m->file);
        m->file = NULL;
        m->file_count = m->file_cap = 0;
    }
}

void k_pkg_frag_path(const KPackage *pkg, const KModule *m, int frag, char *out)
{
    snprintf(out, K_PATH_MAX, "%s/frags/%s/%s.ips", pkg->root, m->name, m->frag[frag].name);
}

void k_pkg_file_path(const KPackage *pkg, const KModule *m, const KFile *f, char *out)
{
    snprintf(out, K_PATH_MAX, "%s/files/%s/%s", pkg->root, m->name, f->path);
}

// 필요한 기능(R)은 뒤에 나오는 기능을 가리킬 수 있어, 이름을 모아 두었다가 끝에서 잇는다
typedef struct {
    int feature;
    char id[K_FRAG_NAME];
} PendingRequire;

static bool parse_line(KPackage *pkg, char *line, int *version, PendingRequire *pending, int *pending_count,
                       char **text_slot_summary, char **text_slot_note)
{
    char *f[8];
    char kind = line[0];
    if (line[1] != ' ' && strncmp(line, "k3ee-pkg ", 9) && strncmp(line, "build ", 6))
        return false;
    if (!strncmp(line, "k3ee-pkg ", 9)) {
        *version = atoi(line + 9);
        return *version == 1;
    }
    if (!strncmp(line, "build ", 6)) {
        copy_text(pkg->build, sizeof(pkg->build), line + 6);
        return true;
    }
    char *rest = line + 2;
    KTitle *title = pkg->title_count ? &pkg->title[pkg->title_count - 1] : NULL;
    KModule *module = pkg->module_count ? &pkg->module[pkg->module_count - 1] : NULL;
    KFeature *feature = pkg->feature_count ? &pkg->feature[pkg->feature_count - 1] : NULL;
    KCiaFeature *cia = pkg->cia_count ? &pkg->cia[pkg->cia_count - 1] : NULL;
    u64 number;
    switch (kind) {
    case 'T': {
        if (pkg->title_count >= K_MAX_TITLES || split(rest, f, 5) != 5)
            return false;
        KTitle *t = &pkg->title[pkg->title_count];
        memset(t, 0, sizeof(*t));
        if (!parse_tid(f[0], &t->tid) || !parse_u64(f[1], 10, &number) || number > 0xFFFF || !parse_media(f[2], &t->media) ||
            !parse_u64(f[3], 10, &t->total))
            return false;
        t->version = (u16)number;
        copy_text(t->name, sizeof(t->name), f[4]);
        pkg->title_count++;
        return true;
    }
    case 't': {
        u64 tmd_size, cetk_size;
        if (!title || split(rest, f, 4) != 4 || !parse_u64(f[0], 10, &tmd_size) || !k_unhex(f[1], title->tmd_sha, 32) ||
            !parse_u64(f[2], 10, &cetk_size) || !k_unhex(f[3], title->cetk_sha, 32))
            return false;
        title->tmd_size = (u32)tmd_size;
        title->cetk_size = (u32)cetk_size;
        return true;
    }
    case 'c': {
        if (!title || title->content_count >= K_MAX_CONTENTS || split(rest, f, 4) != 4 || strlen(f[0]) != 8)
            return false;
        KContent *c = &title->content[title->content_count];
        copy_text(c->id, sizeof(c->id), f[0]);
        if (!parse_u64(f[1], 10, &number) || number > 0xFFFF || !parse_u64(f[2], 10, &c->size) || !k_unhex(f[3], c->sha, 32))
            return false;
        c->index = (u16)number;
        title->content_count++;
        return true;
    }
    case 'M': {
        if (pkg->module_count >= K_MAX_MODULES || split(rest, f, 6) != 6 || strlen(f[0]) >= K_FRAG_NAME)
            return false;
        KModule *m = &pkg->module[pkg->module_count];
        memset(m, 0, sizeof(*m));
        strcpy(m->name, f[0]);
        if (!parse_tid(f[1], &m->luma_tid) || !parse_tid(f[2], &m->target_tid) || !parse_u64(f[3], 10, &number) ||
            number > 0xFFFF || !parse_media(f[4], &m->target_media))
            return false;
        m->target_version = (u16)number;
        copy_text(m->label, sizeof(m->label), f[5]);
        pkg->module_count++;
        return true;
    }
    case 'F': {
        if (!module || split(rest, f, 3) != 3)
            return false;
        if (module->file_count == module->file_cap) {
            int cap = module->file_cap ? module->file_cap * 2 : 16;
            KFile *grown = realloc(module->file, (size_t)cap * sizeof(KFile));
            if (!grown)
                return false;
            module->file = grown;
            module->file_cap = cap;
        }
        KFile *file = &module->file[module->file_count];
        if (!parse_u64(f[0], 10, &number) || !k_unhex(f[1], file->sha, 32) || strstr(f[2], "..") || f[2][0] == '/')
            return false;
        file->size = (u32)number;
        file->path = malloc(strlen(f[2]) + 1);
        if (!file->path)
            return false;
        strcpy(file->path, f[2]);
        module->file_count++;
        return true;
    }
    case 'G': {
        if (!module || module->frag_count >= K_MAX_FRAGS || split(rest, f, 3) != 3 || strlen(f[0]) >= K_FRAG_NAME)
            return false;
        KFrag *frag = &module->frag[module->frag_count];
        strcpy(frag->name, f[0]);
        if (!parse_u64(f[1], 10, &number) || !k_unhex(f[2], frag->sha, 32))
            return false;
        frag->size = (u32)number;
        module->frag_count++;
        return true;
    }
    case 'I': {
        u64 tid;
        if (!module || module->install_count >= K_MAX_INSTALLS || !parse_tid(rest, &tid))
            return false;
        int index = k_pkg_find_title(pkg, tid);
        if (index < 0)
            return false;
        module->install[module->install_count++] = index;
        return true;
    }
    case 'E': {
        if (pkg->feature_count >= K_MAX_FEATURES || split(rest, f, 3) != 3 || strlen(f[0]) >= K_FRAG_NAME)
            return false;
        KFeature *e = &pkg->feature[pkg->feature_count];
        memset(e, 0, sizeof(*e));
        strcpy(e->id, f[0]);
        e->recommended = strchr(f[1], 'r') != NULL;
        e->new3ds = strchr(f[1], 'n') != NULL;
        copy_text(e->label, sizeof(e->label), f[2]);
        pkg->feature_count++;
        *text_slot_summary = e->summary;
        *text_slot_note = e->note;
        return true;
    }
    case 's':
        if (!*text_slot_summary)
            return false;
        copy_text(*text_slot_summary, K_TEXT, rest);
        return true;
    case 'n':
        if (!*text_slot_note)
            return false;
        copy_text(*text_slot_note, K_TEXT, rest);
        return true;
    case 'P': {
        if (!feature || feature->part_count >= K_MAX_PARTS || split(rest, f, 2) != 2)
            return false;
        int index = find_module(pkg, f[0]);
        if (index < 0)
            return false;
        KPart *part = &feature->part[feature->part_count];
        part->module = index;
        part->frags = 0;
        const KModule *m = &pkg->module[index];
        if (!strcmp(f[1], "*")) {
            part->frags = (1u << m->frag_count) - 1;
        } else if (strcmp(f[1], "-")) {
            char *name = strtok(f[1], ",");
            while (name) {
                int k;
                for (k = 0; k < m->frag_count; k++)
                    if (!strcmp(m->frag[k].name, name))
                        break;
                if (k == m->frag_count)
                    return false;
                part->frags |= 1u << k;
                name = strtok(NULL, ",");
            }
        }
        feature->part_count++;
        return true;
    }
    case 'R':
        if (!feature || *pending_count >= K_MAX_FEATURES * K_MAX_REQUIRES || strlen(rest) >= K_FRAG_NAME)
            return false;
        pending[*pending_count].feature = pkg->feature_count - 1;
        strcpy(pending[*pending_count].id, rest);
        ++*pending_count;
        return true;
    case 'U':
        return feature && split(rest, f, 2) == 2 && parse_tid(f[0], &feature->need_tid) && parse_media(f[1], &feature->need_media);
    case 'A': {
        if (pkg->cia_count >= K_MAX_CIA_FEATURES || split(rest, f, 2) != 2 || strlen(f[0]) >= K_FRAG_NAME)
            return false;
        KCiaFeature *a = &pkg->cia[pkg->cia_count];
        memset(a, 0, sizeof(*a));
        strcpy(a->id, f[0]);
        copy_text(a->label, sizeof(a->label), f[1]);
        pkg->cia_count++;
        *text_slot_summary = a->summary;
        *text_slot_note = a->note;
        return true;
    }
    case 'B':
        return cia && split(rest, f, 2) == 2 && parse_tid(f[0], &cia->base_tid) && parse_media(f[1], &cia->base_media);
    case 'J':
    case 'L': {
        int want = kind == 'J' ? 4 : 5;
        if (!cia || cia->item_count >= K_MAX_CIA_ITEMS || split(rest, f, want) != want)
            return false;
        KCiaItem *item = &cia->item[cia->item_count];
        memset(item, 0, sizeof(*item));
        if (!parse_tid(f[0], &item->tid) || !parse_media(f[1], &item->media))
            return false;
        int k = 2;
        if (kind == 'L') {
            if (!parse_u64(f[k++], 10, &number) || number > 0xFFFF)
                return false;
            item->rollback = true;
            item->version = (u16)number;
        }
        if (strlen(f[k]) >= sizeof(item->dir) || strstr(f[k], ".."))
            return false;
        strcpy(item->dir, f[k++]);
        copy_text(item->label, sizeof(item->label), f[k]);
        cia->item_count++;
        return true;
    }
    case 'K': {
        if (!cia || !cia->item_count || split(rest, f, 3) != 3)
            return false;
        KCiaItem *item = &cia->item[cia->item_count - 1];
        if (!parse_u64(f[0], 10, &number) || number > 0xFFFF || !parse_u64(f[1], 10, &item->known_size) ||
            !k_unhex(f[2], item->known_sha, 32))
            return false;
        item->known_version = (u16)number;
        item->has_known = true;
        return true;
    }
    case 'W':                   // CIA 기능: New 닌텐도 3DS 전용  W -
        if (!cia || strcmp(rest, "-"))
            return false;
        cia->new3ds = true;
        return true;
    case 'm':                   // CIA 기능: 되돌리기 확인 문구
        if (!cia)
            return false;
        copy_text(cia->rollback_note, K_TEXT, rest);
        return true;
    case 'D': {                 // 되돌리기: 이 타이틀을 지운다  D <TID> <매체> <이름>
        if (!cia || cia->item_count >= K_MAX_CIA_ITEMS || split(rest, f, 3) != 3)
            return false;
        KCiaItem *item = &cia->item[cia->item_count];
        memset(item, 0, sizeof(*item));
        if (!parse_tid(f[0], &item->tid) || !parse_media(f[1], &item->media))
            return false;
        item->rollback = true;
        item->remove = true;
        copy_text(item->label, sizeof(item->label), f[2]);
        cia->item_count++;
        return true;
    }
    case 'X':
        return cia && cia->stale_count < K_MAX_STALE && parse_tid(rest, &cia->stale[cia->stale_count]) && ++cia->stale_count;
    case 'V': {                 // 실기에서 확인한 Luma 버전  V 13.5.0
        unsigned major, minor, build;
        char tail;
        if (pkg->luma_tested_count >= K_MAX_LUMA || sscanf(rest, "%u.%u.%u%c", &major, &minor, &build, &tail) != 3 ||
            major > 255 || minor > 255 || build > 255)
            return false;
        pkg->luma_tested[pkg->luma_tested_count++] = (u32)major << 16 | (u32)minor << 8 | (u32)build;
        return true;
    }
    case 'O': {
        if (pkg->other_count >= K_MAX_OTHERS || split(rest, f, 2) != 2 || strlen(f[0]) >= sizeof(pkg->other[0].path))
            return false;
        strcpy(pkg->other[pkg->other_count].path, f[0]);
        copy_text(pkg->other[pkg->other_count].label, K_LABEL, f[1]);
        pkg->other_count++;
        return true;
    }
    default:
        return false;
    }
}

int k_pkg_load(const char *root, KPackage *pkg)
{
    memset(pkg, 0, sizeof(*pkg));
    snprintf(pkg->root, sizeof(pkg->root), "%s", root);
    char path[K_PATH_MAX];
    k_join(path, root, "index.txt");
    u8 *data;
    size_t size;
    if (k_read_file(path, &data, &size, 1024 * 1024) != K_OK)
        return K_ERR;
    // 줄 끝을 0으로 바꿔 가며 읽으므로 끝에 0 하나를 더 둔다
    u8 *text = realloc(data, size + 1);
    if (!text) {
        free(data);
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    text[size] = 0;
    PendingRequire *pending = calloc(K_MAX_FEATURES * K_MAX_REQUIRES, sizeof(PendingRequire));
    int pending_count = 0, version = 0, line_number = 0;
    char *summary = NULL, *note = NULL;
    bool ok = pending != NULL;
    char *line = (char *)text;
    while (ok && *line) {
        char *end = strchr(line, '\n');
        if (end)
            *end = 0;
        size_t len = strlen(line);
        if (len && line[len - 1] == '\r')
            line[len - 1] = 0;
        line_number++;
        if (*line && !parse_line(pkg, line, &version, pending, &pending_count, &summary, &note))
            ok = false;
        if (!end)
            break;
        line = end + 1;
    }
    for (int i = 0; ok && i < pending_count; i++) {
        KFeature *feature = &pkg->feature[pending[i].feature];
        int index = find_feature(pkg, pending[i].id);
        if (index < 0 || feature->require_count >= K_MAX_REQUIRES)
            ok = false;
        else
            feature->require[feature->require_count++] = index;
    }
    free(pending);
    free(text);
    if (!ok || version != 1) {
        k_pkg_free(pkg);
        k_set_error("패키지 색인을 읽을 수 없습니다(%d번째 줄)", line_number);
        return K_ERR;
    }
    return K_OK;
}
