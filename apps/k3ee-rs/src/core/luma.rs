//! SD의 Luma 패치 파일을 모듈 단위로 읽고 맞춘다.
//! - `code.ips`는 켠 기능의 조각만 합쳐 만들고, 같은 자리에 있던 다른 프로젝트의 패치와 병합한다.
//!   우리 조각을 앞에 쓰고 남의 레코드는 받은 그대로(경계·차례) 뒤에 둔다. 남의 패치와 같은 자리를 다르게 고치는 조각은 넣지 않는다.
//!   원래 파일은 `code.ips.before-k3ee`로 보관해 두었다가 끌 때 바이트 그대로 되돌린다.
//! - RomFS 교체 파일은 매니페스트에 적은 것만 이 프로젝트의 것으로 보고, 남의 파일은 건드리지 않는다.
//! - `code.bps`를 낼 수 있는 모듈(`Module::bps`, 배지 뽑기 센터)은 설치된 코드가 그 원본과 같다고 확인했을 때 코드 패치를
//!   `code.bps`로 따로 둔다. Luma는 한 타이틀에 code.bps → code.ips → code.ups를 모두 걸므로, 다른 프로젝트가 code.ips를 통째로
//!   바꾸거나 비켜 둬도 우리 코드는 빠지지 않는다(docs/TESTING.md T65). 확인하지 못하면 예전처럼 code.ips에 넣는다.
//! C 관리 앱(apps/k3ee-manager/source/core/luma.c)과 같은 판단·같은 결과 바이트를 낸다. 다만 다른 프로젝트와 함께 쓸 때의
//! 고침(비켜 둔 파일, 충돌 조각만 빼기, 남의 레코드 경계 지키기 — docs/TESTING.md T62·T63, code.bps — T65)은 이 도구에만 있다.
//! 남의 패치가 우리 조각과 떨어진 높은 주소에 있는 흔한 경우의 결과 바이트는 두 앱이 같다(tests/test_tool_rs.py).

use super::blz;
use super::ips::{self, Ips, Records};
use super::manifest::Manifest;
use super::pack::Pack;
use super::pkg::{Alt, BpsPin, Module, PFile, Package};
use super::sha256::sha256;
use super::util::{self, join};
use super::{Env, Fail, Report, Res};
use crate::fail;
use crate::plat::Plat;

pub const MANIFEST_NAME: &str = ".k3ee-manifest.json";
pub(super) mod olv;
pub const BASE_SUFFIX: &str = ".before-k3ee";

pub const HAZ_BPS: u32 = 1; // code.bps·code.ups: Luma 로더가 멈출 수 있다
pub const HAZ_CODEBIN: u32 = 2; // code.bin·exheader.bin(시스템 모듈은 .cxi): 코드가 통째로 바뀐다
pub const HAZ_LOCALE: u32 = 4; // locale.txt: 지역을 바꾸면 오류 문구를 찾지 못해 멈춘다
pub const HAZ_ROMFS: u32 = 8; // 파일이 없는 모듈의 romfs 폴더: LayeredFS가 걸리면 로더가 멈춘다

pub fn hazard_text(hazards: u32) -> &'static str {
    if hazards & HAZ_CODEBIN != 0 {
        "같은 폴더에 code.bin·exheader.bin이 있습니다(코드가 통째로 바뀌어 패치 주소가 맞지 않습니다)"
    } else if hazards & HAZ_BPS != 0 {
        "같은 폴더에 code.bps·code.ups가 있습니다(Luma 로더가 멈출 수 있습니다)"
    } else if hazards & HAZ_LOCALE != 0 {
        "같은 폴더에 locale.txt가 있습니다(지역을 바꾸면 이 앱은 오류 문구를 찾지 못해 멈춥니다)"
    } else if hazards & HAZ_ROMFS != 0 {
        "같은 폴더에 romfs 폴더가 있습니다(이 타이틀은 LayeredFS를 쓰면 로더가 멈춥니다)"
    } else {
        ""
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct ModState {
    pub frags_present: u32,
    pub frags_wanted: u32,
    pub code_exists: bool,
    pub code_recorded: bool,
    pub code_intact: bool,
    pub code_unreadable: bool,
    pub base_exists: bool,
    pub foreign_bytes: bool,
    pub manifest_bad: bool,
    pub files_ok: usize,
    pub files_missing: usize,
    pub files_stale: usize,
    pub files_foreign: usize,
    pub files_recorded: usize,
    /// 예전 묶음이 올렸고 이 묶음에는 없는 파일이 SD에 남아 있다(손보기가 올린 그대로일 때만 지운다)
    pub files_leftover: usize,
    pub hazards: u32,
    /// 공존 대상(사용자가 따로 설치한 다른 프로젝트)이 이 모듈 폴더에 있다
    pub companion: bool,
    /// 다른 프로젝트가 code.ips 자리의 원래 파일을 비켜 두고(`parked_path`) 잠시 자기 파일을 쓰고 있다.
    /// 그동안은 병합하지 않는다(그쪽이 끌 때 원래 파일을 제자리로 옮기지 못하게 된다)
    pub parked: bool,
    /// 그쪽이 잠시 쓴 패치를 거두었는데 비켜 둔 원래 파일이 제자리로 돌아오지 못했다(지금 파일에 우리 바이트만 남았거나 파일이 없다)
    pub parked_stuck: bool,
    /// romfs 폴더가 있는데 Luma가 그것을 쓰게 하는 조각(`Module::romfs_hook`)이 code.ips에 없다: 그 앱을 열면 로더가 멈춘다.
    /// Luma는 `romfs` 폴더가 있기만 하면(비어 있어도) LayeredFS를 건다
    pub romfs_unhooked: bool,
    /// 우리 파일은 없는데 romfs 폴더(다른 프로젝트의 파일 등)가 남아 있어, 그것을 쓰게 하는 조각을 남겨 둔 상태
    pub romfs_held: bool,
    /// 우리 code.bps(`Module::bps`)가 패키지 그대로 들어 있다(코드 조각은 모두 켠 것이다)
    pub bps_in: bool,
    /// 깊은 점검에서 설치된 코드를 순정 코드(`d` 줄, 없으면 code.bps의 원본)와 견준 결과. 보지 않았으면 None
    pub code_check: Option<CodeCheck>,
    /// 남겨 두는 언어 파일(`Module::keep_files`) 중 우리 기록이 있고 SD에 있는 것의 수(기능을 끈 뒤 남긴 것을 알리려고)
    pub files_kept: usize,
}

/// 설치된 패치 대상의 코드를 순정 코드와 견준 결과(`code_check`).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CodeCheck {
    /// 보지 않았다(끄는 길, 또는 그 버전의 순정 코드 값이 패키지에 없다). 지금 쓰는 꼴(code.bps 또는 code.ips)을 그대로 둔다
    Unchecked,
    /// 설치된 코드가 순정 코드와 바이트까지 같다: code.bps를 낼 수 있으면 code.bps로 넣는다
    Matches,
    /// 읽고 풀었는데 순정 코드와 다르다: 버전 번호만 같은 고친 앱이다. 코드 패치를 걸지 않는다(그 앱이 멈출 수 있다)
    Differs,
    /// 읽지 못했거나 압축을 풀지 못했다: 판단할 수 없으니 예전처럼 code.ips로 넣는다(다른 코드에 code.bps가 걸리면 Luma 로더가 멈춘다)
    Unreadable,
}

/// 코드를 읽어 순정과 견준 자세한 결과(실기 점검 보고서용, `core::selftest`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CodeReading {
    pub result: CodeCheck,
    /// 읽은 바이트 수(읽지 못했으면 0)
    pub read: usize,
    /// 읽은 것이 압축된 코드였다(본체 FS). 에뮬레이터는 푼 코드를 준다
    pub compressed: bool,
    /// 견준 코드(풀었으면 푼 것)의 크기와 SHA-256 앞 8바이트
    pub size: usize,
    pub sha_head: [u8; 8],
    /// 읽기 실패 문구
    pub error: Option<String>,
}

/// 설치된 패치 대상 타이틀(그 버전)의 코드(ExeFS `.code`)를 순정 코드와 견준다.
/// 본체는 압축된 채, 에뮬레이터는 푼 채 준다. 어느 쪽이든 풀어서 크기와 SHA-256을 본다(Luma는 CRC32로 본다: 같으면 CRC32도 같다).
pub fn code_reading(plat: &mut dyn Plat, m: &Module, version: u16) -> CodeReading {
    let mut out = CodeReading { result: CodeCheck::Unchecked, read: 0, compressed: false, size: 0, sha_head: [0; 8], error: None };
    let Some((size, sha)) = m.code_pin(version) else {
        return out;
    };
    let size = size as usize;
    let data = match plat.exefs_read(m.target_media, m.target_tid, ".code", size + 0x1000) {
        Ok(data) => data,
        Err(e) => {
            out.result = CodeCheck::Unreadable;
            out.error = Some(e.text().to_string());
            return out;
        }
    };
    out.read = data.len();
    let code = if data.len() == size {
        data
    } else if let Some(plain) = blz::decompress(&data, size) {
        out.compressed = true;
        plain
    } else {
        out.result = CodeCheck::Unreadable;
        // 압축 꼬리(끝 8바이트: 압축 구간 크기·머리 크기, 늘어나는 크기)를 적어 두면 실기 보고서만으로 까닭을 볼 수 있다
        let tail: String = data[data.len().saturating_sub(8)..].iter().map(|b| format!("{b:02x}")).collect();
        out.error = Some(format!("읽은 {}바이트가 순정 크기({size})가 아니고 코드 압축으로 풀리지도 않습니다(끝 8바이트 {tail})", out.read));
        return out;
    };
    let digest = sha256(&code);
    out.size = code.len();
    out.sha_head.copy_from_slice(&digest[..8]);
    out.result = if digest == sha { CodeCheck::Matches } else { CodeCheck::Differs };
    out
}

/// `code_reading`의 결과만. 설치된 버전을 모르면 Unchecked.
pub fn code_check(plat: &mut dyn Plat, m: &Module, version: Option<u16>) -> CodeCheck {
    version.map_or(CodeCheck::Unchecked, |v| code_reading(plat, m, v).result)
}

