//! 본체의 `Plat`: AM(타이틀 설치·삭제)과 FS(설치된 타이틀의 RomFS, 세이브 아카이브).

use std::ffi::CString;

use super::ffi;
use crate::core::pkg::Media;
use crate::core::util::{self, Entry};
use crate::core::{Fail, Res};
use crate::fail;
use crate::plat::{ContentReader, Plat, SaveArchive, SaveKind};

fn nand(media: Media) -> i32 {
    i32::from(media == Media::Nand)
}

fn failed(code: i32) -> bool {
    code < 0
}

/// "없음"으로 볼 결과 코드: 요약이 NotFound이거나, FS 모듈이 "없다"(120)·"만들어지지 않았다"(340·341)고 한 것.
/// 아직 한 번도 켜지 않은 소프트의 세이브·확장 데이터를 열면 이 값들이 온다(요약은 InvalidState로 오기도 한다).
fn not_found(code: i32) -> bool {
    let code = code as u32;
    let (summary, module, description) = ((code >> 21) & 0x3F, (code >> 10) & 0xFF, code & 0x3FF);
    summary == 4 || (module == 17 && matches!(description, 120 | 340 | 341))
}

fn c_path(path: &str) -> Res<CString> {
    CString::new(path).map_err(|_| Fail::Msg("경로에 쓸 수 없는 문자가 있습니다".into()))
}

/// SD 폴더 하나를 FS의 폴더 읽기로 몰아 읽는다(이름·종류·크기). `util::set_lister`로 걸어 읽기 동안의 기억(`util::ReadCache`)이 쓴다.
pub fn sd_listing(dir: &str) -> util::Listing {
    let Ok(path) = CString::new(dir) else {
        return util::Listing::Unsupported;
    };
    let mut cap = 64 * 1024;
    loop {
        let mut buffer = Vec::new();
        if buffer.try_reserve_exact(cap).is_err() {
            return util::Listing::Unsupported; // 메모리가 모자라면 예전처럼 하나씩 묻는다
        }
        buffer.resize(cap, 0);
        // SAFETY: path는 NUL로 끝나고, buffer는 cap 바이트를 쓸 수 있다
        let got = unsafe { ffi::ks_sd_list(path.as_ptr(), buffer.as_mut_ptr(), cap as u32) };
        match got {
            -1 => return util::Listing::Missing,
            -2 if cap < 8 * 1024 * 1024 => cap *= 4,
            n if n < 0 => return util::Listing::Unsupported,
            n => {
                let mut items = Vec::new();
                let (data, mut at) = (&buffer[..n as usize], 0);
                while at + 11 <= data.len() {
                    let len = usize::from(u16::from_le_bytes([data[at + 9], data[at + 10]]));
                    let Some(name) = data.get(at + 11..at + 11 + len) else {
                        return util::Listing::Unsupported;
                    };
                    items.push(util::DirItem {
                        name: String::from_utf8_lossy(name).into_owned(),
                        is_dir: data[at] != 0,
                        size: u64::from_le_bytes(data[at + 1..at + 9].try_into().unwrap()),
                    });
                    at += 11 + len;
                }
                return util::Listing::Items(items);
            }
        }
    }
}

pub struct N3dsPlat {
    pub region_ok: bool,
    pub am: bool,
}

/// 시험용 빌드(환경 변수 `K3EE_TEST_TICKETDB`을 주고 빌드)에서만: 티켓 데이터베이스를 본체 NAND 대신 SD의 사본
/// (`sdmc:/k3ee-test/ticket.db`)에서 읽는다. 에뮬레이터에는 본체 NAND 전체를 여는 아카이브가 없어서, 실제 파일의 읽기와
/// 서명 확인을 본체용 코드로 돌려 보는 데 쓴다. `scripts/build_tool.py`는 이 변수를 주지 않는다.
const TEST_TICKETDB: bool = option_env!("K3EE_TEST_TICKETDB").is_some();

struct SdFile(std::fs::File);

impl ContentReader for SdFile {
    fn read_at(&mut self, offset: u64, buffer: &mut [u8]) -> Res<usize> {
        use std::io::{Seek, SeekFrom};
        self.0.seek(SeekFrom::Start(offset)).map_err(|e| Fail::Msg(e.to_string()))?;
        util::read_full(&mut self.0, buffer).map_err(|e| Fail::Msg(e.to_string()))
    }
}

struct Resource(Option<SdFile>);

impl ContentReader for Resource {
    fn read_at(&mut self, offset: u64, buffer: &mut [u8]) -> Res<usize> {
        self.0.as_mut().unwrap().read_at(offset, buffer)
    }
}

impl Drop for Resource {
    fn drop(&mut self) {
        self.0.take();
        // SAFETY: 이 구조체가 열었던 드라이브다. 파일은 먼저 닫았다.
        unsafe { ffi::ks_resource_unmount() }
    }
}

