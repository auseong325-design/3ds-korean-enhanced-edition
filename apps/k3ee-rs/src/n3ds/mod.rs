//! 본체(3dsx) 쪽: 시작·끝, 치명적 오류 화면, 패닉 처리.

mod ffi;
mod gfx;
mod plat;
mod ui;
pub(crate) mod worker;

use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::Mutex;

use crate::core::feature::Tool;
use crate::core::home;
use crate::core::pkg::{Media, Package};
use crate::core::util;
use crate::core::Env;
use crate::plat::Plat;
use gfx::*;

const REGION_KOR: u8 = 5;
const PANIC_LOG: &str = "sdmc:/k3ee/panic.log";

static PANICKED: AtomicBool = AtomicBool::new(false);
static PANIC_TEXT: Mutex<String> = Mutex::new(String::new());
static MAIN_THREAD: AtomicU32 = AtomicU32::new(0);

fn model_name(model: u8) -> &'static str {
    match model {
        0 => "닌텐도 3DS",
        1 => "닌텐도 3DS XL",
        2 => "New 닌텐도 3DS",
        3 => "닌텐도 2DS",
        4 => "New 닌텐도 3DS XL",
        5 => "New 닌텐도 2DS XL",
        _ => "알 수 없는 기종",
    }
}

/// luma/config.ini의 켜고 끄는 설정("enable_game_patching = 1" 꼴, Luma3DS 13부터 이 형식). 못 읽으면 None.
fn read_luma_flag(text: &str, key: &str) -> Option<bool> {
    let line = text.lines().find(|line| line.trim_start().split(['=', ' ', '\t']).next() == Some(key))?;
    match line.split_once('=')?.1.trim().chars().next()? {
        '0' => Some(false),
        '1' => Some(true),
        _ => None,
    }
}

/// (Enable game patching, Enable loading external FIRMs and modules, 3GX 플러그인 로더). 시스템 모듈 패치(luma/sysmodules)는
/// Luma 로더가 둘째 것이 켜져 있을 때만 읽는다(Luma3DS loader patcher.c, docs/TESTING.md T63 4번).
/// 플러그인 로더는 Rosalina 메뉴에서 그때만 켜고 끌 수도 있어(저장하지 않으면 다음 켤 때 돌아간다) 켤 때의 설정이다.
fn read_luma_flags() -> (Option<bool>, Option<bool>, Option<bool>) {
    let Ok(data) = util::read_file("sdmc:/luma/config.ini", 256 * 1024) else {
        return (None, None, None);
    };
    let text = String::from_utf8_lossy(&data);
    (
        read_luma_flag(&text, "enable_game_patching"),
        read_luma_flag(&text, "enable_external_firm_and_modules"),
        read_luma_flag(&text, "plugin_loader_enabled"),
    )
}

/// 알림 화면을 띄우고 Ⓐ·Ⓑ·START를 기다린 뒤 프로그램을 끝낸다.
fn fatal(gfx: &Gfx, text: &str) -> ! {
    Gfx::close_open_frame();
    let mut input = Input::default();
    while input.alive() {
        let (down, _) = input.scan();
        if down & (ffi::KEY_START | ffi::KEY_A | ffi::KEY_B) != 0 {
            break;
        }
        if !gfx.begin() {
            continue;
        }
        gfx.scene(false, PAPER_TOP);
        gfx.text(10.0, 6.0, 0.55, INK, "3DS 한국판 패치");
        gfx.wrapped(12.0, 50.0, 376.0, 0.46, RED, 220.0, text);
        gfx.text(10.0, 225.0, 0.4, DIM, &format!("{BTN_A} 끝내기"));
        gfx.scene(true, PAPER_BOTTOM);
        gfx.end();
    }
    // SAFETY: 끝내기 전에 화면과 서비스를 닫는다(이 뒤로는 쓰지 않는다)
    unsafe {
        ffi::ks_gfx_exit();
        ffi::ks_sys_exit();
    }
    std::process::exit(1)
}

/// 작업 스레드가 패닉으로 멈췄으면 알림 화면으로 넘어간다(주 스레드가 진행 화면을 그리며 부른다).
pub(crate) fn check_panic(gfx: &Gfx) {
    if PANICKED.load(Ordering::Acquire) {
        let text = PANIC_TEXT.lock().map(|t| t.clone()).unwrap_or_default();
        fatal(gfx, &panic_message(&text));
    }
}

fn panic_message(detail: &str) -> String {
    format!(
        "도구 안에서 문제가 생겨 멈췄습니다. 하던 작업은 여기서 끝났습니다. 다시 실행해 ｢점검하고 손보기｣를 해 주십시오.\n\n{detail}\n\n(SD 카드의 k3ee/panic.log에도 적었습니다.)"
    )
}

fn install_panic_hook() {
    std::panic::set_hook(Box::new(|info| {
        let text = info.to_string();
        let _ = std::fs::write(PANIC_LOG, format!("{} {}\n{text}\n", env!("K3EE_BUILD"), util::now_stamp()));
        if let Ok(mut slot) = PANIC_TEXT.lock() {
            *slot = text.clone();
        }
        PANICKED.store(true, Ordering::Release);
        // SAFETY: 인자가 없는 조회다
        if unsafe { ffi::ks_thread_id() } == MAIN_THREAD.load(Ordering::Relaxed) {
            // 주 스레드: 화면은 이미 열려 있다. 새 겉면을 만들지 않고 글꼴 폭만 다시 잰다
            if let Some(gfx) = Gfx::attach() {
                let gfx = std::mem::ManuallyDrop::new(gfx);
                fatal(&gfx, &panic_message(&text));
            }
            std::process::exit(1);
        }
        // 작업 스레드: 여기서 멈춰 있고, 주 스레드가 알림 화면을 띄운 뒤 끝낸다
        loop {
            // SAFETY: 이 스레드를 재울 뿐이다
            unsafe { ffi::ks_sleep_ms(1000) };
        }
    }));
}

