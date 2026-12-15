//! 온라인 접속 진단: 게임이 서버에 로그인하지 못할 때 본체 쪽 상태를
//! **읽기만 해서** SD의 `k3ee/netdiag-<때>.txt` 한 파일에 적는다. 화면의 기록에도 같은 줄을 줄여 보인다.
//!
//! 읽는 것: 인터넷 설정의 프록시, friends 모듈의 친구 서버 접속·친구 계정·서버 구분, 계정 모듈의 지금 계정(서버 계정 연결 여부·국가·시간대·서버 구분).
//! 사용자가 따로 고를 때만 게임 서버 인증 요청을 **한 번** 보낸다: 게임이 NEX에 로그인하기 전에 friends 모듈에 맡기는 요청
//! (frd:u RequestGameAuthentication)과 같은 모양이고, friends 모듈이 지금 계정의 NASC(닌텐도·Pretendo, 프록시를 쓰면 그 프록시를 거쳐)에 묻는다.
//! 실패해도 다시 보내지 않는다. 공개 서버에 처음 붙는 일은 소유자에게 먼저 알린다(AGENTS 2절).
//! 계정 ID·메일·암호·토큰은 적지 않는다: 있음·길이만 적는다.

use super::{check_cancel, util, Report, Res};
use crate::plat::{AccountState, FriendsState, GameAuth, OnlineState, Plat};

/// 보고서를 두는 SD 폴더(뿌리에서). 실기 점검 보고서와 같은 곳
pub const DIR: &str = super::selftest::DIR;

/// 배지 뽑기 센터(미국판)의 게임 서버 번호: 순정 v5136 코드 0x3D8374의 값(뒤에 접근 키가 이어진다)
pub const BADGE_SERVER_ID: u32 = 0x0013_4600;

/// 그 게임이 frd:u를 열자마자 알리는 앱 SDK 버전(frd:u 0x32 SetClientSdkVersion, 순정 v5136 코드 0x1A72D4의 값).
/// 알리지 않은 세션은 friends 모듈이 3.1 앞의 옛 앱으로 보고, Login을 부르지 않았으면 인증 요청을 바로 거절한다(`FRD_OLD_APP`).
pub const BADGE_SDK_VERSION: u32 = 0x0B00_02C8;

/// friends 모듈이 ｢다른 요청을 처리 중｣이라고 답하는 값. 게임은 이때 기다렸다 다시 한다
const FRD_BUSY: u32 = 0xC8A0_C7F0;

/// friends 모듈이 ｢옛 SDK 앱인데 친구 서버에 로그인하지 않았다｣로 거절하는 값(v21504의 0x1267C6).
/// SDK 버전을 알린 게임에는 나오지 않는다: 2026-12-14 실기에서 이 도구가 버전을 알리지 않고 보냈다가 받았다
const FRD_OLD_APP: u32 = 0xD8A0_C402;

fn yes(value: Option<bool>, on: &'static str, off: &'static str) -> &'static str {
    match value {
        Some(true) => on,
        Some(false) => off,
        None => "읽지 못함",
    }
}

fn number(value: Option<u8>) -> String {
    value.map_or("읽지 못함".to_string(), |v| v.to_string())
}

/// 오류 번호(XXXYYYY)를 화면에 나오는 꼴(XXX-YYYY)로
fn support_code(code: u32) -> String {
    format!("{:03}-{:04}", code / 10_000, code % 10_000)
}

pub fn proxy_line(state: &OnlineState) -> String {
    match &state.proxy {
        Ok(None) => "프록시: 안 씀".to_string(),
        Ok(Some(p)) => format!("프록시: 씀 {}:{}{}", p.host, p.port, if p.auth { " (사용자 인증 있음)" } else { " (사용자 인증 없음)" }),
        Err(code) => format!("프록시: 읽지 못함(결과 {code:08X})"),
    }
}

