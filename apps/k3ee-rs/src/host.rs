//! PC에서 코어를 돌리는 명령줄과, 본체(AM·FS)를 폴더로 흉내 내는 `FakePlat`.
//! 시험(cargo test, tests/test_tool_rs.py)과 C 관리 앱·PC 도구와의 바이트 대조에 쓴다. 본체용 빌드에는 들어가지 않는다.
//!
//! 흉내 내는 본체의 폴더:
//!   titles/<N|S>/<TID>/version          설치된 버전(십진수)
//!   titles/<N|S>/<TID>/romfs/<번호>.bin  콘텐츠의 RomFS(레벨 3)
//!   no-ticket/<TID>                     티켓이 없는 SD 타이틀
//!   tickets/<TID>/<티켓 ID>.tik          본체에 든 티켓(바이트 그대로). 티켓 데이터베이스는 이것으로 그때그때 만든다
//!   no-am-net                           티켓을 한 장씩 다루는 명령이 없는 본체
//!   no-ticket-db                        티켓 데이터베이스를 열 수 없는 본체
//!   am-rejects-other-tickets            다른 티켓이 남아 있으면 CIA 설치를 받지 않는 본체
//!   saves/<system|extdata>/<ID 8자리>/… 세이브 아카이브의 파일
//!   free                                SD 빈 공간(바이트, 없으면 넉넉함)
//!   http/<호스트>/<경로>                 HTTP로 받는 파일(주소 그대로). 없으면 404. 시험은 닌텐도 서버에 붙지 않는다
//!   http-status                         모든 요청에 이 응답 코드(예: 503)
//!   http-raw                            모든 요청에 이 바이트를 응답으로(형식이 틀린 응답 시험)
//!   http-stall                          서버가 아무것도 보내지 않는다(시간 초과 시험)
//!   no-route                            무선은 붙어 있는데 서버에 닿지 않는다(이름을 찾지 못함)
//!   offline                             인터넷에 붙어 있지 않은 본체
//!   http-log.txt                        이 파일이 있으면 받기(GET 주소)·통신 닫기(CLOSE)·설치 시작(INSTALL 타이틀 ID)을 차례로 적는다
//!                                       게임 서버 인증 요청(GAMEAUTH 서버 번호)도 여기에 적는다
//!   netdiag.txt                         온라인 접속 진단이 읽을 값(`이름=값` 줄: proxy.host·frd.account·act.country·auth.request 등, `impl Plat` 참고)

use std::cell::RefCell;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom, Write};

use crate::core::backups;
use crate::core::cdn;
use crate::core::http;
use crate::core::cia;
use crate::core::feature::{Shown, Status, Tool};
use crate::core::forge::{self, ForgeStatus};
use crate::core::home;
use crate::core::pkg::{Media, Package};
use crate::core::savebak;
use crate::core::ticket;
use crate::core::tickets;
use crate::core::util::{self, join, Entry};
use crate::core::{Env, Fail, Report, Res};
use crate::fail;
use crate::plat::{ContentReader, Plat, SaveArchive, SaveKind};

pub struct FakePlat {
    pub root: String,
    incoming: Option<(Media, u64, File)>,
}

fn media_dir(media: Media) -> &'static str {
    match media {
        Media::Nand => "N",
        Media::Sd => "S",
    }
}

impl FakePlat {
    pub fn new(root: &str) -> FakePlat {
        FakePlat { root: root.to_string(), incoming: None }
    }

    fn title_dir(&self, media: Media, tid: u64) -> String {
        format!("{}/titles/{}/{tid:016X}", self.root, media_dir(media))
    }

    /// 받은 CIA를 "설치"한다: 버전과 콘텐츠별 RomFS를 폴더에 적는다.
    fn settle(&mut self, media: Media, tid: u64, path: &str) -> Res<()> {
        let info = cia::probe(path)?;
        if info.tid != tid {
            fail!("AM: CIA의 타이틀이 설치 창구와 다릅니다");
        }
        let dir = self.title_dir(media, tid);
        util::remove_tree(&dir)?;
        let mut file = File::open(path).map_err(|e| Fail::Msg(e.to_string()))?;
        // CIA의 티켓: 같은 번호가 이미 있으면 받지 않는다(실기의 동작을 모르므로 엄한 쪽으로 흉내 낸다)
        let mut tik = vec![0u8; info.layout.tik_len as usize];
        file.seek(SeekFrom::Start(info.layout.tik_off)).map_err(|e| Fail::Msg(e.to_string()))?;
        file.read_exact(&mut tik).map_err(|e| Fail::Msg(e.to_string()))?;
        let incoming = ticket::parse(&tik).map(|head| (head, tik));
        if let Some((head, _)) = &incoming {
            if util::exists(&self.ticket_file(tid, head.id)) {
                fail!("AM: 같은 번호의 티켓이 이미 있습니다(C8E083FC)");
            }
            if self.flag("am-rejects-other-tickets") && util::dir_has_entries(&self.ticket_dir(tid)) {
                fail!("AM: 이 타이틀의 다른 티켓이 남아 있습니다(C8E083FC)");
            }
        }
        let mut offset = info.layout.content_off;
        for chunk in &info.chunks {
            // 평문 콘텐츠는 해시가 TMD와 같아야 설치된다(AM도 설치를 끝낼 때 확인한다)
            let (start, length) = match cia::ncch_level3(&mut file, offset, chunk.size) {
                Some(found) if chunk.kind & 1 == 0 => found,
                _ => (offset, chunk.size), // 시험용 콘텐츠·암호화된 콘텐츠: 통째로 RomFS로 친다
            };
            let mut data = vec![0u8; length as usize];
            file.seek(SeekFrom::Start(start)).map_err(|e| Fail::Msg(e.to_string()))?;
            file.read_exact(&mut data).map_err(|e| Fail::Msg(e.to_string()))?;
            if chunk.kind & 1 == 0 {
                let mut whole = vec![0u8; chunk.size as usize];
                file.seek(SeekFrom::Start(offset)).map_err(|e| Fail::Msg(e.to_string()))?;
                file.read_exact(&mut whole).map_err(|e| Fail::Msg(e.to_string()))?;
                if crate::core::sha256::sha256(&whole) != chunk.sha {
                    fail!("AM: 콘텐츠 {}의 해시가 TMD와 다릅니다", chunk.index);
                }
            }
            util::write_file(&format!("{dir}/romfs/{}.bin", chunk.index), &data)?;
            offset += chunk.size;
        }
        util::write_file(&join(&dir, "version"), info.version.to_string().as_bytes())?;
        let _ = std::fs::remove_file(format!("{}/no-ticket/{tid:016X}", self.root));
        if let Some((head, data)) = incoming {
            util::write_file(&self.ticket_file(tid, head.id), &data)?;
        }
        Ok(())
    }

