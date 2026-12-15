//! 기능 상태 판정과 켜기·끄기·손보기. 기능은 여러 모듈의 부분(코드 조각·파일)으로 이루어진다.
//! 순서는 늘 같다: 필요한 타이틀의 버전 확인 → 패치 대상의 버전 확인 → 패치 올리기.

use super::cdn;
use super::cia::{self, CiaInfo};
use super::forge::ForgeState;
use super::luma::{self, CodeCheck, IpsReport, ModState};
use super::pack::Pack;
use super::pkg::{Media, Package};
use super::seed;
use super::util;
use super::{check_cancel, Env, Fail, Report, Res};
use crate::fail;
use crate::plat::Plat;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum Status {
    #[default]
    Off,
    On,
    Partial,
    Blocked,
}

/// 사용자에게 보여 줄 타이틀 이름. 모듈 이름이 곧 소프트 이름이지만, 업데이트·추가 콘텐츠를 고치는 모듈은 이름이 패치의 설명이라
/// (본편과 같은 글이 두 줄 나온다) 기능 이름에 무엇인지를 붙인다.
fn want_name(feature: &str, module: &str, tid: u64, split: bool) -> String {
    match tid >> 32 {
        0x0004_000E => format!("{feature} 업데이트"),
        0x0004_008C => format!("{feature} 추가 콘텐츠"),
        0x0004_0000 if split => format!("{feature} 본편"),
        _ => module.to_string(),
    }
}

/// 기능을 쓰려면 먼저 설치돼 있어야 하는 타이틀 하나.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Want {
    pub tid: u64,
    pub media: Media,
    /// 받아들이는 버전(비어 있으면 아무 버전)
    pub versions: Vec<u16>,
    pub name: String,
    pub have: Option<u16>,
}

impl Want {
    pub fn ok(&self) -> bool {
        self.have.is_some_and(|v| self.versions.is_empty() || self.versions.contains(&v))
    }
}

#[derive(Clone, Debug, Default)]
pub struct FeatState {
    pub status: Status,
    /// SD에 이 기능의 패치가 (일부라도) 올라가 있다
    pub enabled: bool,
    /// 막힌 까닭이 "필요한 타이틀이 없음·버전 다름"뿐이다 → 화면에는 "준비 필요"
    pub prepare: bool,
    pub hazards: u32,
    /// 다른 프로젝트(BadgeCade 등)가 이 기능의 패치 파일을 잠시 바꿔 둔 동안이라 켜거나 맞추지 않는다(`ModState::parked`)
    pub parked: bool,
    /// 교체 파일(romfs)만 남고 Luma가 그것을 쓰게 하는 코드 패치가 빠졌다(`ModState::romfs_unhooked`). 손보기가 코드 패치를 먼저 넣는다
    pub unhooked: bool,
    /// 끈 기능의 코드 패치를 romfs 폴더의 남은 파일 때문에 남겨 두었다(`ModState::romfs_held`). 점검·손보기는 다시 켜지 않는다
    pub held: bool,
    pub titles_total: usize,
    pub titles_ok: usize,
    pub reason: String,
    pub wants: Vec<Want>,
}

/// 다른 프로젝트가 패치 파일을 잠시 바꿔 둔 동안의 안내.
pub const PARKED_TEXT: &str =
    "다른 프로젝트(BadgeCade의 ｢프록시 없는 접속｣ 등)가 이 패치 파일을 잠시 바꿔 두었습니다. 그동안은 이 기능의 패치를 넣지 않습니다(넣으면 그쪽을 끌 때 원래 파일이 돌아오지 못합니다). 그 설정을 끈 뒤 켜십시오.";
/// 교체 파일만 남고 그것을 쓰게 하는 코드 패치가 빠진 상태의 안내(전자 설명서 뷰어).
pub const UNHOOKED_TEXT: &str =
    "교체 파일(romfs)은 있는데 그것을 읽게 하는 코드 패치(code.ips)가 빠졌습니다. 이대로 그 앱을 열면 Luma가 멈춥니다. 손보면 코드 패치를 먼저 넣어 바로잡습니다.";
/// 끌 때 romfs 폴더에 다른 파일이 남아 코드 패치를 남겨 둔 상태의 안내.
pub const HELD_TEXT: &str =
    "romfs 폴더에 이 도구가 올리지 않은 파일이 남아 있어 코드 패치(code.ips)를 남겨 두었습니다. 빼면 그 앱을 열 때 Luma가 멈춥니다. 그 파일을 치운 뒤 끄면 모두 빠집니다.";
/// 깊은 점검에서 code.bps가 든 소프트의 코드를 읽지 못한 상태의 안내(다르면 `FOREIGN_CODE_TEXT`).
/// 기능 설명 칸(304px, 0.42배)에서 3줄(2026-12-07 계산)
pub const BPS_MISMATCH_TEXT: &str = "설치된 소프트의 코드를 읽지 못해 code.bps의 원본과 같은지 모릅니다. 다르면 그 앱을 열 때 Luma가 멈춥니다. 손보면 code.ips로 바꿉니다.";
/// 설치된 소프트의 코드가 순정과 다를 때(버전 번호만 같은 고친 판, docs/TESTING.md T68). 기능 설명 칸에서 3줄(2026-12-07 계산)
pub const FOREIGN_CODE_TEXT: &str = "설치된 소프트가 버전 번호만 같은 고친 판이라(코드가 순정과 다름) 코드 패치를 넣지 않습니다. 순정판을 다시 설치한 뒤 켜십시오.";
/// 깊은 점검에서 code.ips 꼴의 코드 패치를 code.bps로 옮길 수 있다고 나온 상태의 안내.
pub const BPS_MOVE_TEXT: &str =
    "코드 패치가 code.ips에 들어 있습니다. 손보면 다른 프로젝트가 code.ips를 바꾸거나 비켜 둬도 빠지지 않는 code.bps로 옮깁니다.";
/// 코드가 읽는 교체 파일(글꼴·문구)이 빠진 상태의 안내(미버스·NNID 설정·배지 뽑기 센터).
pub const STARVED_TEXT: &str =
    "코드 패치는 있는데 그것이 읽는 교체 파일(글꼴·문구) 일부가 없습니다. 이대로 그 소프트를 열면 멈출 수 있습니다. 손보면 파일을 채웁니다.";