/// 친구 계정 번호의 뜻(Nimbus는 계정 2를 만들어 Pretendo에 쓴다)
fn friends_account_word(account: Option<u8>) -> &'static str {
    match account {
        Some(1) => " (닌텐도용)",
        Some(2) => " (Nimbus가 만든 Pretendo용)",
        _ => "",
    }
}

/// NASC 환경의 뜻: friends 모듈에는 주소가 환경마다 따로 있고, Nimbus 패치는 시험용 주소만 Pretendo로 바꾼다
fn nasc_word(env: u8) -> &'static str {
    match env {
        0 => "운영: 닌텐도 주소",
        1 => "시험용: Nimbus가 Pretendo로 돌리는 주소",
        2 => "개발용",
        _ => "모르는 값",
    }
}

pub fn friends_lines(f: &FriendsState) -> Vec<String> {
    let mut out = vec![format!(
        "친구 서버 접속: {}   친구 계정: {}{}",
        yes(f.online, "됨", "안 됨"),
        number(f.account),
        friends_account_word(f.account)
    )];
    out.push(match f.server {
        Some((env, kind, no)) => format!("서버: NASC 환경 {env}({}), 친구 서버 종류 {kind}·번호 {no}", nasc_word(env)),
        None => "서버: 읽지 못함".to_string(),
    });
    if let Some(code) = f.error {
        out.push(format!("friends 모듈에서 읽지 못한 것이 있음(첫 결과 {code:08X})"));
    }
    out
}

pub fn account_lines(a: &AccountState) -> Vec<String> {
    let mut out = vec![format!(
        "계정 수 {}   지금 계정 칸 {}   서버 계정(NNID·PNID) 연결: {}",
        number(a.count),
        number(a.slot),
        yes(a.linked, "됨", "안 됨")
    )];
    out.push(format!("국가: {}   시간대: {}", a.country.as_deref().unwrap_or("없음 또는 읽지 못함"), a.timezone.as_deref().unwrap_or("없음 또는 읽지 못함")));
    out.push(format!(
        "서버 구분: {}   이 계정의 친구 계정: {}",
        a.server.map_or("읽지 못함".to_string(), |(nnas, kind, no)| format!("계정 서버 종류 {nnas}, 친구 서버 종류 {kind}·번호 {no}")),
        number(a.friends_account)
    ));
    out.push(format!(
        "계정 확정: {}   마지막 인증 결과: {}",
        yes(a.committed, "예", "아니오"),
        a.last_auth.map_or("읽지 못함".to_string(), |code| format!("{code:08X}"))
    ));
    if let Some(code) = a.error {
        out.push(format!("계정 모듈에서 읽지 못한 것이 있음(첫 결과 {code:08X})"));
    }
    out
}

/// 게임 서버 주소를 받았는가(주소와 포트가 다 있어야 게임이 접속할 곳을 안다)
fn has_address(auth: &GameAuth) -> bool {
    matches!(&auth.data, Some(Ok(data)) if !data.address.is_empty() && data.port != 0)
}

pub fn auth_lines(auth: &GameAuth) -> Vec<String> {
    let mut out = Vec::new();
    let accepted = auth.request & 0x8000_0000 == 0;
    let code = if auth.error_code != 0 { format!(", 오류 번호 {}", support_code(auth.error_code)) } else { String::new() };
    out.push(format!("바로 돌아온 결과: {:08X} ({}{code})", auth.request, if accepted { "받아들여짐" } else { "거절" }));
    if !accepted {
        return out;
    }
    if auth.timed_out {
        out.push(format!("답: {}ms를 기다렸으나 오지 않음", auth.waited_ms));
        return out;
    }
    match &auth.data {
        Some(Ok(data)) => out.push(format!(
            "답({}ms): HTTP {}, NASC 결과 {}, 주소 {}, 토큰 {}",
            auth.waited_ms,
            data.http_status,
            data.nasc_result,
            if data.address.is_empty() { "없음".to_string() } else { format!("{}:{}", data.address, data.port) },
            if data.token_len == 0 { "없음".to_string() } else { format!("있음({}자)", data.token_len) }
        )),
        Some(Err(result)) => out.push(format!("답({}ms): 읽지 못함(결과 {result:08X}{code})", auth.waited_ms)),
        None => out.push("답: 없음".to_string()),
    }
    out
}