    fn ticket_dir(&self, tid: u64) -> String {
        format!("{}/tickets/{tid:016X}", self.root)
    }

    fn ticket_file(&self, tid: u64, id: u64) -> String {
        format!("{}/{id:016X}.tik", self.ticket_dir(tid))
    }

    fn flag(&self, name: &str) -> bool {
        util::exists(&join(&self.root, name))
    }

    /// 본체에 든 티켓 전부: (타이틀 ID, 티켓들)
    fn all_tickets(&self) -> Vec<(u64, Vec<Vec<u8>>)> {
        let mut out = Vec::new();
        for entry in util::list_dir(&join(&self.root, "tickets")).unwrap_or_default() {
            let Ok(tid) = u64::from_str_radix(&entry.name, 16) else { continue };
            let mut files = util::list_dir(&self.ticket_dir(tid)).unwrap_or_default();
            files.sort();
            let tickets: Vec<Vec<u8>> = files.iter().filter_map(|f| util::read_file(&join(&self.ticket_dir(tid), &f.name), 1 << 20).ok()).collect();
            if !tickets.is_empty() {
                out.push((tid, tickets));
            }
        }
        out
    }
}

struct FakeContent(File);

impl ContentReader for FakeContent {
    fn read_at(&mut self, offset: u64, buffer: &mut [u8]) -> Res<usize> {
        self.0.seek(SeekFrom::Start(offset)).map_err(|e| Fail::Msg(e.to_string()))?;
        util::read_full(&mut self.0, buffer).map_err(|e| Fail::Msg(e.to_string()))
    }
}

/// PC의 파일을 본체의 읽기 창구처럼 연다(시험·대조용).
pub fn open_reader(path: &str) -> Res<Box<dyn ContentReader>> {
    Ok(Box::new(FakeContent(File::open(path).map_err(|e| Fail::Msg(format!("{path}: {e}")))?)))
}

struct FakeSave {
    dir: String,
    fixed: bool, // 확장 데이터: 파일 크기가 정해져 있다
    fail_write: String,
}

impl SaveArchive for FakeSave {
    fn list(&mut self, dir: &str) -> Res<Vec<Entry>> {
        util::list_dir(&join(&self.dir, dir))
    }

    fn read(&mut self, path: &str, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64> {
        let full = join(&self.dir, path);
        let mut file = File::open(&full).map_err(|e| Fail::Msg(format!("세이브 파일을 열 수 없습니다: {path} ({e})")))?;
        let mut buffer = vec![0u8; 4096];
        let mut total = 0;
        loop {
            let got = util::read_full(&mut file, &mut buffer).map_err(|e| Fail::Msg(e.to_string()))?;
            if got == 0 {
                return Ok(total);
            }
            sink(&buffer[..got])?;
            total += got as u64;
        }
    }

    fn write(&mut self, path: &str, size: u64, source: &mut dyn FnMut(&mut [u8]) -> Res<usize>) -> Res<()> {
        let full = join(&self.dir, path);
        let _ = self.fixed;
        util::cut_point();
        if util::fault_once() {
            fail!("시험: 세이브 파일을 열지 못했습니다: {path}");
        }
        let mut file = File::create(&full).map_err(|e| Fail::Msg(format!("세이브 파일을 만들 수 없습니다: {path} ({e})")))?;
        util::cut_point(); // 비운 뒤 채우기 전(확장 데이터는 쓰는 대로 반영된다)
        if util::fault_once() {
            fail!("시험: 세이브를 열고 나서 쓰기에 실패했습니다: {path}");
        }
        let _whole = util::cut_pause();
        if std::fs::read_to_string(&self.fail_write).is_ok_and(|name| name.trim() == path) {
            util::remove_file(&self.fail_write)?;
            fail!("시험: 세이브를 열고 나서 쓰기에 실패했습니다: {path}");
        }
        let mut buffer = vec![0u8; 4096];
        let mut left = size;
        while left > 0 {
            let want = left.min(buffer.len() as u64) as usize;
            let got = source(&mut buffer[..want])?;
            if got != want {
                fail!("세이브 파일을 쓰다가 백업 사본이 모자랐습니다: {path}");
            }
            file.write_all(&buffer[..got]).map_err(|e| Fail::Msg(e.to_string()))?;
            left -= got as u64;
        }
        Ok(())
    }

    fn delete(&mut self, path: &str) -> Res<()> {
        util::cut_point();
        if util::fault_once() {
            fail!("시험: 세이브 파일을 지우지 못했습니다");
        }
        let _whole = util::cut_pause();
        util::remove_file(&join(&self.dir, path))
    }

    fn mkdir(&mut self, path: &str) -> Res<()> {
        let _whole = util::cut_pause();
        util::mkdirs(&join(&self.dir, path))
    }

    fn commit(&mut self) -> Res<()> {
        util::cut_point();
        if util::fault_once() {
            fail!("시험: 세이브를 확정하지 못했습니다");
        }
        let _whole = util::cut_pause();
        util::write_file(&format!("{}.committed", self.dir), b"1")
    }
}

impl FakePlat {
    /// `<본체>/netdiag.txt`의 `이름=값` 줄(없으면 빈 표)
    fn netdiag(&self) -> Vec<(String, String)> {
        let text = std::fs::read_to_string(join(&self.root, "netdiag.txt")).unwrap_or_default();
        text.lines().filter_map(|line| line.trim().split_once('=')).map(|(k, v)| (k.trim().to_string(), v.trim().to_string())).collect()
    }
}

fn pick<'a>(table: &'a [(String, String)], key: &str) -> Option<&'a str> {
    table.iter().find(|(k, _)| k == key).map(|(_, v)| v.as_str())
}

