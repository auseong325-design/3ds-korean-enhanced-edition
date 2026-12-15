//! 세이브 백업과 복원. 게임의 시스템 세이브·확장 데이터를 표준 FS 아카이브로 읽어 SD의 새 폴더에 복사하고,
//! 그 사본을 같은 아카이브에 되돌려 쓴다. 폴더 구성과 `manifest.txt`는 C 관리 앱이 만든 백업과 같다.
//!
//! 복원의 안전장치: 백업 사본을 먼저 모두 검사 → 지금 세이브를 새 백업으로 떠 둠 → 쓰기 → 다시 읽어 대조 → 확정.
//! 시스템 세이브는 확정하기 전에는 원래 내용이 남으므로, 대조가 틀리면 확정하지 않고 닫는다.

use std::fs::File;
use std::io::Write;

use super::pkg::{Media, SaveSet};
use super::sha256::Sha256;
use super::util::{self, join};
use super::{check_cancel, Fail, Quiet, Report, Res};
use crate::fail;
use crate::plat::{Plat, SaveArchive, SaveKind};

pub const MAX_FILES: usize = 512;
const HEAD: &str = "# k3ee 세이브 백업";

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SaveFile {
    /// 백업 폴더 안 상대 경로(`system/…` 또는 `extdata/…`)
    pub path: String,
    pub size: u64,
    pub sha: [u8; 32],
}

impl SaveFile {
    fn kind(&self) -> SaveKind {
        if self.path.starts_with("system/") {
            SaveKind::System
        } else {
            SaveKind::Extdata
        }
    }

    /// 아카이브 안 경로("/meet.dat")
    fn inner(&self) -> &str {
        &self.path[self.path.find('/').unwrap_or(0)..]
    }
}

#[derive(Clone, Debug, Default)]
pub struct SaveBackup {
    pub folder: String,
    pub files: Vec<SaveFile>,
    pub bytes: u64,
}

/// 세이브를 다뤄도 되는지: 한국판 본체, 타이틀이 본체에 있음, 그 타이틀이 실행 중이 아님.
pub fn check(region_ok: bool, set: &SaveSet, plat: &mut dyn Plat) -> Res<()> {
    if !region_ok {
        fail!("한국판 본체가 아닙니다. 이 세이브 백업은 한국판 ｢{}｣ 기준입니다", set.label);
    }
    if plat.title_version(Media::Nand, set.title).is_none() {
        fail!("본체에 타이틀 {:016X}이 없습니다", set.title);
    }
    if plat.title_running(set.title) {
        fail!("그 소프트가 실행 중입니다. HOME 메뉴에서 소프트를 닫은 뒤 다시 하십시오");
    }
    Ok(())
}

fn walk(archive: &mut dyn SaveArchive, prefix: &str, dir: &str, depth: u32, out: &mut Vec<SaveFile>) -> Res<()> {
    if depth > 8 {
        fail!("세이브 안의 폴더가 너무 깊습니다");
    }
    for entry in archive.list(dir)? {
        let path = if dir == "/" { format!("/{}", entry.name) } else { format!("{dir}/{}", entry.name) };
        if entry.is_dir {
            walk(archive, prefix, &path, depth + 1, out)?;
        } else if out.len() >= MAX_FILES {
            fail!("세이브 파일이 너무 많습니다({MAX_FILES}개 넘음)");
        } else {
            out.push(SaveFile { path: format!("{prefix}{path}"), size: 0, sha: [0; 32] });
        }
    }
    Ok(())
}

fn measure(archive: &mut dyn SaveArchive, inner: &str) -> Res<(u64, [u8; 32])> {
    let mut hash = Sha256::new();
    let size = archive.read(inner, &mut |data| Ok(hash.update(data)))?;
    Ok((size, hash.finish()))
}

struct Archives {
    system: Option<Box<dyn SaveArchive>>,
    extdata: Option<Box<dyn SaveArchive>>,
}

impl Archives {
    fn open(set: &SaveSet, plat: &mut dyn Plat) -> Res<Archives> {
        Ok(Archives {
            system: if set.system_save != 0 { plat.save_open(SaveKind::System, set.system_save)? } else { None },
            extdata: if set.extdata != 0 { plat.save_open(SaveKind::Extdata, set.extdata)? } else { None },
        })
    }

