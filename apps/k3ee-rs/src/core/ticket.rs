//! 티켓 읽기: 티켓 한 장의 형식, 닌텐도 서명 확인, 본체의 티켓 데이터베이스(`nand:/dbs/ticket.db`)에서 꺼내기.
//!
//! AM에는 설치된 티켓의 바이트를 돌려주는 명령이 없다. 그래서 티켓을 보존하려면 데이터베이스 파일을 **읽기 전용**으로 열어
//! 직접 찾는다(본체의 데이터베이스는 고치지 않는다). 형식은 3dbrew의 설명(DISA/DIFF, Inner FAT, Title Database)을 따랐고,
//! 소유자 본체의 NAND 백업 세 개에서 꺼낸 실제 파일로 확인했다(docs/TOOL.md).
//!
//! 겹: DIFF 머리 → DIFI(분할 표) → DPFS(블록마다 두 사본 가운데 지금 쓰는 쪽을 비트로 고른다) → IVFC 레벨 4 →
//! "TICK" + BDRI(타이틀 ID가 파일 이름인 작은 파일 시스템) → 파일 하나 = `장수, (길이, 티켓)…`.

use super::rsa;
use super::sha256::sha256;
use super::{Fail, Res};
use crate::plat::ContentReader;

/// 소매용 티켓을 서명하는 인증서 `Root-CA00000003-XS0000000c`의 공개 키(모든 CIA와 CDN의 cetk에 들어 있는 공개 값).
const XS_ISSUER: &[u8] = b"Root-CA00000003-XS0000000c";
const XS_EXPONENT: u32 = 0x10001;
#[rustfmt::skip]
const XS_MODULUS: [u8; 256] = [
    0xAD, 0x50, 0x5B, 0xB6, 0xC6, 0x7E, 0x2E, 0x5B, 0xDD, 0x6A, 0x3B, 0xEC, 0x43, 0xD9, 0x10, 0xC7,
    0x72, 0xE9, 0xCC, 0x29, 0x0D, 0xA5, 0x85, 0x88, 0xB7, 0x7D, 0xCC, 0x11, 0x68, 0x0B, 0xB3, 0xE2,
    0x9F, 0x4E, 0xAB, 0xBB, 0x26, 0xE9, 0x8C, 0x26, 0x01, 0x98, 0x5C, 0x04, 0x1B, 0xB1, 0x43, 0x78,
    0xE6, 0x89, 0x18, 0x1A, 0xAD, 0x77, 0x05, 0x68, 0xE9, 0x28, 0xA2, 0xB9, 0x81, 0x67, 0xEE, 0x3E,
    0x10, 0xD0, 0x72, 0xBE, 0xEF, 0x1F, 0xA2, 0x2F, 0xA2, 0xAA, 0x3E, 0x13, 0xF1, 0x1E, 0x18, 0x36,
    0xA9, 0x2A, 0x42, 0x81, 0xEF, 0x70, 0xAA, 0xF4, 0xE4, 0x62, 0x99, 0x82, 0x21, 0xC6, 0xFB, 0xB9,
    0xBD, 0xD0, 0x17, 0xE6, 0xAC, 0x59, 0x04, 0x94, 0xE9, 0xCE, 0xA9, 0x85, 0x9C, 0xEB, 0x2D, 0x2A,
    0x4C, 0x17, 0x66, 0xF2, 0xC3, 0x39, 0x12, 0xC5, 0x8F, 0x14, 0xA8, 0x03, 0xE3, 0x6F, 0xCC, 0xDC,
    0xCC, 0xDC, 0x13, 0xFD, 0x7A, 0xE7, 0x7C, 0x7A, 0x78, 0xD9, 0x97, 0xE6, 0xAC, 0xC3, 0x55, 0x57,
    0xE0, 0xD3, 0xE9, 0xEB, 0x64, 0xB4, 0x3C, 0x92, 0xF4, 0xC5, 0x0D, 0x67, 0xA6, 0x02, 0xDE, 0xB3,
    0x91, 0xB0, 0x66, 0x61, 0xCD, 0x32, 0x88, 0x0B, 0xD6, 0x49, 0x12, 0xAF, 0x1C, 0xBC, 0xB7, 0x16,
    0x2A, 0x06, 0xF0, 0x25, 0x65, 0xD3, 0xB0, 0xEC, 0xE4, 0xFC, 0xEC, 0xDD, 0xAE, 0x8A, 0x49, 0x34,
    0xDB, 0x8E, 0xE6, 0x7F, 0x30, 0x17, 0x98, 0x62, 0x21, 0x15, 0x5D, 0x13, 0x1C, 0x6C, 0x3F, 0x09,
    0xAB, 0x19, 0x45, 0xC2, 0x06, 0xAC, 0x70, 0xC9, 0x42, 0xB3, 0x6F, 0x49, 0xA1, 0x18, 0x3B, 0xCD,
    0x78, 0xB6, 0xE4, 0xB4, 0x7C, 0x6C, 0x5C, 0xAC, 0x0F, 0x8D, 0x62, 0xF8, 0x97, 0xC6, 0x95, 0x3D,
    0xD1, 0x2F, 0x28, 0xB7, 0x0C, 0x5B, 0x7D, 0xF7, 0x51, 0x81, 0x9A, 0x98, 0x34, 0x65, 0x26, 0x25,
];