pub fn run() {
    // SAFETY: 인자가 없는 조회다
    MAIN_THREAD.store(unsafe { ffi::ks_thread_id() }, Ordering::Relaxed);
    // 시작 단계별 시간(기록용): 화면 → 본체 정보 → 패치 묶음
    // SAFETY: 인자가 없는 조회다
    let clock = || unsafe { ffi::ks_time_ms() };
    let t_start = clock();
    let Some(gfx) = Gfx::init() else {
        // 화면을 열지 못했다(공유 글꼴 등): 알릴 방법이 없어 잠시 뒤 끝낸다
        // SAFETY: 이 스레드를 재울 뿐이다
        unsafe { ffi::ks_sleep_ms(1500) };
        return;
    };
    install_panic_hook();
    let t_gfx = clock();

    let mut raw = ffi::KsInfo::default();
    // SAFETY: raw는 유효한 출력 자리다
    unsafe { ffi::ks_sys_init(&mut raw) };
    let firmware_end = raw.firmware.iter().position(|&b| b == 0).unwrap_or(raw.firmware.len());
    let region_ok = raw.region == REGION_KOR;
    let mut plat = plat::N3dsPlat { region_ok, am: raw.am != 0 };
    let (game_patching, external_modules, plugin_loader) = read_luma_flags();
    let emunand = (raw.luma != 0 && raw.boot_config & 1 != 0).then_some((raw.boot_config >> 1) & 3);
    let info = ui::Info {
        model_name: model_name(raw.model),
        is_new3ds: raw.is_new3ds != 0,
        region_ok,
        firmware: String::from_utf8_lossy(&raw.firmware[..firmware_end]).into_owned(),
        luma: (raw.luma != 0).then_some((raw.luma_major, raw.luma_minor, raw.luma_build)),
        game_patching,
        external_modules,
        plugin_loader,
        sd_free: plat.free_space(Media::Sd),
        nand_free: plat.free_space(Media::Nand),
        emunand,
    };
    let t_info = clock();
    // New 계열은 한 번에 더 크게 읽고 쓴다
    util::set_io_chunk(if info.is_new3ds { 512 * 1024 } else { 128 * 1024 });
    // 읽기 동안 SD 폴더를 몰아 읽고(파일마다 묻지 않는다), 걸린 시간은 시스템 시계로 잰다
    util::set_lister(plat::sd_listing);
    // SAFETY: 인자가 없는 조회다
    util::set_clock(|| unsafe { ffi::ks_time_ms() });

    // SAFETY: 인자가 없다
    if unsafe { ffi::ks_romfs_init() } == 0 {
        fatal(&gfx, "내장 패치 묶음을 열 수 없습니다. SD 카드의 3dsx 파일을 확인하십시오.");
    }
    if raw.am == 0 {
        fatal(&gfx, "타이틀 관리 서비스(am)를 열 수 없습니다. Luma3DS의 Homebrew Launcher에서 실행하십시오.");
    }
    if util::mkdirs("sdmc:/k3ee").is_err() {
        fatal(&gfx, "SD 카드에 쓸 수 없습니다. SD 카드의 쓰기 방지 스위치와 남은 용량을 확인하십시오.");
    }
    // SD의 기록(티켓 사본·세이브 백업 등)을 지금 본체·NAND의 것으로 맞춘다. 남의 기록은 치워 둔다
    match home::settle("sdmc:", &home::tag_of(raw.device_id, emunand)) {
        Ok(Some(_)) => worker::note_line("SD의 기록이 다른 본체(또는 다른 NAND)의 것이어서 k3ee/homes로 치워 둠. 그 본체에서 켜면 돌아온다"),
        Ok(None) => {}
        Err(e) => fatal(&gfx, &format!("SD 카드의 기록 폴더(k3ee)를 이 본체의 것으로 맞추지 못했습니다. 다른 본체의 기록과 섞이지 않도록 여기서 멈춥니다. {}", e.text())),
    }
    let pkg = match Package::load("romfs:/pkg") {
        Ok(pkg) => pkg,
        Err(e) => fatal(&gfx, &format!("패치 묶음을 읽지 못했습니다. {}", e.text())),
    };
    let t_pkg = clock();
    worker::note_line(&format!(
        "시작 준비 {}ms: 화면 {} / 본체 정보 {} / 패치 묶음 {}",
        t_pkg.saturating_sub(t_start),
        t_gfx.saturating_sub(t_start),
        t_info.saturating_sub(t_gfx),
        t_pkg.saturating_sub(t_info)
    ));
    let mut env = Env::new("sdmc:", &util::now_stamp());
    // code.bps는 Luma3DS v10.1부터 읽고, 로더 소스로 규칙을 확인한 판까지만 쓴다(core::LUMA_BPS_CHECKED)
    env.bps_ok = crate::core::luma_bps_ok((raw.luma != 0).then_some((raw.luma_major, raw.luma_minor)));
    let tool = Tool::new(env, pkg, region_ok, info.is_new3ds);
    let mut app = ui::App::new(gfx, info, tool, plat);
    if app.rescan() {
        app.main_loop();
    }
    drop(app); // 화면을 닫는다
    // SAFETY: 서비스를 닫는다(이 뒤로는 쓰지 않는다)
    unsafe { ffi::ks_sys_exit() };
}
