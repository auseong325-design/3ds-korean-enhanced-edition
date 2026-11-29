#include "manifest.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sha256.h"
#include "util.h"

// ── 아주 작은 JSON 읽기: 이 파일에 필요한 만큼만(객체·배열·문자열, 나머지 값은 건너뛴다) ──
typedef struct {
    const char *p, *end;
    bool bad;
} Json;

static void skip_space(Json *j)
{
    while (j->p < j->end && (*j->p == ' ' || *j->p == '\t' || *j->p == '\r' || *j->p == '\n'))
        j->p++;
}

static bool take(Json *j, char c)
{
    skip_space(j);
    if (j->p < j->end && *j->p == c) {
        j->p++;
        return true;
    }
    return false;
}

// 문자열을 out(cap 바이트)에 풀어 담는다. out이 NULL이면 건너뛰기만 한다.
static bool read_string(Json *j, char *out, size_t cap)
{
    skip_space(j);
    if (j->p >= j->end || *j->p != '"')
        return false;
    j->p++;
    size_t n = 0;
    while (j->p < j->end && *j->p != '"') {
        char c = *j->p++;
        if (c == '\\') {
            if (j->p >= j->end)
                return false;
            c = *j->p++;
            switch (c) {
            case 'n': c = '\n'; break;
            case 't': c = '\t'; break;
            case 'r': c = '\r'; break;
            case 'b': c = '\b'; break;
            case 'f': c = '\f'; break;
            case 'u':                      // 경로·해시에는 나오지 않는다. 자리만 맞춘다
                if (j->end - j->p < 4)
                    return false;
                j->p += 4;
                c = '?';
                break;
            default: break;                // \" \\ \/
            }
        }
        if (out && n + 1 < cap)
            out[n++] = c;
    }
    if (j->p >= j->end)
        return false;
    j->p++;
    if (out)
        out[n] = 0;
    return true;
}

static bool skip_value(Json *j, int depth)
{
    skip_space(j);
    if (j->p >= j->end || depth > 16)
        return false;
    char c = *j->p;
    if (c == '"')
        return read_string(j, NULL, 0);
    if (c == '{' || c == '[') {
        char close = c == '{' ? '}' : ']';
        j->p++;
        if (take(j, close))
            return true;
        do {
            if (c == '{' && (!read_string(j, NULL, 0) || !take(j, ':')))
                return false;
            if (!skip_value(j, depth + 1))
                return false;
        } while (take(j, ','));
        return take(j, close);
    }
    const char *start = j->p;
    while (j->p < j->end && !strchr(",}] \t\r\n", *j->p))
        j->p++;
    return j->p > start;
}

void k_manifest_free(KManifest *m)
{
    for (int i = 0; i < m->count; i++)
        free(m->entry[i].path);
    free(m->entry);
    memset(m, 0, sizeof(*m));
}

static int find_entry(const KManifest *m, const char *path)
{
    for (int i = 0; i < m->count; i++)
        if (!strcmp(m->entry[i].path, path))
            return i;
    return -1;
}

const char *k_manifest_get(const KManifest *m, const char *path)
{
    int i = find_entry(m, path);
    return i < 0 ? NULL : m->entry[i].sha;
}

static int set_hex(KManifest *m, const char *path, const char *hex)
{
    int i = find_entry(m, path);
    if (i < 0) {
        if (m->count == m->cap) {
            int cap = m->cap ? m->cap * 2 : 32;
            KManEntry *grown = realloc(m->entry, (size_t)cap * sizeof(KManEntry));
            if (!grown) {
                k_set_error("메모리가 모자랍니다");
                return K_ERR;
            }
            m->entry = grown;
            m->cap = cap;
        }
        char *copy = malloc(strlen(path) + 1);
        if (!copy) {
            k_set_error("메모리가 모자랍니다");
            return K_ERR;
        }
        strcpy(copy, path);
        i = m->count++;
        m->entry[i].path = copy;
    }
    snprintf(m->entry[i].sha, sizeof(m->entry[i].sha), "%s", hex);
    return K_OK;
}

int k_manifest_set(KManifest *m, const char *path, const u8 sha[32])
{
    char hex[65];
    k_hex(sha, 32, hex);
    return set_hex(m, path, hex);
}