    fn of(&mut self, kind: SaveKind) -> Option<&mut Box<dyn SaveArchive>> {
        match kind {
            SaveKind::System => self.system.as_mut(),
            SaveKind::Extdata => self.extdata.as_mut(),
        }
    }

    fn list(&mut self) -> Res<Vec<SaveFile>> {
        let mut files = Vec::new();
        if let Some(archive) = self.system.as_mut() {
            walk(archive.as_mut(), "system", "/", 0, &mut files)?;
        }
        if let Some(archive) = self.extdata.as_mut() {
            walk(archive.as_mut(), "extdata", "/", 0, &mut files)?;
        }
        Ok(files)
    }
}

fn simple_id(id: &str) -> bool {
    !id.is_empty() && id.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_')
}

/// 새 백업 폴더 이름: 같은 이름(완성본·만들던 것·지우던 것)이 있으면 -2, -3 … 으로 피한다.
pub fn fresh_folder(base: &str, stamp: &str) -> Res<String> {
    for n in 1..1000 {
        let dir = if n == 1 { format!("{base}/{stamp}") } else { format!("{base}/{stamp}-{n}") };
        if !util::exists(&dir) && !util::exists(&format!("{dir}.partial")) && !util::exists(&format!("{dir}.deleting")) {
            return Ok(dir);
        }
    }
    fail!("백업 폴더 이름을 정하지 못했습니다")
}

fn manifest_text(set: &SaveSet, stamp: &str, files: &[SaveFile], bytes: u64) -> String {
    let mut text = format!(
        "{HEAD}(읽기만 한 원본의 사본)\nset {}\ntitle {:016X}\nsystem_save {:08X}\nextdata {:08X}\nstamp {stamp}\nfiles {}\nbytes {bytes}\n",
        set.id,
        set.title,
        set.system_save,
        set.extdata,
        files.len()
    );
    for file in files {
        text.push_str(&format!("file {} {} {}\n", file.path, file.size, util::hex(&file.sha)));
    }
    text
}

fn copy_out(archive: &mut dyn SaveArchive, file: &mut SaveFile, folder: &str, done: &mut u64, total: u64, report: &dyn Report) -> Res<()> {
    let dst = join(folder, &file.path);
    util::mkdirs_for(&dst)?;
    let mut out = File::create(&dst).map_err(|e| Fail::Msg(format!("백업 파일을 만들 수 없습니다: {dst} ({e})")))?;
    if util::fault() {
        fail!("SD 카드에 쓰지 못했습니다(빈 공간·카드 상태를 확인하십시오) (시험)");
    }
    let mut hash = Sha256::new();
    let size = archive.read(file.inner(), &mut |data| {
        check_cancel(report)?;
        hash.update(data);
        out.write_all(data).map_err(|_| Fail::Msg("SD 카드에 쓰지 못했습니다(빈 공간·카드 상태를 확인하십시오)".into()))?;
        *done += data.len() as u64;
        report.progress(*done, total);
        Ok(())
    })?;
    out.flush().map_err(|_| Fail::Msg(format!("SD 카드에 쓰지 못했습니다: {dst}")))?;
    drop(out);
    file.size = size;
    file.sha = hash.finish();
    // 다시 읽기: SD에 쓴 것이 원본에서 읽은 바이트와 같은가
    if !matches!(util::sha_file(&dst), Ok((sha, written)) if written == size && sha == file.sha) {
        fail!("백업한 파일을 다시 읽어 보니 원본과 다릅니다: {}", file.path);
    }
    // 원본도 한 번 더 읽어 같은지 본다(읽는 사이 바뀌었으면 실패로 둔다)
    if measure(archive, file.inner())? != (file.size, file.sha) {
        fail!("원본 세이브가 읽는 사이 바뀌었습니다(게임을 끈 상태에서 다시 하십시오): {}", file.path);
    }
    Ok(())
}

/// `set`의 세이브를 `sd/k3ee/save-backup/<id>/<stamp>`에 복사한다. 본체에 세이브가 아직 없으면 None.
/// 실패하거나 멈추면 이번에 만들던 폴더만 지운다(전에 만든 백업은 건드리지 않는다).
pub fn backup(sd: &str, set: &SaveSet, stamp: &str, plat: &mut dyn Plat, report: &dyn Report) -> Res<Option<SaveBackup>> {
    snapshot(sd, set, stamp, plat, report, false)
}

