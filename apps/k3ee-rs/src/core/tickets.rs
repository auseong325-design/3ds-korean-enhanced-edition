//! 티켓 보존: 타이틀을 설치·삭제하기 전에 그 타이틀의 티켓을 SD에 떠 두고, 남의 티켓은 지우지 않으며,
//! 되돌릴 때는 설치 전의 티켓 구성으로 돌려놓는다.
//!
//! 왜: e숍에서 구입한 소프트·추가 콘텐츠의 티켓은 그 본체에만 발급된 닌텐도 서명본이라 다시 만들 수 없다.
//! 흔한 설치 순서(타이틀과 티켓을 모두 지우고 설치)를 따르면 그 티켓이 사라지고, 되찾는 길은 닌텐도 서버뿐이다.
//!
//! - 티켓 사본: `sdmc:/k3ee/tickets/<타이틀 ID>/<티켓 ID>-<해시 앞 8자리>.tik` (본체에 든 바이트 그대로)
//! - 기록: 같은 폴더의 `journal.txt` — 이 도구가 그 타이틀을 처음 건드리기 전의 티켓 목록과, 이 도구가 넣은 티켓 ID
//!
//! 본체 귀속 티켓(본체 ID가 적힌 것)은 **서명이 확인된 사본이 SD에 있을 때만** 다음으로 넘어간다.

