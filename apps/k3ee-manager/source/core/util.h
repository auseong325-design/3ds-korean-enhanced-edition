// 파일 다루기. 큰 파일도 작은 덩어리로 읽고 쓴다(실기에서 16MB를 한 번에 읽는 호출이 실패한 적이 있다, TESTING T14).
#pragma once
#include "ktypes.h"

#define K_IO_CHUNK (128 * 1024)

void k_join(char *out, const char *a, const char *b);            // out(K_PATH_MAX) = a + "/" + b
bool k_exists(const char *path);
bool k_is_dir(const char *path);
bool k_dir_has_entries(const char *path);                       // 폴더이고 안에 무엇이든 있다
int k_read_file(const char *path, u8 **data, size_t *size, size_t max);   // *data는 free()로 푼다. 없으면 K_ERR
int k_sha_file(const char *path, u8 sha[32], u64 *size);
int k_write_file(const char *path, const void *data, size_t size);        // 폴더를 만들고, 쓴 뒤 다시 읽어 확인한다
int k_copy_file(const char *src, const char *dst, const u8 *expect_sha);  // 덩어리 복사 + 다시 읽어 확인
int k_copy_file_progress(const char *src, const char *dst, const u8 *expect_sha,
                         int (*copied)(void *ctx, size_t size), void *ctx);
int k_mkdirs(const char *dir);
int k_mkdirs_for(const char *file);
int k_remove_file(const char *path);                             // 없으면 성공
int k_move(const char *src, const char *dst);                    // 이름 바꾸기. 안 되면 복사 후 삭제
void k_prune_empty(const char *dir, const char *stop);           // dir부터 위로, 빈 폴더를 지운다(stop은 남긴다)
int k_remove_tree(const char *dir);                              // 폴더째 지운다
int k_move_tree(const char *src, const char *dst);               // 폴더째 옮긴다

typedef void (*KDirFn)(void *ctx, const char *name, bool is_dir);
int k_list_dir(const char *dir, KDirFn fn, void *ctx);           // . 과 .. 는 빼고 부른다
