//! 닌텐도 업데이트 서버(NUS)에서 시스템 타이틀을 받아 설치용 CIA로 묶는다(소유자 결정, 2026-12-06: 배포판에 넣는다).
//!
//! 받는 것은 패치 묶음에 닌텐도 원본 해시가 있는 타이틀뿐이다(`T`·`t`·`c` 줄 — 지금 9개). 받는 바이트는 모두 그 해시와 대조하고,
//! 끝까지 맞은 것만 SD의 `k3ee/downloads/<타이틀 ID>-v<버전>.cia`로 놓는다. 그 CIA는 사용자가 SD에 넣은 CIA와 똑같이
//! 확인(｢닌텐도 원본과 같음｣)과 설치를 거친다(PC의 `k3ee/cia.py` `build_cia`와 바이트까지 같다).
//!
//! 위험을 나누는 방식:
//! - 받기 단계는 SD에만 쓴다. 본체의 타이틀·티켓은 받기가 모두 끝나고 통신을 닫은 뒤의 설치 단계(`Tool::obtain_titles`)에서만 건드린다.
//!   받다가 끊기면 쓰던 파일(`.part`)만 지우고 끝난다. 끝까지 받은 파일은 남겨 두었다가 다음에 다시 받지 않고 쓴다.
//! - 붙기 전에 막을 수 있는 실패를 먼저 본다(`preflight`): 인터넷 연결, 배터리, SD·본체 빈 공간.
//! - 응답은 200만 받는다. 서버가 알린 길이·받은 길이·해시·다 쓴 CIA의 크기가 하나라도 다르면 멈춘다.
//!   다시 시도하지 않는다(서버에 부담을 주지 않는다, AGENTS 2절): 다시 할지는 사용자가 정한다.
//! - SD에 맞는 CIA가 있으면 받지 않는다. 받은 CIA는 설치가 끝나면 지운다.
//!
//! 서버가 닫힐 때를 대비한 원본 보관(플랜 B)은 `scripts/planb_archive.py`. 보관본의 CIA를 SD의 cias 폴더에 넣으면 받지 않고 설치한다.
//! 시스템 타이틀 주소는 클라이언트 인증서 없이 받아진다. e숍 콘텐츠 주소(ccs)는 PC에서 403이라 다루지 않는다(docs/TOOL.md 7절).

use std::fs::File;
use std::io::Write;

use super::cia::{self, align64};
use super::pkg::{Media, Pins, Title};
use super::sha256::{sha256, Sha256};
use super::util;
use super::{check_cancel, Fail, Report, Res};
use crate::fail;
use crate::plat::Plat;

/// 시스템 타이틀을 받는 주소(본체가 시스템 업데이트 때 쓰는 곳)
pub const NUS: &str = "http://nus.cdn.c.shop.nintendowifi.net/ccs/download";

/// 받은 CIA를 두는 SD 폴더
pub const DOWNLOADS: &str = "k3ee/downloads";

const TICKET_SIZE: usize = 0x350;
const CERT_CA: usize = 0x400;
const CERT_SMALL: usize = 0x300;
const CIA_HEADER: u32 = 0x2020;
const TMD_CHUNKS: usize = 0xB04;

/// 받는 곳. 에뮬레이터 시험용 빌드(`K3EE_TEST_NUS`를 주고 빌드)만 이 PC의 보관본 서버(`scripts/planb_archive.py serve`)로 바꾼다.
/// `scripts/build_tool.py`는 이 변수를 주지 않는다.
pub fn base() -> &'static str {
    option_env!("K3EE_TEST_NUS").unwrap_or(NUS)
}

/// 내려받기. 본체에서는 `Plat::http_get`(소켓 위의 HTTP, `http.rs`)으로, PC 시험에서는 받아 둔 폴더로 채운다.
pub trait Fetch {
    /// `url`을 받아 조각마다 `sink`에 넘기고 받은 바이트 수를 돌려준다. `limit`보다 길면 실패한다.
    /// 기다리는 동안에는 `sink`를 빈 조각으로 불러(약 0.25초마다) 멈췄는지 확인할 수 있게 한다.
    /// 실패해도 다시 시도하지 않는다(서버에 부담을 주지 않는다, AGENTS 2절): 다시 할지는 사용자가 정한다.
    fn get(&mut self, url: &str, limit: u64, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64>;
}

/// 본체(또는 PC 시험의 FakePlat)로 받는다.
pub struct PlatFetch<'a>(pub &'a mut dyn Plat);

