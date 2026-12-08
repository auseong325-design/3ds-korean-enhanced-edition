#include "backups.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#define DELETE_SUFFIX ".deleting"
#define PARTIAL_SUFFIX ".partial"

// 실제 SD는 FAT다. 호스트에서는 심볼릭 링크를 디렉터리로 따라가지 않는다.
static int path_stat(const char *path, struct stat *st)
{
#ifdef __3DS__
    return stat(path, st);
#else
    return lstat(path, st);
#endif
}

static bool is_dir(const char *path)
{
    struct stat st;
    return path_stat(path, &st) == 0 && S_ISDIR(st.st_mode);
}

static bool short_id(const char *id)
{
    return strlen(id) < K_FRAG_NAME && strspn(id, "abcdefghijklmnopqrstuvwxyz0123456789-_") == strlen(id);
}

static size_t stamp_length(const char *name)
{
    if (!strncmp(name, "backup", 6))
        return 6;  // 이전 빌드에서 RTC를 읽을 수 없을 때 사용한 이름
    return strlen(name) >= 15 && name[8] == '-' && strspn(name, "0123456789") == 8 &&
        strspn(name + 9, "0123456789") == 6 ? 15 : 0;
}

static bool snapshot_name(const char *name)
{
    size_t base = stamp_length(name), length = strlen(name);
    if (!base)
        return false;
    if (length == base)
        return true;
    return length >= base + 2 && length <= base + 4 && name[base] == '-' &&
        strspn(name + base + 1, "0123456789") == length - base - 1;
}

static int check_root(const char *path)
{
    struct stat st;
    if (path_stat(path, &st) == 0 ? S_ISDIR(st.st_mode) : errno == ENOENT)
        return K_OK;
    k_set_error("관리 앱의 백업 경로가 폴더가 아닙니다: %s", path);
    return K_ERR;
}

static int backup_root(const char *sd, const char *set, char out[K_PATH_MAX])
{
    if (!short_id(set) || strlen(sd) + strlen("/k3ee/save-backup/") + strlen(set) +
        K_BACKUP_NAME + sizeof(DELETE_SUFFIX) >= K_PATH_MAX) {
        k_set_error("백업 경로가 너무 길거나 이름이 잘못되었습니다");
        return K_ERR;
    }
    if (*set)
        snprintf(out, K_PATH_MAX, "%s/k3ee/save-backup/%s", sd, set);
    else
        k_join(out, sd, "k3ee/backup");
    return K_OK;
}

static int checked_root(const char *sd, const char *set, char out[K_PATH_MAX])
{
    char parent[K_PATH_MAX];
    if (backup_root(sd, set, out) != K_OK)
        return K_ERR;
    k_join(parent, sd, "k3ee");
    if (check_root(parent) != K_OK)
        return K_ERR;
    if (*set) {
        k_join(parent, sd, "k3ee/save-backup");
        if (check_root(parent) != K_OK)
            return K_ERR;
    }
    return check_root(out);
}

int k_backup_path(const char *sd, const KBackup *item, char out[K_PATH_MAX])
{
    char root[K_PATH_MAX];
    if (!snapshot_name(item->name)) {
        k_set_error("백업 이름이 잘못되었습니다");
        return K_ERR;
    }
    if (backup_root(sd, item->set, root) != K_OK)
        return K_ERR;
    snprintf(out, K_PATH_MAX, "%s/%s%s", root, item->name, item->deleting ? DELETE_SUFFIX : "");
    return K_OK;
}

static bool managed(const char *path, const KBackup *item)
{
    if (!is_dir(path))
        return false;
    if (item->deleting)
        return true;
    char marker[K_PATH_MAX];
    struct stat st;
    k_join(marker, path, *item->set ? "manifest.txt" : "luma");
    if (path_stat(marker, &st) != 0)
        return false;
    if (!*item->set)
        return S_ISDIR(st.st_mode);
    if (!S_ISREG(st.st_mode))
        return false;
    FILE *manifest = fopen(marker, "rb");
    if (!manifest)
        return false;
    char line[160], set_line[K_FRAG_NAME + 7];
    snprintf(set_line, sizeof(set_line), "set %s", item->set);
    bool ours = fgets(line, sizeof(line), manifest) && !strncmp(line, "# k3ee ", 7) &&
                fgets(line, sizeof(line), manifest);
    fclose(manifest);
    if (!ours)
        return false;
    line[strcspn(line, "\r\n")] = 0;
    return !strcmp(line, set_line);
}

typedef struct {
    const char *sd, *set;
    KBackup *items;
    size_t count, capacity;
    int result;
} List;

