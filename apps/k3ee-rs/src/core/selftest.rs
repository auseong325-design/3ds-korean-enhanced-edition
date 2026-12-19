//! 실기 점검 보고서: 에뮬레이터로는 볼 수 없는 본체의 동작을 **읽기만 해서** SD의 `k3ee/selftest-<때>.txt` 한 파일에 적는다
//! (docs/TOOL.md 7절, docs/TESTING.md T68). 소유자는 도구에서 이것을 한 번 고르고 그 파일을 PC로 옮기기만 하면 된다.
//!
//! 보는 것: 설치된 패치 대상의 코드(ExeFS `.code`, 본체 FS는 압축된 채 준다)를 순정과 견주기, 설치된 타이틀의 RomFS 열기,
//! 티켓 데이터베이스·am:net, 시드 DB, 세이브·확장 데이터 열기, SD 읽기 속도, 무선·배터리.
//! 바꾸는 것은 없다: 보고서 파일 하나만 만든다. 인터넷에는 사용자가 따로 고를 때만 붙는다(NUS에서 TMD 하나, 시드 서버에 하나.
//! 다시 시도하지 않고 받은 것은 해시만 보고 버린다. 공개 서버에 처음 붙는 일은 소유자에게 먼저 알린다, AGENTS 2절).
//! 티켓·시드·세이브의 내용은 적지 않는다: 개수·있음·맞음만 적는다.

use super::luma::{self, CodeCheck};
use super::pkg::{Media, Package};
use super::{check_cancel, util, Report, Res};
use crate::plat::{Plat, SaveKind};

/// 보고서를 두는 SD 폴더(뿌리에서)
pub const DIR: &str = "k3ee";
/// SD 읽기 속도를 잴 파일의 최대 크기
const SPEED_SAMPLE_MAX: u64 = 8 * 1024 * 1024;

/// 시스템 모듈(00040130): RomFS가 없다
fn is_sysmodule(tid: u64) -> bool {
    tid >> 32 == 0x0004_0130
}

/// 실기 FS가 RomFS를 열어 주지 않는 본체 저장 메모리의 시스템 앱·애플릿(FS D9004676, 2026-12-07 실기 보고서, docs/TESTING.md T68).
/// 같은 타이틀의 ExeFS와 SD 업데이트·추가 콘텐츠·시스템 데이터 아카이브의 RomFS는 열린다. 도구는 이 RomFS를 읽지 않는다
/// (만들어 설치의 원본은 SD 타이틀이고, 패키지 빌드가 이런 원본을 막는다: `k3ee/pack.py` `NAND_ROMFS_REFUSED`)
fn romfs_refused_on_console(tid: u64, media: Media) -> bool {
    media == Media::Nand && matches!(tid >> 32, 0x0004_0010 | 0x0004_0030)
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

fn media_name(media: Media) -> &'static str {
    if media == Media::Sd {
        "SD"
    } else {
        "NAND"
    }
}

fn check_word(check: CodeCheck) -> &'static str {
    match check {
        CodeCheck::Matches => "순정과 같음",
        CodeCheck::Differs => "순정과 다름(고친 판)",
        CodeCheck::Unreadable => "읽지 못함",
        CodeCheck::Unchecked => "순정 값 없음(견주지 않음)",
    }
}

/// 한 줄로(보고서는 줄 단위로 읽는다)
fn one_line(text: &str) -> String {
    text.replace(['\r', '\n'], " ")
}

/// 결과의 합계(화면에 보일 줄)
#[derive(Default, Debug, Clone, PartialEq, Eq)]
pub struct Summary {
    pub codes_same: usize,
    pub codes_differ: usize,
    pub codes_unreadable: usize,
    pub romfs_ok: usize,
    pub romfs_failed: usize,
    /// 실기에서 원래 열리지 않는 것(`romfs_refused_on_console`)이 그대로 안 열림. 실패로 세지 않는다
    pub romfs_refused: usize,
    pub saves_ok: usize,
    pub saves_failed: usize,
}