impl Fetch for PlatFetch<'_> {
    fn get(&mut self, url: &str, limit: u64, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64> {
        self.0.http_get(url, limit, sink)
    }
}

// ── 안내 문구(본체와 PC 시험이 같은 글을 쓴다) ──────────────────────────
pub const NO_INTERNET: &str = "인터넷에 연결돼 있지 않습니다. 무선 통신이 켜져 있는지, 본체 설정 → 인터넷 설정의 접속 테스트가 되는지 확인하십시오";
const SERVER_GONE: &str = "닌텐도 서버에서 받을 수 없게 됐다면, 같은 소프트의 CIA 파일을 SD 카드의 cias 폴더에 넣으면 받지 않고 설치합니다";

/// 연결하지 못했다(이름 풀기·접속 실패 등). `detail`은 까닭(예: ｢연결 거부, 오류 111｣).
pub fn connect_error(detail: &str) -> Fail {
    Fail::Msg(format!("닌텐도 서버에 연결하지 못했습니다({detail}). 인터넷 연결을 확인하고 다시 하십시오"))
}

/// 아무것도 오가지 않고 20초가 지났다.
pub fn timeout_error() -> Fail {
    Fail::Msg("닌텐도 서버의 응답이 끊겼습니다. 연결 상태를 확인하고 다시 하십시오(받던 파일은 남기지 않았습니다)".into())
}

/// 받는 도중 소켓이 실패했다(`error`는 소켓의 오류 번호).
#[cfg_attr(not(target_os = "horizon"), allow(dead_code))] // 본체의 소켓만 낸다
pub fn receive_error(error: i32) -> Fail {
    Fail::Msg(format!("받는 도중 연결이 끊겼습니다(오류 {error}). 연결 상태를 확인하고 다시 하십시오"))
}

/// 응답 코드가 200이 아니다(`http::parse_head`가 100~599만 넘긴다).
pub fn status_error(status: u32) -> Fail {
    Fail::Msg(match status {
        404 | 410 => format!("닌텐도 서버에 파일이 없습니다(HTTP {status}). {SERVER_GONE}"),
        401 | 403 => format!("닌텐도 서버가 받기를 거절했습니다(HTTP {status}). {SERVER_GONE}"),
        407 => format!("프록시 서버가 인증을 요구합니다(HTTP {status}). 본체 설정 → 인터넷 설정의 프록시 사용자 이름·암호를 확인하십시오"),
        500..=599 => format!("닌텐도 서버에 일시적인 문제가 있습니다(HTTP {status}). 잠시 뒤 다시 하십시오"),
        _ => format!("닌텐도 서버의 응답이 예상과 다릅니다(HTTP {status})"),
    })
}

/// 받는 파일이 패치 묶음이 아는 크기보다 크다.
pub fn too_long() -> Fail {
    Fail::Msg("받는 파일이 닌텐도 원본보다 큽니다(받기를 멈췄습니다)".into())
}

// ── 자리·크기 ───────────────────────────────────────────────────────────
/// 받은 CIA의 자리: `<SD>/k3ee/downloads/<타이틀 ID>-v<버전>.cia`
pub fn download_path(sd: &str, tid: u64, version: u16) -> String {
    format!("{}/{DOWNLOADS}/{tid:016X}-v{version}.cia", sd.trim_end_matches('/'))
}

/// 이 도구가 받아 둔 CIA인가(SD의 `k3ee/downloads` 안).
pub fn is_download(sd: &str, path: &str) -> bool {
    let prefix = format!("{}/{DOWNLOADS}/", sd.trim_end_matches('/'));
    path.len() > prefix.len() && path.is_char_boundary(prefix.len()) && path[..prefix.len()].eq_ignore_ascii_case(&prefix)
}

/// 받아 묶을 CIA의 크기(머리·인증서·티켓·TMD·콘텐츠).
pub fn cia_size(pins: &Pins) -> u64 {
    let tmd_len = u64::from(pins.tmd_size).saturating_sub((CERT_SMALL + CERT_CA) as u64);
    align64(u64::from(CIA_HEADER)) + align64((CERT_CA + 2 * CERT_SMALL) as u64) + align64(TICKET_SIZE as u64) + align64(tmd_len) + pins.contents.iter().map(|c| c.size).sum::<u64>()
}

