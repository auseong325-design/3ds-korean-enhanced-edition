//! 설치본의 자료를 열 수 없을 때 평문 CIA의 RomFS에서 한 파일만 읽는다.
//! CIA를 설치하지 않는다. 원본 콘텐츠는 TMD와, 완성 파일은 배포 팩의 SHA-256과 대조한다.
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};

use super::{check_cancel, cia, pack::Source, Fail, Report, Res};
use crate::fail;
use crate::plat::ContentReader;

struct Region {
    file: File,
    start: u64,
    size: u64,
    cache: Vec<u8>,
    cached: u64,
}

impl ContentReader for Region {
    fn read_at(&mut self, offset: u64, buf: &mut [u8]) -> Res<usize> {
        let n = self.size.saturating_sub(offset).min(buf.len() as u64) as usize;
        if n == 0 { return Ok(0); }
        // 작은 SARC 멤버가 이웃한 경우 매번 SD에 seek하지 않는다.
        if offset >= self.cached && offset + n as u64 <= self.cached + self.cache.len() as u64 {
            let at = (offset - self.cached) as usize;
            buf[..n].copy_from_slice(&self.cache[at..at+n]);
        } else {
            let small = n < 8192;
            let dst = if small {
                self.cache.resize((self.size - offset).min(65536) as usize, 0);
                self.cached = offset;
                &mut self.cache[..]
            } else { &mut buf[..n] };
            if let Err(e) = self.file.seek(SeekFrom::Start(self.start + offset)).and_then(|_| self.file.read_exact(dst)) {
                self.cache.clear();
                return Err(Fail::Msg(format!("원본 CIA를 읽지 못했습니다: {e}")));
            }
            if small { buf[..n].copy_from_slice(&self.cache[..n]); }
        }
        Ok(n)
    }
}

fn word(b: &[u8], n: usize) -> u64 {
    u32::from_le_bytes(b[n..n + 4].try_into().unwrap()).into()
}

impl Region {
    fn read(&mut self, pos: u64, buf: &mut [u8]) -> Option<()> {
        (self.read_at(pos, buf).ok()? == buf.len()).then_some(())
    }

    // 형제 연결을 무한히 따라가지 않도록 한 단계에서 찾는 항목 수를 제한한다.
    fn locate(mut self, path: &str) -> Option<Self> {
        let mut h = [0; 40];
        self.read(0, &mut h)?;
        if word(&h, 0) != 40 { return None; }
        let mut parent = 0;
        let mut parts = path.split('/').peekable();
        while let Some(part) = parts.next() {
            let last = parts.peek().is_none();
            let (table, width) = if last { (28, 32) } else { (12, 24) };
            let mut dir = [0; 24];
            self.read(word(&h, 12) + parent, &mut dir)?;
            let mut at = word(&dir, if last { 12 } else { 8 });
            let mut entry = [0; 32];
            let mut name = [0; 512];
            let mut left = 4096;
            loop {
                if left == 0 || at + width as u64 > word(&h, table + 4) { return None; }
                left -= 1;
                let pos = word(&h, table) + at;
                self.read(pos, &mut entry[..width])?;
                let len = word(&entry, width - 4) as usize;
                if word(&entry, 0) != parent || len > name.len() || at + (width + len) as u64 > word(&h, table + 4) { return None; }
                self.read(pos + width as u64, &mut name[..len])?;
                if part.encode_utf16().flat_map(u16::to_le_bytes).eq(name[..len].iter().copied()) { break; }
                at = word(&entry, 4);
            }
            if last {
                let off = u64::from_le_bytes(entry[8..16].try_into().ok()?).checked_add(word(&h, 36))?;
                let size = u64::from_le_bytes(entry[16..24].try_into().ok()?);
                if off.checked_add(size)? > self.size { return None; }
                return Some(Self { file: self.file, start: self.start + off, size, cached: 0, cache: Vec::new() });
            }
            parent = at;
        }
        None
    }
}

fn region(info: &cia::CiaInfo, index: u16) -> Option<Region> {
    let mut file = File::open(&info.path).ok()?;
    let mut base = info.layout.content_off;
    for chunk in &info.chunks {
        if chunk.index == index {
            let (start, size) = cia::ncch_level3(&mut file, base, chunk.size)?;
            return Some(Region { file, start, size, cached: 0, cache: Vec::new() });
        }
        base += chunk.size;
    }
    None
}

pub(super) fn open(sd: &str, source: &Source, path: &str, report: &dyn Report) -> Res<Box<dyn ContentReader>> {
    let candidates = cia::scan(sd, report, true);
    check_cancel(report)?;
    for info in candidates.iter().filter(|c| c.tid == source.tid && c.version == source.version && !c.encrypted) {
        check_cancel(report)?;
        let Some(reader) = region(info, 0).and_then(|r| r.locate(path)).filter(|r| r.size >= source.need) else { continue };
        report.step("SD의 원본 CIA를 확인하는 중");
        cia::verify_file(info, None, None, report)?;
        report.log(&format!("자료 원본: SD의 CIA v{} (설치하지 않음)", info.version));
        return Ok(Box::new(reader));
    }
    fail!("설치된 자료를 열 수 없습니다. SD의 cias/k3ee-resources 폴더에 복호화된 원본 업데이트 CIA(v{})를 넣어 주세요.", source.version);
}

pub(super) fn content(info: &cia::CiaInfo, source: &Source) -> Res<Box<dyn ContentReader>> {
    if !info.encrypted && info.tid == source.tid && info.version == source.version {
        if let Some(r) = region(info, source.index).filter(|r| r.size >= source.need) {
            return Ok(Box::new(r));
        }
    }
    fail!("복호화된 원본 CIA의 콘텐츠 {}번을 확인할 수 없습니다.", source.index);
}