use super::sha256::sha256;
use super::ticket::{self, Db};
use super::util::{self, join};
use super::{Report, Res};
use crate::fail;
use crate::plat::Plat;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Kept {
    pub id: u64,
    /// SD에 둔 사본의 SHA-256. 사본을 뜨지 못했으면 None
    pub sha: Option<[u8; 32]>,
    pub signed: bool,
    /// 본체 ID가 적힌 티켓
    pub personal: bool,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Journal {
    /// 이 도구가 건드리기 전에 있던 티켓
    pub before: Vec<Kept>,
    /// `before`가 그때의 전부다(본체의 목록과 대조했다)
    pub complete: bool,
    /// 이 도구가 넣은 티켓 ID(CIA에 든 것)
    pub added: Vec<u64>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    /// 티켓을 한 장씩 다룰 수 있다(am:net): 남의 티켓은 그대로 둔다
    Selective,
    /// 한 장씩 다룰 수 없다: 타이틀의 티켓을 모두 지우고 설치한다. 잃으면 안 되는 티켓이 없을 때만 고른다
    Bulk,
}

/// 설치 직전의 상태.
#[derive(Clone, Debug)]
pub struct Guard {
    pub mode: Mode,
    /// 지금 본체에 있는 그 타이틀의 티켓
    pub present: Vec<Kept>,
    /// `present`가 모두 SD에 사본으로 있다(잠시 지웠다가 다시 넣을 수 있다)
    pub all_saved: bool,
    /// 기록에는 있는데 지금 본체에 없는 설치 전 티켓(지난 설치가 도중에 끊겼다): 설치 뒤에 사본으로 다시 넣는다
    pub owed: Vec<Kept>,
}

pub fn dir(sd: &str, tid: u64) -> String {
    format!("{sd}/k3ee/tickets/{tid:016X}")
}

fn journal_path(sd: &str, tid: u64) -> String {
    join(&dir(sd, tid), "journal.txt")
}

fn pending_path(sd: &str, tid: u64) -> String {
    join(&dir(sd, tid), "journal.next")
}

fn ticket_path(sd: &str, tid: u64, id: u64, sha: &[u8; 32]) -> String {
    format!("{}/{id:016X}-{}.tik", dir(sd, tid), util::hex(&sha[..4]))
}

impl Journal {
    fn encode(&self) -> String {
        let mut out = String::from("k3ee-tickets 1\n");
        for k in &self.before {
            let sha = k.sha.map_or_else(|| "-".to_string(), |s| util::hex(&s));
            out.push_str(&format!("before {:016X} {sha} {} {}\n", k.id, if k.signed { "signed" } else { "unsigned" }, if k.personal { "personal" } else { "common" }));
        }
        out.push_str(if self.complete { "complete\n" } else { "incomplete\n" });
        for id in &self.added {
            out.push_str(&format!("added {id:016X}\n"));
        }
        out
    }

    fn decode(text: &str) -> Option<Journal> {
        let mut lines = text.lines();
        if lines.next()? != "k3ee-tickets 1" {
            return None;
        }
        let mut out = Journal::default();
        for line in lines {
            let f: Vec<&str> = line.split(' ').collect();
            match f.as_slice() {
                ["before", id, sha, signed, personal] => out.before.push(Kept {
                    id: u64::from_str_radix(id, 16).ok()?,
                    sha: if *sha == "-" { None } else { Some(util::unhex32(sha)?) },
                    signed: *signed == "signed",
                    personal: *personal == "personal",
                }),
                ["complete"] => out.complete = true,
                ["incomplete"] => out.complete = false,
                ["added", id] => out.added.push(u64::from_str_radix(id, 16).ok()?),
                [""] => {}
                _ => return None,
            }
        }
        Some(out)
    }
}

pub fn load(sd: &str, tid: u64) -> Res<Option<Journal>> {
    let pending = pending_path(sd, tid);
    let path = if util::exists(&pending) { pending } else { journal_path(sd, tid) };
    if !util::exists(&path) {
        return Ok(None);
    }
    let data = util::read_file(&path, 1 << 20)?;
    match String::from_utf8(data).ok().as_deref().and_then(Journal::decode) {
        Some(journal) => Ok(Some(journal)),
        None => fail!("티켓 기록 파일을 읽을 수 없습니다: {path}"),
    }
}

fn settle_pending(sd: &str, tid: u64) -> Res<()> {
    let pending = pending_path(sd, tid);
    if !util::exists(&pending) {
        return Ok(());
    }
    let path = journal_path(sd, tid);
    util::cut_point();
    if util::rename(&pending, &path).is_ok() {
        return Ok(());
    }
    // FAT에서는 덮어쓰는 이름 바꾸기가 실패한다. 다음 기록을 남긴 채 기존 이름을 비운다.
    util::remove_file(&path)?;
    util::cut_point();
    util::rename(&pending, &path)
        .map_err(|e| super::Fail::Msg(format!("티켓 기록을 확정하지 못했습니다: {pending} ({e})")))
}

fn store(sd: &str, tid: u64, journal: &Journal) -> Res<()> {
    settle_pending(sd, tid)?;
    util::write_file(&pending_path(sd, tid), journal.encode().as_bytes())?;
    settle_pending(sd, tid)
}

/// 본체의 티켓 데이터베이스에서 그 타이틀의 티켓을 모두 읽는다.
pub fn read_db(plat: &mut dyn Plat, tid: u64) -> Res<Vec<Vec<u8>>> {
    let mut file = plat.nand_open(ticket::DB_PATH)?;
    let mut db = Db::open(file.as_mut())?;
    db.tickets(tid)
}

/// 사본을 SD에 쓰고 다시 읽어 확인한다. 같은 사본이 있으면 그대로 둔다.
fn save(sd: &str, tid: u64, id: u64, data: &[u8]) -> Res<[u8; 32]> {
    let sha = sha256(data);
    let path = ticket_path(sd, tid, id, &sha);
    let same = |path: &str| util::read_file(path, ticket::TICKET_MAX as u64).is_ok_and(|kept| kept == data);
    if !same(&path) {
        if let Err(e) = util::write_file(&path, data) {
            fail!("티켓 사본을 SD 카드에 쓰지 못했습니다({})", e.text());
        }
        if !same(&path) {
            fail!("티켓 사본을 SD 카드에 쓰지 못했습니다(다시 읽은 내용이 다름): {path}");
        }
    }
    Ok(sha)
}

/// 지난번에 떠 둔 사본(기록에 있는 것)을 다시 읽어 확인한다: 해시가 기록과 같고, 그 타이틀·그 번호의 티켓이어야 한다.
/// 본체 귀속 티켓은 번호가 같으면 같은 티켓이므로(닌텐도 서명본), 서명이 확인된 사본이 있으면 데이터베이스를 다시 읽지 않아도 된다.
fn saved_copy(sd: &str, tid: u64, id: u64) -> Option<Kept> {
    let journal = load(sd, tid).ok()??;
    journal.before.iter().filter(|k| k.id == id).find_map(|k| {
        let sha = k.sha?;
        let data = util::read_file(&ticket_path(sd, tid, id, &sha), ticket::TICKET_MAX as u64).ok()?;
        let head = ticket::parse(&data)?;
        (sha256(&data) == sha && head.tid == tid && head.id == id).then_some(Kept { id, sha: Some(sha), signed: head.signed, personal: head.console != 0 })
    })
}

/// 기록에 적을 티켓 이름. 구입 티켓의 번호는 본체·계정에 묶인 값이라 기록(사용자가 남에게 보여 줄 수 있다)에는 끝 네 자리만 적는다.
fn label(tid: u64, id: u64) -> String {
    if id == 0 {
        format!("{tid:016X}, 번호 0")
    } else {
        format!("{tid:016X}, 번호 끝 {:04X}", id & 0xFFFF)
    }
}

fn same_ids(a: &[u64], b: &[u64]) -> bool {
    let (mut a, mut b) = (a.to_vec(), b.to_vec());
    a.sort_unstable();
    a.dedup();
    b.sort_unstable();
    b.dedup();
    a == b
}

/// 사본을 SD에 확인하되, 타이틀이나 설치 시작 기록은 바꾸지 않는다.
fn inspect(sd: &str, tid: u64, plat: &mut dyn Plat, report: &dyn Report) -> Res<Guard> {
    let ids = plat.ticket_ids(tid);
    let personal: Option<Vec<u64>> = plat.personal_tickets().map(|all| all.into_iter().filter(|(t, _)| *t == tid).map(|(_, id)| id).collect());
    let stop = |why: &str| -> String {
        format!(
            "타이틀 {tid:016X}에 이 본체에만 발급된 티켓(닌텐도 e숍에서 받은 것)이 있는데 {why}. 그 티켓을 잃지 않도록 설치를 시작하지 않았습니다(본체는 바뀌지 않았습니다)"
        )
    };
    let mut present: Vec<Kept> = Vec::new();
    let mut all_saved = true;
    // 본체가 있다고 답한 티켓(전체 목록 + 본체 귀속 목록)
    let known: Vec<u64> = ids.iter().flatten().chain(personal.iter().flatten()).copied().collect();
    match read_db(plat, tid) {
        Ok(found) => {
            for data in &found {
                let Some(head) = ticket::parse(data) else {
                    fail!("티켓 데이터베이스에서 읽은 티켓의 형식이 이상합니다({tid:016X})");
                };
                let precious = personal.as_ref().map_or(head.console != 0, |list| list.contains(&head.id));
                if precious && !head.signed {
                    fail!("{}", stop("데이터베이스에서 읽은 사본의 서명이 확인되지 않습니다"));
                }
                let sha = save(sd, tid, head.id, data)?;
                present.push(Kept { id: head.id, sha: Some(sha), signed: head.signed, personal: head.console != 0 });
            }
            // 본체는 있다고 하는데 데이터베이스에서 못 읽은 티켓(본체가 파일에 아직 적지 않았을 수 있다): 지난번에 떠 둔 사본이 있으면 그것으로 친다
            for id in &known {
                if !present.iter().any(|k| k.id == *id) {
                    present.extend(saved_copy(sd, tid, *id));
                }
            }
            let read: Vec<u64> = present.iter().map(|k| k.id).collect();
            if let Some(list) = &personal {
                if list.iter().any(|id| !present.iter().any(|k| k.id == *id && k.signed)) {
                    fail!("{}", stop("티켓 데이터베이스에서 찾지 못했습니다"));
                }
            }
            if let Some(ids) = &ids {
                if !same_ids(ids, &read) {
                    // 본체가 아는 목록과 읽은 것이 다르다. 어느 것이 본체 귀속인지 본체가 답해 줬고 그 티켓들의 사본이 확인돼 있을 때만(위) 계속한다
                    if personal.is_none() {
                        fail!("티켓 데이터베이스에서 읽은 목록이 본체가 답한 목록과 다릅니다({tid:016X}). 티켓을 잃지 않도록 설치를 시작하지 않았습니다");
                    }
                    for id in ids.iter().filter(|id| !read.contains(id)) {
                        present.push(Kept { id: *id, sha: None, signed: false, personal: false });
                    }
                    present.retain(|k| ids.contains(&k.id));
                    all_saved = present.iter().all(|k| k.sha.is_some());
                }
            }
        }
        Err(error) => {
            // 데이터베이스를 읽지 못했다: 본체 귀속 티켓이 없다는 것이 확실할 때만 사본 없이 간다
            let reason = error.text().to_string();
            // 지난번에 떠 둔 사본으로 확인되는 티켓은 다시 읽지 않아도 된다
            present.extend(known.iter().filter_map(|id| saved_copy(sd, tid, *id)));
            present.dedup_by_key(|k| k.id);
            match &personal {
                Some(list) if list.iter().all(|id| present.iter().any(|k| k.id == *id && k.signed)) => {}
                Some(_) => fail!("{}", stop(&format!("티켓 사본을 뜨지 못했습니다({reason})"))),
                None => {
                    let none = ids.as_ref().is_some_and(|ids| ids.is_empty()) || !plat.title_ticket(tid);
                    if !none {
                        fail!("타이틀 {tid:016X}의 티켓이 어떤 것인지 확인할 수 없습니다({reason}). 티켓을 잃지 않도록 설치를 시작하지 않았습니다(본체는 바뀌지 않았습니다)");
                    }
                }
            }
            for id in ids.clone().unwrap_or_default() {
                if !present.iter().any(|k| k.id == id) {
                    present.push(Kept { id, sha: None, signed: false, personal: false });
                }
            }
            if let Some(ids) = &ids {
                present.retain(|k| ids.contains(&k.id));
            }
            all_saved = present.iter().all(|k| k.sha.is_some());
            if !all_saved {
                report.log(&format!("티켓 사본을 뜨지 못했습니다({tid:016X}, {reason}). 사본이 없는 것 가운데 본체 귀속 티켓은 없습니다"));
            }
        }
    }
    let mode = if ids.is_some() {
        Mode::Selective
    } else if present.iter().any(|k| k.personal) {
        fail!("{}", stop("이 본체에서는 티켓을 한 장씩 다룰 수 없습니다(am:net 사용 불가)"));
    } else {
        Mode::Bulk
    };
    Ok(Guard { mode, present, all_saved, owed: Vec::new() })
}

/// 광장처럼 여러 타이틀을 차례로 바꿀 때 뒤 항목의 사본 문제도 첫 변경 전에 찾는다.
/// 미리 본 결과를 설치에 재사용하지 않는다. 실제 작업 직전 guard가 본체를 다시 읽는다.
pub fn preflight(sd: &str, tid: u64, plat: &mut dyn Plat) -> Res<Guard> {
    let guard = inspect(sd, tid, plat, &super::Quiet)?;
    if let Some(journal) = load(sd, tid)? {
        for kept in &journal.before {
            let swapped = journal.added.contains(&kept.id) && !kept.personal;
            if kept.sha.is_some() && (swapped || !guard.present.iter().any(|k| k.id == kept.id)) {
                read_saved(sd, tid, kept)?;
            }
        }
    }
    Ok(guard)
}

/// 타이틀의 티켓을 건드리기 직전에 설치 전 상태를 기록한다.
pub fn guard(sd: &str, tid: u64, plat: &mut dyn Plat, report: &dyn Report) -> Res<Guard> {
    let mut guard = inspect(sd, tid, plat, report)?;
    let present = &guard.present;
    match load(sd, tid)? {
        None => {
            let journal = Journal { before: present.clone(), complete: guard.all_saved || guard.mode == Mode::Selective, added: Vec::new() };
            store(sd, tid, &journal)?;
            let saved = present.iter().filter(|k| k.sha.is_some()).count();
            if saved > 0 {
                let personal = present.iter().filter(|k| k.personal).count();
                report.log(&format!("티켓 사본 {saved}장을 SD에 둠(k3ee/tickets/{tid:016X}, 본체 귀속 {personal}장)"));
            }
        }
        Some(journal) => {
            guard.owed = journal.before.into_iter().filter(|k| k.sha.is_some() && !present.iter().any(|p| p.id == k.id)).collect();
            if !guard.owed.is_empty() {
                report.log(&format!("지난 설치 때 떠 둔 티켓 {}장이 본체에 없어, 설치 뒤에 다시 넣습니다({tid:016X})", guard.owed.len()));
            }
        }
    }
    Ok(guard)
}

/// 이 도구가 넣는 티켓 ID를 기록한다(설치하기 전에 적는다: 설치 중에 꺼져도 되돌릴 때 지울 수 있다).
pub fn note_added(sd: &str, tid: u64, id: u64) -> Res<()> {
    let mut journal = load(sd, tid)?.unwrap_or_default();
    if !journal.added.contains(&id) {
        journal.added.push(id);
        store(sd, tid, &journal)?;
    }
    Ok(())
}

fn read_saved(sd: &str, tid: u64, kept: &Kept) -> Res<(String, Vec<u8>)> {
    let Some(sha) = kept.sha else {
        fail!("티켓({})의 사본이 SD에 없습니다", label(tid, kept.id));
    };
    let path = ticket_path(sd, tid, kept.id, &sha);
    let data = util::read_file(&path, ticket::TICKET_MAX as u64)?;
    if sha256(&data) != sha {
        fail!("티켓 사본이 손상됐습니다: {path}");
    }
    Ok((path, data))
}

fn install_saved(sd: &str, tid: u64, kept: &Kept, plat: &mut dyn Plat) -> Res<()> {
    let (path, data) = read_saved(sd, tid, kept)?;
    plat.ticket_install(&data).map_err(|e| super::Fail::Msg(format!("{} — 사본은 SD 카드에 그대로 있습니다: {path}", e.text())))
}

/// 설치가 끝난(또는 실패한) 뒤: 설치 직전에 있던 티켓 가운데 지금 본체에 없는 것을 사본으로 다시 넣는다.
pub fn reinstate(sd: &str, tid: u64, guard: &Guard, plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
    let Some(now) = plat.ticket_ids(tid) else {
        return Ok(()); // 한 장씩 다룰 수 없는 본체: 여기까지 왔다면 잃으면 안 되는 티켓은 없었다
    };
    let mut problems = Vec::new();
    for kept in guard.present.iter().chain(&guard.owed).filter(|k| !now.contains(&k.id)) {
        if kept.sha.is_none() {
            continue;
        }
        match install_saved(sd, tid, kept, plat) {
            Ok(()) => report.log(&format!("티켓을 다시 넣음({})", label(tid, kept.id))),
            Err(e) => problems.push(e.text().to_string()),
        }
    }
    if let Some(first) = problems.first() {
        fail!("기존 티켓을 다시 넣지 못했습니다: {first}");
    }
    Ok(())
}

/// 되돌리기의 마지막: 티켓 구성을 이 도구가 건드리기 전으로 돌린다.
/// `keep`은 방금 되돌리며 설치한 CIA의 티켓 ID다. 설치 전에 티켓이 하나도 없었다면 그 티켓은 남긴다(없으면 실행되지 않는다).
/// 기록이 없으면(이 도구가 설치하지 않았다) 아무것도 하지 않는다.
pub fn restore(sd: &str, tid: u64, keep: Option<u64>, stamp: &str, plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
    let Some(journal) = load(sd, tid)? else {
        return Ok(());
    };
    settle_pending(sd, tid)?;
    let archive = || {
        let current = journal_path(sd, tid);
        let base = format!("{}/journal-{stamp}", dir(sd, tid));
        let first = format!("{base}.txt");
        let done = if util::exists(&first) {
            (2..1000).map(|n| format!("{base}-{n}.txt")).find(|p| !util::exists(p))
                .ok_or_else(|| super::Fail::Msg("티켓 기록을 보관할 이름이 모자랍니다.".into()))?
        } else {
            first
        };
        util::cut_point();
        util::rename(&current, done)
            .map_err(|e| super::Fail::Msg(format!("티켓 기록을 옮기지 못했습니다: {current} ({e})")))
    };
    let Some(now) = plat.ticket_ids(tid) else {
        if journal.before.iter().any(|k| k.personal) || !journal.complete {
            fail!("본체에서 티켓 목록을 읽지 못했습니다. 복구 기록을 남겼으니 다시 시도하십시오.");
        }
        report.log(&format!("이 본체에서는 티켓을 한 장씩 다룰 수 없어 티켓은 그대로 둡니다({tid:016X})"));
        return archive();
    };
    let was = |id: u64| journal.before.iter().find(|k| k.id == id);
    let keep = keep.filter(|_| journal.before.is_empty());
    let personal = match plat.personal_tickets() {
        Some(list) => list,
        None => read_db(plat, tid)?.iter().filter_map(|data| {
            ticket::parse(data).filter(|head| head.console != 0).map(|head| (head.tid, head.id))
        }).collect(),
    };
    let remove = |id: u64| {
        Some(id) != keep && now.contains(&id) && !personal.contains(&(tid, id))
            && !was(id).is_some_and(|k| k.personal || k.sha.is_none())
    };
    // 교체·복구할 사본이 손상됐다면 티켓을 지우기 전에 멈춘다.
    for kept in &journal.before {
        if !now.contains(&kept.id) || (journal.added.contains(&kept.id) && remove(kept.id)) {
            read_saved(sd, tid, kept)?;
        }
    }
    // 1. 이 도구가 넣은 티켓을 지운다. 설치 전에도 있던 공용 번호는 2에서 원래 바이트로 다시 넣는다.
    //    설치 전 것의 사본이 없으면(본체 귀속이 아닌 티켓만 그럴 수 있다) 같은 번호의 지금 티켓을 그대로 둔다
    let mut swapped = Vec::new();
    for &id in &journal.added {
        if !remove(id) {
            continue;
        }
        plat.ticket_delete(tid, id)?;
        swapped.push(id);
        if was(id).is_none() {
            report.log(&format!("이 도구가 넣은 티켓을 지움({})", label(tid, id)));
        }
    }
    // 2. 설치 전 티켓 가운데 지금 없는 것(방금 지운 같은 번호 포함)을 사본으로 다시 넣는다
    let mut problems = Vec::new();
    for kept in &journal.before {
        if now.contains(&kept.id) && !swapped.contains(&kept.id) {
            continue;
        }
        match install_saved(sd, tid, kept, plat) {
            Ok(()) => report.log(&format!("설치 전 티켓을 되돌림({})", label(tid, kept.id))),
            Err(e) => problems.push(e.text().to_string()),
        }
    }
    if let Some(first) = problems.first() {
        fail!("설치 전 티켓을 되돌리지 못했습니다: {first}");
    }
    // 3. 확인: 설치 전 목록이 그대로 있는가
    let Some(after) = plat.ticket_ids(tid) else {
        fail!("복원한 티켓 목록을 확인하지 못했습니다. 복구 기록을 남겼으니 다시 시도하십시오.");
    };
    if let Some(lost) = journal.before.iter().find(|k| !after.contains(&k.id)) {
        fail!("설치 전 티켓({})이 본체에 없습니다. 사본은 SD 카드의 k3ee/tickets/{tid:016X} 폴더에 있습니다", label(tid, lost.id));
    }
    archive()
}

/// 이 본체에서 티켓 보존이 되는지 가볍게 본다(환경 정보 화면): 데이터베이스를 열고, 서명된 티켓 한 장을 꺼내 서명을 확인한다.
/// 돌려주는 것: (되는가, 화면에 한 줄로 적을 말, 안 될 때의 자세한 까닭)
pub fn selfcheck(plat: &mut dyn Plat) -> (bool, String, String) {
    let personal = plat.personal_tickets().map(|list| list.len());
    let checked = (|| -> Res<(usize, bool)> {
        let mut file = plat.nand_open(ticket::DB_PATH)?;
        let mut db = Db::open(file.as_mut())?;
        let titles = db.titles();
        // 시스템 타이틀의 티켓은 닌텐도가 서명한 공용 티켓이다
        for &tid in titles.iter().filter(|t| *t >> 32 == 0x0004_0010 || *t >> 32 == 0x0004_0030).take(4) {
            if db.tickets(tid)?.iter().any(|data| ticket::parse(data).is_some_and(|head| head.signed)) {
                return Ok((titles.len(), true));
            }
        }
        Ok((titles.len(), false))
    })();
    let own = personal.map_or_else(|| "알 수 없음".to_string(), |n| format!("{n}장"));
    match checked {
        Ok((_, true)) => (true, format!("티켓 보존: 가능(서명 확인됨, 본체 귀속 티켓 {own})"), String::new()),
        Ok((titles, false)) => (false, format!("티켓 보존: 서명을 확인하지 못함(본체 귀속 티켓 {own})"), format!("티켓 데이터베이스의 타이틀 {titles}개에서 서명된 시스템 티켓을 찾지 못했습니다")),
        Err(e) => (false, format!("티켓 보존: 사본을 뜰 수 없음(본체 귀속 티켓 {own})"), e.text().to_string()),
    }
}