static void list_item(void *context, const char *name, bool is_directory)
{
    List *list = context;
    size_t n = strlen(name);
    bool deleting = n >= sizeof(DELETE_SUFFIX) &&
        !strcmp(name + n - sizeof(DELETE_SUFFIX) + 1, DELETE_SUFFIX);
    if (deleting)
        n -= sizeof(DELETE_SUFFIX) - 1;
    if (!is_directory || n >= K_BACKUP_NAME || list->result != K_OK)
        return;
    KBackup item = {.deleting = deleting};
    memcpy(item.name, name, n);
    snprintf(item.set, sizeof(item.set), "%s", list->set);
    if (!snapshot_name(item.name))
        return;
    char path[K_PATH_MAX];
    if (k_backup_path(list->sd, &item, path) != K_OK || !managed(path, &item))
        return;
    if (list->count == list->capacity) {
        size_t size = list->capacity ? list->capacity * 2 : 16;
        KBackup *items = realloc(list->items, size * sizeof(*items));
        if (!items) {
            k_set_error("백업 목록을 읽을 메모리가 부족합니다");
            list->result = K_ERR;
            return;
        }
        list->items = items;
        list->capacity = size;
    }
    list->items[list->count++] = item;
}

static int order_items(const void *a, const void *b)
{
    const KBackup *left = a, *right = b;
    size_t base = stamp_length(left->name);
    if (base != stamp_length(right->name))
        return base == 15 ? -1 : 1;
    int order = strncmp(right->name, left->name, base);
    if (order)
        return order;
    order = (right->name[base] ? atoi(right->name + base + 1) : 1) -
            (left->name[base] ? atoi(left->name + base + 1) : 1);
    if (order)
        return order > 0 ? 1 : -1;
    return strcmp(left->set, right->set);
}

int k_backup_list(const char *sd, const KPackage *pkg, KBackup **items, size_t *count)
{
    List list = {.sd = sd};
    *items = NULL;
    *count = 0;
    for (int i = -1; i < pkg->save_count && list.result == K_OK; i++) {
        list.set = i < 0 ? "" : pkg->save[i].id;
        char root[K_PATH_MAX];
        list.result = checked_root(sd, list.set, root);
        if (list.result == K_OK && is_dir(root) && k_list_dir(root, list_item, &list) != K_OK) {
            k_set_error("백업 목록을 읽지 못했습니다: %s", root);
            list.result = K_ERR;
        }
    }
    if (list.result != K_OK) {
        free(list.items);
        return K_ERR;
    }
    if (list.count > 1)
        qsort(list.items, list.count, sizeof(*list.items), order_items);
    *items = list.items;
    *count = list.count;
    return K_OK;
}

typedef struct {
    const KWatch *watch;
    u64 bytes, total;
} BackupProgress;

typedef struct {
    const char *source, *dest;
    BackupProgress *progress;
    int depth, result;
} Tree;

static int walk(const char *source, const char *dest, int depth, BackupProgress *progress);

static int copied_chunk(void *context, size_t size)
{
    BackupProgress *progress = context;
    progress->bytes += size;
    if (progress->watch && progress->watch->progress)
        progress->watch->progress(progress->watch->ctx, progress->bytes, progress->total);
    return progress->watch && progress->watch->cancelled && progress->watch->cancelled(progress->watch->ctx)
        ? K_CANCELLED : K_OK;
}

static void walk_item(void *context, const char *name, bool directory)
{
    (void)directory;
    Tree *tree = context;
    if (tree->result != K_OK)
        return;
    BackupProgress *progress = tree->progress;
    if (progress->watch && progress->watch->cancelled && progress->watch->cancelled(progress->watch->ctx)) {
        tree->result = K_CANCELLED;
        return;
    }
    char src[K_PATH_MAX], dst[K_PATH_MAX];
    struct stat st;
    if (strlen(name) >= 128 || strlen(tree->source) + strlen(name) + 1 >= sizeof(src) ||
        (tree->dest && strlen(tree->dest) + strlen(name) + 9 >= sizeof(dst))) {
        k_set_error("백업 안에 경로가 너무 긴 파일이 있습니다");
        tree->result = K_ERR;
        return;
    }
    k_join(src, tree->source, name);
    if (tree->dest)
        k_join(dst, tree->dest, name);
    if (path_stat(src, &st) != 0 || (!S_ISDIR(st.st_mode) && !S_ISREG(st.st_mode))) {
        k_set_error("백업 안의 파일 종류나 경로를 확인할 수 없습니다: %s", src);
        tree->result = K_ERR;
    } else if (S_ISDIR(st.st_mode)) {
        tree->result = walk(src, tree->dest ? dst : NULL, tree->depth + 1, progress);
    } else if (tree->dest) {
        tree->result = k_copy_file_progress(src, dst, NULL, copied_chunk, progress);
    } else {
        progress->bytes += (u64)st.st_size;
    }
}