pub(super) fn check_space(plat: &mut dyn Plat, bytes: u64) -> Res<()> {
    let needed = bytes.saturating_add(1 << 20);
    if plat.free_space(Media::Sd).is_some_and(|free| free < needed) {
        fail!("SD 카드의 빈 공간이 모자랍니다(세이브 백업에 {} 필요)", util::format_size(needed));
    }
    Ok(())
}

// 설치 직전에는 아카이브 부재와 열기 실패를 구별한다. 일반 백업은 원복 기준으로 승격하지 않는다.
pub(super) fn snapshot(sd: &str, set: &SaveSet, stamp: &str, plat: &mut dyn Plat, report: &dyn Report, baseline: bool) -> Res<Option<SaveBackup>> {
    if !simple_id(&set.id) {
        fail!("세이브 백업 이름이 잘못되었습니다: {}", set.id);
    }
    report.step(&format!("세이브 백업: {}", set.label));
    let mut archives = Archives::open(set, plat)?;
    let mut files = archives.list()?;
    if files.is_empty() && !baseline {
        return Ok(None);
    }
    // 크기를 먼저 재서 빈 공간을 본다(쓰기 전에 멈춘다)
    let mut bytes = 0;
    for file in &files {
        check_cancel(report)?;
        let archive = archives.of(file.kind()).unwrap();
        bytes += measure(archive.as_mut(), file.inner())?.0;
    }
    check_space(plat, bytes)?;
    let folder = fresh_folder(&format!("{sd}/k3ee/save-backup/{}", set.id), stamp)?;
    let partial = format!("{folder}.partial");
    util::mkdirs(&partial)?;
    let result = (|| -> Res<()> {
        let mut done = 0;
        for file in files.iter_mut() {
            check_cancel(report)?;
            let archive = archives.of(file.kind()).unwrap();
            copy_out(archive.as_mut(), file, &partial, &mut done, bytes, report)?;
            report.log(&format!("백업: {} ({}바이트)", file.path, file.size));
        }
        if files.iter().map(|f| f.size).sum::<u64>() != bytes {
            fail!("원본 세이브 크기가 읽는 사이 바뀌었습니다(게임을 끈 상태에서 다시 하십시오)");
        }
        let mut text = manifest_text(set, stamp, &files, bytes);
        if baseline {
            let state = |open: bool| if open { "open" } else { "absent" };
            text.push_str(&format!("baseline {} {}\n", state(archives.system.is_some()), state(archives.extdata.is_some())));
        }
        util::write_file(&join(&partial, "manifest.txt"), text.as_bytes())?;
        util::forget_dirs();
        util::cut_point();
        util::rename(&partial, &folder).map_err(|e| Fail::Msg(format!("백업 폴더 이름을 바꾸지 못했습니다: {folder} ({e})")))
    })();
    if let Err(e) = result {
        let _ = util::remove_tree(&partial); // 이번에 만든 것만 지운다
        return Err(e);
    }
    report.log(&format!("세이브 백업을 만들었습니다: {}", folder.trim_start_matches(sd).trim_start_matches('/')));
    Ok(Some(SaveBackup { folder, files, bytes }))
}

#[derive(Clone, Debug, Default)]
pub struct Manifest {
    pub baseline: Option<(bool, bool)>,
    pub set: String,
    pub title: u64,
    pub system_save: u32,
    pub extdata: u32,
    pub files: Vec<SaveFile>,
}

