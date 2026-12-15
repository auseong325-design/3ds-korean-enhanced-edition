//! CIA 파일 읽기·검사·설치. 사용자가 SD에 둔 CIA는 이름이 아니라 TMD의 타이틀 ID·버전으로 찾는다.
//! 설치 창구는 여는 순간 있던 타이틀을 지우므로, 파일을 처음부터 끝까지 검사한 뒤에만 연다.

use std::fs::File;
use std::io::{Seek, SeekFrom};

use super::pkg::{Media, Pins};
use super::sha256::{sha256, StreamHash};
use super::ticket;
use super::tickets::{self, Mode};
use super::util::{self, join};
use super::{check_cancel, Fail, Report, Res};
use crate::fail;
use crate::plat::Plat;

const TICKET_SIZE: u64 = 0x350;
const CERT_CA: usize = 0x400;
const CERT_SMALL: usize = 0x300;
const CIA_HEADER: u32 = 0x2020;
const TMD_CHUNKS: usize = 0xB04;

pub fn align64(n: u64) -> u64 {
    (n + 63) & !63
}

fn be16(p: &[u8]) -> u16 {
    u16::from_be_bytes([p[0], p[1]])
}

fn be64(p: &[u8]) -> u64 {
    u64::from_be_bytes(p[..8].try_into().unwrap())
}

fn le32(p: &[u8]) -> u32 {
    u32::from_le_bytes(p[..4].try_into().unwrap())
}

#[derive(Clone, Copy, Debug, Default)]
pub struct Layout {
    pub cert_off: u64,
    pub cert_len: u64,
    pub tik_off: u64,
    pub tik_len: u64,
    pub tmd_off: u64,
    pub tmd_len: u64,
    pub content_off: u64,
    pub content_len: u64,
}

#[derive(Clone, Debug)]
pub struct Chunk {
    pub index: u16,
    pub kind: u16,
    pub size: u64,
    pub sha: [u8; 32],
}

#[derive(Clone, Debug)]
pub struct CiaInfo {
    pub path: String,
    pub tid: u64,
    pub version: u16,
    pub size: u64,
    /// 콘텐츠가 타이틀 키로 암호화돼 있다(이 도구는 내용을 확인하지 못하고 본체의 설치 창구가 풀어 설치한다)
    pub encrypted: bool,
    pub layout: Layout,
    /// CIA에 든 티켓의 ID(티켓을 읽을 수 없으면 None)
    pub ticket_id: Option<u64>,
    /// 이 CIA에 실제로 담긴 콘텐츠(TMD 순서)
    pub chunks: Vec<Chunk>,
}

fn read_at(file: &mut File, offset: u64, out: &mut [u8]) -> bool {
    file.seek(SeekFrom::Start(offset)).is_ok() && matches!(util::read_full(file, out), Ok(n) if n == out.len())
}

/// 평문 NCCH 콘텐츠 안 RomFS 레벨 3의 위치와 크기.
pub fn ncch_level3(file: &mut File, base: u64, size: u64) -> Option<(u64, u64)> {
    let mut head = [0; 0x200];
    if size < 0x200 || !read_at(file, base, &mut head) || &head[0x100..0x104] != b"NCCH" {
        return None;
    }
    let romfs = u64::from(le32(&head[0x1B0..])) * 0x200;
    let length = u64::from(le32(&head[0x1B4..])) * 0x200;
    let mut ivfc = [0; 0x60];
    if length < 0x60 || romfs + length > size || !read_at(file, base + romfs, &mut ivfc) || &ivfc[..4] != b"IVFC" {
        return None;
    }
    let block = 1u64.checked_shl(le32(&ivfc[0x4C..])).filter(|&n| n <= 1 << 20)?;
    let start = (0x60 + u64::from(le32(&ivfc[8..]))).div_ceil(block) * block;
    let level3 = u64::from_le_bytes(ivfc[0x44..0x4C].try_into().ok()?);
    (level3 <= length.checked_sub(start)?).then_some((base + romfs + start, level3))
}

