//! 파일 다루기와 작은 도우미. 경로는 `/`로 잇는 문자열이다(본체에서는 `sdmc:/…`, `romfs:/…`).
//! SD에 쓰는 파일은 임시 이름으로 쓰고 다시 읽어 확인한 뒤 제자리에 놓는다.

use std::fs;
use std::io::{Read, Write};
use std::sync::atomic::{AtomicUsize, Ordering};

use super::sha256::Sha256;
use super::{Fail, Res};
use crate::fail;

static IO_CHUNK: AtomicUsize = AtomicUsize::new(128 * 1024);

/// 단계 첫 구간(작은 조각·압축 해제)은 이후 대량 복사의 속도를 대표하지 않는다.
/// 준비 구간 이후 약 30초의 실제 진행량만 쓴다. 화면 갱신 빈도에 의존하지 않는다.
#[derive(Default)]
pub struct Estimate {
    samples: std::collections::VecDeque<(u64, u64)>,
    total: u64,
}

impl Estimate {
    pub fn record(&mut self, ms: u64, done: u64, total: u64) {
        if total != self.total || self.samples.back().is_some_and(|&(t, d)| ms < t || done < d) {
            self.samples.clear();
            self.total = total;
        }
        if done < (total / 50).min(8 << 20) || done == 0 { return; }
        if self.samples.back().is_some_and(|&(t, d)| ms - t < 2000 || done == d) { return; }
        while self.samples.front().is_some_and(|&(t, _)| ms - t > 32000) {
            self.samples.pop_front();
        }
        self.samples.push_back((ms, done));
    }

    pub fn left(&self, ms: u64, done: u64) -> Option<u64> {
        let &(start, first) = self.samples.front()?;
        let &(end, last) = self.samples.back()?;
        if end - start < 6000 || ms.saturating_sub(end) > 6000 || done >= self.total { return None; }
        Some((self.total - done).saturating_mul(end - start) / (last - first))
    }
}

#[test]
fn plaza_estimate_ignores_startup_and_resets_on_stall_or_restart() {
    let mut eta = Estimate::default();
    let total = 388_369_216;
    for (ms, done) in [(45000, 586 * 1024), (81000, 1910341), (100000, 8 << 20)] {
        eta.record(ms, done, total);
        assert_eq!(eta.left(ms, done), None);
    }
    for i in 1..=4 { eta.record(100000 + i * 2000, (8 + i * 2) << 20, total); }
    assert_eq!(eta.left(108000, 16 << 20), Some((total - (16 << 20)) * 1000 / (1 << 20)));
    assert_eq!(eta.left(108000, total), None);
    assert_eq!(eta.left(119000, 16 << 20), None);
    eta.record(120000, 0, total);
    assert_eq!(eta.left(120000, 0), None);
}

/// 한 번에 읽고 쓰는 크기. 구형 본체는 128 KiB, New 계열은 더 크게 잡는다(`set_io_chunk`).
pub fn io_chunk() -> usize {
    IO_CHUNK.load(Ordering::Relaxed)
}

pub fn set_io_chunk(bytes: usize) {
    IO_CHUNK.store(bytes.clamp(16 * 1024, 1024 * 1024), Ordering::Relaxed);
}

// ── 시험 전용: 전원이 끊기는 지점 ──────────────────────────────────────
// SD를 바꾸는 함수와 흉내 본체의 쓰는 명령 앞에서 부른다. 시험(tests.rs의 전원 차단 전수 시험)이 세어 둔 횟수에 이르면
// 그 자리에서 실행을 끊는다(뒷정리 코드가 돌지 않는다). 시험 빌드가 아니면 아무 일도 하지 않는다.
#[cfg(test)]
thread_local! {
    pub static CUT_AFTER: std::cell::Cell<Option<u32>> = std::cell::Cell::new(None);
}

#[cfg(test)]
pub struct PowerCut;

#[cfg(test)]
pub fn cut_point() {
    CUT_AFTER.with(|left| match left.get() {
        Some(0) => {
            left.set(None);
            std::panic::resume_unwind(Box::new(PowerCut));
        }
        Some(n) => left.set(Some(n - 1)),
        None => {}
    });
}

#[cfg(not(test))]
#[inline(always)]
pub fn cut_point() {}

// ── 시험 전용: 쓰기 하나가 실패하는 지점 ────────────────────────────────
// 전원 차단과 달리 도구는 계속 돈다: 그 자리의 쓰기·본체 명령 하나만 실패하고(SD가 꽉 참, AM의 거절), 뒷정리 코드와
// 다음 조작이 이어진다(tests.rs의 쓰기 실패 전수 시험). 시험 빌드가 아니면 늘 false다.
#[cfg(test)]
thread_local! {
    pub static FAULT_AFTER: std::cell::Cell<Option<u32>> = std::cell::Cell::new(None);
    /// 켜 두면 실패가 한 번으로 끝나지 않는다: 그 지점부터 SD에 쓰는 일이 모두 실패한다(SD 카드가 빠짐). 본체의 명령은 그 한 번만 실패한다.
    pub static FAULT_STICKS: std::cell::Cell<bool> = std::cell::Cell::new(false);
    pub static SD_GONE: std::cell::Cell<bool> = std::cell::Cell::new(false);
}