fn pick_hex(table: &[(String, String)], key: &str) -> Option<u32> {
    u32::from_str_radix(pick(table, key)?, 16).ok()
}

fn pick_trio(table: &[(String, String)], key: &str) -> Option<(u8, u8, u8)> {
    let mut parts = pick(table, key)?.split(',').map(|p| p.trim().parse::<u8>().ok());
    Some((parts.next()??, parts.next()??, parts.next()??))
}

impl Plat for FakePlat {
    fn online_state(&mut self) -> crate::plat::OnlineState {
        use crate::plat::{AccountState, FriendsState, OnlineState, ProxyUse};
        let t = self.netdiag();
        let flag = |key: &str| pick(&t, key).map(|v| v == "1");
        let byte = |key: &str| pick(&t, key).and_then(|v| v.parse::<u8>().ok());
        let proxy = match (pick_hex(&t, "proxy.error"), pick(&t, "proxy.host")) {
            (Some(code), _) => Err(code),
            (None, Some(host)) => Ok(Some(ProxyUse {
                host: host.to_string(),
                port: pick(&t, "proxy.port").and_then(|v| v.parse().ok()).unwrap_or(0),
                auth: flag("proxy.auth") == Some(true),
            })),
            (None, None) => Ok(None),
        };
        OnlineState {
            proxy,
            friends: FriendsState {
                error: pick_hex(&t, "frd.error"),
                online: flag("frd.online"),
                account: byte("frd.account"),
                server: pick_trio(&t, "frd.server"),
            },
            account: AccountState {
                error: pick_hex(&t, "act.error"),
                count: byte("act.count"),
                slot: byte("act.slot"),
                linked: flag("act.linked"),
                country: pick(&t, "act.country").map(str::to_string),
                timezone: pick(&t, "act.timezone").map(str::to_string),
                server: pick_trio(&t, "act.server"),
                friends_account: byte("act.friends_account"),
                committed: flag("act.committed"),
                last_auth: pick_hex(&t, "act.last_auth"),
            },
        }
    }

    /// 흉내 friends 모듈: `netdiag.txt`의 `auth.*` 줄대로 답한다. 줄이 없으면 요청을 받지 않는다(friends 데몬이 멈춘 본체의 값).
    fn game_auth(&mut self, server_id: u32, sdk_version: u32, tick: &mut dyn FnMut() -> Res<()>) -> Res<crate::plat::GameAuth> {
        use crate::plat::{AuthData, GameAuth};
        self.net_log(&format!("GAMEAUTH {server_id:08X} sdk {sdk_version:08X}"));
        tick()?;
        let t = self.netdiag();
        let request = pick_hex(&t, "auth.request").unwrap_or(0xC8A0_C7EA);
        let mut out = GameAuth { request, error_code: pick(&t, "auth.error_code").and_then(|v| v.parse().ok()).unwrap_or(0), ..GameAuth::default() };
        if request & 0x8000_0000 != 0 {
            return Ok(out);
        }
        out.waited_ms = 1;
        if pick(&t, "auth.timeout") == Some("1") {
            out.timed_out = true;
            return Ok(out);
        }
        out.data = Some(match pick_hex(&t, "auth.data_error") {
            Some(code) => Err(code),
            None => Ok(AuthData {
                nasc_result: pick(&t, "auth.nasc").and_then(|v| v.parse().ok()).unwrap_or(0),
                http_status: pick(&t, "auth.http").and_then(|v| v.parse().ok()).unwrap_or(0),
                address: pick(&t, "auth.address").unwrap_or("").to_string(),
                port: pick(&t, "auth.port").and_then(|v| v.parse().ok()).unwrap_or(0),
                token_len: pick(&t, "auth.token_len").and_then(|v| v.parse().ok()).unwrap_or(0),
            }),
        });
        Ok(out)
    }

    fn resource_open(&mut self, tid: u64, path: &str) -> Res<Box<dyn ContentReader>> {
        open_reader(&join(&self.title_dir(Media::Sd, tid), &format!("files/{path}")))
    }

    fn title_version(&mut self, media: Media, tid: u64) -> Option<u16> {
        let data = util::read_file(&join(&self.title_dir(media, tid), "version"), 16).ok()?;
        String::from_utf8(data).ok()?.trim().parse().ok()
    }

    fn checked_title_version(&mut self, media: Media, tid: u64) -> Res<Option<u16>> {
        if self.flag("title-query-fails") {
            fail!("AM: 타이틀 목록을 읽을 수 없습니다({tid:016X})");
        }
        let have = self.title_version(media, tid);
        if have.is_none() && util::exists(&self.title_dir(media, tid)) {
            fail!("AM: 설치된 타이틀의 버전을 읽을 수 없습니다({tid:016X})");
        }
        Ok(have)
    }

    fn title_ticket(&mut self, tid: u64) -> bool {
        !util::exists(&format!("{}/no-ticket/{tid:016X}", self.root))
    }

    fn plaza_contents(&mut self, tid: u64) -> Option<(u16, u16)> {
        if self.flag("plaza-query-fails") { return None; }
        let dir = self.title_dir(Media::Sd, tid);
        let path = format!("{dir}/plaza-masks");
        // 흉내 본체에서 따로 지정하지 않은 경우에도 실제로 설치한 13개를 센다.
        // 권한은 별도 모의 값이다. 실기 권한 판정에는 이 구현을 쓰지 않는다.
        if !util::exists(&path) {
            let mut files = 0;
            for index in 0..13 {
                if util::file_size(&format!("{dir}/romfs/{index}.bin")).is_some_and(|size| size > 0) {
                    files |= 1 << index;
                }
            }
            return Some((files, 0x1fff));
        }
        let [a, b, c, d]: [u8; 4] = util::read_file(&path, 4).ok()?.try_into().ok()?;
        Some((u16::from_le_bytes([a, b]), u16::from_le_bytes([c, d])))
    }