/// 타이틀의 파일 주소. `name`은 `tmd.<버전>`, `cetk`, 콘텐츠 ID(소문자 16진 8자리).
pub fn url(tid: u64, name: &str) -> String {
    format!("{}/{tid:016X}/{name}", base())
}

// ── 받기 ────────────────────────────────────────────────────────────────
/// 받기 전에 막을 수 있는 실패를 먼저 본다: 인터넷 연결, 배터리(받은 뒤 바로 설치한다), SD(받을 CIA)·본체(설치할 타이틀)의 빈 공간.
pub fn preflight(titles: &[&Title], plat: &mut dyn Plat) -> Res<()> {
    if titles.iter().any(|t| t.pins.is_none()) {
        fail!("닌텐도 원본 해시가 없는 타이틀은 받지 않습니다");
    }
    if plat.online() == Some(false) {
        fail!("{NO_INTERNET}");
    }
    if plat.battery_low() {
        fail!("배터리가 얼마 남지 않았습니다. 충전기를 꽂은 뒤 다시 하십시오(받은 뒤 바로 설치합니다)");
    }
    let cias: u64 = titles.iter().filter_map(|t| t.pins.as_ref()).map(cia_size).sum();
    let on = |media: Media| titles.iter().filter(|t| t.media == media).map(|t| t.total).sum::<u64>();
    for (media, need) in [(Media::Sd, cias + on(Media::Sd) + (16 << 20)), (Media::Nand, on(Media::Nand) + (2 << 20))] {
        if need <= 2 << 20 {
            continue; // 이 저장소에는 설치하지 않는다
        }
        if let Some(free) = plat.free_space(media) {
            if free < need {
                fail!("{}의 빈 공간이 모자랍니다(필요 {}, 남음 {}). 받기를 시작하지 않았습니다", media.name(), util::format_size(need), util::format_size(free));
            }
        }
    }
    Ok(())
}

/// 여러 타이틀을 받는 동안 막대를 하나로 잇는다.
struct Overall<'a> {
    inner: &'a dyn Report,
    base: u64,
    total: u64,
    prefix: String,
}

impl Report for Overall<'_> {
    fn log(&self, line: &str) {
        self.inner.log(line);
    }
    fn step(&self, text: &str) {
        self.inner.step(&format!("{}{text}", self.prefix));
        self.inner.progress(self.base, self.total);
    }
    fn progress(&self, done: u64, _total: u64) {
        self.inner.progress(self.base + done, self.total);
    }
    fn cancelled(&self) -> bool {
        self.inner.cancelled()
    }
}

/// 고른 타이틀을 차례로 받아 SD에 CIA로 둔다(본체의 타이틀은 건드리지 않는다). 끝나면 실패해도 통신을 닫는다.
/// 돌려주는 값: 받은 CIA의 자리.
pub fn download(sd: &str, titles: &[&Title], plat: &mut dyn Plat, report: &dyn Report) -> Res<Vec<String>> {
    let result = preflight(titles, plat).and_then(|()| {
        let total: u64 = titles.iter().map(|t| t.total).sum();
        let (mut base, mut paths) = (0u64, Vec::new());
        for (n, title) in titles.iter().enumerate() {
            check_cancel(report)?;
            let out = download_path(sd, title.tid, title.version);
            let shown = Overall { inner: report, base, total, prefix: format!("({}/{}) ", n + 1, titles.len()) };
            fetch_cia(title, &mut PlatFetch(&mut *plat), &out, &shown).map_err(|e| match e {
                Fail::Msg(text) => Fail::Msg(format!("{} v{}: {text}", title.name, title.version)),
                other => other,
            })?;
            report.log(&format!("받음: {} v{} ({}, 닌텐도 원본과 같음)", title.name, title.version, util::format_size(title.total)));
            paths.push(out);
            base += title.total;
        }
        Ok(paths)
    });
    plat.http_close();
    if result.is_err() {
        // 앞서 다 받은 파일은 남기고(다음에 다시 받지 않는다), 빈 폴더는 치운다
        let dir = format!("{}/{DOWNLOADS}", sd.trim_end_matches('/'));
        util::prune_empty(&dir, &format!("{}/k3ee", sd.trim_end_matches('/')));
    }
    result
}

struct Record {
    id: u32,
    index: u16,
    size: u64,
}