struct Content {
    handle: u32,
}

impl ContentReader for Content {
    fn read_at(&mut self, offset: u64, buffer: &mut [u8]) -> Res<usize> {
        let mut used = 0;
        while used < buffer.len() {
            let mut got = 0u32;
            let rest = &mut buffer[used..];
            // SAFETY: 버퍼는 살아 있는 가변 슬라이스이고 길이를 함께 넘긴다
            let code = unsafe { ffi::ks_file_read(self.handle, offset + used as u64, rest.as_mut_ptr().cast(), rest.len() as u32, &mut got) };
            if failed(code) {
                fail!("설치된 타이틀을 읽지 못했습니다(FS 결과 {:08X})", code as u32);
            }
            if got == 0 {
                break;
            }
            used += got as usize;
        }
        Ok(used)
    }
}

impl Drop for Content {
    fn drop(&mut self) {
        // SAFETY: 이 구조체가 연 핸들이다
        unsafe { ffi::ks_file_close(self.handle) }
    }
}

/// 본체 NAND에서 연 파일: 파일을 닫은 뒤 NAND 아카이브도 닫는다.
struct NandFile(Option<Content>);

impl ContentReader for NandFile {
    fn read_at(&mut self, offset: u64, buffer: &mut [u8]) -> Res<usize> {
        match self.0.as_mut() {
            Some(file) => file.read_at(offset, buffer),
            None => Ok(0),
        }
    }
}

impl Drop for NandFile {
    fn drop(&mut self) {
        self.0.take();
        // SAFETY: 인자가 없고, 열려 있지 않으면 아무 일도 하지 않는다
        unsafe { ffi::ks_nand_done() }
    }
}

struct Save {
    archive: u64,
    kind: SaveKind,
}

impl Drop for Save {
    fn drop(&mut self) {
        // SAFETY: 이 구조체가 연 아카이브다
        unsafe { ffi::ks_save_close(self.archive) }
    }
}

impl SaveArchive for Save {
    fn list(&mut self, dir: &str) -> Res<Vec<Entry>> {
        let path = c_path(dir)?;
        let mut handle = 0u32;
        // SAFETY: 경로는 NUL로 끝나는 문자열, handle은 유효한 출력 자리다
        let code = unsafe { ffi::ks_save_dir_open(self.archive, path.as_ptr(), &mut handle) };
        if failed(code) {
            fail!("세이브의 폴더를 열지 못했습니다: {dir} (FS 결과 {:08X})", code as u32);
        }
        let mut out = Vec::new();
        let mut name = [0u8; 256];
        let result = loop {
            let (mut is_dir, mut got) = (0, 0);
            // SAFETY: name은 256바이트 버퍼이고 크기를 함께 넘긴다
            let code = unsafe { ffi::ks_save_dir_next(handle, name.as_mut_ptr().cast(), name.len() as u32, &mut is_dir, &mut got) };
            if failed(code) {
                break Err(Fail::Msg(format!("세이브의 폴더를 읽지 못했습니다: {dir} (FS 결과 {:08X})", code as u32)));
            }
            if got == 0 {
                break Ok(());
            }
            let length = name.iter().position(|&b| b == 0).unwrap_or(0);
            if length > 0 {
                out.push(Entry { name: String::from_utf8_lossy(&name[..length]).into_owned(), is_dir: is_dir != 0 });
            }
            if out.len() > 4096 {
                break Err(Fail::Msg(format!("세이브의 폴더에 파일이 너무 많습니다: {dir}")));
            }
        };
        // SAFETY: 위에서 연 핸들이다
        unsafe { ffi::ks_save_dir_close(handle) };
        result?;
        out.sort();
        Ok(out)
    }