/// 매니페스트의 이 항목은 romfs 파일이 아니라 코드 패치다.
fn code_entry(path: &str) -> bool {
    path == "code.ips" || path == "code.bps"
}

/// 이 경로의 code.bps가 우리 것인가(패키지 그대로이거나 적어 둔 해시와 같다). 없거나 읽지 못하면 false.
fn ours_bps(path: &str, pin: &BpsPin, recorded: Option<&str>) -> bool {
    match util::sha_file(path) {
        Ok((sha, _)) => sha == pin.sha || recorded == Some(util::hex(&sha).as_str()),
        Err(_) => false,
    }
}

/// dir 아래의 빈 폴더를 지운다(아래에서부터, 비게 된 위 폴더도 stop 앞까지). 파일이 든 폴더는 둔다.
fn prune_empty_dirs(dir: &str, stop: &str, depth: u32) {
    let Ok(entries) = util::list_dir(dir) else {
        return;
    };
    if entries.is_empty() {
        util::prune_empty(dir, stop);
        return;
    }
    if depth > 0 {
        for entry in entries.iter().filter(|e| e.is_dir) {
            prune_empty_dirs(&join(dir, &entry.name), stop, depth - 1);
        }
    }
}

/// 지금 code.ips에 들어 있는 우리 조각(파일이 없거나 읽지 못하면 0).
fn present_frags(pkg: &Package, m: &Module, dir: &str) -> u32 {
    let Ok(frags) = load_frags(pkg, m) else {
        return 0;
    };
    let Ok(records) = util::read_file(&module_file(m, dir, "code.ips"), ips::MAX_FILE).and_then(|d| Records::parse(&d)) else {
        return 0;
    };
    let current = records.effective();
    frags.iter().enumerate().filter(|(_, f)| current.contains(f)).fold(0, |mask, (k, _)| mask | 1 << k)
}

fn code_has_any(pkg: &Package, m: &Module, dir: &str, mask: u32) -> bool {
    present_frags(pkg, m, dir) & mask != 0
}

fn recorded_or_present(pkg: &Package, m: &Module, dir: &str, man: &Manifest) -> u32 {
    present_frags(pkg, m, dir) | if man.has_fragments { recorded_frags(m, man) } else { 0 }
}

/// 다른 프로젝트가 code.ips 자리의 원래 파일을 잠시 비켜 둘 때 붙이는 이름.
/// BadgeCade의 ｢프록시 없는 접속｣은 act 패치(`0004013000003802.ips`)를 `….ips.badgecade-original`로 옮기고 자기 레코드로 새 파일을
/// 만든다. 끌 때는 자기 레코드를 빼고, 파일이 비면 비켜 둔 파일을 제자리로 옮긴다. 그 파일에 우리 레코드가 끼어 있으면 비지 않아
/// 옮기지 못하고, Nimbus의 act 패치가 빠진 채 남는다(2026-12-07 실기: 계정이 닌텐도 서버로 가 미버스가 015-5015).
const PARKED_SUFFIXES: [&str; 1] = [".badgecade-original"];

/// 이 모듈의 code.ips 자리에 비켜 둔 원래 파일이 있으면 그 경로.
pub fn parked_path(m: &Module, dir: &str) -> Option<String> {
    PARKED_SUFFIXES
        .iter()
        .map(|suffix| module_file(m, dir, &format!("code.ips{suffix}")))
        .find(|path| util::file_size(path).is_some())
}

/// 비켜 둔 파일의 상태: 그쪽 파일이 쓰이는 중(Active)인가, 되돌리기가 막혔나(Stuck), 상관없나(None).
/// `rest`는 지금 code.ips에서 우리 조각을 뺀 것(파일이 없으면 None), `parked`는 비켜 둔 파일에서 우리 조각을 뺀 것.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Parked {
    None,
    Active,
    Stuck,
}

fn parked_state(rest: Option<&Ips>, parked: &Ips, ours_recorded: bool) -> Parked {
    match rest {
        // 우리 바이트만 남았다: 그쪽은 자기 레코드를 뺐지만 파일이 비지 않아 원래 파일을 옮기지 못했다
        Some(rest) if rest.is_empty() => Parked::Stuck,
        // 남의 바이트가 비켜 둔 것과 같다: 그쪽이 잠시 쓴 파일이 아니다(낡은 사본이 남은 것). 상관하지 않는다
        Some(rest) if rest == parked => Parked::None,
        Some(_) => Parked::Active,
        // 파일이 없다: 우리가 병합했던 파일을 그쪽이 비운 뒤 지웠거나(옛 도구가 우리 것만 남은 파일을 지운 것 포함) 처음부터 없다
        None if ours_recorded => Parked::Stuck,
        None => Parked::None,
    }
}

pub fn title_dir(env: &Env, luma_tid: u64) -> String {
    format!("{}/luma/titles/{luma_tid:016X}", env.sd)
}

pub fn module_dir(env: &Env, m: &Module) -> String {
    if m.sysmodule {
        format!("{}/luma/sysmodules", env.sd)
    } else {
        title_dir(env, m.luma_tid)
    }
}

/// 모듈 폴더 안 파일의 경로. 시스템 모듈은 `<TID>.ips`·`.k3ee-<TID>.json` 꼴로 한 폴더에 모인다.
pub fn module_file(m: &Module, dir: &str, name: &str) -> String {
    if !m.sysmodule {
        join(dir, name)
    } else if name == MANIFEST_NAME {
        format!("{dir}/.k3ee-{:016X}.json", m.luma_tid)
    } else {
        format!("{dir}/{:016X}{}", m.luma_tid, &name[4..]) // "code.ips" → ".ips"
    }
}

fn load_frags(pkg: &Package, m: &Module) -> Res<Vec<Ips>> {
    let mut out = Vec::with_capacity(m.frags.len());
    for (k, frag) in m.frags.iter().enumerate() {
        let data = util::read_file(&pkg.frag_path(m, k), 1024 * 1024)?;
        if data.len() as u64 != frag.size || sha256(&data) != frag.sha {
            fail!("패키지가 손상됐습니다({}의 {} 조각)", m.name, frag.name);
        }
        out.push(Ips::parse(&data)?);
    }
    Ok(out)
}

/// 조각마다 그 조각이 쓰는 바이트 전체(`Frag::span`, 없으면 조각 자체). 다른 프로젝트의 패치와 겹치는지 볼 때 쓴다.
/// span은 조각의 바이트를 모두 같은 값으로 담고 있어야 한다(빌드가 만든 그대로).
fn load_spans(pkg: &Package, m: &Module, frags: &[Ips]) -> Res<Vec<Ips>> {
    let mut out = Vec::with_capacity(frags.len());
    for (k, (frag, ips)) in m.frags.iter().zip(frags).enumerate() {
        let Some((size, sha)) = frag.span else {
            out.push(ips.clone());
            continue;
        };
        let data = util::read_file(&pkg.span_path(m, k), 1024 * 1024)?;
        if data.len() as u64 != size || sha256(&data) != sha {
            fail!("패키지가 손상됐습니다({}의 {} 조각 범위)", m.name, frag.name);
        }
        let span = Ips::parse(&data)?;
        if !span.contains(ips) {
            fail!("패키지가 손상됐습니다({}의 {} 조각 범위가 조각을 담고 있지 않습니다)", m.name, frag.name);
        }
        out.push(span);
    }
    Ok(out)
}

/// `records`(지금 code.ips나 비켜 둔 파일)에서 다른 프로젝트의 레코드만 남긴다(docs/TESTING.md T66).
///
/// 우리는 code.ips를 [우리 조각][그때의 남의 레코드 = 보관본 그대로] 차례로 쓰고 그 해시(`recorded`)를 매니페스트에 적는다.
/// 다른 프로젝트는 레코드를 뒤에 붙이거나(BadgeCade ips_add) 자기 레코드만 뗀다. 그래서 앞쪽 k개 레코드가 적어 둔 해시와 맞고
/// 그 끝이 보관본의 레코드와 같으면(보관본이 없으면 끝이 없다) 앞부분의 나머지는 모두 우리가 쓴 것이다. 도구가 새 판이 되어 조각의
/// 바이트가 바뀌었어도 예전 우리 레코드를 남의 것으로 남기지 않는다(남기면 없앤 훅이 살아 있거나 새 조각이 충돌로 빠진다).
/// 남의 것 = 보관본 + 그 뒤에 붙은 레코드. 앞부분이 맞지 않거나 보관본을 못 읽으면 우리 조각과 바이트가 모두 같은 레코드만 뺀다
/// (남의 것을 잃지 않는 쪽).
fn foreign_part(records: &Records, recorded: Option<&str>, all: &Ips, base_path: &str) -> Records {
    if let Some(k) = recorded.and_then(util::unhex32).and_then(|sha| records.written_prefix(&sha)) {
        let base = if util::file_size(base_path).is_none() {
            Some(Vec::new())
        } else {
            util::read_file(base_path, ips::MAX_FILE).and_then(|d| Records::parse(&d)).ok().map(|b| b.list)
        };
        if let Some(tail) = base {
            if k >= tail.len() && records.list[k - tail.len()..k] == tail[..] {
                let mut list = tail;
                list.extend_from_slice(&records.list[k..]);
                return Records { list };
            }
        }
    }
    records.without(all)
}

fn union_frags(frags: &[Ips], mask: u32) -> Res<Ips> {
    let mut out = Ips::default();
    for (k, frag) in frags.iter().enumerate() {
        if mask >> k & 1 == 1 && out.merge(frag).is_err() {
            fail!("패키지가 손상됐습니다(코드 조각끼리 겹칩니다)"); // 빌드 때 겹치지 않음을 확인했다
        }
    }
    Ok(out)
}

fn recorded_frags(m: &Module, man: &Manifest) -> u32 {
    let mut mask = 0;
    for name in &man.fragments {
        if let Some(k) = m.frags.iter().position(|f| &f.name == name) {
            mask |= 1 << k;
        }
    }
    mask
}