fn get_small(fetch: &mut dyn Fetch, url: &str, size: u32, sha: &[u8; 32], what: &str, report: &dyn Report) -> Res<Vec<u8>> {
    let mut data = Vec::with_capacity(size as usize);
    fetch.get(url, u64::from(size), &mut |part| {
        check_cancel(report)?; // 기다리는 동안에도(빈 조각) B를 듣는다
        if data.len() + part.len() > size as usize {
            return Err(too_long());
        }
        data.extend_from_slice(part);
        Ok(())
    })?;
    if data.len() != size as usize || sha256(&data) != *sha {
        fail!("받은 {what}가 닌텐도 원본과 다릅니다");
    }
    Ok(data)
}

fn records(tmd: &[u8], title: &Title) -> Res<(usize, Vec<Record>)> {
    let bad = || Fail::Msg("받은 TMD의 형식이 예상과 다릅니다".into());
    if tmd.len() < TMD_CHUNKS || tmd[..4] != [0, 1, 0, 4] {
        return Err(bad());
    }
    let count = usize::from(u16::from_be_bytes([tmd[0x1DE], tmd[0x1DF]]));
    let len = TMD_CHUNKS + 0x30 * count;
    if len + CERT_SMALL + CERT_CA != tmd.len() {
        return Err(bad());
    }
    let tid = u64::from_be_bytes(tmd[0x18C..0x194].try_into().unwrap());
    let version = u16::from_be_bytes([tmd[0x1DC], tmd[0x1DD]]);
    if tid != title.tid || version != title.version {
        fail!("받은 TMD가 다른 타이틀의 것입니다({tid:016X} v{version})");
    }
    let mut out = Vec::with_capacity(count);
    for i in 0..count {
        let c = &tmd[TMD_CHUNKS + 0x30 * i..TMD_CHUNKS + 0x30 * (i + 1)];
        out.push(Record {
            id: u32::from_be_bytes(c[..4].try_into().unwrap()),
            index: u16::from_be_bytes([c[4], c[5]]),
            size: u64::from_be_bytes(c[8..16].try_into().unwrap()),
        });
    }
    Ok((len, out))
}

fn pad(file: &mut File, len: usize) -> std::io::Result<()> {
    file.write_all(&vec![0u8; (align64(len as u64) as usize) - len])
}