pub const TICKET_MIN: usize = 0x350;
pub const TICKET_MAX: usize = 0x1_0000;
pub const DB_PATH: &str = "/dbs/ticket.db";

/// 티켓 한 장에서 읽은 것.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Head {
    pub tid: u64,
    pub id: u64,
    /// 본체 ID. 0이 아니면 그 본체에만 발급된 티켓(e숍에서 받은 것)이다
    pub console: u32,
    /// 닌텐도의 서명이 맞다(바이트 하나도 바뀌지 않은 원본)
    pub signed: bool,
}

/// 서명 종류에 따른 본문의 시작(서명 종류 4바이트 + 서명 + 채움).
fn body_offset(data: &[u8]) -> Option<usize> {
    if data.len() < 4 {
        return None;
    }
    match u32::from_be_bytes([data[0], data[1], data[2], data[3]]) {
        0x0001_0000 | 0x0001_0003 => Some(0x240),
        0x0001_0001 | 0x0001_0004 => Some(0x140),
        0x0001_0002 | 0x0001_0005 => Some(0x80),
        _ => None,
    }
}

/// 서명 확인: RSA-2048 + SHA-256, 발급자가 소매 XS 인증서일 때만 본다.
fn signature_ok(data: &[u8], body: usize) -> bool {
    if data[..4] != [0, 1, 0, 4] || body != 0x140 || data.len() < body + 0x40 {
        return false;
    }
    let issuer = &data[body..body + 0x40];
    if &issuer[..XS_ISSUER.len()] != XS_ISSUER || issuer[XS_ISSUER.len()..].iter().any(|&b| b != 0) {
        return false;
    }
    let signature: &[u8; 256] = data[4..0x104].try_into().unwrap();
    let digest = sha256(&data[body..]);
    // 시험 빌드에서만: 시험용 키(testdata/make.py)로 서명한 티켓도 "서명됨"으로 본다
    #[cfg(test)]
    if rsa::verify_sha256(include_bytes!("../../testdata/test-xs-modulus.bin"), XS_EXPONENT, signature, &digest) {
        return true;
    }
    rsa::verify_sha256(&XS_MODULUS, XS_EXPONENT, signature, &digest)
}

/// 티켓 바이트를 읽는다. 티켓이 아니면 None.
pub fn parse(data: &[u8]) -> Option<Head> {
    let body = body_offset(data)?;
    if data.len() < body + 0x164 || data.len() > TICKET_MAX {
        return None;
    }
    let b = &data[body..];
    Some(Head {
        tid: u64::from_be_bytes(b[0x9C..0xA4].try_into().unwrap()),
        id: u64::from_be_bytes(b[0x90..0x98].try_into().unwrap()),
        console: u32::from_be_bytes(b[0x98..0x9C].try_into().unwrap()),
        signed: signature_ok(data, body),
    })
}