    fn plaza_find(&mut self, tid: u64) -> Option<(u16, u16)> {
        let path = format!("{}/plaza-find", self.title_dir(Media::Sd, tid));
        let [a, b, c, d]: [u8; 4] = util::read_file(&path, 4).ok()?.try_into().ok()?;
        Some((u16::from_le_bytes([a, b]), u16::from_le_bytes([c, d])))
    }

    fn plaza_rights(&mut self, tid: u64) -> Option<u16> {
        if !self.title_ticket(tid) { return None; }
        let path = format!("{}/plaza-rights", self.title_dir(Media::Sd, tid));
        Some(u16::from_le_bytes(util::read_file(&path, 2).ok()?.try_into().ok()?))
    }

    fn title_running(&mut self, tid: u64) -> bool {
        util::exists(&format!("{}/running/{tid:016X}", self.root))
    }

    fn free_space(&mut self, _media: Media) -> Option<u64> {
        let data = util::read_file(&join(&self.root, "free"), 32).ok()?;
        String::from_utf8(data).ok()?.trim().parse().ok()
    }

    fn battery_low(&mut self) -> bool {
        util::exists(&join(&self.root, "battery-low"))
    }

    fn delete_title(&mut self, media: Media, tid: u64, expected: u16) -> Res<()> {
        util::cut_point();
        if util::fault_once() {
            fail!("시험: AM: 타이틀을 지우지 못했습니다");
        }
        let _whole = util::cut_pause();
        if media != Media::Sd || self.checked_title_version(media, tid)? != Some(expected) {
            fail!("AM: 삭제할 타이틀의 상태가 맞지 않습니다({tid:016X})");
        }
        util::remove_tree(&self.title_dir(media, tid))
    }

    fn install_begin(&mut self, media: Media, tid: u64, expected: Option<u16>) -> Res<()> {
        util::cut_point();
        // 본체의 접착 코드는 있던 타이틀을 지운 뒤 설치 창구를 연다: 지우기 전에도, 지운 뒤에도 실패할 수 있다
        let (refused, failed_after_delete) = (util::fault_once(), util::fault_once());
        if refused {
            fail!("시험: AM: 설치를 시작하지 못했습니다");
        }
        let _whole = util::cut_pause();
        (cia::InstallTarget { media, previous: expected }).check(self, tid)?;
        if let Some(version) = expected {
            self.delete_title(media, tid, version)?;
        }
        if failed_after_delete {
            fail!("시험: AM: 있던 타이틀을 지운 뒤 설치 창구를 열지 못했습니다");
        }
        self.net_log(&format!("INSTALL {tid:016X}"));
        let path = join(&self.root, "incoming.cia");
        util::mkdirs_for(&path)?;
        let file = File::create(&path).map_err(|e| Fail::Msg(e.to_string()))?;
        self.incoming = Some((media, tid, file));
        Ok(())
    }

    fn install_write(&mut self, data: &[u8]) -> Res<()> {
        util::cut_point();
        if util::fault_once() {
            fail!("시험: AM: 설치 창구에 쓰지 못했습니다");
        }
        let _whole = util::cut_pause();
        let Some((_, _, file)) = self.incoming.as_mut() else {
            fail!("AM: 설치 창구가 열려 있지 않습니다");
        };
        file.write_all(data).map_err(|e| Fail::Msg(e.to_string()))
    }

    fn install_finish(&mut self) -> Res<()> {
        util::cut_point();
        if util::fault_once() {
            fail!("시험: AM: 설치를 확정하지 못했습니다");
        }
        let _whole = util::cut_pause();
        let Some((media, tid, file)) = self.incoming.take() else {
            fail!("AM: 설치 창구가 열려 있지 않습니다");
        };
        drop(file);
        let path = join(&self.root, "incoming.cia");
        let result = self.settle(media, tid, &path);
        let _ = std::fs::remove_file(&path);
        result
    }

    fn install_cancel(&mut self) {
        let _whole = util::cut_pause();
        self.incoming = None;
        let _ = std::fs::remove_file(join(&self.root, "incoming.cia"));
    }

    fn ticket_ids(&mut self, tid: u64) -> Option<Vec<u64>> {
        if self.flag("no-am-net") {
            return None;
        }
        let files = util::list_dir(&self.ticket_dir(tid)).unwrap_or_default();
        Some(files.iter().filter_map(|f| u64::from_str_radix(f.name.trim_end_matches(".tik"), 16).ok()).collect())
    }

    fn personal_tickets(&mut self) -> Option<Vec<(u64, u64)>> {
        let mut out = Vec::new();
        for (tid, tickets) in self.all_tickets() {
            for head in tickets.iter().filter_map(|data| ticket::parse(data)).filter(|head| head.console != 0) {
                out.push((tid, head.id));
            }
        }
        Some(out)
    }

    fn ticket_delete(&mut self, tid: u64, id: u64) -> Res<()> {
        util::cut_point();
        if util::fault_once() {
            fail!("시험: AM: 티켓을 지우지 못했습니다");
        }
        let _whole = util::cut_pause();
        let path = self.ticket_file(tid, id);
        if self.flag("no-am-net") || self.flag("ticket-delete-fails") || !util::exists(&path) {
            fail!("AM: 그 티켓을 지울 수 없습니다({tid:016X} / {id:016X})");
        }
        util::remove_file(&path)
    }

    fn ticket_delete_all(&mut self, tid: u64) -> Res<()> {
        util::cut_point();
        if util::fault_once() {
            fail!("시험: AM: 티켓을 지우지 못했습니다");
        }
        let _whole = util::cut_pause();
        util::remove_tree(&self.ticket_dir(tid))
    }

    fn ticket_install(&mut self, data: &[u8]) -> Res<()> {
        util::cut_point();
        if util::fault_once() {
            fail!("시험: AM: 티켓을 받지 않았습니다");
        }
        let _whole = util::cut_pause();
        let Some(head) = ticket::parse(data).filter(|_| !self.flag("no-am-net")) else {
            fail!("AM: 티켓을 받지 않았습니다");
        };
        let path = self.ticket_file(head.tid, head.id);
        if util::exists(&path) {
            fail!("AM: 같은 번호의 티켓이 이미 있습니다(C8E083FC)");
        }
        if self.flag("am-rejects-other-tickets") && util::dir_has_entries(&self.ticket_dir(head.tid)) {
            fail!("AM: 이 타이틀의 다른 티켓이 남아 있습니다(C8E083FC)");
        }
        util::write_file(&path, data)
    }