fn layout(file: &mut File, path: &str) -> Res<Layout> {
    let mut head = [0u8; 0x20];
    if !read_at(file, 0, &mut head) || le32(&head) != CIA_HEADER {
        fail!("CIA 파일이 아닙니다: {path}");
    }
    let (cert_len, tik_len, tmd_len) = (u64::from(le32(&head[8..])), u64::from(le32(&head[12..])), u64::from(le32(&head[16..])));
    let content_len = u64::from(le32(&head[24..])) | u64::from(le32(&head[28..])) << 32;
    if cert_len > 0x4000 || tik_len > 0x4000 || tmd_len < TMD_CHUNKS as u64 || tmd_len > 0x10_0000 {
        fail!("CIA 머리가 이상합니다: {path}");
    }
    let cert_off = align64(u64::from(CIA_HEADER));
    let tik_off = cert_off + align64(cert_len);
    let tmd_off = tik_off + align64(tik_len);
    Ok(Layout { cert_off, cert_len, tik_off, tik_len, tmd_off, tmd_len, content_off: tmd_off + align64(tmd_len), content_len })
}

/// TMD의 콘텐츠 기록 가운데 CIA 머리의 비트맵에 담겼다고 적힌 것만 돌려준다.
pub fn tmd_chunks(tmd: &[u8], bitmap: &[u8]) -> Option<Vec<Chunk>> {
    if tmd.len() < TMD_CHUNKS || le32(tmd) != 0x0400_0100 {
        return None;
    }
    let count = usize::from(be16(&tmd[0x1DE..]));
    if TMD_CHUNKS + 0x30 * count > tmd.len() {
        return None;
    }
    let mut out = Vec::new();
    let mut seen = std::collections::BTreeSet::new();
    for i in 0..count {
        let c = &tmd[TMD_CHUNKS + 0x30 * i..TMD_CHUNKS + 0x30 * (i + 1)];
        let index = be16(&c[4..]);
        if !seen.insert(index) { return None; }
        let present = bitmap.get(usize::from(index) / 8).is_some_and(|byte| byte & (0x80 >> (index % 8)) != 0);
        if present {
            out.push(Chunk { index, kind: be16(&c[6..]), size: be64(&c[8..]), sha: c[0x10..0x30].try_into().unwrap() });
        }
    }
    Some(out)
}

/// CIA의 머리와 TMD만 읽어 어떤 타이틀·버전인지 본다.
pub fn probe(path: &str) -> Res<CiaInfo> {
    let mut file = File::open(path).map_err(|e| Fail::Msg(format!("파일을 열 수 없습니다: {path} ({e})")))?;
    let size = file.metadata().map(|m| m.len()).unwrap_or(0);
    let lay = layout(&mut file, path)?;
    let mut bitmap = vec![0u8; 0x2000];
    let mut tmd = vec![0u8; lay.tmd_len as usize];
    let mut tik = vec![0u8; lay.tik_len as usize];
    if !read_at(&mut file, 0x20, &mut bitmap) || !read_at(&mut file, lay.tmd_off, &mut tmd) || !read_at(&mut file, lay.tik_off, &mut tik) {
        fail!("CIA 파일이 잘렸습니다: {path}");
    }
    let Some(chunks) = tmd_chunks(&tmd, &bitmap) else {
        fail!("CIA의 TMD 형식이 예상과 다릅니다: {path}");
    };
    if lay.content_off.checked_add(lay.content_len).is_none_or(|end| end > size)
        || chunks.iter().try_fold(0u64, |sum, c| sum.checked_add(c.size)) != Some(lay.content_len) {
        fail!("CIA 파일이 잘렸거나 콘텐츠 구성이 맞지 않습니다: {path}");
    }
    Ok(CiaInfo {
        path: path.to_string(),
        tid: be64(&tmd[0x18C..]),
        version: be16(&tmd[0x1DC..]),
        size,
        encrypted: chunks.iter().any(|c| c.kind & 1 != 0),
        layout: lay,
        ticket_id: ticket::parse(&tik).map(|head| head.id),
        chunks,
    })
}