impl Summary {
    pub fn text(&self) -> String {
        let refused = if self.romfs_refused > 0 { format!("(시스템 앱 {}개는 원래 안 열림)", self.romfs_refused) } else { String::new() };
        format!(
            "코드 순정 {}·다름 {}·읽지 못함 {}, RomFS 열기 {}/{}{refused}, 세이브 열기 {}/{}",
            self.codes_same,
            self.codes_differ,
            self.codes_unreadable,
            self.romfs_ok,
            self.romfs_ok + self.romfs_failed,
            self.saves_ok,
            self.saves_ok + self.saves_failed
        )
    }
}

/// 받는 쪽: 받은 바이트를 모으되 `limit`을 넘기지 않는다
fn fetch(plat: &mut dyn Plat, url: &str, limit: u64, report: &dyn Report) -> (Res<Vec<u8>>, u64) {
    let started = util::clock_ms();
    let mut body = Vec::new();
    let got = plat.http_get(url, limit, &mut |piece| {
        check_cancel(report)?;
        body.extend_from_slice(piece);
        Ok(())
    });
    (got.map(|_| body), util::clock_ms().saturating_sub(started))
}

/// 서버 연결 시험(TOOL.md 7절의 받기·시드 항목): 본체 소켓으로 NUS의 평문 HTTP, ssl:C로 시드 서버.
/// Nimbus가 켜진 PNID 상태에서도 닌텐도 서버로 가는지는 받은 TMD가 닌텐도 원본 해시와 맞는지로 안다.
fn network_lines(pkg: &Package, plat: &mut dyn Plat, report: &dyn Report) -> Vec<String> {
    let mut out = Vec::new();
    // 가장 작은 TMD 하나
    let pick = pkg.titles.iter().filter(|t| t.pins.is_some()).min_by_key(|t| t.pins.as_ref().map_or(u32::MAX, |p| p.tmd_size));
    match pick {
        Some(title) => {
            let pins = title.pins.as_ref().unwrap();
            report.step("실기 점검: 닌텐도 서버(NUS)에서 TMD 하나 받는 중");
            let url = super::cdn::url(title.tid, &format!("tmd.{}", title.version));
            let (got, took) = fetch(plat, &url, u64::from(pins.tmd_size), report);
            out.push(match got {
                Ok(body) => format!(
                    "NUS {:016X} tmd.{} 받음 {}바이트 {took}ms, 닌텐도 원본 해시와 {}",
                    title.tid,
                    title.version,
                    body.len(),
                    if body.len() as u64 == u64::from(pins.tmd_size) && super::sha256::sha256(&body) == pins.tmd_sha { "같음" } else { "다름(다른 서버로 갔을 수 있음)" }
                ),
                Err(e) => format!("NUS {:016X} tmd.{} 받지 못함 {took}ms: {}", title.tid, title.version, one_line(e.text())),
            });
        }
        None => out.push("NUS: 해시가 있는 타이틀이 패키지에 없음(보지 않음)".into()),
    }
    // 시드 서버(https, ssl:C): 시드 암호화 앱 하나의 확인값만 본다. 본체에 등록하지 않는다
    match pkg.modules.iter().find_map(|m| m.seed_check.map(|check| (m.luma_tid, check))) {
        Some((tid, check)) => {
            report.step("실기 점검: 시드 서버에 하나 묻는 중");
            let (got, took) = fetch(plat, &super::seed::url(tid), 16, report);
            out.push(match got {
                Ok(body) if body.len() == 16 => {
                    let seed: [u8; 16] = body[..].try_into().unwrap();
                    format!("시드 서버 {tid:016X} 받음 {took}ms, 앱의 확인값과 {}", if super::seed::check_value(&seed, tid) == check { "맞음" } else { "다름" })
                }
                Ok(body) => format!("시드 서버 {tid:016X} 응답 {}바이트(16바이트가 아님) {took}ms", body.len()),
                Err(e) => format!("시드 서버 {tid:016X} 받지 못함 {took}ms: {}", one_line(e.text())),
            });
        }
        None => out.push("시드 서버: 시드 암호화 앱이 패키지에 없음(보지 않음)".into()),
    }
    plat.http_close();
    out
}