/// code.bps가 든 채로 Luma를 이 도구가 code.bps 규칙을 확인하지 않은 판으로 바꾼 상태의 안내(`core::LUMA_BPS_CHECKED`).
pub const LUMA_BPS_TEXT: &str =
    "지금 Luma3DS는 이 도구가 code.bps 규칙을 확인한 판(v10.1~v13.5)이 아닙니다. 다른 프로젝트의 code.ips와 함께 있으면 그 앱을 열 때 멈출 수 있습니다. 손보면 코드 패치를 code.ips로 옮깁니다.";
/// 꺼진 기능의 소프트가 설치돼 있어 그 언어 파일을 남겨 둔 상태의 안내.
pub const KEPT_TEXT: &str =
    "꺼져 있습니다. 이 도구가 설치한 소프트가 남아 있어, 그 소프트가 한국 본체에서 열리자마자 멈추지 않도록 언어 파일만 남겨 두었습니다(코드 패치는 없습니다). 소프트를 지운 뒤 ｢모두 끄기｣를 하면 빠집니다.";
/// 패치 대상의 버전이 바뀌었는데 code.bps가 남은 상태에 덧붙이는 안내.
pub const BPS_STRANDED_TEXT: &str = " 지금 들어 있는 코드 패치(code.bps)는 이 버전에 맞지 않아 그 앱을 열면 Luma가 멈춥니다. 이 기능을 끄십시오.";
/// 그쪽이 끌 때 원래 파일을 되돌리지 못한 상태의 안내.
pub const PARKED_STUCK_TEXT: &str =
    "다른 프로젝트(BadgeCade 등)가 잠시 바꿔 둔 패치를 끄면서 원래 파일을 제자리로 옮기지 못했습니다(Nimbus의 패치가 빠져 Pretendo 접속이 안 될 수 있습니다). 손보면 원래 파일을 제자리에 놓습니다.";

#[derive(Clone, Debug, Default)]
pub struct State {
    pub mods: Vec<ModState>,
    /// 모듈의 패치 대상 타이틀이 본체에 있으면 그 버전
    pub target_version: Vec<Option<u16>>,
    pub title_version: Vec<Option<u16>>,
    /// 기능의 `U` 줄 타이틀의 버전
    pub need_version: Vec<Option<u16>>,
    pub feats: Vec<FeatState>,
    pub forges: Vec<ForgeState>,
    /// SD의 `k3ee/packs`에서 읽은 팩
    pub packs: Vec<Pack>,
    /// SD에서 찾은 CIA(필요할 때 한 번 훑는다. 다시 읽으면 비운다)
    pub cias: Option<Vec<CiaInfo>>,
    pub other_present: Vec<bool>,
    pub ips: IpsReport,
    /// 모듈의 패치 대상 앱에 걸릴 3GX 플러그인의 SD 경로(`plugins::plugin_for`). 로더가 켜져 있는지는 화면 쪽이 본다
    pub plugins: Vec<Option<String>>,
    pub region_ok: bool,
    pub is_new3ds: bool,
}

pub struct Tool {
    pub env: Env,
    pub pkg: Package,
    pub state: State,
}

/// 목록에 보이는 줄 하나.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Shown {
    Feature(usize),
    /// 지역판이 하나도 설치돼 있지 않은 앱: 묶음 이름으로 한 줄만 보인다(묶음 번호)
    Family(usize),
    Forge(usize),
}

fn other_exists(sd: &str, path: &str) -> bool {
    [".ips", ".bps", ".ups", ".cxi", ""].iter().any(|ext| util::exists(&format!("{}{ext}", util::join(sd, path))))
}

impl Tool {
    pub fn new(env: Env, pkg: Package, region_ok: bool, is_new3ds: bool) -> Tool {
        let state = State {
            mods: vec![ModState::default(); pkg.modules.len()],
            target_version: vec![None; pkg.modules.len()],
            title_version: vec![None; pkg.titles.len()],
            need_version: vec![None; pkg.features.len()],
            feats: vec![FeatState::default(); pkg.features.len()],
            forges: vec![ForgeState::default(); pkg.forges.len()],
            packs: Vec::new(),
            cias: None,
            other_present: vec![false; pkg.others.len()],
            ips: IpsReport::default(),
            plugins: vec![None; pkg.modules.len()],
            region_ok,
            is_new3ds,
        };
        Tool { env, pkg, state }
    }

    /// 사용자의 CIA로 이 도구가 설치해 줄 수 있는 타이틀인가: SD에 두는 소프트, 이 패치 묶음이 설치를 요구하는 타이틀,
    /// 그리고 이 본체에 아예 없는 시스템 응용 프로그램(다른 지역판 앱 — 한국판에 원래 없는 것).
    /// 본체에 들어 있는 시스템 타이틀은 건드리지 않는다(다른 버전이어도 바꾸지 않는다).
    pub fn installable(&self, want: &Want) -> bool {
        const SYSTEM_APP: u64 = 0x0004_0010;
        want.media == Media::Sd || self.pkg.find_title(want.tid).is_some() || (want.have.is_none() && want.tid >> 32 == SYSTEM_APP)
    }

    fn title_ok(&self, title: usize) -> bool {
        self.state.title_version[title] == Some(self.pkg.titles[title].version)
    }

    /// 설치된 타이틀의 버전만 다시 읽는다(SD를 읽지 않는다).
    pub fn refresh_titles(&mut self, plat: &mut dyn Plat) {
        for (i, m) in self.pkg.modules.iter().enumerate() {
            self.state.target_version[i] = cia::settled_version(plat, &self.env.sd, m.target_media, m.target_tid);
        }
        for (i, t) in self.pkg.titles.iter().enumerate() {
            self.state.title_version[i] = cia::settled_version(plat, &self.env.sd, t.media, t.tid);
        }
        for (i, f) in self.pkg.features.iter().enumerate() {
            self.state.need_version[i] = f.need.as_ref().and_then(|n| cia::settled_version(plat, &self.env.sd, n.media, n.tid));
        }
    }

    /// 지역판 기능의 패치 대상 앱이 이 본체에 설치돼 있는가(버전은 따지지 않는다).
    pub fn variant_present(&self, index: usize) -> bool {
        let f = &self.pkg.features[index];
        f.parts.iter().all(|part| self.state.target_version[part.module].is_some()) && (f.need.is_none() || self.state.need_version[index].is_some())
    }

    pub fn family_members(&self, family: usize) -> Vec<usize> {
        (0..self.pkg.features.len()).filter(|&i| self.pkg.features[i].family == Some(family)).collect()
    }