/// SD에서 CIA를 찾는다: 뿌리, `cias`·`cia` 폴더(세 단계 아래까지), `k3ee` 폴더. 읽을 수 없는 파일은 건너뛴다.
pub fn scan_sd(sd: &str, report: &dyn Report) -> Vec<CiaInfo> {
    scan(sd, report, false)
}

pub(super) fn scan(sd: &str, report: &dyn Report, resources: bool) -> Vec<CiaInfo> {
    fn walk(dir: &str, depth: u32, out: &mut Vec<CiaInfo>, report: &dyn Report) {
        if out.len() >= 400 || report.cancelled() {
            return;
        }
        for entry in util::list_dir(dir).unwrap_or_default() {
            let path = join(dir, &entry.name);
            if entry.is_dir {
                let skip = matches!(entry.name.as_str(), "backup" | "save-backup" | "packs" | "work")
                    || entry.name.eq_ignore_ascii_case("k3ee-resources");
                if depth > 0 && !skip {
                    walk(&path, depth - 1, out, report);
                }
            } else if entry.name.len() > 4 && entry.name.as_bytes()[entry.name.len() - 4..].eq_ignore_ascii_case(b".cia") {
                report.step(&format!("SD의 CIA 확인: {}", entry.name));
                if let Ok(info) = probe(&path) {
                    out.push(info);
                }
            }
        }
    }
    let mut out = Vec::new();
    let root = format!("{}/", sd.trim_end_matches('/'));
    if resources {
        for folder in ["cias/k3ee-resources", "cia/k3ee-resources"] {
            walk(&join(sd, folder), 2, &mut out, report);
        }
    }
    walk(&root, 0, &mut out, report);
    for (folder, depth) in [("cias", 3), ("cia", 3), ("k3ee", 2)] {
        let dir = join(sd, folder);
        if util::is_dir(&dir) {
            walk(&dir, depth, &mut out, report);
        }
    }
    out
}

/// 타이틀·버전이 맞는 CIA를 고른다. 여럿이면 암호화되지 않은 것(내용을 미리 확인할 수 있다)을 먼저 쓴다.
pub fn pick<'a>(found: &'a [CiaInfo], tid: u64, versions: &[u16]) -> Option<&'a CiaInfo> {
    let mut best: Option<&CiaInfo> = None;
    for info in found.iter().filter(|c| c.tid == tid && (versions.is_empty() || versions.contains(&c.version))) {
        let better = match best {
            None => true,
            Some(old) => (old.encrypted && !info.encrypted) || (old.encrypted == info.encrypted && info.version > old.version),
        };
        if better {
            best = Some(info);
        }
    }
    best
}

struct Pump<'a> {
    file: File,
    buffer: Vec<u8>,
    done: u64,
    total: u64,
    report: &'a dyn Report,
}

impl Pump<'_> {
    /// 지금 위치부터 `size` 바이트를 읽어 `each`에 넘긴다.
    fn run(&mut self, mut size: u64, each: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<()> {
        while size > 0 {
            check_cancel(self.report)?;
            let want = size.min(self.buffer.len() as u64) as usize;
            match util::read_full(&mut self.file, &mut self.buffer[..want]) {
                Ok(got) if got == want => {}
                _ => fail!("CIA 파일을 읽지 못했습니다(파일이 잘렸거나 SD 카드 오류)"),
            }
            each(&self.buffer[..want])?;
            size -= want as u64;
            self.done += want as u64;
            self.report.progress(self.done, self.total);
        }
        Ok(())
    }
}