/// 한 줄 읽기: 게임이 ｢서버 주소를 얻는 단계｣에서 막힐 형편인가. 게임의 요청은 보낸 쪽 타이틀이 달라 서버의 답이 다를 수 있다.
pub fn verdict(auth: Option<&GameAuth>) -> String {
    let Some(auth) = auth else {
        return "게임 서버 인증은 시험하지 않았습니다(읽기만).".to_string();
    };
    if auth.request == FRD_BUSY {
        return "friends 모듈이 다른 요청을 처리 중이라 받지 않았습니다. 게임은 이때 기다렸다 다시 합니다. 잠시 뒤 다시 해 보십시오.".to_string();
    }
    if auth.request == FRD_OLD_APP {
        return "friends 모듈이 이 도구를 로그인하지 않은 옛 SDK 앱으로 보고 거절했습니다. 게임에는 해당하지 않는 거절이라 이 결과로는 알 수 없습니다.".to_string();
    }
    if auth.request & 0x8000_0000 != 0 {
        return "실패: friends 모듈이 요청을 바로 거절했습니다. 게임이 서버 주소를 얻지 못하는 경우입니다.".to_string();
    }
    if auth.timed_out {
        return "실패: friends 모듈의 답이 오지 않았습니다(시간 초과).".to_string();
    }
    match &auth.data {
        Some(Ok(_)) if has_address(auth) => "게임 서버 주소와 토큰을 받았습니다. 이 도구의 요청으로는 주소를 얻는 단계가 정상입니다.".to_string(),
        Some(Ok(_)) => "실패: 서버가 게임 서버 주소를 주지 않았습니다. 게임이 서버 주소를 얻지 못하는 경우입니다.".to_string(),
        _ => "실패: friends 모듈이 받아 둔 답을 읽지 못했습니다.".to_string(),
    }
}

/// T85/T88의 마지막 오류 스냅샷. 호스트·핸들·주소를 옮기지 않고 고정된 숫자 필드만 요약한다.
/// 각 명령의 마지막 응답은 서로 다른 요청일 수 있다. HTTP 상태를 오류의 원인으로 단정하지 않는다.
pub fn badge_snapshot(sd: &str) -> Option<String> {
    let latest = util::join(sd, "k3ee/t88.bin");
    let (trial, path) = if util::exists(&latest) {
        ("T88", latest)
    } else {
        ("T85", util::join(sd, "k3ee/t85.bin"))
    };
    let data = util::read_file(&path, 0x680).ok()?;
    if data.len() != 0x680 {
        return None;
    }
    let word = |off: usize| u32::from_le_bytes(data[off..off + 4].try_into().unwrap());
    let action = match word(0) {
        0x34b164 | 0x34b1ec => "새로 저장",
        0x34b270 | 0x34b2e4 => "저장 갱신",
        0x34b6b4 | 0x34b744 => "불러오기",
        0 => "자료 전송 기록 없음",
        _ => return None,
    };
    let result = word(24);
    if result >> 31 == 0 {
        return None;
    }
    let mut line = format!("배지 이전 시험판 {trial}의 기록(현재 결과와 별개) / 오류 {result:08X} / 최근 동작 {action} / 직접 {}회 / 프록시 {}회", word(32), word(36));
    if word(16) != 0 && word(16) == word(8) && word(0) != 0 {
        line.push_str(" / 대기 연장 적용");
    }
    if trial == "T88" {
        if word(0x34) == 1 {
            line.push_str(" / 뒤늦게 지정된 기한 확인");
        }
        if matches!(word(0x40), 11 | 12 | 34 | 35) && word(0x48) == 0 {
            line.push_str(" / 수신·상태 조회 복귀 미기록");
        }
        line.push_str(&format!(" / 만료 판정 {} / 전송 준비 {}바이트", word(0x30), word(0x4c)));
    }
    for cmd in [34, 35] {
        let off = 0x80 + cmd * 16;
        if word(off + 4) & 0xff == cmd as u32 && word(off + 8) == 0 && (100..=599).contains(&word(off + 12)) {
            line.push_str(&format!(" / HTTP({cmd}) {}", word(off + 12)));
        }
    }
    Some(line)
}

