// 아주 작은 HTTP/1.1 GET. 닌텐도 업데이트 CDN(평문 HTTP, Content-Length 있음)에서 시스템 타이틀 파일을 받는 데만 쓴다.
// 본체의 http 모듈(httpc)을 쓰지 않고 소켓으로 직접 받는다: Nimbus의 http 패치는 Pretendo 계정일 때 닌텐도 주소를
// Pretendo 주소로 바꾸므로(TESTING T15), httpc로 받으면 이 요청이 Pretendo 서버로 가 버린다.
// 실패해도 스스로 다시 시도하지 않는다.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#include "install.h"

#define CONNECT_TIMEOUT_MS 15000
#define IO_TIMEOUT_MS 20000
#define HEADER_MAX 4096

static u8 g_recv[32 * 1024];

static bool cancelled(const KWatch *watch)
{
    return watch && watch->cancelled && watch->cancelled(watch->ctx);
}

static long long now_ms(void)
{
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (long long)tv.tv_sec * 1000 + tv.tv_usec / 1000;
}

// 소켓은 막히지 않는 모드다. 송수신은 모두 "마감 시각까지 되풀이"로 한다: poll은 기다리는 수단일 뿐이고,
// poll이 곧바로 돌아오거나 오류를 내는 환경에서도 마감 시각과 취소 확인으로 반드시 끝난다(무한 대기 없음).
static void wait_socket(int fd, short events)
{
    struct pollfd p = {fd, events, 0};
    poll(&p, 1, 200);
}

// connecting이면 아직 연결 중이라는 오류도 기다린다(첫 보내기)
static int send_all(int fd, const char *data, size_t size, int timeout_ms, const KWatch *watch)
{
    long long deadline = now_ms() + timeout_ms;
    while (size) {
        if (cancelled(watch))
            return K_CANCELLED;
        if (now_ms() > deadline) {
            k_set_error("서버에 연결하지 못했습니다(시간 초과). 인터넷 연결을 확인하십시오");
            return K_ERR;
        }
        wait_socket(fd, POLLOUT);
        ssize_t n = send(fd, data, size, 0);
        if (n < 0) {
            if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR || errno == EINPROGRESS || errno == ENOTCONN ||
                errno == EALREADY)
                continue;
            k_set_error("서버에 연결하지 못했습니다(%d)", errno);
            return K_ERR;
        }
        data += n;
        size -= (size_t)n;
        deadline = now_ms() + timeout_ms;
    }
    return K_OK;
}

// 받은 바이트 수(0 = 서버가 닫음), K_ERR, K_CANCELLED
static int recv_some(int fd, u8 *buf, size_t cap, const KWatch *watch)
{
    long long deadline = now_ms() + IO_TIMEOUT_MS;
    for (;;) {
        if (cancelled(watch))
            return K_CANCELLED;
        if (now_ms() > deadline) {
            k_set_error("서버가 응답하지 않습니다(받기 시간 초과)");
            return K_ERR;
        }
        wait_socket(fd, POLLIN);
        ssize_t n = recv(fd, buf, cap, 0);
        if (n < 0) {
            if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)
                continue;
            k_set_error("받는 중 연결이 끊겼습니다(%d)", errno);
            return K_ERR;
        }
        return (int)n;
    }
}

static int open_socket(const char *host, int port, const KWatch *watch)
{
    struct hostent *entry = gethostbyname(host);
    if (!entry || !entry->h_addr_list || !entry->h_addr_list[0] || entry->h_length != 4) {
        k_set_error("서버 주소를 찾지 못했습니다(인터넷 연결 확인): %s", host);
        return K_ERR;
    }
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) {
        k_set_error("소켓을 만들 수 없습니다(%d)", errno);
        return K_ERR;
    }
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((u16)port);
    memcpy(&addr.sin_addr, entry->h_addr_list[0], 4);
    int flags = fcntl(fd, F_GETFL, 0);
    fcntl(fd, F_SETFL, (flags < 0 ? 0 : flags) | O_NONBLOCK);
    if (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0 && errno != EINPROGRESS && errno != EWOULDBLOCK &&
        errno != EALREADY && errno != EINTR && errno != EISCONN) {
        k_set_error("서버에 연결하지 못했습니다(%d)", errno);
        close(fd);
        return K_ERR;
    }
    (void)watch;
    return fd;          // 연결이 끝났는지는 첫 보내기(send_all)가 마감 시각까지 기다리며 확인한다
}

