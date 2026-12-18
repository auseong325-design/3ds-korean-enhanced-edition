//! 차이 팩(`*.k3k`, "K3EEPAK3"): 설치된 타이틀의 내용과 팩에 든 새 데이터로 목표 CIA를 본체에서 다시 만든다.
//!
//! 설치본 또는 검증한 평문 CIA의 RomFS를 원본으로 쓴다. CIA가 암호화돼 있든
//! 복호화돼 있든, 어디서 났든 본체에 설치만 되면 같은 원본이 된다. 만든 결과는 파일 전체 SHA-256이 팩에 적힌 값과
//! 같을 때만 쓴다. 원본 표가 빈 팩은 새 데이터만으로 만든다(광장의 정발 복원 팩, docs/TESTING.md T109).
//!
//! 형식(리틀 엔디언): 머리 0x80 → 원본 표(0x18씩) → 표본 표(0x30씩) → 지시 표(0x10씩) → 새 데이터.
//! 만드는 쪽은 scripts/build_pack.py다.

use std::fs::File;
use std::io::{BufReader, BufWriter, Read, Write};

use super::pkg::Media;
use super::sha256::{sha256, Sha256, StreamHash};
use super::util;
use super::{check_cancel, Fail, Report, Res};
use crate::fail;
use crate::plat::{ContentReader, Plat};

pub const MAGIC: &[u8; 8] = b"K3EEPAK3";
pub const HEAD: usize = 0x80;
pub const BLOCK_MAX: usize = 0x40000;
pub const TARGET: u16 = 0xFFFF;
/// 지시 표는 통째로 메모리에 올린다(지시 하나 16바이트 → 많아야 4MiB). 구형 본체의 메모리를 넘지 않게 묶는다
pub const MAX_OPS: usize = 262_144;

pub const OP_COPY: u8 = 0;
pub const OP_DEFLATE: u8 = 1;
pub const OP_ZERO: u8 = 2;
pub const OP_STORED: u8 = 3;

// 작은 지시마다 검사 스레드를 깨우지 않고 SD에 내보내는 덩어리 순서대로 검사한다.
struct CheckedOutput<'a> {
    file: File,
    hash: &'a mut StreamHash,
}

impl Write for CheckedOutput<'_> {
    fn write(&mut self, data: &[u8]) -> std::io::Result<usize> {
        self.hash.update(data);
        self.file.write_all(data)?;
        Ok(data.len())
    }
    fn flush(&mut self) -> std::io::Result<()> { self.file.flush() }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Source {
    pub tid: u64,
    pub version: u16,
    pub index: u16,
    pub media: Media,
    /// 이 원본에서 읽는 가장 뒤 위치
    pub need: u64,
}

/// 원본(또는 목표)이 맞는지 가리는 표본: 그 콘텐츠의 RomFS `offset`부터 `length` 바이트의 SHA-256.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Probe {
    /// 원본 번호. `TARGET`이면 목표 타이틀의 식별 표본이다
    pub source: u16,
    pub index: u16,
    pub length: u32,
    pub offset: u64,
    pub sha: [u8; 32],
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Op {
    pub kind: u8,
    pub source: u16,
    pub length: u32,
    pub arg: u64,
}

#[derive(Clone, Debug)]
pub struct Pack {
    pub path: String,
    pub tid: u64,
    pub version: u16,
    pub media: Media,
    pub output_size: u64,
    pub output_sha: [u8; 32],
    pub literal_size: u64,
    /// 되돌릴 때 설치할 정발 버전
    pub official: Option<u16>,
    /// 되돌리기용 팩: 목표가 정발판 자신이다(팩만으로, 또는 예전 팩이면 설치된 정발판에서 정발 CIA를 다시 만든다)
    pub undo: bool,
    pub sources: Vec<Source>,
    pub probes: Vec<Probe>,
    pub ops: Vec<Op>,
}

fn u16_at(d: &[u8], at: usize) -> u16 {
    u16::from_le_bytes([d[at], d[at + 1]])
}

fn u32_at(d: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(d[at..at + 4].try_into().unwrap())
}

fn u64_at(d: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(d[at..at + 8].try_into().unwrap())
}

fn media_of(byte: u8) -> Option<Media> {
    match byte {
        b'N' => Some(Media::Nand),
        b'S' => Some(Media::Sd),
        _ => None,
    }
}

