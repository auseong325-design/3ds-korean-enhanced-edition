//! 화면과 조작. 두 테마가 같은 배치와 버튼을 쓴다.
//! 위 화면에 기능 목록(타일·아이콘·줄 보기), 아래 화면에 고른 항목의 설명과 대화 창, 작업 중에는 진행 화면.

use std::sync::atomic::Ordering;

use super::ffi::{KEY_A, KEY_B, KEY_DOWN, KEY_L, KEY_LEFT, KEY_R, KEY_RIGHT, KEY_SELECT, KEY_START, KEY_UP, KEY_X, KEY_Y};
use super::gfx::*;
use super::plat::N3dsPlat;
use super::worker::{self, Progress};
use crate::core::backups::{self, Backup};
use crate::core::feature::{Batch, FeatState, Shown, Status, Tool, Want};
use crate::core::forge::{self, ForgeStatus};
use crate::core::tickets;
use crate::core::pkg::Media;
use crate::core::savebak;
use crate::core::util;
use crate::core::{Fail, Report, Res};

#[derive(Clone, Copy, PartialEq, Eq)]
enum View {
    Tiles,
    Icons,
    List,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Action {
    Batch,
    Repair,
    RemoveAll,
    Backups,
    Info,
    Alerts,
}

#[derive(Clone, Copy)]
enum Row {
    Feature(usize),
    /// 지역판이 하나도 설치돼 있지 않은 앱(묶음 번호)
    Family(usize),
    Forge(usize),
    Action(Action),
}

/// 목록의 줄: 기능·만들어 설치 가운데 이 본체에서 보일 것(core의 규칙) 다음에 동작들.
fn list_rows(tool: &Tool) -> Vec<Row> {
    let mut rows: Vec<Row> = tool
        .shown()
        .into_iter()
        .map(|row| match row {
            Shown::Feature(i) => Row::Feature(i),
            Shown::Family(f) => Row::Family(f),
            Shown::Forge(i) => Row::Forge(i),
        })
        .collect();
    rows.extend(ACTIONS.iter().map(|a| Row::Action(a.0)));
    rows
}

/// (동작, 이름, 아이콘, 설명)
const ACTIONS: [(Action, &str, &str, &str); 6] = [
    (
        Action::Batch,
        "여러 기능 한꺼번에 켜기",
        "recommended",
        "목록에서 R로 켤 기능을 표시한 뒤 이것을 고르면(또는 SELECT) 표시한 기능을 차례로 켭니다. 필요한 소프트는 먼저 모두 받은 다음 하나씩 설치합니다. ｢권장 기능 모두 표시｣로 권장 기능을 한 번에 표시하고, 뺄 것은 R로 지울 수 있습니다.",
    ),
    (
        Action::Repair,
        "점검하고 손보기",
        "repair",
        "SD의 패치 파일을 하나하나 다시 확인하고, 켜 둔 기능에 손볼 곳이 있으면 맞춥니다. Nimbus 등을 업데이트·제거한 뒤에 쓰십시오.",
    ),
    (
        Action::RemoveAll,
        "모두 끄기",
        "remove-all",
        "이 도구가 SD에 올린 패치를 모두 지우고, 병합했던 다른 프로젝트의 파일은 원래대로 되돌립니다. 설치한 타이틀은 그대로 둡니다.",
    ),
    (
        Action::Backups,
        "백업 관리",
        "backups",
        "SD 카드에 쌓인 패치 백업과 세이브 백업을 보고, 되돌리거나 지웁니다. 내용이 같은 백업을 찾아 정리할 수 있습니다.",
    ),
    (
        Action::Info,
        "본체·환경 정보",
        "environment",
        "기종·지역·펌웨어·Luma3DS 설정과 함께 쓰는 다른 프로젝트의 파일을 보여 줍니다. 그 화면에서 \u{E003}를 누르면 실기 점검 보고서를, \u{E002}를 누르면 온라인 접속 진단 보고서를 SD에 만듭니다(읽기만 함).",
    ),
    (
        Action::Alerts,
        "알림 설정",
        "environment",
        "본체를 닫은 채 작업이 끝나면 알림 LED와 소리로 알려 줍니다. 두 알림을 따로 켜거나 끌 수 있습니다.",
    ),
];

const ALERT_PATH: &str = "sdmc:/k3ee/alerts.txt";

fn alerts() -> u8 {
    match util::read_file(ALERT_PATH, 8).as_deref() {
        Ok([n @ b'0'..=b'3', ..]) => n - b'0',
        _ if !util::exists(ALERT_PATH) => 3,
        _ => 0,
    }
}

/// 시험용 빌드(`K3EE_TEST_PANIC`을 주고 빌드)에서만 오류 화면을 일부러 띄운다: 목록에서 SELECT는 주 스레드,
/// L을 누른 채 시작한 작업은 작업 스레드에서 멈춘다. 보통 빌드에는 없다.
const TEST_PANIC: bool = option_env!("K3EE_TEST_PANIC").is_some();
const TILE_COLS: usize = 3;
const TILE_ROWS: usize = 3;
const ICON_COLS: usize = 4;
const ICON_SLOTS: usize = 8;
const BACKUP_ROWS: usize = 8;

/// Luma가 luma/sysmodules의 패치를 읽지 않는 설정일 때(docs/TESTING.md T63 4번).
/// 첫 화면 알림 칸은 두 줄이다: 한국 공유 글꼴 폭(0.42배, 380px)으로 두 줄에 들어가는 길이로 썼다(2026-12-07 계산)
const EXTERNAL_OFF_TEXT: &str = "Luma ｢Enable loading external FIRMs and modules｣가 꺼져 act·NS·Nimbus 패치가 안 걸립니다(SELECT를 누른 채 켜기).";
/// 기능 설명 칸(304px)에서 세 줄
const EXTERNAL_OFF_FEATURE_TEXT: &str = "Luma ｢Enable loading external FIRMs and modules｣가 꺼져 이 기능의 시스템 모듈 패치가 안 걸립니다(SELECT를 누른 채 켜기).";

/// 이 기능이 패치하는 앱에 3GX 플러그인이 함께 걸릴 때(core::plugins, docs/TESTING.md T65). 막지 않고 알리기만 한다.
/// 기능 설명 칸(304px, 0.41배)에서 파일 이름까지 세 줄 안쪽
fn plugin_text(path: &str) -> String {
    let name = path.rsplit('/').next().unwrap_or(path);
    format!("3GX 플러그인 {name}이(가) 이 소프트에 함께 걸립니다. 소프트가 멈추거나 이상하면 Rosalina 메뉴에서 플러그인 로더를 끄고 확인하십시오.")
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Close {
    /// 끝나면 결과를 보여 주고 Ⓐ를 기다린다
    Ask,
    /// 문제없이 끝나면 바로 닫는다
    Auto,
}

/// 본체에서 읽은 환경.
pub struct Info {
    pub model_name: &'static str,
    pub is_new3ds: bool,
    pub region_ok: bool,
    pub firmware: String,
    pub luma: Option<(u8, u8, u8)>,
    /// luma/config.ini의 enable_game_patching. 읽지 못하면 None
    pub game_patching: Option<bool>,
    /// luma/config.ini의 enable_external_firm_and_modules(꺼지면 luma/sysmodules의 패치를 읽지 않는다). 읽지 못하면 None
    pub external_modules: Option<bool>,
    /// luma/config.ini의 plugin_loader_enabled(3GX 플러그인 로더). 읽지 못하면 None
    pub plugin_loader: Option<bool>,
    pub sd_free: Option<u64>,
    pub nand_free: Option<u64>,
    /// 지금 켠 NAND(Luma 부팅 설정): None = sysNAND(또는 Luma가 아님), Some(n) = EmuNAND n번
    pub emunand: Option<u32>,
}

#[derive(Default)]
struct Icons {
    first: Option<usize>,
    next: usize,
    ready: [bool; ICON_SLOTS],
}

pub struct App {
    pub gfx: Gfx,
    pub input: Input,
    pub info: Info,
    pub tool: Tool,
    pub plat: N3dsPlat,
    selected: usize,
    /// 지금 보이는 줄(작업이 끝날 때마다 다시 만든다)
    list: Vec<Row>,
    view: View,
    icons: Icons,
    /// 백업 관리 화면에 있을 때 그 목록과 고른 줄(대화 창이 위 화면에 그대로 둔다)
    backup_view: Option<(Vec<Backup>, usize)>,
    /// 본체를 다시 켜야 적용되는 변경이 있었다
    changed: bool,
    /// 한꺼번에 켜려고 표시한 기능(기능 번호마다)
    marks: Vec<bool>,
    draws_left: u32,
    idle_frames: u32,
    focus_at: u64,
}

fn status_mark(status: Status) -> &'static str {
    match status {
        Status::On => "●",
        Status::Partial => "△",
        Status::Blocked => "×",
        Status::Off => "○",
    }
}

fn status_color(status: Status) -> u32 {
    match status {
        Status::On => GREEN,
        Status::Partial => ORANGE,
        _ => DIM,
    }
}

fn feature_word(st: &FeatState) -> &'static str {
    match st.status {
        Status::On => "켜짐",
        Status::Partial => "손볼 곳 있음",
        Status::Blocked if st.enabled => "못 씀(꺼야 함)",
        Status::Blocked if st.prepare => "준비 필요",
        Status::Blocked => "이 본체에서 못 씀",
        Status::Off => "꺼짐",
    }
}

fn forge_look(st: &forge::ForgeState, region_ok: bool) -> (&'static str, &'static str, u32) {
    match st.status {
        ForgeStatus::Done => ("●", "설치됨", GREEN),
        ForgeStatus::Partial if st.needs_report => ("△", "점검 필요", RED),
        ForgeStatus::Partial => ("△", "손볼 곳 있음", ORANGE),
        ForgeStatus::Ready => ("○", "설치 가능", DIM),
        ForgeStatus::NoPack => ("○", "준비 필요", DIM),
        ForgeStatus::Blocked if region_ok => ("×", "대상 소프트 없음", DIM),
        ForgeStatus::Blocked => ("×", "이 본체에서 못 씀", DIM),
    }
}

/// 화면에 쓸 짧은 경로: luma/titles/<TID>/code.ips → <TID>/code.ips
fn short_luma(path: &str) -> &str {
    path.strip_prefix("luma/titles/").or_else(|| path.strip_prefix("luma/sysmodules/")).unwrap_or(path)
}

fn sd_relative(path: &str) -> &str {
    path.strip_prefix("sdmc:").unwrap_or(path).trim_start_matches('/')
}

fn clock(ms: u64) -> String {
    let seconds = ms / 1000;
    if seconds >= 60 {
        format!("{}분 {:02}초", seconds / 60, seconds % 60)
    } else {
        format!("{seconds}초")
    }
}

impl App {
    pub fn new(gfx: Gfx, info: Info, tool: Tool, plat: N3dsPlat) -> App {
        let list = list_rows(&tool);
        let marks = vec![false; tool.pkg.features.len()];
        App { gfx, input: Input::default(), info, tool, plat, selected: 0, list, view: View::Tiles, icons: Icons::default(), backup_view: None, changed: false, marks, draws_left: 2, idle_frames: 0, focus_at: now_ms() }
    }

    // ── 표시(한꺼번에 켜기) ────────────────────────────────────────────
    fn mark_count(&self) -> usize {
        self.marks.iter().filter(|&&m| m).count()
    }

    /// 줄이 표시돼 있는가(앱 이름 줄은 그 지역판 가운데 하나라도 표시돼 있으면).
    fn row_marked(&self, row: Row) -> bool {
        match row {
            Row::Feature(i) => self.marks[i],
            Row::Family(f) => self.tool.family_members(f).iter().any(|&k| self.marks[k]),
            _ => false,
        }
    }

    /// 작업이 끝난 뒤: 더는 켤 것이 없는 기능(켜짐·이 본체에서 못 씀)의 표시를 지운다.
    fn prune_marks(&mut self) {
        for i in 0..self.marks.len() {
            self.marks[i] &= self.tool.markable(i);
        }
    }

    /// R: 고른 줄을 표시하거나 표시를 지운다.
    fn toggle_mark(&mut self) {
        match self.row(self.selected) {
            Row::Feature(i) if self.marks[i] => self.marks[i] = false,
            Row::Feature(i) if self.tool.markable(i) => self.marks[i] = true,
            Row::Feature(i) => {
                let st = &self.tool.state.feats[i];
                let why = if st.status == Status::On { "이미 켜져 있습니다.".to_string() } else { st.reason.clone() };
                self.message("표시할 수 없습니다", &why, INK);
            }
            Row::Family(f) => {
                let members = self.tool.family_members(f);
                if members.iter().any(|&k| self.marks[k]) {
                    members.iter().for_each(|&k| self.marks[k] = false);
                    return;
                }
                let usable: Vec<usize> = members.into_iter().filter(|&k| self.tool.markable(k)).collect();
                let title = self.tool.pkg.families[f].1.clone();
                if usable.is_empty() {
                    return self.message(&title, "이 본체에서 켤 수 있는 지역판이 없습니다.", INK);
                }
                let mut names: Vec<String> = usable.iter().map(|&k| self.tool.pkg.features[k].label.clone()).collect();
                names.push("취소".to_string());
                let options: Vec<&str> = names.iter().map(String::as_str).collect();
                // 닌텐도 존 일본판처럼 서버에서 받는 시스템 소프트도 있다(2026-12-07 촬영 중 발견: ｢CIA가 있어야｣만 적혀 있었다)
                let body = "어느 지역판을 표시할까요? 닌텐도 서버에서 받을 수 있는 시스템 소프트는 켤 때 받습니다. \
                            그 밖의 소프트는 CIA 파일이 SD 카드의 cias 폴더(또는 맨 위)에 있어야 설치할 수 있습니다.";
                if let Some(choice) = self.dialog(&title, body, &options, INK).filter(|&c| c < usable.len()) {
                    self.marks[usable[choice]] = true;
                }
            }
            Row::Forge(_) => self.message(
                "표시할 수 없습니다",
                "｢만들어 설치｣는 시간이 오래 걸리고 세이브 백업을 함께 하므로 한꺼번에 켜기에 넣지 않습니다. 따로 실행하십시오.",
                INK,
            ),
            Row::Action(_) => {}
        }
        self.touch();
    }