    fn nand_open(&mut self, path: &str) -> Res<Box<dyn ContentReader>> {
        let _whole = util::cut_pause();
        if path != ticket::DB_PATH || self.flag("no-ticket-db") {
            fail!("NAND의 {path}을(를) 열 수 없습니다");
        }
        // 지금 든 티켓으로 데이터베이스 파일을 만들어 연다(읽는 쪽은 실제 형식을 그대로 거친다)
        // `stale-ticket-db`: 본체가 데이터베이스 파일을 아직 새로 적지 않은 경우(앞서 읽은 때의 내용 그대로)
        let image = join(&self.root, "nand-ticket.db");
        if !(self.flag("stale-ticket-db") && util::exists(&image)) {
            util::write_file(&image, &ticket::build_db(&self.all_tickets()))?;
        }
        Ok(Box::new(FakeContent(File::open(&image).map_err(|e| Fail::Msg(e.to_string()))?)))
    }

    fn content_open(&mut self, media: Media, tid: u64, index: u16) -> Res<Box<dyn ContentReader>> {
        if util::exists(&format!("{}/deny-content/{tid:016X}", self.root)) {
            return Err(Fail::Msg("콘텐츠를 열지 못했습니다(FS 결과 D9004676)".into()));
        }
        let path = format!("{}/romfs/{index}.bin", self.title_dir(media, tid));
        match File::open(&path) {
            Ok(file) => Ok(Box::new(FakeContent(file))),
            Err(_) => Err(Fail::Msg(format!("설치된 타이틀 {tid:016X}의 콘텐츠 {index}을(를) 열 수 없습니다"))),
        }
    }

    /// 가짜 타이틀 폴더의 `exefs/<이름>`(예: `exefs/.code`). 본체처럼 압축된 채 두어도, 에뮬레이터처럼 푼 채 두어도 된다
    fn exefs_read(&mut self, media: Media, tid: u64, name: &str, limit: usize) -> Res<Vec<u8>> {
        let path = format!("{}/exefs/{name}", self.title_dir(media, tid));
        if self.flag("no-exefs") || !util::exists(&path) {
            fail!("설치된 타이틀 {tid:016X}의 ExeFS {name}을(를) 열지 못했습니다");
        }
        util::read_file(&path, limit as u64)
    }

    fn save_open(&mut self, kind: SaveKind, id: u32) -> Res<Option<Box<dyn SaveArchive>>> {
        let name = if kind == SaveKind::System { "system" } else { "extdata" };
        let dir = format!("{}/saves/{name}/{id:08X}", self.root);
        Ok(util::is_dir(&dir).then(|| Box::new(FakeSave {
            dir, fixed: kind == SaveKind::Extdata, fail_write: format!("{}/save-write-fails-{name}", self.root),
        }) as Box<dyn SaveArchive>))
    }

    fn online(&mut self) -> Option<bool> {
        Some(!self.flag("offline"))
    }

    fn http_get(&mut self, url: &str, limit: u64, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64> {
        self.net_log(&format!("GET {url}"));
        let target = http::parse_url(url)?;
        if self.flag("offline") || self.flag("no-route") {
            return Err(cdn::connect_error("이름을 찾지 못함, 오류 -305")); // 본체가 연결 없이 이름을 풀 때와 같은 꼴
        }
        // 서버의 응답 바이트를 만든다: 본체와 같은 core/http.rs가 그것을 소켓처럼 조각조각 읽는다
        let response = if let Ok(raw) = std::fs::read(join(&self.root, "http-raw")) {
            raw
        } else if let Some(status) = util::read_file(&join(&self.root, "http-status"), 16).ok().and_then(|d| String::from_utf8(d).ok()).and_then(|s| s.trim().parse::<u32>().ok()) {
            format!("HTTP/1.1 {status} Test\r\nContent-Length: 0\r\nConnection: close\r\n\r\n").into_bytes()
        } else {
            let path = join(&join(&self.root, "http"), url.trim_start_matches("https://").trim_start_matches("http://"));
            match std::fs::read(&path) {
                Ok(body) => {
                    let mut r = format!("HTTP/1.1 200 OK\r\nContent-Length: {}\r\nContent-Type: application/octet-stream\r\nConnection: close\r\n\r\n", body.len()).into_bytes();
                    r.extend_from_slice(&body);
                    r
                }
                Err(_) => b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".to_vec(),
            }
        };
        let mut wire = ScriptWire { data: response, at: 0, stall: self.flag("http-stall"), waited: false };
        http::exchange(&mut wire, &http::request(&target, url, None), limit, sink)
    }

    fn http_close(&mut self) {
        self.net_log("CLOSE");
    }

    /// 흉내 본체의 시드 DB: `<본체>/seeds/<타이틀 ID>.bin`(16바이트).
    fn seed_get(&mut self, tid: u64) -> Option<[u8; 16]> {
        let data = std::fs::read(format!("{}/seeds/{tid:016X}.bin", self.root)).ok()?;
        data.try_into().ok()
    }

    fn seed_add(&mut self, tid: u64, seed: &[u8; 16]) -> Res<()> {
        util::cut_point();
        if util::fault_once() {
            fail!("시험: FS: 시드를 더하지 못했습니다");
        }
        let _whole = util::cut_pause();
        self.net_log(&format!("ADDSEED {tid:016X}"));
        if self.flag("seed-add-fails") {
            fail!("FS 결과 D8E06FC8");
        }
        let path = format!("{}/seeds/{tid:016X}.bin", self.root);
        util::mkdirs_for(&path)?;
        util::write_file(&path, seed)
    }
}

/// 흉내 서버의 응답을 소켓처럼 내준다: 처음에 한 토막 기다리게 하고(멈춤 확인 길), 64 KiB씩 준 뒤 닫는다.
/// `http-stall`이 있으면 아무것도 주지 않는다(20초 시간 초과 길).
struct ScriptWire {
    data: Vec<u8>,
    at: usize,
    stall: bool,
    waited: bool,
}

impl http::Wire for ScriptWire {
    fn send(&mut self, data: &[u8]) -> Res<http::Io> {
        Ok(http::Io::Ready(data.len()))
    }

