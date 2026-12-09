//! SD에 쌓인 이 도구의 백업을 다룬다: 목록, 내용이 같은 백업 찾기, 지우기, 패치 백업 되돌리기.
//! - 패치 백업: `k3ee/backup/<때>/luma/…` — 패치를 올리거나 치울 때 옮겨 둔 원래 파일.
//! - 세이브 백업: `k3ee/save-backup/<묶음>/<때>/` — `manifest.txt`가 있는 세이브 사본(복원은 savebak).
//! 이 도구가 만든 폴더(표식이 있는 것)만 목록에 올리고, 그것만 지운다.

use super::feature::Tool;
use super::pkg::Package;
use super::savebak;
use super::sha256::Sha256;
use super::util::{self, join};
use super::{check_cancel, Fail, Report, Res};
use crate::fail;

const DELETING: &str = ".deleting";

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Backup {
    /// 세이브 묶음 ID. 패치 백업은 빈 문자열
    pub set: String,
    pub name: String,
    /// 지우다 만 폴더(다시 지우기만 할 수 있다)
    pub deleting: bool,
}

/// "YYYYMMDD-HHMMSS" 또는 "backup"(시계를 읽지 못했을 때)의 길이. 아니면 0.
fn stamp_length(name: &str) -> usize {
    let b = name.as_bytes();
    if name.starts_with("backup") {
        6
    } else if b.len() >= 15 && b[8] == b'-' && b[..8].iter().all(u8::is_ascii_digit) && b[9..15].iter().all(u8::is_ascii_digit) {
        15
    } else {
        0
    }
}

fn snapshot_name(name: &str) -> bool {
    let base = stamp_length(name);
    let rest = &name[base.min(name.len())..];
    base != 0 && (rest.is_empty() || (rest.len() >= 2 && rest.len() <= 4 && rest.starts_with('-') && rest[1..].bytes().all(|b| b.is_ascii_digit())))
}

fn root(sd: &str, set: &str) -> String {
    if set.is_empty() {
        join(sd, "k3ee/backup")
    } else {
        format!("{sd}/k3ee/save-backup/{set}")
    }
}

impl Backup {
    pub fn path(&self, sd: &str) -> String {
        format!("{}/{}{}", root(sd, &self.set), self.name, if self.deleting { DELETING } else { "" })
    }

    /// 화면에 보이는 때("2026-12-04 20:19")
    pub fn when(&self) -> String {
        let n = &self.name;
        if stamp_length(n) == 15 {
            format!("{}-{}-{} {}:{}", &n[..4], &n[4..6], &n[6..8], &n[9..11], &n[11..13])
        } else {
            n.clone()
        }
    }

    fn order(&self) -> (bool, &str, u32) {
        let base = stamp_length(&self.name);
        let serial = self.name[base..].trim_start_matches('-').parse().unwrap_or(1);
        (base == 15, &self.name[..base], serial)
    }
}

/// 이 도구가 만든 백업 폴더인가.
fn managed(path: &str, item: &Backup) -> bool {
    if !util::is_dir(path) {
        return false;
    }
    if item.deleting {
        return true;
    }
    if item.set.is_empty() {
        return util::is_dir(&join(path, "luma"));
    }
    let Ok(data) = util::read_file(&join(path, "manifest.txt"), 1 << 20) else {
        return false;
    };
    let text = String::from_utf8_lossy(&data);
    let mut lines = text.lines();
    lines.next().is_some_and(|l| l.starts_with("# k3ee ")) && lines.next() == Some(format!("set {}", item.set).as_str())
}

/// 백업 목록(새것부터).
pub fn list(sd: &str, pkg: &Package) -> Res<Vec<Backup>> {
    let mut out = Vec::new();
    let sets = std::iter::once("").chain(pkg.saves.iter().map(|s| s.id.as_str()));
    for set in sets {
        let dir = root(sd, set);
        if !util::is_dir(&dir) {
            continue;
        }
        for entry in util::list_dir(&dir)? {
            let deleting = entry.name.ends_with(DELETING);
            let name = entry.name.strip_suffix(DELETING).unwrap_or(&entry.name);
            if !entry.is_dir || name.len() >= 32 || !snapshot_name(name) {
                continue;
            }
            let item = Backup { set: set.to_string(), name: name.to_string(), deleting };
            if managed(&item.path(sd), &item) {
                out.push(item);
            }
        }
    }
    out.sort_by(|a, b| b.order().cmp(&a.order()).then_with(|| a.set.cmp(&b.set)));
    Ok(out)
}