fn u32_at(d: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(d[at..at + 4].try_into().unwrap())
}

fn u64_at(d: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(d[at..at + 8].try_into().unwrap())
}

fn bad(what: &str) -> Fail {
    Fail::Msg(format!("티켓 데이터베이스의 형식이 예상과 다릅니다({what})"))
}

#[derive(Clone, Copy, Default)]
struct Level {
    offset: u64,
    size: u64,
    block: u64,
}

fn level(d: &[u8], at: usize) -> Res<Level> {
    let log = u32_at(d, at + 16);
    if log > 24 {
        return Err(bad("블록 크기"));
    }
    Ok(Level { offset: u64_at(d, at), size: u64_at(d, at + 8), block: 1 << log })
}

const PAGE: u64 = 0x1000;
const ENTRY: usize = 0x2C;

/// 열어 둔 티켓 데이터베이스(읽기만 한다).
pub struct Db<'a> {
    file: &'a mut dyn ContentReader,
    base: u64,
    /// DPFS 레벨 2에서 지금 쓰는 쪽만 모은 것: 비트 하나가 레벨 3의 블록 하나의 사본을 고른다
    select: Vec<u8>,
    data: Level,
    /// 레벨 4의 위치: DPFS 레벨 3 안(겹쳐 쓰기 보호를 받는다)이거나 그 밖
    inner: u64,
    outer: Option<u64>,
    size: u64,
    page: Vec<u8>,
    page_at: u64,
    // BDRI
    fat_off: u64,
    fat_count: u32,
    data_off: u64,
    data_count: u32,
    block: u64,
    files: Vec<u8>,
}

impl<'a> Db<'a> {
    fn raw(file: &mut dyn ContentReader, offset: u64, out: &mut [u8]) -> Res<()> {
        match file.read_at(offset, out)? {
            n if n == out.len() => Ok(()),
            _ => Err(bad("파일이 잘림")),
        }
    }