fn locale_matches(m: &Module, path: &str) -> bool {
    let (Some(want), Ok(data)) = (&m.locale, util::read_file(path, 8)) else {
        return false;
    };
    let ending = matches!(&data[6.min(data.len())..], b"" | b"\n" | b"\r\n") && data.len() >= 6;
    ending && &data[..6] == want.as_bytes()
}

/// 공존 대상(사용자가 따로 설치한 다른 프로젝트, 예: 닌텐도 존의 SatellaZone)이 이 모듈 폴더에 있는가.
pub fn companion_on(m: &Module, dir: &str) -> bool {
    m.companion.as_ref().is_some_and(|c| util::file_size(&join(dir, &c.detect)).is_some())
}

/// 이 경로에 이 내용이면 이 프로젝트가 쓴 것이다(적어 둔 해시, 패키지 파일, 공존 대상에 맞춘 파일).
fn ours_content(m: &Module, file: &PFile, sha: &[u8; 32], rec: Option<&str>) -> bool {
    rec == Some(util::hex(sha).as_str())
        || *sha == file.sha
        || m.companion.as_ref().is_some_and(|c| c.alts.iter().any(|a| a.path == file.path && a.sha == *sha))
}

/// 모듈 파일 하나를 무엇으로 맞출지.
enum Target<'a> {
    /// 패키지의 파일, 또는 공존 대상에 맞춘 파일
    Ours { size: u64, sha: [u8; 32], src: String },
    /// 공존 대상의 파일이 우리가 모르는 판이다: 그쪽 파일을 그대로 둔다(값은 공존 대상 이름)
    Theirs(&'a str),
    /// 공존 대상에 양보하는 경로에 그쪽 파일이 있다: 그 파일을 쓴다(값은 공존 대상 이름)
    Yield(&'a str),
}

/// 공존 대상이 이 경로에 둔 파일의 해시: 지금 파일이 우리 것이 아니면 그것, 아니면 보관본(`.before-k3ee`)의 것.
fn theirs_sha(m: &Module, dir: &str, file: &PFile, rec: Option<&str>) -> Res<Option<[u8; 32]>> {
    let cur = join(dir, &file.path);
    if util::file_size(&cur).is_some() {
        let (sha, _) = util::sha_file(&cur)?;
        if !ours_content(m, file, &sha, rec) {
            return Ok(Some(sha));
        }
    }
    let base = format!("{cur}{BASE_SUFFIX}");
    if util::file_size(&base).is_some() {
        return Ok(Some(util::sha_file(&base)?.0));
    }
    Ok(None)
}

fn target<'a>(pkg: &Package, m: &'a Module, dir: &str, file: &PFile, on: bool, rec: Option<&str>) -> Res<Target<'a>> {
    let standard = Target::Ours { size: file.size, sha: file.sha, src: pkg.file_path(m, file) };
    let Some(c) = m.companion.as_ref().filter(|_| on) else {
        return Ok(standard);
    };
    let pick = |a: &Alt| Target::Ours { size: a.size, sha: a.sha, src: pkg.alt_path(m, a) };
    if c.yields(&file.path) {
        // 그쪽 파일이 있으면 그것을 쓰고, 없으면(그쪽이 아직 받지 않았거나 지웠다) 우리 파일을 둔다
        let cur = join(dir, &file.path);
        let theirs = util::file_size(&cur).is_some() && !ours_content(m, file, &util::sha_file(&cur)?.0, rec);
        return Ok(if theirs { Target::Yield(&c.name) } else { standard });
    }
    if let Some(a) = c.alts.iter().find(|a| a.path == file.path && a.theirs.is_none()) {
        return Ok(pick(a));
    }
    if !c.adopts(&file.path) {
        return Ok(standard);
    }
    Ok(match theirs_sha(m, dir, file, rec)? {
        None => standard, // 그쪽 파일이 이 경로에 없다
        Some(theirs) => match c.alts.iter().find(|a| a.path == file.path && a.theirs == Some(theirs)) {
            Some(a) => pick(a),
            None => Target::Theirs(&c.name),
        },
    })
}

/// 모르는 판의 공존 대상 파일을 제자리에 둔다: 보관본이 있고 우리 파일이 그 자리에 있으면(또는 비어 있으면) 되돌리고,
/// 그쪽이 그 뒤에 새로 썼으면 낡은 보관본을 치운다.
fn keep_theirs(env: &Env, m: &Module, dir: &str, file: &PFile, rec: Option<&str>, report: &dyn Report) -> Res<()> {
    let cur = join(dir, &file.path);
    let base_rel = format!("{}{BASE_SUFFIX}", file.path);
    let base = join(dir, &base_rel);
    if util::file_size(&base).is_none() {
        return Ok(());
    }
    let cur_ours = match util::file_size(&cur) {
        Some(_) => ours_content(m, file, &util::sha_file(&cur)?.0, rec),
        None => true,
    };
    if cur_ours {
        backup_file(env, m, dir, &file.path, report)?;
        util::move_file(&base, &cur)?;
        report.log(&format!("되돌림: {}/{}(보관해 둔 다른 프로젝트의 파일)", m.name, file.path));
    } else {
        backup_file(env, m, dir, &base_rel, report)?;
        util::remove_file(&base)?;
        report.log(&format!("치움: {}/{base_rel}(낡은 보관본)", m.name));
    }
    Ok(())
}

/// 이 모듈 폴더의 code.bps가 우리 것이다(위험 파일로 세지도, 치우지도 않는다).
fn our_bps_in(m: &Module, dir: &str, recorded: Option<&str>) -> bool {
    m.bps.as_ref().is_some_and(|pin| ours_bps(&join(dir, "code.bps"), pin, recorded))
}

fn scan_hazards(m: &Module, dir: &str, bps_recorded: Option<&str>) -> u32 {
    if m.sysmodule {
        if util::exists(&module_file(m, dir, "code.cxi")) {
            return HAZ_CODEBIN;
        }
        let patched = util::exists(&module_file(m, dir, "code.bps")) || util::exists(&module_file(m, dir, "code.ups"));
        return if patched { HAZ_BPS } else { 0 };
    }
    let mut hazards = 0;
    for (name, bit) in [("code.bps", HAZ_BPS), ("code.ups", HAZ_BPS), ("code.bin", HAZ_CODEBIN), ("exheader.bin", HAZ_CODEBIN)] {
        if util::exists(&join(dir, name)) && !(name == "code.bps" && our_bps_in(m, dir, bps_recorded)) {
            hazards |= bit;
        }
    }
    let locale = join(dir, "locale.txt");
    if util::exists(&locale) && !locale_matches(m, &locale) {
        hazards |= HAZ_LOCALE;
    }
    if m.files.is_empty() && util::is_dir(&join(dir, "romfs")) {
        hazards |= HAZ_ROMFS;
    }
    hazards
}

