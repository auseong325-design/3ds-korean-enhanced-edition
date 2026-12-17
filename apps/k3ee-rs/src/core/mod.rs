//! 본체와 PC에서 함께 쓰는 로직. 화면·libctru를 모른다: 본체의 일은 `plat::Plat`로, 진행 알림은 `Report`로 받는다.

pub mod backups;
pub mod blz; // 코드(ExeFS .code) 압축 풀기: code.bps를 넣기 전에 설치된 코드를 확인한다
pub mod cdn; // 닌텐도 서버에서 시스템 타이틀 받기(받기는 SD에만 쓰고, 설치는 그 뒤에 따로)
pub mod cia;
mod cia_resource;
pub mod feature;
pub mod forge;
pub mod home;
pub mod http; // 평문 HTTP GET(소켓 위에서, 본체의 http:C를 거치지 않는다)
pub mod ips;
pub mod luma;
pub mod manifest;
pub mod netdiag; // 온라인 접속 진단(읽기만, 고를 때만 게임 서버 인증을 한 번 묻는다)
pub mod pack;
pub mod pkg;
pub mod plugins; // Luma 3GX 플러그인이 우리가 패치하는 앱에 걸리는지(알리기만 한다)
pub mod rsa;
pub mod savebak;
pub mod seed; // 시드 암호화 앱의 시드(본체의 시드 DB, 없으면 닌텐도 시드 서버에서)
pub mod selftest; // 실기 점검 보고서(읽기만 해서 SD에 적는다)
pub mod sha256;
pub mod ticket;
pub mod tickets;
pub mod util;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Fail {
    Msg(String),
    Cancelled,
}

pub fn log_severity(line: &str) -> u32 {
    if line.starts_with("실패") { 3 }
    else if line.starts_with("충돌") || line.starts_with("경고") { 2 }
    else { 0 }
}

/// 덮개를 닫고 마친 작업의 알림. 0 무음, 1 완료, 2 주의, 3 오류.
pub fn completion(result: &Res<u32>, severity: u32) -> i32 {
    match result {
        Err(Fail::Cancelled) => 0,
        Err(Fail::Msg(_)) => 3,
        Ok(_) if severity == 3 => 3,
        Ok(0) if severity == 0 => 1,
        Ok(_) => 2,
    }
}

#[test]
fn completion_priority() {
    assert_eq!(completion(&Ok(0), 0), 1);
    assert_eq!(completion(&Ok(2), 0), 2);
    assert_eq!(completion(&Ok(0), log_severity("경고: 확인")), 2);
    assert_eq!(completion(&Ok(0), log_severity("충돌: 그대로 둠")), 2);
    assert_eq!(completion(&Ok(1), log_severity("실패: 읽기")), 3);
    assert_eq!(completion(&Err(Fail::Msg("실패".into())), 2), 3);
    assert_eq!(completion(&Err(Fail::Cancelled), 2), 0);
}

impl Fail {
    pub fn text(&self) -> &str {
        match self {
            Fail::Msg(text) => text,
            Fail::Cancelled => "멈췄습니다.",
        }
    }
}

pub type Res<T> = Result<T, Fail>;

/// `fail!("…{}", x)` — 오류 문구와 함께 돌아간다.
#[macro_export]
macro_rules! fail {
    ($($arg:tt)*) => {
        return Err($crate::core::Fail::Msg(format!($($arg)*)))
    };
}

pub fn msg<T>(text: impl Into<String>) -> Res<T> {
    Err(Fail::Msg(text.into()))
}

/// 작업이 화면에 알리는 것. 본체에서는 작업 스레드가 부르고 그리기 스레드가 읽는다.
pub trait Report {
    /// 기록 한 줄(진행 화면 위쪽과 SD의 기록 파일).
    fn log(&self, line: &str);
    /// 지금 하는 일 한 줄. 막대는 0으로 돌린다.
    fn step(&self, text: &str);
    /// 지금 단계의 진행. `total`이 0이면 막대를 그리지 않는다.
    fn progress(&self, done: u64, total: u64);
    fn cancelled(&self) -> bool;
}

pub fn check_cancel(report: &dyn Report) -> Res<()> {
    if report.cancelled() {
        Err(Fail::Cancelled)
    } else {
        Ok(())
    }
}

/// 아무것도 알리지 않는 Report(시험·조용한 호출용).
pub struct Quiet;

impl Report for Quiet {
    fn log(&self, _: &str) {}
    fn step(&self, _: &str) {}
    fn progress(&self, _: u64, _: u64) {}
    fn cancelled(&self) -> bool {
        false
    }
}

/// 작업 환경: SD의 뿌리(`sdmc:` 또는 PC의 폴더), 패치 묶음의 뿌리, 이번 실행의 백업 폴더.
#[derive(Clone, Debug)]
pub struct Env {
    pub sd: String,
    pub backup_dir: String,
    /// 이 프로젝트가 올리지 않은 파일이 같은 자리에 있을 때 백업하고 덮어쓴다(code.ips의 바이트 충돌은 덮어쓰지 않는다).
    pub force: bool,
    /// 지금 Luma에 코드 패치를 code.bps로 넣어도 된다(본체에서는 `luma_bps_ok`, 시험의 기본값은 참). 아니면 code.ips로만 넣는다(docs/TESTING.md T65)
    pub bps_ok: bool,
}

/// code.bps를 처음 읽은 Luma3DS 판.
pub const LUMA_BPS_FIRST: (u8, u8) = (10, 1);
/// 로더 소스에서 code.bps 규칙을 확인한 마지막 Luma3DS 판(docs/TESTING.md T65: v10.1·v12.0·v13.0·v13.1.2·v13.3.3·v13.4·v13.5).
/// 확인한 것: `sysmodules/loader/source/patcher.c`의 `patchCode`가 내장 패치 → code.bps → code.ips → code.ups → 언어 → LayeredFS
/// 차례로 걸고, `bps_patcher.cpp`가 원본(코드 영역 전체 버퍼의 앞 원본 크기만큼)의 CRC를 보고 다르면 멈춘다는 것.
/// 다른 프로젝트의 code.ips가 같은 폴더에 있으면 이 차례가 바뀌는 순간 우리 code.bps의 원본 CRC가 어긋나 로더가 멈추므로,
/// 확인하지 않은 새 판에서는 code.bps를 쓰지 않는다. 새 판이 나오면 위 두 파일을 보고 이 값을 올린다
pub const LUMA_BPS_CHECKED: (u8, u8) = (13, 5);

/// 이 Luma3DS 판(주·부 번호)에 코드 패치를 code.bps로 넣어도 되는가. Luma를 알아보지 못하면(None, 에뮬레이터 등) 쓰지 않는다:
/// Azahar는 SD의 `luma/titles/<ID>/`에서 code.ips만 읽는다(docs/TESTING.md T65).
pub fn luma_bps_ok(version: Option<(u8, u8)>) -> bool {
    version.is_some_and(|v| LUMA_BPS_FIRST <= v && v <= LUMA_BPS_CHECKED)
}

impl Env {
    pub fn new(sd: &str, stamp: &str) -> Env {
        Env { sd: sd.to_string(), backup_dir: format!("{sd}/k3ee/backup/{stamp}"), force: false, bps_ok: true }
    }
}