int k_http_get(const char *host, int port, const char *path, u64 expect_size, KHttpBody body, void *ctx, const KWatch *watch)
{
    int fd = open_socket(host, port, watch);
    if (fd < 0)
        return fd;
    char request[512];
    int request_len = snprintf(request, sizeof(request),
                               "GET %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: k3ee/1.0\r\nAccept: */*\r\nConnection: close\r\n\r\n",
                               path, host);
    int result = K_ERR;
    if (request_len > 0 && (size_t)request_len < sizeof(request))
        result = send_all(fd, request, (size_t)request_len, CONNECT_TIMEOUT_MS, watch);
    else
        k_set_error("요청 주소가 너무 깁니다");

    // 머리: 빈 줄이 나올 때까지
    char header[HEADER_MAX + 1];
    size_t have = 0, body_start = 0;
    while (result == K_OK && !body_start) {
        if (have == HEADER_MAX) {
            k_set_error("서버 응답이 예상과 다릅니다(머리가 너무 깁니다)");
            result = K_ERR;
            break;
        }
        int n = recv_some(fd, (u8 *)header + have, HEADER_MAX - have, watch);
        if (n <= 0) {
            if (n == 0)
                k_set_error("서버가 응답 없이 연결을 닫았습니다");
            result = n == K_CANCELLED ? K_CANCELLED : K_ERR;
            break;
        }
        have += (size_t)n;
        header[have] = 0;
        char *end = strstr(header, "\r\n\r\n");
        if (end)
            body_start = (size_t)(end - header) + 4;
    }
    u64 length = 0;
    bool has_length = false;
    if (result == K_OK) {
        int status = 0;
        if (sscanf(header, "HTTP/%*d.%*d %d", &status) != 1)
            status = -1;
        if (status != 200) {
            if (status == 404)
                k_set_error("서버에 파일이 없습니다(404): %s", path);
            else
                k_set_error("서버가 오류를 돌려줬습니다(%d): %s", status, path);
            result = K_ERR;
        }
        header[body_start - 2] = 0;                   // 머리 줄만 훑는다(본문은 body_start부터라 건드리지 않는다)
        char *line = header;
        while (result == K_OK && line && *line) {
            char *next = strstr(line, "\r\n");
            if (next)
                *next = 0;
            if (!strncasecmp(line, "Content-Length:", 15)) {
                length = strtoull(line + 15, NULL, 10);
                has_length = true;
            } else if (!strncasecmp(line, "Transfer-Encoding:", 18)) {
                const char *value = line + 18;
                while (*value == ' ')
                    value++;
                if (strncasecmp(value, "identity", 8)) {
                    k_set_error("서버 응답 형식을 지원하지 않습니다(%s)", value);
                    result = K_ERR;
                }
            }
            line = next ? next + 2 : NULL;
        }
        if (result == K_OK && expect_size && (!has_length || length != expect_size)) {
            k_set_error("서버의 파일 크기가 예상과 다릅니다: %s", path);
            result = K_ERR;
        }
    }
    u64 done = 0;
    if (result == K_OK && have > body_start) {
        size_t extra = have - body_start;
        if (has_length && extra > length)
            extra = (size_t)length;
        result = body(ctx, (const u8 *)header + body_start, extra);
        done = extra;
    }
    while (result == K_OK && (!has_length || done < length)) {
        size_t want = sizeof(g_recv);
        if (has_length && length - done < want)
            want = (size_t)(length - done);
        int n = recv_some(fd, g_recv, want, watch);
        if (n < 0) {
            result = n;
            break;
        }
        if (n == 0) {
            if (has_length) {
                k_set_error("받는 중 연결이 끊겼습니다(%llu/%llu)", (unsigned long long)done, (unsigned long long)length);
                result = K_ERR;
            }
            break;
        }
        result = body(ctx, g_recv, (size_t)n);
        done += (u64)n;
    }
    close(fd);
    return result;
}