/// 패치 묶음에 닌텐도 원본 해시가 있는 타이틀을 받아 `out`에 CIA로 쓴다.
/// `out.part`에 쓰다가, 받은 것이 모두 해시와 맞고 크기가 맞을 때만 `out`으로 바꾼다. 실패하면 쓰던 파일을 지운다(`out`에 있던 것은 그대로).
/// 돌려주는 값: CIA의 크기.
pub fn fetch_cia(title: &Title, fetch: &mut dyn Fetch, out: &str, report: &dyn Report) -> Res<u64> {
    let Some(pins) = &title.pins else {
        fail!("{}({:016X})는 패치 묶음에 닌텐도 원본 해시가 없어 받을 수 없습니다", title.name, title.tid);
    };
    report.step(&format!("받는 중: {} v{}", title.name, title.version));
    let tmd = get_small(fetch, &url(title.tid, &format!("tmd.{}", title.version)), pins.tmd_size, &pins.tmd_sha, "TMD", report)?;
    check_cancel(report)?;
    let cetk = get_small(fetch, &url(title.tid, "cetk"), pins.cetk_size, &pins.cetk_sha, "티켓", report)?;
    let (tmd_len, chunks) = records(&tmd, title)?;
    if cetk.len() != TICKET_SIZE + CERT_SMALL + CERT_CA || chunks.len() != pins.contents.len() {
        fail!("받은 티켓·TMD의 구성이 패치 묶음과 다릅니다");
    }
    if chunks.iter().zip(&pins.contents).any(|(c, p)| c.index != p.index || c.size != p.size) {
        fail!("받은 TMD의 콘텐츠 목록이 패치 묶음과 다릅니다");
    }
    // 인증서: TMD 뒤에 CP·CA, 티켓 뒤에 XS·CA가 붙어 온다. CIA에는 CA·XS·CP 순서로 담는다(k3ee/cia.py와 같다)
    let (cp, ca) = (&tmd[tmd_len..tmd_len + CERT_SMALL], &tmd[tmd_len + CERT_SMALL..]);
    let (ticket, xs) = (&cetk[..TICKET_SIZE], &cetk[TICKET_SIZE..TICKET_SIZE + CERT_SMALL]);
    if cetk[TICKET_SIZE + CERT_SMALL..] != *ca {
        fail!("받은 TMD와 티켓의 인증서가 서로 맞지 않습니다");
    }
    let total: u64 = chunks.iter().map(|c| c.size).sum();
    let mut header = Vec::with_capacity(CIA_HEADER as usize);
    header.extend_from_slice(&CIA_HEADER.to_le_bytes());
    header.extend_from_slice(&[0u8; 4]); // 종류·판
    for len in [CERT_CA + 2 * CERT_SMALL, TICKET_SIZE, tmd_len, 0] {
        header.extend_from_slice(&(len as u32).to_le_bytes());
    }
    header.extend_from_slice(&total.to_le_bytes());
    let mut bitmap = [0u8; 0x2000];
    for c in &chunks {
        bitmap[usize::from(c.index) / 8] |= 0x80 >> (c.index % 8);
    }
    header.extend_from_slice(&bitmap);

    let part = format!("{out}.part");
    util::mkdirs_for(out)?;
    util::remove_file(&part)?;
    let written = (|| -> Res<u64> {
        let io = |e: std::io::Error| Fail::Msg(format!("SD 카드에 쓰지 못했습니다: {part} ({e})"));
        let mut file = File::create(&part).map_err(io)?;
        let chain: Vec<u8> = [ca, xs, cp].concat();
        for piece in [&header[..], &chain, ticket, &tmd[..tmd_len]] {
            file.write_all(piece).map_err(io)?;
            pad(&mut file, piece.len()).map_err(io)?;
        }
        let mut done = 0u64;
        for (c, pin) in chunks.iter().zip(&pins.contents) {
            check_cancel(report)?;
            let mut hash = Sha256::new();
            let mut got = 0u64;
            fetch.get(&url(title.tid, &format!("{:08x}", c.id)), c.size, &mut |piece| {
                check_cancel(report)?; // B로 멈추면 받던 연결을 바로 끊는다
                got += piece.len() as u64;
                if got > c.size {
                    return Err(too_long());
                }
                hash.update(piece);
                file.write_all(piece).map_err(io)?;
                done += piece.len() as u64;
                report.progress(done, total);
                Ok(())
            })?;
            if got != c.size || hash.finish() != pin.sha {
                fail!("받은 콘텐츠 {}이 닌텐도 원본과 다릅니다", c.index);
            }
        }
        file.sync_all().map_err(io)?;
        Ok(file.metadata().map(|m| m.len()).unwrap_or(0))
    })();
    let size = match written {
        Ok(size) if size == cia_size(pins) => size,
        Ok(size) => {
            let _ = util::remove_file(&part);
            fail!("SD 카드에 쓴 CIA의 크기가 예상과 다릅니다({size}바이트, 예상 {}바이트)", cia_size(pins));
        }
        Err(e) => {
            let _ = util::remove_file(&part);
            return Err(e);
        }
    };
    util::remove_file(out)?;
    std::fs::rename(&part, out).map_err(|e| Fail::Msg(format!("받은 파일을 제자리에 놓지 못했습니다: {out} ({e})")))?;
    // 설치 단계가 읽는 그대로 다시 읽어 본다
    match cia::probe(out) {
        Ok(info) if info.tid == title.tid && info.version == title.version && info.size == size => Ok(size),
        _ => {
            let _ = util::remove_file(out);
            fail!("SD 카드에 쓴 CIA를 다시 읽지 못했습니다(SD 카드 상태 확인): {out}")
        }
    }
}

/// PC 시험: `scripts/fetch_nus.py`로 받아 둔 폴더(`tmd`, `cetk`, 콘텐츠 ID 이름의 파일)를 서버 대신 쓴다.
#[cfg(not(target_os = "horizon"))]
pub struct FolderFetch {
    pub dir: String,
    pub tid: u64,
}