    fn read(&mut self, path: &str, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64> {
        let c = c_path(path)?;
        let (mut handle, mut size) = (0u32, 0u64);
        // SAFETY: 경로는 NUL로 끝나고 출력 자리는 유효하다
        let code = unsafe { ffi::ks_save_file_open(self.archive, c.as_ptr(), 0, &mut handle, &mut size) };
        if failed(code) {
            fail!("세이브 파일을 열지 못했습니다: {path} (FS 결과 {:08X})", code as u32);
        }
        let mut reader = Content { handle };
        let mut buffer = util::chunk_buffer()?;
        let mut offset = 0;
        while offset < size {
            let want = (size - offset).min(buffer.len() as u64) as usize;
            if reader.read_at(offset, &mut buffer[..want])? != want {
                fail!("세이브 파일을 끝까지 읽지 못했습니다: {path}");
            }
            sink(&buffer[..want])?;
            offset += want as u64;
        }
        Ok(size)
    }

    fn write(&mut self, path: &str, size: u64, source: &mut dyn FnMut(&mut [u8]) -> Res<usize>) -> Res<()> {
        let c = c_path(path)?;
        // 크기가 정해진 파일(확장 데이터)도 같은 순서로 쓴다: 지우고, 그 크기로 만들고, 연다
        // SAFETY: 경로는 NUL로 끝난다. 없는 파일을 지우려다 실패하는 것은 괜찮다
        unsafe { ffi::ks_save_file_delete(self.archive, c.as_ptr()) };
        // SAFETY: 위와 같다
        let code = unsafe { ffi::ks_save_file_create(self.archive, c.as_ptr(), size) };
        if failed(code) {
            fail!("세이브 파일을 만들지 못했습니다: {path} (FS 결과 {:08X})", code as u32);
        }
        let (mut handle, mut made) = (0u32, 0u64);
        // SAFETY: 경로는 NUL로 끝나고 출력 자리는 유효하다
        let code = unsafe { ffi::ks_save_file_open(self.archive, c.as_ptr(), 1, &mut handle, &mut made) };
        if failed(code) {
            fail!("세이브 파일을 쓰려고 열지 못했습니다: {path} (FS 결과 {:08X})", code as u32);
        }
        let _closer = Content { handle };
        let mut buffer = util::chunk_buffer()?;
        let mut offset = 0;
        while offset < size {
            let want = (size - offset).min(buffer.len() as u64) as usize;
            if source(&mut buffer[..want])? != want {
                fail!("세이브 파일을 쓰다가 백업 사본이 모자랐습니다: {path}");
            }
            // SAFETY: 버퍼의 앞 want 바이트를 넘긴다
            let code = unsafe { ffi::ks_file_write(handle, offset, buffer.as_ptr().cast(), want as u32) };
            if failed(code) {
                fail!("세이브 파일을 쓰지 못했습니다: {path} (FS 결과 {:08X})", code as u32);
            }
            offset += want as u64;
        }
        Ok(())
    }

    fn delete(&mut self, path: &str) -> Res<()> {
        let c = c_path(path)?;
        // SAFETY: 경로는 NUL로 끝난다
        let code = unsafe { ffi::ks_save_file_delete(self.archive, c.as_ptr()) };
        if failed(code) && !not_found(code) {
            fail!("세이브 파일을 지우지 못했습니다: {path} (FS 결과 {:08X})", code as u32);
        }
        Ok(())
    }

    fn mkdir(&mut self, path: &str) -> Res<()> {
        let c = c_path(path)?;
        // 이미 있으면 실패한다: 폴더가 있는지는 뒤따르는 파일 만들기가 가린다
        // SAFETY: 경로는 NUL로 끝난다
        unsafe { ffi::ks_save_mkdir(self.archive, c.as_ptr()) };
        Ok(())
    }

    fn commit(&mut self) -> Res<()> {
        if self.kind == SaveKind::Extdata {
            return Ok(()); // 확장 데이터는 쓰는 대로 반영된다
        }
        // SAFETY: 이 구조체가 연 아카이브다
        let code = unsafe { ffi::ks_save_commit(self.archive) };
        if failed(code) {
            fail!("세이브를 확정하지 못했습니다(FS 결과 {:08X})", code as u32);
        }
        Ok(())
    }
}

impl N3dsPlat {
    fn can_change(&self) -> Res<()> {
        if !self.am || !self.region_ok {
            fail!("이 본체에서는 타이틀을 설치하거나 지울 수 없습니다");
        }
        Ok(())
    }
}

/// 게임 서버 인증의 답을 기다리는 한도. friends 모듈의 HTTP가 끝나거나 실패하면 그 전에 신호가 온다
const GAME_AUTH_WAIT_MS: u64 = 90_000;

/// 0xFF는 "읽지 못함"(shim이 그렇게 남긴다)
fn seen(value: u8) -> Option<u8> {
    (value != 0xFF).then_some(value)
}

fn c_text(bytes: &[u8]) -> String {
    String::from_utf8_lossy(&bytes[..bytes.iter().position(|&c| c == 0).unwrap_or(bytes.len())]).trim().to_string()
}

impl Plat for N3dsPlat {
    fn online_state(&mut self) -> crate::plat::OnlineState {
        use crate::plat::{AccountState, FriendsState, OnlineState, ProxyUse};
        // SAFETY: 모든 비트가 0인 값이 올바른 구조체다(정수·바이트 배열뿐)
        let mut raw: ffi::KsOnline = unsafe { std::mem::zeroed() };
        // SAFETY: raw는 shim.h의 KsOnline과 같은 모양의 출력 자리다
        unsafe { ffi::ks_online_state(&mut raw) };
        let proxy = match raw.proxy {
            1 => Ok(Some(ProxyUse { host: c_text(&raw.proxy_host), port: raw.proxy_port, auth: raw.proxy_auth != 0 })),
            0 => Ok(None),
            code => Err(code as u32),
        };
        let trio = |a: u8, b: u8, c: u8| Some((seen(a)?, seen(b)?, seen(c)?));
        let friends = FriendsState {
            error: (raw.frd != 0).then_some(raw.frd as u32),
            online: seen(raw.frd_online).map(|v| v != 0),
            account: seen(raw.frd_account),
            server: trio(raw.frd_nasc_env, raw.frd_nfs_type, raw.frd_nfs_no),
        };
        let text = |bytes: &[u8]| Some(c_text(bytes)).filter(|t| !t.is_empty());
        let account = AccountState {
            error: (raw.act != 0).then_some(raw.act as u32),
            count: seen(raw.act_count),
            slot: seen(raw.act_slot),
            linked: seen(raw.act_linked).map(|v| v != 0),
            country: text(&raw.act_country),
            timezone: text(&raw.act_timezone),
            server: trio(raw.act_nnas_type, raw.act_nfs_type, raw.act_nfs_no),
            friends_account: seen(raw.act_frd_account),
            committed: seen(raw.act_committed).map(|v| v != 0),
            last_auth: (raw.act_last_auth != -1).then_some(raw.act_last_auth as u32),
        };
        OnlineState { proxy, friends, account }
    }