    pub fn open(file: &'a mut dyn ContentReader) -> Res<Db<'a>> {
        let mut head = [0u8; 0x100];
        Self::raw(file, 0x100, &mut head)?;
        if &head[..4] != b"DIFF" {
            return Err(bad("DIFF 머리"));
        }
        let (tables, table_size, base) = ([u64_at(&head, 8), u64_at(&head, 0x10)], u64_at(&head, 0x18), u64_at(&head, 0x20));
        if !(0x44..=0x1000).contains(&table_size) {
            return Err(bad("분할 표 크기"));
        }
        // 지금 쓰는 분할 표는 머리에 적힌 해시와 맞는 쪽이다
        let mut table = vec![0u8; table_size as usize];
        let mut found = false;
        for at in tables {
            if file.read_at(at, &mut table).is_ok_and(|n| n == table.len()) && sha256(&table) == head[0x34..0x54] {
                found = true;
                break;
            }
        }
        if !found || &table[..4] != b"DIFI" {
            return Err(bad("분할 표"));
        }
        let (ivfc, dpfs) = (u64_at(&table, 8) as usize, u64_at(&table, 0x18) as usize);
        if ivfc.saturating_add(0x78) > table.len() || dpfs.saturating_add(0x50) > table.len() || &table[ivfc..ivfc + 4] != b"IVFC" || &table[dpfs..dpfs + 4] != b"DPFS" {
            return Err(bad("IVFC·DPFS 기술자"));
        }
        let (external, selector) = (table[0x38] != 0, u64::from(table[0x39] & 1));
        let outer = external.then(|| u64_at(&table, 0x3C));
        let level4 = level(&table, ivfc + 0x10 + 3 * 0x18)?;
        let (l1, l2, l3) = (level(&table, dpfs + 8)?, level(&table, dpfs + 0x20)?, level(&table, dpfs + 0x38)?);
        if l1.size == 0 || l1.size > 0x1000 || l2.size == 0 || l2.size > 0x10_0000 || level4.size < 0x100 {
            return Err(bad("DPFS 크기"));
        }
        // 레벨 1(지금 쓰는 사본) → 레벨 2의 블록마다 사본을 골라 이어 붙인다
        let mut first = vec![0u8; l1.size as usize];
        Self::raw(file, base + l1.offset + selector * l1.size, &mut first)?;
        let mut select = vec![0u8; l2.size as usize];
        let mut at = 0u64;
        while at < l2.size {
            let take = l2.block.min(l2.size - at);
            let copy = bit(&first, at / l2.block).ok_or_else(|| bad("DPFS 레벨 1"))?;
            Self::raw(file, base + l2.offset + copy * l2.size + at, &mut select[at as usize..(at + take) as usize])?;
            at += take;
        }
        let mut db = Db {
            file,
            base,
            select,
            data: l3,
            inner: level4.offset,
            outer,
            size: level4.size,
            page: vec![0u8; PAGE as usize],
            page_at: u64::MAX,
            fat_off: 0,
            fat_count: 0,
            data_off: 0,
            data_count: 0,
            block: 0,
            files: Vec::new(),
        };
        db.open_bdri()?;
        Ok(db)
    }

    /// DPFS 레벨 3의 `offset`부터 읽는다. 같은 사본이 이어지는 블록은 한 번에 읽는다.
    fn level3(&mut self, mut offset: u64, out: &mut [u8]) -> Res<()> {
        let mut done = 0usize;
        while done < out.len() {
            let copy = bit(&self.select, offset / self.data.block).ok_or_else(|| bad("DPFS 레벨 2"))?;
            let mut end = (offset / self.data.block + 1) * self.data.block;
            while ((end - offset) as usize) < out.len() - done && bit(&self.select, end / self.data.block) == Some(copy) {
                end += self.data.block;
            }
            let take = ((end - offset) as usize).min(out.len() - done);
            if offset + take as u64 > self.data.size {
                return Err(bad("DPFS 레벨 3 범위"));
            }
            Self::raw(self.file, self.base + self.data.offset + copy * self.data.size + offset, &mut out[done..done + take])?;
            done += take;
            offset += take as u64;
        }
        Ok(())
    }

    fn level4(&mut self, offset: u64, out: &mut [u8]) -> Res<()> {
        if offset.checked_add(out.len() as u64).is_none_or(|end| end > self.size) {
            return Err(bad("레벨 4 범위"));
        }
        match self.outer {
            Some(outer) => Self::raw(self.file, self.base + outer + offset, out),
            None => self.level3(self.inner + offset, out),
        }
    }

    /// 작은 읽기(표의 칸 하나)는 쪽 단위로 모아 읽는다.
    fn small(&mut self, offset: u64, out: &mut [u8]) -> Res<()> {
        let page = offset / PAGE * PAGE;
        if offset + out.len() as u64 > page + PAGE {
            return self.level4(offset, out);
        }
        if self.page_at != page {
            let take = PAGE.min(self.size.saturating_sub(page)) as usize;
            let mut buffer = std::mem::take(&mut self.page);
            buffer.fill(0);
            let result = self.level4(page, &mut buffer[..take]);
            self.page = buffer;
            self.page_at = u64::MAX;
            result?;
            self.page_at = page;
        }
        let at = (offset - page) as usize;
        out.copy_from_slice(&self.page[at..at + out.len()]);
        Ok(())
    }

    fn open_bdri(&mut self) -> Res<()> {
        let mut head = [0u8; 0x30];
        self.small(0, &mut head)?;
        if &head[..4] != b"TICK" || &head[0x10..0x14] != b"BDRI" {
            return Err(bad("TICK·BDRI 머리"));
        }
        let info_at = 0x10 + u64_at(&head, 0x18);
        let mut info = [0u8; 0x68];
        self.small(info_at, &mut info)?;
        self.block = u64::from(u32_at(&info, 4));
        (self.fat_off, self.fat_count) = (0x10 + u64_at(&info, 0x28), u32_at(&info, 0x30));
        (self.data_off, self.data_count) = (0x10 + u64_at(&info, 0x38), u32_at(&info, 0x40));
        let (table_block, table_max) = (u32_at(&info, 0x58), u32_at(&info, 0x60));
        if !(0x80..=0x1000).contains(&self.block) || !self.block.is_power_of_two() || table_max > 0x1_0000 || self.data_count > 0x100_0000 {
            return Err(bad("BDRI 정보"));
        }
        // 파일 표의 0번 칸에 쓰인 칸 수가 있다
        let mut zero = self.read_chain(table_block, ENTRY)?;
        let count = u32_at(&zero, 0);
        if count == 0 || count > table_max + 1 {
            return Err(bad("파일 표"));
        }
        zero = self.read_chain(table_block, count as usize * ENTRY)?;
        self.files = zero;
        Ok(())
    }

    fn fat(&mut self, index: u32) -> Res<(u32, u32)> {
        if index > self.fat_count {
            return Err(bad("FAT 번호"));
        }
        let mut entry = [0u8; 8];
        self.small(self.fat_off + u64::from(index) * 8, &mut entry)?;
        Ok((u32_at(&entry, 0), u32_at(&entry, 4)))
    }

    /// `first` 블록에서 시작하는 사슬을 따라 `size` 바이트를 읽는다.
    fn read_chain(&mut self, first: u32, size: usize) -> Res<Vec<u8>> {
        if size > 0x10_0000 {
            return Err(bad("파일 크기"));
        }
        let mut out = Vec::new();
        out.try_reserve_exact(size).map_err(|_| Fail::Msg("메모리가 모자랍니다".into()))?;
        let mut node = first.checked_add(1).ok_or_else(|| bad("블록 번호"))?;
        let mut hops = 0;
        while out.len() < size {
            if node == 0 || hops > 0x1_0000 {
                return Err(bad("FAT 사슬이 파일보다 짧음"));
            }
            hops += 1;
            let (_, v) = self.fat(node)?;
            // 위 비트가 서 있으면 여러 블록이 한 마디다: 다음 칸에 (첫 블록, 끝 블록)이 있다
            let last = if v & 0x8000_0000 != 0 {
                let (start, end) = self.fat(node + 1)?;
                if start != (node | 0x8000_0000) || end < node || end > self.fat_count {
                    return Err(bad("FAT 마디"));
                }
                end
            } else {
                node
            };
            let offset = self.data_off + u64::from(node - 1) * self.block;
            let take = ((u64::from(last - node) + 1) * self.block).min((size - out.len()) as u64) as usize;
            let at = out.len();
            out.resize(at + take, 0);
            self.level4(offset, &mut out[at..])?;
            node = v & 0x7FFF_FFFF;
        }
        Ok(out)
    }

    /// 데이터베이스에 티켓이 있는 타이틀 ID(파일 표 순서).
    pub fn titles(&self) -> Vec<u64> {
        (1..self.files.len() / ENTRY).map(|i| u64_at(&self.files, i * ENTRY + 4)).collect()
    }

    /// 타이틀의 티켓을 모두 꺼낸다(없으면 빈 목록). 한 장이라도 형식이 이상하면 오류다.
    pub fn tickets(&mut self, tid: u64) -> Res<Vec<Vec<u8>>> {
        let mut out = Vec::new();
        for i in 1..self.files.len() / ENTRY {
            let entry = &self.files[i * ENTRY..(i + 1) * ENTRY];
            if u64_at(entry, 4) != tid {
                continue;
            }
            let (first, size) = (u32_at(entry, 0x14), u64_at(entry, 0x18));
            if !(4..=0x10_0000).contains(&size) {
                return Err(bad("티켓 파일 크기"));
            }
            let blob = self.read_chain(first, size as usize)?;
            let count = u32_at(&blob, 0);
            let mut at = 4usize;
            for _ in 0..count {
                if at + 4 > blob.len() {
                    return Err(bad("티켓 파일이 짧음"));
                }
                let length = u32_at(&blob, at) as usize;
                at += 4;
                if !(TICKET_MIN..=TICKET_MAX).contains(&length) || at + length > blob.len() {
                    return Err(bad("티켓 길이"));
                }
                let ticket = blob[at..at + length].to_vec();
                if parse(&ticket).is_none_or(|head| head.tid != tid) {
                    return Err(bad("티켓의 타이틀 ID"));
                }
                out.push(ticket);
                at += length;
            }
            if at != blob.len() {
                return Err(bad("티켓 파일 끝"));
            }
        }
        Ok(out)
    }
}

/// 비트맵의 `index`번 비트(32비트 리틀 엔디언 낱말, 낱말 안에서는 위 비트부터). 범위를 넘으면 None.
fn bit(map: &[u8], index: u64) -> Option<u64> {
    let word = (index / 32) as usize * 4;
    let value = u32::from_le_bytes(map.get(word..word + 4)?.try_into().unwrap());
    Some(u64::from(value >> (31 - index % 32) & 1))
}

/// 시험용: 티켓 묶음으로 데이터베이스 파일을 만든다(PC의 흉내 본체가 쓴다. 본체용 빌드에는 들어가지 않는다).
/// 읽는 쪽이 사본 고르기와 사슬 따라가기를 다 거치도록, 블록마다 쓰는 사본을 바꾸고 파일을 두 마디로 쪼갠다.
#[cfg(not(target_os = "horizon"))]
pub fn build_db(titles: &[(u64, Vec<Vec<u8>>)]) -> Vec<u8> {
    const BLOCK: usize = 0x200;
    let put32 = |d: &mut [u8], at: usize, v: u32| d[at..at + 4].copy_from_slice(&v.to_le_bytes());
    let put64 = |d: &mut [u8], at: usize, v: u64| d[at..at + 8].copy_from_slice(&v.to_le_bytes());
    // 데이터 블록: 0 = 폴더 표, 1… = 파일 표, 그 뒤가 타이틀마다의 파일
    let table_blocks = ((titles.len() + 1) * ENTRY).div_ceil(BLOCK);
    let mut blocks: Vec<Vec<u8>> = vec![vec![0u8; BLOCK]; 1 + table_blocks];
    let mut fat: Vec<(u32, u32)> = vec![(0, 0); 2 + table_blocks];
    let node = |fat: &mut Vec<(u32, u32)>, first: usize, count: usize, next: usize| {
        // 블록 번호 first(0부터)에서 count개가 한 마디. FAT 칸은 블록 번호 + 1
        let at = first + 1;
        fat.resize(fat.len().max(at + count), (0, 0));
        fat[at] = (0x8000_0000, next as u32 | if count > 1 { 0x8000_0000 } else { 0 });
        if count > 1 {
            fat[at + 1] = (at as u32 | 0x8000_0000, (at + count - 1) as u32);
        }
    };
    node(&mut fat, 0, 1, 0);
    node(&mut fat, 1, table_blocks, 0);
    let mut table = vec![0u8; table_blocks * BLOCK];
    put32(&mut table, 0, titles.len() as u32 + 1);
    put32(&mut table, 4, titles.len() as u32 + 1);
    for (i, (tid, tickets)) in titles.iter().enumerate() {
        let mut blob = (tickets.len() as u32).to_le_bytes().to_vec();
        for ticket in tickets {
            blob.extend_from_slice(&(ticket.len() as u32).to_le_bytes());
            blob.extend_from_slice(ticket);
        }
        let size = blob.len();
        blob.resize(size.div_ceil(BLOCK) * BLOCK, 0);
        let count = blob.len() / BLOCK;
        let first = blocks.len();
        // 두 블록이 넘으면 가운데에 빈 블록 하나를 끼워 두 마디로 나눈다
        let split = if count > 1 { count / 2 } else { count };
        for (k, chunk) in blob.chunks(BLOCK).enumerate() {
            if k == split && count > 1 {
                blocks.push(vec![0xEE; BLOCK]);
            }
            blocks.push(chunk.to_vec());
        }
        if count > 1 {
            node(&mut fat, first, split, first + split + 1 + 1);
            node(&mut fat, first + split + 1, count - split, 0);
        } else {
            node(&mut fat, first, 1, 0);
        }
        let entry = &mut table[(i + 1) * ENTRY..(i + 2) * ENTRY];
        put32(entry, 0, 1);
        put64(entry, 4, *tid);
        put32(entry, 0x14, first as u32);
        put64(entry, 0x18, size as u64);
    }
    for (k, chunk) in table.chunks(BLOCK).enumerate() {
        blocks[1 + k] = chunk.to_vec();
    }
    // 레벨 4: "TICK" 머리 0x10 + BDRI 머리 0x20 + 정보 0x68 + FAT + 데이터
    let fat_off = 0x100usize;
    let data_off = (fat_off + fat.len() * 8).div_ceil(BLOCK) * BLOCK;
    let mut inner = vec![0u8; 0x10 + data_off + blocks.len() * BLOCK];
    inner[..4].copy_from_slice(b"TICK");
    put32(&mut inner, 4, 1);
    put32(&mut inner, 0xC, 1);
    let b = &mut inner[0x10..];
    b[..4].copy_from_slice(b"BDRI");
    put32(b, 4, 0x30000);
    put64(b, 8, 0x20);
    put64(b, 0x10, (blocks.len() + data_off / BLOCK) as u64);
    put32(b, 0x18, BLOCK as u32);
    let info = &mut b[0x20..0x88];
    put32(info, 4, BLOCK as u32);
    put64(info, 0x28, fat_off as u64);
    put32(info, 0x30, fat.len() as u32 - 1);
    put64(info, 0x38, data_off as u64);
    put32(info, 0x40, blocks.len() as u32);
    put32(info, 0x48, 0);
    put32(info, 0x4C, 1);
    put32(info, 0x58, 1);
    put32(info, 0x5C, table_blocks as u32);
    put32(info, 0x60, (table_blocks * BLOCK / ENTRY) as u32 - 1);
    for (i, (u, v)) in fat.iter().enumerate() {
        put32(b, fat_off + i * 8, *u);
        put32(b, fat_off + i * 8 + 4, *v);
    }
    for (i, block) in blocks.iter().enumerate() {
        b[data_off + i * BLOCK..data_off + (i + 1) * BLOCK].copy_from_slice(block);
    }
    // DPFS: 레벨 3 = [앞 여백 0x400][레벨 4], 블록마다 사본을 번갈아 쓴다
    let lead = 0x400usize;
    let l3_size = (lead + inner.len()).div_ceil(BLOCK) * BLOCK;
    let mut plain = vec![0u8; l3_size];
    plain[lead..lead + inner.len()].copy_from_slice(&inner);
    let l3_blocks = l3_size / BLOCK;
    let l2_size = l3_blocks.div_ceil(32) * 4;
    let l2_block = 0x80usize;
    let l1_size = l2_size.div_ceil(l2_block).div_ceil(32) * 4;
    let set = |map: &mut [u8], index: usize| {
        let word = index / 32 * 4;
        let value = u32::from_le_bytes(map[word..word + 4].try_into().unwrap()) | 1 << (31 - index % 32);
        map[word..word + 4].copy_from_slice(&value.to_le_bytes());
    };
    let mut l2 = vec![0u8; l2_size];
    let mut copies = [vec![0xA5u8; l3_size], vec![0x5Au8; l3_size]];
    for k in 0..l3_blocks {
        let copy = (k * 7 + 3) % 3 % 2;
        if copy == 1 {
            set(&mut l2, k);
        }
        copies[copy][k * BLOCK..(k + 1) * BLOCK].copy_from_slice(&plain[k * BLOCK..(k + 1) * BLOCK]);
    }
    // 레벨 2도 블록마다 사본을 번갈아, 레벨 1은 둘째 사본을 쓴다
    let mut l1 = vec![0u8; l1_size];
    let mut l2_copies = [vec![0x11u8; l2_size], vec![0x22u8; l2_size]];
    for k in 0..l2_size.div_ceil(l2_block) {
        let copy = k % 2;
        if copy == 1 {
            set(&mut l1, k);
        }
        let end = ((k + 1) * l2_block).min(l2_size);
        l2_copies[copy][k * l2_block..end].copy_from_slice(&l2[k * l2_block..end]);
    }
    let (l1_off, l2_off) = (0usize, 2 * l1_size);
    let l3_off = (l2_off + 2 * l2_size).div_ceil(BLOCK) * BLOCK;
    let mut area = vec![0u8; l3_off + 2 * l3_size];
    area[l1_off..l1_off + l1_size].fill(0x33); // 첫째 사본은 쓰지 않는다
    area[l1_off + l1_size..l1_off + 2 * l1_size].copy_from_slice(&l1);
    area[l2_off..l2_off + l2_size].copy_from_slice(&l2_copies[0]);
    area[l2_off + l2_size..l2_off + 2 * l2_size].copy_from_slice(&l2_copies[1]);
    area[l3_off..l3_off + l3_size].copy_from_slice(&copies[0]);
    area[l3_off + l3_size..].copy_from_slice(&copies[1]);
    // 분할 표(DIFI + IVFC + DPFS)
    let mut difi = vec![0u8; 0x44 + 0x78 + 0x50];
    difi[..4].copy_from_slice(b"DIFI");
    put32(&mut difi, 4, 0x10000);
    put64(&mut difi, 8, 0x44);
    put64(&mut difi, 0x10, 0x78);
    put64(&mut difi, 0x18, 0xBC);
    put64(&mut difi, 0x20, 0x50);
    put64(&mut difi, 0x28, 0x10C);
    difi[0x39] = 1;
    difi[0x44..0x48].copy_from_slice(b"IVFC");
    put32(&mut difi, 0x48, 0x20000);
    put64(&mut difi, 0x44 + 0x10 + 3 * 0x18, lead as u64);
    put64(&mut difi, 0x44 + 0x10 + 3 * 0x18 + 8, inner.len() as u64);
    put32(&mut difi, 0x44 + 0x10 + 3 * 0x18 + 16, 9);
    difi[0xBC..0xC0].copy_from_slice(b"DPFS");
    put32(&mut difi, 0xC0, 0x10000);
    for (i, (offset, size, log)) in [(l1_off, l1_size, 0u32), (l2_off, l2_size, 7), (l3_off, l3_size, 9)].into_iter().enumerate() {
        put64(&mut difi, 0xBC + 8 + i * 0x18, offset as u64);
        put64(&mut difi, 0xBC + 16 + i * 0x18, size as u64);
        put32(&mut difi, 0xBC + 24 + i * 0x18, log);
    }
    let base = 0x800usize;
    let mut out = vec![0u8; base + area.len()];
    out[0x100..0x104].copy_from_slice(b"DIFF");
    put32(&mut out, 0x104, 0x30000);
    put64(&mut out, 0x108, 0x200); // 쓰지 않는 표(0으로 둔다)
    put64(&mut out, 0x110, 0x430);
    put64(&mut out, 0x118, difi.len() as u64);
    put64(&mut out, 0x120, base as u64);
    put64(&mut out, 0x128, area.len() as u64);
    out[0x134..0x154].copy_from_slice(&sha256(&difi));
    out[0x430..0x430 + difi.len()].copy_from_slice(&difi);
    out[base..].copy_from_slice(&area);
    out
}
