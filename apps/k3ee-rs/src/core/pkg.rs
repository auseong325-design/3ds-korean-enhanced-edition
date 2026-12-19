//! 패치 묶음(패키지)의 색인 `index.txt` 읽기. 형식은 k3ee/package.py의 머리말에 있다.
//! 이 도구는 설치본 패치용 색인(`!` 줄이 있는 것)만 읽는다.

use super::util;
use super::{Fail, Res};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Media {
    Nand,
    Sd,
}

impl Media {
    pub fn name(self) -> &'static str {
        match self {
            Media::Nand => "본체 저장 메모리",
            Media::Sd => "SD 카드",
        }
    }
}

#[derive(Clone, Debug)]
pub struct ContentPin {
    pub index: u16,
    pub size: u64,
    pub sha: [u8; 32],
}

/// 닌텐도 CDN 원본의 크기·해시(암호화된 CDN 바이트 기준). CDN 형태의 CIA를 통째로 확인할 때 쓴다.
#[derive(Clone, Debug, Default)]
pub struct Pins {
    pub tmd_size: u32,
    pub tmd_sha: [u8; 32],
    pub cetk_size: u32,
    pub cetk_sha: [u8; 32],
    pub contents: Vec<ContentPin>,
}

#[derive(Clone, Debug)]
pub struct Title {
    pub tid: u64,
    pub version: u16,
    pub media: Media,
    pub total: u64,
    pub name: String,
    pub pins: Option<Pins>,
}

#[derive(Clone, Debug)]
pub struct PFile {
    pub size: u64,
    pub sha: [u8; 32],
    pub path: String,
    pub delta: bool,
    // J도 설치·복구·제거에는 자신의 경로를 쓴다. RomFS에서 읽을 때만 앞선 F를 가리킨다.
    original: Option<(usize, usize)>,
}

/// 공존 대상이 있을 때 모듈 파일 대신 쓰는 파일(`alt/<모듈>/<sha256>`).
#[derive(Clone, Debug)]
pub struct Alt {
    pub path: String,
    /// 그쪽 파일이 이 경로에 이 내용으로 있을 때만 쓴다(그쪽 파일은 보관본으로 옮긴다). None이면 언제나
    pub theirs: Option<[u8; 32]>,
    pub size: u64,
    pub sha: [u8; 32],
}

/// 사용자가 따로 설치하는 다른 프로젝트(예: 닌텐도 존의 SatellaZone). 모듈 폴더에 `detect`가 있으면 설치된 것으로 본다.
#[derive(Clone, Debug)]
pub struct Companion {
    pub name: String,
    pub detect: String,
    pub alts: Vec<Alt>,
    /// 그쪽이 이 경로에 자기 파일을 두면 그 파일을 쓰고 우리 파일은 올리지 않는다(`h` 줄. 예: BadgeCade의 studio-stamp가
    /// 받는 배지 뽑기 센터 모델 — 그쪽 코드 고침과 짝이라 우리 한국어 그림으로 바꾸지 않는다)
    pub yields: Vec<String>,
}

impl Companion {
    /// 그쪽 파일을 보관본으로 옮겨 두고 맞춘 파일을 쓰는 경로인가
    pub fn adopts(&self, path: &str) -> bool {
        self.alts.iter().any(|a| a.path == path && a.theirs.is_some())
    }

    /// 그쪽 파일이 있으면 그것을 그대로 쓰는 경로인가
    pub fn yields(&self, path: &str) -> bool {
        self.yields.iter().any(|p| p == path)
    }
}

#[derive(Clone, Debug)]
pub struct Frag {
    pub name: String,
    pub size: u64,
    pub sha: [u8; 32],
    /// 이 조각이 쓰는 바이트 전체(순정과 값이 같은 바이트 포함)를 담은 `<조각>.span`의 크기·해시(`o` 줄, docs/TESTING.md T66).
    /// 다른 프로젝트의 패치와 겹치는지 볼 때만 쓴다: 조각(diff)만 보면 우리 코드가 기대는 0바이트와 일부만 바꾼 명령의
    /// 나머지 바이트를 남이 고쳐도 알아채지 못한다. 없으면 조각 자체가 그것이다
    pub span: Option<(u64, [u8; 32])>,
}

/// 코드 조각 전체를 담은 `code.bps`(`b` 줄, docs/TESTING.md T65). 다른 프로젝트가 `code.ips`를 통째로 바꾸거나 비켜 둬도
/// 빠지지 않게 우리 코드를 따로 둔다. Luma는 BPS를 적용하기 전에 지금 코드의 CRC32를 원본과 견주고, 다르면 로더가 멈춘다:
/// 설치된 코드가 `code_sha`와 같을 때만 쓴다.
#[derive(Clone, Debug)]
pub struct BpsPin {
    pub size: u64,
    pub sha: [u8; 32],
    /// 원본 코드(압축을 푼 .code)의 크기·SHA-256
    pub code_size: u32,
    pub code_sha: [u8; 32],
}