/// 모듈의 SD 상태를 읽는다. `deep`이면 파일을 모두 해시하고, 아니면 크기와 매니페스트 기록이 패키지와 같은 파일은 믿는다.
pub fn scan(env: &Env, pkg: &Package, module: usize, deep: bool, report: &dyn Report) -> Res<ModState> {
    let m = &pkg.modules[module];
    let dir = module_dir(env, m);
    let mut out = ModState::default();
    if !util::is_dir(&dir) {
        // 폴더가 없으면 파일마다 물어볼 것 없이 모두 없는 것이다
        out.files_missing = m.files.len();
        return Ok(out);
    }
    let man = Manifest::load(&module_file(m, &dir, MANIFEST_NAME)).unwrap_or_else(|_| {
        out.manifest_bad = true;
        Manifest::default()
    });
    out.base_exists = util::exists(&module_file(m, &dir, &format!("code.ips{BASE_SUFFIX}")));
    out.foreign_bytes = out.base_exists;
    let recorded = man.get("code.ips");
    out.code_recorded = recorded.is_some();
    let code_path = module_file(m, &dir, "code.ips");
    out.code_exists = util::file_size(&code_path).is_some();

    if !m.frags.is_empty() {
        let frags = load_frags(pkg, m)?;
        let all = union_frags(&frags, m.all_frags())?;
        let base_path = module_file(m, &dir, &format!("code.ips{BASE_SUFFIX}"));
        let mut rest: Option<Ips> = None; // 지금 code.ips에서 우리 것을 뺀 것(`foreign_part`)
        let mut readable = true;
        if out.code_exists {
            match util::read_file(&code_path, ips::MAX_FILE) {
                Ok(data) => {
                    out.code_intact = recorded == Some(util::hex(&sha256(&data)).as_str());
                    match Records::parse(&data) {
                        Ok(records) => {
                            let current = records.effective();
                            for (k, frag) in frags.iter().enumerate() {
                                if current.contains(frag) {
                                    out.frags_present |= 1 << k;
                                }
                            }
                            // 남의 것(apply_code와 같은 판단, `foreign_part`)
                            let foreign = foreign_part(&records, recorded, &all, &base_path).effective();
                            // 우리가 쓴 그대로인 파일은 남의 바이트가 있어도 보관본으로 알 수 있다
                            if !foreign.is_empty() && !out.code_intact {
                                out.foreign_bytes = true;
                            }
                            rest = Some(foreign);
                        }
                        Err(_) => {
                            out.code_unreadable = true;
                            out.foreign_bytes = true;
                            readable = false;
                        }
                    }
                }
                Err(_) => {
                    out.code_unreadable = true;
                    readable = false;
                }
            }
        }
        if let Some(path) = parked_path(m, &dir).filter(|_| readable) {
            // 비켜 둔 파일을 못 읽으면 그쪽이 쓰는 중으로 본다(병합하지 않는 쪽이 안전하다)
            let state = match util::read_file(&path, ips::MAX_FILE).and_then(|d| Records::parse(&d)) {
                Ok(parked) => parked_state(rest.as_ref(), &foreign_part(&parked, recorded, &all, &base_path).effective(), out.code_recorded || out.base_exists),
                Err(_) => Parked::Active,
            };
            out.parked = state == Parked::Active;
            out.parked_stuck = state == Parked::Stuck;
        }
        // 켜 둔 조각 = 적어 둔 것 ∪ 지금 들어 있는 것.
        // 적어 둔 것만 보면 PC 도구가 전체를 다시 올린 경우를 놓치고, 들어 있는 것만 보면 다른 프로젝트가 code.ips를
        // 덮어쓴 경우(다시 병합해야 함)와 패키지의 조각이 새로워진 경우를 놓친다.
        if let Some(pin) = &m.bps {
            // 우리 code.bps가 있으면 코드는 모두 들어 있다. code.ips에 남은 우리 레코드(예전 꼴)는 손볼 때 뺀다
            let path = join(&dir, "code.bps");
            if util::file_size(&path) == Some(pin.size) && ours_bps(&path, pin, None) {
                out.bps_in = true;
                out.frags_present = m.all_frags();
            }
            // code.bps로는 code.ips를 건드리지 않고 켤 수 있다: 다른 프로젝트가 code.ips를 비켜 둔 동안에도 막지 않는다
            // (code.ips로 넣어야 하면 apply가 그때 보류한다)
            out.parked = false;
        }
        out.frags_wanted = out.frags_present | if man.has_fragments { recorded_frags(m, &man) } else { 0 };
    }

    out.companion = companion_on(m, &dir);
    // 이 모듈의 파일을 올려 둔 상태인가(공존 대상의 파일만 있는 자리를 켠 것으로 세지 않으려고)
    let applied = man.files.keys().any(|path| !code_entry(path));
    for (i, file) in m.files.iter().enumerate() {
        if deep {
            report.progress(i as u64, m.files.len() as u64);
        }
        let path = join(&dir, &file.path);
        let rec = man.get(&file.path);
        let adopt = out.companion && m.companion.as_ref().is_some_and(|c| c.adopts(&file.path));
        let (want_size, want_sha) = match target(pkg, m, &dir, file, out.companion, rec)? {
            Target::Theirs(_) | Target::Yield(_) => {
                // 모르는 판의 공존 대상 파일은 그대로 둔다: 켠 상태에서 그 파일이 제자리에 있으면 된 것
                let in_place = util::file_size(&path).is_some() && util::file_size(&format!("{path}{BASE_SUFFIX}")).is_none();
                match (applied, in_place) {
                    (true, true) => out.files_ok += 1,
                    (true, false) => out.files_stale += 1,
                    (false, _) => out.files_foreign += usize::from(util::file_size(&path).is_some()),
                }
                continue;
            }
            Target::Ours { size, sha, .. } => (size, sha),
        };
        let Some(size) = util::file_size(&path) else {
            out.files_missing += 1;
            continue;
        };
        let want = util::hex(&want_sha);
        let same = if !deep && rec == Some(want.as_str()) && size == want_size {
            true // 빠른 확인: 크기와 매니페스트 기록이 패키지와 같다
        } else {
            size == want_size && matches!(util::sha_file(&path), Ok((sha, _)) if sha == want_sha)
        };
        if same {
            out.files_ok += 1;
        } else if rec.is_some() || (applied && adopt) {
            out.files_stale += 1; // 공존 대상이 새로 쓴 파일도 다시 맞추면 된다
        } else {
            out.files_foreign += 1;
        }
    }
    out.files_recorded = man.files.keys().filter(|path| !code_entry(path)).count();
    out.files_kept = m.keep_files.iter().filter(|p| man.get(p).is_some() && util::file_size(&join(&dir, p)).is_some()).count();
    // 예: 배지 뽑기 센터 설치본에서 뺀 talkpic/intro01(BadgeCade old-helpdesk의 계기, docs/TESTING.md T63 7번)
    out.files_leftover = man
        .files
        .keys()
        .filter(|path| !code_entry(path) && !m.files.iter().any(|f| f.path == **path) && util::file_size(&join(&dir, path)).is_some())
        .count();
    out.hazards = scan_hazards(m, &dir, man.get("code.bps"));
    if m.romfs_hook != 0 && util::is_dir(&join(&dir, "romfs")) {
        out.romfs_unhooked = out.frags_present & m.romfs_hook == 0;
        out.romfs_held = !out.romfs_unhooked && out.files_recorded == 0 && out.files_ok == 0;
    }
    Ok(out)
}

/// 바꾸거나 치우기 전에 원래 파일을 이번 실행의 백업 폴더에 복사해 둔다(이미 있으면 두지 않는다).
fn backup_file(env: &Env, m: &Module, dir: &str, rel: &str, report: &dyn Report) -> Res<()> {
    let src = module_file(m, dir, rel);
    if !util::exists(&src) {
        return Ok(());
    }
    let dst = if m.sysmodule {
        module_file(m, &format!("{}/luma/sysmodules", env.backup_dir), rel)
    } else {
        format!("{}/luma/titles/{:016X}/{rel}", env.backup_dir, m.luma_tid)
    };
    if util::exists(&dst) {
        return Ok(());
    }
    util::copy_plain(&src, &dst, None)?;
    report.log(&format!("백업: {}/{rel}", m.name));
    Ok(())
}

/// 비켜 둔 원래 파일을 제자리에 맞춘 뒤 그 파일을 치운다(백업 폴더에 사본). 그쪽이 끌 때 하려던 ｢제자리로 옮기기｣를 마친 것과 같다.
/// 남겨 두면 그쪽이 다음에 같은 이름으로 비켜 둘 때 옮기지 못한다.
fn finish_parked(env: &Env, m: &Module, dir: &str, parked: Option<&str>, report: &dyn Report) -> Res<()> {
    let Some(path) = parked else {
        return Ok(());
    };
    let name = path.rsplit('/').next().unwrap_or(path);
    backup_file(env, m, dir, &parked_rel(m, path), report)?; // backup_file은 모듈 파일 이름(code.ips…)으로 받는다
    util::remove_file(path)?;
    report.log(&format!("치움: {}/{name}(제자리에 맞췄습니다)", m.name));
    Ok(())
}

/// 비켜 둔 파일의 모듈 파일 이름(backup_file에 넘기는 꼴, code.ips…).
fn parked_rel(m: &Module, path: &str) -> String {
    let name = path.rsplit('/').next().unwrap_or(path);
    if m.sysmodule { format!("code{}", &name[16.min(name.len())..]) } else { name.to_string() }
}

