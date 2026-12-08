// 타이틀 설치: 닌텐도 업데이트 CDN에서 받거나 SD의 CIA 파일을 읽어, 설치 창구(본체에서는 AM)에 CIA 형태로 흘려 넣는다.
//
// CDN 설치는 PC 도구(k3ee/cia.py build_cia)가 만드는 CIA와 같은 바이트 열을 만든다: 티켓·TMD·콘텐츠는 CDN의 바이트 그대로다.
// 받은 파일마다 패키지 색인에 고정해 둔 크기·SHA-256과 대조하고, 하나라도 다르면 설치를 취소한다(AM은 끝내기 전에는 아무것도 남기지 않는다).
#pragma once
#include "ktypes.h"
#include "pkg.h"
#include <stdio.h>

typedef struct {
    int (*begin)(void *ctx, char media, u64 tid);
    int (*write)(void *ctx, const void *data, u32 size);
    int (*finish)(void *ctx);
    void (*cancel)(void *ctx);
    void *ctx;
} KSink;

typedef struct {
    void (*progress)(void *ctx, u64 done, u64 total);
    bool (*cancelled)(void *ctx);
    void *ctx;
} KWatch;

typedef struct {
    char host[80];
    int port;
    char prefix[80];            // "/ccs/download"
} KCdn;

void k_cdn_default(KCdn *cdn);

typedef int (*KHttpBody)(void *ctx, const u8 *data, size_t size);
// HTTP/1.1 GET. expect_size가 0이 아니면 Content-Length가 같아야 한다. 본문은 body로 흘려 준다.
int k_http_get(const char *host, int port, const char *path, u64 expect_size, KHttpBody body, void *ctx, const KWatch *watch);

int k_install_cdn(const KCdn *cdn, const KTitle *title, const KSink *sink, const KWatch *watch);
// SD의 CIA를 설치한다. sink가 없으면 읽어서 검사만 한다.
// pins가 있으면 CDN 원본과, whole_sha가 있으면 파일 전체 해시와 대조한다.
int k_install_cia_file(const char *path, const KTitle *pins, const u8 *whole_sha, char media, u64 tid, const KSink *sink,
                       const KWatch *watch);
// CIA 파일의 타이틀 ID·버전·크기를 읽는다.
int k_cia_probe(const char *path, u64 *tid, u16 *version, u64 *size);

typedef struct {
    u32 cert_len, tik_len, tmd_len;
    u64 content_len;
    u32 cert_off, tik_off, tmd_off, content_off;
} KCiaLayout;

int k_cia_layout(FILE *file, const char *path, KCiaLayout *layout);