/// 패치 대상의 한 버전에서 순정 코드(ExeFS `.code`를 푼 것)의 크기·SHA-256(`d` 줄). 설치된 코드가 이것과 다르면
/// 버전 번호는 같아도 고친 앱이다(예: 예전에 직접 만든 한국어 업데이트 CIA): 그 위에 코드 패치를 걸지 않는다(docs/TESTING.md T68).
#[derive(Clone, Debug)]
pub struct CodePin {
    pub version: u16,
    pub size: u32,
    pub sha: [u8; 32],
}

#[derive(Clone, Debug)]
pub struct Module {
    pub name: String,
    pub luma_tid: u64,
    pub target_tid: u64,
    pub target_version: u16,
    pub alternates: Vec<u16>,
    pub target_media: Media,
    pub label: String,
    /// 그대로 써도 되는 기존 `locale.txt`의 값("USA EN")
    pub locale: Option<String>,
    pub sysmodule: bool,
    pub files: Vec<PFile>,
    pub frags: Vec<Frag>,
    /// 이 모듈이 필요로 하는 설치 타이틀(`Package::titles`의 번호)
    pub installs: Vec<usize>,
    pub companion: Option<Companion>,
    /// 대상 앱이 시드 암호화라 본체의 시드 DB에 그 시드가 있어야 실행된다: NCCH 머리의 시드 확인값
    /// (SHA-256(시드 ‖ 타이틀 ID 리틀 엔디언)의 앞 4바이트). 받은 시드가 맞는지 이것으로 본다(`core/seed.rs`).
    pub seed_check: Option<[u8; 4]>,
    /// Luma가 순정 코드에서는 LayeredFS 진입점을 찾지 못하고 이 조각(들) 중 하나가 있어야 찾는다(`r` 줄, 전자 설명서 뷰어).
    /// 이 조각 없이 romfs만 남으면 그 앱을 열 때 Luma 로더가 멈춘다: 조각을 romfs보다 먼저 넣고, 뺄 때는 romfs를 먼저 치운다
    pub romfs_hook: u32,
    /// 코드 조각 전체를 `code.bps`로도 낼 수 있다(`b` 줄). 조각(G 줄)은 그대로 둔다: 설치된 코드를 확인하지 못하면 code.ips로 넣고,
    /// 예전 도구가 code.ips에 넣은 우리 레코드를 알아보는 데에도 쓴다
    pub bps: Option<BpsPin>,
    /// 받아들이는 버전마다 순정 코드의 크기·해시(`d` 줄). 없는 버전은 확인하지 않는다
    pub codes: Vec<CodePin>,
    /// 코드 조각이 이 모듈의 교체 파일을 읽는다(`f *` 줄. 미버스·NNID 설정은 글꼴을 rom:에서, 배지 뽑기 센터는 KRko 문구를).
    /// 순정 romfs에는 그 파일이 없어 코드만 남으면 그 앱을 열 때 멈출 수 있다. 켤 때 파일을 먼저 올리는 것은 모든 앱이 같고
    /// (`luma::apply`), 이 표시는 코드만 있고 파일이 빠진 상태를 손볼 것으로 알리는 데 쓴다
    pub needs_files: bool,
    /// 대상 소프트가 이 파일 없이는 한국 본체에서 열리자마자 치명 오류가 난다(`g` 줄, 예: 미버스의 `message/KR_Hangeul/cave.msbt`).
    /// 이 도구가 설치한 소프트는 기능을 꺼도 남으므로, 소프트가 설치돼 있는 동안은 끌 때 이 파일을 남긴다(코드 없는 언어 파일)
    pub keep_files: Vec<String>,
}

impl Module {
    pub fn all_frags(&self) -> u32 {
        if self.frags.len() >= 32 {
            u32::MAX
        } else {
            (1u32 << self.frags.len()) - 1
        }
    }

    pub fn accepts(&self, version: u16) -> bool {
        version == self.target_version || self.alternates.contains(&version)
    }

    /// 이 버전의 순정 코드 크기·해시. `d` 줄이 없으면 code.bps의 원본(대상 버전일 때)을 쓴다.
    pub fn code_pin(&self, version: u16) -> Option<(u32, [u8; 32])> {
        if let Some(pin) = self.codes.iter().find(|c| c.version == version) {
            return Some((pin.size, pin.sha));
        }
        self.bps.as_ref().filter(|_| version == self.target_version).map(|b| (b.code_size, b.code_sha))
    }
}

#[derive(Clone, Debug)]
pub struct Part {
    pub module: usize,
    pub frags: u32,
}

#[derive(Clone, Debug)]
pub struct Need {
    pub tid: u64,
    pub media: Media,
    pub version: Option<u16>,
}

#[derive(Clone, Debug)]
pub struct Feature {
    pub id: String,
    pub label: String,
    pub summary: String,
    pub note: String,
    pub recommended: bool,
    pub new3ds: bool,
    pub parts: Vec<Part>,
    pub requires: Vec<usize>,
    pub need: Option<Need>,
    /// 같은 앱의 지역판 묶음(`Package::families`의 번호). 설치된 지역판만 목록에 보인다
    pub family: Option<usize>,
}

