//! shim/shim.h의 Rust 쪽 선언. 여기 밖에서는 `unsafe`를 쓰지 않도록 n3ds의 다른 모듈이 감싼다.
#![allow(dead_code)]

use core::ffi::{c_char, c_int, c_void};

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct KsInfo {
    pub model: u8,
    pub region: u8,
    pub is_new3ds: u8,
    pub luma: u8,
    pub luma_major: u8,
    pub luma_minor: u8,
    pub luma_build: u8,
    pub am: u8,
    pub firmware: [u8; 32],
    pub device_id: u32,
    pub boot_config: u32,
}

/// shim.h `KsOnline`: 온라인 접속 진단이 읽은 것. 못 읽은 칸은 0xFF로 남는다.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct KsOnline {
    pub proxy: i32,
    pub proxy_port: u16,
    pub proxy_auth: u8,
    pub pad0: u8,
    pub proxy_host: [u8; 64],
    pub frd: i32,
    pub frd_unused: u8,
    pub frd_online: u8,
    pub frd_account: u8,
    pub frd_nasc_env: u8,
    pub frd_nfs_type: u8,
    pub frd_nfs_no: u8,
    pub pad1: [u8; 2],
    pub act: i32,
    pub act_count: u8,
    pub act_slot: u8,
    pub act_linked: u8,
    pub act_committed: u8,
    pub act_nnas_type: u8,
    pub act_nfs_type: u8,
    pub act_nfs_no: u8,
    pub act_frd_account: u8,
    pub act_last_auth: i32,
    pub act_country: [u8; 4],
    pub act_timezone: [u8; 68],
}

/// shim.h `KsGameAuth`
#[repr(C)]
#[derive(Clone, Copy)]
pub struct KsGameAuth {
    pub nasc_result: u32,
    pub http_status: u32,
    pub port: u16,
    pub token_len: u16,
    pub address: [u8; 36],
}

pub const KEY_A: u32 = 1 << 0;
pub const KEY_B: u32 = 1 << 1;
pub const KEY_SELECT: u32 = 1 << 2;
pub const KEY_START: u32 = 1 << 3;
pub const KEY_DRIGHT: u32 = 1 << 4;
pub const KEY_DLEFT: u32 = 1 << 5;
pub const KEY_DUP: u32 = 1 << 6;
pub const KEY_DDOWN: u32 = 1 << 7;
pub const KEY_R: u32 = 1 << 8;
pub const KEY_L: u32 = 1 << 9;
pub const KEY_X: u32 = 1 << 10;
pub const KEY_Y: u32 = 1 << 11;
pub const KEY_CPAD_RIGHT: u32 = 1 << 28;
pub const KEY_CPAD_LEFT: u32 = 1 << 29;
pub const KEY_CPAD_UP: u32 = 1 << 30;
pub const KEY_CPAD_DOWN: u32 = 1 << 31;
pub const KEY_UP: u32 = KEY_DUP | KEY_CPAD_UP;
pub const KEY_DOWN: u32 = KEY_DDOWN | KEY_CPAD_DOWN;
pub const KEY_LEFT: u32 = KEY_DLEFT | KEY_CPAD_LEFT;
pub const KEY_RIGHT: u32 = KEY_DRIGHT | KEY_CPAD_RIGHT;