impl Pack {
    /// 머리와 표만 읽는다(새 데이터는 읽지 않는다).
    pub fn open(path: &str) -> Res<Pack> {
        let bad = || Fail::Msg(format!("팩 파일을 읽을 수 없습니다(손상됐거나 다른 형식): {path}"));
        let mut file = File::open(path).map_err(|e| Fail::Msg(format!("팩 파일을 열 수 없습니다: {path} ({e})")))?;
        let size = file.metadata().map(|m| m.len()).unwrap_or(0);
        let mut head = [0u8; HEAD];
        if !matches!(util::read_full(&mut file, &mut head), Ok(HEAD)) || &head[..8] != MAGIC {
            return Err(bad());
        }
        let (sources, probes, ops) = (usize::from(u16_at(&head, 0x12)), u32_at(&head, 0x14) as usize, u32_at(&head, 0x18) as usize);
        let literal_size = u64_at(&head, 0x28);
        // 구형·New 모두 usize가 32비트다. 손상된 표 길이는 계산하기 전에 거른다.
        if sources > 4096 || probes > 65536 || ops > MAX_OPS {
            return Err(bad());
        }
        let table = sources * 0x18 + probes * 0x30 + ops * 0x10;
        if literal_size.checked_add((HEAD + table) as u64) != Some(size) {
            return Err(bad());
        }
        let mut data = Vec::new();
        data.try_reserve_exact(table).map_err(|_| Fail::Msg("메모리가 모자랍니다".into()))?;
        data.resize(table, 0);
        if !matches!(util::read_full(&mut file, &mut data), Ok(n) if n == table) {
            return Err(bad());
        }
        let mut hash = Sha256::new();
        hash.update(&head[..0x50]);
        hash.update(&[0u8; 32]);
        hash.update(&head[0x70..]);
        hash.update(&data);
        if hash.finish() != head[0x50..0x70] {
            return Err(bad());
        }
        let mut pack = Pack {
            path: path.to_string(),
            tid: u64_at(&head, 8),
            version: u16_at(&head, 0x10),
            media: media_of(head[0x1C]).ok_or_else(bad)?,
            output_size: u64_at(&head, 0x20),
            output_sha: head[0x30..0x50].try_into().unwrap(),
            literal_size,
            official: Some(u16_at(&head, 0x70)).filter(|_| head[0x72] == 1),
            undo: head[0x73] == 1,
            sources: Vec::with_capacity(sources),
            probes: Vec::with_capacity(probes),
            ops: Vec::with_capacity(ops),
        };
        let mut at = 0;
        for _ in 0..sources {
            let d = &data[at..at + 0x18];
            pack.sources.push(Source { tid: u64_at(d, 0), version: u16_at(d, 8), index: u16_at(d, 10), media: media_of(d[12]).ok_or_else(bad)?, need: u64_at(d, 16) });
            at += 0x18;
        }
        for _ in 0..probes {
            let d = &data[at..at + 0x30];
            let probe = Probe { source: u16_at(d, 0), index: u16_at(d, 2), length: u32_at(d, 4), offset: u64_at(d, 8), sha: d[16..48].try_into().unwrap() };
            if (probe.source != TARGET && usize::from(probe.source) >= sources) || probe.length as usize > BLOCK_MAX {
                return Err(bad());
            }
            pack.probes.push(probe);
            at += 0x30;
        }
        let (mut output, mut literal) = (0u64, 0u64);
        for _ in 0..ops {
            let d = &data[at..at + 0x10];
            let op = Op { kind: d[0], source: u16_at(d, 2), length: u32_at(d, 4), arg: u64_at(d, 8) };
            let ok = match op.kind {
                OP_COPY => pack.sources.get(usize::from(op.source))
                    .is_some_and(|s| op.arg.checked_add(u64::from(op.length)).is_some_and(|end| end <= s.need)),
                OP_DEFLATE => op.length as usize <= BLOCK_MAX && op.arg <= 2 * BLOCK_MAX as u64,
                OP_ZERO => true,
                OP_STORED => op.length as usize <= BLOCK_MAX,
                _ => false,
            };
            if !ok {
                return Err(bad());
            }
            output += u64::from(op.length);
            literal += match op.kind {
                OP_DEFLATE => op.arg,
                OP_STORED => u64::from(op.length),
                _ => 0,
            };
            pack.ops.push(op);
            at += 0x10;
        }
        if output != pack.output_size || literal != literal_size {
            return Err(bad());
        }
        Ok(pack)
    }