#[derive(Clone, Debug)]
pub struct ForgeItem {
    pub tid: u64,
    pub media: Media,
    pub version: u16,
    pub alt: Option<u16>,
    /// 이 도구의 이전 판이 설치하던 번호(`p` 줄). 설치된 것으로 받되, 목표판이 있어야만 되는 본체에서는 다시 만든다(forge::ItemState::outdated)
    pub older: Vec<u16>,
    /// 정발 버전(되돌릴 때 설치할 버전). 목표와 같은 번호일 수 있다
    pub official: Option<u16>,
    pub label: String,
}

impl ForgeItem {
    pub fn accepts(&self, version: u16) -> bool {
        version == self.version || self.alt == Some(version) || self.older.contains(&version)
    }
}

/// 본체에서 만들어 설치하는 항목(설치본에 패치를 얹을 수 없는 업데이트·추가 콘텐츠).
#[derive(Clone, Debug)]
pub struct Forge {
    pub id: String,
    pub label: String,
    pub summary: String,
    pub note: String,
    pub required: bool,
    pub base: Option<(u64, Media)>,
    /// 새 버전 위에 겹치면 안 되는 `luma/titles` 폴더
    pub stale: Vec<u64>,
    pub items: Vec<ForgeItem>,
    /// 설치 전에 백업하는 세이브(`Package::saves`의 id)
    pub save: Option<String>,
    /// 만드는 데 쓰는 다른 타이틀(해외판 등)의 이름 — 사용자에게 무엇을 준비할지 알릴 때 쓴다
    pub materials: Vec<(u64, String)>,
}

#[derive(Clone, Debug)]
pub struct SaveSet {
    pub id: String,
    pub title: u64,
    pub system_save: u32,
    pub extdata: u32,
    pub label: String,
}

#[derive(Clone, Debug, Default)]
pub struct Package {
    pub root: String,
    pub build: String,
    /// 전자 설명서 한글화 진행률(%)
    pub manual_system: u32,
    pub manual_all: u32,
    pub titles: Vec<Title>,
    pub modules: Vec<Module>,
    pub features: Vec<Feature>,
    /// 지역판 묶음(ID, 이름)
    pub families: Vec<(String, String)>,
    pub forges: Vec<Forge>,
    /// 함께 쓰는 다른 프로젝트의 파일(확장자 없는 경로, 이름)
    pub others: Vec<(String, String)>,
    pub saves: Vec<SaveSet>,
    /// 실기에서 확인한 Luma 버전(주<<16 | 부<<8 | 빌드)
    pub luma_tested: Vec<u32>,
}

fn tid(text: &str) -> Option<u64> {
    (text.len() == 16).then(|| u64::from_str_radix(text, 16).ok()).flatten()
}

fn media(text: &str) -> Option<Media> {
    match text {
        "N" => Some(Media::Nand),
        "S" => Some(Media::Sd),
        _ => None,
    }
}

fn number<T: std::str::FromStr>(text: &str) -> Option<T> {
    if text.is_empty() || !text.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    text.parse().ok()
}

fn fields(rest: &str, count: usize) -> Option<Vec<&str>> {
    let parts: Vec<&str> = rest.splitn(count, ' ').collect();
    (parts.len() == count).then_some(parts)
}

fn short_name(text: &str) -> bool {
    !text.is_empty() && text.len() < 48
}

enum Slot {
    None,
    Feature,
    Forge,
}

impl Package {
    pub fn find_title(&self, tid: u64) -> Option<usize> {
        self.titles.iter().position(|t| t.tid == tid)
    }

    /// 이 타이틀이 시드 암호화 앱이면 그 시드 확인값(모듈의 `e` 줄).
    pub fn seed_check(&self, tid: u64) -> Option<[u8; 4]> {
        self.modules.iter().filter(|m| m.target_tid == tid).find_map(|m| m.seed_check)
    }

    pub fn find_feature(&self, id: &str) -> Option<usize> {
        self.features.iter().position(|f| f.id == id)
    }

    pub fn find_module(&self, name: &str) -> Option<usize> {
        self.modules.iter().position(|m| m.name == name)
    }

    pub fn find_save(&self, id: &str) -> Option<&SaveSet> {
        self.saves.iter().find(|s| s.id == id)
    }

    pub fn frag_path(&self, module: &Module, frag: usize) -> String {
        format!("{}/frags/{}/{}.ips", self.root, module.name, module.frags[frag].name)
    }

    pub fn span_path(&self, module: &Module, frag: usize) -> String {
        format!("{}/frags/{}/{}.span", self.root, module.name, module.frags[frag].name)
    }

    pub fn bps_path(&self, module: &Module) -> String {
        format!("{}/frags/{}/code.bps", self.root, module.name)
    }