extern "C" {
    pub fn ks_gfx_init() -> c_int;
    pub fn ks_gfx_exit();
    pub fn ks_frame_begin() -> c_int;
    pub fn ks_scene(bottom: c_int, color: u32);
    pub fn ks_frame_end();
    pub fn ks_rect(x: f32, y: f32, z: f32, w: f32, h: f32, color: u32);
    pub fn ks_gradient(x: f32, y: f32, z: f32, w: f32, h: f32, top: u32, bottom: u32);
    pub fn ks_text(x: f32, y: f32, size: f32, color: u32, text: *const c_char, length: u32);
    pub fn ks_glyph_width(code: u32) -> f32;
    pub fn ks_line_feed() -> f32;
    pub fn ks_icon_upload(slot: c_int, bytes: *const u8, bytes_per_pixel: c_int) -> c_int;
    pub fn ks_icon_draw(slot: c_int, x: f32, y: f32);

    pub fn ks_main_loop() -> c_int;
    pub fn ks_scan_keys(held: *mut u32) -> u32;
    pub fn ks_wait_vblank();
    pub fn ks_notify(result: c_int, flags: c_int) -> c_int;
    pub fn ks_allow_sleep(allow: c_int);
    pub fn ks_time_ms() -> u64;
    pub fn ks_sleep_ms(ms: u32);

    pub fn ks_sys_init(out: *mut KsInfo);
    pub fn ks_sys_exit();
    pub fn ks_romfs_init() -> c_int;
    pub fn ks_resource_mount(tid: u64) -> i32;
    pub fn ks_resource_unmount();
    pub fn ks_free_space(nand: c_int) -> u64;
    pub fn ks_battery_low() -> c_int;
    pub fn ks_reboot();

    pub fn ks_title_version(nand: c_int, tid: u64) -> c_int;
    pub fn ks_ticket_known(tid: u64) -> c_int;
    pub fn ks_plaza_contents(tid: u64, installed: *mut u16, owned: *mut u16) -> c_int;
    pub fn ks_plaza_find(tid: u64, installed: *mut u16, owned: *mut u16) -> c_int;
    pub fn ks_plaza_rights(tid: u64) -> c_int;
    pub fn ks_title_state(nand: c_int, tid: u64, version: *mut c_int) -> i32;
    pub fn ks_title_delete(nand: c_int, tid: u64, expected: c_int) -> i32;
    pub fn ks_ticket_ids(tid: u64, out: *mut u64, max: u32, count: *mut u32) -> i32;
    pub fn ks_personal_tickets(pairs: *mut u64, max: u32, count: *mut u32) -> i32;
    pub fn ks_ticket_delete(tid: u64, id: u64) -> i32;
    pub fn ks_ticket_delete_all(tid: u64) -> i32;
    pub fn ks_ticket_install(data: *const c_void, size: u32) -> i32;
    pub fn ks_nand_open(path: *const c_char, handle: *mut u32) -> i32;
    pub fn ks_nand_done();
    pub fn ks_cia_begin(nand: c_int, tid: u64, expected: c_int) -> i32;
    pub fn ks_cia_write(data: *const c_void, size: u32) -> i32;
    pub fn ks_cia_finish() -> i32;
    pub fn ks_cia_cancel();
    pub fn ks_title_running(tid: u64) -> c_int;

    pub fn ks_content_open(nand: c_int, tid: u64, index: u32, handle: *mut u32) -> i32;
    pub fn ks_exefs_open(nand: c_int, tid: u64, name: *const c_char, handle: *mut u32) -> i32;
    pub fn ks_file_size(handle: u32, size: *mut u64) -> i32;
    pub fn ks_file_read(handle: u32, offset: u64, buffer: *mut c_void, size: u32, got: *mut u32) -> i32;
    pub fn ks_file_write(handle: u32, offset: u64, buffer: *const c_void, size: u32) -> i32;
    pub fn ks_file_close(handle: u32);
    pub fn ks_save_open(extdata: c_int, id: u32, archive: *mut u64) -> i32;
    pub fn ks_save_close(archive: u64);
    pub fn ks_save_dir_open(archive: u64, path: *const c_char, handle: *mut u32) -> i32;
    pub fn ks_save_dir_next(handle: u32, name: *mut c_char, size: u32, is_dir: *mut c_int, got: *mut c_int) -> i32;
    pub fn ks_save_dir_close(handle: u32);
    pub fn ks_sd_list(path: *const c_char, out: *mut u8, cap: u32) -> i32;
    pub fn ks_save_file_open(archive: u64, path: *const c_char, write: c_int, handle: *mut u32, size: *mut u64) -> i32;
    pub fn ks_save_file_create(archive: u64, path: *const c_char, size: u64) -> i32;
    pub fn ks_save_file_delete(archive: u64, path: *const c_char) -> i32;
    pub fn ks_save_mkdir(archive: u64, path: *const c_char) -> i32;
    pub fn ks_save_commit(archive: u64) -> i32;

    pub fn ks_net_status() -> c_int;
    pub fn ks_net_proxy(host: *mut c_char, port: *mut u16, user: *mut c_char, pass: *mut c_char) -> i32;
    pub fn ks_net_up() -> i32;
    pub fn ks_net_down();
    pub fn ks_net_resolve(host: *const c_char, ip: *mut u32) -> i32;
    pub fn ks_net_connect(ip: u32, port: u16) -> i32;
    pub fn ks_net_connected(ms: i32) -> i32;
    pub fn ks_net_send(data: *const c_void, size: u32, ms: i32) -> i32;
    pub fn ks_net_recv(buffer: *mut c_void, size: u32, ms: i32) -> i32;
    pub fn ks_net_close();
    pub fn ks_tls_start(host: *const c_char) -> i32;
    pub fn ks_tls_send(data: *const c_void, size: u32) -> i32;
    pub fn ks_tls_recv(buffer: *mut c_void, size: u32) -> i32;

    pub fn ks_seed_get(tid: u64, seed: *mut u8) -> i32;
    pub fn ks_seed_add(tid: u64, seed: *const u8) -> i32;

    pub fn ks_online_state(out: *mut KsOnline);
    pub fn ks_game_auth_begin(server_id: u32, sdk_version: u32) -> i32;
    pub fn ks_game_auth_wait(ms: i32) -> i32;
    pub fn ks_game_auth_data(out: *mut KsGameAuth) -> i32;
    pub fn ks_game_auth_error_code(result: i32) -> u32;
    pub fn ks_game_auth_end();

    pub fn ks_thread_start(entry: extern "C" fn(*mut c_void), arg: *mut c_void, stack: u32) -> *mut c_void;
    pub fn ks_thread_join(thread: *mut c_void);
    pub fn ks_hash_start(state: *mut c_void, update: extern "C" fn(*mut c_void, *const c_void, u32)) -> *mut c_void;
    pub fn ks_hash_send(job: *mut c_void, data: *const c_void, size: u32);
    pub fn ks_hash_end(job: *mut c_void);
    pub fn ks_thread_id() -> u32;
}