    /// 표본으로 설치된 콘텐츠가 기대한 것인지 본다. `source`가 `TARGET`이면 목표 타이틀을 본다.
    /// 표본이 하나도 없으면 None(가릴 수 없음).
    pub fn probes_match(&self, plat: &mut dyn Plat, source: u16) -> Option<bool> {
        let (media, tid) = if source == TARGET { (self.media, self.tid) } else { (self.sources[usize::from(source)].media, self.sources[usize::from(source)].tid) };
        self.check_probes(source, |index| plat.content_open(media, tid, index))
    }

    /// 이름과 버전이 같은 부분 CIA가 여럿이어도 팩에서 읽을 모든 콘텐츠가 한 파일에 있어야 한다.
    pub(super) fn cia_source_matches(&self, info: &super::cia::CiaInfo) -> bool {
        self.sources.iter().enumerate().filter(|(_, s)| s.tid == info.tid && s.version == info.version).all(|(i, s)| {
            let Ok(mut reader) = super::cia_resource::content(info, s) else { return false };
            let mut buffer = Vec::new();
            self.probes.iter().filter(|p| p.source == i as u16).all(|probe| {
                probe.index == s.index && probe.matches(&mut *reader, &mut buffer)
            })
        })
    }

    fn check_probes(&self, source: u16, mut open: impl FnMut(u16) -> Res<Box<dyn ContentReader>>) -> Option<bool> {
        let mut any = false;
        let mut buffer = Vec::new();
        let mut current = None;
        for probe in self.probes.iter().filter(|p| p.source == source) {
            any = true;
            if !matches!(current, Some((i, _)) if i == probe.index) {
                let Ok(reader) = open(probe.index) else { return Some(false) };
                current = Some((probe.index, reader));
            }
            if !probe.matches(&mut *current.as_mut()?.1, &mut buffer) {
                return Some(false);
            }
        }
        any.then_some(true)
    }

    /// 원본을 읽지 않고 팩에 든 데이터만으로 만든다(RC7부터의 정발 복원 팩). 설치본을 열 수 없는 본체에서도 만들 수 있다.
    pub fn self_contained(&self) -> bool {
        self.sources.is_empty()
    }

    /// 설치된 목표 타이틀을 읽을 수 있는데 내용이 목표 표본과 다른가.
    /// 열리지 않거나 읽히지 않는 콘텐츠는 가릴 수 없으므로 다르다고 치지 않는다(실기 FS는 설치본을 D9004676으로 거부한다).
    pub fn target_differs(&self, plat: &mut dyn Plat) -> bool {
        let mut buffer = Vec::new();
        let mut current: Option<(u16, Option<Box<dyn ContentReader>>)> = None;
        for probe in self.probes.iter().filter(|p| p.source == TARGET) {
            if !matches!(current, Some((index, _)) if index == probe.index) {
                current = Some((probe.index, plat.content_open(self.media, self.tid, probe.index).ok()));
            }
            let Some((_, Some(reader))) = current.as_mut() else { continue };
            buffer.resize(probe.length as usize, 0);
            match reader.read_at(probe.offset, &mut buffer) {
                Ok(n) if n == buffer.len() && sha256(&buffer) == probe.sha => {}
                Ok(_) => return true,
                Err(_) => {}
            }
        }
        false
    }

    /// 원본 `source`가 설치돼 있고 표본이 맞는가.
    pub fn source_ready(&self, plat: &mut dyn Plat, source: usize) -> bool {
        let s = &self.sources[source];
        plat.title_version(s.media, s.tid) == Some(s.version) && self.probes_match(plat, source as u16) != Some(false)
    }

    /// 목표 CIA를 `out`에 만든다. 끝까지 쓰고 전체 해시가 맞을 때만 `out`이 생긴다.
    pub fn build(&self, plat: &mut dyn Plat, out: &str, report: &dyn Report) -> Res<()> {
        self.build_from(out, report, &mut |s| plat.content_open(s.media, s.tid, s.index))
    }