    pub fn file_path(&self, module: &Module, file: &PFile) -> String {
        let (module, file) = match file.original {
            Some((m, f)) => (&self.modules[m], &self.modules[m].files[f]),
            None => (module, file),
        };
        format!("{}/files/{}/{}", self.root, module.name, file.path)
    }

    pub fn delta_path(&self, module: &Module, file: &PFile) -> String {
        format!("{}/deltas/{}/{}.k3k", self.root, module.name, file.path)
    }

    pub fn alt_path(&self, module: &Module, alt: &Alt) -> String {
        format!("{}/alt/{}/{}", self.root, module.name, util::hex(&alt.sha))
    }

    pub fn luma_is_tested(&self, version: u32) -> bool {
        self.luma_tested.is_empty() || self.luma_tested.contains(&version)
    }

    pub fn load(root: &str) -> Res<Package> {
        let data = util::read_file(&util::join(root, "index.txt"), 1024 * 1024)?;
        let text = String::from_utf8(data).map_err(|_| Fail::Msg("패키지 색인을 읽을 수 없습니다(문자 인코딩)".into()))?;
        Package::parse(root, &text)
    }

    pub fn parse(root: &str, text: &str) -> Res<Package> {
        let mut pkg = Package { root: root.to_string(), ..Package::default() };
        let mut pending: Vec<(usize, String)> = Vec::new();
        let mut state = (false, false, Slot::None); // (머리 줄, `!` 줄, 설명이 붙을 곳)
        for (number, raw) in text.lines().enumerate() {
            let line = raw.strip_suffix('\r').unwrap_or(raw);
            if line.is_empty() {
                continue;
            }
            if pkg.line(line, &mut pending, &mut state).is_none() {
                return Err(Fail::Msg(format!("패키지 색인을 읽을 수 없습니다({}번째 줄)", number + 1)));
            }
        }
        for (feature, id) in pending {
            match pkg.find_feature(&id) {
                Some(index) => pkg.features[feature].requires.push(index),
                None => return Err(Fail::Msg(format!("패키지 색인을 읽을 수 없습니다(없는 기능 {id})"))),
            }
        }
        // 남겨 두는 언어 파일(`g` 줄)이 있는 모듈은 코드 조각이 켜짐을 정하는 기능에만 들어간다: 파일만으로 켜짐을 세면
        // 끈 뒤 남긴 파일 때문에 켜진 것으로 보인다
        let kept_alone = pkg.features.iter().any(|f| {
            f.parts.iter().all(|p| p.frags == 0) && f.parts.iter().any(|p| !pkg.modules[p.module].keep_files.is_empty())
        });
        if kept_alone {
            return Err(Fail::Msg("패키지 색인을 읽을 수 없습니다(남겨 두는 파일이 있는 모듈만으로 된 기능)".into()));
        }
        if !state.0 || !state.1 || pkg.forges.iter().any(|f| f.items.is_empty()) {
            return Err(Fail::Msg("이 도구가 읽는 패치 묶음이 아닙니다(설치본 패치용 색인이 아님)".into()));
        }
        Ok(pkg)
    }

