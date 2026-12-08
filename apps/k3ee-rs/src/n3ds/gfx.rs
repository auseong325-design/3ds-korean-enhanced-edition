//! 그리기·입력의 안전한 겉면. 좌표·크기·색은 C 관리 앱의 화면과 같은 값을 쓴다.

use std::cell::RefCell;
use std::collections::BTreeMap;
use std::sync::atomic::{AtomicBool, Ordering};

use super::ffi;

pub const fn rgb(r: u32, g: u32, b: u32) -> u32 {
    r | g << 8 | b << 16 | 0xFF << 24
}

pub const INK: u32 = rgb(0x20, 0x20, 0x20);
pub const DIM: u32 = rgb(0x66, 0x66, 0x66);
pub const GREEN: u32 = rgb(0x1E, 0x8C, 0x3C);
pub const ORANGE: u32 = rgb(0xC8, 0x78, 0x00);
pub const RED: u32 = rgb(0xB4, 0x20, 0x20);
pub const BLUE: u32 = rgb(0x1C, 0x5C, 0xB8);
pub const PAPER_TOP: u32 = rgb(0xF4, 0xF4, 0xF0);
pub const PAPER_BOTTOM: u32 = rgb(0xFF, 0xFF, 0xFF);
pub const HILITE: u32 = rgb(0xD8, 0xE8, 0xF8);
pub const TITLE_BAR: u32 = rgb(0x2C, 0x4A, 0x78);
pub const WHITE: u32 = rgb(0xFF, 0xFF, 0xFF);
pub const TRACK: u32 = rgb(0xE0, 0xE0, 0xE0);

pub const BTN_A: &str = "\u{E000}";
pub const BTN_B: &str = "\u{E001}";
pub const BTN_X: &str = "\u{E002}";
pub const BTN_Y: &str = "\u{E003}";
pub const BTN_R: &str = "\u{E005}";

static IN_FRAME: AtomicBool = AtomicBool::new(false);

pub struct Gfx {
    widths: RefCell<BTreeMap<char, f32>>,
    feed: f32,
}

impl Gfx {
    /// 화면을 연다. 실패하면 None(공유 글꼴을 읽지 못한 본체 등).
    pub fn init() -> Option<Gfx> {
        // SAFETY: 프로그램 시작 때 주 스레드에서 한 번 부른다
        if unsafe { ffi::ks_gfx_init() } == 0 {
            return None;
        }
        // SAFETY: 글꼴이 준비된 뒤다
        Some(Gfx { widths: RefCell::new(BTreeMap::new()), feed: unsafe { ffi::ks_line_feed() } })
    }

    /// 이미 열린 화면에 겉면만 하나 더 붙인다(패닉 알림용). 떼어 낼 때 화면을 닫지 않도록 부르는 쪽이 `drop`을 막는다.
    pub fn attach() -> Option<Gfx> {
        // SAFETY: 화면이 열린 뒤에만 부른다(패닉 훅은 `init` 다음에 건다)
        Some(Gfx { widths: RefCell::new(BTreeMap::new()), feed: unsafe { ffi::ks_line_feed() } })
    }

    pub fn begin(&self) -> bool {
        // SAFETY: 주 스레드에서만 부른다
        let ok = unsafe { ffi::ks_frame_begin() } != 0;
        IN_FRAME.store(ok, Ordering::Relaxed);
        ok
    }

    pub fn end(&self) {
        // SAFETY: begin이 성공한 뒤에만 부른다
        unsafe { ffi::ks_frame_end() };
        IN_FRAME.store(false, Ordering::Relaxed);
    }

    /// 그리던 프레임이 있으면 닫는다(패닉 알림 화면이 새 프레임을 열 수 있게).
    pub fn close_open_frame() {
        if IN_FRAME.swap(false, Ordering::Relaxed) {
            // SAFETY: 열려 있는 프레임을 닫는다
            unsafe { ffi::ks_frame_end() };
        }
    }

    pub fn scene(&self, bottom: bool, color: u32) {
        // SAFETY: 프레임 안에서 부른다
        unsafe { ffi::ks_scene(i32::from(bottom), color) }
    }

    pub fn rect(&self, x: f32, y: f32, z: f32, w: f32, h: f32, color: u32) {
        // SAFETY: 스칼라 인자만 넘긴다
        unsafe { ffi::ks_rect(x, y, z, w, h, color) }
    }

    fn glyph(&self, c: char) -> f32 {
        // SAFETY: 스칼라 인자만 넘긴다
        *self.widths.borrow_mut().entry(c).or_insert_with(|| unsafe { ffi::ks_glyph_width(c as u32) })
    }