    fn recv(&mut self, buf: &mut [u8]) -> Res<http::Io> {
        if self.stall || !self.waited {
            self.waited = true;
            return Ok(http::Io::Wait);
        }
        if self.at >= self.data.len() {
            return Ok(http::Io::Closed);
        }
        let n = buf.len().min(64 * 1024).min(self.data.len() - self.at);
        buf[..n].copy_from_slice(&self.data[self.at..self.at + n]);
        self.at += n;
        Ok(http::Io::Ready(n))
    }
}

impl FakePlat {
    fn net_log(&self, line: &str) {
        let path = join(&self.root, "http-log.txt");
        if util::exists(&path) {
            if let Ok(mut file) = std::fs::OpenOptions::new().append(true).open(&path) {
                let _ = writeln!(file, "{line}");
            }
        }
    }
}

/// 진행을 표준 출력에 적는 Report.
/// 시험용 본체의 표식: `<본체 폴더>/home-tag`(없으면 host-s)
pub fn home_tag(console: &str) -> String {
    util::read_file(&join(console, "home-tag"), 64).ok().and_then(|d| String::from_utf8(d).ok()).map_or("host-s".to_string(), |t| t.trim().to_string())
}

pub struct Printer {
    pub lines: RefCell<Vec<String>>,
}

impl Report for Printer {
    fn log(&self, line: &str) {
        println!("log {line}");
        self.lines.borrow_mut().push(line.to_string());
    }

    fn step(&self, text: &str) {
        println!("step {text}");
    }

    fn progress(&self, _: u64, _: u64) {}

    fn cancelled(&self) -> bool {
        false
    }
}

fn status_word(status: Status, prepare: bool) -> &'static str {
    match status {
        Status::On => "on",
        Status::Off => "off",
        Status::Partial => "partial",
        Status::Blocked if prepare => "prepare",
        Status::Blocked => "blocked",
    }
}

fn forge_word(status: ForgeStatus) -> &'static str {
    match status {
        ForgeStatus::Ready => "ready",
        ForgeStatus::Done => "done",
        ForgeStatus::Partial => "partial",
        ForgeStatus::NoPack => "nopack",
        ForgeStatus::Blocked => "blocked",
    }
}

fn print_status(tool: &Tool) {
    for (f, st) in tool.pkg.features.iter().zip(&tool.state.feats) {
        println!("feature {} {} {}/{} {}", f.id, status_word(st.status, st.prepare), st.titles_ok, st.titles_total, st.reason);
    }
    for (f, st) in tool.pkg.forges.iter().zip(&tool.state.forges) {
        println!("forge {} {} {}", f.id, forge_word(st.status), st.reason);
    }
    println!("ips {} {}", tool.state.ips.checked, tool.state.ips.issues.len());
}

fn print_ticket(data: &[u8]) {
    if let Some(head) = ticket::parse(data) {
        let (personal, signed) = (if head.console != 0 { "personal" } else { "common" }, if head.signed { "signed" } else { "unsigned" });
        println!("ticket {:016X} {:016X} {personal} {signed} {} {}", head.tid, head.id, data.len(), util::hex(&crate::core::sha256::sha256(data)));
    }
}

/// 실제 ticket.db 파일을 읽어 든 티켓을 모두 적는다(형식 확인용).
fn dump_db(path: &str) -> Res<u32> {
    let mut file = FakeContent(File::open(path).map_err(|e| Fail::Msg(format!("{path}: {e}")))?);
    let mut db = ticket::Db::open(&mut file)?;
    for tid in db.titles() {
        for data in db.tickets(tid)? {
            print_ticket(&data);
        }
    }
    Ok(0)
}

fn usage() -> Res<()> {
    fail!(
        "사용법: k3ee <sd> <pkg> <본체 폴더> [--stamp 때] [--force] [--old3ds] [--region-other] <명령> [인자]\n\
         명령: status | enable <기능> | disable <기능> | repair | remove-all | cias | prepare <기능> | batch <기능>…|recommended |\n\
         forge-plan <id> | forge-install <id> | forge-rollback <id> [save] | save-backup <묶음> | save-restore <묶음> <이름> |\n\
         backups | dups | prune | backup-delete <묶음|-> <이름> | restore-patch <이름> | tickets <타이틀 ID> | ticket-check | selftest [net] | netdiag [server] |\n\
         (k3ee ticketdb <파일>) | (k3ee blz <압축된 .code> <푼 크기>)"
    )
}

fn feature_index(tool: &Tool, id: Option<&String>) -> Res<usize> {
    let id = id.ok_or_else(|| Fail::Msg("기능 ID가 필요합니다".into()))?;
    tool.pkg.find_feature(id).ok_or_else(|| Fail::Msg(format!("없는 기능: {id}")))
}

fn forge_index(tool: &Tool, id: Option<&String>) -> Res<usize> {
    let id = id.ok_or_else(|| Fail::Msg("항목 ID가 필요합니다".into()))?;
    tool.pkg.forges.iter().position(|f| &f.id == id).ok_or_else(|| Fail::Msg(format!("없는 항목: {id}")))
}