#[cfg(not(target_os = "horizon"))]
impl Fetch for FolderFetch {
    fn get(&mut self, url: &str, limit: u64, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64> {
        let prefix = format!("{}/{:016X}/", base(), self.tid);
        let Some(name) = url.strip_prefix(&prefix) else {
            fail!("시험 폴더에 없는 주소: {url}");
        };
        let name = if name.starts_with("tmd.") { "tmd" } else { name };
        let data = util::read_file(&util::join(&self.dir, name), limit)?;
        sink(&data)?;
        Ok(data.len() as u64)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::core::pkg::{ContentPin, Pins};
    use std::cell::Cell;
    use std::collections::HashMap;

    struct Quiet(Cell<u32>);
    impl Report for Quiet {
        fn log(&self, _: &str) {}
        fn step(&self, _: &str) {}
        fn progress(&self, _: u64, _: u64) {}
        fn cancelled(&self) -> bool {
            // 0이면 멈추지 않는다. n이면 n번째 물음부터 멈춘다
            let left = self.0.get();
            if left == 1 {
                return true;
            }
            if left > 1 {
                self.0.set(left - 1);
            }
            false
        }
    }

    fn quiet() -> Quiet {
        Quiet(Cell::new(0))
    }

    struct MapFetch(HashMap<String, Vec<u8>>, Vec<String>);
    impl Fetch for MapFetch {
        fn get(&mut self, url: &str, limit: u64, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64> {
            self.1.push(url.to_string());
            let Some(data) = self.0.get(url) else {
                return Err(status_error(404));
            };
            if data.len() as u64 > limit {
                return Err(too_long());
            }
            for part in data.chunks(1000) {
                sink(part)?;
            }
            Ok(data.len() as u64)
        }
    }

    const TID: u64 = 0x0004_0010_0002_C000;

    /// 콘텐츠 두 개(ID 9·0x1A, 번호 0·2)를 가진 CDN 파일 묶음과 그 해시.
    fn sample() -> (Title, MapFetch) {
        let contents: Vec<(u32, u16, Vec<u8>)> = vec![(9, 0, vec![0x11; 5000]), (0x1A, 2, (0..3000u32).map(|i| i as u8).collect())];
        let mut tmd = vec![0u8; TMD_CHUNKS + 0x30 * contents.len()];
        tmd[..4].copy_from_slice(&[0, 1, 0, 4]);
        tmd[0x18C..0x194].copy_from_slice(&TID.to_be_bytes());
        tmd[0x1DC..0x1DE].copy_from_slice(&3072u16.to_be_bytes());
        tmd[0x1DE..0x1E0].copy_from_slice(&(contents.len() as u16).to_be_bytes());
        for (i, (id, index, data)) in contents.iter().enumerate() {
            let at = TMD_CHUNKS + 0x30 * i;
            tmd[at..at + 4].copy_from_slice(&id.to_be_bytes());
            tmd[at + 4..at + 6].copy_from_slice(&index.to_be_bytes());
            tmd[at + 6..at + 8].copy_from_slice(&1u16.to_be_bytes()); // 암호화된 콘텐츠(NUS 원본처럼)
            tmd[at + 8..at + 16].copy_from_slice(&(data.len() as u64).to_be_bytes());
            tmd[at + 0x10..at + 0x30].copy_from_slice(&sha256(data));
        }
        let (cp, ca, xs) = (vec![0xC9; CERT_SMALL], vec![0xCA; CERT_CA], vec![0x55; CERT_SMALL]);
        tmd.extend_from_slice(&cp);
        tmd.extend_from_slice(&ca);
        let mut cetk = vec![0x7E; TICKET_SIZE];
        cetk.extend_from_slice(&xs);
        cetk.extend_from_slice(&ca);
        let pins = Pins {
            tmd_size: tmd.len() as u32,
            tmd_sha: sha256(&tmd),
            cetk_size: cetk.len() as u32,
            cetk_sha: sha256(&cetk),
            contents: contents.iter().map(|(_, index, data)| ContentPin { index: *index, size: data.len() as u64, sha: sha256(data) }).collect(),
        };
        let mut files = HashMap::new();
        files.insert(url(TID, "tmd.3072"), tmd);
        files.insert(url(TID, "cetk"), cetk);
        for (id, _, data) in &contents {
            files.insert(url(TID, &format!("{id:08x}")), data.clone());
        }
        let title = Title { tid: TID, version: 3072, media: Media::Nand, total: 8000, name: "시험".into(), pins: Some(pins) };
        (title, MapFetch(files, Vec::new()))
    }

    fn temp(name: &str) -> String {
        let dir = std::env::temp_dir().join(format!("k3ee-cdn-{}-{name}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        dir.join("out.cia").to_string_lossy().into_owned()
    }

    #[test]
    fn writes_a_cia_the_checker_reads_back() {
        let (title, mut fetch) = sample();
        let out = temp("ok");
        let size = fetch_cia(&title, &mut fetch, &out, &quiet()).unwrap();
        let info = crate::core::cia::probe(&out).unwrap();
        assert_eq!((info.tid, info.version, info.size), (TID, 3072, size));
        assert_eq!(size, cia_size(title.pins.as_ref().unwrap()));
        assert_eq!(info.chunks.iter().map(|c| (c.index, c.size)).collect::<Vec<_>>(), vec![(0, 5000), (2, 3000)]);
        assert!(fetch.1[0].ends_with("/000400100002C000/tmd.3072") && fetch.1[2].ends_with("/00000009") && fetch.1[3].ends_with("/0000001a"));
        let data = std::fs::read(&out).unwrap();
        assert_eq!(&data[info.layout.content_off as usize..][..5000], &[0x11; 5000][..]);
        assert!(!util::exists(&format!("{out}.part")));
    }

    #[test]
    fn a_changed_content_leaves_no_file_and_keeps_an_earlier_one() {
        let (title, mut fetch) = sample();
        let out = temp("bad");
        util::mkdirs_for(&out).unwrap();
        util::write_file(&out, b"earlier").unwrap();
        fetch.0.get_mut(&url(TID, "0000001a")).unwrap()[100] ^= 1;
        let err = fetch_cia(&title, &mut fetch, &out, &quiet()).unwrap_err();
        assert!(err.text().contains("콘텐츠 2"), "{}", err.text());
        assert_eq!(std::fs::read(&out).unwrap(), b"earlier");
        assert!(!util::exists(&format!("{out}.part")));
    }

    #[test]
    fn a_changed_tmd_is_refused_before_writing() {
        let (title, mut fetch) = sample();
        fetch.0.get_mut(&url(TID, "tmd.3072")).unwrap()[0x200] ^= 1;
        let out = temp("tmd");
        assert!(fetch_cia(&title, &mut fetch, &out, &quiet()).unwrap_err().text().contains("TMD"));
        assert!(!util::exists(&out) && fetch.1.len() == 1); // 콘텐츠는 받지 않았다
    }

    #[test]
    fn a_longer_answer_is_cut_off() {
        let (title, mut fetch) = sample();
        fetch.0.get_mut(&url(TID, "00000009")).unwrap().push(0);
        let out = temp("long");
        assert!(fetch_cia(&title, &mut fetch, &out, &quiet()).unwrap_err().text().contains("원본보다 큽니다"));
        assert!(!util::exists(&out) && !util::exists(&format!("{out}.part")));
    }

    #[test]
    fn a_missing_file_says_where_else_to_get_it() {
        let (title, mut fetch) = sample();
        fetch.0.remove(&url(TID, "cetk"));
        let err = fetch_cia(&title, &mut fetch, &temp("gone"), &quiet()).unwrap_err();
        assert!(err.text().contains("HTTP 404") && err.text().contains("cias 폴더"), "{}", err.text());
        assert_eq!(fetch.1.len(), 2); // 다시 묻지 않는다
    }

    #[test]
    fn cancelling_mid_content_leaves_nothing() {
        let (title, mut fetch) = sample();
        let out = temp("cancel");
        let report = Quiet(Cell::new(4));
        assert!(matches!(fetch_cia(&title, &mut fetch, &out, &report), Err(Fail::Cancelled)));
        assert!(!util::exists(&out) && !util::exists(&format!("{out}.part")));
    }

    #[test]
    fn a_title_without_pins_is_refused() {
        let (mut title, mut fetch) = sample();
        title.pins = None;
        assert!(fetch_cia(&title, &mut fetch, &temp("none"), &quiet()).is_err());
        assert!(fetch.1.is_empty());
    }

    #[test]
    fn download_paths_are_recognised() {
        let path = download_path("sdmc:", TID, 3072);
        assert_eq!(path, "sdmc:/k3ee/downloads/000400100002C000-v3072.cia");
        assert!(is_download("sdmc:", &path) && is_download("sdmc:/", "sdmc:/K3EE/Downloads/x.cia"));
        assert!(!is_download("sdmc:", "sdmc:/cias/x.cia") && !is_download("sdmc:", "sdmc:/k3ee/downloads/"));
    }
}