/// code.ips를 원하는 조각 구성으로 맞춘다.
/// 다른 프로젝트의 레코드는 받은 그대로(경계·차례) 두고 우리 조각을 앞에 붙인다. 그쪽 패치와 같은 자리를 다르게 고치는 조각은
/// 넣지 않고(충돌 수를 올린다) 나머지만 넣는다. 우리 바이트와 그쪽 바이트가 섞인 파일은 남기지 않는다(docs/TESTING.md T63 2번).
fn apply_code(env: &Env, pkg: &Package, m: &Module, dir: &str, want: u32, man: &mut Manifest, conflicts: &mut u32, report: &dyn Report) -> Res<()> {
    let code_path = module_file(m, dir, "code.ips");
    let base_name = format!("code.ips{BASE_SUFFIX}");
    let base_path = module_file(m, dir, &base_name);
    let frags = load_frags(pkg, m)?;
    let all = union_frags(&frags, m.all_frags())?;

    let code_exists = util::file_size(&code_path).is_some();
    let base_exists = util::file_size(&base_path).is_some();
    let recorded = man.get("code.ips").map(str::to_string);
    let mut intact = false;
    let mut foreign = Records::default();
    let mut foreign_is_current = false; // foreign이 지금의 code.ips 그대로다(뺀 레코드가 없다)
    let mut foreign_is_base = false; // foreign이 보관본 그대로다
    let mut current_data = Vec::new();
    let mut current: Option<Records> = None;

    if code_exists {
        current_data = util::read_file(&code_path, ips::MAX_FILE)?;
        intact = recorded.as_deref() == Some(util::hex(&sha256(&current_data)).as_str());
        let Ok(parsed) = Records::parse(&current_data) else {
            // 읽을 수 없는 남의 파일: 건드리지 않는다
            report.log(&format!("충돌: {}의 code.ips를 읽을 수 없어 그대로 둡니다", m.name));
            *conflicts += 1;
            return Ok(());
        };
        if !intact {
            foreign = foreign_part(&parsed, recorded.as_deref(), &all, &base_path);
            foreign_is_current = foreign.list == parsed.list;
        }
        current = Some(parsed);
    }
    if (intact || !code_exists || (foreign.is_empty() && recorded.is_none())) && base_exists && !(recorded.is_some() && !code_exists) {
        // 우리 병합본이 그대로다(또는 기록이 사라졌다): 보관해 둔 남의 패치를 쓴다
        let Ok(base) = util::read_file(&base_path, ips::MAX_FILE).and_then(|d| Records::parse(&d)) else {
            report.log(&format!("충돌: {}의 보관본(code.ips{BASE_SUFFIX})을 읽을 수 없어 그대로 둡니다", m.name));
            *conflicts += 1;
            return Ok(());
        };
        // 다른 앱이 접속처를 바꾼 뒤 보관본만 예전 것일 수 있다. 현재 병합본과
        // 맞지 않는 미버스 사본으로 접속처를 되살리지 않는다.
        if let Some(live) = current.as_ref().filter(|c| m.name == "olv" && olv::opposite_routes(c, &base)) {
            foreign = live.without(&all);
            foreign_is_current = foreign.list == live.list;
        } else {
            foreign = base;
            foreign_is_current = false;
            foreign_is_base = true;
        }
    }
    // 기록이 지금 파일과 맞지 않아도(병합본을 쓰고 기록하기 전에 꺼졌다) 남의 부분이 보관본과 레코드까지 같으면 보관본을 쓴다:
    // 끌 때 다시 직렬화한 것이 아니라 보관해 둔 파일을 바이트 그대로 되돌린다
    if code_exists && base_exists && !intact && !foreign_is_base && !foreign_is_current && !foreign.is_empty() {
        if let Ok(base) = util::read_file(&base_path, ips::MAX_FILE).and_then(|d| Records::parse(&d)) {
            if base.list == foreign.list {
                foreign = base;
                foreign_is_base = true;
            }
        }
    }
    // 다른 프로젝트가 비켜 둔 원래 파일(`parked_path`)
    let parked = parked_path(m, dir);
    let mut foreign_raw: Option<Vec<u8>> = None; // foreign이 비켜 둔 파일 그대로일 때 그 바이트
    let mut consume_parked = false; // 다 맞춘 뒤 비켜 둔 파일을 치운다(그쪽이 하려던 ｢제자리로 옮기기｣를 마친다)
    let mut strip_parked: Option<Records> = None; // 끌 때 비켜 둔 파일에서 우리 레코드를 뺀 것(T63 5번)
    if let Some(parked_file) = &parked {
        let rest = current.as_ref().map(|c| foreign_part(c, recorded.as_deref(), &all, &base_path).effective());
        let (parked_data, parked_records) = match util::read_file(parked_file, ips::MAX_FILE).and_then(|d| Records::parse(&d).map(|p| (d, p))) {
            Ok(read) => read,
            Err(_) => (Vec::new(), Records::default()),
        };
        let parked_rest = foreign_part(&parked_records, recorded.as_deref(), &all, &base_path);
        let state = if parked_data.is_empty() {
            Parked::Active
        } else {
            parked_state(rest.as_ref(), &parked_rest.effective(), recorded.is_some() || base_exists)
        };
        let parked_name = parked_file.rsplit('/').next().unwrap_or(parked_file);
        match state {
            Parked::Active if want != 0 => {
                // 그쪽이 잠시 쓴 파일에 우리 바이트를 넣으면 그쪽이 끌 때 원래 파일을 되돌리지 못한다. 그쪽을 끈 뒤에 켠다
                report.log(&format!("보류: {} - 다른 프로젝트가 원래 파일을 {parked_name}로 비켜 두고 잠시 바꿔 둔 동안은 병합하지 않습니다", m.name));
                return Ok(());
            }
            Parked::Active => {
                // 끄기: 비켜 둔 원래 파일에 우리 레코드가 들어 있으면 뺀다. 두면 그쪽이 되돌릴 때 함께 돌아와 꺼지지 않는다
                if !parked_data.is_empty() && parked_rest.list != parked_records.list {
                    strip_parked = Some(parked_rest);
                }
            }
            Parked::Stuck => {
                // 그쪽이 끝내지 못한 되돌리기를 마친다: 비켜 둔 파일을 남의 패치로 삼아 다시 맞추고, 끝에 비켜 둔 파일을 치운다
                report.log(&format!("되돌림: {} - 다른 프로젝트가 잠시 바꿔 둔 패치를 끄면서 {parked_name}을 제자리로 옮기지 못했습니다. 그 파일을 원래 패치로 씁니다", m.name));
                if parked_rest.list == parked_records.list {
                    foreign_raw = Some(parked_data);
                }
                foreign = parked_rest;
                foreign_is_current = false;
                foreign_is_base = false;
                consume_parked = true;
            }
            Parked::None => {}
        }
    }

    // 그쪽 패치와 같은 자리를 다르게 고치는 조각은 넣지 않는다. 다른 조각은 그대로 넣는다(조각은 기능별로 서로 떨어져 있다).
    // 같은 자리 = 그 조각이 쓰는 바이트 전체(순정과 같은 값으로 쓰는 바이트 포함, `load_spans`)
    let mut want = want;
    if want != 0 && !foreign.is_empty() {
        let theirs = foreign.effective();
        let spans = load_spans(pkg, m, &frags)?;
        let mut dropped = 0;
        let asked = want;
        for (k, span) in spans.iter().enumerate().filter(|&(k, _)| asked >> k & 1 == 1) {
            if let Err(at) = theirs.clone().merge(span) {
                want &= !(1 << k);
                dropped += 1;
                report.log(&format!(
                    "충돌: {}의 code.ips - 다른 프로젝트의 패치와 같은 자리(0x{at:06X})를 다르게 고칩니다. 이 조각({})은 넣지 않고 그쪽 패치를 그대로 둡니다",
                    m.name, m.frags[k].name
                ));
            }
        }
        if dropped > 0 {
            *conflicts += 1;
        }
    }
    if recorded.is_some() && code_exists && !intact && !consume_parked {
        report.log(&format!("{}: 다른 프로젝트가 code.ips를 바꿨습니다. 새 파일로 다시 병합합니다", m.name));
    }
    if recorded.is_some() && !code_exists && base_exists && !consume_parked {
        report.log(&format!("{}: 병합했던 code.ips가 지워졌습니다. 보관본을 치웁니다", m.name));
    }

    if want == 0 {
        // 끄기: 남의 패치만 남긴다
        // 비켜 둔 파일에서 우리 조각을 빼는 일은 보관본을 치우기 전에 한다. 비켜 둔 파일의 남의 부분은 보관본으로 알아보므로
        // (`foreign_part`: 적어 둔 해시와 맞는 파일에서 보관본과 같은 끝이 남의 것, 보관본이 없으면 전부 우리 것),
        // 보관본을 먼저 치우고 꺼지면 다음 끄기가 비켜 둔 파일 전부를 우리 것으로 보고 비운다(docs/TESTING.md T74)
        if let (Some(rest), Some(path)) = (strip_parked, parked.as_deref()) {
            backup_file(env, m, dir, &parked_rel(m, path), report)?;
            util::write_file(path, &rest.serialize()?)?; // 비면 빈 IPS로 둔다: 그쪽이 되돌릴 때 옮길 파일이 있어야 한다
            report.log(&format!("고침: {}/{} - 이 프로젝트의 조각을 뺐습니다", m.name, path.rsplit('/').next().unwrap_or(path)));
        }
        if foreign.is_empty() {
            if code_exists {
                util::remove_file(&code_path)?;
                report.log(&format!("지움: {}/code.ips", m.name));
            }
            if base_exists {
                backup_file(env, m, dir, &base_name, report)?;
                util::remove_file(&base_path)?;
            }
        } else if foreign_is_base {
            util::move_file(&base_path, &code_path)?; // 보관해 둔 원래 파일을 바이트 그대로 되돌린다
            report.log(&format!("되돌림: {}/code.ips(보관해 둔 다른 프로젝트의 파일)", m.name));
        } else if !foreign_is_current {
            let data = match foreign_raw.take() {
                Some(raw) => raw,
                None => foreign.serialize()?,
            };
            if code_exists {
                backup_file(env, m, dir, "code.ips", report)?;
            }
            util::write_file(&code_path, &data)?;
            report.log(&format!("씀: {}/code.ips(다른 프로젝트의 부분만)", m.name));
            if base_exists {
                util::remove_file(&base_path)?;
            }
        } else if base_exists {
            // code.ips는 이미 남의 것 그대로다. 낡은 보관본만 치운다
            backup_file(env, m, dir, &base_name, report)?;
            util::remove_file(&base_path)?;
        }
        if consume_parked {
            finish_parked(env, m, dir, parked.as_deref(), report)?;
        }
        man.remove("code.ips");
        man.fragments.clear();
        return Ok(());
    }

    // 켜기: 우리 조각을 앞에, 남의 레코드를 받은 그대로 뒤에 둔다(겹치는 자리는 위에서 걸렀다)
    let wanted = union_frags(&frags, want)?;
    let out_data = foreign.serialize_after(&wanted)?;

    // 보관본을 먼저 맞춘다(중간에 꺼져도 남의 패치를 잃지 않게)
    if foreign.is_empty() {
        if base_exists {
            backup_file(env, m, dir, &base_name, report)?;
            util::remove_file(&base_path)?;
        }
    } else if !foreign_is_base {
        if base_exists {
            backup_file(env, m, dir, &base_name, report)?;
        }
        if foreign_is_current {
            util::write_file(&base_path, &current_data)?; // 남의 파일을 바이트 그대로 보관
        } else if let Some(raw) = &foreign_raw {
            util::write_file(&base_path, raw)?; // 비켜 둔 남의 파일을 바이트 그대로 보관
        } else {
            util::write_file(&base_path, &foreign.serialize()?)?;
        }
        report.log(&format!("보관: {}/code.ips{BASE_SUFFIX}(다른 프로젝트의 패치)", m.name));
    }
    if !code_exists || current_data != out_data {
        util::write_file(&code_path, &out_data)?;
        report.log(&format!("{}: {}/code.ips", if foreign.is_empty() { "씀" } else { "병합" }, m.name));
    }
    if consume_parked {
        finish_parked(env, m, dir, parked.as_deref(), report)?;
    }
    man.set("code.ips", &sha256(&out_data));
    man.has_fragments = true;
    man.fragments = m.frags.iter().enumerate().filter(|(k, _)| want >> k & 1 == 1).map(|(_, f)| f.name.clone()).collect();
    Ok(())
}

/// 다른 프로젝트의 IPS(지금 code.ips, 보관본, 비켜 둔 파일에서 우리 레코드를 뺀 것)가 우리 조각과 같은 자리를 다르게 고치는가.
/// Luma는 code.bps 다음에 code.ips를 걸므로 그런 자리는 두 패치가 섞인다. 못 읽는 파일은 겹치는 것으로 본다.
fn foreign_overlaps(pkg: &Package, m: &Module, dir: &str, recorded: Option<&str>) -> Res<bool> {
    let frags = load_frags(pkg, m)?;
    let all = union_frags(&frags, m.all_frags())?;
    let spans = load_spans(pkg, m, &frags)?;
    let base_path = module_file(m, dir, &format!("code.ips{BASE_SUFFIX}"));
    let mut paths = vec![module_file(m, dir, "code.ips"), base_path.clone()];
    paths.extend(parked_path(m, dir));
    for path in paths.iter().filter(|p| util::file_size(p).is_some()) {
        let Ok(records) = util::read_file(path, ips::MAX_FILE).and_then(|d| Records::parse(&d)) else {
            return Ok(true);
        };
        // 보관본은 통째로 남의 것이다. 지금 파일·비켜 둔 파일은 우리가 쓴 앞부분을 뺀다(`foreign_part`)
        let theirs = if *path == base_path { records.without(&all) } else { foreign_part(&records, recorded, &all, &base_path) }.effective();
        if !theirs.is_empty() && spans.iter().any(|span| theirs.clone().merge(span).is_err()) {
            return Ok(true);
        }
    }
    Ok(false)
}