    fn line(&mut self, line: &str, pending: &mut Vec<(usize, String)>, state: &mut (bool, bool, Slot)) -> Option<()> {
        if let Some(version) = line.strip_prefix("k3ee-pkg ") {
            state.0 = version == "1";
            return state.0.then_some(());
        }
        if let Some(build) = line.strip_prefix("build ") {
            self.build = build.to_string();
            return Some(());
        }
        let kind = line.as_bytes()[0];
        let rest = line.get(2..).filter(|_| line.as_bytes().get(1) == Some(&b' '))?;
        match kind {
            b'!' => {
                let f = fields(rest, 4)?;
                let (sy_done, sy_total, all_done, all_total): (u32, u32, u32, u32) =
                    (number(f[0])?, number(f[1])?, number(f[2])?, number(f[3])?);
                if state.1 || sy_total == 0 || sy_total > all_total || all_total > 65535 || sy_done > sy_total || all_done > all_total {
                    return None;
                }
                state.1 = true;
                self.manual_system = (sy_done * 100 + sy_total / 2) / sy_total;
                self.manual_all = (all_done * 100 + all_total / 2) / all_total;
            }
            b'T' => {
                let f = fields(rest, 5)?;
                self.titles.push(Title {
                    tid: tid(f[0])?,
                    version: number(f[1])?,
                    media: media(f[2])?,
                    total: number(f[3])?,
                    name: f[4].to_string(),
                    pins: None,
                });
            }
            b't' => {
                let f = fields(rest, 4)?;
                self.titles.last_mut()?.pins = Some(Pins {
                    tmd_size: number(f[0])?,
                    tmd_sha: util::unhex32(f[1])?,
                    cetk_size: number(f[2])?,
                    cetk_sha: util::unhex32(f[3])?,
                    contents: Vec::new(),
                });
            }
            b'c' => {
                let f = fields(rest, 4)?;
                let pin = ContentPin { index: number(f[1])?, size: number(f[2])?, sha: util::unhex32(f[3])? };
                self.titles.last_mut()?.pins.as_mut()?.contents.push(pin);
            }
            b'M' => {
                let f = fields(rest, 6)?;
                self.modules.push(Module {
                    name: f[0].to_string(),
                    luma_tid: tid(f[1])?,
                    target_tid: tid(f[2])?,
                    target_version: number(f[3])?,
                    alternates: Vec::new(),
                    target_media: media(f[4])?,
                    label: f[5].to_string(),
                    locale: None,
                    sysmodule: false,
                    files: Vec::new(),
                    frags: Vec::new(),
                    installs: Vec::new(),
                    companion: None,
                    seed_check: None,
                    romfs_hook: 0,
                    bps: None,
                    codes: Vec::new(),
                    needs_files: false,
                    keep_files: Vec::new(),
                });
                if !short_name(f[0]) || f[0].contains(['/', '.']) {
                    return None;
                }
            }
            b'v' => self.modules.last_mut()?.alternates.push(number(rest)?),
            b'e' => {
                let module = self.modules.last_mut().filter(|m| m.seed_check.is_none())?;
                let b = rest.as_bytes();
                if b.len() != 8 || !b.iter().all(|c| c.is_ascii_hexdigit()) {
                    return None;
                }
                let mut check = [0u8; 4];
                for (i, byte) in check.iter_mut().enumerate() {
                    *byte = u8::from_str_radix(&rest[i * 2..i * 2 + 2], 16).ok()?;
                }
                module.seed_check = Some(check);
            }
            b'l' => {
                let b = rest.as_bytes();
                let upper = |range: std::ops::Range<usize>| b[range].iter().all(u8::is_ascii_uppercase);
                let module = self.modules.last_mut()?;
                if module.locale.is_some() || b.len() != 6 || b[3] != b' ' || !upper(0..3) || !upper(4..6) {
                    return None;
                }
                module.locale = Some(rest.to_string());
            }
            b'S' => {
                self.modules.last_mut().filter(|_| rest == "-")?.sysmodule = true;
            }
            b'F' | b'D' | b'J' => {
                let f = fields(rest, 3)?;
                if f[2].contains("..") || f[2].starts_with('/') || f[2].is_empty() {
                    return None;
                }
                let size = number(f[0])?;
                let sha = util::unhex32(f[1])?;
                let original = if kind == b'J' {
                    Some(self.modules.iter().enumerate().find_map(|(m, module)| {
                        module.files.iter().position(|p| !p.delta && p.original.is_none() && p.size == size && p.sha == sha)
                            .map(|i| (m, i))
                    })?)
                } else {
                    None
                };
                let module = self.modules.last_mut()?;
                let delta = kind == b'D';
                if delta && (module.target_media != Media::Sd || !f[2].starts_with("romfs/") || f[2].contains(['\\', ':'])) {
                    return None;
                }
                let file = PFile { size, sha, path: f[2].to_string(), delta, original };
                module.files.push(file);
            }
            b'G' => {
                let f = fields(rest, 3)?;
                let module = self.modules.last_mut()?;
                if module.frags.len() >= 32 || !short_name(f[0]) || f[0].contains(['/', '.']) {
                    return None;
                }
                module.frags.push(Frag { name: f[0].to_string(), size: number(f[1])?, sha: util::unhex32(f[2])?, span: None });
            }
            b'o' => {
                // 앞의 G 줄에 있는 조각의 span. 조각마다 하나
                let f = fields(rest, 3)?;
                let module = self.modules.last_mut()?;
                let frag = module.frags.iter_mut().find(|g| g.name == f[0]).filter(|g| g.span.is_none())?;
                let size = number(f[1])?;
                if size == 0 || size > 1024 * 1024 {
                    return None;
                }
                frag.span = Some((size, util::unhex32(f[2])?));
            }
            b'r' => {
                // 앞의 G 줄에 있는 조각 이름. 시스템 모듈에는 romfs가 없다
                let module = self.modules.last_mut().filter(|m| !m.sysmodule && !m.needs_files)?;
                let k = module.frags.iter().position(|f| f.name == rest)?;
                if module.romfs_hook >> k & 1 == 1 {
                    return None;
                }
                module.romfs_hook |= 1 << k;
            }
            b'b' => {
                // 앞의 G 줄들을 모두 합친 code.bps. 앱(00040000)에만: 시스템 모듈·애플릿에는 Luma 내장 패치·메모리 문제로 쓰지 않는다.
                // 패치 대상은 그 앱의 업데이트여야 한다(실행되는 코드를 확인하려고. 본편을 확인해도 업데이트가 있으면 그 코드가 실행된다).
                // romfs를 쓰게 하는 조각(`r` 줄)과는 함께 두지 않는다(그 순서 규칙은 code.ips 쪽에만 있다)
                let f = fields(rest, 4)?;
                let module = self.modules.last_mut().filter(|m| {
                    m.bps.is_none() && !m.sysmodule && !m.frags.is_empty() && m.romfs_hook == 0 && m.luma_tid >> 32 == 0x0004_0000 && m.target_tid >> 32 == 0x0004_000E
                })?;
                let pin = BpsPin { size: number(f[0])?, sha: util::unhex32(f[1])?, code_size: number(f[2])?, code_sha: util::unhex32(f[3])? };
                if pin.size == 0 || pin.size > 1024 * 1024 || pin.code_size == 0 {
                    return None;
                }
                // 대상 버전의 `d` 줄이 있으면 code.bps의 원본과 같아야 한다
                if module.codes.iter().any(|c| c.version == module.target_version && (c.size != pin.code_size || c.sha != pin.code_sha)) {
                    return None;
                }
                module.bps = Some(pin);
            }
            b'd' => {
                // 받아들이는 버전(M 줄의 대상 버전이나 앞의 v 줄)의 순정 코드. 버전마다 하나
                let f = fields(rest, 3)?;
                let version: u16 = number(f[0])?;
                let module = self.modules.last_mut().filter(|m| m.accepts(version) && !m.codes.iter().any(|c| c.version == version))?;
                let pin = CodePin { version, size: number(f[1])?, sha: util::unhex32(f[2])? };
                if pin.size == 0 || pin.size > 64 * 1024 * 1024 {
                    return None;
                }
                module.codes.push(pin);
            }
            b'g' => {
                // 앞의 F 줄의 경로. 시스템 모듈에는 파일이 없다
                let module = self.modules.last_mut().filter(|m| !m.sysmodule && m.files.iter().any(|f| f.path == rest) && !m.keep_files.iter().any(|k| k == rest))?;
                module.keep_files.push(rest.to_string());
            }
            b'f' => {
                // 앞의 F·G 줄이 있어야 한다. romfs를 쓰게 하는 조각(`r`)과는 차례가 반대라 함께 둘 수 없다
                let module = self.modules.last_mut().filter(|m| {
                    rest == "*" && !m.needs_files && !m.sysmodule && !m.files.is_empty() && !m.frags.is_empty() && m.romfs_hook == 0
                })?;
                module.needs_files = true;
            }
            b'I' => {
                let index = self.find_title(tid(rest)?)?;
                self.modules.last_mut()?.installs.push(index);
            }
            b'x' => {
                let f = fields(rest, 2)?;
                let module = self.modules.last_mut().filter(|m| m.companion.is_none() && !m.sysmodule)?;
                if f[0].contains("..") || f[0].starts_with('/') || f[0].is_empty() || f[1].is_empty() {
                    return None;
                }
                module.companion = Some(Companion { name: f[1].to_string(), detect: f[0].to_string(), alts: Vec::new(), yields: Vec::new() });
            }
            b'h' => {
                let module = self.modules.last_mut()?;
                // 모듈 파일만 양보할 수 있고, 바꿔 쓸 파일(a 줄)이 있는 경로와 겹치면 안 된다
                if !module.files.iter().any(|file| file.path == rest) {
                    return None;
                }
                let companion = module.companion.as_mut()?;
                if companion.yields(rest) || companion.alts.iter().any(|a| a.path == rest) {
                    return None;
                }
                companion.yields.push(rest.to_string());
            }
            b'a' => {
                let f = fields(rest, 4)?;
                let module = self.modules.last_mut()?;
                // 모듈 파일만 바꿔 쓸 수 있고, 같은 경로·같은 조건이 두 번 나오면 안 된다
                if !module.files.iter().any(|file| file.path == f[3]) {
                    return None;
                }
                let theirs = if f[0] == "-" { None } else { Some(util::unhex32(f[0])?) };
                let alt = Alt { path: f[3].to_string(), theirs, size: number(f[1])?, sha: util::unhex32(f[2])? };
                let companion = module.companion.as_mut()?;
                if companion.yields(&alt.path)
                    || companion.alts.iter().any(|a| a.path == alt.path && (a.theirs == alt.theirs || a.theirs.is_none() != alt.theirs.is_none()))
                {
                    return None;
                }
                companion.alts.push(alt);
            }
            b'E' => {
                let f = fields(rest, 3)?;
                if !short_name(f[0]) {
                    return None;
                }
                self.features.push(Feature {
                    id: f[0].to_string(),
                    label: f[2].to_string(),
                    summary: String::new(),
                    note: String::new(),
                    recommended: f[1].contains('r'),
                    new3ds: f[1].contains('n'),
                    parts: Vec::new(),
                    requires: Vec::new(),
                    need: None,
                    family: None,
                });
                state.2 = Slot::Feature;
            }
            b'k' => {
                let f = fields(rest, 2)?;
                if !matches!(state.2, Slot::Feature) || !short_name(f[0]) {
                    return None;
                }
                let family = match self.families.iter().position(|(id, _)| id == f[0]) {
                    Some(at) => at,
                    None => {
                        self.families.push((f[0].to_string(), f[1].to_string()));
                        self.families.len() - 1
                    }
                };
                self.features.last_mut()?.family = Some(family);
            }
            b's' | b'n' => {
                let (summary, note) = match state.2 {
                    Slot::Feature => self.features.last_mut().map(|f| (&mut f.summary, &mut f.note))?,
                    Slot::Forge => self.forges.last_mut().map(|f| (&mut f.summary, &mut f.note))?,
                    Slot::None => return None,
                };
                *(if kind == b's' { summary } else { note }) = rest.to_string();
            }
            b'P' => {
                let f = fields(rest, 2)?;
                let index = self.modules.iter().position(|m| m.name == f[0])?;
                let module = &self.modules[index];
                let frags = match f[1] {
                    "*" => module.all_frags(),
                    "-" => 0,
                    names => {
                        let mut mask = 0;
                        for name in names.split(',') {
                            mask |= 1u32 << module.frags.iter().position(|g| g.name == name)?;
                        }
                        mask
                    }
                };
                self.features.last_mut()?.parts.push(Part { module: index, frags });
            }
            b'R' => {
                pending.push((self.features.len().checked_sub(1)?, rest.to_string()));
            }
            b'U' => {
                let f: Vec<&str> = rest.splitn(3, ' ').collect();
                if f.len() < 2 {
                    return None;
                }
                let version = match f.get(2) {
                    Some(text) => Some(number::<u16>(text).filter(|v| *v != 0)?),
                    None => None,
                };
                self.features.last_mut()?.need = Some(Need { tid: tid(f[0])?, media: media(f[1])?, version });
            }
            b'C' => {
                let f = fields(rest, 3)?;
                if !state.1 || !short_name(f[1]) || !matches!(f[0], "r" | "-") {
                    return None;
                }
                self.forges.push(Forge {
                    id: f[1].to_string(),
                    label: f[2].to_string(),
                    summary: String::new(),
                    note: String::new(),
                    required: f[0] == "r",
                    base: None,
                    stale: Vec::new(),
                    items: Vec::new(),
                    save: None,
                    materials: Vec::new(),
                });
                state.2 = Slot::Forge;
            }
            b'B' => {
                let f = fields(rest, 2)?;
                self.forges.last_mut()?.base = Some((tid(f[0])?, media(f[1])?));
            }
            b'm' => {
                let f = fields(rest, 2)?;
                self.forges.last_mut()?.materials.push((tid(f[0])?, f[1].to_string()));
            }
            b'X' => self.forges.last_mut()?.stale.push(tid(rest)?),
            b'y' => self.forges.last_mut().filter(|_| short_name(rest))?.save = Some(rest.to_string()),
            b'w' => {
                let f = fields(rest, 5)?;
                let alt: u16 = number(f[3])?;
                let item = ForgeItem {
                    tid: tid(f[0])?,
                    media: media(f[1])?,
                    version: number::<u16>(f[2]).filter(|v| *v != 0)?,
                    alt: (alt != 0).then_some(alt),
                    older: Vec::new(),
                    official: None,
                    label: f[4].to_string(),
                };
                self.forges.last_mut()?.items.push(item);
            }
            b'u' => self.forges.last_mut()?.items.last_mut()?.official = Some(number(rest)?),
            b'p' => {
                let item = self.forges.last_mut()?.items.last_mut()?;
                for text in rest.split(' ') {
                    let version = number::<u16>(text).filter(|v| *v != 0 && *v < item.version)?;
                    item.older.push(version);
                }
            }
            b'O' => {
                let f = fields(rest, 2)?;
                self.others.push((f[0].to_string(), f[1].to_string()));
            }
            b'Y' => {
                let f = fields(rest, 5)?;
                let hex8 = |text: &str| (text.len() == 8).then(|| u32::from_str_radix(text, 16).ok()).flatten();
                let (system_save, extdata) = (hex8(f[2])?, hex8(f[3])?);
                let simple = f[0].bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_');
                if !short_name(f[0]) || !simple || (system_save == 0 && extdata == 0) {
                    return None;
                }
                self.saves.push(SaveSet { id: f[0].to_string(), title: tid(f[1])?, system_save, extdata, label: f[4].to_string() });
            }
            b'V' => {
                let parts: Vec<&str> = rest.split('.').collect();
                if parts.len() != 3 {
                    return None;
                }
                let (major, minor, build): (u8, u8, u8) = (number(parts[0])?, number(parts[1])?, number(parts[2])?);
                self.luma_tested.push(u32::from(major) << 16 | u32::from(minor) << 8 | u32::from(build));
            }
            _ => return None,
        }
        Some(())
    }
}