/// 점검하고 보고서를 쓴다. `head`는 화면이 아는 환경(기종·펌웨어·Luma 설정 등) 줄이다. `network`이면 서버 연결도 한 번씩 본다.
/// (보고서 경로, 합계)
pub fn run(sd: &str, pkg: &Package, plat: &mut dyn Plat, head: &[String], stamp: &str, network: bool, report: &dyn Report) -> Res<(String, Summary)> {
    let mut out: Vec<String> = Vec::new();
    let mut sum = Summary::default();
    out.push("k3ee 실기 점검 보고서 (읽기만 함)".into());
    out.push(format!("때 {stamp}  패치 묶음 {}  도구 {}", pkg.build, env!("CARGO_PKG_VERSION")));
    out.push(String::new());
    out.push("[환경]".into());
    out.extend(head.iter().map(|line| one_line(line)));
    out.push(format!("무선 연결: {}", match plat.online() {
        Some(true) => "됨",
        Some(false) => "안 됨",
        None => "알 수 없음",
    }));
    out.push(format!("배터리 부족: {}", if plat.battery_low() { "예" } else { "아니오" }));
    let size = |bytes: Option<u64>| bytes.map_or("?".to_string(), |b| b.to_string());
    out.push(format!("빈 공간(바이트): SD {} / NAND {}", size(plat.free_space(Media::Sd)), size(plat.free_space(Media::Nand))));

    // 본체 코드가 순정이어도 실행 시 SD에서 적용되는 조각은 다를 수 있다.
    // 다른 앱의 설정·로그(계정 정보 포함)는 열지 않고 Luma 파일만 읽는다.
    out.push(String::new());
    out.push("[HOME·배지·계정 패치] SD 파일 기준, 서버 연결 여부는 확인하지 않음".into());
    if let Some(line) = super::netdiag::badge_snapshot(sd) {
        out.push(line);
    }
    let env = super::Env::new(sd, stamp);
    for (i, m) in pkg.modules.iter().enumerate() {
        if !matches!(m.name.as_str(), "home-menu" | "badge-arcade-installed" | "act") {
            continue;
        }
        check_cancel(report)?;
        let Ok(state) = luma::scan(&env, pkg, i, false, report) else {
            out.push(format!("{} 확인 실패", m.name));
            continue;
        };
        let ips = if state.code_unreadable { "읽기 실패" } else if state.code_exists { "있음" } else { "없음" };
        let parked = if state.parked_stuck { "복귀 필요" } else if state.parked { "임시 교체 중" } else { "없음" };
        let mut line = format!("{} IPS {ips} / 원본 보관 {parked}", m.name);
        if m.bps.is_some() {
            line.push_str(if state.bps_in { " / BPS 일치" } else { " / BPS 미확인" });
        }
        for (k, frag) in m.frags.iter().enumerate() {
            let status = if state.frags_present & (1 << k) != 0 {
                "일치"
            } else if state.frags_wanted & (1 << k) != 0 {
                "기록과 다름"
            } else {
                "미확인"
            };
            line.push_str(&format!(" / {} {status}", frag.name));
        }
        out.push(line);
    }

    // 전체 타이틀 RomFS 열기와 광장 추가 콘텐츠 표본은 서로 다른 검사다.
    // 전체가 13/13이어도 빠진 게임이 있을 수 있어 완료 화면에서도 구별한다.
    let mut plaza_result = None;
    for forge in pkg.forges.iter().filter(|f| f.save.as_deref() == Some("plaza")) {
        out.push(String::new());
        out.push("[광장 후기 콘텐츠]".into());
        for item in &forge.items {
            let have = plat.title_version(item.media, item.tid);
            let version = have.map_or("미확인".to_string(), |v| format!("v{v}"));
            out.push(format!("{} {version} / 목표 v{}", item.label, item.version));
            if super::forge::is_plaza_dlc(forge, item) && have == Some(item.version) {
                let check = super::forge::plaza_check(item.tid, plat);
                let ticket = plat.title_ticket(item.tid);
                if !ticket {
                    out.push("추가 콘텐츠 티켓 없음. 설치한 본체와 SD를 확인하세요.".into());
                }
                for (name, result) in [("목록", check.list), ("인덱스 지정", check.found)] {
                    out.push(match result {
                        Some(p) => format!("AM {name}: 자료 {:04X} / 권한 {:04X}", p.files, p.rights),
                        None => format!("AM {name}: 미확인"),
                    });
                }
                out.push(check.direct.map_or_else(|| "AM 개별 권한: 미확인".into(),
                    |mask| format!("AM 개별 권한: {mask:04X}")));
                let masks = check.result();
                match masks {
                    Some(p) => out.push(format!("광장 설치 {}/13 ({:04X}) / 선택 자료 권한 {}/12 ({:04X})",
                        p.files.count_ones(), p.files, p.rights_count(), p.rights)),
                    None => out.push("광장 세부 목록 미확인(버전만 확인)".into()),
                }
                // 목록의 권한 표시는 첫 티켓만 반영한다(T112). 권한이 다 있어도 표시가 모자라면 그 표시를 보정하는 업데이트가 있어야 한다.
                let behind = masks.is_some_and(|p| p.behind());
                let old_update = forge.items.iter().filter(|i| super::forge::is_update(i))
                    .find(|i| plat.title_version(i.media, i.tid) != Some(i.version));
                if behind {
                    out.push("목록의 권한 표시가 모자람: 이 타이틀의 다른 티켓이 앞에 있음. 개별 권한은 12/12".into());
                    out.push(match old_update {
                        Some(i) => format!("{} v{} 필요: 그 전에는 광장을 열지 마세요(만들어 설치·손보기).", i.label, i.version),
                        None => "설치된 업데이트가 목록 표시를 보정함".into(),
                    });
                }
                // AM의 설치/권한 정보와 FS의 실제 자료 읽기를 분리한다. 읽기 실패로 재설치하지 않는다.
                let mut readable = 0;
                for (index, (name, path)) in super::forge::PLAZA_SAMPLES.iter().enumerate() {
                    check_cancel(report)?;
                    let bit = 1 << index;
                    let file = masks.map_or("설치 미확인", |p| if p.files & bit != 0 { "설치됨" } else { "누락" });
                    let rights = if index == 0 { "공통" } else {
                        masks.map_or("권한 미확인", |p| if p.entitled() || p.rights & bit != 0 { "권한 확인" } else { "권한 미확인" })
                    };
                    let sample = match plat.content_open(item.media, item.tid, index as u16) {
                        Ok(mut reader) => if super::cia_resource::sample_readable(&mut *reader, path) {
                            readable += 1;
                            "읽음".to_string()
                        } else { "경로 또는 읽기 미확인".to_string() },
                        Err(e) => one_line(e.text()),
                    };
                    out.push(format!("  {index:02} {name} / {file} / {rights} / 표본 {sample}"));
                }
                out.push(format!("광장 RomFS 표본 읽기 {readable}/13"));
                let details = masks.map_or_else(
                    || "자료·권한 미확인".to_string(),
                    |p| format!("자료 {}/13 · 권한 {}/12", p.files.count_ones(), p.rights_count()),
                );
                let warning = if !ticket || readable != super::forge::PLAZA_SAMPLES.len() || !masks.is_some_and(|p| p.problem().is_none())
                    || (behind && old_update.is_some()) {
                    " (점검 필요)"
                } else {
                    ""
                };
                plaza_result = Some(format!("광장{warning}  {details} · 표본 {readable}/13"));
            }
        }
    }

    // 1. 코드: 모듈마다 설치된 버전의 .code를 읽어 순정 값(`d` 줄)과 견준다. 같은 대상은 한 번만
    out.push(String::new());
    out.push("[코드 읽기] 모듈 / 대상 / 설치 버전 / 결과 / 읽은 바이트 / 압축 / 푼 크기 / SHA-256 앞 / 시간".into());
    let mut seen: Vec<(u64, u16)> = Vec::new();
    for (i, m) in pkg.modules.iter().enumerate() {
        check_cancel(report)?;
        report.step(&format!("실기 점검: 코드 {}", m.label));
        report.progress(i as u64, pkg.modules.len() as u64);
        let Some(version) = plat.title_version(m.target_media, m.target_tid) else {
            out.push(format!("{} {:016X}({}) 설치 안 됨", m.name, m.target_tid, media_name(m.target_media)));
            continue;
        };
        if seen.contains(&(m.target_tid, version)) {
            continue;
        }
        seen.push((m.target_tid, version));
        if !m.accepts(version) {
            out.push(format!("{} {:016X} v{version} 패치 대상 버전 아님(v{})", m.name, m.target_tid, m.target_version));
            continue;
        }
        if m.code_pin(version).is_none() {
            out.push(format!("{} {:016X}({}) v{version} {}", m.name, m.target_tid, media_name(m.target_media), check_word(CodeCheck::Unchecked)));
            continue;
        }
        let started = util::clock_ms();
        let reading = luma::code_reading(plat, m, version);
        let took = util::clock_ms().saturating_sub(started);
        match reading.result {
            CodeCheck::Matches => sum.codes_same += 1,
            CodeCheck::Differs => sum.codes_differ += 1,
            CodeCheck::Unreadable => sum.codes_unreadable += 1,
            CodeCheck::Unchecked => {}
        }
        let mut line = format!(
            "{} {:016X}({}) v{version} {} 읽음 {} 압축 {} 푼 크기 {} sha {} {took}ms",
            m.name,
            m.target_tid,
            media_name(m.target_media),
            check_word(reading.result),
            reading.read,
            if reading.compressed { "예" } else { "아니오" },
            reading.size,
            hex(&reading.sha_head),
        );
        if let Some(error) = &reading.error {
            line.push_str(&format!(" 오류: {}", one_line(error)));
        }
        out.push(line);
    }

    // 2. RomFS: 설치된 패치 대상·설치 타이틀의 콘텐츠 0을 열어 레벨 3 머리(머리 길이 0x28)를 읽는다(만들어 설치의 원본 읽기와 같은 길)
    out.push(String::new());
    out.push("[RomFS 열기] 타이틀 / 결과 / 시간".into());
    let mut targets: Vec<(u64, Media)> = Vec::new();
    for m in &pkg.modules {
        if !targets.contains(&(m.target_tid, m.target_media)) {
            targets.push((m.target_tid, m.target_media));
        }
    }
    for title in &pkg.titles {
        if !targets.contains(&(title.tid, title.media)) {
            targets.push((title.tid, title.media));
        }
    }
    for (k, &(tid, media)) in targets.iter().enumerate() {
        check_cancel(report)?;
        report.step(&format!("실기 점검: RomFS {tid:016X}"));
        report.progress(k as u64, targets.len() as u64);
        if plat.title_version(media, tid).is_none() {
            continue;
        }
        if is_sysmodule(tid) {
            out.push(format!("{tid:016X}({}) 시스템 모듈(RomFS 없음, 보지 않음)", media_name(media)));
            continue;
        }
        let started = util::clock_ms();
        let result = (|| -> Res<u32> {
            let mut content = plat.content_open(media, tid, 0)?;
            let mut head = [0u8; 0x28];
            let got = content.read_at(0, &mut head)?;
            if got < 4 {
                crate::fail!("머리를 {got}바이트밖에 읽지 못했습니다");
            }
            Ok(u32::from_le_bytes(head[..4].try_into().unwrap()))
        })();
        let took = util::clock_ms().saturating_sub(started);
        match result {
            Ok(0x28) => {
                sum.romfs_ok += 1;
                out.push(format!("{tid:016X}({}) 열림(레벨 3 머리 맞음) {took}ms", media_name(media)));
            }
            Ok(other) => {
                sum.romfs_failed += 1;
                out.push(format!("{tid:016X}({}) 열렸으나 머리가 다름(0x{other:X}) {took}ms", media_name(media)));
            }
            Err(e) if romfs_refused_on_console(tid, media) => {
                sum.romfs_refused += 1;
                out.push(format!(
                    "{tid:016X}({}) 열지 못함(실기에서 예상됨: 본체 저장 메모리의 시스템 앱, 도구는 쓰지 않음) {took}ms 오류: {}",
                    media_name(media),
                    one_line(e.text())
                ));
            }
            Err(e) => {
                sum.romfs_failed += 1;
                out.push(format!("{tid:016X}({}) 열지 못함 {took}ms 오류: {}", media_name(media), one_line(e.text())));
            }
        }
    }

    // 3. 티켓: 데이터베이스를 읽기 전용으로 열어 서명 확인(환경 정보와 같은 것), am:net의 타이틀별 목록(장수만)
    check_cancel(report)?;
    report.step("실기 점검: 티켓");
    out.push(String::new());
    out.push("[티켓] (내용은 적지 않음)".into());
    let started = util::clock_ms();
    let (ok, line, detail) = super::tickets::selfcheck(plat);
    out.push(format!("{line} {}ms{}", util::clock_ms().saturating_sub(started), if ok { String::new() } else { format!(" 까닭: {}", one_line(&detail)) }));
    out.push(format!("본체 귀속 티켓 목록(am:net): {}", plat.personal_tickets().map_or("읽지 못함".to_string(), |list| format!("{}장", list.len()))));
    for &(tid, media) in &targets {
        if media != Media::Sd || plat.title_version(media, tid).is_none() {
            continue;
        }
        let count = plat.ticket_ids(tid).map_or("목록 없음(am:net 못 씀)".to_string(), |ids| format!("{}장", ids.len()));
        out.push(format!("{tid:016X} 티켓 {count} / 지금 NAND에 있음: {}", if plat.title_ticket(tid) { "예" } else { "아니오" }));
    }

    // 4. 시드: 시드 암호화 앱마다 본체 시드 DB에 맞는 시드가 있는가(받지 않는다)
    let seeded: Vec<_> = pkg.modules.iter().filter_map(|m| m.seed_check.map(|check| (m, check))).collect();
    if !seeded.is_empty() {
        check_cancel(report)?;
        report.step("실기 점검: 시드");
        out.push(String::new());
        out.push("[시드] (시드 값은 적지 않음)".into());
        let mut done: Vec<u64> = Vec::new();
        for (m, check) in seeded {
            let tid = m.luma_tid;
            if done.contains(&tid) {
                continue;
            }
            done.push(tid);
            let state = match plat.seed_get(tid) {
                Some(seed) if super::seed::check_value(&seed, tid) == check => "본체에 있음(확인값 맞음)",
                Some(_) => "본체에 있으나 확인값이 다름",
                None => "본체에 없음",
            };
            out.push(format!("{tid:016X} {} {state}", m.label));
        }
    }

    // 5. 세이브·확장 데이터: 열고 뿌리 목록의 항목 수만 본다(읽기만)
    if !pkg.saves.is_empty() {
        out.push(String::new());
        out.push("[세이브 열기] 묶음 / 종류 / 결과".into());
    }
    for set in &pkg.saves {
        for (kind, id) in [(SaveKind::System, set.system_save), (SaveKind::Extdata, set.extdata)] {
            if id == 0 {
                continue;
            }
            check_cancel(report)?;
            report.step(&format!("실기 점검: 세이브 {}", set.label));
            let what = if kind == SaveKind::System { "시스템 세이브" } else { "확장 데이터" };
            let line = match plat.save_open(kind, id) {
                Ok(None) => "본체에 없음".to_string(),
                Ok(Some(mut archive)) => match archive.list("/") {
                    Ok(entries) => {
                        sum.saves_ok += 1;
                        format!("열림, 뿌리 항목 {}개", entries.len())
                    }
                    Err(e) => {
                        sum.saves_failed += 1;
                        format!("열렸으나 목록을 읽지 못함: {}", one_line(e.text()))
                    }
                },
                Err(e) => {
                    sum.saves_failed += 1;
                    format!("열지 못함: {}", one_line(e.text()))
                }
            };
            out.push(format!("{} {what} {id:08X} {line}", set.id));
        }
    }

    // 6. SD 읽기 속도: 패치 묶음에서 8 MiB 이하인 가장 큰 파일 하나를 덩어리로 읽으며 해시해 묶음의 값과 견준다
    // (통째로 메모리에 올리지 않는다: 묶음에는 수십 MB 파일도 있어 구형 3DS에서 메모리가 모자랄 수 있다)
    check_cancel(report)?;
    report.step("실기 점검: SD 읽기 속도");
    out.push(String::new());
    out.push("[SD 읽기]".into());
    let files = || pkg.modules.iter().flat_map(|m| m.files.iter().map(move |f| (m, f)));
    let sample = files().filter(|(_, f)| f.size <= SPEED_SAMPLE_MAX).max_by_key(|(_, f)| f.size).or_else(|| files().min_by_key(|(_, f)| f.size));
    match sample {
        Some((m, file)) => {
            let path = pkg.file_path(m, file);
            let started = util::clock_ms();
            let read = util::sha_file(&path);
            let took = util::clock_ms().saturating_sub(started).max(1);
            match read {
                Ok((sha, size)) => {
                    let same = size == file.size && sha == file.sha;
                    let speed = size * 1000 / took / 1024;
                    out.push(format!("{} {size}바이트 {took}ms(해시 포함) 약 {speed} KB/s, 묶음과 {}", file.path, if same { "같음" } else { "다름" }));
                }
                Err(e) => out.push(format!("{} 읽지 못함: {}", file.path, one_line(e.text()))),
            }
        }
        None => out.push("패치 묶음에 파일이 없음".into()),
    }

    // 7. (고른 때만) 닌텐도 서버: NUS에서 TMD 하나, 시드 서버에서 시드 확인 하나. 받은 것은 해시·확인값만 보고 버린다
    if network {
        check_cancel(report)?;
        out.push(String::new());
        out.push("[서버 연결] (고른 때만, 한 번씩만 묻고 다시 시도하지 않음. 받은 것은 쓰지 않음)".into());
        out.extend(network_lines(pkg, plat, report));
    }

    out.push(String::new());
    out.push(format!("합계: {}", sum.text()));
    let path = format!("{sd}/{DIR}/selftest-{stamp}.txt");
    let mut text = out.join("\r\n");
    text.push_str("\r\n");
    util::mkdirs_for(&path)?;
    util::write_file(&path, text.as_bytes())?;
    report.log(&format!("실기 점검 보고서: {}", path.strip_prefix(sd).unwrap_or(&path).trim_start_matches('/')));
    report.log(&summary_line(&sum));
    if let Some(line) = plaza_result {
        report.log(&line);
    }
    Ok((path, sum))
}

fn summary_line(sum: &Summary) -> String {
    format!("결과: {}", sum.text())
}