/// code.bps를 낼 수 있는 모듈(`Module::bps`)의 코드 패치를 맞춘다(docs/TESTING.md T65).
/// - 켜기(조각 모두): 설치된 코드를 확인했고(`CodeCheck::Matches`) 다른 프로젝트의 code.bps가 없고 그쪽 IPS와 겹치지 않으면
///   code.bps를 넣은 뒤 code.ips에서 우리 레코드를 뺀다(그 사이 둘 다 있어도 같은 바이트를 두 번 쓸 뿐이다).
/// - 그 밖에는 우리 code.bps부터 빼고(다른 코드에 걸리면 Luma 로더가 멈춘다) code.ips 규칙으로 넣는다. 겹치는 조각은 거기서 빠진다.
/// - 끄기: 우리 code.bps를 빼고 code.ips에 남은 우리 레코드도 뺀다.
fn apply_code_bps(env: &Env, pkg: &Package, m: &Module, dir: &str, want: u32, check: CodeCheck, man: &mut Manifest, conflicts: &mut u32, report: &dyn Report) -> Res<()> {
    let Some(pin) = &m.bps else {
        return apply_code(env, pkg, m, dir, want, man, conflicts, report);
    };
    let path = join(dir, "code.bps");
    let present = util::file_size(&path).is_some();
    let ours_in = present && ours_bps(&path, pin, man.get("code.bps"));
    let theirs = present && !ours_in;
    let whole = want == m.all_frags();
    let wanted_form = env.bps_ok && (check == CodeCheck::Matches || (check == CodeCheck::Unchecked && ours_in));
    let mut use_bps = whole && !theirs && wanted_form;
    if use_bps && foreign_overlaps(pkg, m, dir, man.get("code.ips"))? {
        report.log(&format!("{}: 다른 프로젝트의 code.ips가 이 패치와 같은 자리를 고칩니다. code.bps는 넣지 않고 code.ips 규칙으로 맞춥니다", m.name));
        use_bps = false;
    }
    if use_bps {
        let current = util::file_size(&path) == Some(pin.size) && ours_bps(&path, pin, None);
        if !current {
            util::copy_file(&pkg.bps_path(m), &path, Some(&pin.sha), &mut |_| Ok(()))?;
            report.log(&format!("씀: {}/code.bps", m.name));
        }
        man.set("code.bps", &pin.sha);
        // code.ips에 남은 우리 레코드(예전 꼴)를 뺀다. 다른 프로젝트의 레코드·보관본·비켜 둔 파일은 code.ips 규칙대로 다룬다
        apply_code(env, pkg, m, dir, 0, man, conflicts, report)?;
        man.has_fragments = true;
        man.fragments = m.frags.iter().map(|f| f.name.clone()).collect();
        return Ok(());
    }
    if ours_in {
        util::remove_file(&path)?;
        report.log(&format!("지움: {}/code.bps", m.name));
    }
    man.remove("code.bps");
    if want != 0 && !env.bps_ok {
        let (first, checked) = (super::LUMA_BPS_FIRST, super::LUMA_BPS_CHECKED);
        report.log(&format!(
            "{}: 지금 Luma3DS에는 code.bps를 쓰지 않습니다(v{}.{}~v{}.{} 밖의 판: 읽지 않거나 이 도구가 확인하지 않은 판). code.ips로 넣습니다",
            m.name, first.0, first.1, checked.0, checked.1
        ));
    } else if want != 0 && theirs {
        report.log(&format!("{}: 이 폴더에 다른 프로젝트의 code.bps가 있어(한 폴더에 하나뿐입니다) code.ips로 넣습니다", m.name));
    } else if want != 0 && check == CodeCheck::Unreadable {
        report.log(&format!("{}: 설치된 코드를 읽지 못해(확인하지 못함) code.ips로 넣습니다", m.name));
    }
    apply_code(env, pkg, m, dir, want, man, conflicts, report)
}

fn staged_path(env: &Env, m: &Module, file: &PFile) -> String {
    format!("{}/k3ee/work/resources/{}/{}", env.sd, m.name, util::hex(&file.sha))
}

fn cached_path(env: &Env, m: &Module, file: &PFile) -> String {
    format!("{}/k3ee/cache/{}/{}", env.sd, m.name, util::hex(&file.sha))
}

/// 변경분으로 만들 파일을 모두 검증한 뒤에만 해당 기능의 Luma 파일에 손댄다.
pub fn stage_resources(env: &Env, pkg: &Package, m: &Module, plat: &mut dyn Plat, report: &dyn Report) -> Res<()> {
    let dir = module_dir(env, m);
    for file in m.files.iter().filter(|f| f.delta) {
        super::check_cancel(report)?;
        let dst = join(&dir, &file.path);
        if util::file_size(&dst) == Some(file.size) && util::sha_file(&dst)?.0 == file.sha {
            continue;
        }
        let stage = staged_path(env, m, file);
        let cache = cached_path(env, m, file);
        if util::file_size(&stage) == Some(file.size) && util::sha_file(&stage)?.0 == file.sha {
            retain_resource(&stage, &cache, report);
            continue;
        }
        if util::file_size(&cache) == Some(file.size) {
            report.step("미리 만든 한글 자료 확인");
            if util::sha_file(&cache)?.0 == file.sha {
                if util::exists(&stage) { util::remove_file(&stage)?; }
                report.log(&format!("{}: 한글 자료 재사용", m.label));
                continue;
            }
        }
        if plat.free_space(m.target_media).is_some_and(|free| free < file.size.saturating_mul(2).saturating_add(16 << 20)) {
            fail!("{}: SD 카드의 빈 공간이 모자라서 교체 파일을 만들 수 없습니다", m.label);
        }
        let pack = Pack::open(&pkg.delta_path(m, file))?;
        let [source] = pack.sources.as_slice() else {
            fail!("{}: 교체 파일의 원본이 하나여야 합니다", m.label);
        };
        if pack.tid != m.target_tid || pack.media != m.target_media || !m.accepts(pack.version)
            || source.tid != m.target_tid || source.media != m.target_media || source.index != 0
            || !m.accepts(source.version) || pack.official.is_some() || pack.undo
            || pack.output_size != file.size || pack.output_sha != file.sha
        {
            fail!("{}: 교체 파일의 변경분이 도구의 색인과 다릅니다", m.label);
        }
        report.step(&format!("{}: 설치된 소프트에서 한글 자료 만드는 중", m.label));
        let rel = file.path.strip_prefix("romfs/").unwrap();
        pack.build_from(&stage, report, &mut |s| match plat.resource_open(s.tid, rel) {
            Err(Fail::Msg(err)) => {
                report.log(&format!("{}: {err}. SD의 원본 CIA를 확인합니다.", m.label));
                let reader = super::cia_resource::open(&env.sd, s, rel, report)?;
                report.step("한글 자료 만드는 중");
                Ok(reader)
            }
            result => result,
        })?;
        report.step("만든 한글 자료 다시 읽기");
        if util::sha_file(&stage)? != (file.sha, file.size) {
            fail!("{}: SD에 쓴 한글 자료를 다시 읽은 결과가 다릅니다", m.label);
        }
        retain_resource(&stage, &cache, report);
    }
    Ok(())
}

// SD 안에서 이름만 바꾼다. 캐시를 만들지 못해도 검증한 작업 파일로 적용할 수 있다.
fn retain_resource(stage: &str, cache: &str, report: &dyn Report) {
    if util::move_file(stage, cache).is_err() {
        report.log("한글 자료를 보관하지 못했습니다. 작업 파일로 계속합니다.");
    }
}

pub fn clear_staged(env: &Env, m: &Module) {
    for file in m.files.iter().filter(|f| f.delta) {
        let stage = staged_path(env, m, file);
        let _ = util::remove_file(&stage);
        util::prune_empty(util::parent(&stage), &format!("{}/k3ee", env.sd));
    }
}

