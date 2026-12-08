//! 만들어 설치: 설치본에 패치를 얹을 수 없는 업데이트·추가 콘텐츠를 본체에서 다시 만들어 설치한다.
//!
//! 순서(항목마다): 팩 확인 → 원본(설치된 정발 타이틀) 확인, 없으면 SD의 CIA를 찾아 설치 → 세이브 백업 →
//! 되돌릴 때 쓸 정발 CIA가 SD에 없으면 설치된 정발판에서 만들어 둠 →
//! 팩으로 CIA를 만들어 SD에 씀(전체 해시 확인) → 겹치면 안 되는 옛 Luma 폴더를 백업으로 옮김 →
//! 다시 읽어 확인한 뒤 설치 → 버전 확인 → 임시 파일 지움.
//! 본체의 타이틀을 지우는 것은 "다시 읽어 확인"까지 끝난 뒤뿐이다.
//!
//! 티켓은 `tickets`가 지킨다: 있던 티켓은 SD에 떠 두고 지우지 않으며, 되돌리면 설치 전의 티켓 구성으로 돌아간다.
//! 되돌리기는 설치 전 세이브로 함께 되돌릴 수 있다(후기판은 세이브 형식을 바꾸므로 정발판이 못 읽을 수 있다).

use super::cia::{self, CiaInfo};
use super::feature::Tool;
use super::luma;
use super::pack::{Pack, TARGET};
use super::pkg::{Forge, ForgeItem, Media};
use super::savebak;
use super::tickets;
use super::util;
use super::{check_cancel, Report, Res};
use crate::fail;
use crate::plat::Plat;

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