    /// 목록에 보일 줄. 같은 앱의 지역판 기능은 설치돼 있는(또는 패치가 켜져 있는) 것만 보이고, 하나도 없으면 묶음 이름으로 한 줄만 보인다.
    /// 지역판 줄은 묶음의 첫 지역판 자리에 모아 둔다: 앱을 설치해 묶음 줄이 지역판 줄로 바뀌어도 그 칸이 목록 뒤로 옮겨 가지 않는다
    /// (옮겨 가면 같은 자리에 다른 기능이 와서, 이어 누른 A가 엉뚱한 기능을 켜고 끈다 — TESTING T60).
    /// ｢만들어 설치｣ 항목은 대상 소프트가 설치돼 있을 때만 보인다(꼭 필요한 항목은 늘 보인다).
    pub fn shown(&self) -> Vec<Shown> {
        let mut out = Vec::new();
        let mut family_done = vec![false; self.pkg.families.len()];
        let live = |k: usize| self.variant_present(k) || self.state.feats[k].enabled;
        for (i, f) in self.pkg.features.iter().enumerate() {
            let Some(family) = f.family else {
                out.push(Shown::Feature(i));
                continue;
            };
            if family_done[family] {
                continue;
            }
            family_done[family] = true;
            let members: Vec<usize> = self.family_members(family).into_iter().filter(|&k| live(k)).collect();
            if members.is_empty() {
                out.push(Shown::Family(family));
            } else {
                out.extend(members.into_iter().map(Shown::Feature));
            }
        }
        for (i, forge) in self.pkg.forges.iter().enumerate() {
            if forge.required || !self.state.forges[i].base_missing {
                out.push(Shown::Forge(i));
            }
        }
        out
    }

    pub fn evaluate_all(&mut self) {
        for i in 0..self.pkg.features.len() {
            self.state.feats[i] = self.evaluate(i);
        }
    }

    fn evaluate(&self, index: usize) -> FeatState {
        let (pkg, s) = (&self.pkg, &self.state);
        let f = &pkg.features[index];
        let mut st = FeatState::default();
        let (mut has_frag_part, mut any_frag, mut any_file, mut complete, mut replaced) = (false, false, false, true, false);
        let mut stuck = false;
        let (mut code_wrong, mut movable, mut stranded, mut short) = (false, false, false, false);
        // 깊은 점검에서 코드 패치를 거는 대상의 코드가 순정과 다르다고 나왔다(같은 버전 번호의 고친 앱)
        let mut foreign = false;
        // 코드가 교체 파일을 읽는 모듈(`Module::needs_files`)에 코드만 있고 그 파일이 없다: 그 앱을 열면 멈출 수 있다
        let mut starved = false;
        let mut luma_unsure = false;
        // 끈 뒤에도 남겨 둔 언어 파일(`Module::keep_files`)의 수: 꺼진 상태의 안내에 쓴다
        let mut kept = 0usize;
        let mut seen: Vec<usize> = Vec::new();
        let mut blocked = String::new();
        for part in &f.parts {
            let (m, ms) = (&pkg.modules[part.module], &s.mods[part.module]);
            st.hazards |= ms.hazards;
            st.unhooked |= ms.romfs_unhooked;
            st.held |= ms.romfs_held;
            foreign |= part.frags != 0 && ms.code_check == Some(CodeCheck::Differs);
            if ms.bps_in && !self.env.bps_ok {
                // code.bps를 넣은 뒤 Luma를 이 도구가 확인하지 않은 판으로 바꿨다(또는 v10.1 전으로 내렸다): code.ips로 옮긴다
                luma_unsure = true;
                complete = false;
            } else if ms.bps_in && matches!(ms.code_check, Some(CodeCheck::Differs | CodeCheck::Unreadable)) {
                code_wrong = true;
                complete = false;
            } else if !ms.bps_in && m.bps.is_some() && ms.frags_present != 0 && ms.code_check == Some(CodeCheck::Matches) && self.env.bps_ok {
                movable = true;
                complete = false;
            }
            stranded |= ms.bps_in && !s.target_version[part.module].is_some_and(|v| m.accepts(v));
            kept += ms.files_kept;
            if m.needs_files && (ms.frags_present != 0 || ms.bps_in) && ms.files_missing > 0 {
                starved = true;
                complete = false;
            }
            if part.frags != 0 {
                has_frag_part = true;
                any_frag |= ms.frags_wanted & part.frags != 0;
                if ms.frags_wanted & part.frags != part.frags || ms.frags_present & part.frags != part.frags {
                    complete = false;
                }
                st.parked |= ms.parked;
                if ms.parked_stuck {
                    stuck = true;
                    complete = false;
                }
                // 다른 프로젝트가 code.ips를 덮어써 이 기능의 조각이 빠졌다. 조각이 그대로 있으면 남의 바이트만 바뀐 것이라
                // 기능은 살아 있다(덜 된 까닭은 따로 있다)
                replaced |= ms.code_recorded && ms.code_exists && !ms.code_intact && ms.frags_present & part.frags != part.frags;
            } else if ms.files_ok + ms.files_stale > 0 {
                any_file = true;
            }
            if ms.files_ok != m.files.len() || ms.files_leftover > 0 {
                complete = false;
                short = true;
            }
            if part.frags != 0 && ms.frags_present & part.frags != part.frags {
                short = true;
            }
            for &t in &m.installs {
                if seen.contains(&t) {
                    continue;
                }
                seen.push(t);
                let title = &pkg.titles[t];
                st.titles_total += 1;
                st.titles_ok += usize::from(self.title_ok(t));
                st.wants.push(Want { tid: title.tid, media: title.media, versions: vec![title.version], name: title.name.clone(), have: s.title_version[t] });
            }
            // 본체에 원래 있거나 사용자가 설치해 둔 타이틀을 고치는 모듈: 버전이 다르면 패치를 걸면 안 된다
            if pkg.find_title(m.target_tid).is_none() && !st.wants.iter().any(|w| w.tid == m.target_tid) {
                let mut versions = vec![m.target_version];
                versions.extend(&m.alternates);
                st.wants.push(Want { tid: m.target_tid, media: m.target_media, versions, name: want_name(&f.label, &m.label, m.target_tid, false), have: s.target_version[part.module] });
            }
        }
        if let Some(need) = &f.need {
            if !st.wants.iter().any(|w| w.tid == need.tid) {
                let name = pkg.modules.iter().find(|m| m.luma_tid == need.tid || m.target_tid == need.tid).map_or("대상 앱", |m| m.label.as_str());
                st.wants.push(Want { tid: need.tid, media: need.media, versions: need.version.into_iter().collect(), name: want_name(&f.label, name, need.tid, true), have: s.need_version[index] });
            }
        }
        st.enabled = if has_frag_part { any_frag } else { any_file };
        if let Some(bad) = st.wants.iter().find(|w| !w.ok()).cloned() {
            // 없는 타이틀은 사용자가 설치하면 된다("준비 필요"). 본체 저장 메모리의 타이틀이 다른 버전이면 이 도구로는 맞출 수 없다.
            st.prepare = self.installable(&bad);
            blocked = match bad.have {
                None => format!("{}({:016X}) 설치가 필요합니다.", bad.name, bad.tid),
                Some(have) => format!(
                    "설치된 {} v{have}에는 적용할 수 없습니다. 이 패치는 v{}용입니다.{}",
                    bad.name,
                    bad.versions[0],
                    if bad.media == Media::Nand { " 본체에 원래 있는 소프트라면 본체를 11.16.0-42K로 업데이트했는지 확인하십시오." } else { "" }
                ),
            };
        }
        if !s.region_ok {
            blocked = "한국판(KOR) 본체 전용입니다.".into();
            st.prepare = false;
        } else if f.new3ds && !s.is_new3ds {
            blocked = "New 3DS 계열(New 3DS·New 3DS XL·New 2DS XL) 전용입니다.".into();
            st.prepare = false;
        } else if blocked.is_empty() && foreign {
            blocked = FOREIGN_CODE_TEXT.into();
            st.prepare = false;
        }

        if !blocked.is_empty() {
            st.status = Status::Blocked;
            if stranded {
                blocked.push_str(BPS_STRANDED_TEXT);
            }
            st.reason = blocked;
        } else if st.unhooked && st.hazards == 0 {
            // 켠 적이 없어도(기록이 사라졌거나 남의 파일) 이대로 두면 앱을 열 때 멈춘다: 손볼 것으로 보인다
            st.status = Status::Partial;
            st.reason = UNHOOKED_TEXT.into();
        } else if !st.enabled {
            st.status = Status::Off;
            st.reason = if st.parked && st.hazards == 0 {
                PARKED_TEXT.into()
            } else if st.hazards == 0 && kept > 0 {
                KEPT_TEXT.into()
            } else {
                luma::hazard_text(st.hazards).to_string()
            };
        } else if complete && st.hazards == 0 {
            st.status = Status::On;
        } else {
            st.status = Status::Partial;
            st.reason = if st.hazards != 0 {
                luma::hazard_text(st.hazards).to_string()
            } else if starved {
                STARVED_TEXT.into()
            } else if luma_unsure {
                LUMA_BPS_TEXT.into()
            } else if code_wrong {
                BPS_MISMATCH_TEXT.into()
            } else if stuck {
                PARKED_STUCK_TEXT.into()
            } else if st.parked {
                PARKED_TEXT.into()
            } else if replaced {
                "다른 프로젝트가 code.ips를 새로 썼습니다. 다시 병합해야 이 기능이 돌아옵니다.".into()
            } else if st.held {
                HELD_TEXT.into()
            } else if movable && !short {
                BPS_MOVE_TEXT.into()
            } else {
                "패치 파일 일부가 없거나 이 도구의 것과 다릅니다.".into()
            };
        }
        st
    }
}