fn apply_files(env: &Env, pkg: &Package, m: &Module, dir: &str, want_files: bool, keep_launch: bool, man: &mut Manifest, conflicts: &mut u32, report: &dyn Report) -> Res<()> {
    let mut written = 0;
    let total: u64 = m.files.iter().map(|f| f.size).sum();
    let mut done = 0u64;
    if want_files && !m.files.is_empty() {
        report.step(&format!("{} 파일 {}개", m.label, m.files.len()));
    }
    let on = companion_on(m, dir);
    for file in m.files.iter().filter(|_| want_files) {
        super::check_cancel(report)?;
        let dst = join(dir, &file.path);
        report.progress(done, total);
        done += file.size;
        let rec = man.get(&file.path).map(str::to_string);
        let (want_sha, src) = match target(pkg, m, dir, file, on, rec.as_deref())? {
            Target::Theirs(name) => {
                keep_theirs(env, m, dir, file, rec.as_deref(), report)?;
                man.remove(&file.path);
                report.log(&format!("{}: 이 {name} 판은 알지 못해 그쪽 파일을 그대로 둡니다({})", m.name, file.path));
                continue;
            }
            Target::Yield(name) => {
                if man.get(&file.path).is_some() {
                    report.log(&format!("{}: {name}의 파일을 그대로 씁니다({})", m.name, file.path));
                }
                man.remove(&file.path);
                continue;
            }
            Target::Ours { sha, src, .. } => (sha, src),
        };
        // 공존 대상의 파일이 우리 자리에 있다(처음 만남·다시 설치·업데이트): 보관본으로 옮겨 두고 그에 맞춘 파일을 쓴다.
        // 공존 대상이 없어졌으면 보관본은 낡은 것이라 치운다(우리 파일이 그대로일 때만)
        let mut kept_theirs = false;
        if m.companion.as_ref().is_some_and(|c| c.adopts(&file.path)) && util::file_size(&dst).is_some() {
            let base_rel = format!("{}{BASE_SUFFIX}", file.path);
            let base = join(dir, &base_rel);
            let ours = ours_content(m, file, &util::sha_file(&dst)?.0, rec.as_deref());
            if on && !ours {
                // 옮기지 않고 복사해 둔다: 그쪽 파일은 우리 파일로 바꿔 쓰는 순간까지 제자리에 있다. 옮겨 두면 우리 파일을 쓰기 전에
                // 꺼졌을 때 그쪽 파일이 제자리에 없는 채로 남는다(docs/TESTING.md T74)
                backup_file(env, m, dir, &base_rel, report)?;
                util::copy_plain(&dst, &base, None)?;
                kept_theirs = true;
                report.log(&format!("보관: {}/{base_rel}(다른 프로젝트의 파일)", m.name));
            } else if !on && ours && util::file_size(&base).is_some() {
                backup_file(env, m, dir, &base_rel, report)?;
                util::remove_file(&base)?;
                report.log(&format!("치움: {}/{base_rel}(함께 쓰던 프로젝트가 없어 낡은 보관본)", m.name));
            }
        }
        if !kept_theirs && util::file_size(&dst).is_some() {
            let (sha, _) = util::sha_file(&dst)?;
            if sha == want_sha {
                man.set(&file.path, &sha); // 이미 같은 내용: 우리 것으로 적는다
                continue;
            }
            let ours_unchanged = rec.as_deref() == Some(util::hex(&sha).as_str()); // 우리가 올린 그대로(패키지가 새로워졌다)
            if !ours_unchanged {
                if !env.force {
                    let why = if rec.is_some() { "올린 뒤 내용이 바뀌었습니다" } else { "이 프로젝트가 올리지 않은 파일이 있습니다" };
                    report.log(&format!("충돌: {}/{} - {why}. 바꾸지 않았습니다", m.name, file.path));
                    *conflicts += 1;
                    continue;
                }
                backup_file(env, m, dir, &file.path, report)?;
            }
        }
        let base = done - file.size;
        let mut copied = 0u64;
        let src = if file.delta && src == pkg.file_path(m, file) {
            let stage = staged_path(env, m, file);
            if util::exists(&stage) { stage } else { cached_path(env, m, file) }
        } else { src };
        util::copy_file(&src, &dst, Some(&want_sha), &mut |n| {
            copied += n as u64;
            report.progress(base + copied.min(file.size), total);
            Ok(())
        })?;
        man.set(&file.path, &want_sha);
        written += 1;
    }
    if written > 0 {
        report.log(&format!("씀: {} 파일 {written}개", m.name));
    }

    // 매니페스트에 있지만 이제 올리지 않는 파일을 지운다(올린 그대로일 때만).
    // 보관본(`.before-k3ee`)이 딸린 파일은 다른 프로젝트의 파일을 바이트 그대로 되돌린다. 그쪽이 그 뒤에 새로 썼으면 그 파일을 두고,
    // 우리 파일이 지워져 있으면(그쪽을 지운 것일 수 있다) 되살리지 않는다. 둘 다 보관본은 낡은 것이라 백업하고 치운다
    let (mut removed, mut kept) = (0, 0);
    let mut listed: Vec<(String, String, bool)> = man.files.iter().map(|(k, v)| (k.clone(), v.clone(), true)).collect();
    if !want_files {
        // 기록에 없어도 이 패키지의 파일과 내용이 같은 파일은 치운다. 상태 확인(`scan`)이 그런 파일을 올려 둔 것으로 세므로 끄기도
        // 같은 눈으로 본다: 파일을 올린 뒤 기록하기 전에 꺼지면(SD 카드가 빠져도) 기록 없는 파일이 남고, 켠 것으로 보여 다시 기록되지도 않는다
        for file in &m.files {
            if man.get(&file.path).is_some() {
                continue;
            }
            // 기록 없는 보관본(그쪽 파일을 보관하고 우리 파일을 쓰기 전에 꺼졌다)도 아래에서 같이 정리한다
            let adopted = m.companion.as_ref().is_some_and(|c| c.adopts(&file.path))
                && util::file_size(&join(dir, &format!("{}{BASE_SUFFIX}", file.path))).is_some();
            let size = util::file_size(&join(dir, &file.path));
            if size.is_none() && !adopted {
                continue;
            }
            match target(pkg, m, dir, file, on, None)? {
                Target::Ours { size: want_size, sha, .. } if size == Some(want_size) || adopted => listed.push((file.path.clone(), util::hex(&sha), false)),
                Target::Ours { .. } => {}
                Target::Theirs(_) | Target::Yield(_) if adopted => listed.push((file.path.clone(), String::new(), false)),
                Target::Theirs(_) | Target::Yield(_) => {}
            }
        }
    }
    let titles_root = format!("{}/luma/titles", env.sd);
    for (rel, sha, recorded) in listed {
        if code_entry(&rel) || (want_files && m.files.iter().any(|f| f.path == rel)) {
            continue;
        }
        if keep_launch && m.keep_files.contains(&rel) && util::file_size(&join(dir, &rel)).is_some() {
            // 설치된 소프트가 한국 본체에서 열리는 데 필요한 언어 파일(`Module::keep_files`): 소프트가 있는 동안 남긴다
            kept += 1;
            continue;
        }
        let dst = join(dir, &rel);
        let base_rel = format!("{rel}{BASE_SUFFIX}");
        let base = join(dir, &base_rel);
        let has_base = util::file_size(&base).is_some();
        let mut gone = false;
        if util::file_size(&dst).is_some() {
            let (now, _) = util::sha_file(&dst)?;
            if util::hex(&now) != sha {
                if !recorded && !has_base {
                    continue; // 기록도 없고 내용도 다르다: 이 프로젝트의 파일이 아니다
                }
                if !recorded {
                    // 그쪽 파일이 제자리에 있다: 기록 없는 보관본만 아래에서 치운다
                } else if has_base {
                    report.log(&format!("남김: {}/{rel} - 다른 프로젝트가 새로 쓴 파일입니다", m.name));
                } else if let Some(c) = m.companion.as_ref().filter(|c| on && c.yields(&rel)) {
                    report.log(&format!("남김: {}/{rel} - {}의 파일입니다", m.name, c.name));
                } else {
                    report.log(&format!("남김: {}/{rel} - 올린 뒤 내용이 바뀌었습니다", m.name));
                    *conflicts += 1;
                }
            } else {
                if !has_base {
                    util::remove_file(&dst)?;
                }
                removed += 1;
                gone = true;
            }
        }
        if has_base && gone {
            // 우리 파일을 지우고 나서 옮기지 않는다: 그 사이에 꺼지면 ｢우리 파일이 지워져 있다｣로 읽혀 보관본을 치우게 된다
            util::move_file(&base, &dst)?;
            report.log(&format!("되돌림: {}/{rel}(보관해 둔 다른 프로젝트의 파일)", m.name));
        } else {
            if has_base {
                backup_file(env, m, dir, &base_rel, report)?;
                util::remove_file(&base)?;
                report.log(&format!("치움: {}/{base_rel}(낡은 보관본)", m.name));
            }
            if gone {
                util::prune_empty(util::parent(&dst), &titles_root);
            }
        }
        man.remove(&rel);
    }
    if removed > 0 {
        report.log(&format!("지움: {} 파일 {removed}개", m.name));
    }
    if kept > 0 {
        report.log(&format!("남김: {} 언어 파일 {kept}개 - 설치된 소프트가 한국 본체에서 열리는 데 필요합니다(소프트를 지운 뒤 끄면 빠집니다)", m.name));
    }
    Ok(())
}

/// 모듈을 원하는 구성(켤 조각, 파일을 올릴지)으로 맞춘다. 충돌 수를 돌려준다.
/// `check`는 code.bps를 낼 수 있는 모듈에서 설치된 코드를 확인한 결과다(`code_check`. 끄는 길은 `CodeCheck::Unchecked`).
pub fn apply(env: &Env, pkg: &Package, module: usize, want_frags: u32, want_files: bool, keep_launch: bool, check: CodeCheck, report: &dyn Report) -> Res<u32> {
    with_busy(env, pkg, module, report, || apply_marked(env, pkg, module, want_frags, want_files, keep_launch, check, report))
}

fn with_busy<T>(env: &Env, pkg: &Package, module: usize, report: &dyn Report, write: impl FnOnce() -> Res<T>) -> Res<T> {
    recover(env, pkg, report)?;
    // 고치는 동안 표식을 둔다. 내용(모듈 이름)은 복구가 볼 폴더를 줄이는 데만 쓰므로 다시 읽어 확인하지 않는다
    let busy = busy_path(env);
    let name = pkg.modules[module].name.as_bytes();
    util::cut_point();
    if util::fault() || std::fs::write(&busy, name).is_err() {
        // 대개 k3ee 폴더는 이미 있다: 안 될 때만 폴더를 만들어 다시 쓴다(SD에 묻는 횟수를 아낀다)
        util::mkdirs_for(&busy)?;
        if util::fault() {
            fail!("파일을 쓰지 못했습니다(SD 카드 용량·상태 확인): {busy} (시험)");
        }
        std::fs::write(&busy, name).map_err(|e| Fail::Msg(format!("파일을 쓰지 못했습니다(SD 카드 용량·상태 확인): {busy} ({e})")))?;
    }
    // 실패하면 표식을 남긴다: 다음 실행이 그 폴더를 한 번 훑는다. 바꿔 쓴 뒤 옛 파일을 치우지 못했을 때도 남긴다
    let stale = util::stale_count();
    let conflicts = write()?;
    if util::stale_count() == stale {
        util::remove_file(&busy)?;
    }
    Ok(conflicts)
}

/// 패치 폴더를 고치는 동안 두는 표식(내용은 고치는 모듈의 이름). 남아 있으면 지난 실행이 도중에 꺼진 것이다.
fn busy_path(env: &Env) -> String {
    format!("{}/k3ee/luma-busy.txt", env.sd)
}

/// 한 모듈의 끊긴 바꿔 쓰기를 마무리한다(`util::mend`).
fn mend_module(env: &Env, m: &Module) -> Res<bool> {
    let dir = module_dir(env, m);
    if !m.sysmodule {
        return util::mend_tree(&dir);
    }
    // 시스템 모듈 폴더는 여러 프로젝트가 함께 쓴다: 이 모듈의 파일만 본다
    let mut mended = false;
    let mut names = vec!["code.ips".to_string(), format!("code.ips{BASE_SUFFIX}"), MANIFEST_NAME.to_string()];
    names.extend(PARKED_SUFFIXES.iter().map(|suffix| format!("code.ips{suffix}")));
    for name in names {
        mended |= util::mend(&module_file(m, &dir, &name))?;
    }
    Ok(mended)
}