/// 백업 폴더의 `manifest.txt`를 읽는다.
pub fn read_manifest(folder: &str) -> Res<Manifest> {
    let bad = || Fail::Msg(format!("세이브 백업의 manifest.txt를 읽을 수 없습니다: {folder}"));
    let data = util::read_file(&join(folder, "manifest.txt"), 1 << 20)?;
    let text = String::from_utf8(data).map_err(|_| bad())?;
    let mut out = Manifest::default();
    let mut count = None;
    let mut bytes = None;
    let mut sum = 0u64;
    let mut paths = std::collections::BTreeSet::new();
    let mut lines = text.lines();
    if !lines.next().is_some_and(|line| line.starts_with("# k3ee ")) {
        return Err(bad());
    }
    for line in lines {
        let (key, value) = line.split_once(' ').ok_or_else(bad)?;
        match key {
            "baseline" => {
                let flag = |v| match v { "open" => Ok(true), "absent" => Ok(false), _ => Err(bad()) };
                let (a, b) = value.split_once(' ').ok_or_else(bad)?;
                if out.baseline.replace((flag(a)?, flag(b)?)).is_some() { return Err(bad()); }
            }
            "set" => out.set = value.to_string(),
            "title" => out.title = u64::from_str_radix(value, 16).map_err(|_| bad())?,
            "system_save" => out.system_save = u32::from_str_radix(value, 16).map_err(|_| bad())?,
            "extdata" => out.extdata = u32::from_str_radix(value, 16).map_err(|_| bad())?,
            "files" if count.is_none() => count = Some(value.parse::<usize>().map_err(|_| bad())?),
            "bytes" if bytes.is_none() => bytes = Some(value.parse::<u64>().map_err(|_| bad())?),
            "files" | "bytes" => return Err(bad()),
            "file" => {
                // 경로에는 빈칸이 있을 수 있다: 뒤에서부터 해시·크기를 뗀다
                let (rest, sha) = value.rsplit_once(' ').ok_or_else(bad)?;
                let (path, size) = rest.rsplit_once(' ').ok_or_else(bad)?;
                let inside = (path.starts_with("system/") || path.starts_with("extdata/")) && !path.split('/').any(|p| p.is_empty() || p == "." || p == "..");
                if !inside || path.contains(['\\', ':', '\0']) || out.files.len() >= MAX_FILES || !paths.insert(path.to_ascii_lowercase()) {
                    return Err(bad());
                }
                let size = size.parse().map_err(|_| bad())?;
                sum = sum.checked_add(size).ok_or_else(bad)?;
                out.files.push(SaveFile { path: path.to_string(), size, sha: util::unhex32(sha).ok_or_else(bad)? });
            }
            _ => {}
        }
    }
    if out.set.is_empty() || (out.files.is_empty() && out.baseline.is_none()) || count != Some(out.files.len()) || bytes != Some(sum) {
        return Err(bad());
    }
    Ok(out)
}

/// 백업 사본이 기록과 같은지 모두 읽어 본다.
pub fn verify(folder: &str, report: &dyn Report) -> Res<Manifest> {
    let manifest = read_manifest(folder)?;
    for prefix in ["system", "extdata"] {
        let dir = join(folder, prefix);
        if util::is_dir(&dir) {
            for (rel, _) in util::walk_files(&dir)? {
                let path = format!("{prefix}/{rel}");
                if !manifest.files.iter().any(|file| file.path == path) {
                    fail!("백업 목록에서 빠진 파일이 있습니다: {path}");
                }
            }
        }
    }
    let total: u64 = manifest.files.iter().map(|f| f.size).sum();
    let mut done = 0;
    for file in &manifest.files {
        check_cancel(report)?;
        report.progress(done, total);
        if !matches!(util::sha_file(&join(folder, &file.path)), Ok((sha, size)) if size == file.size && sha == file.sha) {
            fail!("백업 사본이 손상됐습니다(기록과 다름): {}", file.path);
        }
        done += file.size;
    }
    Ok(manifest)
}

pub fn verify_for(set: &SaveSet, folder: &str, report: &dyn Report) -> Res<Manifest> {
    let manifest = verify(folder, report)?;
    if manifest.set != set.id || manifest.title != set.title || manifest.system_save != set.system_save || manifest.extdata != set.extdata {
        fail!("이 백업은 ｢{}｣의 것이 아닙니다", set.label);
    }
    Ok(manifest)
}

/// 한쪽만 덮으면 정발 광장이 다른 쪽을 초기화할 수 있다(T73).
pub fn check_restore_pair(set: &str, files: &[SaveFile]) -> Res<()> {
    if set == "plaza" && (!files.iter().any(|f| f.path == "system/meet.dat") || !files.iter().any(|f| f.kind() == SaveKind::Extdata)) {
        fail!("광장 시스템 세이브와 확장 데이터가 함께 있는 백업을 선택하십시오.");
    }
    Ok(())
}