fn find(sd: &str, item: &Backup) -> Res<String> {
    let path = item.path(sd);
    if !snapshot_name(&item.name) || !managed(&path, item) {
        fail!("이 도구의 백업 폴더를 찾지 못했습니다: {path}");
    }
    Ok(path)
}

/// 백업 하나를 지운다. 먼저 이름을 바꿔 두므로 지우다 꺼져도 반쯤 남은 백업이 온전한 것처럼 보이지 않는다.
fn in_use(sd: &str, pkg: &Package, item: &Backup) -> Res<bool> {
    Ok(!item.set.is_empty() && (savebak::recovery_uses(sd, &item.set, &item.name)?
        || super::forge::save_in_use(sd, pkg, &item.set, &item.name)?))
}

pub fn delete(sd: &str, pkg: &Package, item: &Backup) -> Res<()> {
    let path = find(sd, item)?;
    if in_use(sd, pkg, item)? {
        fail!("되돌리기에 쓰는 백업입니다. 복구를 마치기 전에는 지울 수 없습니다.");
    }
    if item.deleting {
        return util::remove_tree(&path);
    }
    let moved = format!("{path}{DELETING}");
    util::forget_dirs();
    if util::exists(&moved) || std::fs::rename(&path, &moved).is_err() {
        fail!("삭제할 백업 폴더를 준비하지 못했습니다: {path}");
    }
    util::remove_tree(&moved)
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Info {
    pub files: usize,
    pub bytes: u64,
    /// 내용 지문: 파일 경로·크기·해시가 모두 같으면 같은 값
    pub print: [u8; 32],
}

/// 백업의 파일 수·크기·내용 지문. 세이브 백업은 기록(manifest)에서, 패치 백업은 파일을 읽어 구한다.
pub fn info(sd: &str, item: &Backup, report: &dyn Report) -> Res<Info> {
    let path = find(sd, item)?;
    let mut lines: Vec<String> = Vec::new();
    let mut bytes = 0;
    if !item.set.is_empty() && !item.deleting {
        for file in super::savebak::read_manifest(&path)?.files {
            bytes += file.size;
            lines.push(format!("{} {} {}", file.path, file.size, util::hex(&file.sha)));
        }
    } else {
        for (rel, size) in util::walk_files(&path)? {
            check_cancel(report)?;
            let (sha, _) = util::sha_file(&join(&path, &rel))?;
            bytes += size;
            lines.push(format!("{rel} {size} {}", util::hex(&sha)));
        }
    }
    lines.sort();
    let mut hash = Sha256::new();
    hash.update(item.set.as_bytes());
    for line in &lines {
        hash.update(b"\n");
        hash.update(line.as_bytes());
    }
    Ok(Info { files: lines.len(), bytes, print: hash.finish() })
}

/// 내용이 같은 백업끼리 묶는다. 묶음마다 가장 새것이 맨 앞이고, 나머지가 지워도 되는 중복이다.
/// (목록의 번호 묶음, 중복이 차지하는 바이트)
pub fn duplicates(sd: &str, pkg: &Package, items: &[Backup], report: &dyn Report) -> Res<(Vec<Vec<usize>>, u64)> {
    let mut groups: Vec<([u8; 32], u64, Vec<usize>)> = Vec::new();
    for (i, item) in items.iter().enumerate() {
        check_cancel(report)?;
        report.step(&format!("백업 비교: {} ({}/{})", item.name, i + 1, items.len()));
        if item.deleting || in_use(sd, pkg, item)? {
            continue;
        }
        let Ok(found) = info(sd, item, report) else {
            check_cancel(report)?;
            continue; // 읽을 수 없는 백업은 중복으로 치지 않는다
        };
        match groups.iter_mut().find(|g| g.0 == found.print) {
            Some(group) => group.2.push(i),
            None => groups.push((found.print, found.bytes, vec![i])),
        }
    }
    let wasted = groups.iter().map(|g| g.1 * (g.2.len() as u64 - 1)).sum();
    Ok((groups.into_iter().filter(|g| g.2.len() > 1).map(|g| g.2).collect(), wasted))
}

/// 중복 묶음에서 가장 새것만 남기고 지운다. 지운 수를 돌려준다.
pub fn prune(sd: &str, pkg: &Package, items: &[Backup], groups: &[Vec<usize>], report: &dyn Report) -> Res<usize> {
    let mut removed = 0;
    for group in groups {
        let keep = &items[group[0]];
        if !keep.set.is_empty() {
            let set = pkg.find_save(&keep.set).ok_or_else(|| Fail::Msg("세이브 종류를 확인할 수 없습니다.".into()))?;
            savebak::verify_for(set, &keep.path(sd), report)?;
        }
        let kept = info(sd, keep, report)?;
        for &i in &group[1..] {
            check_cancel(report)?;
            report.step(&format!("지우는 중: {}", items[i].name));
            if !items[i].set.is_empty() {
                savebak::verify(&items[i].path(sd), report)?;
            }
            if kept != info(sd, &items[i], report)? {
                fail!("비교한 뒤 백업 내용이 달라졌습니다. 중복을 다시 확인하십시오.");
            }
            delete(sd, pkg, &items[i])?;
            report.log(&format!("지움: {}(｢{}｣과 내용이 같음)", items[i].name, items[group[0]].name));
            removed += 1;
        }
    }
    Ok(removed)
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Restored {
    pub copied: usize,
    pub same: usize,
    pub kept: usize,
}

/// 패치 백업의 파일을 원래 자리로 되돌린다. 있는 파일은 덮어쓰지 않고, 켜 둔 패치가 있는 폴더는 건너뛴다
/// (그 폴더의 원래 파일은 기능을 끌 때 이 도구가 되돌린다).
pub fn restore_patch(tool: &Tool, item: &Backup, report: &dyn Report) -> Res<Restored> {
    let sd = &tool.env.sd;
    if !item.set.is_empty() || item.deleting {
        return Err(Fail::Msg("패치 백업이 아닙니다".into()));
    }
    let path = find(sd, item)?;
    let files = util::walk_files(&path)?;
    let total: u64 = files.iter().map(|f| f.1).sum();
    let (mut out, mut done) = (Restored::default(), 0u64);
    for (rel, size) in files {
        check_cancel(report)?;
        report.progress(done, total);
        done += size;
        let name = rel.rsplit('/').next().unwrap_or("");
        // 이 도구의 장부(보관본·기록)는 되돌리지 않는다: 지금 상태와 어긋나면 병합을 그르친다
        if !rel.starts_with("luma/") || name.ends_with(super::luma::BASE_SUFFIX) || (name.starts_with(".k3ee-") && name.ends_with(".json")) {
            out.kept += 1;
            continue;
        }
        let busy = tool.pkg.modules.iter().zip(&tool.state.mods).any(|(m, s)| {
            let on = s.frags_wanted != 0 || s.files_recorded != 0 || s.code_recorded;
            let dir = if m.sysmodule { format!("luma/sysmodules/{:016X}.", m.luma_tid) } else { format!("luma/titles/{:016X}/", m.luma_tid) };
            on && rel.starts_with(&dir)
        });
        if busy {
            report.log(&format!("남김: {rel} - 이 자리에 켜 둔 패치가 있습니다(기능을 끄면 원래 파일이 돌아옵니다)"));
            out.kept += 1;
            continue;
        }
        // 새 버전을 만들어 설치하며 치운 옛 패치 폴더: 되돌리면 새 버전이 켜지지 않는다
        let replaced = tool.pkg.forges.iter().zip(&tool.state.forges).any(|(f, s)| {
            s.items.iter().any(|i| i.done) && f.stale.iter().any(|tid| rel.starts_with(&format!("luma/titles/{tid:016X}/")))
        });
        if replaced {
            report.log(&format!("남김: {rel} - 새 버전을 설치하며 치운 옛 패치입니다(되돌리려면 먼저 그 소프트를 원래대로 되돌리십시오)"));
            out.kept += 1;
            continue;
        }
        let (src, dst) = (join(&path, &rel), join(sd, &rel));
        if util::exists(&dst) {
            if util::sha_file(&src)? == util::sha_file(&dst)? {
                out.same += 1;
            } else {
                report.log(&format!("남김: {rel} - 그 자리에 다른 파일이 있습니다(덮어쓰지 않음)"));
                out.kept += 1;
            }
            continue;
        }
        util::copy_plain(&src, &dst, None)?;
        report.log(&format!("되돌림: {rel}"));
        out.copied += 1;
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn snapshot_names() {
        for good in ["20261204-201944", "20261204-201944-2", "20261204-201944-999", "backup", "backup-3"] {
            assert!(snapshot_name(good), "{good}");
        }
        for bad in ["", "2026", "20261204-201944-", "20261204-201944-1000", "20261204_201944", "backupx", "other"] {
            assert!(!snapshot_name(bad), "{bad}");
        }
        let item = Backup { set: String::new(), name: "20261204-201944-2".into(), deleting: false };
        assert_eq!(item.when(), "2026-12-04 20:19");
        assert_eq!(item.order(), (true, "20261204-201944", 2));
    }
}