    pub fn width(&self, text: &str, size: f32) -> f32 {
        text.chars().map(|c| self.glyph(c)).sum::<f32>() * size
    }

    pub fn line(&self, size: f32) -> f32 {
        self.feed * size
    }

    pub fn text(&self, x: f32, y: f32, size: f32, color: u32, text: &str) {
        if !text.is_empty() {
            // SAFETY: 살아 있는 문자열과 그 길이를 넘긴다(shim이 복사해 NUL을 붙인다)
            unsafe { ffi::ks_text(x, y, size, color, text.as_ptr().cast(), text.len() as u32) }
        }
    }

    /// 너비에 맞춰 줄을 나눈다(공백에서, 낱말이 너무 길면 글자에서). 줄마다 바이트 범위를 돌려준다.
    pub fn layout(&self, text: &str, width: f32, size: f32) -> Vec<(usize, usize)> {
        let mut lines = Vec::new();
        let mut p = 0;
        while p < text.len() {
            let (start, mut end, mut last_space, mut used, mut newline) = (p, p, None, 0.0f32, false);
            for (i, c) in text[p..].char_indices() {
                let at = p + i;
                if c == '\n' {
                    newline = true;
                    end = at;
                    break;
                }
                let w = self.glyph(c) * size;
                if used + w > width && at > start {
                    end = last_space.unwrap_or(at);
                    break;
                }
                if c == ' ' {
                    last_space = Some(at);
                }
                used += w;
                end = at + c.len_utf8();
            }
            lines.push((start, end));
            p = end + usize::from(newline);
            while text[p..].starts_with(' ') {
                p += 1;
            }
        }
        lines
    }

    /// 줄을 바꿔 그린다. 다음 줄의 y를 돌려준다. `max_y`를 넘는 줄은 그리지 않는다.
    pub fn wrapped(&self, x: f32, mut y: f32, width: f32, size: f32, color: u32, max_y: f32, text: &str) -> f32 {
        let step = self.line(size);
        for (start, end) in self.layout(text, width, size) {
            if y + step <= max_y {
                self.text(x, y, size, color, &text[start..end]);
            }
            y += step;
        }
        y
    }

    pub fn icon_upload(&self, slot: usize, bytes: &[u8]) -> bool {
        let per_pixel = match bytes.len() {
            8192 => 2,
            16384 => 4,
            _ => return false,
        };
        // SAFETY: 64×64 픽셀 분량의 버퍼를 넘긴다(길이를 위에서 확인했다)
        unsafe { ffi::ks_icon_upload(slot as i32, bytes.as_ptr(), per_pixel) != 0 }
    }

    pub fn icon(&self, slot: usize, x: f32, y: f32) {
        // SAFETY: 스칼라 인자만 넘긴다
        unsafe { ffi::ks_icon_draw(slot as i32, x, y) }
    }

    pub fn vblank(&self) {
        // SAFETY: 인자가 없다
        unsafe { ffi::ks_wait_vblank() }
    }
}

impl Drop for Gfx {
    fn drop(&mut self) {
        // SAFETY: init이 성공한 뒤 한 번 부른다
        unsafe { ffi::ks_gfx_exit() }
    }
}

/// 버튼 입력. 십자 버튼은 누르고 있으면 되풀이된다.
#[derive(Default)]
pub struct Input {
    held_since: u64,
    repeated_at: u64,
    quit: bool,
}

pub fn now_ms() -> u64 {
    // SAFETY: 인자가 없다
    unsafe { ffi::ks_time_ms() }
}

impl Input {
    /// 시스템이 끝내라고 했으면 false.
    pub fn alive(&mut self) -> bool {
        // SAFETY: 주 스레드에서 부른다
        if !self.quit && unsafe { ffi::ks_main_loop() } == 0 {
            self.quit = true;
        }
        !self.quit
    }

    pub fn quit_requested(&self) -> bool {
        self.quit
    }

    /// 이번에 눌린 버튼(십자 버튼은 되풀이 포함)과 누르고 있는 버튼.
    pub fn scan(&mut self) -> (u32, u32) {
        let mut held = 0u32;
        // SAFETY: held는 유효한 출력 자리다
        let mut down = unsafe { ffi::ks_scan_keys(&mut held) };
        let arrows = held & (ffi::KEY_UP | ffi::KEY_DOWN | ffi::KEY_LEFT | ffi::KEY_RIGHT);
        let now = now_ms();
        if arrows == 0 || down & arrows != 0 {
            self.held_since = now;
            self.repeated_at = now;
        } else if now - self.held_since > 400 && now - self.repeated_at > 90 {
            self.repeated_at = now;
            down |= arrows;
        }
        (down, held)
    }
}