/// 켤 때·깊은 점검에서 설치된 코드를 순정과 견주는 모듈인가: code.bps를 낼 수 있는 모듈(같아야 code.bps를 쓴다)과
/// SD의 소프트를 고치는 모듈(사용자가 같은 버전 번호의 고친 CIA를 설치했을 수 있다). 본체 저장 메모리의 시스템 타이틀은
/// 바뀌지 않으므로 읽지 않는다(실기 점검 보고서는 모두 읽는다).
pub fn checks_code(m: &super::pkg::Module) -> bool {
    m.bps.is_some() || (m.target_media == Media::Sd && !m.codes.is_empty())
}

impl Tool {
    /// 깊은 점검: 코드를 견주는 모듈(`checks_code`)의 코드 패치가 들어 있으면(어느 꼴이든) 설치된 코드를 순정과 견준다.
    /// code.bps가 다른 코드 위에 있으면 그 앱을 열 때 Luma가 멈추고, code.ips 꼴인데 같으면 code.bps로 옮길 수 있다.
    /// 읽었는데 다르면(고친 앱) 그 기능을 ｢못 씀｣으로 보인다.
    fn check_codes(&mut self, plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
        for i in 0..self.pkg.modules.len() {
            let m = &self.pkg.modules[i];
            let ms = &self.state.mods[i];
            let version = self.state.target_version[i].filter(|&v| m.accepts(v));
            if !checks_code(m) || version.is_none() || (!ms.bps_in && ms.frags_present == 0) {
                continue;
            }
            check_cancel(report)?;
            report.step(&format!("확인: {}의 설치된 코드", m.label));
            let check = luma::code_check(plat, m, version);
            if check == CodeCheck::Differs {
                report.log(&format!("{}: 설치된 코드가 순정과 다릅니다(같은 버전 번호의 고친 판)", m.label));
            }
            self.state.mods[i].code_check = Some(check);
        }
        Ok(())
    }

    fn scan_module(&mut self, index: usize, deep: bool, report: &dyn Report) -> Res<()> {
        self.state.mods[index] = luma::scan(&self.env, &self.pkg, index, deep, report)?;
        Ok(())
    }

    /// SD와 설치된 타이틀을 모두 다시 읽는다. `deep`이면 패치 파일을 하나하나 해시한다.
    pub fn scan(&mut self, plat: &mut dyn Plat, deep: bool, report: &dyn Report) -> Res<()> {
        // 지난 실행이 패치 폴더를 고치다 꺼졌으면 먼저 마무리한다(표식이 없으면 물음 하나로 끝난다)
        luma::recover(&self.env, &self.pkg, report)?;
        // 그 뒤로는 읽기만 한다: SD에 하나씩 묻지 않고 폴더 목록으로 답한다(util::ReadCache)
        let cache = util::ReadCache::begin(&self.env.sd);
        let start = util::clock_ms();
        let count = self.pkg.modules.len();
        for i in 0..count {
            check_cancel(report)?;
            if deep {
                report.step(&format!("확인: {} ({}/{count})", self.pkg.modules[i].label, i + 1));
            } else {
                report.progress(i as u64, count as u64);
            }
            self.scan_module(i, deep, report)?;
        }
        let modules = util::clock_ms();
        self.refresh_titles(plat);
        if deep {
            self.check_codes(plat, report)?;
        }
        self.evaluate_all();
        let titles = util::clock_ms();
        super::forge::evaluate_all(self, plat);
        let forges = util::clock_ms();
        for (i, (path, _)) in self.pkg.others.iter().enumerate() {
            self.state.other_present[i] = other_exists(&self.env.sd, path);
        }
        self.state.ips = luma::scan_ips(&self.env.sd);
        // 3GX 플러그인: luma/plugins가 없으면(대부분) 폴더 하나만 묻는다
        let plugins = util::is_dir(&util::join(&self.env.sd, "luma/plugins"));
        for i in 0..count {
            self.state.plugins[i] = if plugins { super::plugins::plugin_for(&self.env.sd, self.pkg.modules[i].luma_tid) } else { None };
        }
        let end = util::clock_ms();
        report.log(&format!(
            "읽기 {}ms: 패치 폴더 {} / 타이틀 {} / 만들어 설치 {} / 다른 프로젝트·IPS {} (폴더 {}개를 읽음)",
            end - start,
            modules - start,
            titles - modules,
            forges - titles,
            end - forges,
            cache.listed()
        ));
        Ok(())
    }