#[cfg(test)]
pub mod tests {
    use super::*;

    pub const SAMPLE: &str = "k3ee-pkg 1\nbuild test\n\
T 000400100002C000 3072 N 5001216 NNID Settings\n\
M mset 0004001000027000 0004001000027000 7168 N 본체 설정\nv 7169\n\
G nnid 10 0000000000000000000000000000000000000000000000000000000000000000\n\
G mcopy 10 0000000000000000000000000000000000000000000000000000000000000000\n\
M nnid-settings 000400100002C000 000400100002C000 3072 N NNID 설정\n\
F 3 1111111111111111111111111111111111111111111111111111111111111111 romfs/a.bin\nI 000400100002C000\n\
E nnid r 닌텐도 네트워크 ID 설정\ns 요약\nn 주의\nP mset nnid\nP nnid-settings -\n\
E mcopy rn microSD 관리\nP mset mcopy\nR nnid\nU 0004001000027000 N 7168\n\
! 14 14 100 139\n\
C r plaza 엇갈림 Mii 광장 후기 콘텐츠\ns 설명\nB 0004001000027800 N\nX 0004000E00027800\ny plaza\n\
w 0004000E00027800 S 14464 14465 업데이트\nu 9216\nw 0004008C00027800 S 32 0 추가 콘텐츠\nu 0\n\
O luma/sysmodules/0004013000003802 Nimbus: act\n\
Y plaza 0004001000027800 00020278 00000278 엇갈림 Mii 광장 세이브\nV 13.5.0\n";

