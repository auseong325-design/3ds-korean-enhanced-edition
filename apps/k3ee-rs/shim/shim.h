// libctru·citro2d를 감싼 얇은 접착 코드의 선언. 로직은 없다: 헤더의 인라인 함수·구조체를 쓰는 호출을
// Rust가 부르기 쉬운 스칼라·포인터 모양으로 바꿀 뿐이다. Rust 쪽 선언은 src/n3ds/ffi.rs에 있다.
#pragma once
#include <3ds.h>

typedef struct {
    u8 model, region, is_new3ds, luma;
    u8 luma_major, luma_minor, luma_build, am;
    char firmware[32];
    u32 device_id;   // AM이 답한 본체 번호(못 얻으면 0)
    u32 boot_config; // Luma3DS의 부팅 설정(비트 0: EmuNAND로 켬, 비트 1~2: EmuNAND 번호). Luma가 아니면 0
} KsInfo;

// ── 화면 ──
int ks_gfx_init(void);
void ks_gfx_exit(void);
int ks_frame_begin(void);
void ks_scene(int bottom, u32 color);
void ks_frame_end(void);
void ks_rect(float x, float y, float z, float w, float h, u32 color);
void ks_gradient(float x, float y, float z, float w, float h, u32 top, u32 bottom);
void ks_text(float x, float y, float size, u32 color, const char *text, u32 length);
float ks_glyph_width(u32 code);
float ks_line_feed(void);
int ks_icon_upload(int slot, const u8 *bytes, int bytes_per_pixel);
void ks_icon_draw(int slot, float x, float y);

// ── 입력·루프 ──
int ks_main_loop(void);
u32 ks_scan_keys(u32 *held);
void ks_wait_vblank(void);
int ks_notify(int result, int flags);
void ks_allow_sleep(int allow);
u64 ks_time_ms(void);
void ks_sleep_ms(u32 ms);

// ── 본체 ──
void ks_sys_init(KsInfo *out);
void ks_sys_exit(void);
int ks_romfs_init(void);
s32 ks_resource_mount(u64 tid);
void ks_resource_unmount(void);
u64 ks_free_space(int nand);
int ks_battery_low(void);
void ks_reboot(void);

// ── 타이틀(AM) ──
int ks_title_version(int nand, u64 tid);
int ks_ticket_known(u64 tid);
int ks_plaza_contents(u64 tid, u16 *installed, u16 *owned);
s32 ks_title_state(int nand, u64 tid, int *version);
s32 ks_title_delete(int nand, u64 tid, int expected);
s32 ks_ticket_ids(u64 tid, u64 *out, u32 max, u32 *count);
s32 ks_personal_tickets(u64 *pairs, u32 max, u32 *count);
s32 ks_ticket_delete(u64 tid, u64 id);
s32 ks_ticket_delete_all(u64 tid);
s32 ks_ticket_install(const void *data, u32 size);
s32 ks_nand_open(const char *path, u32 *handle);
void ks_nand_done(void);
s32 ks_cia_begin(int nand, u64 tid, int expected);
s32 ks_cia_write(const void *data, u32 size);
s32 ks_cia_finish(void);
void ks_cia_cancel(void);
int ks_title_running(u64 tid);

// ── 설치된 타이틀의 RomFS·세이브(FS) ──
s32 ks_content_open(int nand, u64 tid, u32 index, u32 *handle);
s32 ks_exefs_open(int nand, u64 tid, const char *name, u32 *handle);
s32 ks_file_size(u32 handle, u64 *size);
s32 ks_file_read(u32 handle, u64 offset, void *buffer, u32 size, u32 *got);
s32 ks_file_write(u32 handle, u64 offset, const void *buffer, u32 size);
void ks_file_close(u32 handle);
s32 ks_save_open(int extdata, u32 id, u64 *archive);
void ks_save_close(u64 archive);
s32 ks_save_dir_open(u64 archive, const char *path, u32 *handle);
s32 ks_save_dir_next(u32 handle, char *name, u32 size, int *is_dir, int *got);
void ks_save_dir_close(u32 handle);
s32 ks_sd_list(const char *path, u8 *out, u32 cap);
s32 ks_save_file_open(u64 archive, const char *path, int write, u32 *handle, u64 *size);
s32 ks_save_file_create(u64 archive, const char *path, u64 size);
s32 ks_save_file_delete(u64 archive, const char *path);
s32 ks_save_mkdir(u64 archive, const char *path);
s32 ks_save_commit(u64 archive);

// ── 내려받기(소켓, HTTP 해석은 Rust) ──
#define KS_NET_WAIT (-10000)   // 기다린 토막 동안 아무 일도 없었다
#define KS_NET_CLOSED (-10001) // 상대가 연결을 닫았다
int ks_net_status(void);
s32 ks_net_proxy(char *host, u16 *port, char *user, char *pass);
s32 ks_net_up(void);
void ks_net_down(void);
s32 ks_net_resolve(const char *host, u32 *ip);
s32 ks_net_connect(u32 ip, u16 port);
s32 ks_net_connected(s32 ms);
s32 ks_net_send(const void *data, u32 size, s32 ms);
s32 ks_net_recv(void *buffer, u32 size, s32 ms);
void ks_net_close(void);
s32 ks_tls_start(const char *host);
s32 ks_tls_send(const void *data, u32 size);
s32 ks_tls_recv(void *buffer, u32 size);

// ── 시드(FS) ──
s32 ks_seed_get(u64 tid, u8 *seed);
s32 ks_seed_add(u64 tid, const u8 *seed);

// ── 온라인 접속 진단(읽기만) ──
typedef struct {
    s32 proxy;          // 1 프록시 씀, 0 안 씀, 음수 읽지 못함(결과 코드)
    u16 proxy_port;
    u8 proxy_auth;      // 프록시 사용자 이름이 있음
    u8 pad0;
    char proxy_host[64];
    s32 frd;            // friends 읽기의 첫 실패(0이면 모두 읽음). 못 읽은 칸은 0xFF
    u8 frd_unused, frd_online, frd_account, frd_nasc_env;
    u8 frd_nfs_type, frd_nfs_no, pad1[2];
    s32 act;            // act 읽기의 첫 실패(0이면 모두 읽음). 못 읽은 칸은 0xFF
    u8 act_count, act_slot, act_linked, act_committed;
    u8 act_nnas_type, act_nfs_type, act_nfs_no, act_frd_account;
    s32 act_last_auth;
    char act_country[4];
    char act_timezone[68];
} KsOnline;

typedef struct {
    u32 nasc_result;
    u32 http_status;
    u16 port;
    u16 token_len;
    char address[36];
} KsGameAuth;

void ks_online_state(KsOnline *out);
s32 ks_game_auth_begin(u32 server_id, u32 sdk_version);
s32 ks_game_auth_wait(s32 ms);
s32 ks_game_auth_data(KsGameAuth *out);
u32 ks_game_auth_error_code(s32 result);
void ks_game_auth_end(void);

// ── 스레드 ──
void *ks_thread_start(void (*entry)(void *), void *arg, u32 stack);
void ks_thread_join(void *thread);
void *ks_hash_start(void *state, void (*update)(void *, const void *, u32));
void ks_hash_send(void *job, const void *data, u32 size);
void ks_hash_end(void *job);
u32 ks_thread_id(void);