    /// `feature`와 그것이 기대는 기능들.
    pub fn closure(&self, feature: usize) -> Vec<bool> {
        let mut set = vec![false; self.pkg.features.len()];
        let mut stack = vec![feature];
        while let Some(i) = stack.pop() {
            if !std::mem::replace(&mut set[i], true) {
                stack.extend(&self.pkg.features[i].requires);
            }
        }
        set
    }

    /// `feature`와 그것에 기대는 기능들.
    pub fn dependents(&self, feature: usize) -> Vec<bool> {
        let mut set = vec![false; self.pkg.features.len()];
        set[feature] = true;
        let mut grew = true;
        while grew {
            grew = false;
            for (i, f) in self.pkg.features.iter().enumerate() {
                if !set[i] && f.requires.iter().any(|&r| set[r]) {
                    set[i] = true;
                    grew = true;
                }
            }
        }
        set
    }

    /// 기능 집합이 쓰려면 아직 갖춰지지 않은 타이틀(중복 없이).
    pub fn missing(&self, set: &[bool]) -> Vec<Want> {
        let mut out: Vec<Want> = Vec::new();
        for (i, st) in self.state.feats.iter().enumerate() {
            for want in st.wants.iter().filter(|w| set[i] && !w.ok()) {
                if !out.iter().any(|w| w.tid == want.tid) {
                    out.push(want.clone());
                }
            }
        }
        out
    }

    fn enable_one(&mut self, index: usize, plat: &mut dyn Plat, report: &dyn Report, conflicts: &mut u32) -> Res<()> {
        let label = self.pkg.features[index].label.clone();
        let st = &self.state.feats[index];
        if st.status == Status::Blocked {
            fail!("{label}: {}", st.reason);
        }
        if st.hazards != 0 {
            fail!("{label}: {} 먼저 그 파일을 치워야 합니다.", luma::hazard_text(st.hazards));
        }
        if st.parked {
            fail!("{label}: {PARKED_TEXT}");
        }
        report.step(&format!("켜는 중: {label}"));
        let parts = self.pkg.features[index].parts.clone();
        // 패치 대상의 버전을 올리기 직전에 다시 본다
        for part in &parts {
            let m = &self.pkg.modules[part.module];
            let version = cia::settled_version(plat, &self.env.sd, m.target_media, m.target_tid);
            self.state.target_version[part.module] = version;
            if !version.is_some_and(|v| m.accepts(v)) {
                fail!("{label}: 패치 대상 {}의 버전이 맞지 않아 패치를 올리지 않았습니다", m.label);
            }
        }
        // 코드를 견주는 모듈: 설치된 코드가 순정인지 넣기 직전에, 어느 부분도 넣기 전에 모두 본다. 같으면(code.bps를 낼 수 있으면)
        // code.bps로, 읽지 못하면 code.ips로 넣고, 읽었는데 다르면(같은 버전 번호의 고친 앱) 이 기능의 아무것도 넣지 않는다
        let mut checks = Vec::with_capacity(parts.len());
        for part in &parts {
            check_cancel(report)?;
            let m = &self.pkg.modules[part.module];
            let check = if part.frags != 0 && checks_code(m) {
                report.step(&format!("확인: {}의 설치된 코드", m.label));
                luma::code_check(plat, m, self.state.target_version[part.module])
            } else {
                CodeCheck::Unchecked
            };
            if check != CodeCheck::Unchecked {
                self.state.mods[part.module].code_check = Some(check);
            }
            checks.push(check);
        }
        if checks.contains(&CodeCheck::Differs) {
            self.evaluate_all();
            fail!("{label}: {FOREIGN_CODE_TEXT}");
        }
        let result = (|| {
            for part in &parts {
                luma::stage_resources(&self.env, &self.pkg, &self.pkg.modules[part.module], plat, report)?;
            }
            for (part, check) in parts.iter().zip(checks) {
                check_cancel(report)?;
                let want = self.state.mods[part.module].frags_wanted | part.frags;
                let applied = luma::apply(&self.env, &self.pkg, part.module, want, true, false, check, report);
                self.scan_module(part.module, false, report)?;
                *conflicts += applied?;
            }
            Ok(())
        })();
        for part in &parts {
            luma::clear_staged(&self.env, &self.pkg.modules[part.module]);
        }
        result
    }

    fn enable_ordered(&mut self, index: usize, done: &mut Vec<bool>, plat: &mut dyn Plat, report: &dyn Report, conflicts: &mut u32) -> Res<()> {
        if std::mem::replace(&mut done[index], true) {
            return Ok(());
        }
        for required in self.pkg.features[index].requires.clone() {
            self.enable_ordered(required, done, plat, report, conflicts)?;
        }
        if self.state.feats[index].status == Status::On {
            return Ok(());
        }
        self.enable_one(index, plat, report, conflicts)
    }

    /// 기능 하나(와 그것이 기대는 기능)를 켠다. 충돌 수를 돌려준다.
    pub fn enable(&mut self, feature: usize, plat: &mut dyn Plat, report: &dyn Report) -> Res<u32> {
        self.refresh_titles(plat);
        self.evaluate_all();
        let closure = self.closure(feature);
        if let Some(i) = (0..closure.len()).find(|&i| closure[i] && self.state.feats[i].status == Status::Blocked) {
            fail!("{}: {}", self.pkg.features[i].label, self.state.feats[i].reason);
        }
        let mut conflicts = 0;
        let mut done = vec![false; closure.len()];
        let result = self.enable_ordered(feature, &mut done, plat, report, &mut conflicts);
        self.evaluate_all();
        result.map(|()| conflicts)
    }

