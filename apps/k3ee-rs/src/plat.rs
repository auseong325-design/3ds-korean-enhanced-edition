//! 본체가 해 주는 일(설치된 타이틀·설치 창구·세이브 아카이브). 본체에서는 `n3ds::plat`, PC 시험에서는 `host::FakePlat`이 채운다.

use crate::core::pkg::Media;
use crate::core::util::Entry;
use crate::core::Res;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SaveKind {
    System,
    Extdata,
}

/// 설치된 타이틀의 콘텐츠 하나의 RomFS(레벨 3, 복호화된 바이트)를 읽는다.
pub trait ContentReader {
    /// `offset`부터 `buffer`를 채운다. 끝을 넘으면 읽은 만큼만 돌려준다.
    fn read_at(&mut self, offset: u64, buffer: &mut [u8]) -> Res<usize>;
}

pub trait SaveArchive {
    /// `dir`("/"로 시작)의 항목.
    fn list(&mut self, dir: &str) -> Res<Vec<Entry>>;
    /// 파일을 처음부터 끝까지 덩어리로 읽어 `sink`에 넘긴다. 읽은 크기를 돌려준다.
    fn read(&mut self, path: &str, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64>;
    /// 파일을 `size` 바이트로 새로 쓴다(있으면 바꾼다). `source`는 버퍼를 채우고 채운 크기를 돌려준다.
    fn write(&mut self, path: &str, size: u64, source: &mut dyn FnMut(&mut [u8]) -> Res<usize>) -> Res<()>;
    fn delete(&mut self, path: &str) -> Res<()>;
    fn mkdir(&mut self, path: &str) -> Res<()>;
    /// 쓴 것을 확정한다(시스템 세이브는 확정하기 전까지 원래 내용이 남는다).
    fn commit(&mut self) -> Res<()>;
}

pub trait Plat {
    fn title_version(&mut self, media: Media, tid: u64) -> Option<u16>;
    /// 쓰기 전에 확인하는 상태. 타이틀이 없다는 AM 응답만 `Ok(None)`으로 받는다.
    fn checked_title_version(&mut self, media: Media, tid: u64) -> Res<Option<u16>>;
    /// SD 타이틀의 티켓이 지금 켠 NAND에 있는가. 알 수 없으면 true(막지 않는다).
    fn title_ticket(&mut self, tid: u64) -> bool;
    fn title_running(&mut self, tid: u64) -> bool;
    fn free_space(&mut self, media: Media) -> Option<u64>;
    /// 배터리가 얼마 남지 않았고 충전 중도 아니다.
    fn battery_low(&mut self) -> bool;
    /// 예상 버전과 일치하는 SD 타이틀을 지운다. 티켓은 남긴다.
    fn delete_title(&mut self, media: Media, tid: u64, expected: u16) -> Res<()>;
    /// 예상 상태가 일치할 때 설치를 시작한다. 기존 타이틀의 교체는 SD에서만 허용한다.
    fn install_begin(&mut self, media: Media, tid: u64, expected: Option<u16>) -> Res<()>;
    /// 타이틀의 티켓 ID 목록(없으면 빈 목록). 이 본체에서 티켓을 한 장씩 다룰 수 없으면(am:net 없음) None.
    fn ticket_ids(&mut self, tid: u64) -> Option<Vec<u64>>;
    /// 이 본체에만 발급된 티켓(e숍에서 받은 것)의 (타이틀 ID, 티켓 ID). 알 수 없으면 None.
    fn personal_tickets(&mut self) -> Option<Vec<(u64, u64)>>;
    /// 티켓 한 장을 지운다.
    fn ticket_delete(&mut self, tid: u64, id: u64) -> Res<()>;
    /// 타이틀의 티켓을 모두 지운다.
    fn ticket_delete_all(&mut self, tid: u64) -> Res<()>;
    /// 티켓 한 장을 넣는다(사본을 되돌릴 때).
    fn ticket_install(&mut self, data: &[u8]) -> Res<()>;
    /// 본체 NAND의 파일을 읽기 전용으로 연다(`/dbs/ticket.db`).
    fn nand_open(&mut self, path: &str) -> Res<Box<dyn ContentReader>>;
    fn install_write(&mut self, data: &[u8]) -> Res<()>;
    fn install_finish(&mut self) -> Res<()>;
    fn install_cancel(&mut self);
    fn content_open(&mut self, media: Media, tid: u64, index: u16) -> Res<Box<dyn ContentReader>>;
    /// 설치된 SD 업데이트의 콘텐츠 0 RomFS에서 파일 하나를 읽는다.
    fn resource_open(&mut self, tid: u64, path: &str) -> Res<Box<dyn ContentReader>>;
    /// 설치된 타이틀의 ExeFS 구역 하나(`.code` 등)를 통째로 읽는다(`limit`바이트를 넘으면 실패).
    /// 본체 FS는 구역을 저장된 그대로(코드는 압축된 채) 주고, 에뮬레이터(Azahar)는 코드를 풀어서 준다: 쓰는 쪽이 둘 다 받는다.
    fn exefs_read(&mut self, media: Media, tid: u64, name: &str, limit: usize) -> Res<Vec<u8>>;
    /// 세이브 아카이브를 연다. 본체에 그 세이브가 아직 없으면 None.
    fn save_open(&mut self, kind: SaveKind, id: u32) -> Res<Option<Box<dyn SaveArchive>>>;
    /// 무선으로 인터넷에 붙어 있는가. 알 수 없으면 None(막지 않는다).
    fn online(&mut self) -> Option<bool>;
    /// HTTP GET 한 번(본체는 소켓으로, core/http.rs): 응답이 200일 때만 몸을 조각마다 `sink`에 넘기고 받은 바이트 수를 돌려준다.
    /// 기다리는 동안에는 `sink`를 빈 조각으로 불러 멈춤을 확인한다.
    /// 서버가 알린 길이나 받은 바이트가 `limit`을 넘으면 실패한다. 실패해도 다시 시도하지 않는다(AGENTS 2절).
    fn http_get(&mut self, url: &str, limit: u64, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64>;
    /// 받기를 마쳤다: 소켓 서비스를 닫는다(설치는 통신을 닫은 뒤에 한다).
    fn http_close(&mut self);
    /// 본체 시드 DB에 있는 그 타이틀의 시드(FS:GetSeed). 없거나 읽을 수 없으면 None.
    fn seed_get(&mut self, tid: u64) -> Option<[u8; 16]>;
    /// 시드를 본체 시드 DB에 등록한다(FS:AddSeed).
    fn seed_add(&mut self, tid: u64, seed: &[u8; 16]) -> Res<()>;
}