    fn game_auth(&mut self, server_id: u32, sdk_version: u32, tick: &mut dyn FnMut() -> Res<()>) -> Res<crate::plat::GameAuth> {
        use crate::plat::{AuthData, GameAuth};
        /// 어떻게 나가든 이벤트와 friends 세션을 닫는다
        struct Session;
        impl Drop for Session {
            fn drop(&mut self) {
                // SAFETY: 연 것이 없으면 아무 일도 하지 않는다
                unsafe { ffi::ks_game_auth_end() };
            }
        }
        let started = util::clock_ms();
        // SAFETY: 스칼라 인자만 넘긴다
        let request = unsafe { ffi::ks_game_auth_begin(server_id, sdk_version) };
        let _session = Session;
        let mut out = GameAuth { request: request as u32, ..GameAuth::default() };
        if failed(request) {
            // SAFETY: 스칼라 인자만 넘긴다. friends 세션이 없으면 0을 돌려준다
            out.error_code = unsafe { ffi::ks_game_auth_error_code(request) };
            return Ok(out);
        }
        loop {
            tick()?;
            // SAFETY: 스칼라 인자만 넘긴다
            let state = unsafe { ffi::ks_game_auth_wait(200) };
            out.waited_ms = util::clock_ms().saturating_sub(started);
            match state {
                0 => break,
                NET_WAIT if out.waited_ms < GAME_AUTH_WAIT_MS => {}
                NET_WAIT => {
                    out.timed_out = true;
                    return Ok(out);
                }
                code => {
                    out.data = Some(Err(code as u32));
                    return Ok(out);
                }
            }
        }
        // SAFETY: 모든 비트가 0인 값이 올바른 구조체다
        let mut raw: ffi::KsGameAuth = unsafe { std::mem::zeroed() };
        // SAFETY: raw는 shim.h의 KsGameAuth와 같은 모양의 출력 자리다
        let code = unsafe { ffi::ks_game_auth_data(&mut raw) };
        out.data = Some(if failed(code) {
            // SAFETY: 스칼라 인자만 넘긴다
            out.error_code = unsafe { ffi::ks_game_auth_error_code(code) };
            Err(code as u32)
        } else {
            Ok(AuthData {
                nasc_result: raw.nasc_result,
                http_status: raw.http_status,
                address: c_text(&raw.address),
                port: raw.port,
                token_len: usize::from(raw.token_len),
            })
        });
        Ok(out)
    }

    fn resource_open(&mut self, tid: u64, path: &str) -> Res<Box<dyn ContentReader>> {
        // SAFETY: 스칼라 인자만 넘긴다.
        let result = unsafe { ffi::ks_resource_mount(tid) };
        if failed(result) {
            fail!("설치된 업데이트를 읽지 못했습니다({tid:016X}, FS 결과 {:08X})", result as u32);
        }
        let mut source = Resource(None);
        let file = std::fs::File::open(format!("k3src:/{path}"))
            .map_err(|e| Fail::Msg(format!("설치된 업데이트에서 {path} 파일을 열지 못했습니다: {e}")))?;
        source.0 = Some(SdFile(file));
        Ok(Box::new(source))
    }

    fn title_version(&mut self, media: Media, tid: u64) -> Option<u16> {
        // SAFETY: 스칼라 인자만 넘긴다
        let version = unsafe { ffi::ks_title_version(nand(media), tid) };
        u16::try_from(version).ok()
    }

    fn checked_title_version(&mut self, media: Media, tid: u64) -> Res<Option<u16>> {
        let mut version = -1;
        // SAFETY: version은 쓰기 가능한 스칼라다.
        let code = unsafe { ffi::ks_title_state(nand(media), tid, &mut version) };
        if failed(code) {
            fail!("타이틀 설치 상태를 확인하지 못했습니다({tid:016X}, AM 결과 {:08X})", code as u32);
        }
        Ok(u16::try_from(version).ok())
    }