    fn apply_without(&mut self, drop: &[bool], report: &dyn Report) -> Res<u32> {
        let mut conflicts = 0;
        for mi in 0..self.pkg.modules.len() {
            let (mut dropped, mut keep, mut touched, mut keep_files) = (0u32, 0u32, false, false);
            for (i, f) in self.pkg.features.iter().enumerate() {
                for part in f.parts.iter().filter(|p| p.module == mi) {
                    if drop[i] {
                        dropped |= part.frags;
                        touched = true;
                    } else if self.state.feats[i].enabled {
                        keep |= part.frags;
                        keep_files = true;
                    }
                }
            }
            if !touched {
                continue;
            }
            check_cancel(report)?;
            report.step(&format!("끄는 중: {}", self.pkg.modules[mi].label));
            let wanted = self.state.mods[mi].frags_wanted;
            let want = (wanted & !dropped) | (wanted & keep);
            // 소프트가 설치돼 있으면 그것이 한국 본체에서 열리는 데 필요한 언어 파일은 남긴다(미버스·게시 애플릿·NNID 설정 등)
            let installed = self.state.target_version[mi].is_some();
            let applied = luma::apply(&self.env, &self.pkg, mi, want, keep_files, installed, CodeCheck::Unchecked, report);
            self.scan_module(mi, false, report)?;
            conflicts += applied?;
        }
        Ok(conflicts)
    }

    /// 기능 하나와 그것에 기대는 기능을 끈다. 병합했던 다른 프로젝트의 code.ips는 원래 파일로 되돌린다.
    pub fn disable(&mut self, feature: usize, report: &dyn Report) -> Res<u32> {
        let drop = self.dependents(feature);
        let result = self.apply_without(&drop, report);
        self.evaluate_all();
        result
    }

    pub fn remove_all(&mut self, report: &dyn Report) -> Res<u32> {
        let all = vec![true; self.pkg.features.len()];
        let result = self.apply_without(&all, report);
        self.evaluate_all();
        result
    }

    /// 깊은 점검을 하고, 켜 둔 기능에 손볼 곳이 있으면 맞춘다.
    pub fn repair(&mut self, plat: &mut dyn Plat, report: &dyn Report) -> Res<u32> {
        self.scan(plat, true, report)?;
        let mut conflicts = 0;
        let mut result = Ok(());
        for i in 0..self.pkg.features.len() {
            let st = &self.state.feats[i];
            if (!st.enabled && !st.unhooked) || st.status == Status::On {
                continue;
            }
            if st.held {
                // 사용자가 끈 기능이다. 남은 파일 때문에 코드 패치만 남겨 둔 것이라 다시 켜지 않는다
                report.log(&format!("건너뜀: {} - {}", self.pkg.features[i].label, HELD_TEXT));
                continue;
            }
            if st.status == Status::Blocked || st.parked {
                report.log(&format!("건너뜀: {} - {}", self.pkg.features[i].label, st.reason));
                continue;
            }
            let mut done = vec![false; self.pkg.features.len()];
            result = self.enable_ordered(i, &mut done, plat, report, &mut conflicts);
            self.evaluate_all();
            if result.is_err() {
                break;
            }
        }
        if result.is_ok() {
            // 한글 조각은 정상이어도 다른 앱의 미버스 접속처 전환만 어긋날 수 있다.
            if let Some((i, feature)) = self.pkg.features.iter().enumerate().find(|(_, f)| f.id == "miiverse") {
                let st = &self.state.feats[i];
                if st.status == Status::On && !st.held && !st.parked {
                    if let Some(part) = feature.parts.iter().find(|p| self.pkg.modules[p.module].name == "olv") {
                        let module = part.module;
                        check_cancel(report)?;
                        if luma::olv::repair(&self.env, &self.pkg, module, report)? {
                            self.scan_module(module, false, report)?;
                            self.evaluate_all();
                        }
                    }
                }
            }
            // 손보기는 설치한 타이틀을 자동으로 바꾸지 않는다. 별도 확인이 필요한 광장으로 안내한다.
            for (forge, st) in self.pkg.forges.iter().zip(&self.state.forges) {
                if forge.save.as_deref() == Some("plaza") && st.status == super::forge::ForgeStatus::Partial {
                    report.log(&format!("｢{}｣에서 따로 확인하세요. {}", forge.label, st.reason));
                }
            }
            report.log("확인을 마쳤습니다.");
        }
        result.map(|()| conflicts)
    }

    /// 기능이 쓰는 모듈 폴더에서 로더를 멈추게 하는 파일을 백업 폴더로 옮긴다.
    pub fn clear_hazards(&mut self, feature: usize, report: &dyn Report) -> Res<()> {
        for part in self.pkg.features[feature].parts.clone() {
            if self.state.mods[part.module].hazards != 0 {
                luma::clear_hazards(&self.env, &self.pkg.modules[part.module], report)?;
                self.scan_module(part.module, false, report)?;
            }
        }
        self.evaluate_all();
        Ok(())
    }

    /// SD의 CIA 목록(처음 부를 때 SD를 훑는다).
    pub fn find_cias(&mut self, report: &dyn Report) -> &[CiaInfo] {
        if self.state.cias.is_none() {
            report.step("SD 카드에서 CIA 파일을 찾는 중");
            self.state.cias = Some(cia::scan_sd(&self.env.sd, report));
        }
        self.state.cias.as_deref().unwrap_or_default()
    }

    /// 갖춰야 할 타이틀마다 SD에서 맞는 CIA를 고른다. (설치할 것, 찾지 못했거나 이 도구가 설치하지 않는 것)
    pub fn plan_titles(&mut self, wants: &[Want], report: &dyn Report) -> (Vec<(Want, CiaInfo)>, Vec<Want>) {
        let (mut found, mut missing) = (Vec::new(), Vec::new());
        for want in wants {
            let pick = if self.installable(want) { cia::pick(self.find_cias(report), want.tid, &want.versions).cloned() } else { None };
            match pick {
                Some(info) => found.push((want.clone(), info)),
                None => missing.push(want.clone()),
            }
        }
        (found, missing)
    }

    /// 고른 CIA를 검사하고 설치한다. 이 도구가 받아 둔 CIA(SD의 k3ee/downloads)는 설치가 끝나면 지운다.
    pub fn install_titles(&mut self, picks: &[(Want, CiaInfo)], plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
        let result = self.install_each(picks, plat, report);
        self.refresh_titles(plat);
        self.evaluate_all();
        result
    }