    #[test]
    fn parses_the_release_index() {
        let pkg = Package::parse("pkg", SAMPLE).unwrap();
        assert_eq!((pkg.titles.len(), pkg.modules.len(), pkg.features.len(), pkg.forges.len()), (1, 2, 2, 1));
        assert_eq!(pkg.modules[0].alternates, vec![7169]);
        assert_eq!(pkg.modules[1].installs, vec![0]);
        assert_eq!(pkg.features[0].parts[0].frags, 1);
        assert_eq!(pkg.features[1].parts[0].frags, 2);
        assert_eq!(pkg.features[1].requires, vec![0]);
        assert!(pkg.features[1].new3ds && pkg.features[1].recommended);
        assert_eq!(pkg.features[1].need.as_ref().unwrap().version, Some(7168));
        assert_eq!((pkg.manual_system, pkg.manual_all), (100, 72));
        let forge = &pkg.forges[0];
        assert_eq!((forge.items[0].version, forge.items[0].alt, forge.items[1].alt), (14464, Some(14465), None));
        assert_eq!(forge.save.as_deref(), Some("plaza"));
        assert_eq!((forge.items[0].official, forge.items[1].official), (Some(9216), Some(0)));
        assert_eq!(pkg.saves[0].system_save, 0x00020278);
        assert!(pkg.luma_is_tested(13 << 16 | 5 << 8) && !pkg.luma_is_tested(13 << 16 | 6 << 8));
        assert_eq!(pkg.frag_path(&pkg.modules[0], 1), "pkg/frags/mset/mcopy.ips");
    }