    fn title_ticket(&mut self, tid: u64) -> bool {
        // SAFETY: 스칼라 인자만 넘긴다. 알 수 없으면(-1) 막지 않는다
        unsafe { ffi::ks_ticket_known(tid) != 0 }
    }

    fn plaza_contents(&mut self, tid: u64) -> Option<(u16, u16)> {
        let (mut installed, mut owned) = (0, 0);
        // SAFETY: 각각 쓰기 가능한 u16 한 칸이며 함수가 포인터를 보관하지 않는다.
        let ok = unsafe { ffi::ks_plaza_contents(tid, &mut installed, &mut owned) };
        (ok == 1).then_some((installed, owned))
    }

    fn plaza_find(&mut self, tid: u64) -> Option<(u16, u16)> {
        let (mut installed, mut owned) = (0, 0);
        // SAFETY: 동기 호출 중 쓰기 가능한 u16 두 개를 전달한다.
        let ok = unsafe { ffi::ks_plaza_find(tid, &mut installed, &mut owned) };
        (ok == 1).then_some((installed, owned))
    }

    fn plaza_rights(&mut self, tid: u64) -> Option<u16> {
        // SAFETY: 스칼라 인자. 조회 실패는 음수다.
        u16::try_from(unsafe { ffi::ks_plaza_rights(tid) }).ok()
    }

    fn title_running(&mut self, tid: u64) -> bool {
        // SAFETY: 스칼라 인자만 넘긴다
        unsafe { ffi::ks_title_running(tid) != 0 }
    }

    fn free_space(&mut self, media: Media) -> Option<u64> {
        // SAFETY: 스칼라 인자만 넘긴다
        let free = unsafe { ffi::ks_free_space(nand(media)) };
        (free != u64::MAX).then_some(free)
    }

    fn battery_low(&mut self) -> bool {
        // SAFETY: 인자가 없다
        unsafe { ffi::ks_battery_low() != 0 }
    }

    fn delete_title(&mut self, media: Media, tid: u64, expected: u16) -> Res<()> {
        self.can_change()?;
        // SAFETY: 스칼라 인자만 넘긴다
        let code = unsafe { ffi::ks_title_delete(nand(media), tid, i32::from(expected)) };
        if failed(code) {
            fail!("타이틀을 지우지 못했습니다({tid:016X}, AM 결과 {:08X})", code as u32);
        }
        Ok(())
    }

    fn install_begin(&mut self, media: Media, tid: u64, expected: Option<u16>) -> Res<()> {
        self.can_change()?;
        // SAFETY: 스칼라 인자만 넘긴다
        let code = unsafe { ffi::ks_cia_begin(nand(media), tid, expected.map_or(-1, i32::from)) };
        if failed(code) {
            fail!("설치를 시작하지 못했습니다(AM 결과 {:08X})", code as u32);
        }
        Ok(())
    }

    fn ticket_ids(&mut self, tid: u64) -> Option<Vec<u64>> {
        let mut ids = vec![0u64; 256];
        let mut count = 0u32;
        // SAFETY: 버퍼와 그 칸 수를 함께 넘긴다
        let code = unsafe { ffi::ks_ticket_ids(tid, ids.as_mut_ptr(), ids.len() as u32, &mut count) };
        if failed(code) {
            return None;
        }
        ids.truncate(count as usize);
        Some(ids)
    }

    fn personal_tickets(&mut self) -> Option<Vec<(u64, u64)>> {
        const MAX: usize = 2048;
        let mut pairs = vec![0u64; 2 * MAX];
        let mut count = 0u32;
        // SAFETY: 쌍 MAX개가 들어가는 버퍼와 그 수를 넘긴다
        let code = unsafe { ffi::ks_personal_tickets(pairs.as_mut_ptr(), MAX as u32, &mut count) };
        if failed(code) {
            return None;
        }
        Some(pairs.chunks_exact(2).take(count as usize).map(|pair| (pair[0], pair[1])).collect())
    }

    fn ticket_delete(&mut self, tid: u64, id: u64) -> Res<()> {
        self.can_change()?;
        // SAFETY: 스칼라 인자만 넘긴다
        let code = unsafe { ffi::ks_ticket_delete(tid, id) };
        if failed(code) {
            fail!("티켓을 지우지 못했습니다({tid:016X} / {id:016X}, AM 결과 {:08X})", code as u32);
        }
        Ok(())
    }

    fn ticket_delete_all(&mut self, tid: u64) -> Res<()> {
        self.can_change()?;
        // SAFETY: 스칼라 인자만 넘긴다
        let code = unsafe { ffi::ks_ticket_delete_all(tid) };
        if failed(code) {
            fail!("타이틀의 티켓을 지우지 못했습니다({tid:016X}, AM 결과 {:08X})", code as u32);
        }
        Ok(())
    }

