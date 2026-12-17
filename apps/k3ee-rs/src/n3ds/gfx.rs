//! 그리기·입력의 안전한 겉면. 공유 글꼴과 밝은 테마·어두운 테마의 공통 부품.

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
const THEME_PATH: &str = "sdmc:/k3ee/theme.txt";
pub const WHITE: u32 = rgb(0xFF, 0xFF, 0xFF);

pub const BTN_A: &str = "\u{E000}";
pub const BTN_B: &str = "\u{E001}";
pub const BTN_X: &str = "\u{E002}";
pub const BTN_Y: &str = "\u{E003}";
pub const BTN_R: &str = "\u{E005}";

static IN_FRAME: AtomicBool = AtomicBool::new(false);

pub struct Gfx {
    dark: bool,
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
        Some(Gfx {
            dark: crate::core::util::read_file(THEME_PATH, 16).is_ok_and(|d| d == b"dark\n"),
            widths: RefCell::new(BTreeMap::new()),
            feed: unsafe { ffi::ks_line_feed() },
        })
    }

    /// 이미 열린 화면에 겉면만 하나 더 붙인다(패닉 알림용). 떼어 낼 때 화면을 닫지 않도록 부르는 쪽이 `drop`을 막는다.
    pub fn attach() -> Option<Gfx> {
        // SAFETY: 화면이 열린 뒤에만 부른다(패닉 훅은 `init` 다음에 건다)
        Some(Gfx {
            dark: false,
            widths: RefCell::new(BTreeMap::new()),
            feed: unsafe { ffi::ks_line_feed() },
        })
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

    pub fn dark(&self) -> bool {
        self.dark
    }

    pub fn switch_theme(&mut self) -> crate::core::Res<()> {
        let next = !self.dark;
        crate::core::util::write_file(THEME_PATH, if next { b"dark\n" } else { b"light\n" })?;
        self.dark = next;
        Ok(())
    }

    fn pair(&self, light: u32, dark: u32) -> u32 {
        let c = if self.dark { dark } else { light };
        rgb(c >> 16, (c >> 8) & 255, c & 255)
    }

    fn ink(&self, color: u32) -> u32 {
        match color {
            INK => self.pair(0x41474a, 0xf5f9fa),
            DIM => self.pair(0x586568, 0xbacbd3),
            BLUE => self.pair(0x006881, 0x65e7ff),
            GREEN => self.pair(0x087338, 0x80f2a1),
            ORANGE => self.pair(0x9a5000, 0xffc565),
            RED => self.pair(0xb82325, 0xff9190),
            _ => color,
        }
    }

    fn grad(&self, x: f32, y: f32, z: f32, w: f32, h: f32, a: u32, b: u32) {
        if w > 0.0 && h > 0.0 {
            // SAFETY: 좌표와 두 끝색만 전달한다.
            unsafe { ffi::ks_gradient(x, y, z, w, h, a, b) }
        }
    }

    // 가운데는 한 장으로 그린다. 모서리만 한 줄씩 잘라 구형의 그리기 비용을 제한한다.
    fn panel(&self, x: f32, y: f32, z: f32, w: f32, h: f32, radius: u32, a: u32, b: u32) {
        let r = radius.min((w.min(h) * 0.5) as u32) as f32;
        self.grad(x, y + r, z, w, h - 2.0 * r, a, b);
        for n in 0..r as u32 {
            let i = n as f32;
            let dy = r - i - 0.5;
            let dx = (r - (r * r - dy * dy).sqrt()).round();
            self.rect(x + dx, y + i, z, w - 2.0 * dx, 1.0, a);
            self.rect(x + dx, y + h - i - 1.0, z, w - 2.0 * dx, 1.0, b);
        }
    }

    pub fn scene(&self, bottom: bool, color: u32) {
        let (top, foot) = match color {
            PAPER_TOP => (self.pair(0xf4f3f8, 0x282f39), self.pair(0xd3d4da, 0x11171e)),
            PAPER_BOTTOM => (self.pair(0xfdfdfd, 0x252d37), self.pair(0xf0f0f2, 0x171e25)),
            _ => (color, color),
        };
        // SAFETY: 프레임 안에서 부른다
        unsafe { ffi::ks_scene(i32::from(bottom), top) }
        let w = if bottom { 320.0 } else { 400.0 };
        self.grad(0.0, 0.0, 0.01, w, 240.0, top, foot);
        if bottom {
            // 글 영역 안쪽으로 들어온 가는 테두리와 빛.
            for x in [2.0, 317.0] {
                self.rect(x, 0.0, 0.03, 1.0, 240.0, self.pair(0xdddde1, 0x11171c));
                self.rect(x + 1.0, 0.0, 0.03, 1.0, 240.0, 0x20ffffff);
            }
        } else {
            for i in (0..400).step_by(12) {
                self.rect(i as f32, 0.0, 0.03, 1.0, 240.0, 0x09ffffff);
            }
            for i in (0..240).step_by(12) {
                self.rect(0.0, i as f32, 0.03, w, 1.0, 0x09ffffff);
            }
        }
    }

    pub fn header(&self, w: f32) {
        self.grad(
            0.0,
            0.0,
            0.09,
            w,
            24.0,
            self.pair(0xffffff, 0x414d58),
            self.pair(0xe6e6e9, 0x222e38),
        );
        self.rect(0.0, 24.0, 0.1, w, 1.0, self.pair(0xabbabc, 0x081016));
        self.rect(0.0, 25.0, 0.1, w, 1.0, self.pair(0xffffff, 0x43505a));
    }

    pub fn footer(&self, w: f32) {
        self.grad(
            0.0,
            221.0,
            0.10,
            w,
            19.0,
            self.pair(0xffffff, 0x3d4854),
            self.pair(0xdcdce1, 0x222a32),
        );
        self.rect(0.0, 220.0, 0.11, w, 1.0, self.pair(0x9eafb4, 0x071014));
    }

    pub fn tile(&self, x: f32, y: f32, w: f32, h: f32, selected: bool, pulse: f32) {
        let edge = self.pair(0xacbabe, 0x071016);
        self.panel(x, y + 2.0, 0.12, w, h, 8, 0x27091822, 0x30091822);
        if selected {
            let bright = rgb(67 + (180.0 * pulse) as u32, 255, 224 + (30.0 * pulse) as u32);
            if pulse > 0.0 {
                let glow = ((150.0 * pulse) as u32) << 24 | 0x00d5ff3d;
                self.panel(x - 3.0, y - 3.0, 0.14, w + 6.0, h + 6.0, 11, glow, glow);
            }
            self.panel(
                x - 2.0,
                y - 2.0,
                0.16,
                w + 4.0,
                h + 4.0,
                10,
                rgb(7, 186, 168),
                rgb(3, 151, 151),
            );
            self.panel(x - 1.0, y - 1.0, 0.18, w + 2.0, h + 2.0, 9, bright, rgb(4, 221, 196));
        } else {
            self.panel(x, y, 0.18, w, h, 8, self.pair(0xc8d4d6, 0x505b66), edge);
        }
        let (a, b) = if selected {
            (self.pair(0xffffff, 0x39565e), self.pair(0xd8fbf5, 0x203c42))
        } else {
            (self.pair(0xffffff, 0x414b57), self.pair(0xe1e8eb, 0x252e39))
        };
        self.panel(x + 1.0, y + 1.0, 0.22, w - 2.0, h - 2.0, 7, a, b);
        // 위쪽 반사광과 아래쪽 얇은 턱. 작은 대화창 버튼에서도 글자 영역은 유지한다.
        self.grad(x + 3.0, y + 3.0, 0.23, w - 6.0, h * 0.38, self.pair(0xffffff, 0x8298aa) & 0x24ffffff, 0x00ffffff);
        self.rect(x + 7.0, y + h - 3.0, 0.24, w - 14.0, 1.0, 0x24ffffff);
        self.rect(x + 7.0, y + 1.0, 0.25, w - 14.0, 1.0, self.pair(0xffffff, 0x63717c));
        self.rect(x + 7.0, y + h - 2.0, 0.25, w - 14.0, 1.0, self.pair(0xd2dbde, 0x18232d));
        if selected {
            // HOME식 네 모서리. 텍스트를 가리지 않도록 테두리 바깥쪽으로만 두껍게 한다.
            let mint = self.pair(0x00dbad, 0x52ffdb);
            for (left, right) in [(x - 3.0, false), (x + w - 1.0, true)] {
                for (top, lower) in [(y - 3.0, false), (y + h - 1.0, true)] {
                    let dx = if right { -9.0 } else { 3.0 };
                    let dy = if lower { -9.0 } else { 3.0 };
                    self.panel(left + dx, top, 0.26, 10.0, 4.0, 2, mint, mint);
                    self.panel(left, top + dy, 0.26, 4.0, 10.0, 2, mint, mint);
                    self.panel(left + dx / 3.0, top + dy / 3.0, 0.26, 6.0, 6.0, 3, mint, mint);
                }
            }
        }
    }

    pub fn lamp(&self, x: f32, y: f32, color: u32) {
        let c = self.ink(color);
        self.panel(x, y, 0.36, 7.0, 7.0, 3, c, c);
        self.rect(x + 2.0, y + 1.0, 0.38, 3.0, 1.0, 0x9affffff);
    }

    pub fn cursor(&self, x: f32, y: f32, w: f32, h: f32) {
        self.panel(
            x,
            y,
            0.30,
            w,
            h,
            5,
            self.pair(0x19c8b7, 0x4ef1d1),
            self.pair(0x009d96, 0x00b8ad),
        );
        self.panel(
            x + 2.0,
            y + 2.0,
            0.35,
            w - 4.0,
            h - 4.0,
            3,
            self.pair(0xffffff, 0x365861),
            self.pair(0xc3f4eb, 0x164049),
        );
    }

    pub fn mark(&self, x: f32, y: f32) {
        let w = self.width("표시", 0.34).max(18.0) + 8.0;
        self.panel(x - w, y, 0.45, w, 13.0, 4, rgb(34, 133, 188), rgb(1, 85, 137));
        self.text(x - w + 4.0, y, 0.34, WHITE, "표시");
    }

    pub fn work_panel(&self) {
        self.panel(8.0, 47.0, 0.10, 304.0, 126.0, 12, 0x18000000, 0x29000000);
        self.panel(8.0, 45.0, 0.11, 304.0, 126.0, 12, self.pair(0xc4cfd6, 0x586573), self.pair(0xb0bdc5, 0x0a1017));
        self.panel(9.0, 46.0, 0.12, 302.0, 124.0, 11, self.pair(0xffffff, 0x374350), self.pair(0xeaf0f3, 0x212b35));
        self.rect(21.0, 46.0, 0.13, 278.0, 1.0, 0x38ffffff);
    }

    pub fn meter(&self, x: f32, w: f32, track: bool) {
        // 각 줄의 폭을 원호로 잘라 끝까지 같은 명암이 이어지게 한다.
        let width = w.round();
        if width < 1.0 { return; }
        if track {
            self.panel(x - 2.0, 95.0, 0.27, width + 4.0, 22.0, 11,
                self.pair(0x99a9b5, 0x080f16), self.pair(0xffffff, 0x51606c));
            self.panel(x - 1.0, 96.0, 0.28, width + 2.0, 19.0, 9,
                self.pair(0x8699a6, 0x070e14), self.pair(0xb6c6ce, 0x131d26));
        }
        const LIGHT: [u32; 16] = [
            0x9caeb9,0xb4c4ce,0xc2d0d9,0xcedae1,0xd4dfe6,0xd8e3e9,0xdce6ec,0xdfe9ef,
            0xe2ebf0,0xe4edf2,0xe6eff4,0xe7f0f5,0xe7f0f5,0xe5eef3,0xe0e9ee,0xd4e0e7,
        ];
        const DARK: [u32; 16] = [
            0x070c11,0x0c1219,0x101820,0x121c24,0x141f28,0x15212b,0x16232e,0x182530,
            0x192732,0x1b2934,0x1d2b36,0x1f2d38,0x212f3b,0x23313d,0x243340,0x283845,
        ];
        const AQUA: [u32; 16] = [
            0x009495,0x91fff1,0x67f5e3,0x48ead8,0x35e0d0,0x27d9cb,0x1dd1c6,0x12c8bf,
            0x08bdb8,0x05b6b4,0x04afaf,0x04a9ab,0x05a5a9,0x09a5aa,0x11b1b2,0x00878e,
        ];
        for i in 0..16 {
            let dy = i as f32 - 7.5;
            let inset = (8.0 - (64.0 - dy * dy).sqrt()).round().min((width - 1.0) * 0.5);
            let color = if track { self.pair(LIGHT[i], DARK[i]) } else { self.pair(AQUA[i], AQUA[i]) };
            self.rect(x.round() + inset, 97.0 + i as f32, if track { 0.30 } else { 0.40 }, width - 2.0 * inset, 1.0, color);
        }
    }

    pub fn rect(&self, x: f32, y: f32, z: f32, w: f32, h: f32, color: u32) {
        // SAFETY: 스칼라 인자만 넘긴다
        unsafe { ffi::ks_rect(x, y, z, w, h, color) }
    }

    fn glyph(&self, c: char) -> f32 {
        // SAFETY: 스칼라 인자만 넘긴다
        *self
            .widths
            .borrow_mut()
            .entry(c)
            .or_insert_with(|| unsafe { ffi::ks_glyph_width(c as u32) })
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
            unsafe { ffi::ks_text(x, y, size, self.ink(color), text.as_ptr().cast(), text.len() as u32) }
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