void k_manifest_del(KManifest *m, const char *path)
{
    int i = find_entry(m, path);
    if (i < 0)
        return;
    free(m->entry[i].path);
    m->entry[i] = m->entry[--m->count];
}

static bool parse(Json *j, KManifest *m)
{
    if (!take(j, '{'))
        return false;
    if (take(j, '}'))
        return true;
    do {
        char key[32];
        if (!read_string(j, key, sizeof(key)) || !take(j, ':'))
            return false;
        if (!strcmp(key, "files")) {
            if (!take(j, '{'))
                return false;
            if (take(j, '}'))
                continue;
            do {
                char path[K_PATH_MAX], sha[80];
                if (!read_string(j, path, sizeof(path)) || !take(j, ':') || !read_string(j, sha, sizeof(sha)))
                    return false;
                if (strlen(sha) != 64 || set_hex(m, path, sha) != K_OK)
                    return false;
            } while (take(j, ','));
            if (!take(j, '}'))
                return false;
        } else if (!strcmp(key, "fragments")) {
            if (!take(j, '['))
                return false;
            m->has_fragments = true;
            if (take(j, ']'))
                continue;
            do {
                char name[64];
                if (!read_string(j, name, sizeof(name)))
                    return false;
                if (m->fragment_count < K_MAX_FRAGS && strlen(name) < K_FRAG_NAME)
                    strcpy(m->fragment[m->fragment_count++], name);
            } while (take(j, ','));
            if (!take(j, ']'))
                return false;
        } else if (!skip_value(j, 0)) {
            return false;
        }
    } while (take(j, ','));
    return take(j, '}');
}

int k_manifest_load(const char *path, KManifest *m)
{
    memset(m, 0, sizeof(*m));
    if (!k_exists(path))
        return K_OK;
    u8 *data;
    size_t size;
    if (k_read_file(path, &data, &size, 1024 * 1024) != K_OK)
        return K_ERR;
    Json j = {(const char *)data, (const char *)data + size, false};
    if (size >= 3 && !memcmp(data, "\xEF\xBB\xBF", 3))
        j.p += 3;
    bool ok = parse(&j, m);
    free(data);
    if (!ok) {
        k_manifest_free(m);
        k_set_error("매니페스트를 읽을 수 없습니다: %s", path);
        return K_ERR;
    }
    return K_OK;
}

static int compare_entry(const void *a, const void *b)
{
    return strcmp(((const KManEntry *)a)->path, ((const KManEntry *)b)->path);
}

int k_manifest_save(const char *path, const KManifest *m)
{
    if (m->count == 0)
        return k_remove_file(path);
    size_t cap = 640;
    for (int i = 0; i < m->count; i++)
        cap += strlen(m->entry[i].path) * 2 + 80;
    char *text = malloc(cap);
    KManEntry *sorted = malloc((size_t)m->count * sizeof(KManEntry));
    if (!text || !sorted) {
        free(text);
        free(sorted);
        k_set_error("메모리가 모자랍니다");
        return K_ERR;
    }
    memcpy(sorted, m->entry, (size_t)m->count * sizeof(KManEntry));
    qsort(sorted, (size_t)m->count, sizeof(KManEntry), compare_entry);
    size_t n = 0;
    n += (size_t)snprintf(text + n, cap - n, "{\n  \"files\": {\n");
    for (int i = 0; i < m->count; i++) {
        n += (size_t)snprintf(text + n, cap - n, "    \"");
        for (const char *p = sorted[i].path; *p; p++) {
            if (*p == '"' || *p == '\\')
                text[n++] = '\\';
            text[n++] = *p;
        }
        n += (size_t)snprintf(text + n, cap - n, "\": \"%s\"%s\n", sorted[i].sha, i + 1 < m->count ? "," : "");
    }
    n += (size_t)snprintf(text + n, cap - n, "  },\n  \"fragments\": [");
    for (int i = 0; i < m->fragment_count; i++)
        n += (size_t)snprintf(text + n, cap - n, "%s\"%s\"", i ? ", " : "", m->fragment[i]);
    n += (size_t)snprintf(text + n, cap - n, "]\n}\n");
    int result = k_write_file(path, text, n);
    free(text);
    free(sorted);
    return result;
}