pub(super) fn check_baseline(m: &Manifest) -> Res<()> {
    let Some((system, ext)) = m.baseline else { return check_restore_pair(&m.set, &m.files); };
    let has_system = m.files.iter().any(|f| f.kind() == SaveKind::System);
    if m.set != "plaza" || (!ext && m.files.iter().any(|f| f.kind() == SaveKind::Extdata))
        || (has_system && (!system || !m.files.iter().any(|f| f.path == "system/meet.dat"))) {
        fail!("광장 설치 전 기록과 백업 파일 구성이 다릅니다.");
    }
    Ok(())
}

pub(super) fn preflight(set: &SaveSet, m: &Manifest, plat: &mut dyn Plat) -> Res<()> {
    let mut archives = Archives::open(set, plat)?;
    for file in &m.files {
        if archives.of(file.kind()).is_none() {
            fail!("복원 대상 세이브를 열 수 없어 설치 상태를 유지합니다.");
        }
    }
    Ok(())
}

fn write_in(archive: &mut dyn SaveArchive, folder: &str, file: &SaveFile, done: &mut u64, total: u64, report: &dyn Report) -> Res<()> {
    let src = join(folder, &file.path);
    let mut input = File::open(&src).map_err(|e| Fail::Msg(format!("백업 파일을 열 수 없습니다: {src} ({e})")))?;
    // 폴더가 없으면 만든다("/a/b/c.dat" → "/a", "/a/b")
    let inner = file.inner();
    let mut at = 1;
    while let Some(next) = inner[at..].find('/') {
        archive.mkdir(&inner[..at + next])?;
        at += next + 1;
    }
    archive.write(inner, file.size, &mut |buffer| {
        check_cancel(report)?;
        let got = util::read_full(&mut input, buffer).map_err(|e| Fail::Msg(format!("백업 파일을 읽지 못했습니다: {src} ({e})")))?;
        *done += got as u64;
        report.progress(*done, total);
        Ok(got)
    })
}

fn apply_backup(set: &SaveSet, folder: &str, files: &[SaveFile], kinds: u8, plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
    let total: u64 = files.iter().map(|f| f.size).sum();
    let mut done = 0;
    let mut archives = Archives::open(set, plat)?;
    let current = archives.list()?;
    for (bit, kind) in [(1, SaveKind::Extdata), (2, SaveKind::System)] {
        if kinds & bit == 0 {
            continue;
        }
        let Some(archive) = archives.of(kind) else {
            fail!("본체에 되돌릴 세이브 아카이브가 없습니다: {}", set.label);
        };
        let wanted: Vec<&SaveFile> = files.iter().filter(|f| f.kind() == kind).collect();
        for file in &wanted {
            check_cancel(report)?;
            write_in(archive.as_mut(), folder, file, &mut done, total, report)?;
        }
        for old in current.iter().filter(|f| f.kind() == kind && !wanted.iter().any(|w| w.path == f.path)) {
            check_cancel(report)?;
            archive.delete(old.inner())?;
            report.log(&format!("지움: {}(백업에 없던 파일)", old.path));
        }
        // 확정하기 전에 다시 읽어 대조한다
        for file in &wanted {
            if measure(archive.as_mut(), file.inner())? != (file.size, file.sha) {
                fail!("복원한 세이브를 다시 읽어 보니 백업과 다릅니다: {}", file.path);
            }
        }
        let mut actual = Vec::new();
        walk(archive.as_mut(), if bit == 1 { "extdata" } else { "system" }, "/", 0, &mut actual)?;
        if actual.len() != wanted.len() || actual.iter().any(|a| !wanted.iter().any(|w| w.path == a.path)) {
            fail!("복원한 세이브 파일 목록이 백업과 다릅니다.");
        }
        archive.commit()?;
        for file in &wanted {
            report.log(&format!("복원: {} ({}바이트)", file.path, file.size));
        }
    }
    Ok(())
}

fn recovery_path(sd: &str, id: &str) -> String {
    format!("{sd}/k3ee/save-backup/{id}/restore.txt")
}