#[derive(Clone, Debug, Default)]
pub struct ItemState {
    pub have: Option<u16>,
    /// 목표 버전이 설치돼 있고 이 도구가 만든 것으로 확인됐다
    pub done: bool,
    /// `State::packs`의 번호
    pub pack: Option<usize>,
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

/// 만들어 설치하기 직전에 떠 둔 세이브 백업 폴더(지워졌으면 None).
pub fn saved_before(sd: &str, forge: &Forge) -> Option<String> {
    let set = forge.save.as_deref()?;
    let data = util::read_file(&memo_path(sd, forge), 4096).ok()?;
    let text = String::from_utf8(data).ok()?;
    let name = text.lines().find_map(|line| line.strip_prefix("save "))?.trim();
    let simple = !name.is_empty() && name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_');
    let folder = format!("{sd}/k3ee/save-backup/{set}/{name}");
    (simple && util::exists(&format!("{folder}/manifest.txt"))).then_some(folder)
}

fn stale_dirs(tool: &Tool, forge: &Forge) -> Vec<u64> {
    let ours = |tid: u64| tool.pkg.modules.iter().any(|m| !m.sysmodule && m.luma_tid == tid);
    forge.stale.iter().copied().filter(|&tid| !ours(tid) && util::is_dir(&luma::title_dir(&tool.env, tid))).collect()
}

fn item_state(tool: &Tool, item: &ForgeItem, plat: &mut dyn Plat) -> ItemState {
    let have = plat.title_version(item.media, item.tid);
    let pack = tool.state.packs.iter().position(|p| !p.undo && p.tid == item.tid && p.version == item.version && p.media == item.media);
    // SD 타이틀은 지금 켠 본체에 티켓이 있어야 실행된다(다른 본체에서 설치한 SD)
    // 설치가 끊긴 채 남은 타이틀은 번호가 맞아도 설치된 것으로 치지 않는다
    let mut done = have.is_some_and(|v| item.accepts(v)) && !cia::interrupted(&tool.env.sd, item.tid) && (item.media == Media::Nand || plat.title_ticket(item.tid));
    if done && item.official == have {
        // 번호가 정발과 같다: 내용 표본으로 가린다
        done = pack.is_some_and(|p| tool.state.packs[p].probes_match(plat, TARGET) == Some(true));
    }
    ItemState { have, done, pack }
}

/// 이 항목은 정발 그대로다: 정발 번호이고, 이 도구가 만든 것으로 확인되지 않았고, 끊긴 설치의 표식도 없다.
/// 되돌릴 것이 없으므로 되돌리기가 이 항목을 지우거나 다시 설치하지 않는다
/// (정발 CIA가 SD에 없으면 지우게 되어 산 추가 콘텐츠를 잃는다 — 2026-12-07 촬영 중 발견).
fn is_stock(tool: &Tool, item: &ForgeItem, st: &ItemState) -> bool {
    st.have.is_some() && st.have == item.official && !st.done && !cia::interrupted(&tool.env.sd, item.tid)
}

/// 되돌릴 것이 있다: 이 도구가 바꾼 버전이나 끊긴 설치가 남은 항목이 하나라도 있다(마지막 평가 때의 값).
pub fn has_changes(tool: &Tool, index: usize) -> bool {
    tool.state.forges[index].changed
}

fn evaluate(tool: &Tool, index: usize, plat: &mut dyn Plat) -> ForgeState {
    let forge = &tool.pkg.forges[index];
    let mut st = ForgeState { stale: stale_dirs(tool, forge), ..ForgeState::default() };
    st.items = forge.items.iter().map(|item| item_state(tool, item, plat)).collect();
    st.changed = forge.items.iter().zip(&st.items).any(|(item, s)| s.have.is_some() && !is_stock(tool, item, s));
    let done = st.items.iter().filter(|i| i.done).count();
    let base_missing = forge.base.is_some_and(|(tid, media)| plat.title_version(media, tid).is_none());
    st.base_missing = base_missing;
    if !tool.state.region_ok {
        st.status = ForgeStatus::Blocked;
        st.reason = "한국판(KOR) 본체 전용입니다.".into();
    } else if base_missing {
        st.status = ForgeStatus::Blocked;
        st.reason = format!("대상 소프트({:016X})가 이 본체에 설치돼 있지 않습니다.", forge.base.unwrap().0);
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
    pub lines: Vec<String>,
    pub problems: Vec<String>,
    /// 먼저 설치할 정발 CIA(원본) — (항목 번호, 파일)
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

/// 설치 계획을 세운다(본체는 읽기만 한다).
pub fn plan(tool: &mut Tool, index: usize, plat: &mut dyn Plat, report: &dyn Report) -> Plan {
    tool.state.packs = super::pack::list(&tool.env.sd);
    tool.state.forges[index] = evaluate(tool, index, plat);
    let forge = tool.pkg.forges[index].clone();
    let st = tool.state.forges[index].clone();
    let mut out = Plan::default();
    if st.status == ForgeStatus::Blocked {
        out.problems.push(st.reason);
        return out;
    }
    let mut borrowed: Vec<String> = Vec::new();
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
        let made = work_path(&tool.env.sd, &pack);
        if util::file_size(&made) == Some(pack.output_size) {
            out.lines.push(format!("{}: 만들어 둔 파일을 확인한 뒤 설치", item.label));
            out.space = out.space.max(pack.output_size);
            continue;
        }
        let mut needed: Vec<(u64, u16, Media)> = Vec::new();
        for s in 0..pack.sources.len() {
            let source = &pack.sources[s];
            if !pack.source_ready(plat, s) && !needed.contains(&(source.tid, source.version, source.media)) {
                needed.push((source.tid, source.version, source.media));
            }
        }
        for (tid, version, media) in needed {
            let same = tid == item.tid;
            let name = material_name(&forge, item, tid, version);
            if media == Media::Nand && !same {
                out.problems.push(format!("본체에 {name} 설치가 필요합니다(본체를 11.16.0-42K로 업데이트했는지 확인하십시오)."));
                continue;
            }
            // 설치돼 있는 것을 그대로 쓰고(어떻게 설치했든), 없거나 온전하지 않으면 SD의 CIA를 설치해 쓴다
            let have = plat.title_version(media, tid);
            match cia::pick(tool.find_cias(report), tid, &[version]).cloned() {
                Some(info) => {
                    let how = if have == Some(version) { "설치된 것이 온전하지 않아 SD의 CIA로 다시 설치" } else { "SD의 CIA로 먼저 설치" };
                    out.lines.push(format!("{name}: {how}({})", short(&info.path, &tool.env.sd)));
                    out.space += info.size;
                    out.sources.push((k, info));
                }
                None => out.problems.push(match have {
                    Some(v) if v == version => format!("{name}: 설치돼 있지만 일부만 설치됐거나 내용이 다릅니다. 전부를 다시 설치하거나 그 CIA 파일을 SD 카드의 cias 폴더에 넣으십시오."),
                    Some(v) => format!("{name}: 다른 버전(v{v})이 설치돼 있습니다. v{version}을 설치하거나 그 CIA 파일을 SD 카드의 cias 폴더에 넣으십시오."),
                    None => format!("{name}: 본체에 설치돼 있지 않고 SD 카드에 CIA 파일도 없습니다. 본체에 설치하거나 CIA 파일을 SD 카드의 cias 폴더에 넣으십시오."),
                }),
            }
        }
        for source in &pack.sources {
            let name = material_name(&forge, item, source.tid, source.version);
            if source.tid != item.tid && !borrowed.contains(&name) {
                borrowed.push(name);
            }
        }
        out.lines.push(format!("{}: v{} 만들어 설치({})", item.label, item.version, util::format_size(pack.output_size)));
        out.space += pack.output_size * 2;
        // 되돌릴 때 쓸 정발판: SD에 CIA가 있으면 그것, 없으면 지금 설치된 정발판에서 만들어 둔다
        if let Some(official) = item.official {
            let from_user = out.sources.iter().any(|(job, info)| *job == k && info.tid == item.tid && info.version == official);
            let kept = from_user || official_cia(tool, item.tid, official, report).is_some();
            let undo = tool.state.packs.iter().position(|p| p.undo && p.tid == item.tid && p.version == official);
            let ready = undo.is_some_and(|u| (0..tool.state.packs[u].sources.len()).all(|s| tool.state.packs[u].source_ready(plat, s)));
            if kept {
                // 그 파일을 그대로 쓴다
            } else if st.items[k].have != Some(official) {
                // 정발판이 설치돼 있지 않다: 되돌리면 이 항목은 지워진다(원래 없던 것)
            } else if let (true, Some(u)) = (ready, undo) {
                let size = tool.state.packs[u].output_size;
                out.lines.push(format!("{}: 되돌리기용 정발 v{official} 파일을 SD에 만들어 둠({})", item.label, util::format_size(size)));
                out.space += size;
                out.undo.push((k, u));
            } else {
                out.lines.push(format!("{}: 정발 v{official}의 CIA가 SD에 없고 만들어 둘 수도 없습니다. 되돌리면 이 항목은 지워집니다", item.label));
            }
        }
    }
    if !st.stale.is_empty() {
        out.lines.push(format!("이전 패치 폴더 {}개를 백업 폴더로 옮김", st.stale.len()));
    }
    if !borrowed.is_empty() {
        out.lines.push(format!("{}: 만드는 데만 씁니다. 설치가 끝난 뒤에는 지워도 됩니다", borrowed.join(", ")));
    }
    if let Some(set) = forge.save.as_deref().and_then(|id| tool.pkg.find_save(id)) {
        if out.problems.is_empty() && st.items.iter().any(|i| !i.done) {
            out.lines.insert(0, format!("{}: SD 카드에 백업", set.label));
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
    // 본체의 타이틀을 건드리기 전에 세이브를 떠 둔다
    let pending = tool.state.forges[index].items.iter().any(|i| !i.done);
    if let (true, Some(set)) = (pending, forge.save.as_deref().and_then(|id| tool.pkg.find_save(id)).cloned()) {
        savebak::check(tool.state.region_ok, &set, plat)?;
        match savebak::backup(&sd, &set, stamp, plat, report)? {
            // 아직 하나도 설치하지 않았을 때의 백업만 "설치 전 세이브"로 적어 둔다(이어서 하는 설치의 백업은 이미 바뀐 세이브다)
            Some(made) if !tool.state.forges[index].items.iter().any(|i| i.done) => {
                let name = made.folder.rsplit('/').next().unwrap_or_default();
                util::write_file(&memo_path(&sd, &forge), format!("save {name}\n").as_bytes())?;
            }
            Some(_) => {}
            None => report.log(&format!("{}: 본체에 세이브가 아직 없어 백업을 건너뜁니다", set.label)),
        }
    }
    for (k, item) in forge.items.iter().enumerate() {
        check_cancel(report)?;
        let state = item_state(tool, item, plat);
        if state.done {
            continue;
        }
        let Some(p) = state.pack else {
            fail!("｢{}｣ 팩 파일이 SD 카드의 k3ee/packs 폴더에 없습니다", item.label);
        };
        let pack = tool.state.packs[p].clone();
        let made = work_path(&sd, &pack);
        // 만들어 둔 파일이 온전하면 그대로 쓴다(만든 뒤 설치하다 멈춘 경우)
        let mut ready = false;
        if util::file_size(&made) == Some(pack.output_size) {
            report.step(&format!("만들어 둔 파일 확인: {}", item.label));
            let info = cia::probe(&made)?;
            ready = cia::verify_file(&info, None, Some(&pack.output_sha), report).is_ok();
            check_cancel(report)?;
        }
        // 되돌리기용 정발 CIA: 설치된 정발판을 건드리기 전에 만들어 둔다
        for (_, u) in plan.undo.iter().filter(|(job, _)| *job == k) {
            let Some(undo) = tool.state.packs.get(*u).cloned().filter(|p| p.undo && p.tid == item.tid) else {
                continue;
            };
            let kept = undo_path(&sd, undo.tid, undo.version);
            if util::file_size(&kept) == Some(undo.output_size) {
                continue;
            }
            report.step(&format!("되돌리기용 정발 파일 만드는 중: {} v{}", item.label, undo.version));
            undo.build(plat, &kept, report)?;
            tool.state.cias = None;
            report.log(&format!("되돌리기용 정발 v{} 파일을 만듦: k3ee/rollback({})", undo.version, util::format_size(undo.output_size)));
        }
        if !ready {
            for (_, info) in plan.sources.iter().filter(|(job, _)| *job == k) {
                let source = pack.sources.iter().position(|s| s.tid == info.tid && s.version == info.version);
                if source.is_some_and(|s| pack.source_ready(plat, s)) {
                    continue;
                }
                let name = material_name(&forge, item, info.tid, info.version);
                report.step(&format!("원본 설치: {name}"));
                let media = source.map_or(item.media, |s| pack.sources[s].media);
                cia::install_file(plat, &sd, info, media, None, None, report)?;
                report.log(&format!("설치: 원본 {name}({})", short(&info.path, &sd)));
            }
            for s in 0..pack.sources.len() {
                if !pack.source_ready(plat, s) {
                    let source = &pack.sources[s];
                    let name = material_name(&forge, item, source.tid, source.version);
                    fail!("{name}(콘텐츠 {})이 팩이 기대하는 것과 다르거나 일부만 설치돼 있습니다. 전부를 다시 설치하십시오", source.index);
                }
            }
            report.step(&format!("만드는 중: {} v{}", item.label, pack.version));
            pack.build(plat, &made, report)?;
            report.log(&format!("만듦: {} v{}({})", item.label, pack.version, util::format_size(pack.output_size)));
        }
        move_stale(tool, &forge, report)?;
        report.step(&format!("설치하는 중: {} v{}", item.label, pack.version));
        let info = cia::probe(&made)?;
        if info.tid != pack.tid || info.version != pack.version {
            fail!("만든 파일이 팩의 대상과 다릅니다");
        }
        cia::install_file(plat, &sd, &info, pack.media, None, Some(&pack.output_sha), report)?;
        util::remove_file(&made)?;
        report.log(&format!("설치: {} v{}", item.label, pack.version));
    }
    move_stale(tool, &forge, report)?;
    util::prune_empty(&format!("{sd}/k3ee/work"), &format!("{sd}/k3ee"));
    tool.refresh_titles(plat);
    tool.evaluate_all();
    evaluate_all(tool, plat);
    Ok(())
}

/// 되돌리기 계획: 이 도구가 바꾼 항목마다 SD에서 찾은 정발 CIA(없으면 지우기만 한다). 정발 그대로인 항목은 넣지 않는다.
pub fn rollback_plan(tool: &mut Tool, index: usize, plat: &mut dyn Plat, report: &dyn Report) -> Vec<(usize, Option<CiaInfo>)> {
    let forge = tool.pkg.forges[index].clone();
    tool.state.cias = None; // 만들어 설치한 뒤 SD가 바뀌었을 수 있다
    let mut out = Vec::new();
    for (k, item) in forge.items.iter().enumerate() {
        let st = item_state(tool, item, plat);
        if st.have.is_none() || is_stock(tool, item, &st) {
            continue;
        }
        let found = item.official.and_then(|version| official_cia(tool, item.tid, version, report));
        out.push((k, found));
    }
    out
}

/// 계획대로 되돌린다: 정발 CIA가 있으면 그것을 설치하고, 없으면 타이틀을 지운다
/// (업데이트를 지우면 본체에 들어 있는 원래 버전으로 돌아가고, 추가 콘텐츠는 없어진다).
/// 티켓은 설치 전 구성으로 돌린다. `save`가 있으면 그 세이브 백업으로도 되돌린다.
pub fn rollback(tool: &mut Tool, index: usize, plan: &[(usize, Option<CiaInfo>)], save: Option<&str>, stamp: &str, plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
    let forge = tool.pkg.forges[index].clone();
    let sd = tool.env.sd.clone();
    let set = forge.save.as_deref().and_then(|id| tool.pkg.find_save(id)).cloned();
    if let (Some(folder), Some(set)) = (save, &set) {
        // 타이틀을 건드리기 전에 사본부터 확인한다
        savebak::check(tool.state.region_ok, set, plat)?;
        report.step("세이브 백업 사본을 확인하는 중");
        savebak::verify(folder, report)?;
    }
    for (k, found) in plan {
        check_cancel(report)?;
        let item = &forge.items[*k];
        match found {
            Some(info) => {
                report.step(&format!("정발 버전 설치: {} v{}", item.label, info.version));
                cia::install_file(plat, &sd, info, item.media, None, None, report)?;
                report.log(&format!("되돌림: {} → 정발 v{}", item.label, info.version));
            }
            None => {
                report.step(&format!("지우는 중: {}", item.label));
                plat.delete_title(item.media, item.tid)?;
                report.log(&format!("지움: {}", item.label));
            }
        }
        tickets::restore(&sd, item.tid, found.as_ref().and_then(|info| info.ticket_id), stamp, plat, report)?;
    }
    if let (Some(folder), Some(set)) = (save, &set) {
        savebak::restore(&sd, set, folder, stamp, tool.state.region_ok, plat, report)?;
        report.log(&format!("세이브를 설치 전 백업으로 되돌림: {}", set.label));
        let _ = std::fs::remove_file(memo_path(&sd, &forge));
    }
    tool.refresh_titles(plat);
    tool.evaluate_all();
    evaluate_all(tool, plat);
    Ok(())
}