    // ── 줄(항목) ────────────────────────────────────────────────────────
    fn rows(&self) -> usize {
        self.list.len()
    }

    fn row(&self, index: usize) -> Row {
        self.list[index.min(self.list.len() - 1)] // 동작 줄이 늘 있어 비지 않는다
    }

    /// 상태가 바뀐 뒤: 보일 줄을 다시 만들고, 고른 줄은 같은 항목에 둔다(없어졌으면 같은 자리).
    /// 묶음 줄과 그 묶음의 지역판 줄은 같은 항목으로 본다(지역판을 설치해 묶음 줄이 지역판 줄로 바뀐 경우).
    fn refresh_rows(&mut self) {
        let features = &self.tool.pkg.features;
        let same = |a: Row, b: Row| match (a, b) {
            (Row::Feature(x), Row::Feature(y)) | (Row::Family(x), Row::Family(y)) | (Row::Forge(x), Row::Forge(y)) => x == y,
            (Row::Family(f), Row::Feature(k)) | (Row::Feature(k), Row::Family(f)) => features[k].family == Some(f),
            (Row::Action(x), Row::Action(y)) => x == y,
            _ => false,
        };
        let was = self.row(self.selected);
        self.list = list_rows(&self.tool);
        self.selected = self.list.iter().position(|row| same(*row, was)).unwrap_or(self.selected.min(self.list.len() - 1));
    }

    /// 묶음의 첫 지역판(아이콘·상태를 빌린다).
    fn family_first(&self, family: usize) -> usize {
        self.tool.family_members(family).first().copied().unwrap_or(0)
    }

