//! 만들어 설치: 설치본에 패치를 얹을 수 없는 업데이트·추가 콘텐츠를 본체에서 다시 만들어 설치한다.
//!
//! 설치된 자료나 평문 CIA에서 읽고, 복원 사본과 세이브를 검증해 둔다.
//! 모든 결과물을 SD에 만들어 다시 읽어 확인한 다음에만 타이틀을 변경한다.
//! 티켓은 `tickets`가 지킨다: 있던 티켓은 SD에 떠 두고 지우지 않으며, 되돌리면 설치 전의 티켓 구성으로 돌아간다.
//! 광장은 설치 직전 세이브로 함께 되돌린다(후기판은 세이브 형식을 바꾸므로 정발판이 못 읽을 수 있다).

use super::cia::{self, CiaInfo};
use super::feature::Tool;
use super::luma;
use super::pack::{Pack, TARGET};
use super::pkg::{Forge, ForgeItem, Media};
use super::savebak;
use super::tickets;
use super::util;
use super::{check_cancel, Fail, Report, Res};
use crate::fail;
use crate::plat::Plat;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum ForgeStatus {
    /// 만들 수 있다(아직 설치하지 않았다)
    #[default]
    Ready,
    Done,
    /// 일부만 설치됐거나 치울 폴더가 남았다
    Partial,
    /// 팩 파일이 SD에 없다
    NoPack,
    Blocked,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct ItemState {
    pub have: Option<u16>,
    pub plaza: Option<PlazaContents>,
    interrupted: bool,
    missing_ticket: bool,
    /// 목표 버전이 설치돼 있고 이 도구가 만든 것으로 확인됐다
    pub done: bool,
    /// 이전 판 번호가 설치돼 있는데 이 본체에서는 목표판이어야 한다(`plaza_behind`). 설치된 것으로 치지 않는다
    pub outdated: bool,
    /// `State::packs`의 번호
    pub pack: Option<usize>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PlazaContents {
    pub files: u16,
    /// AM 목록의 ｢구입함｣ 표시. 본체는 이 표시를 그 타이틀의 첫 티켓만 보고 채운다(docs/TESTING.md T112).
    pub rights: u16,
    /// 목록의 표시는 모자라지만 본체가 선택 자료 12개의 권한을 하나씩 모두 확인해 줬다
    /// (같은 타이틀의 다른 티켓이 이 도구가 넣은 티켓보다 앞에 있는 본체).
    pub direct: bool,
}

// v32의 TMD 인덱스 순서다. 게임 목록의 표시 순서나 SD에 저장된 콘텐츠 ID와 다르다.
// 두 번째 열은 점검 보고서에서만 여는 RomFS 표본이다.
pub(crate) const PLAZA_SAMPLES: [(&str, &str); 13] = [
    ("공통 자료", "ContentInfoArchive_KOR_ko.bin"),
    ("엇갈림 배틀", "region_common/module/mgBtl/battle/chara_00.gfa"),
    ("엇갈림 정원", "region_common/module/mgFlo/bg/bg01.gfa"),
    ("엇갈림 미궁", "region_common/module/mgPzd/Attach/pzd_at00mdxxxx.gfa"),
    ("엇갈림 슈팅", "region_common/module/mgSht/chara/boss/boss01.gfa"),
    ("엇갈림 낚시", "region_common/module/mgFsh/effect/ef00pt0000_fish.gfa"),
    ("엇갈림 좀비", "region_common/module/mgZmb/demo/script/demo_1_1_boss.csv"),
    ("광장 프리미엄", "region_common/module/premium/birthday.gfa"),
    ("후딱! 슬롯카", "region_common/module/mgCar/layout/stage_pict/stage_stage_name_01.gfa"),
    ("후딱! 주식 트레이더", "region_common/module/mgTrd/demo/model/brand_open.gfa"),
    ("후딱! 용사 식당", "region_common/module/mgChf/effect/ef00pt0000_pr2.gfa"),
    ("후딱! 대포 닌자", "region_common/module/mgNja/effect/ef00pt0000_pr1.gfa"),
    ("후딱! 탐험대", "region_common/module/mgExp/param/param.txt"),
];

impl PlazaContents {
    const ALL: u16 = (1 << PLAZA_SAMPLES.len()) - 1;
    // 0은 공통 자료. 선택 콘텐츠 1~12의 이용 권한만 비교한다.
    const OPTIONAL: u16 = Self::ALL & !1;

    pub fn rights_confirmed(self) -> bool {
        self.rights & Self::OPTIONAL == Self::OPTIONAL
    }

    /// 권한은 다 있는데 목록의 표시만 모자라다. 순정 광장 코드는 그 표시만 보고 자료를 지우므로,
    /// 표시를 보정하는 업데이트(목표판)가 있어야 광장을 열 수 있다.
    pub fn behind(self) -> bool {
        self.direct && !self.rights_confirmed()
    }

    /// 선택 자료 12개의 권한이 확인됐다(목록으로든 하나씩으로든).
    pub fn entitled(self) -> bool {
        self.rights_confirmed() || self.direct
    }

    /// 화면과 보고서에 적는 권한 수.
    pub fn rights_count(self) -> u32 {
        if self.entitled() { 12 } else { (self.rights & Self::OPTIONAL).count_ones() }
    }

    pub fn problem(self) -> Option<String> {
        // 설치되지 않은 자료가 있어도 이용 권한까지 확인되지 않으면 재설치하지 않는다.
        if !self.entitled() {
            let first = (Self::OPTIONAL & !self.rights).trailing_zeros() as usize;
            Some(format!("광장 이용 권한 {}/12 확인. ｢{}｣ 미확인. 광장을 열지 마세요. 구입·삭제·재설치 대신 본체를 다시 켜고 Y로 다시 읽어 보세요.",
                (self.rights & Self::OPTIONAL).count_ones(), PLAZA_SAMPLES[first].0))
        } else if self.files != Self::ALL {
            let first = (Self::ALL & !self.files).trailing_zeros() as usize;
            let label = PLAZA_SAMPLES.get(first).map_or("추가 콘텐츠", |(name, _)| *name);
            Some(format!("광장 추가 콘텐츠 13개 중 {}개 설치됨. ｢{label}｣ 누락.", self.files.count_ones()))
        } else {
            None
        }
    }
}

pub fn is_plaza_dlc(forge: &Forge, item: &ForgeItem) -> bool {
    forge.save.as_deref() == Some("plaza") && item.media == Media::Sd && item.version == 32
}

fn valid_masks((files, rights): (u16, u16)) -> Option<PlazaContents> {
    if files & 1 == 0 || (files | rights) & !PlazaContents::ALL != 0 {
        return None;
    }
    Some(PlazaContents { files, rights, direct: false })
}

pub(super) struct PlazaCheck {
    pub list: Option<PlazaContents>,
    pub found: Option<PlazaContents>,
    pub direct: Option<u16>,
}

impl PlazaCheck {
    pub fn result(&self) -> Option<PlazaContents> {
        // 설치 수가 달라졌다면 어느 쪽도 재설치의 근거로 쓸 수 없다.
        if matches!((self.list, self.found), (Some(a), Some(b)) if a.files != b.files) {
            return None;
        }
        // 목록에 권한이 빠진 경우, 새 세션이 13개를 모두 설치·확인하고 본체도
        // 각 권한을 직접 확인해야 한다. 두 부분 목록을 OR로 합치지 않는다.
        if let Some(found) = self.found {
            if found.files == PlazaContents::ALL && found.rights_confirmed()
                && self.direct == Some(PlazaContents::OPTIONAL) {
                return Some(found);
            }
        }
        let list = self.list?;
        if list.rights_confirmed() && (self.found.is_some_and(|p| !p.rights_confirmed())
            || self.direct.is_some_and(|mask| mask != PlazaContents::OPTIONAL)) {
            return None;
        }
        // 두 조회가 같은 표시를 내는데 본체는 권한을 하나씩 모두 확인해 준다: 목록은 첫 티켓만 본다(T112).
        // 표시가 서로 다르거나 한쪽이 답하지 않으면 이 경우로 보지 않는다.
        let direct = !list.rights_confirmed() && self.found.is_some_and(|p| p.rights == list.rights)
            && self.direct == Some(PlazaContents::OPTIONAL);
        Some(PlazaContents { direct, ..list })
    }
}

/// 추가 콘텐츠의 권한이 목록 표시에 빠지는 본체인가(`PlazaContents::behind`). 이전 판 업데이트로는 광장을 열면 안 된다.
fn plaza_behind(forge: &Forge, plat: &mut dyn Plat) -> bool {
    forge.items.iter().filter(|item| is_plaza_dlc(forge, item)).any(|dlc| {
        plat.title_version(dlc.media, dlc.tid) == Some(dlc.version)
            && plaza_check(dlc.tid, plat).result().is_some_and(PlazaContents::behind)
    })
}

pub(super) fn plaza_check(tid: u64, plat: &mut dyn Plat) -> PlazaCheck {
    let list = plat.plaza_contents(tid).and_then(valid_masks);
    let found = plat.plaza_find(tid).and_then(valid_masks);
    let direct = plat.plaza_rights(tid);
    PlazaCheck { list, found, direct }
}

impl ItemState {
    // 조회 실패는 미설치·설치 완료 어느 쪽의 근거도 아니다. 중단된 설치는 기존 복구 절차를 쓴다.
    fn plaza_blocker(&self, forge: &Forge, item: &ForgeItem) -> Option<String> {
        if forge.save.as_deref() != Some("plaza") || self.interrupted { return None; }
        if self.missing_ticket {
            return Some(format!("{} 티켓이 확인되지 않습니다. 광장을 열지 말고 설치에 쓴 본체와 SD를 확인하세요.", item.label));
        }
        if is_plaza_dlc(forge, item) && self.have == Some(item.version) {
            match self.plaza {
                None => return Some("광장 추가 콘텐츠 목록 미확인. 광장을 열지 말고 본체를 다시 켠 뒤 다시 읽어 보세요. 계속되면 점검 보고서를 만드세요.".into()),
                Some(p) if !p.entitled() => return p.problem(),
                _ => {}
            }
        }
        None
    }
}

#[derive(Clone, Debug, Default)]
pub struct ForgeState {
    pub status: ForgeStatus,
    pub items: Vec<ItemState>,
    /// 남아 있는 옛 Luma 폴더(`luma/titles/<TID>`)
    pub stale: Vec<u64>,
    pub reason: String,
    /// 대상 소프트가 이 본체에 없다(꼭 필요한 항목이 아니면 목록에 보이지 않는다)
    pub base_missing: bool,
    /// 되돌릴 것이 있다(`has_changes`). 화면을 그릴 때 SD를 읽지 않게 평가할 때 정해 둔다
    pub changed: bool,
    /// 버전이 맞아도 권한이나 설치 전 기록을 확인할 수 없다. 재설치 대신 점검 경로를 보여 준다.
    pub needs_report: bool,
}

fn work_path(sd: &str, pack: &Pack) -> String {
    format!("{sd}/k3ee/work/{:016X}-v{}.cia", pack.tid, pack.version)
}

/// 되돌릴 때 쓸 정발 CIA를 만들어 두는 자리.
pub fn undo_path(sd: &str, tid: u64, version: u16) -> String {
    format!("{sd}/k3ee/rollback/{tid:016X}-v{version}.cia")
}

/// 만들어 설치할 때 떠 둔 세이브 백업이 어느 폴더인지 적어 두는 파일(되돌릴 때 고를 수 있게).
fn memo_path(sd: &str, forge: &Forge) -> String {
    format!("{sd}/k3ee/forge/{}.txt", forge.id)
}

fn item_record(sd: &str, forge: &Forge, item: &ForgeItem, suffix: &str) -> String {
    format!("{sd}/k3ee/forge/{}/{:016X}.{suffix}", forge.id, item.tid)
}

fn rollback_record(sd: &str, forge: &Forge) -> String {
    format!("{sd}/k3ee/forge/{}/rollback.txt", forge.id)
}

fn read_record(path: &str) -> Res<Option<String>> {
    match util::read_file(path, 4096) {
        Ok(data) => String::from_utf8(data).map(|text| Some(text.trim().to_string()))
            .map_err(|_| Fail::Msg(format!("기록을 읽을 수 없습니다: {path}"))),
        Err(_) if matches!(std::fs::metadata(path), Err(e) if e.kind() == std::io::ErrorKind::NotFound) => Ok(None),
        Err(e) => Err(e),
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Before {
    Absent,
    Installed(u16, [u8; 32]),
}

impl Before {
    fn read(sd: &str, forge: &Forge, item: &ForgeItem) -> Res<Option<Self>> {
        let path = item_record(sd, forge, item, "before");
        let Some(text) = read_record(&path)? else { return Ok(None) };
        if text == "absent" {
            return Ok(Some(Self::Absent));
        }
        if let Some((version, hash)) = text.split_once(' ') {
            if let (Ok(version), Some(hash)) = (version.parse(), util::unhex32(hash)) {
                if item.official != Some(version) {
                    fail!("설치 전 기록의 정발 버전이 다릅니다: {path}");
                }
                return Ok(Some(Self::Installed(version, hash)));
            }
        }
        fail!("설치 전 기록이 손상됐습니다: {path}");
    }

    fn write(self, sd: &str, forge: &Forge, item: &ForgeItem) -> Res<()> {
        let text = match self {
            Self::Absent => "absent\n".into(),
            Self::Installed(version, hash) => format!("{version} {}\n", util::hex(&hash)),
        };
        util::write_file(&item_record(sd, forge, item, "before"), text.as_bytes())
    }
}

/// 만들어 설치하기 직전에 떠 둔 세이브 백업 폴더(지워졌으면 None).
pub fn saved_before(sd: &str, forge: &Forge) -> Option<String> {
    let set = forge.save.as_deref()?;
    let data = util::read_file(&memo_path(sd, forge), 4096).ok()?;
    let text = String::from_utf8(data).ok()?;
    let name = text.lines().find_map(|line| line.strip_prefix("save "))?.trim();
    let simple = !name.is_empty() && name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_');
    let folder = format!("{sd}/k3ee/save-backup/{set}/{name}");
    if !simple { return None; }
    let manifest = savebak::read_manifest(&folder).ok()?;
    savebak::check_baseline(&manifest).ok()?;
    if manifest.baseline.is_some() || text.lines().any(|l| l.starts_with("sha256 ")) {
        let pin = text.lines().find_map(|line| line.strip_prefix("sha256 "))?;
        if util::hex(&util::sha_file(&util::join(&folder, "manifest.txt")).ok()?.0) != pin { return None; }
    }
    (plaza_save(set, &folder, &manifest.files).ok()? != PlazaSave::Late).then_some(folder)
}

/// 확인된 형식만 구분한다. 확장 데이터가 없어도 시스템 세이브가 요구하는 업데이트가 있다.
#[derive(Clone, Copy, PartialEq, Eq)]
enum PlazaSave {
    Other,
    StockUpdate,
    Late,
}

pub(super) fn is_update(item: &ForgeItem) -> bool {
    (item.tid >> 32) as u32 == 0x0004_000E
}

fn plaza_save(set: &str, folder: &str, files: &[savebak::SaveFile]) -> Res<PlazaSave> {
    if set != "plaza" { return Ok(PlazaSave::Other); }
    if files.iter().any(|f| matches!(f.path.as_str(), "extdata/meet_u000.dat" | "extdata/meet_u001.dat")) {
        return Ok(PlazaSave::Late);
    }
    // T73·T79·T91: 크기는 같다. 0x1e는 업데이트 없는 정발판에서도 열리지만 0x3b는 열리지 않는다.
    if files.iter().any(|f| f.path == "system/meet.dat" && f.size == 393216) {
        let mut head = [0; 4];
        File::open(util::join(folder, "system/meet.dat")).and_then(|mut file| file.read_exact(&mut head))
            .map_err(|_| Fail::Msg("백업한 광장 시스템 세이브를 확인할 수 없습니다.".into()))?;
        return Ok(match u32::from_le_bytes(head) {
            0x51 => PlazaSave::Late,
            0x3b => PlazaSave::StockUpdate,
            _ => PlazaSave::Other,
        });
    }
    Ok(PlazaSave::Other)
}

/// 백업 관리에서 고른 세이브 백업을 지금 본체에 되돌리면 그 소프트가 열리지 않게 되는 조합이면 그 까닭.
///
/// 후기판(업데이트를 올린 뒤)에서 쓰던 광장 세이브를 정발판 광장에 되돌리면 광장이 ｢최신 업데이트 데이터가 필요합니다｣만 되풀이한다
/// (docs/TESTING.md T73). 되돌리기(`rollback`)는 이 조합을 막지만 백업 관리의 수동 복원은 막지 않았다(T74).
/// 화면에는 마지막 평가를 쓰고, 실제 복원 직전에는 AM에 다시 묻는다.
pub fn manual_restore_problem(tool: &Tool, set: &str, folder: &str) -> Res<Option<String>> {
    restore_problem(tool, set, folder, None)
}

fn restore_problem(tool: &Tool, set: &str, folder: &str, mut live: Option<&mut dyn Plat>) -> Res<Option<String>> {
    let Some(index) = tool.pkg.forges.iter().position(|f| f.save.as_deref() == Some(set)) else {
        return Ok(None);
    };
    let forge = &tool.pkg.forges[index];
    if read_record(&rollback_record(&tool.env.sd, forge))?.is_some() {
        return Ok(Some("되돌리기가 아직 끝나지 않았습니다. 먼저 ｢원래대로 되돌리기｣를 이어서 하세요.".into()));
    }
    let manifest = savebak::read_manifest(folder)?;
    let save = plaza_save(set, folder, &manifest.files)?;
    if save == PlazaSave::Other {
        return Ok(None);
    }
    // 세이브의 형식을 정하는 것은 업데이트 타이틀이다(추가 콘텐츠만 빠진 것은 상관없다). 업데이트 항목이 없는 구성은 모든 항목을 본다
    let any_update = forge.items.iter().any(is_update);
    let state = &tool.state.forges[index];
    let mut compatible = !forge.items.is_empty();
    for (k, item) in forge.items.iter().enumerate().filter(|(_, item)| !any_update || is_update(item)) {
        let stock_ok = |v: Option<u16>| save == PlazaSave::StockUpdate && v.is_some() && v == item.official;
        compatible &= if let Some(plat) = live.as_deref_mut() {
            let have = plat.checked_title_version(item.media, item.tid)?;
            (stock_ok(have) || have.is_some_and(|v| item.accepts(v))) && !cia::interrupted(&tool.env.sd, item.tid)
                && (item.media != Media::Sd || plat.title_ticket(item.tid))
        } else {
            // 이전 판 업데이트(outdated)도 후기판 세이브를 읽는다
            state.items.get(k).is_some_and(|s| s.done || s.outdated || (stock_ok(s.have) && !s.interrupted && !s.missing_ticket))
        };
    }
    if compatible {
        return Ok(None);
    }
    if save == PlazaSave::StockUpdate {
        return Ok(Some("이 백업은 정발 업데이트가 있어야 열립니다. 업데이트가 설치된 원래 SD 카드를 확인하세요. 세이브는 바꾸지 않았습니다.".into()));
    }
    Ok(Some(format!(
        "이 백업은 ｢{0}｣를 설치한 뒤의 진행 기록입니다. 지금 이 본체는 설치 전(정발판) 상태라, 되돌리면 그 소프트가 ｢최신 업데이트 데이터가 필요합니다｣만 되풀이합니다.\n｢{0}｣를 먼저 설치한 뒤에 되돌리십시오. 세이브는 바꾸지 않았습니다.",
        forge.label
    )))
}

/// 백업 관리에서 고른 세이브 백업을 되돌린다(수동 복원). 되돌리면 안 되는 조합은 쓰기 전에 거절한다(`manual_restore_problem`).
pub fn restore_save(tool: &Tool, set: &super::pkg::SaveSet, folder: &str, stamp: &str, plat: &mut dyn Plat, report: &dyn Report) -> Res<Option<String>> {
    if let Some(why) = restore_problem(tool, &set.id, folder, Some(plat))? {
        fail!("{why}");
    }
    savebak::restore(&tool.env.sd, set, folder, stamp, tool.state.region_ok, plat, report)
}

pub fn save_in_use(sd: &str, pkg: &super::pkg::Package, set: &str, name: &str) -> Res<bool> {
    for forge in pkg.forges.iter().filter(|f| f.save.as_deref() == Some(set)) {
        if read_record(&memo_path(sd, forge))?.is_some_and(|text| text.lines().any(|line| line.strip_prefix("save ") == Some(name)))
            || read_record(&rollback_record(sd, forge))?.as_deref() == Some(name)
        {
            return Ok(true);
        }
    }
    Ok(false)
}

fn stale_dirs(tool: &Tool, forge: &Forge) -> Vec<u64> {
    let ours = |tid: u64| tool.pkg.modules.iter().any(|m| !m.sysmodule && m.luma_tid == tid);
    forge.stale.iter().copied().filter(|&tid| !ours(tid) && util::is_dir(&luma::title_dir(&tool.env, tid))).collect()
}

fn item_state(tool: &Tool, forge: &Forge, item: &ForgeItem, plat: &mut dyn Plat) -> ItemState {
    let have = plat.title_version(item.media, item.tid);
    let pack = tool.state.packs.iter().position(|p| !p.undo && p.tid == item.tid && p.version == item.version && p.media == item.media);
    // SD 타이틀은 지금 켠 본체에 티켓이 있어야 실행된다(다른 본체에서 설치한 SD)
    // 설치가 끊긴 채 남은 타이틀은 번호가 맞아도 설치된 것으로 치지 않는다
    let accepted = have.is_some_and(|v| item.accepts(v));
    let interrupted = cia::interrupted(&tool.env.sd, item.tid);
    let check_ticket = accepted || (forge.save.as_deref() == Some("plaza") && have.is_some() && have == item.official);
    let missing_ticket = check_ticket && item.media == Media::Sd && !plat.title_ticket(item.tid);
    let mut done = accepted && !interrupted && !missing_ticket;
    if done && item.official == have {
        // 번호가 정발과 같다: 내용 표본으로 가린다
        done = pack.is_some_and(|p| tool.state.packs[p].probes_match(plat, TARGET) == Some(true));
    }
    let plaza = (is_plaza_dlc(forge, item) && have == Some(item.version))
        .then(|| plaza_check(item.tid, plat).result()).flatten();
    if is_plaza_dlc(forge, item) && !plaza.is_some_and(|p| p.files == PlazaContents::ALL && p.entitled()) {
        done = false;
    }
    // 이전 판 번호는 그대로 받지만, 목록의 권한 표시가 모자란 본체에서는 목표판으로 다시 만든다(T112).
    let outdated = done && have != Some(item.version) && forge.save.as_deref() == Some("plaza") && is_update(item)
        && plaza_behind(forge, plat);
    if outdated {
        done = false;
    }
    ItemState { have, done, outdated, pack, plaza, interrupted, missing_ticket }
}

// 예전 도구나 수동 설치로 올린 판은 삭제하지 않는다. 확실한 목표판인 경우에만 정발 CIA로 되돌릴 수 있다.
fn legacy_target(tool: &Tool, item: &ForgeItem, st: &ItemState, plat: &mut dyn Plat) -> bool {
    st.have.is_some_and(|v| item.accepts(v))
        && (st.pack.is_some_and(|p| tool.state.packs[p].probes_match(plat, TARGET) == Some(true))
            || (st.have != item.official && tickets::load(&tool.env.sd, item.tid).ok().flatten().is_some()))
}

fn unfinished_tickets(sd: &str, item: &ForgeItem, st: &ItemState) -> bool {
    (st.have.is_none() || st.have == item.official) && !st.done && !cia::interrupted(sd, item.tid)
        && tickets::load(sd, item.tid).is_ok_and(|journal| journal.is_some_and(|j| !j.added.is_empty()))
}

/// 되돌릴 것이 있다: 이 도구가 바꾼 버전이나 끊긴 설치가 남은 항목이 하나라도 있다(마지막 평가 때의 값).
pub fn has_changes(tool: &Tool, index: usize) -> bool {
    tool.state.forges[index].changed
}

fn evaluate(tool: &Tool, index: usize, plat: &mut dyn Plat) -> ForgeState {
    let forge = &tool.pkg.forges[index];
    let mut st = ForgeState { stale: stale_dirs(tool, forge), ..ForgeState::default() };
    st.items = forge.items.iter().map(|item| item_state(tool, forge, item, plat)).collect();
    let sd = &tool.env.sd;
    st.changed = util::exists(&rollback_record(sd, forge)) || forge.items.iter().zip(&st.items).any(|(item, s)| {
        util::exists(&item_record(sd, forge, item, "before"))
            || util::exists(&item_record(sd, forge, item, "tickets"))
            || unfinished_tickets(sd, item, s)
            || legacy_target(tool, item, s, plat)
    });
    let done = st.items.iter().filter(|i| i.done).count();
    let base_missing = forge.base.is_some_and(|(tid, media)| plat.title_version(media, tid).is_none());
    st.base_missing = base_missing;
    if !tool.state.region_ok {
        st.status = ForgeStatus::Blocked;
        st.reason = "한국판(KOR) 본체 전용입니다.".into();
    } else if base_missing {
        st.status = ForgeStatus::Blocked;
        st.reason = format!("대상 소프트({:016X})가 이 본체에 설치돼 있지 않습니다.", forge.base.unwrap().0);
    } else if util::exists(&rollback_record(sd, forge)) {
        st.status = ForgeStatus::Partial;
        st.reason = "되돌리기가 끝나지 않았습니다. 소프트를 열지 말고 ｢원래대로 되돌리기｣를 이어서 하세요.".into();
    } else if let Some(reason) = forge.items.iter().zip(&st.items).find_map(|(item, state)| state.plaza_blocker(forge, item)) {
        st.status = ForgeStatus::Partial;
        st.needs_report = true;
        st.reason = reason;
    } else if let Some((item, p, problem)) = forge.items.iter().zip(&st.items).find_map(|(item, state)| {
        if state.interrupted { return None; }
        let p = state.plaza?;
        Some((item, p, p.problem()?))
    }) {
        st.status = ForgeStatus::Partial;
        st.reason = problem;
        if p.files != PlazaContents::ALL {
            st.needs_report = !matches!(Before::read(sd, forge, item), Ok(Some(_)));
            st.reason.push_str(if !st.needs_report {
                " 광장을 닫고 ｢만들어 설치(손보기)｣를 선택하세요."
            } else {
                " 설치 전 기록을 확인할 수 없습니다. 이 본체에서 쓰던 SD의 k3ee 폴더와 백업을 확인하세요."
            });
        }
    } else if let Some((item, state)) = forge.items.iter().zip(&st.items).find(|(_, state)| state.outdated) {
        st.status = ForgeStatus::Partial;
        st.reason = format!("이 본체에서는 지금 {}(v{})로 광장을 열면 추가 게임이 지워질 수 있습니다. 광장을 열지 말고 ",
            item.label, state.have.unwrap_or_default());
        st.reason.push_str(&if state.pack.is_some() {
            format!("｢만들어 설치(손보기)｣로 새 {}(v{})를 설치하세요.", item.label, item.version)
        } else {
            format!("최신 배포 묶음의 k3ee/packs 폴더를 SD 카드에 덮어쓴 뒤 ｢만들어 설치(손보기)｣로 새 {}(v{})를 설치하세요.", item.label, item.version)
        });
    } else if done == st.items.len() {
        st.status = if st.stale.is_empty() { ForgeStatus::Done } else { ForgeStatus::Partial };
        if !st.stale.is_empty() {
            st.reason = "새 버전과 겹치면 안 되는 이전 패치 폴더가 SD에 남아 있습니다. 손보면 백업 폴더로 옮깁니다.".into();
        }
    } else if let Some(k) = (0..st.items.len()).find(|&k| !st.items[k].done && st.items[k].pack.is_none()) {
        st.status = ForgeStatus::NoPack;
        let item = &forge.items[k];
        st.reason = format!("｢{}｣ 팩 파일({:016X}, v{})이 SD 카드의 k3ee/packs 폴더에 없습니다.", item.label, item.tid, item.version);
    } else if done > 0 {
        st.status = ForgeStatus::Partial;
        let rest: Vec<&str> = forge.items.iter().zip(&st.items).filter(|(_, s)| !s.done).map(|(i, _)| i.label.as_str()).collect();
        st.reason = format!("아직 설치하지 않은 것: {}", rest.join(", "));
    }
    st
}

pub fn evaluate_all(tool: &mut Tool, plat: &mut dyn Plat) {
    tool.state.packs = super::pack::list(&tool.env.sd);
    for i in 0..tool.pkg.forges.len() {
        tool.state.forges[i] = evaluate(tool, i, plat);
    }
}

/// 무엇을 하게 되는지(확인 창에 보여 준다). `problems`가 있으면 시작할 수 없다.
#[derive(Clone, Debug, Default)]
pub struct Plan {
    // 확인 창에 표시한 때의 상태다. 다시 읽기로 바뀌는 Tool.state와 따로 둔다.
    expected: Vec<ItemState>,
    before: Vec<Option<Before>>,
    cached: Vec<usize>,
    pub lines: Vec<String>,
    pub problems: Vec<String>,
    /// 설치하지 않고 읽을 평문 CIA — (항목 번호, 파일)
    pub sources: Vec<(usize, CiaInfo)>,
    /// 되돌리기용 정발 CIA를 만들어 둘 것 — (항목 번호, `State::packs`의 번호)
    pub undo: Vec<(usize, usize)>,
    /// SD에 있어야 하는 빈 공간
    pub space: u64,
}

fn short(path: &str, sd: &str) -> String {
    path.strip_prefix(sd).unwrap_or(path).trim_start_matches('/').to_string()
}

/// 팩의 원본 타이틀을 사용자에게 부르는 이름(지역·종류·버전).
fn material_name(forge: &Forge, item: &ForgeItem, tid: u64, version: u16) -> String {
    if tid == item.tid {
        return format!("정발 {} v{version}", item.label);
    }
    match forge.materials.iter().find(|m| m.0 == tid) {
        Some((_, label)) => format!("{label} v{version}"),
        None => format!("타이틀 {tid:016X} v{version}"),
    }
}

fn plan_materials(out: &mut Plan, sd: &str, forge: &Forge, k: usize, pack: &Pack, resources: &mut Option<Vec<CiaInfo>>, plat: &mut dyn Plat, report: &dyn Report) {
    let item = &forge.items[k];
    let mut needed: Vec<(u64, u16, Media)> = Vec::new();
    for s in 0..pack.sources.len() {
        let source = &pack.sources[s];
        if pack.source_ready(plat, s) {
            if source.tid != item.tid {
                let msg = format!("{}: 설치된 자료를 만드는 데만 사용", material_name(forge, item, source.tid, source.version));
                if !out.lines.contains(&msg) { out.lines.push(msg); }
            }
        } else if !needed.contains(&(source.tid, source.version, source.media)) {
            needed.push((source.tid, source.version, source.media));
        }
    }
    for (tid, version, media) in needed {
        let same = tid == item.tid && media == item.media;
        let name = material_name(forge, item, tid, version);
        if media == Media::Nand && !same {
            out.problems.push(format!("본체에 {name} 설치가 필요합니다(본체를 11.16.0-42K로 업데이트했는지 확인하십시오)."));
            continue;
        }
        let have = match plat.checked_title_version(media, tid) {
            Ok(have) => have,
            Err(e) => {
                out.problems.push(format!("{name}: {}", e.text()));
                continue;
            }
        };
        let candidates = resources.get_or_insert_with(|| cia::scan(sd, report, true));
        let matching = || candidates.iter().filter(|c| c.tid == tid && c.version == version);
        match matching().find(|info| !info.encrypted && pack.cia_source_matches(info)).cloned() {
            Some(info) => {
                out.lines.push(format!("{name}: SD의 CIA에서 직접 읽기({})", short(&info.path, sd)));
                out.sources.push((k, info));
            }
            None if matching().any(|c| !c.encrypted) => out.problems.push(format!("{name}: CIA에서 필요한 원본 자료를 확인할 수 없습니다. 일부만 담겼거나 내용이 다릅니다. 전체가 들어 있는 복호화된 원본을 준비하세요.")),
            None if matching().next().is_some() => out.problems.push(format!("{name}: 암호화된 CIA입니다. 복호화한 원본을 cias/k3ee-resources에 넣으십시오.")),
            // 광장의 기본 설치 팩은 설치된 정발 업데이트를 자료로 읽는다. 그 읽기를 거부하는 본체(T109)에는 복원 팩 묶음이 필요하다.
            None if same && forge.save.as_deref() == Some("plaza") && have == Some(version) => out.problems.push(format!(
                "{name}: 이 본체에서는 설치된 정발판을 읽을 수 없습니다. {RESTORE_HINT}")),
            None => out.problems.push(match have {
                Some(v) if v == version => format!("{name}: 설치돼 있지만 일부만 설치됐거나 내용이 다릅니다. 전부를 다시 설치하거나 그 CIA 파일을 SD 카드의 cias 폴더에 넣으십시오."),
                Some(v) => format!("{name}: 다른 버전(v{v})이 설치돼 있습니다. v{version}을 설치하거나 그 CIA 파일을 SD 카드의 cias 폴더에 넣으십시오."),
                None => format!("{name}: 본체에 설치돼 있지 않고 SD 카드에 CIA 파일도 없습니다. 본체에 설치하거나 CIA 파일을 SD 카드의 cias 폴더에 넣으십시오."),
            }),
        }
    }
}

/// 설치된 정발판을 읽지 못하는 본체에 알리는 말. 복원 팩 묶음(`k3ee-<빌드>-restore.zip`)의 팩은 설치본을 읽지 않는다.
const RESTORE_HINT: &str = "배포 페이지의 ｢광장 복원 팩｣ ZIP을 SD 카드 맨 위에 풀거나 Universal-Updater에서 ｢광장 복원 팩｣을 받은 뒤 다시 하십시오.";

/// 설치 계획을 세운다(본체는 읽기만 한다).
pub fn plan(tool: &mut Tool, index: usize, plat: &mut dyn Plat, report: &dyn Report) -> Plan {
    tool.state.packs = super::pack::list(&tool.env.sd);
    tool.state.forges[index] = evaluate(tool, index, plat);
    let forge = tool.pkg.forges[index].clone();
    let st = tool.state.forges[index].clone();
    let mut out = Plan { expected: st.items.clone(), ..Plan::default() };
    if st.status == ForgeStatus::Blocked {
        out.problems.push(st.reason);
        return out;
    }
    match read_record(&rollback_record(&tool.env.sd, &forge)) {
        Ok(None) => {}
        Ok(Some(_)) => {
            out.problems.push("되돌리기가 끝나지 않았습니다. 먼저 ｢원래대로 되돌리기｣를 이어서 하십시오.".into());
            return out;
        }
        Err(e) => {
            out.problems.push(e.text().into());
            return out;
        }
    }
    let mut resources = None;
    for (item, state) in forge.items.iter().zip(&st.items) {
        if let Some(reason) = state.plaza_blocker(&forge, item) {
            out.problems.push(reason);
            return out;
        }
        match Before::read(&tool.env.sd, &forge, item) {
            Ok(value) => out.before.push(value),
            Err(e) => {
                out.problems.push(e.text().to_string());
                return out;
            }
        }
        if let Some(p) = state.plaza.filter(|p| !state.interrupted && p.files != PlazaContents::ALL) {
            out.lines.push(format!("광장 추가 콘텐츠 {}개 누락. v32를 다시 만듭니다.", 13 - p.files.count_ones()));
        }
        if let (true, Some(have)) = (state.outdated, state.have) {
            out.lines.push(format!("{} v{have} → v{}: 이 본체의 추가 콘텐츠 권한 표시에 맞춘 판으로 바꿉니다.", item.label, item.version));
        }
    }
    for (k, item) in forge.items.iter().enumerate() {
        if st.items[k].done {
            out.lines.push(format!("{}: 이미 설치됨", item.label));
            continue;
        }
        let Some(p) = st.items[k].pack else {
            out.problems.push(format!("｢{}｣ 팩 파일({:016X}, v{})을 SD 카드의 k3ee/packs 폴더에 넣으십시오.", item.label, item.tid, item.version));
            continue;
        };
        let pack = tool.state.packs[p].clone();
        match out.before[k] {
            Some(Before::Absent) if st.items[k].have.is_some() && st.items[k].have == item.official && !st.items[k].interrupted => {
                out.problems.push(format!("{}: 설치 전에는 없던 정발판이 있습니다. 이 항목을 바꾸지 않습니다.", item.label));
                continue;
            }
            Some(_) => {}
            None => {
                if let Some(have) = st.items[k].have {
                    if Some(have) != item.official || cia::interrupted(&tool.env.sd, item.tid) {
                        out.problems.push(format!("{}: 기존 v{have}의 설치 전 상태를 확인할 수 없습니다. 이 항목을 바꾸지 않습니다.", item.label));
                        continue;
                    }
                    let undo = tool.state.packs.iter().position(|p| p.undo && p.tid == item.tid && p.version == have);
                    if let Some(u) = undo {
                        let ready = {
                            let undo = &tool.state.packs[u];
                            (0..undo.sources.len()).all(|s| undo.source_ready(plat, s))
                        };
                        let pinned = undo_path(&tool.env.sd, item.tid, have);
                        if !ready && util::file_size(&pinned) != Some(tool.state.packs[u].output_size) {
                            // 기본 묶음의 되돌리기 팩은 설치된 정발판을 읽는다. 그 읽기를 거부하는 본체(T109)에는 복원 팩 묶음이 필요하다.
                            out.problems.push(format!("{}: 이 본체에서는 설치된 정발 v{have}를 읽을 수 없어 되돌리기용 파일을 만들지 못합니다. {RESTORE_HINT} 설치를 시작하지 않습니다.", item.label));
                            continue;
                        }
                        if tool.state.packs[u].self_contained() && tool.state.packs[u].target_differs(plat) {
                            out.problems.push(format!("{}: 설치된 v{have}의 내용이 정발판과 다릅니다. 되돌릴 수 없으므로 이 항목을 바꾸지 않습니다.", item.label));
                            continue;
                        }
                        let size = tool.state.packs[u].output_size;
                        out.lines.push(format!("{}: 되돌리기용 정발 v{have} 파일을 SD에 만들어 둠({})", item.label, util::format_size(size)));
                        out.space += size;
                        out.undo.push((k, u));
                    } else if official_cia(tool, item.tid, have, report).is_none() {
                        out.problems.push(format!("{}: 기존 정발 v{have}를 복원할 파일을 확인하거나 만들 수 없습니다. 설치를 시작하지 않습니다.", item.label));
                        continue;
                    }
                }
            }
        }
        let made = work_path(&tool.env.sd, &pack);
        if util::file_size(&made) == Some(pack.output_size) {
            out.cached.push(k);
            out.space += pack.output_size;
            out.lines.push(format!("{}: 만들어 둔 파일을 확인한 뒤 설치", item.label));
        } else {
            plan_materials(&mut out, &tool.env.sd, &forge, k, &pack, &mut resources, plat, report);
            out.lines.push(format!("{}: v{} 만들어 설치({})", item.label, item.version, util::format_size(pack.output_size)));
            out.space += pack.output_size * 2;
        }
    }
    if !st.stale.is_empty() {
        out.lines.push(format!("이전 패치 폴더 {}개를 백업 폴더로 옮김", st.stale.len()));
    }
    if let Some(set) = forge.save.as_deref().and_then(|id| tool.pkg.find_save(id)) {
        if out.problems.is_empty() && st.items.iter().any(|i| !i.done) {
            let step = if util::exists(&memo_path(&tool.env.sd, &forge)) { "설치 전 백업 확인" } else { "SD 카드에 백업" };
            out.lines.insert(0, format!("{}: {step}", set.label));
        }
    }
    if out.problems.is_empty() && out.space > 0 {
        out.space += 16 << 20;
        if plat.free_space(Media::Sd).is_some_and(|free| free < out.space) {
            out.problems.push(format!("SD 카드의 빈 공간이 모자랍니다(필요 {}).", util::format_size(out.space)));
        }
    }
    out
}

/// SD에 있는 정발 CIA(이 도구가 만든 목표 CIA는 버전 번호가 같아도 정발로 치지 않는다).
fn official_cia(tool: &mut Tool, tid: u64, version: u16, report: &dyn Report) -> Option<CiaInfo> {
    let made: Vec<u64> = tool.state.packs.iter().filter(|p| !p.undo && p.tid == tid).map(|p| p.output_size).collect();
    let work = format!("{}/k3ee/work/", tool.env.sd);
    let all: Vec<CiaInfo> = tool.find_cias(report).iter().filter(|c| !made.contains(&c.size) && !c.path.starts_with(&work)).cloned().collect();
    cia::pick(&all, tid, &[version]).cloned()
}

fn installed_matches(plat: &mut dyn Plat, media: Media, info: &CiaInfo, report: &dyn Report) -> Res<()> {
    let mut buffer = util::chunk_buffer()?;
    let mut on_sd = util::chunk_buffer()?;
    let mut cia = File::open(&info.path).map_err(|e| Fail::Msg(format!("되돌리기 파일을 열 수 없습니다: {e}")))?;
    let mut start = info.layout.content_off;
    for chunk in &info.chunks {
        let mut source = plat.content_open(media, info.tid, chunk.index)?;
        let (file_offset, length) = cia::ncch_level3(&mut cia, start, chunk.size).unwrap_or((start, chunk.size));
        cia.seek(SeekFrom::Start(file_offset)).map_err(|e| Fail::Msg(format!("되돌리기 파일을 읽을 수 없습니다: {e}")))?;
        let mut offset = 0;
        while offset < length {
            check_cancel(report)?;
            let size = (length - offset).min(buffer.len() as u64) as usize;
            cia.read_exact(&mut on_sd[..size]).map_err(|e| Fail::Msg(format!("되돌리기 파일을 읽을 수 없습니다: {e}")))?;
            if source.read_at(offset, &mut buffer[..size])? != size || buffer[..size] != on_sd[..size] {
                fail!("설치된 콘텐츠 {}가 되돌리기 파일과 다릅니다", chunk.index);
            }
            offset += size as u64;
            report.progress(offset, length);
        }
        if source.read_at(length, &mut buffer[..1])? != 0 {
            fail!("설치된 콘텐츠 {}가 되돌리기 파일과 다릅니다", chunk.index);
        }
        start += chunk.size;
    }
    Ok(())
}

fn checked_original(info: &CiaInfo, pin: Option<&[u8; 32]>, report: &dyn Report) -> Res<[u8; 32]> {
    if cia::verify_file(info, None, pin, report)? == cia::Checked::Structure {
        fail!("되돌리기 파일의 암호화된 내용을 확인할 수 없습니다: {}. 설치된 정발판에서 복원 파일을 만들거나 검증 가능한 사본을 준비하십시오.", info.path);
    }
    pin.copied().map_or_else(|| util::sha_file(&info.path).map(|(sha, _)| sha), Ok)
}

fn original_for_rollback(tool: &mut Tool, item: &ForgeItem, version: u16, hash: Option<&[u8; 32]>, report: &dyn Report) -> Res<(CiaInfo, [u8; 32])> {
    let kept = undo_path(&tool.env.sd, item.tid, version);
    let undo = tool.state.packs.iter().find(|p| p.undo && p.tid == item.tid && p.version == version).map(|p| p.output_sha);
    let target = tool.state.packs.iter().find(|p| !p.undo && p.tid == item.tid && p.version == version).map(|p| p.output_sha);
    let candidates = tool.find_cias(report);
    // 도구가 만든 파일을 먼저 보고, 사용자가 옮겨 둔 같은 사본도 찾는다.
    let mut last_error = None;
    for info in candidates.iter().filter(|i| i.tid == item.tid && i.version == version && i.path == kept)
        .chain(candidates.iter().filter(|i| i.tid == item.tid && i.version == version && i.path != kept && !i.path.contains("/k3ee/work/")))
    {
        check_cancel(report)?;
        let pin = hash.or_else(|| (info.path == kept).then_some(undo.as_ref()).flatten());
        match checked_original(info, pin, report) {
            Ok(sha) if Some(sha) != target => return Ok((info.clone(), sha)),
            Ok(_) => last_error = Some(Fail::Msg(format!("한국어로 만든 파일은 정발 복원 사본으로 쓸 수 없습니다: {}", info.path))),
            Err(e) => last_error = Some(e),
        }
    }
    // 만들어 둔 파일이 없어졌거나 손상됐어도, 원본 없이 만드는 복원 팩이 있으면 같은 정발 CIA를 다시 만든다.
    let rebuild = tool.state.packs.iter()
        .find(|p| p.undo && p.tid == item.tid && p.version == version && p.self_contained() && hash.is_none_or(|h| *h == p.output_sha))
        .cloned();
    if let Some(pack) = rebuild {
        check_cancel(report)?;
        report.step(&format!("되돌리기용 정발 v{version} 파일을 팩에서 다시 만드는 중: {}", item.label));
        pack.build_from(&kept, report, &mut |_| Err(Fail::Msg("복원 팩의 원본을 열 수 없습니다.".into())))?;
        tool.state.cias = None;
        let info = cia::probe(&kept)?;
        if info.tid != item.tid || info.version != version || info.encrypted {
            fail!("{}: 팩에서 만든 파일이 정발 v{version}이 아닙니다.", item.label);
        }
        cia::verify_file(&info, None, Some(&pack.output_sha), report)?;
        report.log(&format!("되돌리기용 정발 {} v{version} 파일을 팩에서 다시 만들었습니다.", item.label));
        return Ok((info, pack.output_sha));
    }
    match last_error {
        Some(error) => Err(error),
        None => fail!("{}: 정발 v{version}의 검증된 되돌리기 파일이 없습니다. SD의 cias 또는 k3ee/rollback 폴더를 확인하십시오.", item.label),
    }
}

fn confirm_item(tool: &Tool, forge: &Forge, plan: &Plan, k: usize, plat: &mut dyn Plat) -> Res<()> {
    let item = &forge.items[k];
    if plan.before.get(k) != Some(&Before::read(&tool.env.sd, forge, item)?) {
        fail!("{}: 설치 전 기록이 달라졌습니다. 백업과 SD를 확인하세요.", item.label);
    }
    let current = item_state(tool, forge, item, plat);
    if plan.expected.get(k) != Some(&current) || plat.checked_title_version(item.media, item.tid)? != current.have {
        fail!("{}: 설치 상태가 달라졌습니다. 다시 읽은 뒤 확인하세요.", item.label);
    }
    Ok(())
}

fn prepare_originals(tool: &mut Tool, forge: &Forge, plan: &Plan, plat: &mut dyn Plat, report: &dyn Report) -> Res<Vec<Option<(Before, Option<u16>)>>> {
    let sd = tool.env.sd.clone();
    let mut before = Vec::with_capacity(forge.items.len());
    for (k, item) in forge.items.iter().enumerate() {
        check_cancel(report)?;
        confirm_item(tool, forge, plan, k, plat)?;
        let current = &plan.expected[k];
        if current.done {
            before.push(None);
            continue;
        }
        let have = current.have;
        if let Some(old) = plan.before[k] {
            if have.is_some_and(|v| item.official != Some(v) && !item.accepts(v)) {
                fail!("{}: 설치를 시작한 뒤 다른 버전으로 바뀌었습니다.", item.label);
            }
            if let Before::Installed(version, sha) = old {
                original_for_rollback(tool, item, version, Some(&sha), report)?;
            }
            before.push(Some((old, have)));
            continue;
        }
        let Some(version) = have else {
            if cia::interrupted(&sd, item.tid) {
                fail!("{}: 끊긴 설치의 이전 상태를 알 수 없습니다. 먼저 되돌리기를 확인하십시오.", item.label);
            }
            before.push(Some((Before::Absent, None)));
            continue;
        };
        if item.official != Some(version) || cia::interrupted(&sd, item.tid) {
            fail!("{}: 기존 v{version}의 설치 전 상태를 확인할 수 없습니다.", item.label);
        }
        report.step(&format!("원래 설치된 {} v{version} 확인", item.label));
        let generated = plan.undo.iter().find(|(job, _)| *job == k)
            .and_then(|(_, u)| tool.state.packs.get(*u)).cloned();
        let sha = if let Some(undo) = generated {
            let path = undo_path(&sd, item.tid, undo.version);
            if undo.self_contained() {
                // 팩만으로 정발 CIA를 만든다. 설치본은 읽을 수 있을 때만 표본으로 대조한다(실기 FS는 D9004676으로 거부한다).
                if undo.target_differs(plat) {
                    fail!("{}: 설치된 v{version}의 내용이 정발판과 다릅니다. 기존 타이틀은 유지합니다.", item.label);
                }
                let kept = util::file_size(&path) == Some(undo.output_size)
                    && cia::probe(&path).and_then(|info| cia::verify_file(&info, None, Some(&undo.output_sha), report)).is_ok();
                check_cancel(report)?;
                if !kept {
                    undo.build(plat, &path, report)?;
                    cia::verify_file(&cia::probe(&path)?, None, Some(&undo.output_sha), report)?;
                }
                report.log(&format!("되돌리기용 정발 {} v{version} 파일을 팩에서 만들어 SHA-256을 확인했습니다.", item.label));
            } else if (0..undo.sources.len()).all(|s| undo.source_ready(plat, s)) {
                undo.build(plat, &path, report)?;
                cia::verify_file(&cia::probe(&path)?, None, Some(&undo.output_sha), report)?;
            } else {
                // 설치본을 열 수 없을 때만 팩과 바이트가 같은 정발 복원 사본을 허용한다.
                // 읽을 수 있으나 표본이 다른 설치본은 교체하지 않는다.
                for source in &undo.sources {
                    if source.tid != item.tid || source.version != version || source.media != item.media {
                        fail!("정발 복원 팩의 원본이 다릅니다.");
                    }
                    match plat.content_open(item.media, item.tid, source.index) {
                        Err(Fail::Msg(e)) if e.ends_with("(FS 결과 D9004676)") => {}
                        _ => fail!("설치된 정발 자료를 확인할 수 없습니다. 기존 타이틀은 유지합니다."),
                    }
                }
                let info = cia::probe(&path)?;
                if info.tid != item.tid || info.version != version || info.encrypted || !plat.title_ticket(item.tid) {
                    fail!("정발 복원 파일 또는 본체 티켓을 확인할 수 없습니다.");
                }
                cia::verify_file(&info, None, Some(&undo.output_sha), report)?;
                report.log("설치본 읽기 제한으로 팩의 SHA-256과 일치하는 정발 원복 파일을 확인했습니다.");
            }
            tool.state.cias = None;
            undo.output_sha
        } else {
            let (original, sha) = original_for_rollback(tool, item, version, None, report)?;
            // 사용자가 준 평문 원본은 설치된 RomFS와 끝까지 대조한다.
            installed_matches(plat, item.media, &original, report)?;
            sha
        };
        before.push(Some((Before::Installed(version, sha), Some(version))));
    }
    Ok(before)
}

fn move_stale(tool: &Tool, forge: &Forge, report: &dyn Report) -> Res<()> {
    for tid in stale_dirs(tool, forge) {
        let dst = format!("{}/luma/titles/{tid:016X}", tool.env.backup_dir);
        util::move_tree(&luma::title_dir(&tool.env, tid), &dst)?;
        report.log(&format!("치움: luma/titles/{tid:016X}(새 버전과 겹치는 이전 패치 폴더 → 백업)"));
    }
    Ok(())
}

/// 계획대로 만들어 설치한다.
pub fn install(tool: &mut Tool, index: usize, plan: &Plan, stamp: &str, plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
    if let Some(problem) = plan.problems.first() {
        fail!("{problem}");
    }
    let forge = tool.pkg.forges[index].clone();
    let sd = tool.env.sd.clone();
    if plat.battery_low() {
        fail!("배터리가 얼마 남지 않았습니다. 충전기를 꽂은 뒤 다시 하십시오(설치 중 전원이 꺼지면 위험합니다)");
    }
    if read_record(&rollback_record(&sd, &forge))?.is_some() {
        fail!("되돌리기가 끝나지 않았습니다. 먼저 ｢원래대로 되돌리기｣를 이어서 하십시오.");
    }
    // 두 번째 타이틀의 구입 티켓을 보존할 수 없어 첫 번째만 바뀌는 일을 막는다.
    // 이 단계에서는 사본만 만든다. 설치 전 기록은 실제 설치 직전부터 남긴다.
    let mut checked_tickets = std::collections::BTreeMap::new();
    if forge.save.as_deref() == Some("plaza") {
        for (k, item) in forge.items.iter().enumerate() {
            check_cancel(report)?;
            confirm_item(tool, &forge, plan, k, plat)?;
            if !plan.expected[k].done {
                report.step(&format!("구입 티켓 보존 확인: {}", item.label));
                checked_tickets.insert(k, tickets::preflight(&sd, item.tid, plat)?);
            }
        }
    }
    tool.state.cias = None;
    let originals = prepare_originals(tool, &forge, plan, plat, report)?;
    // 본체의 타이틀을 건드리기 전에 세이브를 떠 둔다
    let pending = plan.expected.iter().any(|i| !i.done);
    if let (true, Some(set)) = (pending, forge.save.as_deref().and_then(|id| tool.pkg.find_save(id)).cloned()) {
        savebak::check(tool.state.region_ok, &set, plat)?;
        let started = plan.expected.iter().any(|i| i.done)
            || forge.items.iter().any(|i| util::exists(&item_record(&sd, &forge, i, "before")) || cia::interrupted(&sd, i.tid));
        if !started {
            let made = savebak::snapshot(&sd, &set, stamp, plat, report, set.id == "plaza")?
                .ok_or_else(|| Fail::Msg("설치 전 백업을 만들지 못했습니다.".into()))?;
            let manifest = savebak::verify_for(&set, &made.folder, report)?;
            savebak::check_baseline(&manifest)?;
            match plaza_save(&set.id, &made.folder, &made.files)? {
                PlazaSave::Late => fail!("후기판 진행 기록입니다. 설치 전 정발판 백업을 확인할 수 없어 중단했습니다."),
                PlazaSave::StockUpdate => {
                    let compatible = forge.items.iter().zip(&plan.expected).any(|(item, state)| {
                        is_update(item) && state.have.is_some() && state.have == item.official
                            && (item.media != Media::Sd || plat.title_ticket(item.tid))
                    });
                    if !compatible {
                        fail!("이 광장 세이브는 정발 업데이트가 있어야 열립니다. 설치를 중단했습니다. 정발 업데이트가 설치된 원래 SD 카드에서 광장이 열리는지 확인하세요.");
                    }
                }
                PlazaSave::Other => {}
            }
            let name = made.folder.rsplit('/').next().unwrap_or_default();
            let pin = util::hex(&util::sha_file(&util::join(&made.folder, "manifest.txt"))?.0);
            util::write_file(&memo_path(&sd, &forge), format!("save {name}\nsha256 {pin}\n").as_bytes())?;
        }
        let saved = saved_before(&sd, &forge).ok_or_else(|| Fail::Msg("설치 전 백업을 확인할 수 없습니다. 기존 상태를 유지합니다.".into()))?;
        savebak::verify_for(&set, &saved, report)?;
    }
    let mut jobs = Vec::new();
    for (k, (item, original)) in forge.items.iter().zip(originals).enumerate() {
        check_cancel(report)?;
        let state = &plan.expected[k];
        if state.done {
            continue;
        }
        let (before, previous) = original.ok_or_else(|| Fail::Msg("설치 전 상태가 바뀌었습니다. 계획을 다시 확인하십시오.".into()))?;
        let Some(p) = state.pack else {
            fail!("｢{}｣ 팩 파일이 SD 카드의 k3ee/packs 폴더에 없습니다", item.label);
        };
        let pack = tool.state.packs[p].clone();
        let made = work_path(&sd, &pack);
        // 만들어 둔 파일이 온전하면 그대로 쓴다(만든 뒤 설치하다 멈춘 경우)
        let cached = if plan.cached.contains(&k) && util::file_size(&made) == Some(pack.output_size) {
            report.step(&format!("만들어 둔 파일 확인: {}", item.label));
            let checked = cia::probe(&made).and_then(|info| cia::Prepared::open(info, pack.output_sha, report)).ok();
            check_cancel(report)?;
            checked
        } else { None };
        let prepared = if let Some(checked) = cached {
            checked
        } else {
            // 크기만 맞는 불완전한 중간 파일은 다음 시도까지 원본 CIA 검색을 막아서는 안 된다.
            let mut fallback = Plan::default();
            let sources = if plan.cached.contains(&k) {
                report.step("만들어 둔 파일을 쓸 수 없어 원본을 다시 확인합니다.");
                plan_materials(&mut fallback, &sd, &forge, k, &pack, &mut None, plat, report);
                if let Some(problem) = fallback.problems.first() { fail!("{problem}"); }
                cia::ready_to_install(plat, pack.media, pack.output_size)?;
                &fallback.sources
            } else { &plan.sources };
            let direct = |tid, version| sources.iter().find(|(job, info)| *job == k && info.tid == tid && info.version == version);
            for (_, info) in sources.iter().filter(|(job, _)| *job == k) {
                report.step(&format!("자료용 CIA 확인: {}", material_name(&forge, item, info.tid, info.version)));
                let current = cia::probe(&info.path)?;
                if current.tid != info.tid || current.version != info.version || current.encrypted
                    || current.layout.content_off != info.layout.content_off || current.size != info.size {
                    fail!("원본 CIA가 바뀌었습니다. 다시 확인하십시오.");
                }
                cia::verify_file(info, None, None, report)?;
            }
            for (s, source) in pack.sources.iter().enumerate() {
                if let Some((_, info)) = direct(source.tid, source.version) {
                    super::cia_resource::content(info, source)?;
                } else if !pack.source_ready(plat, s) {
                    fail!("{}: 원본이 바뀌었습니다. 다시 확인하십시오.", item.label);
                }
            }
            report.step(&format!("만드는 중: {} v{}", item.label, pack.version));
            pack.build_from(&made, report, &mut |s| match direct(s.tid, s.version) {
                Some((_, info)) => super::cia_resource::content(info, s),
                None => plat.content_open(s.media, s.tid, s.index),
            })?;
            report.log(&format!("만듦: {} v{}({})", item.label, pack.version, util::format_size(pack.output_size)));
            report.step(&format!("만든 파일 다시 읽기: {}", item.label));
            cia::Prepared::open(cia::probe(&made)?, pack.output_sha, report)?
        };
        let info = prepared.info();
        if info.tid != pack.tid || info.version != pack.version || info.encrypted {
            fail!("만든 파일이 팩의 대상과 다릅니다");
        }
        if let Some(guard) = checked_tickets.get(&k) {
            cia::check_ticket(info, guard)?;
        }
        let target = cia::InstallTarget { media: pack.media, previous };
        target.check(plat, info.tid)?;
        cia::ready_to_install(plat, pack.media, info.size)?;
        jobs.push((k, before, target, prepared));
    }
    // 제작이 오래 걸려도 두 대상과 설치 전 기록이 모두 그대로일 때만 첫 타이틀을 바꾼다.
    for k in 0..forge.items.len() {
        confirm_item(tool, &forge, plan, k, plat)?;
    }
    if let Some(set) = forge.save.as_deref().and_then(|id| tool.pkg.find_save(id)) {
        savebak::check(tool.state.region_ok, set, plat)?;
    }
    for (k, before, target, prepared) in jobs {
        check_cancel(report)?;
        let item = &forge.items[k];
        if plan.before[k].is_none() {
            before.write(&sd, &forge, item)?;
        }
        move_stale(tool, &forge, report)?;
        let version = prepared.info().version;
        let made = prepared.info().path.clone();
        report.step(&format!("설치하는 중: {} v{version}", item.label));
        prepared.install(plat, &sd, target, report)?;
        util::remove_file(&made)?;
        report.log(&format!("설치: {} v{version}", item.label));
    }
    move_stale(tool, &forge, report)?;
    util::prune_empty(&format!("{sd}/k3ee/work"), &format!("{sd}/k3ee"));
    tool.refresh_titles(plat);
    tool.evaluate_all();
    evaluate_all(tool, plat);
    if forge.save.as_deref() == Some("plaza") {
        let state = &tool.state.forges[index];
        if state.status != ForgeStatus::Done {
            // 추가 콘텐츠를 넣고 보니 이전 판 업데이트로는 안 되는 본체였다: 남은 일은 업데이트를 다시 만드는 것뿐이다.
            if !state.needs_report && state.items.iter().any(|i| i.outdated) && state.items.iter().all(|i| i.done || i.outdated) {
                fail!("설치 후 확인 필요: {}", state.reason);
            }
            fail!("설치 후 확인 필요: {} 재설치를 반복하지 말고 점검 보고서를 확인하세요.", state.reason);
        }
        report.log(&forge.note);
    }
    Ok(())
}

#[derive(Clone, Debug)]
pub enum Revert {
    Install(CiaInfo, [u8; 32]),
    Remove,
    Tickets(Option<u64>),
}

#[derive(Clone, Debug, Default)]
pub struct RollbackPlan {
    pub steps: Vec<(usize, Revert)>,
    /// 예전 도구가 업데이트 없이 0x3b 세이브를 백업한 경우에만 경고한다.
    pub stock_warning: Option<&'static str>,
    /// None: 새 작업. Some(None): 이전에 세이브를 그대로 두기로 했다.
    pub resume: Option<Option<String>>,
    have: Vec<Option<u16>>,
    records: Vec<(Option<Before>, Option<String>)>,
    memo: Option<String>,
    rollback: Option<String>,
}

impl RollbackPlan {
    pub fn is_empty(&self) -> bool {
        self.steps.is_empty() && self.resume.is_none()
    }
}

fn ticket_to_keep(sd: &str, tid: u64, plat: &mut dyn Plat) -> Res<Option<u64>> {
    let Some(journal) = tickets::load(sd, tid)? else { return Ok(None) };
    if !journal.before.is_empty() {
        return Ok(None);
    }
    let Some(now) = plat.ticket_ids(tid) else { return Ok(None) };
    // 이전 판의 도중 기록도 처리하되, 실행에 쓰는 티켓 한 장은 남긴다.
    Ok(match now.as_slice() {
        [only] if journal.added.contains(only) => Some(*only),
        _ => None,
    })
}

pub fn rollback_plan(tool: &mut Tool, index: usize, plat: &mut dyn Plat, report: &dyn Report) -> Res<RollbackPlan> {
    let forge = tool.pkg.forges[index].clone();
    let sd = tool.env.sd.clone();
    tool.state.cias = None;
    let rollback = read_record(&rollback_record(&sd, &forge))?;
    let resume = rollback.as_deref().map(|name| {
        if name == "-" {
            return Ok(None);
        }
        let set = forge.save.as_deref().filter(|_| simple_name(name))
            .ok_or_else(|| Fail::Msg("되돌리기 기록의 세이브 이름이 올바르지 않습니다.".into()))?;
        Ok(Some(format!("{sd}/k3ee/save-backup/{set}/{name}")))
    }).transpose()?;
    let memo = read_record(&memo_path(&sd, &forge))?;
    let mut plan = RollbackPlan { resume, rollback, memo, ..RollbackPlan::default() };
    for (k, item) in forge.items.iter().enumerate() {
        check_cancel(report)?;
        let st = item_state(tool, &forge, item, plat);
        plan.have.push(st.have);
        let cut_off = cia::interrupted(&sd, item.tid);
        let pending = item_record(&sd, &forge, item, "tickets");
        let before = Before::read(&sd, &forge, item)?;
        let ticket_record = read_record(&pending)?;
        plan.records.push((before, ticket_record.clone()));
        let action = if let Some(text) = ticket_record {
            let keep = if text == "-" { None } else {
                Some(u64::from_str_radix(&text, 16).map_err(|_| Fail::Msg(format!("티켓 되돌리기 기록이 손상됐습니다: {pending}")))?)
            };
            Revert::Tickets(keep)
        } else if let Some(before) = before {
            match before {
                Before::Absent => {
                    if st.have.is_some_and(|v| !item.accepts(v) && item.official != Some(v)) {
                        fail!("{}: 설치한 뒤 다른 버전으로 바뀌었습니다. 이 항목을 지우지 않습니다.", item.label);
                    }
                    if st.have.is_none() {
                        Revert::Tickets(None)
                    } else if st.have == item.official && !st.done && !cut_off {
                        Revert::Tickets(ticket_to_keep(&sd, item.tid, plat)?)
                    } else {
                        Revert::Remove
                    }
                }
                Before::Installed(version, hash) => {
                    match st.have {
                        Some(v) if v != version && !item.accepts(v) => {
                            fail!("{}: 설치한 뒤 다른 버전으로 바뀌었습니다. 이 항목을 바꾸지 않습니다.", item.label);
                        }
                        Some(v) if v == version && !cut_off && !item.accepts(version) => {
                            Revert::Tickets(ticket_to_keep(&sd, item.tid, plat)?)
                        }
                        _ => {
                            let (saved, _) = original_for_rollback(tool, item, version, Some(&hash), report)?;
                            Revert::Install(saved, hash)
                        }
                    }
                }
            }
        } else if unfinished_tickets(&sd, item, &st) {
            Revert::Tickets(if st.have.is_some() { ticket_to_keep(&sd, item.tid, plat)? } else { None })
        } else if legacy_target(tool, item, &st, plat)
            || (cut_off && st.have.is_none_or(|v| item.official == Some(v) || item.accepts(v))
                && tickets::load(&sd, item.tid)?.is_some())
        {
            let Some(version) = item.official else {
                fail!("{}: 이전 판의 설치 전 상태를 알 수 없습니다. 이 항목을 지우지 않습니다.", item.label);
            };
            let (saved, hash) = original_for_rollback(tool, item, version, None, report)?;
            Revert::Install(saved, hash)
        } else {
            continue;
        };
        plan.steps.push((k, action));
    }
    // 기록을 잃은 타이틀 하나를 남겨 두고 다른 하나와 세이브만 정발판으로 되돌리지 않는다.
    if forge.save.as_deref() == Some("plaza") && !plan.is_empty() {
        for (k, item) in forge.items.iter().enumerate() {
            if plan.have[k].is_some() && plan.have[k] != item.official
                && !plan.steps.iter().any(|(n, action)| *n == k && !matches!(action, Revert::Tickets(_)))
            {
                fail!("{}: 설치 전 상태를 확인할 수 없어 광장 전체를 그대로 둡니다. 원래 SD의 백업과 기록을 확인하세요.", item.label);
            }
        }
        // 기존 백업으로 원상복구할 선택은 남긴다. 없었던 정발 업데이트를 임의로 설치하지 않는다.
        let no_update = forge.items.iter().enumerate().any(|(k, item)| {
            is_update(item) && match plan.steps.iter().find(|(i, _)| *i == k).map(|(_, action)| action) {
                Some(Revert::Remove) => true,
                Some(Revert::Install(..)) => false,
                _ => plan.have[k].is_none(),
            }
        });
        if no_update && plan.resume.is_none() {
            if let Some(folder) = saved_before(&sd, &forge) {
                let manifest = savebak::read_manifest(&folder)?;
                if plaza_save("plaza", &folder, &manifest.files)? == PlazaSave::StockUpdate {
                    plan.stock_warning = Some("설치 전에도 정발 업데이트가 없었습니다. 이 백업으로 되돌리면 정발 업데이트를 복구할 때까지 광장을 열 수 없습니다. 설치에 쓴 SD 카드와 백업을 먼저 확인하세요.");
                }
            }
        }
    }
    Ok(plan)
}

fn confirm_rollback(sd: &str, forge: &Forge, plan: &RollbackPlan, plat: &mut dyn Plat) -> Res<()> {
    if read_record(&rollback_record(sd, forge))? != plan.rollback || read_record(&memo_path(sd, forge))? != plan.memo {
        fail!("되돌리기 기록이 달라졌습니다. 다시 읽은 뒤 확인하세요.");
    }
    for (k, item) in forge.items.iter().enumerate() {
        let records = (Before::read(sd, forge, item)?, read_record(&item_record(sd, forge, item, "tickets"))?);
        if plan.records.get(k) != Some(&records) || plan.have.get(k) != Some(&plat.checked_title_version(item.media, item.tid)?) {
            fail!("{}: 본체 상태나 설치 전 기록이 바뀌었습니다. 계획을 다시 확인하십시오.", item.label);
        }
    }
    Ok(())
}

fn simple_name(name: &str) -> bool {
    !name.is_empty() && name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
}

pub fn rollback(tool: &mut Tool, index: usize, plan: &RollbackPlan, save: Option<&str>, stamp: &str, plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
    let forge = tool.pkg.forges[index].clone();
    let sd = tool.env.sd.clone();
    let record = rollback_record(&sd, &forge);
    let set = forge.save.as_deref().and_then(|id| tool.pkg.find_save(id)).cloned();
    let save = plan.resume.as_ref().map_or(save, |resume| resume.as_deref());
    if plan.is_empty() {
        return Ok(());
    }
    if !tool.state.region_ok {
        fail!("한국판(KOR) 본체 전용입니다.");
    }
    if plat.battery_low() {
        fail!("배터리가 얼마 남지 않았습니다. 충전기를 연결한 뒤 되돌리십시오.");
    }
    confirm_rollback(&sd, &forge, plan, plat)?;
    if let Some(warning) = plan.stock_warning {
        report.log(warning);
    }
    let baseline = saved_before(&sd, &forge);
    if forge.save.as_deref() == Some("plaza") && matches!(plan.resume, Some(None))
        && (read_record(&memo_path(&sd, &forge))?.is_some() || plan.steps.iter().any(|(_, a)| !matches!(a, Revert::Tickets(_))))
    {
        fail!("광장 되돌리기 기록에 설치 전 세이브가 없습니다. 백업과 기록을 보존하고 점검 보고서를 만드세요.");
    }
    let save = if forge.save.as_deref() == Some("plaza") && !matches!(plan.resume, Some(None)) {
        if save.is_some() && save != baseline.as_deref() {
            fail!("이 광장에 지정한 설치 직전 백업만 복원할 수 있습니다.");
        }
        if baseline.is_none() && (read_record(&memo_path(&sd, &forge))?.is_some() || plan.steps.iter().any(|(_,a)| !matches!(a, Revert::Tickets(_)))) {
            fail!("광장 설치 전 백업이 없거나 손상됐습니다. 현재 상태를 유지합니다.");
        }
        baseline.as_deref()
    } else { save };
    if let (Some(folder), Some(set)) = (save, &set) {
        savebak::check(tool.state.region_ok, set, plat)?;
        report.step("세이브 백업 사본을 확인하는 중");
        let manifest = savebak::verify_for(set, folder, report)?;
        savebak::check_baseline(&manifest)?;
        savebak::preflight(set, &manifest, plat)?;
        if plan.resume.is_none() && plaza_save(&set.id, folder, &manifest.files)? == PlazaSave::Late {
            fail!("후기판에서 만든 광장 세이브입니다. 정발판 복원에 쓸 수 없습니다.");
        }
    }
    let mut prepared = std::collections::BTreeMap::new();
    for (k, action) in &plan.steps {
        check_cancel(report)?;
        let item = &forge.items[*k];
        if forge.save.as_deref() == Some("plaza") {
            report.step(&format!("구입 티켓 보존 확인: {}", item.label));
            let guard = tickets::preflight(&sd, item.tid, plat)?;
            if let Revert::Install(info, _) = action {
                cia::check_ticket(info, &guard)?;
            }
        }
        if let Revert::Install(info, sha) = action {
            // 두 항목 중 하나라도 복원할 수 없으면 어느 것도 건드리지 않는다.
            report.step(&format!("되돌리기 사본 확인: {}", item.label));
            prepared.insert(*k, cia::Prepared::open(info.clone(), *sha, report)?);
            cia::ready_to_install(plat, item.media, info.size)?;
        }
    }
    check_cancel(report)?;
    confirm_rollback(&sd, &forge, plan, plat)?;
    if plan.resume.is_none() {
        if plan.steps.iter().any(|(_, step)| !matches!(step, Revert::Tickets(_))) {
            if let Some(set) = &set {
                savebak::check(tool.state.region_ok, set, plat)?;
                if let Some(kept) = savebak::backup(&sd, set, stamp, plat, report)? {
                    savebak::verify_for(set, &kept.folder, report)?;
                    // restore_inner에서도 쓰기 직전 사본이 필요하다. 공간 부족은 타이틀을 바꾸기 전에 알린다.
                    if save.is_some() {
                        savebak::check_space(plat, kept.bytes)?;
                    }
                }
            }
        }
        let name = save.map_or("-", |path| path.rsplit('/').next().unwrap_or_default());
        if !simple_name(name) {
            fail!("되돌릴 세이브 이름이 올바르지 않습니다.");
        }
        util::write_file(&record, format!("{name}\n").as_bytes())?;
    }
    for (k, action) in &plan.steps {
        check_cancel(report)?;
        let item = &forge.items[*k];
        let keep = match action {
            Revert::Install(info, _) => {
                report.step(&format!("정발 버전 설치: {} v{}", item.label, info.version));
                let target = cia::InstallTarget { media: item.media, previous: plan.have[*k] };
                prepared.remove(k).ok_or_else(|| Fail::Msg("되돌리기 사본 확인 실패".into()))?
                    .install(plat, &sd, target, report)?;
                report.log(&format!("되돌림: {} → 정발 v{}", item.label, info.version));
                info.ticket_id
            }
            Revert::Remove => {
                report.step(&format!("설치 전 상태로 되돌리는 중: {}", item.label));
                let expected = plan.have[*k].ok_or_else(|| Fail::Msg("삭제할 타이틀의 버전을 확인할 수 없습니다.".into()))?;
                plat.delete_title(item.media, item.tid, expected)?;
                report.log(&format!("지움: {}(설치 전에는 없었음)", item.label));
                None
            }
            Revert::Tickets(keep) => *keep,
        };
        let pending = item_record(&sd, &forge, item, "tickets");
        if !util::exists(&pending) {
            let text = keep.map_or_else(|| "-\n".into(), |id| format!("{id:016X}\n"));
            util::write_file(&pending, text.as_bytes())?;
        }
        tickets::restore(&sd, item.tid, keep, stamp, plat, report)?;
        cia::clear_interrupted(&sd, item.tid)?;
        util::remove_file(&item_record(&sd, &forge, item, "before"))?;
        util::remove_file(&pending)?;
    }
    if let (Some(folder), Some(set)) = (save, &set) {
        // 세이브를 넘기기 직전에도 후기판이 남지 않았는지 확인한다. 실패하면 재개 기록을 보존한다.
        if set.id == "plaza" {
            for item in &forge.items {
                let have = plat.checked_title_version(item.media, item.tid)?;
                if have.is_some() && have != item.official {
                    fail!("{}: 정발판으로 돌아갔는지 확인되지 않아 세이브 복원을 멈췄습니다. 원래대로 되돌리기를 이어서 하세요.", item.label);
                }
            }
        }
        savebak::restore_inner(&sd, set, folder, stamp, tool.state.region_ok, plat, report, true)?;
        report.log(&format!("세이브를 설치 전 백업으로 되돌림: {}", set.label));
    }
    util::remove_file(&record)?;
    util::remove_file(&memo_path(&sd, &forge))?;
    tool.refresh_titles(plat);
    tool.evaluate_all();
    evaluate_all(tool, plat);
    Ok(())
}