    fn install_each(&mut self, picks: &[(Want, CiaInfo)], plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
        for (want, info) in picks {
            check_cancel(report)?;
            let target = cia::InstallTarget { media: want.media, previous: None };
            target.check(plat, info.tid).map_err(|e| match e {
                Fail::Msg(text) => Fail::Msg(format!("{} v{}: {text}", want.name, info.version)),
                other => other,
            })?;
            // 시드 암호화 앱은 설치 전에 시드를 갖춘다.
            if let Some(check) = self.pkg.seed_check(info.tid) {
                seed::ensure(plat, info.tid, check, &want.name, report)?;
            }
            report.step(&format!("설치하는 중: {} v{}", want.name, info.version));
            let pins = self.pkg.find_title(want.tid).and_then(|t| self.pkg.titles[t].pins.as_ref());
            // 어느 소프트에서 멈췄는지 알 수 있게 이름을 붙인다
            let checked = cia::install_file(plat, &self.env.sd, info, target, pins, None, report).map_err(|e| match e {
                Fail::Msg(text) => Fail::Msg(format!("{} v{}: {text}", want.name, info.version)),
                other => other,
            })?;
            let how = match checked {
                cia::Checked::Cdn => "닌텐도 원본과 같음",
                cia::Checked::Tmd => "내용 확인됨",
                cia::Checked::Structure => "암호화된 CIA - 본체가 풀어 설치함",
            };
            report.log(&format!("설치: {} v{} ({how})", want.name, info.version));
            if cdn::is_download(&self.env.sd, &info.path) {
                self.forget_download(&info.path);
            }
        }
        Ok(())
    }

    /// 받아 둔 CIA를 지우고 SD의 CIA 목록에서도 뺀다(지우지 못해도 다음에 다시 확인하고 쓰므로 멈추지 않는다).
    fn forget_download(&mut self, path: &str) {
        let _ = util::remove_file(path);
        util::prune_empty(util::parent(path), &util::join(&self.env.sd, "k3ee"));
        if let Some(list) = self.state.cias.as_mut() {
            list.retain(|c| c.path != path);
        }
    }

    /// 닌텐도 서버에서 받을 수 있는 타이틀이면 패치 묶음의 번호: 이 도구가 설치하는 타이틀이고,
    /// 패치 묶음에 닌텐도 원본 해시가 있고, 그 버전을 이 기능이 받아들인다.
    pub fn fetchable(&self, want: &Want) -> Option<usize> {
        let t = self.pkg.find_title(want.tid)?;
        let title = &self.pkg.titles[t];
        let fits = want.versions.is_empty() || want.versions.contains(&title.version);
        (title.pins.is_some() && title.media == want.media && fits && self.installable(want)).then_some(t)
    }

    /// 필요한 타이틀을 갖춘다: SD에 맞는 CIA가 있으면 그것을, 없으면 닌텐도 서버에서 받아 설치한다.
    ///
    /// 단계를 나눈다: (1) 받기 — SD에만 쓰고, 모두 받은 뒤 통신을 닫는다. 받다가 실패하면 본체는 그대로다.
    /// (2) 설치 — 받기가 모두 끝난 뒤에만 시작한다. 받아 둔 CIA도 설치 전에 다시 처음부터 끝까지 확인한다.
    pub fn obtain_titles(&mut self, wants: &[Want], plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
        self.fetch_titles(wants, plat, report)?;
        self.install_planned(wants, plat, report)
    }

    /// SD에서 찾은 CIA로 설치한다(받기는 끝나 있어야 한다). 하나라도 찾지 못하면 아무것도 설치하지 않는다.
    fn install_planned(&mut self, wants: &[Want], plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
        let (found, missing) = self.plan_titles(wants, report);
        if let Some(want) = missing.first() {
            fail!("{}({:016X})의 CIA 파일을 찾지 못했습니다", want.name, want.tid);
        }
        self.install_titles(&found, plat, report)
    }

    /// 받기 단계: SD에 CIA가 없는 타이틀을 닌텐도 서버에서 받아 SD에 둔다(본체는 건드리지 않는다). 모두 받은 뒤 통신을 닫는다.
    fn fetch_titles(&mut self, wants: &[Want], plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
        let (found, missing) = self.plan_titles(wants, report);
        let mut fetch = Vec::new();
        for want in &missing {
            match self.fetchable(want) {
                Some(t) => fetch.push(t),
                None => fail!("{}({:016X})의 CIA 파일을 SD 카드에서 찾지 못했습니다", want.name, want.tid),
            }
        }
        // 앞서 받아 두고 설치하지 못한 CIA: 손상됐으면 지우고 새로 받는다(받아 둔 것만. 사용자의 파일은 건드리지 않는다)
        for (want, info) in &found {
            let Some(t) = self.fetchable(want).filter(|_| cdn::is_download(&self.env.sd, &info.path)) else {
                continue;
            };
            report.step(&format!("받아 둔 파일 확인: {} v{}", want.name, info.version));
            match cia::verify_file(info, self.pkg.titles[t].pins.as_ref(), None, report) {
                Ok(cia::Checked::Cdn) => {}
                Err(Fail::Cancelled) => return Err(Fail::Cancelled),
                _ => {
                    report.log(&format!("받아 둔 {} v{}가 닌텐도 원본과 달라 지우고 새로 받습니다", want.name, info.version));
                    self.forget_download(&info.path);
                    fetch.push(t);
                }
            }
        }
        if !fetch.is_empty() {
            let titles: Vec<&super::pkg::Title> = fetch.iter().map(|&t| &self.pkg.titles[t]).collect();
            let paths = cdn::download(&self.env.sd, &titles, plat, report).inspect_err(|_| {
                // 받다가 멈췄다: 앞서 끝까지 받은 파일은 SD에 남아 있다. 다음에 고를 때 SD를 다시 훑어 그것을 쓰게
                // (훑어 둔 목록을 그대로 두면 남은 파일을 모르고 처음부터 다시 받는다 — 2026-12-06 에뮬레이터에서 봄)
                self.state.cias = None;
            })?;
            // 받은 파일을 SD의 CIA 목록에 더한다(SD 전체를 다시 훑지 않는다)
            let list = self.state.cias.get_or_insert_with(Vec::new);
            for path in &paths {
                let info = cia::probe(path)?;
                list.retain(|c| c.path != info.path);
                list.push(info);
            }
        }
        Ok(())
    }