/// SD에 쓰는 자리에서 부른다.
#[cfg(test)]
pub fn fault() -> bool {
    SD_GONE.with(|gone| gone.get()) || fault_once()
}

/// 본체의 명령 자리에서 부른다(SD가 빠져도 본체 저장소의 명령은 된다).
#[cfg(test)]
pub fn fault_once() -> bool {
    FAULT_AFTER.with(|left| match left.get() {
        Some(0) => {
            left.set(None);
            SD_GONE.with(|gone| gone.set(FAULT_STICKS.with(|on| on.get())));
            true
        }
        Some(n) => {
            left.set(Some(n - 1));
            false
        }
        None => false,
    })
}

#[cfg(not(test))]
#[inline(always)]
pub fn fault() -> bool {
    false
}

#[cfg(not(test))]
#[inline(always)]
pub fn fault_once() -> bool {
    false
}

/// 시험 전용: 흉내 본체의 명령 하나가 도는 동안에는 끊지 않는다(본체의 명령 하나는 통째로 되거나 안 된 것으로 본다).
pub struct CutPause(#[cfg(test)] Option<u32>, #[cfg(test)] Option<u32>, #[cfg(test)] bool);

pub fn cut_pause() -> CutPause {
    #[cfg(test)]
    return CutPause(CUT_AFTER.with(|left| left.replace(None)), FAULT_AFTER.with(|left| left.replace(None)), SD_GONE.with(|gone| gone.replace(false)));
    #[cfg(not(test))]
    CutPause()
}

impl Drop for CutPause {
    fn drop(&mut self) {
        #[cfg(test)]
        {
            CUT_AFTER.with(|left| left.set(self.0));
            FAULT_AFTER.with(|left| left.set(self.1));
            SD_GONE.with(|gone| gone.set(self.2));
        }
    }
}

pub fn join(a: &str, b: &str) -> String {
    format!("{}/{}", a.trim_end_matches('/'), b.trim_start_matches('/'))
}

pub fn parent(path: &str) -> &str {
    path.rfind('/').map_or("", |at| &path[..at])
}

pub fn exists(path: &str) -> bool {
    match cached(path) {
        Some(found) => found.is_some(),
        None => fs::metadata(path).is_ok(),
    }
}

pub fn is_dir(path: &str) -> bool {
    match cached(path) {
        Some(found) => found.is_some_and(|(dir, _)| dir),
        None => fs::metadata(path).map(|m| m.is_dir()).unwrap_or(false),
    }
}

/// 파일이면 크기, 없거나 폴더면 None.
pub fn file_size(path: &str) -> Option<u64> {
    match cached(path) {
        Some(found) => found.filter(|(dir, _)| !dir).map(|(_, size)| size),
        None => fs::metadata(path).ok().filter(|m| !m.is_dir()).map(|m| m.len()),
    }
}

// ── 읽기 동안의 폴더 목록 기억 ─────────────────────────────────────────
// 실기 SD에서는 파일 하나를 묻는(stat) 데 수십 ms가 든다(2026-12-05 New 3DS 실기: 시작 읽기 19초, 같은 빌드가 에뮬레이터에서 2초).
// 시작·다시 읽기는 SD에 수백 번 묻는다(패치 파일·위험 파일·IPS·설치 표식). 읽기만 하는 동안 `ReadCache`를 켜 두면
// exists·is_dir·file_size가 그 경로가 든 폴더를 한 번만 읽어(본체에서는 FS의 폴더 읽기가 크기까지 준다) 기억해 두고 답한다.
// 무언가를 쓰는 일에는 켜지 않는다(쓴 뒤의 상태를 옛 목록으로 답하게 된다).

/// 폴더 항목 하나(이름·종류·크기).
#[derive(Clone, Debug)]
pub struct DirItem {
    pub name: String,
    pub is_dir: bool,
    pub size: u64,
}

/// 폴더 읽기의 결과. `Unsupported`면 그 경로는 하나씩 묻는다(본체의 SD 밖 경로 등).
pub enum Listing {
    Items(Vec<DirItem>),
    Missing,
    Unsupported,
}

pub type Lister = fn(&str) -> Listing;

static LISTER: std::sync::OnceLock<Lister> = std::sync::OnceLock::new();

/// 본체는 FS의 폴더 읽기(크기 포함)를 쓰는 함수를 건다. 걸지 않으면 표준 라이브러리로 읽는다(PC).
pub fn set_lister(lister: Lister) {
    let _ = LISTER.set(lister);
}

fn std_listing(dir: &str) -> Listing {
    let Ok(reader) = fs::read_dir(dir) else {
        return Listing::Missing;
    };
    let mut out = Vec::new();
    for item in reader.flatten() {
        let name = item.file_name().to_string_lossy().into_owned();
        if let Ok(meta) = item.metadata() {
            out.push(DirItem { name, is_dir: meta.is_dir(), size: if meta.is_dir() { 0 } else { meta.len() } });
        }
    }
    Listing::Items(out)
}

enum Known {
    Items(std::collections::BTreeMap<String, (bool, u64)>),
    Missing,
    Unsupported,
}

struct Cache {
    root: String,
    dirs: std::collections::BTreeMap<String, Known>,
    listed: u32,
}

static CACHE: std::sync::Mutex<Option<Cache>> = std::sync::Mutex::new(None);
static CACHE_OFF: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// 기억을 쓰지 않게 한다(PC 시험에서 하나씩 묻는 결과와 대조할 때).
#[cfg(not(target_os = "horizon"))]
pub fn disable_read_cache() {
    CACHE_OFF.store(true, Ordering::Relaxed);
}

/// 켜 두는 동안 `root` 아래 경로의 있음·종류·크기를 폴더 목록으로 답한다. 떨어뜨리면 꺼진다. 이미 켜져 있으면 아무것도 하지 않는다.
pub struct ReadCache {
    owner: bool,
}

impl ReadCache {
    pub fn begin(root: &str) -> ReadCache {
        let Ok(mut cache) = CACHE.lock() else {
            return ReadCache { owner: false };
        };
        if cache.is_some() || CACHE_OFF.load(Ordering::Relaxed) {
            return ReadCache { owner: false };
        }
        *cache = Some(Cache { root: format!("{}/", root.trim_end_matches('/')), dirs: std::collections::BTreeMap::new(), listed: 0 });
        ReadCache { owner: true }
    }

    /// 지금까지 읽은 폴더 수(기록용)
    pub fn listed(&self) -> u32 {
        CACHE.lock().ok().and_then(|c| c.as_ref().map(|c| c.listed)).unwrap_or(0)
    }
}

impl Drop for ReadCache {
    fn drop(&mut self) {
        if self.owner {
            if let Ok(mut cache) = CACHE.lock() {
                *cache = None;
            }
        }
    }
}

/// 기억으로 답할 수 있으면 Some(있으면 (폴더인가, 크기)). 꺼져 있거나 답할 수 없는 경로면 None.
fn cached(path: &str) -> Option<Option<(bool, u64)>> {
    lookup(path, true)
}

/// 이미 읽은 폴더에서만 부재를 판정한다. 미확인 폴더는 기존 열기 경로를 따른다.
pub fn known_missing(path: &str) -> bool {
    lookup(path, false) == Some(None)
}

fn lookup(path: &str, list: bool) -> Option<Option<(bool, u64)>> {
    let mut guard = CACHE.lock().ok()?;
    let cache = guard.as_mut()?;
    if !path.starts_with(&cache.root) || path.contains("//") {
        return None;
    }
    let at = path.rfind('/')?;
    let (dir, name) = (&path[..at], &path[at + 1..]);
    if name.is_empty() || name == "." || name == ".." || dir.len() + 1 < cache.root.len() {
        return None;
    }
    // SD(FAT)는 대소문자를 가리지 않는다: 하나씩 묻던 때와 같게 답한다
    let key = dir.to_ascii_lowercase();
    if !cache.dirs.contains_key(&key) {
        if !list { return None; }
        let listing = LISTER.get().map_or_else(|| std_listing(dir), |lister| lister(dir));
        cache.listed += 1;
        let known = match listing {
            Listing::Items(items) => Known::Items(items.into_iter().map(|i| (i.name.to_ascii_lowercase(), (i.is_dir, i.size))).collect()),
            Listing::Missing => Known::Missing,
            Listing::Unsupported => Known::Unsupported,
        };
        cache.dirs.insert(key.clone(), known);
    }
    match &cache.dirs[&key] {
        Known::Items(items) => Some(items.get(&name.to_ascii_lowercase()).copied()),
        Known::Missing => Some(None),
        Known::Unsupported => None,
    }
}

// ── 시계(기록용) ───────────────────────────────────────────────────────
static CLOCK: std::sync::OnceLock<fn() -> u64> = std::sync::OnceLock::new();

/// 본체는 시스템 시계를 건다. 걸지 않으면 표준 라이브러리의 시계를 쓴다(PC).
pub fn set_clock(clock: fn() -> u64) {
    let _ = CLOCK.set(clock);
}

/// 밀리초(시작점은 정해져 있지 않다: 차이만 쓴다)
pub fn clock_ms() -> u64 {
    if let Some(clock) = CLOCK.get() {
        return clock();
    }
    static START: std::sync::OnceLock<std::time::Instant> = std::sync::OnceLock::new();
    START.get_or_init(std::time::Instant::now).elapsed().as_millis() as u64
}

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Entry {
    pub name: String,
    pub is_dir: bool,
}

/// 폴더의 항목(이름순). 폴더가 없으면 Err.
pub fn list_dir(dir: &str) -> Res<Vec<Entry>> {
    let reader = fs::read_dir(dir).map_err(|e| Fail::Msg(format!("폴더를 읽지 못했습니다: {dir} ({e})")))?;
    let mut out = Vec::new();
    for item in reader {
        let item = item.map_err(|e| Fail::Msg(format!("폴더를 읽지 못했습니다: {dir} ({e})")))?;
        let name = item.file_name().to_string_lossy().into_owned();
        if name == "." || name == ".." {
            continue;
        }
        // 본체의 readdir은 항목 종류를 함께 준다(항목마다 stat을 부르면 SD를 한 번씩 더 읽는다)
        let is_dir = match item.file_type() {
            Ok(kind) => kind.is_dir(),
            Err(_) => is_dir(&join(dir, &name)),
        };
        out.push(Entry { name, is_dir });
    }
    out.sort();
    Ok(out)
}

pub fn dir_has_entries(dir: &str) -> bool {
    fs::read_dir(dir).map(|mut r| r.next().is_some()).unwrap_or(false)
}

pub fn read_file(path: &str, max: u64) -> Res<Vec<u8>> {
    let mut file = fs::File::open(path).map_err(|e| Fail::Msg(format!("파일을 열 수 없습니다: {path} ({e})")))?;
    let size = file.metadata().map(|m| m.len()).unwrap_or(0);
    if size > max {
        fail!("파일이 너무 큽니다: {path}");
    }
    // 크기만큼만 읽는다(끝을 확인하는 빈 읽기를 하지 않는다: SD에서는 호출 하나하나가 느리다)
    let mut data = Vec::new();
    data.try_reserve_exact(size as usize).map_err(|_| Fail::Msg("메모리가 모자랍니다".into()))?;
    data.resize(size as usize, 0);
    let got = read_full(&mut file, &mut data).map_err(|e| Fail::Msg(format!("파일을 읽지 못했습니다: {path} ({e})")))?;
    data.truncate(got);
    Ok(data)
}

/// 읽기 전용 덩어리 버퍼. 메모리가 모자라면 오류로 돌려준다(멈추지 않는다).
pub fn cia_buffer(size: u64) -> Res<Vec<u8>> {
    if size >= 4 << 20 && io_chunk() < 512 << 10 {
        let mut buf = Vec::new();
        if buf.try_reserve_exact(512 << 10).is_ok() {
            buf.resize(512 << 10, 0);
            return Ok(buf);
        }
    }
    chunk_buffer()
}

pub fn chunk_buffer() -> Res<Vec<u8>> {
    let mut buffer = Vec::new();
    buffer.try_reserve_exact(io_chunk()).map_err(|_| Fail::Msg("메모리가 모자랍니다".into()))?;
    buffer.resize(io_chunk(), 0);
    Ok(buffer)
}

/// 끝까지 읽는다(중간에 덜 읽히면 이어 읽는다). 읽은 바이트 수.
pub fn read_full(reader: &mut dyn Read, buffer: &mut [u8]) -> std::io::Result<usize> {
    let mut used = 0;
    while used < buffer.len() {
        match reader.read(&mut buffer[used..]) {
            Ok(0) => break,
            Ok(n) => used += n,
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => {}
            Err(e) => return Err(e),
        }
    }
    Ok(used)
}

/// 연 파일을 처음부터 덩어리로 읽어 `each`에 넘긴다. 읽은 바이트 수를 돌려준다.
/// 읽기 요청은 남은 크기를 넘지 않고, 끝을 확인하는 빈 읽기도 하지 않는다(SD에서는 호출 하나하나가 느리다).
/// 버퍼도 파일 크기만큼만 잡는다(작은 파일 수백 개를 다룰 때 큰 버퍼를 되풀이해 잡지 않는다).
pub fn read_chunks(file: &mut fs::File, path: &str, each: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64> {
    let size = file.metadata().map_err(|e| Fail::Msg(format!("파일을 읽지 못했습니다: {path} ({e})")))?.len();
    let room = size.min(io_chunk() as u64) as usize;
    let mut buffer = Vec::new();
    buffer.try_reserve_exact(room).map_err(|_| Fail::Msg("메모리가 모자랍니다".into()))?;
    buffer.resize(room, 0);
    let mut done = 0u64;
    while done < size {
        let want = (size - done).min(room as u64) as usize;
        let got = read_full(file, &mut buffer[..want]).map_err(|e| Fail::Msg(format!("파일을 읽지 못했습니다: {path} ({e})")))?;
        if got == 0 {
            break; // 그사이 파일이 줄었다: 부르는 쪽이 크기·해시로 알아챈다
        }
        each(&buffer[..got])?;
        done += got as u64;
    }
    Ok(done)
}

pub fn sha_file(path: &str) -> Res<([u8; 32], u64)> {
    let mut file = fs::File::open(path).map_err(|e| Fail::Msg(format!("파일을 열 수 없습니다: {path} ({e})")))?;
    let mut hash = Sha256::new();
    let total = read_chunks(&mut file, path, &mut |part| {
        hash.update(part);
        Ok(())
    })?;
    Ok((hash.finish(), total))
}

/// 방금 있는 것을 확인했거나 만든 폴더. 한 폴더에 파일을 줄줄이 쓸 때 파일마다 폴더를 다시 묻지 않는다
/// (SD에서는 물음 하나하나가 느리다). 폴더를 지우거나 옮기는 곳은 `forget_dirs`로 지운다.
static KNOWN_DIR: std::sync::Mutex<String> = std::sync::Mutex::new(String::new());

pub fn forget_dirs() {
    if let Ok(mut known) = KNOWN_DIR.lock() {
        known.clear();
    }
}

pub fn mkdirs(dir: &str) -> Res<()> {
    if KNOWN_DIR.lock().is_ok_and(|known| *known == dir) {
        return Ok(());
    }
    make_dirs(dir)?;
    if let Ok(mut known) = KNOWN_DIR.lock() {
        known.clear();
        known.push_str(dir);
    }
    Ok(())
}

fn make_dirs(dir: &str) -> Res<()> {
    if is_dir(dir) {
        return Ok(());
    }
    // "sdmc:/a/b"는 "sdmc:/a"부터, "/tmp/a"는 "/tmp"부터 차례로 만든다
    let start = dir.find(":/").map_or(usize::from(dir.starts_with('/')), |at| at + 2);
    let mut at = start;
    loop {
        let end = dir[at..].find('/').map_or(dir.len(), |n| at + n);
        let part = &dir[..end];
        if end > start && !is_dir(part) {
            if let Err(e) = fs::create_dir(part) {
                if !is_dir(part) {
                    fail!("폴더를 만들 수 없습니다: {part} ({e})");
                }
            }
        }
        if end >= dir.len() {
            return Ok(());
        }
        at = end + 1;
    }
}

pub fn mkdirs_for(file: &str) -> Res<()> {
    let dir = parent(file);
    if dir.is_empty() || dir.ends_with(':') {
        return Ok(());
    }
    mkdirs(dir)
}

/// 없으면 성공으로 본다.
#[cfg(test)]
thread_local! {
    /// 시험: 본체처럼, 이미 있는 이름 위로는 옮기지 못하게 한다(PC의 rename은 덮어쓴다).
    pub static STRICT_RENAME: std::cell::Cell<bool> = std::cell::Cell::new(true);
}

/// 이름을 바꾼다. 본체의 rename은 그 이름이 이미 있으면 실패한다.
pub fn rename(from: impl AsRef<std::path::Path>, to: impl AsRef<std::path::Path>) -> std::io::Result<()> {
    #[cfg(test)]
    if STRICT_RENAME.with(|on| on.get()) && fs::symlink_metadata(to.as_ref()).is_ok() {
        return Err(std::io::Error::new(std::io::ErrorKind::AlreadyExists, "이미 있는 이름"));
    }
    if fault() {
        return Err(std::io::Error::new(std::io::ErrorKind::Other, "시험: 이름을 바꾸지 못함"));
    }
    fs::rename(from, to)
}

pub fn remove_file(path: &str) -> Res<()> {
    cut_point();
    if fault() {
        fail!("파일을 지우지 못했습니다: {path} (시험)");
    }
    match fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(_) if !exists(path) => Ok(()),
        Err(e) => Err(Fail::Msg(format!("파일을 지우지 못했습니다: {path} ({e})"))),
    }
}

fn temp_name(path: &str) -> String {
    format!("{path}.k3tmp")
}

fn old_name(path: &str) -> String {
    format!("{path}.k3old")
}

// 바꿔 쓴 뒤 치우지 못한 옛 파일(`.k3old`)의 수. 패치 폴더를 고치는 쪽(`luma::apply`)은 이것이 늘었으면 표식을 남겨
// 다음 실행이 치우게 한다(남은 `.k3old`는 Luma에 쓰이지 않지만, 그 자리의 파일을 지운 뒤의 복구가 되살릴 수 있다).
#[cfg(not(test))]
static STALE: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
#[cfg(test)]
thread_local! {
    static STALE: std::cell::Cell<u32> = std::cell::Cell::new(0);
}

pub fn stale_count() -> u32 {
    #[cfg(not(test))]
    return STALE.load(Ordering::Relaxed);
    #[cfg(test)]
    STALE.with(|count| count.get())
}

/// 새 파일이 제자리에 놓인 뒤 옛 파일을 치운다. 못 치우면 세어 둔다(`stale_count`).
fn drop_old(old: &str) {
    if remove_file(old).is_err() {
        #[cfg(not(test))]
        STALE.fetch_add(1, Ordering::Relaxed);
        #[cfg(test)]
        STALE.with(|count| count.set(count.get() + 1));
    }
}

/// 있던 파일을 옆으로 비켜 둔다(`.k3old`). 낡은 `.k3old`가 남아 있으면 먼저 지운다.
fn set_aside(path: &str, old: &str) -> Res<()> {
    if exists(old) {
        remove_file(old)?;
    }
    cut_point();
    rename(path, old).map_err(|e| Fail::Msg(format!("있던 파일을 비켜 두지 못했습니다: {path} ({e})")))
}

/// 임시 파일을 제자리로 옮긴다. 본체의 rename은 있는 파일 위로 옮기지 못한다: 있던 파일은 옆으로 비켜 두고(`.k3old`)
/// 새 파일을 놓은 뒤 지운다. 그 사이에 꺼지면 제자리는 비고 `.k3old`가 남아, `mend`가 옛 파일을 되돌린다.
/// 있던 파일을 먼저 지우면, 그 사이에 꺼졌을 때 ｢다른 까닭으로 없어진 파일｣과 가릴 수 없다(남의 패치를 병합한 파일이 그렇게 빠진다, docs/TESTING.md T74).
fn settle(temp: &str, path: &str) -> Res<()> {
    // 대개는 새 파일이다: 먼저 옮겨 보고, 안 될 때만 있던 파일을 비켜 둔다(물음 두 번을 아낀다)
    cut_point();
    if rename(temp, path).is_ok() {
        return Ok(());
    }
    let old = old_name(path);
    // 그 이름의 폴더는 비켜 두지 않는다(파일만 바꾼다)
    let had = match fs::metadata(path) {
        Ok(found) if found.is_dir() => {
            let _ = fs::remove_file(temp);
            fail!("파일을 제자리에 놓지 못했습니다: {path} (같은 이름의 폴더가 있습니다)");
        }
        found => found.is_ok(),
    };
    if had {
        if let Err(e) = set_aside(path, &old) {
            let _ = fs::remove_file(temp);
            return Err(e);
        }
    }
    cut_point();
    if let Err(e) = rename(temp, path) {
        let _ = fs::remove_file(temp);
        if had {
            let _ = rename(&old, path);
        }
        fail!("파일을 제자리에 놓지 못했습니다: {path} ({e})");
    }
    if had {
        drop_old(&old); // 새 파일은 제자리에 있다. 못 지운 옛 파일은 다음 `mend`·바꿔 쓰기가 치운다
    }
    Ok(())
}

/// 끊긴 바꿔 쓰기를 마무리한다: 제자리에 파일이 없고 비켜 둔 옛 파일(`.k3old`)이 있으면 그것을 되돌린다(쓰기 전 상태).
/// 제자리에 파일이 있으면 옛 파일은 낡은 것이라 지운다. 쓰다 만 임시 파일(`.k3tmp`)도 지운다. 무언가 고쳤으면 true.
pub fn mend(path: &str) -> Res<bool> {
    let mut mended = false;
    let old = old_name(path);
    if exists(&old) {
        if exists(path) {
            remove_file(&old)?;
        } else {
            cut_point();
            rename(&old, path).map_err(|e| Fail::Msg(format!("끊긴 쓰기를 되돌리지 못했습니다: {path} ({e})")))?;
        }
        mended = true;
    }
    let temp = temp_name(path);
    if exists(&temp) {
        remove_file(&temp)?;
        mended = true;
    }
    Ok(mended)
}

/// 폴더 아래의 끊긴 바꿔 쓰기를 모두 마무리한다(`mend`). 폴더가 없으면 아무것도 하지 않는다. 무언가 고쳤으면 true.
pub fn mend_tree(dir: &str) -> Res<bool> {
    if !is_dir(dir) {
        return Ok(false);
    }
    let mut mended = false;
    for (rel, _) in walk_files(dir)? {
        if let Some(main) = rel.strip_suffix(".k3old").or_else(|| rel.strip_suffix(".k3tmp")) {
            mended |= mend(&join(dir, main))?;
        }
    }
    Ok(mended)
}

pub fn write_file(path: &str, data: &[u8]) -> Res<()> {
    mkdirs_for(path)?;
    cut_point();
    let temp = temp_name(path);
    let written = (|| -> std::io::Result<()> {
        if fault() {
            return Err(std::io::Error::new(std::io::ErrorKind::Other, "시험: 쓰지 못함"));
        }
        let mut file = fs::File::create(&temp)?;
        for part in data.chunks(io_chunk()) {
            file.write_all(part)?;
        }
        file.flush()
    })();
    let ok = written.is_ok()
        && matches!(sha_file(&temp), Ok((hash, size)) if size == data.len() as u64 && hash == super::sha256::sha256(data));
    if !ok {
        let _ = fs::remove_file(&temp);
        fail!("파일을 쓰지 못했습니다(SD 카드 용량·상태 확인): {path}");
    }
    settle(&temp, path)
}

/// 덩어리로 복사한다. `expect`가 있으면 원본의 해시가 그것과 같아야 하고, 쓴 파일은 다시 읽어 확인한다.
/// `tick`은 덩어리마다 불리며 Err을 돌려주면 멈춘다(임시 파일은 지운다).
pub fn copy_file(src: &str, dst: &str, expect: Option<&[u8; 32]>, tick: &mut dyn FnMut(usize) -> Res<()>) -> Res<()> {
    mkdirs_for(dst)?;
    cut_point();
    let temp = temp_name(dst);
    let result = (|| -> Res<()> {
        let mut input = fs::File::open(src).map_err(|e| Fail::Msg(format!("파일을 열 수 없습니다: {src} ({e})")))?;
        let mut output = fs::File::create(&temp).map_err(|e| Fail::Msg(format!("파일을 만들 수 없습니다: {dst} ({e})")))?;
        if fault() {
            fail!("파일을 쓰지 못했습니다(SD 카드 용량·상태 확인): {dst} (시험)");
        }
        let mut hash = Sha256::new();
        let total = read_chunks(&mut input, src, &mut |part| {
            hash.update(part);
            output.write_all(part).map_err(|e| Fail::Msg(format!("파일을 쓰지 못했습니다(SD 카드 용량·상태 확인): {dst} ({e})")))?;
            tick(part.len())
        })?;
        output.flush().map_err(|e| Fail::Msg(format!("파일을 쓰지 못했습니다: {dst} ({e})")))?;
        drop(output);
        let hash = hash.finish();
        if let Some(want) = expect {
            if &hash != want {
                fail!("원본 파일이 손상됐습니다(해시 불일치): {src}");
            }
        }
        match sha_file(&temp)? {
            (written, size) if size == total && written == hash => Ok(()),
            _ => Err(Fail::Msg(format!("쓴 파일을 다시 읽어 보니 원본과 다릅니다(SD 카드 상태 확인): {dst}"))),
        }
    })();
    if let Err(e) = result {
        let _ = fs::remove_file(&temp);
        return Err(e);
    }
    settle(&temp, dst)
}

pub fn copy_plain(src: &str, dst: &str, expect: Option<&[u8; 32]>) -> Res<()> {
    copy_file(src, dst, expect, &mut |_| Ok(()))
}

/// 파일을 옮긴다(있던 대상은 바꾼다). 이름 바꾸기가 안 되면 복사하고 지운다.
pub fn move_file(src: &str, dst: &str) -> Res<()> {
    mkdirs_for(dst)?;
    // 있던 대상은 `settle`처럼 옆으로 비켜 두었다가 옮긴 뒤 지운다(그 사이에 꺼져도 `mend`가 되돌린다)
    let old = old_name(dst);
    let had = match fs::metadata(dst) {
        Ok(found) if found.is_dir() => fail!("파일을 옮기지 못했습니다: {dst} (같은 이름의 폴더가 있습니다)"),
        found => found.is_ok(),
    };
    if had {
        set_aside(dst, &old)?;
    }
    cut_point();
    if rename(src, dst).is_ok() {
        if had {
            drop_old(&old);
        }
        return Ok(());
    }
    if had {
        rename(&old, dst).map_err(|e| Fail::Msg(format!("파일을 옮기지 못했습니다: {src} ({e})")))?;
    }
    copy_plain(src, dst, None)?;
    remove_file(src)
}

/// 빈 폴더를 `stop` 바로 아래까지 거슬러 올라가며 지운다(`stop` 자체는 지우지 않는다).
pub fn prune_empty(dir: &str, stop: &str) {
    forget_dirs();
    let mut path = dir.to_string();
    while path.len() > stop.len() && path.starts_with(stop) {
        if is_dir(&path) && (dir_has_entries(&path) || fs::remove_dir(&path).is_err()) {
            return;
        }
        match path.rfind('/') {
            Some(at) => path.truncate(at),
            None => return,
        }
    }
}

fn walk_remove(dir: &str, depth: u32) -> Res<()> {
    if depth > 24 {
        fail!("폴더가 너무 깊습니다: {dir}");
    }
    for entry in list_dir(dir)? {
        let path = join(dir, &entry.name);
        if entry.is_dir {
            walk_remove(&path, depth + 1)?;
        } else {
            remove_file(&path)?;
        }
    }
    fs::remove_dir(dir).map_err(|e| Fail::Msg(format!("폴더를 지우지 못했습니다: {dir} ({e})")))
}

pub fn remove_tree(dir: &str) -> Res<()> {
    forget_dirs();
    if !exists(dir) {
        return Ok(());
    }
    walk_remove(dir, 0)
}

/// 폴더를 통째로 옮긴다. 대상이 이미 있으면 파일 단위로 합친다(같은 자리에 다른 내용이 있으면 멈춘다).
pub fn move_tree(src: &str, dst: &str) -> Res<()> {
    forget_dirs();
    fn merge(src: &str, dst: &str, depth: u32) -> Res<()> {
        if depth > 24 {
            fail!("폴더가 너무 깊습니다: {src}");
        }
        mkdirs(dst)?;
        for entry in list_dir(src)? {
            let (from, to) = (join(src, &entry.name), join(dst, &entry.name));
            if entry.is_dir {
                merge(&from, &to, depth + 1)?;
            } else if exists(&to) {
                if sha_file(&from)? != sha_file(&to)? {
                    fail!("옮길 자리에 다른 파일이 있습니다: {to}");
                }
                remove_file(&from)?;
            } else {
                move_file(&from, &to)?;
            }
        }
        fs::remove_dir(src).map_err(|e| Fail::Msg(format!("폴더를 지우지 못했습니다: {src} ({e})")))
    }
    if !exists(dst) {
        mkdirs_for(dst)?;
        cut_point();
        if rename(src, dst).is_ok() {
            return Ok(());
        }
    }
    merge(src, dst, 0)
}

/// 폴더 안 파일의 (상대 경로, 크기)를 모두 모은다(경로순).
pub fn walk_files(dir: &str) -> Res<Vec<(String, u64)>> {
    fn walk(root: &str, rel: &str, depth: u32, out: &mut Vec<(String, u64)>) -> Res<()> {
        if depth > 24 {
            fail!("폴더가 너무 깊습니다: {root}/{rel}");
        }
        let dir = if rel.is_empty() { root.to_string() } else { join(root, rel) };
        for entry in list_dir(&dir)? {
            let child = if rel.is_empty() { entry.name.clone() } else { format!("{rel}/{}", entry.name) };
            if entry.is_dir {
                walk(root, &child, depth + 1, out)?;
            } else {
                out.push((child.clone(), file_size(&join(root, &child)).unwrap_or(0)));
            }
        }
        Ok(())
    }
    let mut out = Vec::new();
    walk(dir, "", 0, &mut out)?;
    Ok(out)
}

pub fn hex(data: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(data.len() * 2);
    for byte in data {
        out.push(DIGITS[(byte >> 4) as usize] as char);
        out.push(DIGITS[(byte & 15) as usize] as char);
    }
    out
}

pub fn unhex32(text: &str) -> Option<[u8; 32]> {
    let bytes = text.as_bytes();
    if bytes.len() != 64 {
        return None;
    }
    let mut out = [0u8; 32];
    for (i, pair) in bytes.chunks_exact(2).enumerate() {
        let high = (pair[0] as char).to_digit(16)?;
        let low = (pair[1] as char).to_digit(16)?;
        out[i] = (high * 16 + low) as u8;
    }
    Some(out)
}

pub fn format_size(bytes: u64) -> String {
    if bytes >= 1024 * 1024 {
        let tenths = (bytes as u128 * 10 + 512 * 1024) / (1024 * 1024);
        format!("{}.{} MB", tenths / 10, tenths % 10)
    } else {
        format!("{} KB", bytes.div_ceil(1024))
    }
}

/// 유닉스 초를 "YYYYMMDD-HHMMSS"로. 본체의 시계는 지역 시각을 그대로 준다.
pub fn stamp_from_unix(seconds: u64) -> String {
    let days = (seconds / 86400) as i64;
    let rest = seconds % 86400;
    // 그레고리력 날짜(Howard Hinnant의 civil_from_days)
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    format!("{year:04}{month:02}{day:02}-{:02}{:02}{:02}", rest / 3600, rest / 60 % 60, rest % 60)
}

pub fn now_stamp() -> String {
    match std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH) {
        Ok(elapsed) if elapsed.as_secs() > 946_684_800 => stamp_from_unix(elapsed.as_secs()),
        _ => "backup".to_string(),
    }
}

pub fn tid_hex(tid: u64) -> String {
    format!("{tid:016X}")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stamps_and_sizes() {
        assert_eq!(stamp_from_unix(0), "19700101-000000");
        assert_eq!(stamp_from_unix(1_796_342_400 + 3661), "20261204-010101");
        assert_eq!(stamp_from_unix(951_782_400), "20000229-000000");
        assert_eq!(format_size(0), "0 KB");
        assert_eq!(format_size(1), "1 KB");
        assert_eq!(format_size(1024 * 1024), "1.0 MB");
        assert_eq!(format_size(28_095_302), "26.8 MB");
        assert_eq!(join("a/", "/b"), "a/b");
        assert_eq!(parent("sdmc:/a/b.txt"), "sdmc:/a");
        assert_eq!(hex(&unhex32(&"ab".repeat(32)).unwrap()), "ab".repeat(32));
    }
}