    #[test]
    fn previous_versions_are_accepted_but_must_be_lower_than_the_target() {
        let line = "w 0004000E00027800 S 14464 14465 업데이트\n";
        let newer = SAMPLE.replace(line, "w 0004000E00027800 S 14466 0 업데이트\np 14464 14465\n");
        let pkg = Package::parse("pkg", &newer).unwrap();
        let (update, dlc) = (&pkg.forges[0].items[0], &pkg.forges[0].items[1]);
        assert_eq!((update.version, update.alt, update.older.as_slice(), update.official), (14466, None, &[14464, 14465][..], Some(9216)));
        assert!(update.accepts(14464) && update.accepts(14465) && update.accepts(14466) && !update.accepts(9216) && !update.accepts(14467));
        assert!(dlc.older.is_empty() && dlc.accepts(32) && !dlc.accepts(0));
        for bad in ["p 14466\n", "p 14467\n", "p 0\n", "p 14464 x\n", "p \n"] {
            let text = SAMPLE.replace(line, &format!("w 0004000E00027800 S 14466 0 업데이트\n{bad}"));
            assert!(Package::parse("pkg", &text).is_err(), "{bad}");
        }
        // 항목이 없는 자리의 p 줄은 받지 않는다
        assert!(Package::parse("pkg", &SAMPLE.replace("y plaza\n", "y plaza\np 14464\n")).is_err());
    }

    #[test]
    fn rejects_broken_or_foreign_indexes() {
        assert!(Package::parse("pkg", "k3ee-pkg 2\nbuild x\n! 1 1 1 1\n").is_err());
        assert!(Package::parse("pkg", "k3ee-pkg 1\nbuild x\n").is_err()); // 설치본 패치용이 아니다
        assert!(Package::parse("pkg", &SAMPLE.replace("romfs/a.bin", "../a.bin")).is_err());
        assert!(Package::parse("pkg", &SAMPLE.replace("R nnid", "R nope")).is_err());
        assert!(Package::parse("pkg", &SAMPLE.replace("P mset mcopy", "P mset nope")).is_err());
        assert!(Package::parse("pkg", &format!("{SAMPLE}A dev 개발용 설치\n")).is_err());
    }
}