    // ── 한꺼번에 켜기 ───────────────────────────────────────────────────
    /// 한꺼번에 켜기에 넣을 수 있는가: 꺼져 있거나, 손볼 곳이 있거나, 필요한 소프트만 없어서 설치하면 켤 수 있다.
    pub fn markable(&self, index: usize) -> bool {
        let st = &self.state.feats[index];
        match st.status {
            _ if st.parked => false, // 다른 프로젝트가 패치 파일을 잠시 바꿔 둔 동안(까닭은 st.reason)
            Status::Off | Status::Partial => true,
            Status::Blocked => st.prepare,
            Status::On => false,
        }
    }

    /// ｢권장 기능 모두 표시｣가 표시할 기능: 권장 기능 가운데 이 본체에서 지금 켤 수 있는 것(New 3DS 전용은 구형에서 막혀 빠진다).
    pub fn recommended_marks(&self) -> Vec<usize> {
        (0..self.pkg.features.len()).filter(|&i| self.pkg.features[i].recommended && self.markable(i)).collect()
    }

    /// 표시한 기능들을 켤 계획을 세운다. 본체·SD를 읽기만 한다.
    /// 기능마다 필요한 소프트를 SD의 CIA나 닌텐도 서버에서 구할 수 있는지 보고, 구할 수 없는 기능은 까닭과 함께 뺀다.
    pub fn plan_batch(&mut self, marks: &[usize], plat: &mut dyn Plat, report: &dyn Report) -> Batch {
        self.refresh_titles(plat);
        self.evaluate_all();
        let mut batch = Batch::default();
        for &index in marks {
            if !self.markable(index) {
                let st = &self.state.feats[index];
                let why = if st.status == Status::On { "이미 켜져 있습니다".to_string() } else { st.reason.clone() };
                batch.skipped.push((index, why));
                continue;
            }
            let closure = self.closure(index);
            let stops = |st: &FeatState| (st.status == Status::Blocked && !st.prepare) || (st.parked && st.status != Status::On);
            if let Some(i) = (0..closure.len()).find(|&i| closure[i] && stops(&self.state.feats[i])) {
                batch.skipped.push((index, format!("{}: {}", self.pkg.features[i].label, self.state.feats[i].reason)));
                continue;
            }
            let wants = self.missing(&closure);
            let (_, missing) = self.plan_titles(&wants, report);
            if let Some(want) = missing.iter().find(|w| self.fetchable(w).is_none()) {
                let version = want.versions.first().map_or(String::new(), |v| format!(" v{v}"));
                batch.skipped.push((index, format!("{}{version}({:016X})의 CIA 파일이 SD 카드에 없습니다", want.name, want.tid)));
                continue;
            }
            batch.features.push(index);
            for want in wants {
                if !batch.wants.iter().any(|w| w.tid == want.tid) {
                    batch.wants.push(want);
                }
            }
        }
        let (found, missing) = self.plan_titles(&batch.wants, report);
        batch.found = found;
        batch.fetch = missing.iter().filter_map(|w| self.fetchable(w)).collect();
        batch
    }

    /// 계획대로 켠다. 순서: (1) 서버에서 받을 것을 모두 받고 통신을 닫는다(본체는 그대로). (2) 기능을 하나씩, 그 기능에 필요한 소프트를 설치한 뒤 켠다.
    /// 한 번에 한 가지 일만 한다(받기·확인·설치를 겹쳐 돌리지 않는다): 구형 3DS에서도 메모리와 부하가 기능 하나를 켤 때와 같다.
    /// 중간에 실패하거나 멈추면 거기서 끝낸다. 앞서 켠 기능과 설치를 마친 소프트는 그대로 둔다. 충돌 수를 돌려준다.
    pub fn enable_batch(&mut self, batch: &Batch, plat: &mut dyn Plat, report: &dyn Report) -> Res<u32> {
        let count = batch.features.len();
        report.log(&format!("한꺼번에 켜기: {count}개"));
        self.fetch_titles(&batch.wants, plat, report)?;
        let mut conflicts = 0;
        for (n, &index) in batch.features.iter().enumerate() {
            check_cancel(report)?;
            let label = self.pkg.features[index].label.clone();
            report.log(&format!("({}/{count}) {label}", n + 1));
            // 상태는 앞 단계(설치·켜기)가 끝날 때마다 다시 읽혀 있다
            let wants = self.missing(&self.closure(index));
            if !wants.is_empty() {
                self.install_planned(&wants, plat, report).map_err(|e| with_feature(e, &label))?;
            }
            conflicts += self.enable(index, plat, report).map_err(|e| with_feature(e, &label))?;
        }
        report.log(&format!("한꺼번에 켜기를 마쳤습니다({count}개)."));
        Ok(conflicts)
    }

    /// 겹치는 파일을 덮어쓰고 다시 켤 때: 기능 여럿을 차례로 켠다(소프트는 이미 갖춰져 있다).
    pub fn enable_each(&mut self, features: &[usize], plat: &mut dyn Plat, report: &dyn Report) -> Res<u32> {
        let mut conflicts = 0;
        for &index in features {
            check_cancel(report)?;
            conflicts += self.enable(index, plat, report)?;
        }
        Ok(conflicts)
    }

    pub fn feature_names(&self, set: &[bool], except: usize) -> String {
        let names: Vec<String> = (0..set.len()).filter(|&i| set[i] && i != except).map(|i| format!("｢{}｣", self.pkg.features[i].label)).collect();
        names.join(", ")
    }
}

/// 한꺼번에 켤 계획(`Tool::plan_batch`).
#[derive(Clone, Debug, Default)]
pub struct Batch {
    /// 켤 기능(표시한 차례. 기대는 기능은 `enable`이 먼저 켠다)
    pub features: Vec<usize>,
    /// 뺀 기능과 까닭
    pub skipped: Vec<(usize, String)>,
    /// 켤 기능들에 필요한 소프트(중복 없이)
    pub wants: Vec<Want>,
    /// 그 가운데 SD의 CIA로 설치할 것
    pub found: Vec<(Want, CiaInfo)>,
    /// 그 가운데 닌텐도 서버에서 받을 것(`Package::titles`의 번호)
    pub fetch: Vec<usize>,
}

/// 어느 기능에서 멈췄는지 알 수 있게 실패 글에 기능 이름을 붙인다.
fn with_feature(error: Fail, label: &str) -> Fail {
    match error {
        Fail::Msg(text) if !text.starts_with(label) => Fail::Msg(format!("{label}: {text}")),
        other => other,
    }
}

pub fn cancelled<T>(result: &Res<T>) -> bool {
    matches!(result, Err(Fail::Cancelled))
}