    fn ticket_install(&mut self, data: &[u8]) -> Res<()> {
        self.can_change()?;
        // SAFETY: 살아 있는 슬라이스와 그 길이를 넘긴다
        let code = unsafe { ffi::ks_ticket_install(data.as_ptr().cast(), data.len() as u32) };
        if failed(code) {
            fail!("티켓을 본체에 넣지 못했습니다(AM 결과 {:08X})", code as u32);
        }
        Ok(())
    }

    fn nand_open(&mut self, path: &str) -> Res<Box<dyn ContentReader>> {
        if TEST_TICKETDB {
            let copy = format!("sdmc:/k3ee-test{}", &path[path.rfind('/').unwrap_or(0)..]);
            let file = std::fs::File::open(&copy).map_err(|e| Fail::Msg(format!("시험용 사본을 열지 못했습니다: {copy} ({e})")))?;
            return Ok(Box::new(SdFile(file)));
        }
        let c = c_path(path)?;
        let mut handle = 0u32;
        // SAFETY: 경로는 NUL로 끝나고 handle은 유효한 출력 자리다
        let code = unsafe { ffi::ks_nand_open(c.as_ptr(), &mut handle) };
        if failed(code) {
            fail!("본체 NAND의 {path}을(를) 열지 못했습니다(FS 결과 {:08X})", code as u32);
        }
        Ok(Box::new(NandFile(Some(Content { handle }))))
    }

    fn install_write(&mut self, data: &[u8]) -> Res<()> {
        // SAFETY: 살아 있는 슬라이스와 그 길이를 넘긴다
        let code = unsafe { ffi::ks_cia_write(data.as_ptr().cast(), data.len() as u32) };
        if failed(code) {
            fail!("설치 중 쓰기에 실패했습니다(AM 결과 {:08X})", code as u32);
        }
        Ok(())
    }

    fn install_finish(&mut self) -> Res<()> {
        // SAFETY: 인자가 없다
        let code = unsafe { ffi::ks_cia_finish() };
        if failed(code) {
            fail!("설치를 마치지 못했습니다(AM 결과 {:08X}). Luma3DS의 서명 패치가 켜져 있는지 확인하십시오", code as u32);
        }
        Ok(())
    }

    fn install_cancel(&mut self) {
        // SAFETY: 인자가 없다
        unsafe { ffi::ks_cia_cancel() }
    }

    fn content_open(&mut self, media: Media, tid: u64, index: u16) -> Res<Box<dyn ContentReader>> {
        let mut handle = 0u32;
        // SAFETY: handle은 유효한 출력 자리다
        let code = unsafe { ffi::ks_content_open(nand(media), tid, u32::from(index), &mut handle) };
        if failed(code) {
            fail!("설치된 타이틀 {tid:016X}의 콘텐츠 {index}번을 열지 못했습니다(FS 결과 {:08X})", code as u32);
        }
        Ok(Box::new(Content { handle }))
    }

    fn exefs_read(&mut self, media: Media, tid: u64, name: &str, limit: usize) -> Res<Vec<u8>> {
        let mut handle = 0u32;
        let Ok(cname) = std::ffi::CString::new(name) else {
            fail!("ExeFS 구역 이름이 올바르지 않습니다: {name}");
        };
        // SAFETY: 이름은 NUL로 끝나는 문자열이고 handle은 유효한 출력 자리다
        let code = unsafe { ffi::ks_exefs_open(nand(media), tid, cname.as_ptr(), &mut handle) };
        if failed(code) {
            fail!("설치된 타이틀 {tid:016X}의 ExeFS {name}을(를) 열지 못했습니다(FS 결과 {:08X})", code as u32);
        }
        let mut file = Content { handle };
        let mut size = 0u64;
        // SAFETY: file이 연 핸들이고 size는 유효한 출력 자리다
        let code = unsafe { ffi::ks_file_size(file.handle, &mut size) };
        if failed(code) || size > limit as u64 {
            fail!("설치된 타이틀 {tid:016X}의 ExeFS {name} 크기를 알 수 없거나 너무 큽니다");
        }
        let mut data = vec![0u8; size as usize];
        let got = file.read_at(0, &mut data)?;
        if got != data.len() {
            fail!("설치된 타이틀 {tid:016X}의 ExeFS {name}을(를) 끝까지 읽지 못했습니다");
        }
        Ok(data)
    }

    fn save_open(&mut self, kind: SaveKind, id: u32) -> Res<Option<Box<dyn SaveArchive>>> {
        let mut archive = 0u64;
        // SAFETY: archive는 유효한 출력 자리다
        let code = unsafe { ffi::ks_save_open(i32::from(kind == SaveKind::Extdata), id, &mut archive) };
        if failed(code) {
            if not_found(code) {
                return Ok(None);
            }
            let what = if kind == SaveKind::System { "시스템 세이브" } else { "확장 데이터" };
            fail!("{what} {id:08X} 열기에 실패했습니다(FS 결과 {:08X})", code as u32);
        }
        Ok(Some(Box::new(Save { archive, kind })))
    }