static int walk(const char *source, const char *dest, int depth, BackupProgress *progress)
{
    if (depth > 16 || !is_dir(source)) {
        k_set_error("백업 안의 폴더를 확인할 수 없습니다: %s", source);
        return K_ERR;
    }
    if (dest && k_mkdirs(dest) != K_OK)
        return K_ERR;
    Tree tree = {source, dest, progress, depth, K_OK};
    if (k_list_dir(source, walk_item, &tree) != K_OK) {
        k_set_error("백업 안의 파일 목록을 읽지 못했습니다: %s", source);
        return K_ERR;
    }
    return tree.result;
}

static int find_backup(const char *sd, const KBackup *item, char path[K_PATH_MAX])
{
    char root[K_PATH_MAX];
    if (checked_root(sd, item->set, root) != K_OK || k_backup_path(sd, item, path) != K_OK)
        return K_ERR;
    if (!managed(path, item)) {
        k_set_error("이 관리 앱의 백업 폴더를 찾지 못했습니다: %s", path);
        return K_ERR;
    }
    return K_OK;
}

int k_backup_copy(const char *sd, const KBackup *item, const char *stamp, const KWatch *watch, KBackup *copy)
{
    char source[K_PATH_MAX], target[K_PATH_MAX], partial[K_PATH_MAX], deleting[K_PATH_MAX];
    if (item->deleting || !snapshot_name(stamp) || strlen(stamp) != stamp_length(stamp)) {
        k_set_error("이 백업을 복제할 수 없습니다");
        return K_ERR;
    }
    if (find_backup(sd, item, source) != K_OK)
        return K_ERR;
    BackupProgress progress = {.watch = watch};
    int result = walk(source, NULL, 0, &progress);
    if (result != K_OK)
        return result;
    if (plat_sd_ready(progress.bytes + 64 * 1024) != K_OK)
        return K_ERR;
    KBackup next = *item;
    struct stat st;
    for (int i = 1; i <= 999; i++) {
        if (i == 1)
            snprintf(next.name, sizeof(next.name), "%s", stamp);
        else
            snprintf(next.name, sizeof(next.name), "%s-%d", stamp, i);
        if (k_backup_path(sd, &next, target) != K_OK)
            return K_ERR;
        snprintf(partial, sizeof(partial), "%s" PARTIAL_SUFFIX, target);
        snprintf(deleting, sizeof(deleting), "%s" DELETE_SUFFIX, target);
        if (path_stat(target, &st) != 0 && errno == ENOENT &&
            path_stat(partial, &st) != 0 && errno == ENOENT &&
            path_stat(deleting, &st) != 0 && errno == ENOENT)
            break;
        if (i == 999) {
            k_set_error("새 백업 폴더 이름을 정하지 못했습니다");
            return K_ERR;
        }
    }

    progress.total = progress.bytes;
    progress.bytes = 0;
    if (mkdir(partial, 0777) != 0) {
        k_set_error("임시 백업 폴더를 만들지 못했습니다: %s", partial);
        return K_ERR;
    }
    result = walk(source, partial, 0, &progress);
    if (result == K_OK && watch && watch->cancelled && watch->cancelled(watch->ctx))
        result = K_CANCELLED;
    if (result == K_OK && (progress.bytes != progress.total || rename(partial, target) != 0)) {
        k_set_error("복제한 백업을 확정하지 못했습니다: %s", target);
        result = K_ERR;
    }
    if (result == K_OK) {
        *copy = next;
    } else if (k_remove_tree(partial) != K_OK) {
        k_set_error("만들던 백업 폴더를 지우지 못했습니다: %s", partial);
        result = K_ERR;
    }
    return result;
}

int k_backup_delete(const char *sd, const KBackup *item)
{
    char path[K_PATH_MAX], deleting[K_PATH_MAX];
    BackupProgress progress = {0};
    if (find_backup(sd, item, path) != K_OK || walk(path, NULL, 0, &progress) != K_OK)
        return K_ERR;
    if (item->deleting)
        return k_remove_tree(path);
    KBackup moved = *item;
    moved.deleting = true;
    if (k_backup_path(sd, &moved, deleting) != K_OK)
        return K_ERR;
    struct stat st;
    if (path_stat(deleting, &st) == 0 || errno != ENOENT || rename(path, deleting) != 0) {
        k_set_error("삭제할 백업 폴더를 준비하지 못했습니다: %s", path);
        return K_ERR;
    }
    return k_remove_tree(deleting);
}