/// CIA 안의 티켓·TMD·인증서로 CDN 파일 형태(tmd+CP+CA, 티켓+XS+CA)를 다시 만들어 색인의 해시와 대조한다.
fn matches_cdn(file: &mut File, info: &CiaInfo, pins: &Pins) -> bool {
    let lay = &info.layout;
    if lay.cert_len != (CERT_CA + 2 * CERT_SMALL) as u64
        || lay.tik_len != TICKET_SIZE
        || u64::from(pins.cetk_size) != TICKET_SIZE + (CERT_SMALL + CERT_CA) as u64
        || lay.tmd_len + (CERT_SMALL + CERT_CA) as u64 != u64::from(pins.tmd_size)
        || info.chunks.len() != pins.contents.len()
    {
        return false;
    }
    let (mut chain, mut tmd, mut cetk) = (vec![0u8; lay.cert_len as usize], vec![0u8; lay.tmd_len as usize], vec![0u8; TICKET_SIZE as usize]);
    if !read_at(file, lay.cert_off, &mut chain) || !read_at(file, lay.tmd_off, &mut tmd) || !read_at(file, lay.tik_off, &mut cetk) {
        return false;
    }
    tmd.extend_from_slice(&chain[CERT_CA + CERT_SMALL..]); // CP
    tmd.extend_from_slice(&chain[..CERT_CA]); // CA
    cetk.extend_from_slice(&chain[CERT_CA..CERT_CA + CERT_SMALL]); // XS
    cetk.extend_from_slice(&chain[..CERT_CA]); // CA
    sha256(&tmd) == pins.tmd_sha && sha256(&cetk) == pins.cetk_sha
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Checked {
    /// 닌텐도 CDN 원본과 바이트까지 같다
    Cdn,
    /// 콘텐츠가 TMD에 적힌 해시와 같다(복호화된 CIA·직접 만든 CIA)
    Tmd,
    /// 암호화돼 있어 구성만 확인했다. 내용은 본체의 설치 창구가 풀면서 확인한다
    Structure,
}

/// 검사(읽기만). `whole`이 있으면 파일 전체 해시 하나로 모든 바이트를 확인한다(이 도구가 만든 CIA).
fn verify(pump: &mut Pump, info: &CiaInfo, pins: Option<&Pins>, whole: Option<&[u8; 32]>) -> Res<Checked> {
    let lay = info.layout;
    let cdn = pins.is_some_and(|p| matches_cdn(&mut pump.file, info, p));
    if pump.file.seek(SeekFrom::Start(0)).is_err() {
        fail!("CIA 파일을 읽지 못했습니다: {}", info.path);
    }
    if let Some(want) = whole {
        let mut all = StreamHash::new(info.size);
        pump.run(info.size, &mut |data| Ok(all.update(data)))?;
        if all.finish() != *want {
            fail!("CIA 파일이 손상됐습니다(알려진 빌드와 해시가 다름): {}", info.path);
        }
        return Ok(Checked::Tmd);
    }
    pump.run(lay.content_off, &mut |_| Ok(()))?;
    let mut checked = if cdn { Checked::Cdn } else { Checked::Tmd };
    for (i, chunk) in info.chunks.iter().enumerate() {
        let mut part = StreamHash::new(chunk.size);
        pump.run(chunk.size, &mut |data| Ok(part.update(data)))?;
        let got = part.finish();
        if cdn {
            let pin = &pins.unwrap().contents[i];
            if chunk.size != pin.size || got != pin.sha {
                fail!("CIA가 손상됐습니다(콘텐츠 {}이 닌텐도 원본과 다름): {}", chunk.index, info.path);
            }
        } else if chunk.kind & 1 != 0 {
            checked = Checked::Structure;
        } else if got != chunk.sha {
            fail!("CIA 파일이 손상됐습니다(콘텐츠 {}의 해시가 TMD와 다름): {}", chunk.index, info.path);
        }
    }
    pump.run(info.size - (lay.content_off + lay.content_len), &mut |_| Ok(()))?; // 메타
    Ok(checked)
}

/// 설치해도 되는지: 배터리와 빈 공간.
pub fn ready_to_install(plat: &mut dyn Plat, media: Media, bytes: u64) -> Res<()> {
    if plat.battery_low() {
        fail!("배터리가 얼마 남지 않았습니다. 충전기를 꽂은 뒤 다시 하십시오(설치 중 전원이 꺼지면 위험합니다)");
    }
    let margin: u64 = if media == Media::Nand { 2 << 20 } else { 16 << 20 };
    if let Some(free) = plat.free_space(media) {
        if free < bytes + margin {
            fail!("{}의 빈 공간이 모자랍니다(필요 {}, 남음 {})", media.name(), util::format_size(bytes + margin), util::format_size(free));
        }
    }
    Ok(())
}

/// CIA 파일을 검사만 한다.
pub fn verify_file(info: &CiaInfo, pins: Option<&Pins>, whole: Option<&[u8; 32]>, report: &dyn Report) -> Res<Checked> {
    let file = File::open(&info.path).map_err(|e| Fail::Msg(format!("파일을 열 수 없습니다: {} ({e})", info.path)))?;
    let mut pump = Pump { file, buffer: util::cia_buffer(info.size)?, done: 0, total: info.size, report };
    verify(&mut pump, info, pins, whole)
}

#[derive(Clone, Copy)]
pub struct InstallTarget {
    pub media: Media,
    pub previous: Option<u16>,
}

impl InstallTarget {
    pub fn check(self, plat: &mut dyn Plat, tid: u64) -> Res<()> {
        let have = plat.checked_title_version(self.media, tid)?;
        if have != self.previous || (have.is_some() && self.media == Media::Nand) {
            fail!("이미 있거나 설치할 타이틀의 상태가 바뀌었습니다({tid:016X}). 기존 타이틀을 보존하기 위해 설치를 멈췄습니다.");
        }
        Ok(())
    }
}

/// 오류의 앞 값은 창구를 연 뒤 AM이 CIA 쓰기나 확정을 거절했는지 나타낸다.
fn pump_install(plat: &mut dyn Plat, pump: &mut Pump, info: &CiaInfo, target: InstallTarget, whole: Option<&[u8; 32]>) -> Result<(), (bool, Fail)> {
    if pump.file.seek(SeekFrom::Start(0)).is_err() {
        return Err((false, Fail::Msg(format!("CIA 파일을 읽지 못했습니다: {}", info.path))));
    }
    plat.install_begin(target.media, info.tid, target.previous).map_err(|e| (false, e))?;
    let mut hash = whole.map(|_| StreamHash::new(info.size));
    let mut refused = false;
    let pumped = pump.run(info.size, &mut |data| {
        if let Some(h) = &mut hash { h.update(data); }
        plat.install_write(data).inspect_err(|_| refused = true)
    });
    if let Err(e) = pumped {
        plat.install_cancel();
        return Err((refused, e));
    }
    // 검사할 때와 설치할 때 읽은 바이트가 같아야 한다(SD 읽기 오류)
    if whole.copied() != hash.map(StreamHash::finish) {
        plat.install_cancel();
        return Err((false, Fail::Msg(format!("설치하는 동안 읽은 CIA가 검사 때와 다릅니다(SD 카드 상태 확인): {}", info.path))));
    }
    plat.install_finish().map_err(|e| (true, e))
}

fn marker(sd: &str, tid: u64) -> String {
    format!("{sd}/k3ee/installing/{tid:016X}.txt")
}

/// 이 타이틀의 설치가 끝을 보지 못하고 끊겼는가(설치 중 전원 꺼짐·강제 종료). 그런 타이틀은 본체에 있는 것처럼 보여도 설치된 것으로 치지 않는다.
pub fn interrupted(sd: &str, tid: u64) -> bool {
    util::exists(&marker(sd, tid))
}

pub fn clear_interrupted(sd: &str, tid: u64) -> Res<()> {
    let path = marker(sd, tid);
    util::remove_file(&path)?;
    util::prune_empty(util::parent(&path), &format!("{sd}/k3ee"));
    Ok(())
}

/// 설치된 버전. 설치가 끊긴 채 남은 타이틀은 없는 것으로 본다(다시 설치하게 된다).
pub fn settled_version(plat: &mut dyn Plat, sd: &str, media: Media, tid: u64) -> Option<u16> {
    plat.title_version(media, tid).filter(|_| !interrupted(sd, tid))
}

/// CIA 파일과 대상의 예상 상태를 확인한 뒤 설치한다.
///
/// 타이틀을 건드리기 직전에 SD에 표식(`k3ee/installing/<타이틀 ID>.txt`)을 두고 끝나면 지운다. 표식이 남아 있으면 그 설치는 끊긴 것이다.
///
/// 티켓: 그 타이틀에 이미 있는 티켓은 SD에 떠 두고 지우지 않는다(`tickets`). 지우는 것은 CIA에 든 티켓과 번호가 같은 한 장뿐이다.
/// 본체가 기존 티켓을 둔 채로는 설치를 받지 않으면, 사본이 모두 확인된 경우에만 잠시 빼고 설치한 뒤 다시 넣는다.
pub fn install_file(plat: &mut dyn Plat, sd: &str, info: &CiaInfo, target: InstallTarget, pins: Option<&Pins>, whole: Option<&[u8; 32]>, report: &dyn Report) -> Res<Checked> {
    ready_to_install(plat, target.media, info.size)?;
    let file = File::open(&info.path).map_err(|e| Fail::Msg(format!("파일을 열 수 없습니다: {} ({e})", info.path)))?;
    let mut pump = Pump { file, buffer: util::cia_buffer(info.size)?, done: 0, total: info.size * 2, report };
    let checked = verify(&mut pump, info, pins, whole)?;
    commit_install(plat, sd, info, target, whole, &mut pump, report)?;
    Ok(checked)
}

/// 같은 작업에서 검사한 파일만 사용한다. 경로를 다시 열지 않고 설치 중에도 SHA-256을 대조한다.
pub(crate) struct Prepared {
    file: File,
    info: CiaInfo,
    sha: [u8; 32],
}

impl Prepared {
    pub fn open(info: CiaInfo, sha: [u8; 32], report: &dyn Report) -> Res<Self> {
        let file = File::open(&info.path).map_err(|e| Fail::Msg(format!("파일을 열 수 없습니다: {} ({e})", info.path)))?;
        let mut pump = Pump { file, buffer: util::cia_buffer(info.size)?, done: 0, total: info.size, report };
        verify(&mut pump, &info, None, Some(&sha))?;
        Ok(Self { file: pump.file, info, sha })
    }

    pub fn info(&self) -> &CiaInfo { &self.info }

    pub fn install(self, plat: &mut dyn Plat, sd: &str, target: InstallTarget, report: &dyn Report) -> Res<()> {
        let Self { mut file, info, sha } = self;
        check_cancel(report)?;
        ready_to_install(plat, target.media, info.size)?;
        if file.metadata().map(|m| m.len()).ok() != Some(info.size)
            || file.seek(SeekFrom::Start(0)).is_err() {
            fail!("검사한 CIA를 다시 읽을 수 없습니다: {}", info.path);
        }
        let mut pump = Pump { file, buffer: util::cia_buffer(info.size)?, done: 0, total: info.size, report };
        commit_install(plat, sd, &info, target, Some(&sha), &mut pump, report)
    }
}

pub fn check_ticket(info: &CiaInfo, guard: &tickets::Guard) -> Res<()> {
    if guard.present.iter().any(|k| k.personal && Some(k.id) == info.ticket_id) {
        fail!("설치 파일의 티켓 번호가 이미 있는 구입 티켓과 같습니다. 구입 티켓을 보존하기 위해 설치를 시작하지 않았습니다.");
    }
    Ok(())
}

fn commit_install(plat: &mut dyn Plat, sd: &str, info: &CiaInfo, target: InstallTarget, whole: Option<&[u8; 32]>, pump: &mut Pump, report: &dyn Report) -> Res<()> {
    target.check(plat, info.tid)?;
    let guard = tickets::guard(sd, info.tid, plat, report)?;
    check_ticket(info, &guard)?;
    if let Some(id) = info.ticket_id {
        tickets::note_added(sd, info.tid, id)?;
    }
    ticket_room(plat, info, pump, &guard)?;
    let mark = marker(sd, info.tid);
    util::mkdirs_for(&mark)?;
    util::write_file(&mark, format!("v{} {}\n", info.version, util::now_stamp()).as_bytes())?;
    // 여기서부터 본체의 타이틀을 건드린다
    let result = install_checked(plat, sd, info, target, whole, pump, &guard, report);
    // 끝을 봤다: 설치됐거나, 실패해서 타이틀이 남지 않았다. 실패했는데 타이틀이 남아 있으면(반쯤 설치된 것) 표식을 둔다
    if result.is_ok() || matches!(plat.checked_title_version(target.media, info.tid), Ok(None)) {
        let _ = clear_interrupted(sd, info.tid);
    }
    result
}

/// 같은 번호라도 구입 티켓이 하나 있으면 모든 티켓을 비우는 길을 쓰지 않는다.
fn precious(guard: &tickets::Guard) -> bool {
    guard.present.iter().any(|k| k.personal)
}

/// 구입 티켓이 있는 타이틀: 타이틀을 지우기 전에, 본체가 그 티켓 옆에 CIA의 티켓을 받아 주는지 먼저 본다.
/// 받지 않는 본체라면 구입 티켓을 지워야만 설치할 수 있는데, 다시 넣을 수 있는지는 실기에서 확인된 적이 없다 → 건드리지 않고 멈춘다.
fn ticket_room(plat: &mut dyn Plat, info: &CiaInfo, pump: &mut Pump, guard: &tickets::Guard) -> Res<()> {
    let (true, Mode::Selective, Some(id)) = (precious(guard), guard.mode, info.ticket_id) else {
        return Ok(());
    };
    // 같은 번호의 티켓이 이미 구입 티켓과 함께 있다면 그것이 곧 답이다
    if guard.present.iter().any(|k| k.id == id) {
        return Ok(());
    }
    let mut tik = vec![0u8; info.layout.tik_len as usize];
    if !read_at(&mut pump.file, info.layout.tik_off, &mut tik) {
        fail!("CIA 파일을 읽지 못했습니다: {}", info.path);
    }
    if let Err(e) = plat.ticket_install(&tik) {
        fail!(
            "이 본체는 타이틀 {:016X}에 티켓을 더 받지 않습니다({}). e숍에서 받은 티켓을 지워야만 설치할 수 있는 상태라, 그 티켓을 지키기 위해 설치를 시작하지 않았습니다(타이틀과 티켓은 그대로입니다)",
            info.tid,
            e.text()
        );
    }
    // 받아 준다: 넣어 본 티켓은 다시 빼고(CIA가 같은 것을 넣는다) 설치한다
    plat.ticket_delete(info.tid, id)
}

#[allow(clippy::too_many_arguments)]
fn install_checked(plat: &mut dyn Plat, sd: &str, info: &CiaInfo, target: InstallTarget, whole: Option<&[u8; 32]>, pump: &mut Pump, guard: &tickets::Guard, report: &dyn Report) -> Res<()> {
    let precious = precious(guard);
    match guard.mode {
        Mode::Selective => {
            if let Some(id) = info.ticket_id.filter(|id| guard.present.iter().any(|k| k.id == *id && !k.personal)) {
                plat.ticket_delete(info.tid, id)?;
            }
        }
        Mode::Bulk => plat.ticket_delete_all(info.tid)?,
    }
    let mut result = pump_install(plat, pump, info, target, whole);
    let others = guard.present.iter().any(|k| Some(k.id) != info.ticket_id);
    // 본체가 거부했고 남의 티켓이 있다: 잃어도 다시 구할 수 있는 티켓뿐일 때만(구입 티켓 없음) 잠시 빼고 다시 해 본다
    if matches!(&result, Err((true, _))) && guard.mode == Mode::Selective && others && guard.all_saved && !precious
        && matches!(plat.checked_title_version(target.media, info.tid), Ok(None))
    {
        report.log("기존 티켓을 둔 채로는 본체가 설치를 받지 않아, 티켓을 잠시 빼고 다시 설치합니다(사본은 SD에 확인돼 있음)");
        pump.done = pump.total - info.size;
        result = match plat.ticket_delete_all(info.tid) {
            Ok(()) => pump_install(plat, pump, info, InstallTarget { media: target.media, previous: None }, whole),
            Err(e) => Err((true, e)),
        };
    }
    // 설치가 됐든 안 됐든, 설치 직전에 있던 티켓 가운데 지금 없는 것은 다시 넣는다
    let kept = tickets::reinstate(sd, info.tid, guard, plat, report);
    if let Err((_, e)) = result {
        return Err(e);
    }
    kept?;
    match plat.title_version(target.media, info.tid) {
        Some(version) if version == info.version => Ok(()),
        _ => Err(Fail::Msg(format!("설치는 끝났지만 본체에서 확인되지 않습니다({:016X} v{})", info.tid, info.version))),
    }
}

/// 테스트·팩 만들기용: 평문 콘텐츠로 CIA 한 개를 만든다(인증서·티켓은 자리만 채운다).
pub fn build_plain(tid: u64, version: u16, contents: &[(u16, Vec<u8>)]) -> Vec<u8> {
    let mut tmd = vec![0u8; TMD_CHUNKS + 0x30 * contents.len()];
    tmd[..4].copy_from_slice(&[0, 1, 0, 4]);
    tmd[0x18C..0x194].copy_from_slice(&tid.to_be_bytes());
    tmd[0x1DC..0x1DE].copy_from_slice(&version.to_be_bytes());
    tmd[0x1DE..0x1E0].copy_from_slice(&(contents.len() as u16).to_be_bytes());
    let mut bitmap = vec![0u8; 0x2000];
    for (i, (index, data)) in contents.iter().enumerate() {
        let c = &mut tmd[TMD_CHUNKS + 0x30 * i..TMD_CHUNKS + 0x30 * (i + 1)];
        c[..4].copy_from_slice(&(u32::from(*index)).to_be_bytes());
        c[4..6].copy_from_slice(&index.to_be_bytes());
        c[8..16].copy_from_slice(&(data.len() as u64).to_be_bytes());
        c[0x10..0x30].copy_from_slice(&sha256(data));
        bitmap[usize::from(*index) / 8] |= 0x80 >> (index % 8);
    }
    // 티켓: 자리만 채우되 읽을 수는 있게 서명 종류·타이틀 ID를 적는다(티켓 ID는 0)
    let mut ticket = vec![0x71u8; TICKET_SIZE as usize];
    ticket[..4].copy_from_slice(&[0, 1, 0, 4]);
    ticket[0x1D0..0x1DC].fill(0);
    ticket[0x1DC..0x1E4].copy_from_slice(&tid.to_be_bytes());
    let cert = vec![0xCEu8; CERT_CA + 2 * CERT_SMALL];
    let total: u64 = contents.iter().map(|(_, d)| d.len() as u64).sum();
    let mut out = Vec::new();
    out.extend_from_slice(&CIA_HEADER.to_le_bytes());
    out.extend_from_slice(&[0; 4]);
    for length in [cert.len(), ticket.len(), tmd.len(), 0] {
        out.extend_from_slice(&(length as u32).to_le_bytes());
    }
    out.extend_from_slice(&total.to_le_bytes());
    out.extend_from_slice(&bitmap);
    for part in [&cert, &ticket, &tmd] {
        out.resize(align64(out.len() as u64) as usize, 0);
        out.extend_from_slice(part);
    }
    out.resize(align64(out.len() as u64) as usize, 0);
    for (_, data) in contents {
        out.extend_from_slice(data);
    }
    out
}