    fn action(action: Action) -> &'static (Action, &'static str, &'static str, &'static str) {
        ACTIONS.iter().find(|a| a.0 == action).unwrap_or(&ACTIONS[0])
    }

    fn row_label(&self, row: Row) -> &str {
        match row {
            Row::Feature(i) => &self.tool.pkg.features[i].label,
            Row::Family(f) => &self.tool.pkg.families[f].1,
            Row::Forge(i) => &self.tool.pkg.forges[i].label,
            Row::Action(a) => Self::action(a).1,
        }
    }

    fn row_icon(&self, row: Row) -> &str {
        match row {
            Row::Feature(i) => &self.tool.pkg.features[i].id,
            Row::Family(f) => &self.tool.pkg.features[self.family_first(f)].id,
            Row::Forge(i) => &self.tool.pkg.forges[i].id,
            Row::Action(a) => Self::action(a).2,
        }
    }

    /// (표시, 상태 낱말, 색)
    fn row_state(&self, row: Row) -> Option<(&'static str, &'static str, u32)> {
        match row {
            Row::Feature(i) => {
                let st = &self.tool.state.feats[i];
                Some((status_mark(st.status), feature_word(st), status_color(st.status)))
            }
            Row::Family(f) => {
                let st = &self.tool.state.feats[self.family_first(f)];
                Some((status_mark(st.status), feature_word(st), status_color(st.status)))
            }
            Row::Forge(i) => Some(forge_look(&self.tool.state.forges[i], self.tool.state.region_ok)),
            Row::Action(_) => None,
        }
    }

    // ── 프레임 ──────────────────────────────────────────────────────────
    fn touch(&mut self) {
        self.draws_left = 2;
    }

    /// 이번 바퀴에 그릴 차례인가. 바뀐 것이 없으면 가끔만 그리고 수직 동기를 기다린다(구형 본체의 CPU·배터리를 아낀다).
    fn due(&mut self) -> bool {
        self.idle_frames += 1;
        if self.draws_left > 0 || self.idle_frames >= 30 {
            self.draws_left = self.draws_left.saturating_sub(1);
            self.idle_frames = 0;
            return true;
        }
        self.gfx.vblank();
        false
    }

    fn icons_pending(&self) -> bool {
        let first = self.selected / ICON_SLOTS * ICON_SLOTS;
        self.view == View::Icons && (self.icons.first != Some(first) || (self.icons.next < ICON_SLOTS && first + self.icons.next < self.rows()))
    }

    /// 목록 화면의 프레임을 연다. 아이콘 보기에서는 프레임 밖에서 아이콘을 한 장씩 읽어 올린다.
    fn list_begin(&mut self) -> bool {
        let mut loaded: Option<Vec<u8>> = None;
        let mut pending = false;
        if self.view == View::Icons {
            let first = self.selected / ICON_SLOTS * ICON_SLOTS;
            if self.icons.first != Some(first) {
                self.icons = Icons { first: Some(first), ..Icons::default() };
            }
            pending = self.icons.next < ICON_SLOTS && first + self.icons.next < self.rows();
            if pending {
                let id = self.row_icon(self.row(first + self.icons.next)).to_string();
                let root = format!("{}/icons", self.tool.pkg.root);
                loaded = [format!("{root}/{id}.565"), format!("{root}/{id}.rgba"), format!("{root}/fallback.rgba")]
                    .iter()
                    .find_map(|path| util::read_file(path, 16384).ok().filter(|d| d.len() == 8192 || d.len() == 16384));
            }
        }
        if !self.gfx.begin() {
            return false;
        }
        if pending {
            let slot = self.icons.next;
            self.icons.ready[slot] = loaded.is_some_and(|bytes| self.gfx.icon_upload(slot, &bytes));
            self.icons.next += 1;
            self.touch();
        }
        true
    }

    // ── 목록(위 화면) ───────────────────────────────────────────────────
    /// 첫 화면 알림 칸(두 줄)의 글과 색. 앞의 것일수록 급하다
    fn banner(&self) -> Option<(String, u32)> {
        let ips = &self.tool.state.ips;
        if !self.info.region_ok {
            return Some(("한국판(KOR) 본체가 아닙니다. 보기만 할 수 있습니다. (KOR region consoles only)".into(), RED));
        }
        let Some((major, minor, build)) = self.info.luma else {
            return Some(("Luma3DS가 아닙니다. 패치는 Luma3DS에서만 적용됩니다.".into(), RED));
        };
        if self.info.game_patching == Some(false) {
            return Some(("Luma 설정의 ｢Enable game patching｣이 꺼져 있습니다. 켜야 패치가 적용됩니다(SELECT를 누른 채 켜기).".into(), RED));
        }
        if self.info.external_modules == Some(false) && self.uses_sysmodules() {
            return Some((EXTERNAL_OFF_TEXT.into(), RED));
        }
        if let Some((path, _)) = ips.issues.first() {
            return Some((
                format!(
                    "지금 Luma가 읽지 못하는 IPS가 {}개 있습니다({} 등). 그 타이틀을 켜면 멈춥니다. 목록 끝 ｢본체·환경 정보｣를 보세요.",
                    ips.issues.len(),
                    short_luma(path)
                ),
                RED,
            ));
        }
        if !self.luma_tested() {
            return Some((format!("Luma3DS v{major}.{minor}.{build}는 이 도구가 실기에서 확인하지 않은 버전입니다. 이상하면 이전 boot.firm으로 되돌려 주세요."), RED));
        }
        // 도구를 새로 받으면 예전 판으로 켠 기능이 ｢손볼 곳 있음｣이 된다: 목록을 다 훑지 않아도 알게 한다(docs/TESTING.md T66).
        // 한국 공유 글꼴 폭(0.42배, 380px)으로 12개일 때도 두 줄(2026-12-07 계산)
        // ｢점검하고 손보기｣가 건너뛰는 것(다른 프로젝트가 비켜 둔 동안·남은 파일 때문에 남긴 것·로더를 멈추게 하는 남의 파일)은 세지 않는다
        let repair = self.tool.state.feats.iter().filter(|f| f.status == Status::Partial && !f.parked && !f.held && f.hazards == 0).count();
        if repair > 0 {
            return Some((format!("켜 둔 기능 {repair}개에 손볼 곳이 있습니다(도구를 새로 받았거나 다른 프로젝트가 파일을 바꿈). 목록 끝 ｢점검하고 손보기｣로 맞추십시오."), ORANGE));
        }
        None
    }

    /// 이 기능이 시스템 모듈 패치(luma/sysmodules)를 쓴다
    fn feature_uses_sysmodules(&self, index: usize) -> bool {
        self.tool.pkg.features[index].parts.iter().any(|p| self.tool.pkg.modules[p.module].sysmodule)
    }

    /// 시스템 모듈 패치를 쓰는 기능이 켜져 있거나, 다른 프로젝트(Nimbus 등)의 시스템 모듈 패치가 SD에 있다
    fn uses_sysmodules(&self) -> bool {
        let state = &self.tool.state;
        let ours = (0..self.tool.pkg.features.len()).any(|i| state.feats[i].enabled && self.feature_uses_sysmodules(i));
        let theirs = self.tool.pkg.others.iter().zip(&state.other_present).any(|((path, _), present)| *present && path.starts_with("luma/sysmodules"));
        ours || theirs
    }

    /// 이 기능이 패치하는 앱에 걸릴 3GX 플러그인의 SD 경로. 플러그인 로더가 꺼져 있으면 없다
    fn feature_plugin(&self, index: usize) -> Option<&str> {
        if self.info.plugin_loader == Some(false) {
            return None;
        }
        self.tool.pkg.features[index].parts.iter().find_map(|p| self.tool.state.plugins[p.module].as_deref())
    }

    fn luma_tested(&self) -> bool {
        self.info.luma.is_none_or(|(a, b, c)| self.tool.pkg.luma_is_tested(u32::from(a) << 16 | u32::from(b) << 8 | u32::from(c)))
    }

    // 160ms 동안만 테두리 빛을 줄인다. 멈춘 뒤에는 기존의 절전 그리기로 돌아간다.
    fn focus_pulse(&self) -> f32 {
        let left = 1.0 - now_ms().saturating_sub(self.focus_at).min(160) as f32 / 160.0;
        left * left
    }

    fn draw_tiles(&self, top: f32) {
        let pulse = self.focus_pulse();
        let per_page = TILE_COLS * TILE_ROWS;
        let first = self.selected / per_page * per_page;
        let height = (214.0 - top) / TILE_ROWS as f32;
        for index in first..self.rows().min(first + per_page) {
            let offset = index - first;
            let row = self.row(index);
            let x = 8.0 + (offset % TILE_COLS) as f32 * 129.0;
            let y = (top + (offset / TILE_COLS) as f32 * height).round();
            let selected = index == self.selected;
            self.gfx.tile(x, y, 122.0, (height - 5.0).round(), selected, pulse);
            let title = self.row_label(row);
            let size = if self.gfx.layout(title, 108.0, 0.43).len() > 2 { 0.39 } else { 0.43 };
            let lines = self.gfx.layout(title, 108.0, size);
            let line = self.gfx.line(size);
            let y0 = y + ((height - 19.0 - line * lines.len() as f32) * 0.5).max(2.0);
            for (n, (start, end)) in lines.into_iter().take(2).enumerate() {
                let part = &title[start..end];
                self.gfx.text((x + 61.0 - self.gfx.width(part, size) * 0.5).round(), (y0 + n as f32 * line).round(), size, INK, part);
            }
            let marked = self.row_marked(row);
            if let Some((_, word, color)) = self.row_state(row) {
                let center = if marked { 42.0 } else { 55.0 };
                let label_x = x + (center - self.gfx.width(word, 0.34) * 0.5).round().max(4.0);
                self.gfx.lamp(label_x, y + height - 17.0, color);
                self.gfx.text(label_x + 11.0, y + height - 20.0, 0.34, color, word);
            }
            if marked {
                self.gfx.mark(x + 116.0, (y + height - 21.0).round());
            }
        }
    }

    fn draw_icons(&self, top: f32) {
        let pulse = self.focus_pulse();
        let first = self.icons.first.unwrap_or(0);
        let height = (214.0 - top) / 2.0;
        for index in first..self.rows().min(first + ICON_SLOTS) {
            let offset = index - first;
            let x = 7.0 + (offset % ICON_COLS) as f32 * 98.0;
            let y = (top + (offset / ICON_COLS) as f32 * height).round();
            let selected = index == self.selected;
            self.gfx.tile(x, y, 92.0, (height - 6.0).round(), selected, pulse);
            if offset < self.icons.next && self.icons.ready[offset] {
                self.gfx.icon(offset, x + 22.0, y + 2.0);
            }
            if self.row_marked(self.row(index)) {
                self.gfx.mark(x + 89.0, y + 4.0);
            }
            let title = self.row_label(self.row(index));
            let size = if height < 80.0 || self.gfx.layout(title, 84.0, 0.34).len() > 2 { 0.30 } else { 0.34 };
            for (n, (start, end)) in self.gfx.layout(title, 84.0, size).into_iter().take(2).enumerate() {
                let part = &title[start..end];
                let left = x + (46.0 - self.gfx.width(part, size) * 0.5).round();
                self.gfx.text(left, y + 50.0 + n as f32 * self.gfx.line(size), size, INK, part);
            }
        }
    }

    fn draw_rows(&self, top: f32) {
        let step = 15.0;
        let visible = ((225.0 - top) / step) as usize;
        let first = if self.selected >= visible { self.selected - visible + 1 } else { 0 };
        for index in first..self.rows().min(first + visible) {
            let y = top + (index - first) as f32 * step;
            let row = self.row(index);
            if index == self.selected {
                self.gfx.cursor(6.0, y, 388.0, step);
            }
            match self.row_state(row) {
                Some((mark, word, color)) => {
                    let blocked = mark == "×";
                    if self.row_marked(row) {
                        // 표시한 줄: 상태 표시를 파란 칸에 흰 글자로(체크 상자처럼)
                        self.gfx.rect(9.0, y + 1.0, 0.45, 18.0, step - 2.0, BLUE);
                        self.gfx.text(12.0, y, 0.47, WHITE, mark);
                    } else {
                        self.gfx.text(12.0, y, 0.47, color, mark);
                    }
                    self.gfx.text(30.0, y, 0.47, if blocked { DIM } else { INK }, self.row_label(row));
                    self.gfx.text(288.0, y + 1.0, 0.42, color, word);
                }
                None => {
                    self.gfx.text(12.0, y, 0.47, BLUE, "→");
                    self.gfx.text(30.0, y, 0.47, BLUE, self.row_label(row));
                }
            }
        }
    }

    fn draw_list(&self) {
        let g = &self.gfx;
        g.scene(false, PAPER_TOP);
        g.header(400.0);
        g.footer(400.0);
        for i in 0..4 {
            let c = [GREEN, BLUE, ORANGE, RED][i];
            g.lamp(8.0 + (i%2) as f32 * 8.0, 5.0 + (i/2) as f32 * 8.0, c);
        }
        g.text(29.0, 4.0, 0.53, INK, "3DS 한국판 패치");
        let build = &self.tool.pkg.build;
        let build_x = 392.0 - g.width(build, 0.38);
        g.text(build_x, 6.0, 0.38, DIM, build);
        let marked = self.mark_count();
        if marked > 0 {
            // 표시한 기능 수와 켜는 법: 제목과 판 번호 사이에 들어가지 않으면 짧게
            let x = 36.0 + g.width("3DS 한국판 패치", 0.53);
            let long = format!("표시 {marked}개 · SELECT 켜기");
            if x + g.width(&long, 0.36) < build_x - 6.0 {
                g.text(x, 6.0, 0.36, BLUE, &long);
            } else {
                g.text(x, 6.0, 0.4, BLUE, &format!("표시 {marked}개"));
            }
        } else {
            let hint = if g.dark() { "\u{E004} 밝게" } else { "\u{E004} 어둡게" };
            g.text(181.0, 5.0, 0.41, BLUE, hint);
        }
        let top = match self.banner() {
            Some((text, color)) => g.wrapped(10.0, 26.0, 380.0, 0.42, color, 60.0, &text).min(57.0) + 4.0,
            None => 31.0,
        };
        let (moving, next) = match self.view {
            View::Tiles => {
                self.draw_tiles(top);
                ("십자 이동", "아이콘 보기")
            }
            View::Icons => {
                self.draw_icons(top);
                ("십자 이동", "목록 보기")
            }
            View::List => {
                self.draw_rows(top);
                ("↑↓ 고르기", "타일 보기")
            }
        };
        let per_page = match self.view { View::Tiles => TILE_COLS * TILE_ROWS, View::Icons => ICON_SLOTS, View::List => 0 };
        if per_page > 0 {
            let pages = self.rows().div_ceil(per_page);
            for i in 0..pages {
                let x = 200.0 + (i as f32 - pages as f32 / 2.0) * 12.0;
                g.lamp(x, 212.0, if i == self.selected / per_page { BLUE } else { DIM });
            }
        }
        // 칸(380)에 들어가면 표시 키도 알린다(아래 화면의 설명 줄에도 있다)
        let full = format!("{moving}  {BTN_A} 선택  {BTN_R} 표시  {BTN_X} {next}  {BTN_Y} 다시 읽기  START 끝내기");
        let footer = if g.width(&full, 0.4) <= 380.0 { full } else { format!("{moving}   {BTN_A} 선택   {BTN_X} {next}   {BTN_Y} 다시 읽기   START 끝내기") };
        g.text(10.0, 225.0, 0.4, DIM, &footer);
    }

    // ── 설명(아래 화면) ─────────────────────────────────────────────────
    fn draw_detail(&self) {
        let g = &self.gfx;
        g.scene(true, PAPER_BOTTOM);
        g.header(320.0);
        g.footer(320.0);
        let mut y = 5.0;
        match self.row(self.selected) {
            Row::Feature(i) => {
                let (f, st) = (&self.tool.pkg.features[i], &self.tool.state.feats[i]);
                y = g.wrapped(8.0, y, 304.0, 0.52, INK, 240.0, &f.label).max(27.0);
                g.text(8.0, y, 0.45, status_color(st.status), &format!("{} {}", status_mark(st.status), feature_word(st)));
                y += g.line(0.45) + 3.0;
                if f.id == "manual" {
                    g.text(8.0, y, 0.44, INK, &format!("시스템 메뉴 설명서  {}%", self.tool.pkg.manual_system));
                    y += g.line(0.44);
                    g.text(8.0, y, 0.44, INK, &format!("전체 설명서  {}%", self.tool.pkg.manual_all));
                    y += g.line(0.44) + 3.0;
                }
                y = g.wrapped(8.0, y, 304.0, 0.43, INK, 210.0, &f.summary) + 2.0;
                if !f.note.is_empty() {
                    y = g.wrapped(8.0, y, 304.0, 0.41, DIM, 210.0, &f.note) + 2.0;
                }
                if st.titles_total > 0 {
                    y = g.wrapped(8.0, y, 304.0, 0.41, DIM, 210.0, &format!("필요한 타이틀 {}개 중 {}개 확인", st.titles_total, st.titles_ok)) + 2.0;
                }
                if !st.reason.is_empty() {
                    y = g.wrapped(8.0, y, 304.0, 0.42, if st.status == Status::Blocked { RED } else { ORANGE }, 220.0, &st.reason) + 2.0;
                }
                if self.info.external_modules == Some(false) && self.feature_uses_sysmodules(i) {
                    y = g.wrapped(8.0, y, 304.0, 0.42, RED, 220.0, EXTERNAL_OFF_FEATURE_TEXT) + 2.0;
                }
                if let Some(path) = self.feature_plugin(i) {
                    g.wrapped(8.0, y, 304.0, 0.41, ORANGE, 220.0, &plugin_text(path));
                }
                let hint = match st.status {
                    Status::Off => "켜기",
                    Status::Blocked if !st.enabled && st.prepare => "준비하기(필요한 소프트 설치)",
                    Status::Blocked if !st.enabled => "까닭 보기",
                    Status::Blocked if st.prepare => "관리(소프트 설치·끄기)",
                    // 창에 ｢손보기｣가 나오는 것은 손볼 곳이 있을 때뿐이다(manage_feature)
                    Status::Partial => "관리(손보기·끄기)",
                    _ => "관리(끄기)",
                };
                let mark = if self.marks[i] {
                    format!("   {BTN_R} 표시 지우기")
                } else if self.tool.markable(i) {
                    format!("   {BTN_R} 표시")
                } else {
                    String::new()
                };
                g.text(8.0, 224.0, 0.42, DIM, &format!("{BTN_A} {hint}{mark}"));
            }
            Row::Family(f) => {
                let st = &self.tool.state.feats[self.family_first(f)];
                y = g.wrapped(8.0, y, 304.0, 0.52, INK, 240.0, &self.tool.pkg.families[f].1).max(27.0);
                g.text(8.0, y, 0.45, status_color(st.status), &format!("{} {}", status_mark(st.status), feature_word(st)));
                y += g.line(0.45) + 3.0;
                y = g.wrapped(8.0, y, 304.0, 0.43, INK, 210.0, "이 앱은 이 본체에 설치돼 있지 않습니다. 아래 지역판 가운데 가진 것을 설치하면 그 지역판의 한국어 패치를 켤 수 있습니다.") + 3.0;
                for member in self.tool.family_members(f) {
                    y = g.wrapped(8.0, y, 304.0, 0.42, DIM, 214.0, &format!("· {}", self.tool.pkg.features[member].label)) + 1.0;
                }
                let mark = if self.row_marked(Row::Family(f)) { "표시 지우기" } else { "표시" };
                g.text(8.0, 224.0, 0.42, DIM, &format!("{BTN_A} 지역판 고르기   {BTN_R} {mark}"));
            }
            Row::Forge(i) => {
                let (f, st) = (&self.tool.pkg.forges[i], &self.tool.state.forges[i]);
                let (mark, word, color) = forge_look(st, self.tool.state.region_ok);
                y = g.wrapped(8.0, y, 304.0, 0.52, INK, 240.0, &f.label).max(27.0);
                g.text(8.0, y, 0.45, color, &format!("{mark} {word}"));
                y += g.line(0.45) + 3.0;
                y = g.wrapped(8.0, y, 304.0, 0.43, INK, 210.0, &f.summary) + 2.0;
                // 손보기가 필요할 때는 일반 실행 안내 대신 진단 결과와 다음 동작을 끝까지 보여 준다.
                if !f.note.is_empty() && !(f.save.as_deref() == Some("plaza") && st.status == ForgeStatus::Partial) {
                    y = g.wrapped(8.0, y, 304.0, 0.41, DIM, 210.0, &f.note) + 2.0;
                }
                for (item, state) in f.items.iter().zip(&st.items) {
                    let have = state.have.map_or("없음".to_string(), |v| format!("v{v}"));
                    // 설치됐으면 목표 번호는 적지 않는다(받는 다른 번호로 설치돼 있으면 ｢목표｣와 달라 보여 헷갈린다)
                    let line = if let Some(p) = state.plaza {
                        format!("{} {have}  자료 {}/13  권한 {}/12", item.label, p.files.count_ones(), (p.rights & !1).count_ones())
                    } else if state.have == Some(item.version) && forge::is_plaza_dlc(f, item) {
                        format!("{} {have}  (목록 미확인)", item.label)
                    } else if state.done {
                        format!("{}  본체 {have}  (설치됨)", item.label)
                    } else {
                        format!("{}  본체 {have}  목표 v{}", item.label, item.version)
                    };
                    y = g.wrapped(8.0, y, 304.0, 0.40, INK, 220.0, &line) + 1.0;
                }
                if !st.reason.is_empty() {
                    g.wrapped(8.0, y + 2.0, 304.0, 0.42, if st.status == ForgeStatus::Blocked || st.needs_report { RED } else { ORANGE }, 222.0, &st.reason);
                }
                let hint = if st.status == ForgeStatus::Blocked {
                    "까닭 보기"
                } else if st.needs_report {
                    if st.changed { "점검 보고서·되돌리기" } else { "점검 보고서" }
                } else if forge::has_changes(&self.tool, i) {
                    "만들어 설치·되돌리기"
                } else {
                    "만들어 설치" // 정발판만 있으면 되돌릴 것이 없다(manage_forge)
                };
                g.text(8.0, 224.0, 0.42, DIM, &format!("{BTN_A} {hint}"));
            }
            Row::Action(a) => {
                let (_, label, _, help) = Self::action(a);
                y = (g.wrapped(8.0, y, 304.0, 0.52, INK, 240.0, label) + 4.0).max(29.0);
                y = g.wrapped(8.0, y, 304.0, 0.43, INK, 220.0, help) + 3.0;
                if a == Action::Batch {
                    let marked: Vec<&str> = (0..self.marks.len()).filter(|&i| self.marks[i]).map(|i| self.tool.pkg.features[i].label.as_str()).collect();
                    let text = if marked.is_empty() { "표시한 기능이 없습니다.".to_string() } else { format!("표시한 기능 {}개: {}", marked.len(), marked.join(", ")) };
                    g.wrapped(8.0, y, 304.0, 0.42, BLUE, 220.0, &text);
                }
                g.text(8.0, 224.0, 0.42, DIM, &format!("{BTN_A} 실행"));
            }
        }
    }

    // ── 대화 창(아래 화면) ──────────────────────────────────────────────
    /// 고르기 창. `options`가 비면 알림(Ⓐ 확인). Ⓑ나 종료 요청은 None. 글이 길면 ←→로 넘긴다.
    fn dialog(&mut self, title: &str, body: &str, options: &[&str], color: u32) -> Option<usize> {
        self.dialog_from(title, body, options, color, 0, "취소")
    }

    fn dialog_from(&mut self, title: &str, body: &str, options: &[&str], color: u32, initial: usize, back: &str) -> Option<usize> {
        let count = options.len();
        let pitch = match count { 1..=3 => 30.0, 4..=5 => 23.0, _ => 17.0 };
        let limit = 219.0 - count as f32 * pitch;
        let step = self.gfx.line(0.43);
        let lines = self.gfx.layout(body, 304.0, 0.43);
        let per_page = (((limit - 30.0) / step) as usize).max(1);
        let pages = lines.len().div_ceil(per_page).max(1);
        let (mut choice, mut page) = (initial, 0usize);
        self.touch();
        while self.input.alive() {
            let (down, _) = self.input.scan();
            if down & KEY_B != 0 {
                self.touch();
                return None;
            }
            if down & KEY_A != 0 {
                self.touch();
                return Some(choice);
            }
            if count > 0 && down & KEY_DOWN != 0 {
                choice = (choice + 1) % count;
            }
            if count > 0 && down & KEY_UP != 0 {
                choice = (choice + count - 1) % count;
            }
            if down & KEY_RIGHT != 0 && page + 1 < pages {
                page += 1;
            }
            if down & KEY_LEFT != 0 && page > 0 {
                page -= 1;
            }
            let in_backups = self.backup_view.is_some();
            if down != 0 || (!in_backups && self.icons_pending()) {
                self.touch();
            }
            if !self.due() || !(if in_backups { self.gfx.begin() } else { self.list_begin() }) {
                continue;
            }
            match &self.backup_view {
                Some((items, selected)) => self.draw_backup_list(items, *selected),
                None => self.draw_list(),
            }
            let g = &self.gfx;
            g.scene(true, PAPER_BOTTOM);
            g.header(320.0);
            g.footer(320.0);
            g.text(8.0, 4.0, 0.5, INK, title);
            for (n, &(start, end)) in lines.iter().skip(page * per_page).take(per_page).enumerate() {
                g.text(8.0, 30.0 + n as f32 * step, 0.43, color, &body[start..end]);
            }
            for (i, option) in options.iter().enumerate() {
                let y = limit + i as f32 * pitch;
                let h = if pitch > 17.0 { pitch - 5.0 } else { pitch };
                let text_y = y + ((h - step) * 0.5).round().max(1.0);
                if pitch > 17.0 {
                    g.tile(8.0, y, 304.0, h, i == choice, 0.0);
                } else if i == choice {
                    g.cursor(6.0, y, 308.0, h);
                }
                if i == choice {
                    g.text(13.0, text_y, 0.45, BLUE, "→");
                }
                let left = (160.0 - g.width(option, 0.45) * 0.5).round().max(30.0);
                g.text(left, text_y, 0.45, INK, option);
            }
            let mut footer = if count > 0 { format!("{BTN_A} 선택   {BTN_B} {back}") } else { format!("{BTN_A} 확인") };
            if pages > 1 {
                footer.push_str(&format!("   ←→ 글 넘기기({}/{pages})", page + 1));
            }
            g.text(8.0, 224.0, 0.42, DIM, &footer);
            g.end();
        }
        None
    }

    fn message(&mut self, title: &str, body: &str, color: u32) {
        self.dialog(title, body, &[], color);
    }

    fn confirm(&mut self, title: &str, body: &str, yes: &str) -> bool {
        self.dialog(title, body, &[yes, "취소"], INK) == Some(0)
    }

    // ── 작업 실행(진행 화면) ────────────────────────────────────────────
    /// `finished`가 있으면 끝난 화면이다: 막대와 하던 일 대신 그 글(걸린 시간)을 보인다.
    fn draw_progress(gfx: &Gfx, title: &str, progress: &Progress, footer: &str, finished: Option<&str>) {
        if !gfx.begin() {
            return;
        }
        let (step, logs) = progress.snapshot(11);
        gfx.scene(false, PAPER_TOP);
        gfx.header(400.0);
        gfx.text(10.0, 6.0, 0.55, INK, title);
        // 칸(y 30~236)에 들어가는 만큼 최신 줄부터 고른다: 기록이 길어도 마지막 줄(실패 까닭)은 늘 보인다
        let row = gfx.line(0.42);
        let rows = ((236.0 - 30.0) / row) as usize;
        let mut shown: Vec<(&str, u32)> = Vec::new();
        'fill: for line in logs.iter().rev() {
            let color = match crate::core::log_severity(line) { 3 => RED, 2 => ORANGE, _ => INK };
            for &(start, end) in gfx.layout(line, 380.0, 0.42).iter().rev() {
                if shown.len() >= rows {
                    break 'fill;
                }
                shown.push((&line[start..end], color));
            }
        }
        for (n, (text, color)) in shown.iter().rev().enumerate() {
            gfx.text(10.0, 30.0 + n as f32 * row, 0.42, *color, text);
        }
        gfx.scene(true, PAPER_BOTTOM);
        gfx.work_panel();
        let (done, total, step_at) = progress.numbers();
        let elapsed = now_ms().saturating_sub(step_at);
        if let Some(text) = finished {
            gfx.wrapped(20.0, 60.0, 280.0, 0.45, DIM, 96.0, text);
        } else {
            if !step.is_empty() {
                gfx.wrapped(20.0, 60.0, 280.0, 0.45, INK, 96.0, &step);
            }
            gfx.meter(20.0, 280.0, true);
            if total > 0 {
                let ratio = (done as f64 / total as f64).min(1.0) as f32;
                gfx.meter(20.0, 280.0 * ratio, false);
                let amount = if total >= 64 * 1024 {
                    format!("{} / {}", util::format_size(done), util::format_size(total))
                } else {
                    format!("{done} / {total}")
                };
                gfx.text(20.0, 120.0, 0.45, INK, &amount);
                let mut line = format!("{}%   {} 지남", (ratio * 100.0) as u32, clock(elapsed));
                if let Some(left) = progress.remaining(done) {
                    line.push_str(&format!("   약 {} 남음", clock(left.saturating_add(999))));
                } else if done < total && elapsed >= 4000 {
                    line.push_str("   속도 측정 중");
                }
                gfx.text(20.0, 138.0, 0.42, DIM, &line);
            } else {
                // 양을 알 수 없는 단계: 오가는 토막으로 살아 있음을 보인다
                let phase = (now_ms() % 2600) as f32 * std::f32::consts::TAU / 2600.0;
                let x = 120.0 * (1.0 - phase.cos());
                gfx.meter(20.0 + x, 40.0, false);
                gfx.text(20.0, 120.0, 0.42, DIM, &format!("{} 지남", clock(elapsed)));
            }
        }
        gfx.wrapped(8.0, 190.0, 304.0, 0.42, DIM, 240.0, footer);
        gfx.end();
    }

    /// 작업을 작업 스레드에서 돌리고 진행 화면을 보여 준다. 충돌 수를 돌려준다(실패·멈춤은 None).
    fn run_op(&mut self, title: &str, close: Close, changes: bool, job: impl FnOnce(&mut Tool, &mut N3dsPlat, &dyn Report) -> Res<u32>) -> Option<u32> {
        let progress = Progress::start(title);
        let notify = if close == Close::Ask { alerts() } else { 0 };
        let started = now_ms();
        // SAFETY: 슬립·HOME 허용 여부를 바꿀 뿐이다
        unsafe { super::ffi::ks_allow_sleep(0) };
        let footer = format!("전원을 끄거나 SD 카드를 빼지 마십시오.  {BTN_B} 멈추기");
        let result = {
            let App { tool, plat, gfx, input, .. } = self;
            let progress = &progress;
            let mut frame = 0u32;
            let boom = TEST_PANIC && input.scan().1 & KEY_L != 0;
            worker::run(
                progress,
                move || {
                    if boom {
                        panic!("시험: 작업 스레드에서 멈춤");
                    }
                    job(tool, plat, progress)
                },
                || {
                    let (_, held) = input.scan();
                    if held & KEY_B != 0 {
                        progress.cancel.store(true, Ordering::Relaxed);
                    }
                    input.alive(); // 종료 요청은 작업이 끝난 뒤에 따른다
                    // 대량 전송 중에는 초당 4장만 그린다. 취소 입력은 매 프레임 확인한다.
                    let interval = if progress.numbers().1 >= 4 << 20 { 15 } else { 6 };
                    if frame % interval == 0 {
                        Self::draw_progress(gfx, title, progress, &footer, None);
                    } else {
                        gfx.vblank();
                    }
                    frame += 1;
                    super::check_panic(gfx);
                },
            )
        };
        let took = format!("걸린 시간 {}", clock(now_ms().saturating_sub(started)));
        let outcome = crate::core::completion(&result, progress.severity.load(Ordering::Relaxed));
        if notify != 0 && outcome != 0 {
            // SAFETY: 작업 스레드가 끝났고, 잠자기를 다시 허용하기 전에 덮개 상태를 확인한다.
            let failed = unsafe { super::ffi::ks_notify(outcome, notify.into()) };
            if failed != 0 {
                progress.note(match failed {
                    1 => "알림 LED를 사용할 수 없습니다.",
                    2 => "완료 소리를 재생할 수 없습니다.",
                    _ => "알림 LED와 완료 소리를 사용할 수 없습니다.",
                });
            }
        }
        // SAFETY: 위에서 막은 것을 되돌린다
        unsafe { super::ffi::ks_allow_sleep(1) };
        progress.note(&took);
        self.changed |= changes;
        self.info.sd_free = crate::plat::Plat::free_space(&mut self.plat, Media::Sd);
        self.info.nand_free = crate::plat::Plat::free_space(&mut self.plat, Media::Nand);
        self.icons.first = None;
        self.refresh_rows();
        self.prune_marks();
        self.touch();
        let footer = match &result {
            Ok(0) if close == Close::Auto => return Some(0),
            Ok(0) => format!("끝났습니다.  {BTN_A} 확인"),
            Ok(n) => format!("끝났지만 겹치는 파일 {n}개는 바꾸지 않았습니다(위 화면).  {BTN_A} 확인"),
            Err(Fail::Cancelled) => format!("멈췄습니다. 하던 작업(설치하던 타이틀·만들던 파일)은 남기지 않았습니다.  {BTN_A} 확인"),
            Err(Fail::Msg(text)) => {
                progress.log(&format!("실패: {text}"));
                let full = format!("실패: {text}  {BTN_A} 확인");
                // 아래 화면의 맺음 칸(y 190~240)에 다 들어가지 않으면 줄인다: 온전한 글은 위 화면의 기록에 있다
                let fits = ((240.0 - 190.0) / self.gfx.line(0.42)) as usize;
                if self.gfx.layout(&full, 304.0, 0.42).len() > fits {
                    format!("실패했습니다. 까닭은 위 화면의 ｢실패:｣ 줄에 있습니다.  {BTN_A} 확인")
                } else {
                    full
                }
            }
        };
        while self.input.alive() {
            let (down, _) = self.input.scan();
            if down & KEY_A != 0 {
                break;
            }
            if self.due() {
                Self::draw_progress(&self.gfx, title, &progress, &footer, Some(&took));
            }
        }
        self.touch();
        result.ok()
    }

    // ── 기능 ────────────────────────────────────────────────────────────
    /// 겹쳐서 바꾸지 않은 파일이 있었다: 백업하고 덮어쓸지 묻고, 그러면 같은 기능들을 다시 켠다.
    fn offer_force(&mut self, title: &str, features: &[usize], conflicts: u32) {
        let body = format!(
            "다른 프로젝트의 파일과 겹쳐 바꾸지 않은 것이 {conflicts}개 있습니다(위 화면의 ｢충돌｣ 줄).\n\
             RomFS 파일은 백업한 뒤 덮어쓸 수 있습니다. code.ips의 같은 자리 충돌은 덮어쓰지 않습니다."
        );
        if self.dialog("겹치는 파일", &body, &["그대로 둔다", "백업하고 덮어쓴다"], ORANGE) == Some(1) {
            self.tool.env.force = true;
            self.run_op(title, Close::Ask, true, |tool, plat, report| tool.enable_each(features, plat, report));
            self.tool.env.force = false;
        }
    }

    /// 켤 기능들(`set`)의 모듈 폴더에 로더를 멈추게 하는 파일이 있으면 묻고 먼저 치운다. 계속해도 되면 true.
    fn clear_hazards_in(&mut self, set: Vec<bool>) -> bool {
        let Some(i) = (0..set.len()).find(|&i| set[i] && self.tool.state.feats[i].hazards != 0) else {
            return true;
        };
        let body = format!(
            "{}\n이 파일들을 SD 카드의 백업 폴더(k3ee/backup)로 옮긴 뒤 계속합니다.",
            crate::core::luma::hazard_text(self.tool.state.feats[i].hazards)
        );
        if !self.confirm("먼저 치울 파일이 있습니다", &body, "옮기고 계속") {
            return false;
        }
        self.run_op("파일 치우기", Close::Auto, true, |tool, _, report| {
            for i in (0..set.len()).filter(|&i| set[i]) {
                tool.clear_hazards(i, report)?;
            }
            Ok(0)
        })
        .is_some()
    }

    fn enable_feature(&mut self, index: usize) {
        let label = self.tool.pkg.features[index].label.clone();
        // 로더를 멈추게 하는 파일이 있으면 먼저 치운다
        if !self.clear_hazards_in(self.tool.closure(index)) {
            return;
        }
        let others = self.tool.feature_names(&self.tool.closure(index), index);
        let mut body = format!("｢{label}｣ 기능을 켭니다.\n");
        if !others.is_empty() {
            body.push_str(&format!("함께 켜는 기능: {others}\n"));
        }
        body.push_str("패치는 본체를 다시 켠 뒤 적용됩니다.");
        if !self.confirm("기능 켜기", &body, "켜기") {
            return;
        }
        let title = format!("켜기: {label}");
        if let Some(conflicts) = self.run_op(&title, Close::Ask, true, |tool, plat, report| tool.enable(index, plat, report)) {
            if conflicts > 0 {
                self.offer_force(&title, &[index], conflicts);
            }
        }
    }

    /// 필요한 타이틀이 없는 기능: SD 카드의 CIA를 찾고, 없는 시스템 타이틀은 닌텐도 서버에서 받아 설치한 뒤 켠다.
    fn prepare_feature(&mut self, index: usize) {
        let label = self.tool.pkg.features[index].label.clone();
        let (mut wants, mut found, mut missing): (Vec<Want>, Vec<(Want, crate::core::cia::CiaInfo)>, Vec<Want>) = (Vec::new(), Vec::new(), Vec::new());
        let planned = self.run_op("필요한 소프트 확인", Close::Auto, false, |tool, plat, report| {
            tool.refresh_titles(plat);
            tool.evaluate_all();
            wants = tool.missing(&tool.closure(index));
            (found, missing) = tool.plan_titles(&wants, report);
            Ok(0)
        });
        if planned.is_none() {
            return;
        }
        if found.is_empty() && missing.is_empty() {
            return self.enable_feature(index); // 그사이 갖춰졌다
        }
        // 받을 수 있는 것: 패치 묶음에 닌텐도 원본 해시가 있는 시스템 타이틀. 나머지는 사용자가 CIA를 넣어야 한다
        let (fetch, unavailable): (Vec<Want>, Vec<Want>) = missing.into_iter().partition(|w| self.tool.fetchable(w).is_some());
        if !unavailable.is_empty() {
            let mut body = String::from("다음 소프트가 설치돼 있어야 합니다.\n");
            for want in &unavailable {
                let version = want.versions.first().map_or(String::new(), |v| format!(" v{v}"));
                body.push_str(&format!("· {}{version} ({:016X})\n", want.name, want.tid));
            }
            body.push_str("그 CIA 파일을 SD 카드의 cias 폴더(또는 맨 위)에 넣고 다시 고르면, 이 도구가 내용을 확인한 뒤 설치합니다. 파일 이름은 상관없습니다.");
            return self.message("준비 필요", &body, ORANGE);
        }
        // 안내를 먼저, 목록을 뒤에 둔다(목록이 길면 다음 쪽으로 넘어간다)
        let fetched: Vec<&crate::core::pkg::Title> = fetch.iter().filter_map(|w| self.tool.fetchable(w)).map(|t| &self.tool.pkg.titles[t]).collect();
        let mut body = format!("｢{label}｣ 기능에 필요한 소프트 {}개를 설치한 뒤 켭니다.\n", found.len() + fetched.len());
        if !fetched.is_empty() {
            let total: u64 = fetched.iter().map(|t| t.total).sum();
            let which = if found.is_empty() { format!("모두({})", util::format_size(total)) } else { format!("그 가운데 {}개({})는", fetched.len(), util::format_size(total)) };
            body.push_str(&format!(
                "{which} 닌텐도 서버에서 받습니다(인터넷 연결 필요). 받기를 모두 마친 뒤에 설치를 시작하므로, 받다가 끊겨도 본체는 바뀌지 않습니다.\n"
            ));
        }
        // 시드 암호화 앱(core/seed.rs): 본체에 시드가 없으면 설치 전에 닌텐도 서버에 묻는다 — 서버에 붙는다는 것을 먼저 알린다
        if found.iter().any(|(want, _)| self.tool.pkg.seed_check(want.tid).is_some()) {
            body.push_str("실행에 필요한 시드가 본체에 없으면 설치 전에 닌텐도 서버에서 받아 본체에 등록합니다(인터넷 연결 필요).\n");
        }
        if found.iter().any(|(want, _)| want.media == Media::Nand) || fetched.iter().any(|t| t.media == Media::Nand) {
            body.push_str("본체 저장 메모리에 설치합니다. NAND 백업을 갖고 있는지 확인하십시오.\n");
        }
        for (want, info) in &found {
            let source = if crate::core::cdn::is_download(&self.tool.env.sd, &info.path) { "앞서 받아 둔 파일" } else { sd_relative(&info.path) };
            body.push_str(&format!("· {} v{} ← {source}\n", want.name, info.version));
        }
        for title in &fetched {
            body.push_str(&format!("· {} v{} ← 서버({})\n", title.name, title.version, util::format_size(title.total)));
        }
        let (heading, yes) = if fetched.is_empty() { ("설치하고 켜기", "설치하고 켜기") } else { ("받아서 설치하고 켜기", "받아서 설치하고 켜기") };
        if !self.confirm(heading, &body, yes) {
            return;
        }
        let title = format!("{heading}: {label}");
        let done = self.run_op(&title, Close::Ask, true, |tool, plat, report| {
            tool.obtain_titles(&wants, plat, report)?;
            tool.enable(index, plat, report)
        });
        if let Some(conflicts) = done.filter(|&n| n > 0) {
            self.offer_force(&title, &[index], conflicts);
        }
    }

    fn manage_feature(&mut self, index: usize) {
        let st = self.tool.state.feats[index].clone();
        let label = self.tool.pkg.features[index].label.clone();
        match st.status {
            Status::Off => return self.enable_feature(index),
            Status::Blocked if !st.enabled && st.prepare => return self.prepare_feature(index),
            Status::Blocked if !st.enabled => return self.message("켤 수 없습니다", &st.reason, RED),
            _ => {}
        }
        let dependents = self.tool.feature_names(&self.tool.dependents(index), index);
        let mut body = if st.reason.is_empty() { "이 기능은 켜져 있습니다.".to_string() } else { st.reason.clone() };
        if !dependents.is_empty() {
            body.push_str(&format!("\n끄면 이 기능에 기대는 {dependents}도 함께 꺼집니다."));
        }
        // 켜 둔 기능의 타이틀이 없어졌다(사용자가 지웠거나 본체를 초기화했다): 다시 설치할 수 있게 한다
        if st.status == Status::Blocked && st.prepare {
            match self.dialog(&label, &body, &["필요한 소프트 설치", "끄기", "취소"], RED) {
                Some(0) => return self.prepare_feature(index),
                Some(1) => {
                    self.run_op(&format!("끄기: {label}"), Close::Ask, true, |tool, _, report| tool.disable(index, report));
                }
                _ => {}
            }
            return;
        }
        let repairable = st.status == Status::Partial;
        let options: &[&str] = if repairable { &["손보기(다시 맞추기)", "끄기", "취소"] } else { &["끄기", "취소"] };
        let choice = self.dialog(&label, &body, options, if repairable { ORANGE } else { INK });
        match (choice, repairable) {
            (Some(0), true) => {
                if st.hazards != 0 {
                    return self.enable_feature(index);
                }
                let title = format!("손보기: {label}");
                if let Some(conflicts) = self.run_op(&title, Close::Ask, true, |tool, plat, report| tool.enable(index, plat, report)) {
                    if conflicts > 0 {
                        self.offer_force(&title, &[index], conflicts);
                    }
                }
            }
            (Some(1), true) | (Some(0), false) => {
                self.run_op(&format!("끄기: {label}"), Close::Ask, true, |tool, _, report| tool.disable(index, report));
            }
            _ => {}
        }
    }

    /// 지역판이 하나도 설치돼 있지 않은 앱: 어느 지역판을 준비할지 고르게 한다.
    fn manage_family(&mut self, family: usize) {
        let members = self.tool.family_members(family);
        let label = self.tool.pkg.families[family].1.clone();
        let mut names: Vec<String> = members.iter().map(|&i| self.tool.pkg.features[i].label.clone()).collect();
        names.push("취소".to_string());
        let options: Vec<&str> = names.iter().map(String::as_str).collect();
        let body = "쓸 지역판을 고르십시오. 그 CIA 파일이 SD 카드의 cias 폴더(또는 맨 위)에 있으면 내용을 확인한 뒤 설치합니다. 닌텐도 서버에서 받을 수 있는 시스템 소프트는 다음 화면에서 받을지 묻습니다.";
        if let Some(choice) = self.dialog(&label, body, &options, INK).filter(|&c| c < members.len()) {
            self.manage_feature(members[choice]);
        }
    }

    fn alert_settings(&mut self) {
        let body = "본체를 닫은 상태에서 작업이 끝날 때만 알려 줍니다.\n녹색은 완료, 노란색은 충돌·주의, 빨간색은 오류입니다. 설정은 바로 저장됩니다.\n소리는 본체 음량을 따릅니다.";
        let mut flags = alerts();
        let mut choice = 0;
        loop {
            let state = |bit: u8| if flags & bit != 0 { "켜짐" } else { "꺼짐" };
            let led = format!("알림 LED    {}", state(1));
            let sound = format!("완료 소리    {}", state(2));
            let Some(i @ 0..=1) = self.dialog_from("알림 설정", body, &[&led, &sound, "닫기"], INK, choice, "닫기") else { break };
            choice = i;
            flags ^= 1 << i;
            if let Err(e) = util::write_file(ALERT_PATH, &[b'0' + flags, b'\n']) {
                self.message("알림 설정을 저장할 수 없습니다", e.text(), RED);
                break;
            }
        }
    }

    // ── 한꺼번에 켜기 ───────────────────────────────────────────────────
    /// ｢여러 기능 한꺼번에 켜기｣ 줄이나 SELECT.
    fn batch_menu(&mut self) {
        let count = self.mark_count();
        let names = self.marked_names();
        let (body, options) = if count == 0 {
            (
                "표시한 기능이 없습니다. 목록에서 R로 켤 기능을 표시하거나, 권장 기능을 한 번에 표시하십시오.".to_string(),
                vec!["권장 기능 모두 표시".to_string(), "취소".to_string()],
            )
        } else {
            (
                format!("표시한 기능 {count}개: {names}"),
                vec![format!("표시한 {count}개 켜기"), "권장 기능 모두 표시".to_string(), "표시 모두 지우기".to_string(), "취소".to_string()],
            )
        };
        let options: Vec<&str> = options.iter().map(String::as_str).collect();
        let choice = self.dialog("여러 기능 한꺼번에 켜기", &body, &options, INK);
        // 고른 줄의 뜻: 표시가 없으면 [권장 표시, 취소], 있으면 [켜기, 권장 표시, 표시 지우기, 취소]
        let action = match choice {
            Some(c) if count == 0 => ["recommended", ""][c.min(1)],
            Some(c) => ["run", "recommended", "clear", ""][c.min(3)],
            None => "",
        };
        match action {
            "run" => self.run_batch(),
            "recommended" => self.mark_recommended(),
            "clear" => self.marks.iter_mut().for_each(|m| *m = false),
            _ => {}
        }
        self.touch();
    }

    fn marked_names(&self) -> String {
        let names: Vec<&str> = (0..self.marks.len()).filter(|&i| self.marks[i]).map(|i| self.tool.pkg.features[i].label.as_str()).collect();
        names.join(", ")
    }

    /// 권장 기능 가운데 지금 켤 수 있는 것을 표시만 한다(켜지 않는다): 무엇이 켜질지 목록에서 보고 R로 고친 뒤 켠다.
    fn mark_recommended(&mut self) {
        let picks = self.tool.recommended_marks();
        if picks.is_empty() {
            return self.message("권장 기능 모두 표시", "이 본체에서 켤 수 있는 권장 기능이 이미 모두 켜져 있습니다.", INK);
        }
        let mut body = format!("권장 기능 {}개를 표시했습니다.\n", picks.len());
        for &i in &picks {
            self.marks[i] = true;
            body.push_str(&format!("· {}\n", self.tool.pkg.features[i].label));
        }
        body.push_str("목록에서 R로 빼거나 더한 뒤, SELECT(또는 ｢여러 기능 한꺼번에 켜기｣)로 켜십시오.");
        self.message("권장 기능 모두 표시", &body, INK);
    }

    /// 표시한 기능을 켠다: 할 일을 먼저 읽어 보여 주고, 확인받은 뒤 받기 → 기능마다 설치·켜기를 차례로 한다.
    fn run_batch(&mut self) {
        let marks: Vec<usize> = (0..self.marks.len()).filter(|&i| self.marks[i]).collect();
        let mut set = vec![false; self.marks.len()];
        for &i in &marks {
            for (k, on) in self.tool.closure(i).into_iter().enumerate() {
                set[k] |= on;
            }
        }
        if !self.clear_hazards_in(set) {
            return;
        }
        let mut batch = Batch::default();
        if self
            .run_op("할 일 확인", Close::Auto, false, |tool, plat, report| {
                batch = tool.plan_batch(&marks, plat, report);
                Ok(0)
            })
            .is_none()
        {
            return;
        }
        let label = |tool: &Tool, i: usize| tool.pkg.features[i].label.clone();
        if batch.features.is_empty() {
            let mut body = String::from("켤 수 있는 기능이 없습니다.\n");
            for (i, why) in &batch.skipped {
                body.push_str(&format!("· {}: {why}\n", label(&self.tool, *i)));
            }
            return self.message("여러 기능 한꺼번에 켜기", &body, ORANGE);
        }
        let body = self.batch_body(&batch);
        if !self.confirm("여러 기능 한꺼번에 켜기", &body, &format!("{}개 켜기", batch.features.len())) {
            return;
        }
        let title = format!("한꺼번에 켜기({}개)", batch.features.len());
        let done = self.run_op(&title, Close::Ask, true, |tool, plat, report| tool.enable_batch(&batch, plat, report));
        if let Some(conflicts) = done.filter(|&n| n > 0) {
            self.offer_force(&title, &batch.features, conflicts);
        }
    }

    /// 한꺼번에 켜기의 확인 글: 안내를 먼저, 목록을 뒤에 둔다(길면 다음 쪽으로 넘어간다).
    fn batch_body(&self, batch: &Batch) -> String {
        let tool = &self.tool;
        let fetched: Vec<&crate::core::pkg::Title> = batch.fetch.iter().map(|&t| &tool.pkg.titles[t]).collect();
        let software = batch.found.len() + fetched.len();
        let mut body = format!("기능 {}개를 차례로 켭니다.", batch.features.len());
        if software > 0 {
            body.push_str(&format!(" 필요한 소프트 {software}개를 설치합니다."));
        }
        body.push('\n');
        if !fetched.is_empty() {
            let total: u64 = fetched.iter().map(|t| t.total).sum();
            body.push_str(&format!(
                "그 가운데 {}개({})는 닌텐도 서버에서 받습니다(인터넷 연결 필요). 모두 받은 뒤에 설치를 시작하므로, 받다가 끊겨도 본체는 바뀌지 않습니다.\n",
                fetched.len(),
                util::format_size(total)
            ));
        }
        if batch.found.iter().any(|(want, _)| tool.pkg.seed_check(want.tid).is_some()) {
            body.push_str("실행에 필요한 시드가 본체에 없으면 설치 전에 닌텐도 서버에서 받아 본체에 등록합니다(인터넷 연결 필요).\n");
        }
        body.push_str("한 번에 한 가지씩 합니다. 기능마다 소프트를 설치하고 켠 뒤 다음으로 넘어갑니다. 중간에 실패하면 거기서 멈추고, 앞서 켠 기능은 그대로 둡니다.\n");
        if batch.found.iter().any(|(want, _)| want.media == Media::Nand) || fetched.iter().any(|t| t.media == Media::Nand) {
            body.push_str("본체 저장 메모리에 설치합니다. NAND 백업을 갖고 있는지 확인하십시오.\n");
        }
        if software > 0 {
            body.push_str("시간이 걸립니다. 충전기를 꽂아 두십시오.\n");
        }
        if !batch.skipped.is_empty() {
            body.push_str("빼는 기능:\n");
            for (i, why) in &batch.skipped {
                body.push_str(&format!("· {}: {why}\n", tool.pkg.features[*i].label));
            }
        }
        body.push_str("켜는 기능:\n");
        for &i in &batch.features {
            let closure = tool.closure(i);
            // 표시하지 않았는데 함께 켜지는 기능(이미 켜진 것은 빼고)
            let extra: Vec<String> = (0..closure.len())
                .filter(|&k| closure[k] && k != i && !batch.features.contains(&k) && tool.state.feats[k].status != Status::On)
                .map(|k| tool.pkg.features[k].label.clone())
                .collect();
            if extra.is_empty() {
                body.push_str(&format!("· {}\n", tool.pkg.features[i].label));
            } else {
                body.push_str(&format!("· {} (함께: {})\n", tool.pkg.features[i].label, extra.join(", ")));
            }
        }
        if software > 0 {
            body.push_str("설치하는 소프트:\n");
            for (want, info) in &batch.found {
                let source = if crate::core::cdn::is_download(&tool.env.sd, &info.path) { "앞서 받아 둔 파일" } else { sd_relative(&info.path) };
                body.push_str(&format!("· {} v{} ← {source}\n", want.name, info.version));
            }
            for title in &fetched {
                body.push_str(&format!("· {} v{} ← 서버({})\n", title.name, title.version, util::format_size(title.total)));
            }
        }
        body.push_str("패치는 본체를 다시 켠 뒤 적용됩니다.");
        body
    }

    // ── 만들어 설치 ─────────────────────────────────────────────────────
    fn manage_forge(&mut self, index: usize) {
        let st = self.tool.state.forges[index].clone();
        let label = self.tool.pkg.forges[index].label.clone();
        if st.status == ForgeStatus::Blocked {
            return self.message("쓸 수 없습니다", &st.reason, RED);
        }
        // 정발판만 설치돼 있으면 ｢손보기｣·｢되돌리기｣가 아니다(되돌릴 것이 없다)
        let installed = forge::has_changes(&self.tool, index);
        let first = if st.needs_report { "실기 점검 보고서" } else if installed { "만들어 설치(손보기)" } else { "만들어 설치" };
        let options: &[&str] = if installed { &[first, "원래대로 되돌리기", "취소"] } else { &[first, "취소"] };
        let forge = &self.tool.pkg.forges[index];
        let note = forge.note.clone();
        let body = if forge.save.as_deref() == Some("plaza") && st.status == ForgeStatus::Partial {
            &st.reason
        } else if forge.save.as_deref() == Some("plaza") && st.status == ForgeStatus::Done {
            &note
        } else if forge.save.as_deref() == Some("plaza") && !installed && st.items.iter().zip(&forge.items).any(|(state, item)| state.have.is_some() && state.have == item.official) {
            "지금 정발판이 설치되어 있습니다. 광장에서 업데이트를 계속 요구하면 광장을 닫으십시오. 후기판에서 진행한 기록이 있으면 정발판에서 쓰던 광장 백업을 먼저 확인하세요."
        } else {
            "설치된 자료나 SD의 복호화된 CIA를 읽어 새 버전을 만듭니다. 원본 CIA는 설치하지 않습니다. 만든 파일을 모두 확인한 뒤 설치합니다."
        };
        match (self.dialog(&label, body, options, if st.needs_report { RED } else { INK }), installed) {
            (Some(0), _) if st.needs_report => {
                let (_, status) = self.ticket_status();
                self.run_selftest(&status);
            }
            (Some(0), _) => self.forge_install(index, &label),
            (Some(1), true) => self.forge_rollback(index, &label),
            _ => {}
        }
    }

    fn forge_install(&mut self, index: usize, label: &str) {
        let mut plan = forge::Plan::default();
        if self.run_op("할 일 확인", Close::Auto, false, |tool, plat, report| {
            plan = forge::plan(tool, index, plat, report);
            Ok(0)
        })
        .is_none()
        {
            return;
        }
        if !plan.problems.is_empty() {
            return self.message("준비 필요", &plan.problems.join("\n"), ORANGE);
        }
        let mut body = String::new();
        for line in &plan.lines {
            body.push_str(&format!("· {line}\n"));
        }
        if plan.space > 0 {
            body.push_str(&format!("SD 카드 빈 공간 {} 필요. ", util::format_size(plan.space)));
        }
        body.push_str("시간이 걸립니다. 충전기를 꽂아 두고, 끝날 때까지 전원을 끄지 마십시오.");
        if !self.confirm(label, &body, "시작") {
            return;
        }
        let stamp = util::now_stamp();
        self.run_op(&format!("만들어 설치: {label}"), Close::Ask, true, |tool, plat, report| {
            forge::install(tool, index, &plan, &stamp, plat, report).map(|()| 0)
        });
    }

    fn forge_rollback(&mut self, index: usize, label: &str) {
        let mut plan = forge::RollbackPlan::default();
        if self.run_op("할 일 확인", Close::Auto, false, |tool, plat, report| {
            plan = forge::rollback_plan(tool, index, plat, report)?;
            Ok(0)
        })
        .is_none()
        {
            return;
        }
        if plan.is_empty() {
            return self.message(label, "되돌릴 것이 없습니다.", INK);
        }
        let mut body = String::new();
        if self.tool.pkg.forges[index].save.as_deref() == Some("plaza") {
            body.push_str("광장을 닫고 진행해 주세요.\n");
        }
        for (k, action) in &plan.steps {
            let item = &self.tool.pkg.forges[index].items[*k];
            match action {
                forge::Revert::Install(info, _) => body.push_str(&format!("· {}: 정발 v{}로 되돌림 ← {}\n", item.label, info.version, sd_relative(&info.path))),
                forge::Revert::Remove => body.push_str(&format!("· {}: 설치 전에 없었던 항목 제거\n", item.label)),
                forge::Revert::Tickets(_) => body.push_str(&format!("· {}: 남은 티켓 확인·복원\n", item.label)),
            }
        }
        body.push_str("티켓은 설치 전의 구성으로 돌아갑니다. ");
        let saved = forge::saved_before(&self.tool.env.sd, &self.tool.pkg.forges[index]);
        let save = plan.resume.as_ref().map_or(saved.as_deref(), |prev| prev.as_deref());
        if let Some(folder) = save {
            let date = folder.rsplit('/').next().unwrap_or_default();
            body.push_str(&format!("\n현재 진행을 백업하고 광장만 설치 전({date})으로 되돌립니다. 이후 진행은 정발판에 반영되지 않습니다."));
        } else if plan.resume.is_some() {
            body.push_str("이전 도구에서 시작한 되돌리기를 마칩니다. 세이브는 유지됩니다.");
        } else if self.tool.pkg.forges[index].save.as_deref() == Some("plaza") && plan.steps.iter().any(|(_, a)| !matches!(a, forge::Revert::Tickets(_))) {
            return self.message(label, "설치 직전 백업을 확인할 수 없습니다. 현재 상태를 유지합니다.", ORANGE);
        }
        if let Some(warning) = plan.stock_warning {
            if self.dialog("정발 업데이트 필요", warning, &["취소", "설치 전 상태로 계속"], RED) != Some(1) { return; }
        }
        if self.dialog("원래대로 되돌리기", &body, &["취소", "되돌리기"], ORANGE) != Some(1) { return; }
        let stamp = util::now_stamp();
        self.run_op(&format!("되돌리기: {label}"), Close::Ask, true, |tool, plat, report| forge::rollback(tool, index, &plan, save, &stamp, plat, report).map(|()| 0));
    }

    // ── 백업 관리 ───────────────────────────────────────────────────────
    fn backup_label(&self, item: &Backup) -> String {
        self.tool.pkg.find_save(&item.set).map_or_else(|| "패치 백업".to_string(), |set| set.label.clone())
    }

    fn draw_backup_list(&self, items: &[Backup], selected: usize) {
        const VISIBLE: usize = BACKUP_ROWS;
        let g = &self.gfx;
        g.scene(false, PAPER_TOP);
        g.header(400.0);
        g.text(10.0, 7.0, 0.55, INK, "백업 관리");
        let count = format!("{}개", items.len());
        g.text(392.0 - g.width(&count, 0.42), 9.0, 0.42, DIM, &count);
        if items.is_empty() {
            g.text(12.0, 43.0, 0.47, DIM, "저장된 백업이 없습니다.");
        }
        let first = selected / VISIBLE * VISIBLE;
        for (i, item) in items.iter().enumerate().skip(first).take(VISIBLE) {
            let y = 35.0 + (i - first) as f32 * 22.0;
            if i == selected {
                g.cursor(7.0, y - 1.0, 386.0, 21.0);
            }
            g.text(13.0, y, 0.45, INK, &item.when());
            let label = if item.deleting { "삭제 재시도".to_string() } else { self.backup_label(item) };
            g.text(151.0, y, 0.43, if item.deleting { ORANGE } else { DIM }, &label);
        }
        if items.len() > VISIBLE {
            g.text(10.0, 213.0, 0.4, DIM, &format!("←→ 쪽 넘기기({}/{})", first / VISIBLE + 1, items.len().div_ceil(VISIBLE)));
        }
    }

    fn manage_backups(&mut self) {
        const VISIBLE: usize = BACKUP_ROWS;
        let mut items: Vec<Backup> = Vec::new();
        let mut selected = 0usize;
        let mut reload = true;
        self.touch();
        while self.input.alive() {
            if reload {
                match backups::list(&self.tool.env.sd, &self.tool.pkg) {
                    Ok(found) => items = found,
                    Err(e) => return self.message("백업 관리", e.text(), ORANGE),
                }
                selected = selected.min(items.len().saturating_sub(1));
                reload = false;
                self.touch();
            }
            let (down, _) = self.input.scan();
            if down & (KEY_B | KEY_START) != 0 {
                break;
            }
            if down & KEY_UP != 0 && selected > 0 {
                selected -= 1;
            }
            if down & KEY_DOWN != 0 && selected + 1 < items.len() {
                selected += 1;
            }
            if down & KEY_LEFT != 0 {
                selected = selected.saturating_sub(VISIBLE);
            }
            if down & KEY_RIGHT != 0 && !items.is_empty() {
                selected = (selected + VISIBLE).min(items.len() - 1);
            }
            if down != 0 {
                self.touch();
            }
            if down & KEY_A != 0 && !items.is_empty() {
                self.backup_view = Some((items.clone(), selected));
                self.backup_chosen(&items[selected].clone());
                self.backup_view = None;
                reload = true;
                continue;
            }
            if down & KEY_X != 0 && items.len() > 1 {
                self.backup_view = Some((items.clone(), selected));
                self.backup_duplicates(&items);
                self.backup_view = None;
                reload = true;
                continue;
            }
            if down & KEY_Y != 0 && !self.tool.pkg.saves.is_empty() {
                self.backup_view = Some((items.clone(), selected));
                self.backup_save_now();
                self.backup_view = None;
                reload = true;
                continue;
            }
            if !self.due() || !self.gfx.begin() {
                continue;
            }
            self.draw_backup_list(&items, selected);
            let g = &self.gfx;
            g.scene(true, PAPER_BOTTOM);
            g.header(320.0);
            if let Some(item) = items.get(selected) {
                g.text(8.0, 8.0, 0.52, INK, &self.backup_label(item));
                let mut y = g.wrapped(8.0, 39.0, 304.0, 0.43, DIM, 120.0, sd_relative(&item.path(&self.tool.env.sd))) + 6.0;
                let help = if item.deleting {
                    "지우다 만 백업입니다. 다시 지울 수 있습니다."
                } else if item.set.is_empty() {
                    "패치를 올리거나 치울 때 옮겨 둔 원래 파일입니다. 되돌리면 비어 있는 자리에만 다시 놓습니다."
                } else {
                    "세이브의 사본입니다. 되돌리기 전에 지금 세이브를 새 백업으로 떠 둡니다."
                };
                y = g.wrapped(8.0, y, 304.0, 0.43, INK, 190.0, help);
                let _ = y;
            }
            let mut footer = String::new();
            if !items.is_empty() {
                footer.push_str(&format!("{BTN_A} 되돌리기·지우기  "));
            }
            if items.len() > 1 {
                footer.push_str(&format!("{BTN_X} 중복 찾기  "));
            }
            g.text(8.0, 206.0, 0.42, DIM, &footer);
            let save = if self.tool.pkg.saves.is_empty() { String::new() } else { format!("{BTN_Y} 세이브 백업  ") };
            g.text(8.0, 222.0, 0.42, DIM, &format!("{save}{BTN_B} 돌아가기"));
            g.end();
        }
        self.touch();
    }

    fn backup_chosen(&mut self, item: &Backup) {
        let sd = self.tool.env.sd.clone();
        let label = self.backup_label(item);
        let head = format!("{label}  {}\n{}", item.when(), sd_relative(&item.path(&sd)));
        if item.deleting {
            if self.dialog("백업 관리", &head, &["지우기", "취소"], INK) == Some(0) {
                self.run_op("백업 지우기", Close::Auto, false, |tool, _, _| backups::delete(&sd, &tool.pkg, item).map(|()| 0));
            }
            return;
        }
        match self.dialog("백업 관리", &head, &["되돌리기(복원)", "지우기", "취소"], INK) {
            Some(0) if item.set.is_empty() => {
                let body = "이 백업의 파일을 원래 자리로 되돌립니다. 그 자리에 이미 파일이 있으면 덮어쓰지 않고, 켜 둔 패치가 있는 폴더는 건너뜁니다.";
                if self.confirm("패치 백업 되돌리기", body, "되돌리기") {
                    self.run_op("패치 백업 되돌리기", Close::Ask, true, |tool, plat, report| {
                        let done = backups::restore_patch(tool, item, report)?;
                        report.log(&format!("되돌림 {}개, 이미 같은 파일 {}개, 남겨 둔 것 {}개", done.copied, done.same, done.kept));
                        tool.scan(plat, false, report)?;
                        Ok(0)
                    });
                }
            }
            Some(0) => {
                let Some(set) = self.tool.pkg.find_save(&item.set).cloned() else { return };
                // 되돌리면 그 소프트가 열리지 않게 되는 조합(정발판 광장에 후기판 세이브)은 묻기 전에 까닭을 알린다
                match forge::manual_restore_problem(&self.tool, &set.id, &item.path(&sd)) {
                    Ok(None) => {}
                    Ok(Some(why)) => {
                        self.dialog("세이브 되돌리기", &why, &["닫기"], ORANGE);
                        return;
                    }
                    Err(e) => {
                        self.dialog("세이브 되돌리기", e.text(), &["닫기"], ORANGE);
                        return;
                    }
                }
                let body = format!(
                    "｢{}｣를 이 백업({})의 내용으로 되돌립니다.\n지금 세이브는 먼저 새 백업으로 떠 두고, 백업 사본이 온전한지 확인한 뒤에 씁니다.\n그 소프트를 닫은 상태에서 하십시오.",
                    set.label,
                    item.when()
                );
                if self.dialog("세이브 되돌리기", &body, &["취소", "되돌리기"], ORANGE) == Some(1) {
                    let folder = item.path(&sd);
                    let stamp = util::now_stamp();
                    self.run_op("세이브 되돌리기", Close::Ask, false, |tool, plat, report| {
                        let kept = forge::restore_save(tool, &set, &folder, &stamp, plat, report)?;
                        if let Some(kept) = kept {
                            report.log(&format!("되돌리기 전의 세이브: {}", sd_relative(&kept)));
                        }
                        Ok(0)
                    });
                }
            }
            Some(1) => {
                let body = format!("{head}\n\n이 백업을 SD 카드에서 지웁니다. 지운 백업은 되돌릴 수 없습니다.");
                if self.dialog("백업 지우기", &body, &["취소", "지우기"], ORANGE) == Some(1) {
                    self.run_op("백업 지우기", Close::Auto, false, |tool, _, _| backups::delete(&sd, &tool.pkg, item).map(|()| 0));
                }
            }
            _ => {}
        }
    }

    fn backup_duplicates(&mut self, items: &[Backup]) {
        let sd = self.tool.env.sd.clone();
        let (mut groups, mut wasted) = (Vec::new(), 0u64);
        if self.run_op("내용이 같은 백업 찾기", Close::Auto, false, |tool, _, report| {
            (groups, wasted) = backups::duplicates(&sd, &tool.pkg, items, report)?;
            Ok(0)
        })
        .is_none()
        {
            return;
        }
        if groups.is_empty() {
            return self.message("중복 찾기", "내용이 같은 백업이 없습니다.", INK);
        }
        let extra: usize = groups.iter().map(|g| g.len() - 1).sum();
        let mut body = format!("내용이 같은 백업을 {}묶음 찾았습니다. 묶음마다 가장 새것만 남기고 {extra}개({})를 지웁니다.\n", groups.len(), util::format_size(wasted));
        for group in &groups {
            let names: Vec<String> = group[1..].iter().map(|&i| items[i].when()).collect();
            body.push_str(&format!("· 남김 {} / 지움 {}\n", items[group[0]].when(), names.join(", ")));
        }
        if self.dialog("중복 정리", &body, &["그대로 둔다", "정리한다"], ORANGE) == Some(1) {
            self.run_op("중복 정리", Close::Ask, false, |tool, _, report| backups::prune(&sd, &tool.pkg, items, &groups, report).map(|_| 0));
        }
    }

    fn backup_save_now(&mut self) {
        let labels: Vec<String> = self.tool.pkg.saves.iter().map(|s| s.label.clone()).collect();
        let mut options: Vec<&str> = labels.iter().map(String::as_str).collect();
        options.push("취소");
        let body = "본체의 세이브와 SD의 확장 데이터를 읽어 SD 카드의 k3ee/save-backup 아래 새 폴더에 복사합니다. 쓴 뒤 다시 읽어 대조합니다. 그 소프트를 닫은 상태에서 하십시오.";
        let Some(choice) = self.dialog("세이브 백업", body, &options, INK).filter(|&c| c < labels.len()) else {
            return;
        };
        let set = self.tool.pkg.saves[choice].clone();
        let (sd, stamp, region_ok) = (self.tool.env.sd.clone(), util::now_stamp(), self.info.region_ok);
        self.run_op(&format!("세이브 백업: {}", set.label), Close::Ask, false, |_, plat, report| {
            savebak::check(region_ok, &set, plat)?;
            if savebak::backup(&sd, &set, &stamp, plat, report)?.is_none() {
                report.log("본체에 이 소프트의 세이브가 아직 없습니다.");
            }
            Ok(0)
        });
    }

    // ── 본체·환경 정보 ──────────────────────────────────────────────────
    fn ticket_status(&mut self) -> (bool, String) {
        // 티켓 보존이 되는 본체인지 한 번 본다(티켓 데이터베이스를 읽기 전용으로 열어 서명된 티켓 한 장을 확인)
        let tickets = tickets::selfcheck(&mut self.plat);
        if !tickets.2.is_empty() {
            // 안 되는 까닭(결과 코드 등)은 화면에 다 못 적으므로 기록 파일에 남긴다
            worker::note_line(&format!("{} - {}", tickets.1, tickets.2));
        }
        (tickets.0, tickets.1)
    }

    fn show_info(&mut self) {
        let tickets = self.ticket_status();
        self.touch();
        let (mut selftest, mut netdiag) = (false, false);
        while self.input.alive() {
            let (down, _) = self.input.scan();
            if down & (KEY_A | KEY_B) != 0 {
                break;
            }
            if down & KEY_Y != 0 {
                selftest = true;
                break;
            }
            if down & KEY_X != 0 {
                netdiag = true;
                break;
            }
            if !self.due() || !self.gfx.begin() {
                continue;
            }
            let (g, info, state, pkg) = (&self.gfx, &self.info, &self.tool.state, &self.tool.pkg);
            g.scene(false, PAPER_TOP);
            g.header(400.0);
            g.text(10.0, 6.0, 0.55, INK, "본체·환경 정보");
            let mut y = 32.0;
            // 줄이 길면(긴 Luma 경고·큰 숫자) 잘리지 않고 다음 줄로 넘어간다
            let mut line = |color: u32, text: &str| {
                y = g.wrapped(12.0, y, 378.0, 0.45, color, 222.0, text);
            };
            line(INK, &format!("기종: {}{}", info.model_name, if info.is_new3ds { " (New 계열)" } else { " (구형 계열)" }));
            line(
                if info.region_ok { INK } else { RED },
                &format!(
                    "지역: {}   시스템 버전: {}",
                    if info.region_ok { "한국(KOR)" } else { "한국판이 아님" },
                    if info.firmware.is_empty() { "알 수 없음" } else { &info.firmware }
                ),
            );
            match info.luma {
                Some((a, b, c)) => {
                    let tested = self.luma_tested();
                    line(if tested { INK } else { ORANGE }, &format!("Luma3DS: v{a}.{b}.{c}{}", if tested { " (실기 확인된 버전)" } else { " (실기에서 확인하지 않은 버전)" }));
                }
                None => line(RED, "Luma3DS: 확인되지 않음"),
            }
            if state.ips.checked == 0 {
                line(INK, "IPS 점검: SD에 IPS 패치 없음");
            } else if state.ips.issues.is_empty() {
                line(INK, &format!("IPS 점검: SD의 {}개 모두 지금 Luma 규칙에 맞음", state.ips.checked));
            } else {
                line(RED, &format!("IPS 점검: {}개 중 {}개 문제 - {}", state.ips.checked, state.ips.issues.len(), short_luma(&state.ips.issues[0].0)));
            }
            let patching = match info.game_patching {
                Some(true) => "켜짐",
                Some(false) => "꺼짐",
                None => "알 수 없음(luma/config.ini 없음)",
            };
            // 플러그인 로더는 같은 줄에(줄이 늘면 아래 SELECT 안내가 칸 밖으로 밀린다). 우리 앱에 걸리는 플러그인 수는 아래 화면에
            let plugin = match info.plugin_loader {
                Some(true) => "켜짐",
                Some(false) => "꺼짐",
                None => "알 수 없음",
            };
            let joined = format!("Enable game patching: {patching}   플러그인 로더: {plugin}");
            if g.width(&joined, 0.45) <= 378.0 {
                line(if info.game_patching == Some(false) { RED } else { INK }, &joined);
            } else {
                line(if info.game_patching == Some(false) { RED } else { INK }, &format!("Enable game patching: {patching}"));
            }
            // 한 줄로 둔다(두 줄이면 아래 안내문의 SELECT 안내가 칸 밖으로 밀렸다, 2026-12-07 Azahar). 뜻은 첫 화면 알림·기능 설명에 적는다
            let external = match info.external_modules {
                Some(true) => "켜짐",
                Some(false) => "꺼짐",
                None => "알 수 없음",
            };
            line(
                if info.external_modules == Some(false) && self.uses_sysmodules() { RED } else { INK },
                &format!("Enable loading external FIRMs and modules: {external}"),
            );
            let size = |bytes: Option<u64>| bytes.map_or("?".to_string(), util::format_size);
            line(INK, &format!("빈 공간: SD {} / 본체 저장 메모리 {}", size(info.sd_free), size(info.nand_free)));
            line(INK, &format!("패치 묶음: {}   팩 파일: {}개", pkg.build, state.packs.len()));
            line(if tickets.0 { INK } else { ORANGE }, &tickets.1);
            y += 4.0;
            if info.luma.is_some_and(|(a, b, _)| a < 13 || (a == 13 && b < 4)) {
                y = g.wrapped(12.0, y, 376.0, 0.42, ORANGE, 222.0, "Luma3DS 13.4 이상을 권합니다(교체 파일 오류가 고쳐진 버전).");
            }
            // 칸이 모자라면 끝 줄부터 잘린다: 가장 중요한 SELECT 안내를 앞에 둔다(한국 공유 글꼴 폭으로 3줄, 2026-12-07 계산)
            g.wrapped(
                12.0,
                y,
                376.0,
                0.42,
                DIM,
                222.0,
                "문제가 생기면 SELECT를 누른 채 켜서 ｢Enable game patching｣을 끄십시오. \
                 설치·삭제는 지금 켠 NAND에 하고, 패치 파일(SD)은 두 NAND에 함께 걸립니다.",
            );
            g.text(10.0, 225.0, 0.4, DIM, &format!("{BTN_A} 돌아가기   {BTN_Y} 실기 점검 보고서(읽기만 함)   {BTN_X} 온라인 접속 진단"));
            g.scene(true, PAPER_BOTTOM);
            g.header(320.0);
            g.text(8.0, 6.0, 0.5, INK, "함께 쓰는 다른 프로젝트의 파일");
            let mut y = 30.0;
            for ((_, label), present) in pkg.others.iter().zip(&state.other_present) {
                g.text(10.0, y, 0.42, if *present { INK } else { DIM }, &format!("{} {label}", if *present { "●" } else { "○" }));
                y += 15.0;
            }
            y += 4.0;
            // 3GX 플러그인이 함께 걸리는 기능(모듈 이름은 길어 기능 이름으로). 한 줄이 넘으면 아래 줄이 칸 밖으로 밀린다
            let hit: Vec<&str> = (0..pkg.features.len()).filter(|&i| self.feature_plugin(i).is_some()).map(|i| pkg.features[i].label.as_str()).collect();
            if let Some(first) = hit.first() {
                let more = if hit.len() > 1 { format!(" 등 {}개", hit.len()) } else { String::new() };
                y = g.wrapped(10.0, y, 300.0, 0.42, ORANGE, 194.0, &format!("3GX 플러그인이 함께 걸림: {first}{more}"));
            }
            for (module, ms) in pkg.modules.iter().zip(&state.mods) {
                // 양보만 하는 공존 대상(그쪽 파일을 그대로 씀, 예: BadgeCade studio-stamp)은 적지 않는다: 바꿔 쓰는 파일이 없고,
                // 배지 센터 줄은 이름이 길어 한 줄을 넘기면 아래 줄(act 등)이 칸 밖으로 밀린다
                let companion = match (&module.companion, ms.companion) {
                    (Some(c), true) if !c.alts.is_empty() => format!("{} 설치됨(그에 맞춘 파일을 씁니다) ", c.name),
                    _ => String::new(),
                };
                if y >= 190.0 || (!ms.foreign_bytes && ms.files_foreign == 0 && companion.is_empty()) {
                    continue;
                }
                let line = format!(
                    "{}: {}{companion}{}",
                    module.label,
                    // 우리 조각을 아직 넣지 않았으면 ｢병합됨｣이 아니다(처음 켠 화면에서 사실과 달랐다, 2026-12-07 촬영 전 확인).
                    // 한 줄에 들어가야 한다: 두 줄이 되면 아래 줄(act 등)이 칸(y 190) 밖으로 밀려 빠진다
                    match (ms.foreign_bytes, ms.code_recorded) {
                        (true, true) => "다른 프로젝트의 code.ips와 병합됨 ",
                        (true, false) => "다른 프로젝트의 code.ips 있음 ",
                        _ => "",
                    },
                    if ms.files_foreign > 0 { "(겹치는 RomFS 파일 있음)" } else { "" }
                );
                y = g.wrapped(10.0, y, 300.0, 0.42, INK, 194.0, &line);
            }
            g.wrapped(8.0, 196.0, 304.0, 0.4, DIM, 240.0, "이 도구는 다른 프로젝트의 파일을 지우지 않습니다. 겹치는 파일은 병합하거나 .before-k3ee로 보관했다가 끌 때 되돌립니다.");
            g.end();
        }
        self.touch();
        if selftest {
            self.run_selftest(&tickets.1);
        }
        if netdiag {
            self.run_netdiag();
        }
    }

    /// 온라인 접속 진단(core::netdiag): 프록시·friends·계정 모듈의 상태를 읽어 SD의 k3ee/netdiag-<때>.txt에 적는다.
    /// 고르면 게임 서버 인증 요청을 한 번 보낸다(배지 뽑기 센터의 006-0112를 가르는 용도, docs/SHOP.md T83).
    fn run_netdiag(&mut self) {
        let info = &self.info;
        let head = vec![
            format!("기종: {}{}", info.model_name, if info.is_new3ds { " (New 계열)" } else { " (구형 계열)" }),
            format!("지역: {}   시스템 버전: {}", if info.region_ok { "한국(KOR)" } else { "한국판이 아님" }, if info.firmware.is_empty() { "알 수 없음" } else { &info.firmware }),
            format!(
                "Luma3DS: {}   NAND: {}",
                info.luma.map_or("확인되지 않음".to_string(), |(a, b, c)| format!("v{a}.{b}.{c}")),
                match info.emunand {
                    None if info.luma.is_some() => "sysNAND".to_string(),
                    None => "알 수 없음".to_string(),
                    Some(n) => format!("EmuNAND {}", n + 1),
                }
            ),
        ];
        let body = "인터넷 설정의 프록시와 friends·계정 모듈의 상태(로그인, 서버 구분, 계정의 국가·시간대)를 읽기만 해서 SD 카드의 k3ee/netdiag-<때>.txt에 적습니다. \
                    계정 ID·암호·토큰은 적지 않습니다. ｢게임 서버 로그인도 시험｣을 고르면 센터의 접속 준비에 쓰이는 인증 요청을 \
                    지금 계정의 서버(Pretendo·닌텐도, 프록시를 쓰면 그 프록시)에 한 번 보냅니다. 배지 저장은 시험하지 않습니다.";
        let Some(choice) = self.dialog("온라인 접속 진단", body, &["읽기만", "게임 서버 로그인도 시험", "취소"], INK).filter(|&c| c < 2) else {
            return;
        };
        let server = choice == 1;
        let (sd, stamp) = (self.tool.env.sd.clone(), util::now_stamp());
        self.run_op("온라인 접속 진단", Close::Ask, false, |_tool, plat, report| {
            report.log(if server {
                "읽기만 합니다. 게임 서버 인증은 한 번만 묻고 다시 시도하지 않습니다."
            } else {
                "읽기만 합니다. 인터넷에는 붙지 않습니다."
            });
            crate::core::netdiag::run(&sd, plat, &head, &stamp, server, report).map(|_| 0)
        });
    }

    /// 실기 점검 보고서(core::selftest): 읽기만 해서 SD의 k3ee/selftest-<때>.txt에 적는다. 그 파일을 PC로 옮겨 주면 된다.
    fn run_selftest(&mut self, tickets: &str) {
        let info = &self.info;
        let luma = info.luma.map_or("확인되지 않음".to_string(), |(a, b, c)| format!("v{a}.{b}.{c}"));
        let flag = |value: Option<bool>| match value {
            Some(true) => "켜짐",
            Some(false) => "꺼짐",
            None => "알 수 없음",
        };
        let head = vec![
            format!("기종: {}{}", info.model_name, if info.is_new3ds { " (New 계열)" } else { " (구형 계열)" }),
            format!("지역: {}   시스템 버전: {}", if info.region_ok { "한국(KOR)" } else { "한국판이 아님" }, if info.firmware.is_empty() { "알 수 없음" } else { &info.firmware }),
            format!(
                "Luma3DS: {luma}   NAND: {}   code.bps 씀: {}",
                match info.emunand {
                    None if info.luma.is_some() => "sysNAND".to_string(),
                    None => "알 수 없음".to_string(),
                    Some(n) => format!("EmuNAND {}", n + 1),
                },
                if self.tool.env.bps_ok { "예" } else { "아니오" }
            ),
            format!(
                "Enable game patching: {}   external FIRMs and modules: {}   플러그인 로더: {}",
                flag(info.game_patching),
                flag(info.external_modules),
                flag(info.plugin_loader)
            ),
            tickets.to_string(),
        ];
        let body = "설치된 소프트의 코드·RomFS, 티켓 데이터베이스, 시드, 세이브를 읽기만 해서 SD 카드의 k3ee/selftest-<때>.txt에 적습니다. \
                    본체와 SD의 다른 것은 바꾸지 않습니다. 닌텐도 서버 연결(TMD 하나와 시드 확인 하나를 받아 해시만 보고 버림)도 함께 볼 수 있습니다.";
        let Some(choice) = self.dialog("실기 점검 보고서", body, &["읽기만", "서버 연결도 시험", "취소"], INK).filter(|&c| c < 2) else {
            return;
        };
        let network = choice == 1;
        let (sd, stamp) = (self.tool.env.sd.clone(), util::now_stamp());
        self.run_op("실기 점검 보고서", Close::Ask, false, |tool, plat, report| {
            report.log(if network {
                "읽기만 합니다. SD에 보고서 파일 하나만 만들고, 닌텐도 서버에는 한 번씩만 묻습니다."
            } else {
                "읽기만 합니다. SD에 보고서 파일 하나만 만들고, 인터넷에는 붙지 않습니다."
            });
            crate::core::selftest::run(&sd, &tool.pkg, plat, &head, &stamp, network, report).map(|_| 0)
        });
    }

    // ── 주 화면 ─────────────────────────────────────────────────────────
    /// SD와 설치된 타이틀을 다시 읽는다.
    pub fn rescan(&mut self) -> bool {
        self.tool.state.cias = None;
        self.run_op("SD 카드와 설치된 타이틀을 읽는 중", Close::Auto, false, |tool, plat, report| tool.scan(plat, false, report).map(|()| 0)).is_some()
    }

    fn move_selection(&mut self, down: u32) {
        let rows = self.rows() as isize;
        let mut at = self.selected as isize;
        if self.view == View::List {
            if down & KEY_DOWN != 0 {
                at = (at + 1) % rows;
            } else if down & KEY_UP != 0 {
                at = (at + rows - 1) % rows;
            }
        } else {
            let cols = if self.view == View::Icons { ICON_COLS } else { TILE_COLS } as isize;
            if down & KEY_RIGHT != 0 {
                at = (at + 1) % rows;
            } else if down & KEY_LEFT != 0 {
                at = (at + rows - 1) % rows;
            } else if down & KEY_DOWN != 0 {
                at += cols;
                if at >= rows {
                    at %= cols;
                }
            } else if down & KEY_UP != 0 {
                at -= cols;
                if at < 0 {
                    at += (rows + cols - 1) / cols * cols;
                }
                if at >= rows {
                    at = rows - 1;
                }
            }
        }
        self.selected = at as usize;
    }

    pub fn main_loop(&mut self) {
        while self.input.alive() {
            let (down, held) = self.input.scan();
            if down & KEY_START != 0 {
                break;
            }
            if TEST_PANIC && down & KEY_SELECT != 0 && held & KEY_L != 0 {
                panic!("시험: 주 스레드에서 멈춤");
            }
            if down & KEY_L != 0 {
                if let Err(error) = self.gfx.switch_theme() {
                    self.message("테마를 저장할 수 없습니다", &error.text(), RED);
                }
                self.touch();
                continue;
            }
            if down & KEY_R != 0 {
                self.toggle_mark();
                continue;
            }
            if down & KEY_SELECT != 0 {
                self.batch_menu();
                continue;
            }
            if down & KEY_X != 0 {
                self.view = match self.view {
                    View::Tiles => View::Icons,
                    View::Icons => View::List,
                    View::List => View::Tiles,
                };
            }
            let previous = self.selected;
            self.move_selection(down);
            if self.selected != previous || down & KEY_X != 0 {
                self.focus_at = now_ms();
            }
            if now_ms().saturating_sub(self.focus_at) < 160 {
                self.touch();
            }
            if down != 0 {
                self.touch();
            }
            if down & KEY_Y != 0 {
                self.rescan();
                continue;
            }
            if down & KEY_A != 0 {
                match self.row(self.selected) {
                    Row::Feature(i) => self.manage_feature(i),
                    Row::Family(f) => self.manage_family(f),
                    Row::Forge(i) => self.manage_forge(i),
                    Row::Action(Action::Batch) => self.batch_menu(),
                    Row::Action(Action::Repair) => {
                        self.run_op("점검하고 손보기", Close::Ask, true, |tool, plat, report| tool.repair(plat, report));
                    }
                    Row::Action(Action::RemoveAll) => {
                        let body = "이 도구가 올린 패치를 모두 끄고, 병합했던 다른 프로젝트의 파일을 되돌립니다. 설치한 타이틀과 백업은 그대로 둡니다.";
                        if self.confirm("모두 끄기", body, "모두 끄기") {
                            self.run_op("모두 끄기", Close::Ask, true, |tool, _, report| tool.remove_all(report));
                        }
                    }
                    Row::Action(Action::Backups) => self.manage_backups(),
                    Row::Action(Action::Info) => self.show_info(),
                    Row::Action(Action::Alerts) => self.alert_settings(),
                }
                continue;
            }
            if self.icons_pending() {
                self.touch(); // 아이콘을 읽는 동안은 계속 그린다
            }
            if !self.due() || !self.list_begin() {
                continue;
            }
            self.draw_list();
            self.draw_detail();
            self.gfx.end();
        }
        if self.changed && !self.input.quit_requested() && self.confirm("끝내기", "바뀐 패치와 타이틀은 본체를 다시 켠 뒤 적용됩니다. 지금 다시 시작할까요?", "다시 시작") {
            // SAFETY: 본체를 다시 시작하라고 요청한다
            unsafe { super::ffi::ks_reboot() };
            for _ in 0..600 {
                if !self.input.alive() {
                    break;
                }
                self.gfx.vblank();
            }
        }
    }
}