/// 진단하고 보고서를 쓴다. `head`는 화면이 아는 환경 줄이다. `server`이면 게임 서버 인증 요청을 한 번 보낸다.
/// (보고서 경로, 한 줄 읽기)
pub fn run(sd: &str, plat: &mut dyn Plat, head: &[String], stamp: &str, server: bool, report: &dyn Report) -> Res<(String, String)> {
    let one_line = |text: &str| text.replace(['\r', '\n'], " ");
    let mut out: Vec<String> = Vec::new();
    out.push("k3ee 온라인 접속 진단 (읽기만 함)".into());
    out.push(format!("때 {stamp}  도구 {}", env!("CARGO_PKG_VERSION")));
    out.push("계정 ID·메일·암호·토큰은 적지 않습니다.".into());
    out.push(String::new());
    out.push("[환경]".into());
    out.extend(head.iter().map(|line| one_line(line)));
    out.push(format!("무선 연결: {}", match plat.online() {
        Some(true) => "됨",
        Some(false) => "안 됨",
        None => "알 수 없음",
    }));

    report.step("온라인 접속 진단: 본체 설정 읽는 중");
    let state = plat.online_state();
    out.push(String::new());
    out.push("[인터넷 설정]".into());
    let proxy = proxy_line(&state);
    report.log(&proxy);
    out.push(proxy);
    if let Some(line) = badge_snapshot(sd) {
        report.log(&line);
        out.push(line);
    }
    out.push(String::new());
    out.push("[friends 모듈]".into());
    for line in friends_lines(&state.friends) {
        report.log(&line);
        out.push(line);
    }
    out.push(String::new());
    out.push("[계정 모듈]".into());
    for (n, line) in account_lines(&state.account).into_iter().enumerate() {
        if n < 2 {
            report.log(&line); // 화면에는 연결 여부와 국가·시간대만(나머지는 파일에)
        }
        out.push(line);
    }

    let mut auth = None;
    if server {
        check_cancel(report)?;
        report.step("온라인 접속 진단: 게임 서버 인증을 한 번 묻는 중");
        out.push(String::new());
        out.push("[게임 서버 인증] (고른 때만, 한 번만 묻고 다시 시도하지 않음)".into());
        out.push(format!(
            "요청: 배지 뽑기 센터(미국판) 서버 번호 {BADGE_SERVER_ID:08X}, 게임과 같은 모양(앱 SDK 버전 {BADGE_SDK_VERSION:08X}을 먼저 알림, 이름 없음, 요청의 SDK 칸 0·0). 보낸 쪽 타이틀은 이 도구다"
        ));
        let got = plat.game_auth(BADGE_SERVER_ID, BADGE_SDK_VERSION, &mut || check_cancel(report))?;
        for line in auth_lines(&got) {
            report.log(&line);
            out.push(line);
        }
        auth = Some(got);
    }

    let verdict = verdict(auth.as_ref());
    out.push(String::new());
    out.push("[읽기]".into());
    out.push(verdict.clone());
    if auth.is_some() {
        out.push("게임의 요청은 보낸 쪽 타이틀이 배지 뽑기 센터라, 서버의 답이 이 결과와 다를 수 있습니다.".into());
    }
    let path = format!("{sd}/{DIR}/netdiag-{stamp}.txt");
    let mut text = out.join("\r\n");
    text.push_str("\r\n");
    util::mkdirs_for(&path)?;
    util::write_file(&path, text.as_bytes())?;
    report.log(&verdict);
    report.log(&format!("진단 보고서: {}", path.strip_prefix(sd).unwrap_or(&path).trim_start_matches('/')));
    Ok((path, verdict))
}