fn command(args: &[String]) -> Res<u32> {
    if args.len() == 2 && args[0] == "ticketdb" {
        return dump_db(&args[1]);
    }
    if args.len() == 5 && args[0] == "cdn-cia" {
        // 시험: 받아 둔 NUS 폴더를 서버 대신 써서 CIA를 묶는다(PC의 build_cia와 바이트 대조) — k3ee cdn-cia <pkg> <타이틀 ID> <NUS 폴더> <CIA>
        let pkg = Package::load(&args[1])?;
        let tid = u64::from_str_radix(&args[2], 16).map_err(|_| Fail::Msg(format!("타이틀 ID가 아닙니다: {}", args[2])))?;
        let title = pkg.find_title(tid).map(|t| &pkg.titles[t]).ok_or_else(|| Fail::Msg(format!("패치 묶음에 없는 타이틀: {tid:016X}")))?;
        let report = Printer { lines: RefCell::new(Vec::new()) };
        let size = crate::core::cdn::fetch_cia(title, &mut crate::core::cdn::FolderFetch { dir: args[3].clone(), tid }, &args[4], &report)?;
        println!("cdn-cia {tid:016X} {size}");
        return Ok(0);
    }
    if args.len() == 2 && args[0] == "ticket" {
        // 티켓 파일 하나(형식·서명 확인용)
        print_ticket(&util::read_file(&args[1], ticket::TICKET_MAX as u64)?);
        return Ok(0);
    }
    if args.len() == 3 && args[0] == "blz" {
        // 시험: 닌텐도가 압축한 실제 .code(ExeFS 그대로)를 본체 도구의 풀기로 푼다 — k3ee blz <압축된 .code> <푼 크기>
        // 푼 크기와 SHA-256을 찍는다(tests/test_tool_rs.py가 pyctr로 푼 것과 견준다)
        let size: usize = args[2].parse().map_err(|_| Fail::Msg(format!("크기가 아닙니다: {}", args[2])))?;
        let packed = util::read_file(&args[1], 64 * 1024 * 1024)?;
        let Some(code) = crate::core::blz::decompress(&packed, size) else {
            fail!("풀지 못했습니다");
        };
        println!("blz {} {}", code.len(), util::hex(&crate::core::sha256::sha256(&code)));
        return Ok(0);
    }
    let mut rest: Vec<&String> = Vec::new();
    let (mut stamp, mut force, mut new3ds, mut region_ok) = ("20260101-000000".to_string(), false, true, true);
    let mut at = 0;
    while at < args.len() {
        match args[at].as_str() {
            "--stamp" => {
                at += 1;
                stamp = args.get(at).cloned().unwrap_or_default();
            }
            "--force" => force = true,
            "--no-read-cache" => util::disable_read_cache(),
            "--old3ds" => new3ds = false,
            "--region-other" => region_ok = false,
            _ => rest.push(&args[at]),
        }
        at += 1;
    }
    if rest.len() < 4 {
        usage()?;
    }
    let (sd, pkg_root, console, verb) = (rest[0].as_str(), rest[1].as_str(), rest[2].as_str(), rest[3].as_str());
    let mut env = Env::new(sd, &stamp);
    env.force = force;
    let mut plat = FakePlat::new(console);
    let report = Printer { lines: RefCell::new(Vec::new()) };
    if let Some(other) = home::settle(sd, &home_tag(console))? {
        println!("log SD의 기록이 다른 본체({other})의 것이어서 k3ee/homes로 치워 둠");
    }
    let mut tool = Tool::new(env, Package::load(pkg_root)?, region_ok, new3ds);
    tool.scan(&mut plat, false, &report)?;
    let mut conflicts = 0;
    match verb {
        "status" => {}
        "rows" => {
            // 목록에 보이는 줄(본체 화면과 같은 규칙)
            for row in tool.shown() {
                match row {
                    Shown::Feature(i) => println!("row feature {}", tool.pkg.features[i].id),
                    Shown::Family(f) => println!("row family {} {}", tool.pkg.families[f].0, tool.pkg.families[f].1),
                    Shown::Forge(i) => println!("row forge {}", tool.pkg.forges[i].id),
                }
            }
        }
        "enable" => {
            let index = feature_index(&tool, rest.get(4).copied())?;
            conflicts = tool.enable(index, &mut plat, &report)?;
        }
        "prepare" => {
            // 기능에 필요한 타이틀을 SD의 CIA로, 없는 시스템 타이틀은 닌텐도 서버(시험에서는 본체 폴더의 http/)에서 받아 설치한다(본체 화면과 같은 길)
            let index = feature_index(&tool, rest.get(4).copied())?;
            let wants = tool.missing(&tool.closure(index));
            let (_, missing) = tool.plan_titles(&wants, &report);
            for want in &missing {
                match tool.fetchable(want) {
                    Some(t) => println!("fetch {:016X} {}", want.tid, tool.pkg.titles[t].version),
                    None => println!("missing {:016X} {}", want.tid, want.name),
                }
            }
            tool.obtain_titles(&wants, &mut plat, &report)?;
        }
        "batch" => {
            // 한꺼번에 켜기(본체 화면과 같은 길): 기능 ID 여럿, 또는 `recommended`(권장 기능 모두 표시와 같은 것)
            let marks: Vec<usize> = if rest.get(4).is_some_and(|word| word.as_str() == "recommended") {
                tool.recommended_marks()
            } else {
                rest[4..].iter().map(|id| feature_index(&tool, Some(*id))).collect::<Res<_>>()?
            };
            let batch = tool.plan_batch(&marks, &mut plat, &report);
            for &i in &batch.features {
                println!("batch feature {}", tool.pkg.features[i].id);
            }
            for (i, why) in &batch.skipped {
                println!("batch skip {} {why}", tool.pkg.features[*i].id);
            }
            for (want, info) in &batch.found {
                println!("batch cia {:016X} {} {}", want.tid, info.version, info.path);
            }
            for &t in &batch.fetch {
                println!("batch fetch {:016X} {}", tool.pkg.titles[t].tid, tool.pkg.titles[t].version);
            }
            if !batch.features.is_empty() {
                conflicts = tool.enable_batch(&batch, &mut plat, &report)?;
            }
        }
        "disable" => {
            let index = feature_index(&tool, rest.get(4).copied())?;
            conflicts = tool.disable(index, &report)?;
        }
        "repair" => conflicts = tool.repair(&mut plat, &report)?,
        "remove-all" => conflicts = tool.remove_all(&report)?,
        "cias" => {
            for info in tool.find_cias(&report) {
                println!("cia {:016X} {} {} {}", info.tid, info.version, if info.encrypted { "encrypted" } else { "plain" }, info.path);
            }
        }
        "forge-plan" | "forge-install" => {
            let index = forge_index(&tool, rest.get(4).copied())?;
            let plan = forge::plan(&mut tool, index, &mut plat, &report);
            for line in &plan.lines {
                println!("plan {line}");
            }
            for line in &plan.problems {
                println!("problem {line}");
            }
            if verb == "forge-install" {
                forge::install(&mut tool, index, &plan, &stamp, &mut plat, &report)?;
            }
        }
        "forge-rollback" => {
            let index = forge_index(&tool, rest.get(4).copied())?;
            let plan = forge::rollback_plan(&mut tool, index, &mut plat, &report)?;
            for (k, action) in &plan.steps {
                let what = match action {
                    forge::Revert::Install(info, _) => &info.path,
                    forge::Revert::Remove => "-",
                    forge::Revert::Tickets(_) => "tickets",
                };
                println!("undo {} {what}", tool.pkg.forges[index].items[*k].label);
            }
            let save = if rest.get(5).is_some_and(|word| word.as_str() == "save") {
                Some(forge::saved_before(sd, &tool.pkg.forges[index]).ok_or_else(|| Fail::Msg("설치 전 세이브 백업이 없습니다".into()))?)
            } else {
                None
            };
            forge::rollback(&mut tool, index, &plan, save.as_deref(), &stamp, &mut plat, &report)?;
        }
        "tickets" => {
            let tid = rest.get(4).and_then(|text| u64::from_str_radix(text, 16).ok()).ok_or_else(|| Fail::Msg("타이틀 ID가 필요합니다".into()))?;
            let mut ids = plat.ticket_ids(tid).unwrap_or_default();
            ids.sort_unstable();
            println!("am {}", ids.iter().map(|id| format!("{id:016X}")).collect::<Vec<_>>().join(" "));
            for data in tickets::read_db(&mut plat, tid)? {
                print_ticket(&data);
            }
        }
        "ticket-check" => {
            let (_, line, detail) = tickets::selfcheck(&mut plat);
            println!("{line}");
            if !detail.is_empty() {
                println!("detail {detail}");
            }
        }
        "selftest" => {
            // 실기 점검 보고서(본체 화면의 ｢본체·환경 정보｣ → Ⓨ와 같은 것): SD의 k3ee/selftest-<때>.txt
            let head = vec!["기종: PC 시험".to_string()];
            let network = rest.get(4).is_some_and(|word| word.as_str() == "net");
            let (path, sum) = crate::core::selftest::run(sd, &tool.pkg, &mut plat, &head, &stamp, network, &report)?;
            println!("selftest {path}");
            println!(
                "selftest-sum {} {} {} {} {} {} {} {}",
                sum.codes_same, sum.codes_differ, sum.codes_unreadable, sum.romfs_ok, sum.romfs_failed, sum.romfs_refused, sum.saves_ok, sum.saves_failed
            );
        }
        "netdiag" => {
            // 온라인 접속 진단(본체 화면의 ｢본체·환경 정보｣ → Ⓧ와 같은 것): SD의 k3ee/netdiag-<때>.txt
            let head = vec!["기종: PC 시험".to_string()];
            let server = rest.get(4).is_some_and(|word| word.as_str() == "server");
            let (path, verdict) = crate::core::netdiag::run(sd, &mut plat, &head, &stamp, server, &report)?;
            println!("netdiag {path}");
            println!("netdiag-verdict {verdict}");
        }
        "save-backup" | "save-restore" => {
            let id = rest.get(4).ok_or_else(|| Fail::Msg("세이브 묶음 ID가 필요합니다".into()))?;
            let set = tool.pkg.find_save(id).cloned().ok_or_else(|| Fail::Msg(format!("없는 세이브 묶음: {id}")))?;
            if verb == "save-backup" {
                savebak::check(region_ok, &set, &mut plat)?;
                match savebak::backup(sd, &set, &stamp, &mut plat, &report)? {
                    Some(made) => println!("saved {} {} {}", made.folder, made.files.len(), made.bytes),
                    None => println!("saved - 0 0"),
                }
            } else {
                let name = rest.get(5).ok_or_else(|| Fail::Msg("백업 이름이 필요합니다".into()))?;
                let folder = format!("{sd}/k3ee/save-backup/{}/{name}", set.id);
                let kept = crate::core::forge::restore_save(&tool, &set, &folder, &stamp, &mut plat, &report)?;
                println!("restored {}", kept.unwrap_or_else(|| "-".into()));
            }
        }
        "backups" | "dups" | "prune" => {
            let items = backups::list(sd, &tool.pkg)?;
            if verb == "backups" {
                for item in &items {
                    let info = backups::info(sd, item, &report)?;
                    println!("backup {} {} {} {} {}", if item.set.is_empty() { "-" } else { &item.set }, item.name, info.files, info.bytes, util::hex(&info.print[..8]));
                }
            } else {
                let (groups, wasted) = backups::duplicates(sd, &tool.pkg, &items, &report)?;
                for group in &groups {
                    println!("dup {}", group.iter().map(|&i| items[i].name.as_str()).collect::<Vec<_>>().join(" "));
                }
                println!("wasted {wasted}");
                if verb == "prune" {
                    println!("pruned {}", backups::prune(sd, &tool.pkg, &items, &groups, &report)?);
                }
            }
        }
        "backup-delete" | "restore-patch" => {
            let (set, name) = if verb == "restore-patch" { ("-", rest.get(4)) } else { (rest.get(4).map_or("-", |s| s.as_str()), rest.get(5)) };
            let name = name.ok_or_else(|| Fail::Msg("백업 이름이 필요합니다".into()))?;
            let item = backups::Backup { set: if set == "-" { String::new() } else { set.to_string() }, name: name.to_string(), deleting: false };
            if verb == "backup-delete" {
                backups::delete(sd, &tool.pkg, &item)?;
            } else {
                let done = backups::restore_patch(&tool, &item, &report)?;
                println!("restored {} {} {}", done.copied, done.same, done.kept);
            }
        }
        _ => usage()?,
    }
    tool.scan(&mut plat, false, &report)?;
    print_status(&tool);
    println!("conflicts {conflicts}");
    Ok(conflicts)
}

pub fn run() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match command(&args) {
        Ok(0) => {}
        Ok(_) => std::process::exit(3),
        Err(e) => {
            eprintln!("오류: {}", e.text());
            std::process::exit(1);
        }
    }
}