fn recovery_record(sd: &str, id: &str) -> Res<Option<(u8, String)>> {
    let path = recovery_path(sd, id);
    if !util::exists(&path) {
        return Ok(None);
    }
    let data = util::read_file(&path, 256)?;
    if let Some((mask, name)) = std::str::from_utf8(&data).ok().and_then(|s| s.trim().split_once(' ')) {
        if let Ok(mask @ 1..=3) = mask.parse::<u8>() {
            if simple_id(name) {
                return Ok(Some((mask, name.to_string())));
            }
        }
    }
    fail!("세이브 복구 기록을 확인하지 못했습니다: {path}");
}

pub fn recovery_uses(sd: &str, id: &str, name: &str) -> Res<bool> {
    Ok(recovery_record(sd, id)?.is_some_and(|(_, backup)| backup == name))
}

fn recover(sd: &str, set: &SaveSet, kinds: u8, name: &str, plat: &mut dyn Plat) -> Res<()> {
    let folder = format!("{sd}/k3ee/save-backup/{}/{name}", set.id);
    let files = if name == "-" { Vec::new() } else { verify_for(set, &folder, &Quiet)?.files };
    // 전부 비어 있었던 아카이브라면, 복원 시도 중 새로 만든 파일을 뺀다.
    apply_backup(set, &folder, &files, kinds, plat, &Quiet)?;
    util::remove_file(&recovery_path(sd, &set.id))
}

/// 쓰기 직전의 사본을 남긴다. 실패하면 즉시 복구하고, 그 복구까지 실패하면 다음 시도를 위해 기록을 둔다.
pub fn restore(sd: &str, set: &SaveSet, folder: &str, stamp: &str, region_ok: bool, plat: &mut dyn Plat, report: &dyn Report) -> Res<Option<String>> {
    restore_inner(sd, set, folder, stamp, region_ok, plat, report, false)
}

pub(super) fn restore_inner(sd: &str, set: &SaveSet, folder: &str, stamp: &str, region_ok: bool, plat: &mut dyn Plat, report: &dyn Report, baseline: bool) -> Res<Option<String>> {
    check(region_ok, set, plat)?;
    report.step("백업 사본을 확인하는 중");
    let manifest = verify_for(set, folder, report)?;
    if baseline { check_baseline(&manifest)?; } else { check_restore_pair(&set.id, &manifest.files)?; }
    if let Some((kinds, name)) = recovery_record(sd, &set.id)? {
        report.step("중단된 세이브 복구를 마치는 중");
        recover(sd, set, kinds, &name, plat)?;
    }
    let mut kinds = 0;
    {
        let mut archives = Archives::open(set, plat)?;
        // 원래 파일이 없었던 광장도 새로 생긴 파일을 먼저 백업하고 빈 파일 목록으로 복원한다.
        if baseline && manifest.baseline.is_some() {
            if archives.extdata.is_some() { kinds |= 1; }
            if archives.system.is_some() { kinds |= 2; }
        }
        for file in &manifest.files {
            let kind = file.kind();
            if archives.of(kind).is_none() {
                fail!("본체에 이 소프트의 세이브가 아직 없습니다. 소프트를 한 번 실행해 세이브를 만든 뒤 복원하십시오");
            }
            kinds |= if kind == SaveKind::Extdata { 1 } else { 2 };
        }
    }
    if kinds == 0 { return Ok(None); }
    let kept = backup(sd, set, stamp, plat, report)?.map(|b| b.folder);
    if let Some(path) = &kept { verify_for(set, path, report)?; }
    check_cancel(report)?;
    let name = kept.as_deref().and_then(|p| p.rsplit('/').next()).unwrap_or("-");
    let pending = recovery_path(sd, &set.id);
    util::write_file(&pending, format!("{kinds} {name}\n").as_bytes())?;
    report.step(&format!("세이브 복원: {}", set.label));
    if let Err(error) = apply_backup(set, folder, &manifest.files, kinds, plat, report) {
        report.step("복원 직전 세이브로 다시 되돌리는 중");
        if let Err(recovery) = recover(sd, set, kinds, name, plat) {
            fail!("세이브 복원에 실패했고 직전 상태도 아직 복구하지 못했습니다: {} / {}. SD의 백업과 복구 기록을 보관하고 같은 메뉴에서 다시 시도하십시오.", error.text(), recovery.text());
        }
        report.log("복원 직전 세이브로 되돌렸습니다.");
        return Err(error);
    }
    util::remove_file(&pending)?;
    Ok(kept)
}