    pub fn build_from(&self, out: &str, report: &dyn Report, open: &mut dyn FnMut(&Source) -> Res<Box<dyn ContentReader>>) -> Res<()> {
        let part = format!("{out}.part");
        util::mkdirs_for(out)?;
        let result = self.write(&part, report, open);
        if let Err(e) = result {
            let _ = std::fs::remove_file(&part);
            return Err(e);
        }
        if util::exists(out) {
            util::remove_file(out)?;
        }
        util::cut_point();
        util::rename(&part, out).map_err(|e| Fail::Msg(format!("만든 파일을 제자리에 놓지 못했습니다: {out} ({e})")))
    }

    fn write(&self, part: &str, report: &dyn Report, open: &mut dyn FnMut(&Source) -> Res<Box<dyn ContentReader>>) -> Res<()> {
        let mut pack = File::open(&self.path).map_err(|e| Fail::Msg(format!("팩 파일을 열 수 없습니다: {} ({e})", self.path)))?;
        let table = (HEAD + self.sources.len() * 0x18 + self.probes.len() * 0x30 + self.ops.len() * 0x10) as u64;
        std::io::Seek::seek(&mut pack, std::io::SeekFrom::Start(table)).map_err(|_| Fail::Msg("팩 파일을 읽지 못했습니다".into()))?;
        let mut pack = BufReader::with_capacity(65536, pack);
        let output = File::create(part).map_err(|e| Fail::Msg(format!("파일을 만들 수 없습니다: {part} ({e})")))?;
        if util::fault() {
            fail!("파일을 쓰지 못했습니다(SD 카드 용량·상태 확인): {part} (시험)");
        }
        let mut hash = StreamHash::new(self.output_size);
        let mut output = BufWriter::with_capacity(512 << 10, CheckedOutput { file: output, hash: &mut hash });
        let mut readers: Vec<Option<Box<dyn ContentReader>>> = (0..self.sources.len()).map(|_| None).collect();
        let mut buffer = util::cia_buffer(self.output_size)?;
        buffer.resize(buffer.len().max(BLOCK_MAX), 0);
        let mut packed = vec![0u8; 2 * BLOCK_MAX];
        let mut done = 0u64;
        let short = |what: &str| Fail::Msg(format!("{what}(SD 카드 용량·상태 확인)"));
        for op in &self.ops {
            let mut left = op.length as usize;
            match op.kind {
                OP_COPY => {
                    let index = usize::from(op.source);
                    if readers[index].is_none() {
                        readers[index] = Some(open(&self.sources[index])?);
                    }
                    let reader = readers[index].as_mut().unwrap();
                    let mut offset = op.arg;
                    while left > 0 {
                        check_cancel(report)?;
                        let want = left.min(buffer.len());
                        if !matches!(reader.read_at(offset, &mut buffer[..want]), Ok(n) if n == want) {
                            fail!("설치된 원본을 읽지 못했습니다(타이틀 {:016X}, 콘텐츠 {})", self.sources[index].tid, self.sources[index].index);
                        }
                        output.write_all(&buffer[..want]).map_err(|_| short("만드는 파일을 쓰지 못했습니다"))?;
                        offset += want as u64;
                        left -= want;
                        done += want as u64;
                        report.progress(done, self.output_size);
                    }
                }
                OP_ZERO => {
                    let want = buffer.len();
                    buffer[..want.min(left)].fill(0);
                    while left > 0 {
                        check_cancel(report)?;
                        let now = left.min(want);
                        output.write_all(&buffer[..now]).map_err(|_| short("만드는 파일을 쓰지 못했습니다"))?;
                        left -= now;
                        done += now as u64;
                        report.progress(done, self.output_size);
                    }
                }
                _ => {
                    check_cancel(report)?;
                    let stored = if op.kind == OP_STORED { left } else { op.arg as usize };
                    let input = if op.kind == OP_STORED { &mut buffer[..stored] } else { &mut packed[..stored] };
                    if !matches!(pack.read_exact(input), Ok(())) {
                        fail!("팩 파일을 읽지 못했습니다(파일이 잘렸거나 SD 카드 오류)");
                    }
                    if op.kind == OP_DEFLATE {
                        let unpacked = miniz_oxide::inflate::decompress_slice_iter_to_slice(&mut buffer[..left], std::iter::once(&packed[..stored]), true, false);
                        if unpacked != Ok(left) {
                            fail!("팩 파일이 손상됐습니다(압축 블록)");
                        }
                    }
                    output.write_all(&buffer[..left]).map_err(|_| short("만드는 파일을 쓰지 못했습니다"))?;
                    done += left as u64;
                    report.progress(done, self.output_size);
                }
            }
        }
        output.flush().map_err(|_| short("만드는 파일을 쓰지 못했습니다"))?;
        drop(output);
        if hash.finish() != self.output_sha {
            fail!("만든 파일이 기대한 것과 다릅니다. 설치된 원본이 팩이 가리키는 정발 버전과 같은지 확인하십시오");
        }
        Ok(())
    }
}