/// 지난 실행이 패치 폴더를 고치다 꺼졌으면(표식이 남아 있다) 끊긴 바꿔 쓰기를 마무리한다: 바꾸던 파일은 쓰기 전 것으로 돌아가고
/// 쓰다 만 임시 파일은 지워진다. 그 뒤의 확인·켜기·끄기는 평소와 같은 상태를 본다. 표식이 없으면 물음 하나로 끝난다.
///
/// 이것이 없으면 ｢우리가 바꿔 쓰다 꺼져 잠깐 없는 파일｣을 ｢다른 프로젝트가 지운 파일｣로 읽어 보관본을 치운다(docs/TESTING.md T74).
pub fn recover(env: &Env, pkg: &Package, report: &dyn Report) -> Res<bool> {
    let busy = busy_path(env);
    if !util::exists(&busy) {
        return Ok(false);
    }
    let name = util::read_file(&busy, 256).map(|data| String::from_utf8_lossy(&data).trim().to_string()).unwrap_or_default();
    // 표식을 읽지 못하거나 그 이름의 모듈이 없으면(패키지가 바뀌었다) 모든 모듈을 본다
    let known = pkg.modules.iter().any(|m| m.name == name);
    let mut mended = false;
    for m in pkg.modules.iter().filter(|m| !known || m.name == name) {
        mended |= mend_module(env, m)?;
    }
    util::remove_file(&busy)?;
    if mended {
        report.log("지난번에 패치 폴더를 고치다 멈춘 곳을 쓰기 전 상태로 되돌렸습니다");
    }
    Ok(mended)
}

fn apply_marked(env: &Env, pkg: &Package, module: usize, want_frags: u32, want_files: bool, keep_launch: bool, check: CodeCheck, report: &dyn Report) -> Res<u32> {
    let m = &pkg.modules[module];
    let dir = module_dir(env, m);
    let manifest_path = module_file(m, &dir, MANIFEST_NAME);
    let mut man = match Manifest::load(&manifest_path) {
        Ok(man) => man,
        Err(_) => {
            // 깨진 매니페스트: 백업해 두고 빈 것으로 시작한다(파일은 내용으로 다시 알아본다)
            backup_file(env, m, &dir, MANIFEST_NAME, report)?;
            Manifest::default()
        }
    };
    let mut conflicts = 0;
    let mut result = Ok(());
    let (mut want_frags, mut want_files) = (want_frags, want_files);
    if m.romfs_hook != 0 && want_files && want_frags & m.romfs_hook == 0 {
        want_files = false; // romfs는 Luma가 그것을 쓸 수 있게 하는 조각과 함께만 둔다
    }
    if m.romfs_hook != 0 && !want_files {
        // 끄기: romfs를 먼저 치운다. 조각을 먼저 빼면, 중간에 멈췄을 때 romfs만 남아 그 앱을 열면 Luma 로더가 멈춘다.
        // 빈 폴더도 치운다(Luma는 빈 romfs 폴더에도 LayeredFS를 건다). 치우지 못한 파일(다른 프로젝트의 것, 올린 뒤 바뀐 것)이
        // 남아 romfs 폴더가 남으면 조각은 남긴다
        result = apply_files(env, pkg, m, &dir, false, keep_launch, &mut man, &mut conflicts, report);
        let romfs = join(&dir, "romfs");
        if result.is_ok() {
            prune_empty_dirs(&romfs, &dir, 16);
        }
        if result.is_ok() && want_frags & m.romfs_hook == 0 && util::is_dir(&romfs) {
            want_frags |= m.romfs_hook & recorded_or_present(pkg, m, &dir, &man);
            if want_frags & m.romfs_hook != 0 {
                report.log(&format!("남김: {}/code.ips - romfs 폴더에 남은 파일이 있어 이 패치를 빼면 앱을 열 때 Luma가 멈춥니다", m.name));
                conflicts += 1;
            }
        }
        if result.is_ok() && !m.frags.is_empty() {
            result = apply_code_bps(env, pkg, m, &dir, want_frags, check, &mut man, &mut conflicts, report);
        }
    } else if m.romfs_hook == 0 && want_files && !m.sysmodule {
        // 켜기(romfs 진입 조각이 없는 앱): 파일을 먼저 올리고 코드를 나중에 넣는다. Luma는 순정 코드로도 이 앱에 LayeredFS를 걸어
        // 파일만 있는 상태는 무해하고(패키지가 확인한다), 코드만 있는 상태는 코드가 새 파일을 읽는 앱(미버스·NNID 설정의 글꼴,
        // 배지 뽑기 센터의 KRko 문구)에서 그 앱을 열 때 멈출 수 있다. 파일을 다 올리지 못하면(오류·취소) 코드는 건드리지 않는다
        result = apply_files(env, pkg, m, &dir, true, false, &mut man, &mut conflicts, report);
        if result.is_ok() && !m.frags.is_empty() {
            result = apply_code_bps(env, pkg, m, &dir, want_frags, check, &mut man, &mut conflicts, report);
        }
    } else {
        // 끄기는 코드를 먼저 빼고 파일을 나중에 치운다(코드가 새 파일을 읽는 앱에서 맞는 차례). 시스템 모듈과
        // romfs 진입 조각이 있는 앱(전자 설명서 뷰어)을 켤 때도 이 길이다: 조각이 들어가야 romfs를 올린다
        if !m.frags.is_empty() {
            result = apply_code_bps(env, pkg, m, &dir, want_frags, check, &mut man, &mut conflicts, report);
        }
        let mut unhooked = false;
        if result.is_ok() && m.romfs_hook != 0 && want_files && !code_has_any(pkg, m, &dir, m.romfs_hook) {
            // 조각이 들어가지 못했다(다른 프로젝트의 패치와 같은 자리, 비켜 둔 파일, 읽을 수 없는 code.ips): romfs도 올리지 않는다
            report.log(&format!("보류: {} - 코드 패치를 넣지 못해 교체 파일도 올리지 않습니다(Luma 로더가 멈추지 않게)", m.name));
            want_files = false;
            unhooked = true;
        }
        if result.is_ok() && !m.sysmodule {
            result = apply_files(env, pkg, m, &dir, want_files, keep_launch, &mut man, &mut conflicts, report);
        }
        if result.is_ok() && unhooked {
            prune_empty_dirs(&join(&dir, "romfs"), &dir, 16);
        }
    }
    // 중간에 멈추거나 실패해도 그때까지 올린 파일은 기록에 남긴다(다음 점검이 이 프로젝트의 파일로 알아본다)
    let saved = if man.files.is_empty() { util::remove_file(&manifest_path) } else { man.save(&manifest_path) };
    if !m.sysmodule {
        util::prune_empty(&dir, &format!("{}/luma/titles", env.sd));
    }
    result.and(saved).map(|()| conflicts)
}

#[derive(Clone, Debug, Default)]
pub struct IpsReport {
    pub checked: usize,
    /// (SD 뿌리 기준 경로, 까닭)
    pub issues: Vec<(String, &'static str)>,
}

/// SD의 모든 IPS(이 프로젝트의 것이 아닌 것도)를 지금 Luma가 읽을 수 있는지 본다.
pub fn scan_ips(sd: &str) -> IpsReport {
    let mut out = IpsReport::default();
    let mut check = |rel: String| {
        // 바로 열어 본다: 코드 패치가 없는 타이틀 폴더가 대부분이고, 없는 파일은 여는 요청 하나로 끝난다
        // (먼저 있는지 물으면 폴더마다 목록을 한 번 더 읽는다)
        let path = join(sd, &rel);
        if util::known_missing(&path) { return; }
        let Ok(data) = util::read_file(&path, ips::MAX_FILE) else {
            return;
        };
        out.checked += 1;
        if let Some(why) = ips::luma_check(&data) {
            out.issues.push((rel, why));
        }
    };
    for entry in util::list_dir(&join(sd, "luma/titles")).unwrap_or_default() {
        if entry.is_dir && entry.name.len() == 16 {
            check(format!("luma/titles/{}/code.ips", entry.name));
        }
    }
    for entry in util::list_dir(&join(sd, "luma/sysmodules")).unwrap_or_default() {
        if !entry.is_dir && entry.name.ends_with(".ips") && entry.name.len() <= 40 {
            check(format!("luma/sysmodules/{}", entry.name));
        }
    }
    out
}

/// 로더를 멈추게 하는 파일을 백업 폴더로 옮긴다.
pub fn clear_hazards(env: &Env, m: &Module, report: &dyn Report) -> Res<()> {
    if m.sysmodule {
        return Err(Fail::Msg("시스템 모듈의 기존 교체 파일은 SD에서 확인하십시오.".into()));
    }
    let dir = title_dir(env, m.luma_tid);
    let backup = format!("{}/luma/titles/{:016X}", env.backup_dir, m.luma_tid);
    let recorded = Manifest::load(&module_file(m, &dir, MANIFEST_NAME)).ok().and_then(|man| man.get("code.bps").map(str::to_string));
    for name in ["code.bps", "code.ups", "code.bin", "exheader.bin", "locale.txt"] {
        let src = join(&dir, name);
        if name == "locale.txt" && locale_matches(m, &src) {
            continue; // 함께 써도 되는 값이다
        }
        if name == "code.bps" && our_bps_in(m, &dir, recorded.as_deref()) {
            continue; // 이 도구가 넣은 코드 패치다
        }
        if util::exists(&src) {
            util::move_file(&src, &join(&backup, name))?;
            report.log(&format!("치움: {}/{name}", m.name));
        }
    }
    let romfs = join(&dir, "romfs");
    if m.files.is_empty() && util::is_dir(&romfs) {
        util::move_tree(&romfs, &join(&backup, "romfs"))?;
        report.log(&format!("치움: {}/romfs", m.name));
    }
    Ok(())
}