    fn online(&mut self) -> Option<bool> {
        // SAFETY: 인자가 없다
        match unsafe { ffi::ks_net_status() } {
            0 => Some(false),
            1 => Some(true),
            _ => None,
        }
    }

    fn http_get(&mut self, url: &str, limit: u64, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64> {
        let result = socket_get(url, limit, sink);
        // SAFETY: 열어 둔 소켓을 닫는다(끝까지 받지 않았으면 끊는다). 열린 것이 없으면 아무 일도 하지 않는다
        unsafe { ffi::ks_net_close() };
        result
    }

    fn http_close(&mut self) {
        // SAFETY: 소켓과 소켓 서비스를 닫는다. 연 적이 없으면 아무 일도 하지 않는다
        unsafe { ffi::ks_net_down() };
    }

    fn seed_get(&mut self, tid: u64) -> Option<[u8; 16]> {
        let mut seed = [0u8; 16];
        // SAFETY: seed는 16바이트 출력 자리다
        let code = unsafe { ffi::ks_seed_get(tid, seed.as_mut_ptr()) };
        // 없으면 FS가 오류를 내거나 0으로 채운다(둘 다 없는 것으로 본다)
        (code == 0 && seed != [0u8; 16]).then_some(seed)
    }

    fn seed_add(&mut self, tid: u64, seed: &[u8; 16]) -> Res<()> {
        // SAFETY: seed는 16바이트다
        let code = unsafe { ffi::ks_seed_add(tid, seed.as_ptr()) };
        if code != 0 {
            fail!("FS 결과 {:08X}", code as u32);
        }
        Ok(())
    }
}

// ── 받기(소켓) ──────────────────────────────────────────────────────────
// http:C가 아니라 소켓으로 받는다(까닭은 core/http.rs 머리). 여기서는 이름 풀기·연결만 하고 주고받기는 core/http.rs가 한다.
const NET_WAIT: i32 = -10000; // shim.h KS_NET_WAIT
const NET_CLOSED: i32 = -10001; // shim.h KS_NET_CLOSED

fn socket_get(url: &str, limit: u64, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64> {
    use crate::core::{cdn, http};
    let target = http::parse_url(url)?;
    // SAFETY: 인자가 없다. 이미 열려 있으면 그대로 둔다
    let code = unsafe { ffi::ks_net_up() };
    if code != 0 {
        return Err(cdn::connect_error(&format!("소켓 서비스를 열지 못함, 결과 코드 {:08X}", code as u32)));
    }
    // https(시드 서버)는 프록시를 거치지 않는다(프록시 터널은 만들지 않았다): 프록시를 쓰는 설정이면 바로 붙어 보고, 안 되면 연결 실패로 끝난다
    let proxy = if target.tls { None } else { proxy_setting() };
    let (host, port) = match &proxy {
        Some(p) => (p.host.as_str(), p.port),
        None => (target.host, target.port),
    };
    let ip = resolve(host, proxy.is_some())?;
    sink(&[])?; // 이름을 푸는 동안 멈췄으면 여기서 멈춘다
    // SAFETY: 값만 넘긴다
    let started = unsafe { ffi::ks_net_connect(ip, port) };
    let mut patience = http::Patience::default();
    let mut state = started;
    while state == NET_WAIT {
        patience.wait(sink)?;
        // SAFETY: 값만 넘긴다. 연결 중인 소켓은 shim이 쥐고 있다
        state = unsafe { ffi::ks_net_connected(http::SLICE_MS as i32) };
    }
    if state != 0 {
        return Err(connect_failure(-state, proxy.is_some()));
    }
    let request = http::request(&target, url, proxy.as_ref());
    if target.tls {
        sink(&[])?;
        let name = CString::new(target.host).map_err(|_| cdn::connect_error("주소를 쓸 수 없음"))?;
        // SAFETY: name은 NUL로 끝난다. 연결된 소켓은 shim이 쥐고 있다
        let code = unsafe { ffi::ks_tls_start(name.as_ptr()) };
        if code != 0 {
            return Err(cdn::connect_error(&format!("보안 연결(TLS) 실패, 결과 코드 {:08X}", code as u32)));
        }
        return http::exchange(&mut TlsWire, &request, limit, sink);
    }
    http::exchange(&mut SocketWire, &request, limit, sink)
}

/// shim이 쥐고 있는 연결된 소켓 위의 TLS(ssl:C). 막는 소켓이라 한 번 부르면 오갈 때까지 돌아오지 않는다.
struct TlsWire;

impl crate::core::http::Wire for TlsWire {
    fn send(&mut self, data: &[u8]) -> Res<crate::core::http::Io> {
        let size = data.len().min(16 * 1024) as u32;
        // SAFETY: data는 살아 있는 버퍼이고 size는 그 길이 이하다
        let code = unsafe { ffi::ks_tls_send(data.as_ptr().cast(), size) };
        tls_result(code)
    }

    fn recv(&mut self, buf: &mut [u8]) -> Res<crate::core::http::Io> {
        let size = buf.len().min(16 * 1024) as u32;
        // SAFETY: buf는 살아 있는 가변 버퍼이고 size는 그 길이 이하다
        let code = unsafe { ffi::ks_tls_recv(buf.as_mut_ptr().cast(), size) };
        tls_result(code)
    }
}

fn tls_result(code: i32) -> Res<crate::core::http::Io> {
    use crate::core::http::Io;
    match code {
        n if n > 0 => Ok(Io::Ready(n as usize)),
        NET_WAIT => Ok(Io::Wait),
        NET_CLOSED => Ok(Io::Closed),
        n => Err(Fail::Msg(format!("보안 연결(TLS)로 주고받는 도중 실패했습니다(결과 코드 {:08X}). 연결 상태를 확인하고 다시 하십시오", n as u32))),
    }
}

fn connect_failure(error: i32, via_proxy: bool) -> Fail {
    // 오류 번호의 체계가 본체·에뮬레이터마다 달라(Azahar는 Windows 번호) 이름을 붙이지 않고 번호만 적는다
    let through = if via_proxy { "프록시 서버, " } else { "" };
    crate::core::cdn::connect_error(&format!("{through}연결 실패, 오류 {error}"))
}

/// 본체 인터넷 설정의 프록시(쓰지 않거나 읽지 못하면 None: 바로 붙는다).
fn proxy_setting() -> Option<crate::core::http::Proxy> {
    let (mut host, mut user, mut pass) = (vec![0u8; 0x200], vec![0u8; 0x200], vec![0u8; 0x200]);
    let mut port = 0u16;
    // SAFETY: 세 자리 모두 0x200바이트이고 shim이 그 안에서 NUL로 끝낸다
    let used = unsafe { ffi::ks_net_proxy(host.as_mut_ptr().cast(), &mut port, user.as_mut_ptr().cast(), pass.as_mut_ptr().cast()) };
    let text = |b: &[u8]| String::from_utf8_lossy(&b[..b.iter().position(|&c| c == 0).unwrap_or(b.len())]).trim().to_string();
    let host = text(&host);
    if used != 1 || host.is_empty() || port == 0 {
        return None;
    }
    let (user, pass) = (text(&user), text(&pass));
    Some(crate::core::http::Proxy { host, port, auth: (!user.is_empty()).then(|| format!("{user}:{pass}")) })
}

fn resolve(host: &str, via_proxy: bool) -> Res<u32> {
    use crate::core::cdn;
    let through = if via_proxy { "프록시 서버 " } else { "" };
    let name = CString::new(host).map_err(|_| cdn::connect_error(&format!("{through}주소를 쓸 수 없음")))?;
    let mut ip = 0u32;
    // SAFETY: name은 NUL로 끝나고 ip는 유효한 출력 자리다
    let code = unsafe { ffi::ks_net_resolve(name.as_ptr(), &mut ip) };
    if code != 0 || ip == 0 {
        return Err(cdn::connect_error(&format!("{through}이름을 찾지 못함, 오류 {code}")));
    }
    Ok(ip)
}

/// shim이 쥐고 있는 연결된 소켓 하나.
struct SocketWire;

impl crate::core::http::Wire for SocketWire {
    fn send(&mut self, data: &[u8]) -> Res<crate::core::http::Io> {
        let size = data.len().min(64 * 1024) as u32;
        // SAFETY: data는 살아 있는 버퍼이고 size는 그 길이 이하다
        let code = unsafe { ffi::ks_net_send(data.as_ptr().cast(), size, crate::core::http::SLICE_MS as i32) };
        wire_result(code)
    }

    fn recv(&mut self, buf: &mut [u8]) -> Res<crate::core::http::Io> {
        let size = buf.len().min(64 * 1024) as u32;
        // SAFETY: buf는 살아 있는 가변 버퍼이고 size는 그 길이 이하다
        let code = unsafe { ffi::ks_net_recv(buf.as_mut_ptr().cast(), size, crate::core::http::SLICE_MS as i32) };
        wire_result(code)
    }
}

fn wire_result(code: i32) -> Res<crate::core::http::Io> {
    use crate::core::{cdn, http::Io};
    match code {
        n if n > 0 => Ok(Io::Ready(n as usize)),
        NET_WAIT => Ok(Io::Wait),
        NET_CLOSED => Ok(Io::Closed),
        n => Err(cdn::receive_error(-n)),
    }
}
