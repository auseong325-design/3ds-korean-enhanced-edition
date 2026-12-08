//! 파일 다루기와 작은 도우미. 경로는 `/`로 잇는 문자열이다(본체에서는 `sdmc:/…`, `romfs:/…`).
//! SD에 쓰는 파일은 임시 이름으로 쓰고 다시 읽어 확인한 뒤 제자리에 놓는다.

use std::fs;
use std::io::{Read, Write};
use std::sync::atomic::{AtomicUsize, Ordering};

use super::sha256::Sha256;
use super::{Fail, Res};
use crate::fail;

static IO_CHUNK: AtomicUsize = AtomicUsize::new(128 * 1024);

/// 한 번에 읽고 쓰는 크기. 구형 본체는 128 KiB, New 계열은 더 크게 잡는다(`set_io_chunk`).
pub fn io_chunk() -> usize {
    IO_CHUNK.load(Ordering::Relaxed)
}

pub fn set_io_chunk(bytes: usize) {
    IO_CHUNK.store(bytes.clamp(16 * 1024, 1024 * 1024), Ordering::Relaxed);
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
pub fn remove_file(path: &str) -> Res<()> {
    match fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(_) if !exists(path) => Ok(()),
        Err(e) => Err(Fail::Msg(format!("파일을 지우지 못했습니다: {path} ({e})"))),
    }
}

fn temp_name(path: &str) -> String {
    format!("{path}.k3tmp")
}

/// 임시 파일을 제자리로 옮긴다. 본체의 rename은 있는 파일 위로 옮기지 못하므로 먼저 지운다.
fn settle(temp: &str, path: &str) -> Res<()> {
    // 대개는 새 파일이다: 먼저 옮겨 보고, 안 될 때만 있던 파일을 지운다(물음 두 번을 아낀다)
    if fs::rename(temp, path).is_ok() {
        return Ok(());
    }
    if exists(path) {
        remove_file(path)?;
    }
    fs::rename(temp, path).map_err(|e| {
        let _ = fs::remove_file(temp);
        Fail::Msg(format!("파일을 제자리에 놓지 못했습니다: {path} ({e})"))
    })
}

pub fn write_file(path: &str, data: &[u8]) -> Res<()> {
    mkdirs_for(path)?;
    let temp = temp_name(path);
    let written = (|| -> std::io::Result<()> {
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
    let temp = temp_name(dst);
    let result = (|| -> Res<()> {
        let mut input = fs::File::open(src).map_err(|e| Fail::Msg(format!("파일을 열 수 없습니다: {src} ({e})")))?;
        let mut output = fs::File::create(&temp).map_err(|e| Fail::Msg(format!("파일을 만들 수 없습니다: {dst} ({e})")))?;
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
    if exists(dst) {
        remove_file(dst)?;
    }
    if fs::rename(src, dst).is_ok() {
        return Ok(());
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
        if fs::rename(src, dst).is_ok() {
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