impl Probe {
    fn matches(&self, reader: &mut dyn ContentReader, buffer: &mut Vec<u8>) -> bool {
        buffer.resize(self.length as usize, 0);
        matches!(reader.read_at(self.offset, buffer), Ok(n) if n == buffer.len()) && sha256(buffer) == self.sha
    }
}

/// SD의 `k3ee/packs`에서 읽을 수 있는 팩을 모두 연다.
pub fn list(sd: &str) -> Vec<Pack> {
    let dir = util::join(sd, "k3ee/packs");
    let mut out = Vec::new();
    for entry in util::list_dir(&dir).unwrap_or_default() {
        if !entry.is_dir && entry.name.len() > 4 && entry.name.as_bytes()[entry.name.len() - 4..].eq_ignore_ascii_case(b".k3k") {
            if let Ok(pack) = Pack::open(&util::join(&dir, &entry.name)) {
                out.push(pack);
            }
        }
    }
    // 같은 목표의 팩이 둘이면(이전 묶음의 팩이 다른 이름으로 남은 SD) 설치된 목표 타이틀을 읽지 않는 팩을 먼저 쓴다(T109).
    out.sort_by_key(|p| p.sources.iter().any(|s| s.tid == p.tid));
    out
}

/// 팩 파일을 쓴다(PC 도구와 같은 형식). 시험과 PC 쪽 대조에 쓴다. `literals`는 지시 순서대로 이어 붙인 새 데이터다.
pub fn encode(tid: u64, version: u16, media: Media, official: Option<u16>, undo: bool, output: &[u8], sources: &[Source], probes: &[Probe], ops: &[Op], literals: &[u8]) -> Vec<u8> {
    let mut head = vec![0u8; HEAD];
    head[..8].copy_from_slice(MAGIC);
    head[8..16].copy_from_slice(&tid.to_le_bytes());
    head[0x10..0x12].copy_from_slice(&version.to_le_bytes());
    head[0x12..0x14].copy_from_slice(&(sources.len() as u16).to_le_bytes());
    head[0x14..0x18].copy_from_slice(&(probes.len() as u32).to_le_bytes());
    head[0x18..0x1C].copy_from_slice(&(ops.len() as u32).to_le_bytes());
    head[0x1C] = if media == Media::Nand { b'N' } else { b'S' };
    head[0x20..0x28].copy_from_slice(&(output.len() as u64).to_le_bytes());
    head[0x28..0x30].copy_from_slice(&(literals.len() as u64).to_le_bytes());
    head[0x30..0x50].copy_from_slice(&sha256(output));
    if let Some(version) = official {
        head[0x70..0x72].copy_from_slice(&version.to_le_bytes());
        head[0x72] = 1;
    }
    head[0x73] = u8::from(undo);
    let mut table = Vec::new();
    for s in sources {
        table.extend_from_slice(&s.tid.to_le_bytes());
        table.extend_from_slice(&s.version.to_le_bytes());
        table.extend_from_slice(&s.index.to_le_bytes());
        table.extend_from_slice(&[if s.media == Media::Nand { b'N' } else { b'S' }, 0, 0, 0]);
        table.extend_from_slice(&s.need.to_le_bytes());
    }
    for p in probes {
        table.extend_from_slice(&p.source.to_le_bytes());
        table.extend_from_slice(&p.index.to_le_bytes());
        table.extend_from_slice(&p.length.to_le_bytes());
        table.extend_from_slice(&p.offset.to_le_bytes());
        table.extend_from_slice(&p.sha);
    }
    for op in ops {
        table.extend_from_slice(&[op.kind, 0]);
        table.extend_from_slice(&op.source.to_le_bytes());
        table.extend_from_slice(&op.length.to_le_bytes());
        table.extend_from_slice(&op.arg.to_le_bytes());
    }
    let mut hash = Sha256::new();
    hash.update(&head);
    hash.update(&table);
    let digest = hash.finish();
    head[0x50..0x70].copy_from_slice(&digest);
    [head, table, literals.to_vec()].concat()
}
