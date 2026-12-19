//! 코어 통합 시험: 임시 폴더에 SD·패치 묶음·흉내 본체를 차려 놓고 실제 흐름을 돌린다.

use std::sync::atomic::{AtomicU32, Ordering};

use crate::core::backups::{self, Backup};
use crate::core::cia;
use crate::core::feature::{Status, Tool};
use crate::core::forge::{self, ForgeStatus};
use crate::core::home;
use crate::core::ips::{self, Ips, Records};
use crate::core::pack::{self, Op, Probe, Source};
use crate::core::pkg::{Media, Package};
use crate::core::savebak;
use crate::core::sha256::sha256;
use crate::core::util::{self, hex, join};
use crate::core::{Env, Fail, Quiet, Report};
use crate::host::FakePlat;
use crate::plat::Plat;

const MSET: u64 = 0x0004001000027000;
const NNID: u64 = 0x000400100002C000;
const ACT: u64 = 0x0004013000003802;
const PLAZA: u64 = 0x0004001000027800;
const UPDATE: u64 = 0x0004000E00027800;
const JPN_UPDATE: u64 = 0x0004000E00020800;

static SERIAL: AtomicU32 = AtomicU32::new(0);

struct World {
    root: String,
    sd: String,
    pkg: String,
    console: String,
}

impl Drop for World {
    fn drop(&mut self) {
        let _ = util::remove_tree(&self.root);
    }
}

fn put(path: &str, data: &[u8]) {
    util::write_file(path, data).unwrap();
}

fn get(path: &str) -> Vec<u8> {
    util::read_file(path, 64 << 20).unwrap()
}

fn ips(pairs: &[(u32, u8)]) -> Vec<u8> {
    Ips { bytes: pairs.to_vec() }.serialize().unwrap()
}

const FRAG_NNID: &[(u32, u8)] = &[(0x100, 1), (0x101, 2)];
const FRAG_MCOPY: &[(u32, u8)] = &[(0x200, 3)];
const FRAG_ACT: &[(u32, u8)] = &[(0x40, 9)];
const FILE_A: &[u8] = b"layeredfs file a";
const FILE_B: &[u8] = b"layeredfs file b, a little longer";

impl World {
    fn new() -> World {
        let root = format!("{}/k3ee-test-{}-{}", std::env::temp_dir().to_string_lossy().replace('\\', "/"), std::process::id(), SERIAL.fetch_add(1, Ordering::SeqCst));
        let _ = util::remove_tree(&root);
        let w = World { sd: format!("{root}/sd"), pkg: format!("{root}/pkg"), console: format!("{root}/console"), root };
        util::mkdirs(&w.sd).unwrap();
        let frag = |module: &str, name: &str, pairs: &[(u32, u8)]| {
            let data = ips(pairs);
            put(&format!("{}/frags/{module}/{name}.ips", w.pkg), &data);
            format!("G {name} {} {}\n", data.len(), hex(&sha256(&data)))
        };
        let file = |module: &str, path: &str, data: &[u8]| {
            put(&format!("{}/files/{module}/{path}", w.pkg), data);
            format!("F {} {} {path}\n", data.len(), hex(&sha256(data)))
        };
        let mut index = String::from("k3ee-pkg 1\nbuild test\n");
        index += &format!("T {NNID:016X} 3072 N 1000 NNID Settings\n");
        index += &format!("M mset {MSET:016X} {MSET:016X} 7168 N 본체 설정\nv 7169\n");
        index += &frag("mset", "nnid", FRAG_NNID);
        index += &frag("mset", "mcopy", FRAG_MCOPY);
        index += &format!("M nnid-settings {NNID:016X} {NNID:016X} 3072 N NNID 설정\n");
        index += &file("nnid-settings", "romfs/a.bin", FILE_A);
        index += &file("nnid-settings", "romfs/sub/b.bin", FILE_B);
        index += &format!("I {NNID:016X}\n");
        index += &format!("M act {ACT:016X} {ACT:016X} 9217 N act 모듈\nS -\n");
        index += &frag("act", "lang", FRAG_ACT);
        index += "E nnid r 닌텐도 네트워크 ID 설정\ns 요약\nP mset nnid\nP nnid-settings -\n";
        index += "E mcopy n microSD 관리\nP mset mcopy\nR nnid\n";
        index += "E act-language - 계정 언어\nP act *\n";
        index += "! 14 14 100 139\n";
        index += &format!("C r plaza 광장 후기 콘텐츠\ns 설명\nB {PLAZA:016X} N\nm {JPN_UPDATE:016X} 일본판 광장 업데이트\nX {UPDATE:016X}\ny plaza\nw {UPDATE:016X} S 14464 14465 업데이트\nu 9216\n");
        index += &format!("O luma/sysmodules/{ACT:016X} Nimbus: act\n");
        index += &format!("Y plaza {PLAZA:016X} 00020278 00000278 광장 세이브\nV 13.5.0\n");
        put(&join(&w.pkg, "index.txt"), index.as_bytes());
        w.title(Media::Nand, MSET, 7168);
        w.title(Media::Nand, ACT, 9217);
        w.title(Media::Nand, PLAZA, 5);
        w
    }

    fn title(&self, media: Media, tid: u64, version: u16) {
        let dir = if media == Media::Nand { "N" } else { "S" };
        put(&format!("{}/titles/{dir}/{tid:016X}/version", self.console), version.to_string().as_bytes());
    }

    fn tool(&self, stamp: &str) -> (Tool, FakePlat) {
        let mut plat = FakePlat::new(&self.console);
        home::settle(&self.sd, &crate::host::home_tag(&self.console)).unwrap();
        let mut tool = Tool::new(Env::new(&self.sd, stamp), Package::load(&self.pkg).unwrap(), true, true);
        tool.scan(&mut plat, false, &Quiet).unwrap();
        (tool, plat)
    }

    fn luma(&self, tid: u64, name: &str) -> String {
        format!("{}/luma/titles/{tid:016X}/{name}", self.sd)
    }
}

fn status(tool: &Tool, id: &str) -> Status {
    tool.state.feats[tool.pkg.find_feature(id).unwrap()].status
}

fn enable(tool: &mut Tool, plat: &mut FakePlat, id: &str) -> Result<u32, Fail> {
    let index = tool.pkg.find_feature(id).unwrap();
    tool.enable(index, plat, &Quiet)
}

/// 기록을 모으는 Report.
#[derive(Default)]
struct Logs(std::cell::RefCell<Vec<String>>);

impl Report for Logs {
    fn log(&self, line: &str) {
        self.0.borrow_mut().push(line.to_string());
    }
    fn step(&self, _: &str) {}
    fn progress(&self, _: u64, _: u64) {}
    fn cancelled(&self) -> bool {
        false
    }
}

#[test]
fn enable_merges_and_disable_restores_foreign_patch_byte_for_byte() {
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    // 다른 프로젝트의 code.ips: RLE 레코드와 꼬리 3바이트가 있어 다시 직렬화하면 바이트가 달라진다
    let foreign = b"PATCH\x00\x03\x00\x00\x00\x00\x02\x77EOF\x00\x00\x00".to_vec();
    put(&w.luma(MSET, "code.ips"), &foreign);
    let (mut tool, mut plat) = w.tool("20260101-000000");
    assert_eq!(status(&tool, "nnid"), Status::Off);
    assert_eq!(enable(&mut tool, &mut plat, "mcopy").unwrap(), 0); // nnid도 함께 켠다
    assert_eq!((status(&tool, "nnid"), status(&tool, "mcopy")), (Status::On, Status::On));
    let merged = Ips::parse(&get(&w.luma(MSET, "code.ips"))).unwrap();
    assert_eq!(merged.bytes, vec![(0x100, 1), (0x101, 2), (0x200, 3), (0x300, 0x77), (0x301, 0x77)]);
    assert_eq!(get(&w.luma(MSET, "code.ips.before-k3ee")), foreign);
    assert_eq!(get(&w.luma(NNID, "romfs/sub/b.bin")), FILE_B);
    let manifest = String::from_utf8(get(&w.luma(MSET, ".k3ee-manifest.json"))).unwrap();
    assert!(manifest.contains("\"fragments\": [\"nnid\", \"mcopy\"]"), "{manifest}");

    // 다시 읽어도 같은 상태(빠른 확인·깊은 확인 모두)
    let (mut tool, mut plat) = w.tool("20260101-000001");
    assert_eq!(status(&tool, "mcopy"), Status::On);
    tool.scan(&mut plat, true, &Quiet).unwrap();
    assert_eq!(status(&tool, "mcopy"), Status::On);

    // nnid를 끄면 그것에 기대는 mcopy도 꺼지고, 남의 파일은 바이트 그대로 돌아온다
    let nnid = tool.pkg.find_feature("nnid").unwrap();
    assert_eq!(tool.disable(nnid, &Quiet).unwrap(), 0);
    assert_eq!((status(&tool, "nnid"), status(&tool, "mcopy")), (Status::Off, Status::Off));
    assert_eq!(get(&w.luma(MSET, "code.ips")), foreign);
    assert!(!util::exists(&w.luma(MSET, "code.ips.before-k3ee")));
    assert!(!util::exists(&w.luma(MSET, ".k3ee-manifest.json")));
    assert!(!util::exists(&format!("{}/luma/titles/{NNID:016X}", w.sd)), "빈 폴더는 지운다");
}

#[test]
fn partial_disable_keeps_other_fragments() {
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    let (mut tool, mut plat) = w.tool("s");
    enable(&mut tool, &mut plat, "mcopy").unwrap();
    let mcopy = tool.pkg.find_feature("mcopy").unwrap();
    tool.disable(mcopy, &Quiet).unwrap();
    assert_eq!((status(&tool, "nnid"), status(&tool, "mcopy")), (Status::On, Status::Off));
    assert_eq!(get(&w.luma(MSET, "code.ips")), ips(FRAG_NNID));
    assert!(util::exists(&w.luma(NNID, "romfs/a.bin")));
    tool.remove_all(&Quiet).unwrap();
    assert!(!util::exists(&format!("{}/luma/titles", w.sd)) || !util::dir_has_entries(&format!("{}/luma/titles", w.sd)));
}

#[test]
fn conflicting_foreign_patch_is_left_alone() {
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    let foreign = ips(&[(0x100, 0xEE)]); // 같은 자리를 다르게 고친다
    put(&w.luma(MSET, "code.ips"), &foreign);
    let (mut tool, mut plat) = w.tool("s");
    let logs = Logs::default();
    let index = tool.pkg.find_feature("nnid").unwrap();
    assert_eq!(tool.enable(index, &mut plat, &logs).unwrap(), 1);
    assert_eq!(get(&w.luma(MSET, "code.ips")), foreign);
    assert!(logs.0.borrow().iter().any(|l| l.starts_with("충돌") && l.contains("0x000100")), "{:?}", logs.0.borrow());
    assert_ne!(status(&tool, "nnid"), Status::On);
}

/// mset의 nnid 조각에 span(`o` 줄)을 단다: 조각이 0x100·0x101만 바꾸지만 0x100~0x103 명령 하나를 통째로 쓴다(0x102·0x103은 순정과 같은 값).
fn with_nnid_span(w: &World) {
    let span = ips(&[(0x100, 1), (0x101, 2), (0x102, 0xA0), (0x103, 0xE3)]);
    put(&format!("{}/frags/mset/nnid.span", w.pkg), &span);
    let index = String::from_utf8(get(&join(&w.pkg, "index.txt"))).unwrap();
    let line = format!("o nnid {} {}\n", span.len(), hex(&sha256(&span)));
    let at = index.find("G mcopy").unwrap();
    put(&join(&w.pkg, "index.txt"), format!("{}{line}{}", &index[..at], &index[at..]).as_bytes());
}

#[test]
fn foreign_patch_on_bytes_our_instruction_keeps_is_a_conflict() {
    // 남의 패치가 우리가 쓰는 명령의 다른 바이트(순정과 같은 값으로 둔 0x102)만 고친다. 바이트끼리만 보면 겹치지 않아
    // 둘을 합친 명령은 어느 쪽 것도 아니게 된다(docs/TESTING.md T66). span이 있으면 충돌로 보고 그 조각을 넣지 않는다
    let foreign = ips(&[(0x102, 0x55)]);
    let plain = World::new();
    plain.title(Media::Nand, NNID, 3072);
    put(&plain.luma(MSET, "code.ips"), &foreign);
    let (mut tool, mut plat) = plain.tool("s");
    assert_eq!(enable(&mut tool, &mut plat, "nnid").unwrap(), 0, "span이 없으면 예전처럼 병합한다");

    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    with_nnid_span(&w);
    put(&w.luma(MSET, "code.ips"), &foreign);
    let (mut tool, mut plat) = w.tool("s");
    let logs = Logs::default();
    let index = tool.pkg.find_feature("nnid").unwrap();
    assert_eq!(tool.enable(index, &mut plat, &logs).unwrap(), 1);
    assert_eq!(get(&w.luma(MSET, "code.ips")), foreign, "그쪽 파일은 그대로 둔다");
    assert!(logs.0.borrow().iter().any(|l| l.starts_with("충돌") && l.contains("0x000102")), "{:?}", logs.0.borrow());
    assert_ne!(status(&tool, "nnid"), Status::On);

    // 그쪽이 그 자리에 우리와 같은 값(순정 값)을 쓰면 겹쳐도 결과가 같으니 충돌이 아니다. SD에는 span이 아니라 조각만 쓴다
    let same = World::new();
    same.title(Media::Nand, NNID, 3072);
    with_nnid_span(&same);
    put(&same.luma(MSET, "code.ips"), &ips(&[(0x103, 0xE3), (0x300, 7)]));
    let (mut tool, mut plat) = same.tool("s");
    assert_eq!(enable(&mut tool, &mut plat, "nnid").unwrap(), 0);
    assert_eq!(status(&tool, "nnid"), Status::On);
    assert_eq!(Ips::parse(&get(&same.luma(MSET, "code.ips"))).unwrap().bytes, vec![(0x100, 1), (0x101, 2), (0x103, 0xE3), (0x300, 7)]);
}

/// 패키지의 mset nnid 조각을 새 판으로 바꾼다(도구를 새로 받은 것).
fn replace_nnid_frag(w: &World, pairs: &[(u32, u8)]) {
    let data = ips(pairs);
    put(&format!("{}/frags/mset/nnid.ips", w.pkg), &data);
    let index = String::from_utf8(get(&join(&w.pkg, "index.txt"))).unwrap();
    let start = index.find("G nnid ").unwrap();
    let end = start + index[start..].find('\n').unwrap() + 1;
    let line = format!("G nnid {} {}\n", data.len(), hex(&sha256(&data)));
    put(&join(&w.pkg, "index.txt"), format!("{}{line}{}", &index[..start], &index[end..]).as_bytes());
}

/// 다른 프로젝트가 IPS 뒤에 레코드를 붙인다(BadgeCade ips_add처럼 앞의 레코드는 그대로).
fn append_record(path: &str, offset: u32, value: u8) {
    let data = get(path);
    let mut out = data[..data.len() - 3].to_vec();
    out.extend_from_slice(&[(offset >> 16) as u8, (offset >> 8) as u8, offset as u8, 0, 1, value]);
    out.extend_from_slice(b"EOF");
    put(path, &out);
}

#[test]
fn our_records_from_an_older_tool_are_not_taken_for_foreign_ones() {
    // 예전 판으로 켠 뒤 다른 프로젝트가 레코드를 붙였고, 새 판에서 조각이 바뀌었다(0x101에 2 → 9, docs/TESTING.md T66).
    // 예전에는 예전 우리 레코드가 남의 것으로 보여 새 조각이 0x101에서 충돌로 빠지고 낡은 바이트가 남았다
    for with_base in [false, true] {
        let w = World::new();
        w.title(Media::Nand, NNID, 3072);
        let first_foreign = ips(&[(0x300, 0x77)]);
        if with_base {
            put(&w.luma(MSET, "code.ips"), &first_foreign); // 처음부터 있던 남의 패치(보관본이 된다)
        }
        let (mut tool, mut plat) = w.tool("s1");
        assert_eq!(enable(&mut tool, &mut plat, "nnid").unwrap(), 0);
        append_record(&w.luma(MSET, "code.ips"), 0x900, 5);
        replace_nnid_frag(&w, &[(0x100, 1), (0x101, 9)]);

        let (mut tool, mut plat) = w.tool("s2");
        assert_eq!(status(&tool, "nnid"), Status::Partial, "새 조각이 아직 없다");
        let logs = Logs::default();
        assert_eq!(tool.repair(&mut plat, &logs).unwrap(), 0, "{:?}", logs.0.borrow());
        assert!(!logs.0.borrow().iter().any(|l| l.starts_with("충돌")), "{:?}", logs.0.borrow());
        assert_eq!(status(&tool, "nnid"), Status::On);
        let mut expect = vec![(0x100, 1), (0x101, 9)];
        if with_base {
            expect.push((0x300, 0x77));
        }
        expect.push((0x900, 5));
        assert_eq!(Ips::parse(&get(&w.luma(MSET, "code.ips"))).unwrap().bytes, expect);
        // 보관본 = 처음 남의 패치 + 그 뒤에 붙은 레코드(차례 그대로)
        let mut base = Records::parse(&first_foreign).unwrap();
        if !with_base {
            base.list.clear();
        }
        base.list.push(ips::Record { offset: 0x900, data: vec![5], rle: false });
        assert_eq!(Records::parse(&get(&w.luma(MSET, "code.ips.before-k3ee"))).unwrap(), base);

        // 끄면 남의 레코드만 남는다
        let nnid = tool.pkg.find_feature("nnid").unwrap();
        assert_eq!(tool.disable(nnid, &Quiet).unwrap(), 0);
        assert_eq!(Records::parse(&get(&w.luma(MSET, "code.ips"))).unwrap(), base);
    }
}

#[test]
fn unrecognised_prefix_keeps_every_record_that_is_not_exactly_ours() {
    // 앞부분이 우리가 쓴 것과 다르면(다른 도구가 레코드를 고쳐 썼다) 예전 규칙: 우리 조각과 똑같은 레코드만 우리 것이다.
    // 남의 것일 수 있는 레코드는 잃지 않는다
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "nnid").unwrap();
    put(&w.luma(MSET, "code.ips"), &ips(&[(0x100, 1), (0x101, 2), (0x500, 4)])); // 레코드 경계가 바뀌었다
    replace_nnid_frag(&w, &[(0x100, 1), (0x101, 2), (0x102, 3)]);
    let (mut tool, mut plat) = w.tool("s2");
    tool.repair(&mut plat, &Quiet).unwrap();
    let bytes = Ips::parse(&get(&w.luma(MSET, "code.ips"))).unwrap().bytes;
    assert!(bytes.contains(&(0x500, 4)), "{bytes:?}");
}

#[test]
fn damaged_or_misplaced_span_is_refused() {
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    with_nnid_span(&w);
    // span이 조각을 담지 않으면(다른 값) 패키지 손상이다. 남의 패치가 있을 때만 읽는다
    let wrong = ips(&[(0x100, 9), (0x101, 2), (0x102, 0xA0)]);
    put(&format!("{}/frags/mset/nnid.span", w.pkg), &wrong);
    let index = String::from_utf8(get(&join(&w.pkg, "index.txt"))).unwrap();
    let start = index.find("o nnid").unwrap();
    let end = start + index[start..].find('\n').unwrap() + 1;
    let fixed = format!("{}o nnid {} {}\n{}", &index[..start], wrong.len(), hex(&sha256(&wrong)), &index[end..]);
    put(&join(&w.pkg, "index.txt"), fixed.as_bytes());
    put(&w.luma(MSET, "code.ips"), &ips(&[(0x300, 7)]));
    let (mut tool, mut plat) = w.tool("s");
    let Fail::Msg(err) = enable(&mut tool, &mut plat, "nnid").unwrap_err() else { panic!("취소가 아니라 오류여야 한다") };
    assert!(err.contains("조각 범위가 조각을 담고 있지 않습니다"), "{err}");
    assert_eq!(get(&w.luma(MSET, "code.ips")), ips(&[(0x300, 7)]), "아무것도 쓰지 않는다");
}

#[test]
fn foreign_rewrite_after_enable_is_remerged_by_repair() {
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "nnid").unwrap();
    // 다른 프로젝트가 code.ips를 새로 썼다
    let foreign = ips(&[(0x900, 5)]);
    put(&w.luma(MSET, "code.ips"), &foreign);
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(status(&tool, "nnid"), Status::Partial);
    assert!(tool.state.feats[0].reason.contains("다시 병합"));
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    assert_eq!(status(&tool, "nnid"), Status::On);
    assert_eq!(Ips::parse(&get(&w.luma(MSET, "code.ips"))).unwrap().bytes, vec![(0x100, 1), (0x101, 2), (0x900, 5)]);
    assert_eq!(get(&w.luma(MSET, "code.ips.before-k3ee")), foreign);
}

#[test]
fn foreign_bytes_merged_around_ours_are_not_reported_as_a_rewrite() {
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "nnid").unwrap();
    // 다른 도구가 우리 조각을 남긴 채 자기 바이트를 더해 다시 썼다(적어 둔 해시와 다르다)
    put(&w.luma(MSET, "code.ips"), &ips(&[(0x100, 1), (0x101, 2), (0x900, 5)]));
    let (tool, _plat) = w.tool("s2");
    assert_eq!(status(&tool, "nnid"), Status::On);
    // 다른 까닭으로 덜 됐으면 그 까닭을 말한다(｢다시 병합｣이 아니다)
    std::fs::remove_file(w.luma(NNID, "romfs/a.bin")).unwrap();
    let (tool, _plat) = w.tool("s3");
    assert_eq!(status(&tool, "nnid"), Status::Partial);
    let reason = &tool.state.feats[tool.pkg.find_feature("nnid").unwrap()].reason;
    assert!(!reason.contains("다시 병합") && reason.contains("패치 파일 일부"), "{reason}");
}

#[test]
fn sysmodule_patch_lives_in_the_shared_folder() {
    let w = World::new();
    let nimbus = ips(&[(0x10, 1)]);
    let path = format!("{}/luma/sysmodules/{ACT:016X}.ips", w.sd);
    put(&path, &nimbus);
    let (mut tool, mut plat) = w.tool("s");
    assert!(tool.state.other_present[0]);
    enable(&mut tool, &mut plat, "act-language").unwrap();
    assert_eq!(status(&tool, "act-language"), Status::On);
    assert_eq!(Ips::parse(&get(&path)).unwrap().bytes, vec![(0x10, 1), (0x40, 9)]);
    assert_eq!(get(&format!("{path}.before-k3ee")), nimbus);
    assert!(util::exists(&format!("{}/luma/sysmodules/.k3ee-{ACT:016X}.json", w.sd)));
    let index = tool.pkg.find_feature("act-language").unwrap();
    tool.disable(index, &Quiet).unwrap();
    assert_eq!(get(&path), nimbus);
    assert_eq!(util::list_dir(&format!("{}/luma/sysmodules", w.sd)).unwrap().len(), 1);
}

// ── 다른 프로젝트가 패치 파일을 잠시 비켜 두는 경우(BadgeCade의 ｢프록시 없는 접속｣) ──────────────
// 그쪽의 동작(사용자 SD의 BadgeCade 설정 파일에 적힌 단계): 켤 때 act 패치를 `….ips.badgecade-original`로 옮기고 자기 레코드로
// 새 파일을 만든다. 끌 때 자기 레코드를 빼고, 파일이 비면 지운 뒤 비켜 둔 파일을 제자리로 옮긴다(비지 않으면 옮기지 않는다).

const BC_RECORDS: &[(u32, u8)] = &[(0x20, 7), (0x21, 8)];
const NIMBUS_ACT: &[(u32, u8)] = &[(0x10, 1)];

fn act_path(w: &World) -> String {
    format!("{}/luma/sysmodules/{ACT:016X}.ips", w.sd)
}

fn badgecade_on(w: &World) {
    let path = act_path(w);
    util::move_file(&path, &format!("{path}.badgecade-original")).unwrap();
    put(&path, &ips(BC_RECORDS));
}

/// 그쪽의 끄기. 원래 파일을 제자리로 옮겼으면 true.
fn badgecade_off(w: &World) -> bool {
    let path = act_path(w);
    let mut current = Ips::parse(&get(&path)).unwrap();
    current.subtract(&Ips { bytes: BC_RECORDS.to_vec() });
    if !current.is_empty() {
        put(&path, &current.serialize().unwrap());
        return false;
    }
    std::fs::remove_file(&path).unwrap();
    util::move_file(&format!("{path}.badgecade-original"), &path).unwrap();
    true
}

fn reason(tool: &Tool, id: &str) -> String {
    tool.state.feats[tool.pkg.find_feature(id).unwrap()].reason.clone()
}

#[test]
fn a_file_another_project_swapped_in_for_a_while_is_not_merged_into() {
    let w = World::new();
    put(&act_path(&w), &ips(NIMBUS_ACT));
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "act-language").unwrap();
    let merged = get(&act_path(&w));
    badgecade_on(&w);

    // 그쪽 파일이 쓰이는 동안: 손볼 곳으로 보이되 까닭을 말하고, 켜기·손보기·한꺼번에 켜기 모두 그 파일에 넣지 않는다
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(status(&tool, "act-language"), Status::Partial);
    assert!(reason(&tool, "act-language").contains("잠시 바꿔"), "{}", reason(&tool, "act-language"));
    let index = tool.pkg.find_feature("act-language").unwrap();
    assert!(!tool.markable(index));
    let logs = Logs::default();
    assert_eq!(tool.repair(&mut plat, &logs).unwrap(), 0);
    assert!(logs.0.borrow().iter().any(|l| l.starts_with("건너뜀") && l.contains("계정 언어")), "{:?}", logs.0.borrow());
    assert!(enable(&mut tool, &mut plat, "act-language").unwrap_err().text().contains("잠시 바꿔"));
    let batch = tool.plan_batch(&[index], &mut plat, &Quiet);
    assert!(batch.features.is_empty() && batch.skipped.len() == 1, "{batch:?}");
    assert_eq!(get(&act_path(&w)), ips(BC_RECORDS));

    // 그쪽이 끄면 파일이 비어 원래 파일(Nimbus와 우리 조각)이 그대로 돌아온다
    assert!(badgecade_off(&w));
    let (tool, _plat) = w.tool("s3");
    assert_eq!(status(&tool, "act-language"), Status::On);
    assert_eq!(get(&act_path(&w)), merged);
}

#[test]
fn a_swap_whose_undo_was_blocked_by_our_bytes_is_finished() {
    // 2026-12-07 실기 SD와 같은 차례: BadgeCade 파일이 쓰이는 중에(비켜 둔 파일을 모르는 예전 도구가) 우리 조각을 병합했고,
    // 그쪽이 끌 때 우리 바이트가 남아 원래 파일을 옮기지 못했다 → Nimbus의 act 패치가 빠져 있다
    let stuck_world = || {
        let w = World::new();
        put(&act_path(&w), &ips(BC_RECORDS)); // 예전 도구는 비켜 둔 파일을 보지 않았다: 그쪽 파일만 두고 병합한다
        let (mut tool, mut plat) = w.tool("s1");
        enable(&mut tool, &mut plat, "act-language").unwrap();
        put(&format!("{}.badgecade-original", act_path(&w)), &ips(&[(0x10, 1), (0x40, 9)])); // 비켜 둔 원래 파일(Nimbus + 예전에 병합한 우리 조각)
        assert!(!badgecade_off(&w));
        assert_eq!(get(&act_path(&w)), ips(FRAG_ACT)); // 우리 조각만 남았다
        w
    };

    let w = stuck_world();
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(status(&tool, "act-language"), Status::Partial);
    assert!(reason(&tool, "act-language").contains("제자리로 옮기지 못했습니다"), "{}", reason(&tool, "act-language"));
    let logs = Logs::default();
    assert_eq!(tool.repair(&mut plat, &logs).unwrap(), 0);
    assert_eq!(status(&tool, "act-language"), Status::On);
    assert_eq!(Ips::parse(&get(&act_path(&w))).unwrap().bytes, vec![(0x10, 1), (0x40, 9)]);
    assert_eq!(get(&format!("{}.before-k3ee", act_path(&w))), ips(NIMBUS_ACT));
    assert!(!util::exists(&format!("{}.badgecade-original", act_path(&w))), "그쪽이 하려던 옮기기를 마쳤다");
    let backed_up = util::walk_files(&format!("{}/k3ee/backup", w.sd)).unwrap();
    assert!(backed_up.iter().any(|(p, _)| p.ends_with(".ips.badgecade-original")), "{backed_up:?}");
    assert!(logs.0.borrow().iter().any(|l| l.starts_with("되돌림") && l.contains("badgecade-original")), "{:?}", logs.0.borrow());
    let (tool, _plat) = w.tool("s3");
    assert_eq!(status(&tool, "act-language"), Status::On);

    // 같은 상태에서 끄기: Nimbus의 패치만 남는다
    let w = stuck_world();
    let (mut tool, _plat) = w.tool("s2");
    let index = tool.pkg.find_feature("act-language").unwrap();
    tool.disable(index, &Quiet).unwrap();
    assert_eq!(get(&act_path(&w)), ips(NIMBUS_ACT));
    assert!(!util::exists(&format!("{}.badgecade-original", act_path(&w))));
    assert!(!util::exists(&format!("{}.before-k3ee", act_path(&w))));
    assert_eq!(status(&tool, "act-language"), Status::Off);

    // 비켜 둔 파일과 같은 내용이 제자리에 있으면(낡은 사본이 남은 것) 상관하지 않는다
    let w = World::new();
    put(&act_path(&w), &ips(NIMBUS_ACT));
    put(&format!("{}.badgecade-original", act_path(&w)), &ips(NIMBUS_ACT));
    let (mut tool, mut plat) = w.tool("s1");
    assert_eq!(status(&tool, "act-language"), Status::Off);
    assert!(!reason(&tool, "act-language").contains("잠시 바꿔"));
    enable(&mut tool, &mut plat, "act-language").unwrap();
    assert_eq!(status(&tool, "act-language"), Status::On);
    assert!(util::exists(&format!("{}.badgecade-original", act_path(&w))));
}

#[test]
fn disabling_while_swapped_takes_our_records_out_of_the_swapped_file() {
    // T63 5번: 그쪽이 비켜 둔 동안 끄면, 비켜 둔 원래 파일 안의 우리 조각도 뺀다(그쪽이 되돌릴 때 함께 돌아오지 않게)
    let w = World::new();
    put(&act_path(&w), &ips(NIMBUS_ACT));
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "act-language").unwrap();
    badgecade_on(&w);
    let (mut tool, _plat) = w.tool("s2");
    let index = tool.pkg.find_feature("act-language").unwrap();
    tool.disable(index, &Quiet).unwrap();
    assert_eq!(get(&act_path(&w)), ips(BC_RECORDS), "그쪽이 잠시 쓰는 파일은 그대로");
    assert_eq!(get(&format!("{}.badgecade-original", act_path(&w))), ips(NIMBUS_ACT));
    assert!(badgecade_off(&w));
    assert_eq!(get(&act_path(&w)), ips(NIMBUS_ACT));
    let (tool, _plat) = w.tool("s3");
    assert_eq!(status(&tool, "act-language"), Status::Off);
}

/// 레코드를 적힌 차례 그대로 이어 붙인 IPS(경계까지 맞춰 보려고).
fn raw_ips(records: &[(u32, &[u8])]) -> Vec<u8> {
    let mut out = b"PATCH".to_vec();
    for &(offset, data) in records {
        out.extend_from_slice(&[(offset >> 16) as u8, (offset >> 8) as u8, offset as u8, (data.len() >> 8) as u8, data.len() as u8]);
        out.extend_from_slice(data);
    }
    out.extend_from_slice(b"EOF");
    out
}

#[test]
fn foreign_records_keep_their_boundaries_after_ours() {
    // T63 3번: 맞닿은 남의 레코드 둘을 하나로 합쳐 쓰면 그쪽(BadgeCade)이 레코드 단위로 뗄 때 찾지 못한다
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    let foreign = raw_ips(&[(0x302, &[5, 6]), (0x300, &[3, 4]), (0x102, &[7])]); // 차례도 주소순이 아니다. 0x102는 우리 조각에 맞닿는다
    put(&w.luma(MSET, "code.ips"), &foreign);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "nnid").unwrap();
    let ours_then_theirs = raw_ips(&[(0x100, &[1, 2]), (0x302, &[5, 6]), (0x300, &[3, 4]), (0x102, &[7])]);
    assert_eq!(get(&w.luma(MSET, "code.ips")), ours_then_theirs);
    assert_eq!(get(&w.luma(MSET, "code.ips.before-k3ee")), foreign);

    // 그쪽이 자기 레코드 하나를 떼고(남은 것은 그대로) 다시 쓴 뒤에도 그대로 다시 맞춘다
    put(&w.luma(MSET, "code.ips"), &raw_ips(&[(0x100, &[1, 2]), (0x300, &[3, 4]), (0x102, &[7])]));
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(status(&tool, "nnid"), Status::On);
    tool.repair(&mut plat, &Quiet).unwrap();
    let nnid = tool.pkg.find_feature("nnid").unwrap();
    tool.disable(nnid, &Quiet).unwrap();
    assert_eq!(get(&w.luma(MSET, "code.ips")), raw_ips(&[(0x300, &[3, 4]), (0x102, &[7])]));
}

#[test]
fn a_foreign_patch_written_over_ours_drops_only_our_conflicting_fragment() {
    // T63 2번: 다른 프로젝트가 나중에 우리 코드 위에 레코드를 덧붙였다. 섞인 파일을 남기지 않는다:
    // 겹치는 조각(nnid)만 빼고, 그쪽 레코드는 우리 값과 우연히 같은 바이트(0x101 = 2)까지 레코드째 둔다
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "mcopy").unwrap();
    let mut appended = get(&w.luma(MSET, "code.ips"));
    appended.truncate(appended.len() - 3);
    appended.extend_from_slice(b"\x00\x01\x00\x00\x02\xEE\x02EOF");
    put(&w.luma(MSET, "code.ips"), &appended);
    let (mut tool, mut plat) = w.tool("s2");
    let logs = Logs::default();
    assert_eq!(tool.repair(&mut plat, &logs).unwrap(), 1);
    assert!(logs.0.borrow().iter().any(|l| l.starts_with("충돌") && l.contains("0x000100") && l.contains("(nnid)")), "{:?}", logs.0.borrow());
    assert_eq!(get(&w.luma(MSET, "code.ips")), raw_ips(&[(0x200, &[3]), (0x100, &[0xEE, 2])]));
    assert_ne!(status(&tool, "nnid"), Status::On);

    // 끄면 그쪽 레코드만 바이트 그대로 남는다
    tool.remove_all(&Quiet).unwrap();
    assert_eq!(get(&w.luma(MSET, "code.ips")), raw_ips(&[(0x100, &[0xEE, 2])]));
}

#[test]
fn shared_romfs_data_keeps_separate_sd_paths_on_upgrade() {
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    let (mut tool, mut plat) = w.tool("old");
    enable(&mut tool, &mut plat, "nnid").unwrap();
    let path = join(&w.pkg, "index.txt");
    let old = String::from_utf8(get(&path)).unwrap();
    let line = format!("J {} {} romfs/extra.bin", FILE_A.len(), hex(&sha256(FILE_A)));
    let upgrade = old.replace("romfs/sub/b.bin", &format!("romfs/sub/b.bin\n{line}"));
    put(&path, upgrade.as_bytes());
    let (mut tool, mut plat) = w.tool("new");
    assert_eq!(status(&tool, "nnid"), Status::Partial);
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    for name in ["romfs/a.bin", "romfs/extra.bin"] {
        assert_eq!(get(&w.luma(NNID, name)), FILE_A);
    }
    let nnid = tool.pkg.find_feature("nnid").unwrap();
    assert_eq!(tool.disable(nnid, &Quiet).unwrap(), 0);
    assert!(!util::exists(&w.luma(NNID, "romfs/extra.bin")));
    assert_eq!(get(&join(&w.pkg, "files/nnid-settings/romfs/a.bin")), FILE_A);
    // 앞선 원본이 없는 참조와 길이가 다른 참조는 색인에서 거부한다.
    for bad in [upgrade.replace("F ", "J "), upgrade.replace(&line, &format!("J 1 {} romfs/extra.bin", hex(&sha256(FILE_A))))] {
        put(&path, bad.as_bytes());
        assert!(Package::load(&w.pkg).is_err());
    }
}

#[test]
fn a_file_dropped_from_the_package_is_repaired_away() {
    // 새 묶음에서 빠진 파일(예: 배지 센터 설치본의 talkpic/intro01, T63 7번)이 SD에 남아 있으면 손볼 곳으로 보이고, 손보기가 지운다
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "nnid").unwrap();
    let index_path = join(&w.pkg, "index.txt");
    let index = String::from_utf8(get(&index_path)).unwrap();
    let dropped: String = index.lines().filter(|l| !l.ends_with(" romfs/sub/b.bin")).map(|l| format!("{l}\n")).collect();
    assert_ne!(dropped, index);
    put(&index_path, dropped.as_bytes());
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(status(&tool, "nnid"), Status::Partial);
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    assert!(!util::exists(&w.luma(NNID, "romfs/sub/b.bin")));
    assert_eq!(get(&w.luma(NNID, "romfs/a.bin")), FILE_A);
    let (tool, _plat) = w.tool("s3");
    assert_eq!(status(&tool, "nnid"), Status::On);
}

#[test]
fn hazards_block_until_moved_aside() {
    let w = World::new();
    w.title(Media::Nand, NNID, 3072);
    put(&w.luma(MSET, "code.bps"), b"x");
    put(&w.luma(MSET, "locale.txt"), b"JPN JP");
    let (mut tool, mut plat) = w.tool("20260102-030405");
    assert!(enable(&mut tool, &mut plat, "nnid").is_err());
    let index = tool.pkg.find_feature("nnid").unwrap();
    tool.clear_hazards(index, &Quiet).unwrap();
    assert!(!util::exists(&w.luma(MSET, "code.bps")));
    assert_eq!(get(&format!("{}/k3ee/backup/20260102-030405/luma/titles/{MSET:016X}/locale.txt", w.sd)), b"JPN JP");
    enable(&mut tool, &mut plat, "nnid").unwrap();
    assert_eq!(status(&tool, "nnid"), Status::On);

    // 백업 되돌리기: 켜 둔 패치가 있는 폴더는 건너뛰고, 끈 뒤에는 돌아온다
    let items = backups::list(&w.sd, &tool.pkg).unwrap();
    assert_eq!(items.len(), 1);
    assert_eq!(backups::restore_patch(&tool, &items[0], &Quiet).unwrap(), backups::Restored { copied: 0, same: 0, kept: 2 });
    tool.remove_all(&Quiet).unwrap();
    assert_eq!(backups::restore_patch(&tool, &items[0], &Quiet).unwrap(), backups::Restored { copied: 2, same: 0, kept: 0 });
    assert_eq!(get(&w.luma(MSET, "locale.txt")), b"JPN JP");
    assert_eq!(backups::restore_patch(&tool, &items[0], &Quiet).unwrap(), backups::Restored { copied: 0, same: 2, kept: 0 });
}

// ── 코드가 우리 교체 파일을 읽는 앱, 설치된 소프트가 열리는 데 필요한 언어 파일(미버스, docs/TESTING.md T65) ──
// 미버스·NNID 설정의 코드는 글꼴을 rom:에서, 배지 뽑기 센터의 코드는 KRko 문구를 읽는다(순정 romfs에 없는 파일).
// 코드만 남으면 그 앱을 열 때 멈출 수 있어 켤 때 파일을 먼저 올린다. 또 이 도구가 설치한 미버스 애플릿은 한국어 문구 파일
// 없이는 열리자마자 치명 오류가 나는데, 도구는 설치한 소프트를 지우지 않으므로 기능을 꺼도 그 파일은 소프트가 있는 동안 남긴다.

const OLV: u64 = 0x000400300000BC02;
const FRAG_OLV: &[(u32, u8)] = &[(0x50, 0x11)];
const FONT: &[u8] = b"font that the patched code loads from rom:";
const CAVE: &[u8] = b"message file the applet needs to start";
const FONT_PATH: &str = "romfs/font/Hud.bcfnt";
const CAVE_PATH: &str = "romfs/message/KR_Hangeul/cave.msbt";

fn font_world() -> World {
    let w = World::new();
    let frag = ips(FRAG_OLV);
    put(&format!("{}/frags/olv/fonts.ips", w.pkg), &frag);
    put(&format!("{}/files/olv/{FONT_PATH}", w.pkg), FONT);
    put(&format!("{}/files/olv/{CAVE_PATH}", w.pkg), CAVE);
    let mut index = String::from_utf8(get(&join(&w.pkg, "index.txt"))).unwrap();
    index = index.replacen("build test\n", &format!("build test\nT {OLV:016X} 4096 N 1000 Miiverse\n"), 1);
    index += &format!("M olv {OLV:016X} {OLV:016X} 4096 N 미버스\n");
    index += &format!("F {} {} {FONT_PATH}\n", FONT.len(), hex(&sha256(FONT)));
    index += &format!("F {} {} {CAVE_PATH}\n", CAVE.len(), hex(&sha256(CAVE)));
    index += &format!("G fonts {} {}\n", frag.len(), hex(&sha256(&frag)));
    index += &format!("f *\ng {CAVE_PATH}\nI {OLV:016X}\n");
    index += "E miiverse r 미버스\nP olv *\n";
    put(&join(&w.pkg, "index.txt"), index.as_bytes());
    w.title(Media::Nand, OLV, 4096);
    w
}

#[test]
fn files_go_in_before_the_code_that_reads_them() {
    let w = font_world();
    // 글꼴 자리를 쓸 수 없게 해 두면(폴더) 파일 올리기가 실패한다: 코드는 넣지 않는다
    util::mkdirs(&w.luma(OLV, FONT_PATH)).unwrap();
    let (mut tool, mut plat) = w.tool("s1");
    assert!(enable(&mut tool, &mut plat, "miiverse").is_err());
    assert!(!util::exists(&w.luma(OLV, "code.ips")), "파일을 다 올리지 못하면 코드를 넣지 않는다");
    util::remove_tree(&w.luma(OLV, FONT_PATH)).unwrap();
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(enable(&mut tool, &mut plat, "miiverse").unwrap(), 0);
    assert_eq!(status(&tool, "miiverse"), Status::On);
    assert_eq!(get(&w.luma(OLV, FONT_PATH)), FONT);
    assert_eq!(get(&w.luma(OLV, "code.ips")), ips(FRAG_OLV));
}

#[test]
fn code_left_without_its_files_is_reported_and_repaired() {
    let w = font_world();
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "miiverse").unwrap();
    util::remove_file(&w.luma(OLV, FONT_PATH)).unwrap();
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(status(&tool, "miiverse"), Status::Partial);
    assert_eq!(reason(&tool, "miiverse"), crate::core::feature::STARVED_TEXT);
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    assert_eq!(get(&w.luma(OLV, FONT_PATH)), FONT);
    let (tool, _plat) = w.tool("s3");
    assert_eq!(status(&tool, "miiverse"), Status::On);
}

#[test]
fn the_language_file_an_installed_applet_needs_stays_until_the_applet_is_gone() {
    let w = font_world();
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "miiverse").unwrap();
    let index = tool.pkg.find_feature("miiverse").unwrap();
    let logs = Logs::default();
    assert_eq!(tool.disable(index, &logs).unwrap(), 0);
    // 코드와 글꼴은 빠지고, 애플릿이 열리는 데 필요한 문구 파일만 남는다. 켜진 것으로 세지 않는다
    assert!(!util::exists(&w.luma(OLV, "code.ips")));
    assert!(!util::exists(&w.luma(OLV, FONT_PATH)));
    assert_eq!(get(&w.luma(OLV, CAVE_PATH)), CAVE);
    assert!(logs.0.borrow().iter().any(|l| l.starts_with("남김: olv 언어 파일 1개")), "{:?}", logs.0.borrow());
    assert_eq!(status(&tool, "miiverse"), Status::Off);
    assert_eq!(reason(&tool, "miiverse"), crate::core::feature::KEPT_TEXT);
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(status(&tool, "miiverse"), Status::Off);
    // 다시 켜고 끄기, 모두 끄기도 같다
    enable(&mut tool, &mut plat, "miiverse").unwrap();
    assert_eq!(status(&tool, "miiverse"), Status::On);
    tool.remove_all(&Quiet).unwrap();
    assert_eq!(get(&w.luma(OLV, CAVE_PATH)), CAVE);
    // 사용자가 애플릿을 지운 뒤 모두 끄기를 하면 남은 파일도 빠진다
    util::remove_tree(&format!("{}/titles/N/{OLV:016X}", w.console)).unwrap();
    let (mut tool, _plat) = w.tool("s3");
    tool.remove_all(&Quiet).unwrap();
    assert!(!util::exists(&w.luma(OLV, CAVE_PATH)));
    assert!(!util::exists(&w.luma(OLV, ".k3ee-manifest.json")));
}

#[test]
fn package_rules_for_needed_and_kept_files() {
    let sha = "00".repeat(32);
    let head = format!("k3ee-pkg 1\nbuild t\n! 1 1 1 1\nT {OLV:016X} 4096 N 1 x\nM olv {OLV:016X} {OLV:016X} 4096 N 미버스\nF 1 {sha} romfs/a\n");
    let parse = |body: &str| Package::parse("x", &format!("{head}{body}")).is_ok();
    assert!(parse(&format!("G c 1 {sha}\nf *\ng romfs/a\nI {OLV:016X}\nE m - 미버스\nP olv *\n")));
    // 올리지 않는 파일, 두 번, 코드 조각 없는 모듈의 f, romfs 진입 조각과 함께 쓴 f
    assert!(!parse("g romfs/b\n"));
    assert!(!parse("g romfs/a\ng romfs/a\n"));
    assert!(!parse("f *\n"));
    assert!(!parse(&format!("G c 1 {sha}\nr c\nf *\n")));
    // 남겨 두는 파일이 있는 모듈만으로 된 기능(켜짐을 정할 코드 조각이 없다)
    assert!(!parse("g romfs/a\nE m - 미버스\nP olv -\n"));
    // span(o 줄): 앞의 G 줄 조각에만, 조각마다 하나, 크기 0은 안 된다
    assert!(parse(&format!("G c 1 {sha}\no c 4 {sha}\n")));
    assert!(!parse(&format!("G c 1 {sha}\no d 4 {sha}\n")));
    assert!(!parse(&format!("G c 1 {sha}\no c 4 {sha}\no c 4 {sha}\n")));
    assert!(!parse(&format!("G c 1 {sha}\no c 0 {sha}\n")));
    assert!(!parse(&format!("o c 4 {sha}\n")));
}

// ── 코드 패치를 code.bps로 따로 두는 모듈(배지 뽑기 센터, docs/TESTING.md T65) ──────────────
// BadgeCade는 배지 뽑기 센터의 code.ips를 통째로 바꾸거나 끄거나 비켜 둔다. Luma는 code.bps → code.ips를 모두 걸므로
// 우리 코드를 code.bps에 두면 그쪽이 무엇을 해도 빠지지 않는다. 다만 Luma는 BPS 원본의 CRC가 다르면 로더를 멈추므로
// 설치된 코드를 확인했을 때만 넣는다.

const BADGE_UPDATE: u64 = 0x0004000E00153500;
const FRAG_BADGE: &[(u32, u8)] = &[(0x30, 0xAA), (0x31, 0xBB)];
/// 도구는 code.bps의 내용을 해석하지 않는다(해시만 본다). Luma가 받는 꼴은 tests/test_bps.py가 본다
const BADGE_BPS: &[u8] = b"BPS1 opaque test patch";
/// 원본 코드(압축을 푼 것)와 본체 FS가 주는 압축된 .code
const CODE_PLAIN: &[u8] = include_bytes!("../testdata/blz-plain.bin");
const CODE_PACKED: &[u8] = include_bytes!("../testdata/blz-sample.bin");

fn badge_world(installed_code: &[u8]) -> World {
    let w = World::new();
    let frag = ips(FRAG_BADGE);
    put(&format!("{}/frags/badge/all.ips", w.pkg), &frag);
    put(&format!("{}/frags/badge/code.bps", w.pkg), BADGE_BPS);
    put(&format!("{}/files/badge/romfs/k.bin", w.pkg), FILE_A);
    let mut index = String::from_utf8(get(&join(&w.pkg, "index.txt"))).unwrap();
    index += &format!("M badge {BADGE:016X} {BADGE_UPDATE:016X} 5136 S 배지 뽑기 센터\n");
    index += &format!("F {} {} romfs/k.bin\n", FILE_A.len(), hex(&sha256(FILE_A)));
    index += &format!("G all {} {}\n", frag.len(), hex(&sha256(&frag)));
    index += &format!("b {} {} {} {}\n", BADGE_BPS.len(), hex(&sha256(BADGE_BPS)), CODE_PLAIN.len(), hex(&sha256(CODE_PLAIN)));
    index += "E badge - 배지 뽑기 센터\nP badge *\n";
    put(&join(&w.pkg, "index.txt"), index.as_bytes());
    w.title(Media::Sd, BADGE_UPDATE, 5136);
    w.installed_code(installed_code);
    w
}

impl World {
    fn installed_code(&self, code: &[u8]) {
        put(&format!("{}/titles/S/{BADGE_UPDATE:016X}/exefs/.code", self.console), code);
    }

    fn manifest(&self, tid: u64) -> String {
        String::from_utf8(get(&self.luma(tid, ".k3ee-manifest.json"))).unwrap()
    }
}

fn other_code() -> Vec<u8> {
    let mut code = CODE_PLAIN.to_vec();
    code[0x40] ^= 1;
    code
}

#[test]
fn badge_code_goes_into_its_own_bps_when_the_installed_code_matches() {
    // 본체 FS처럼 압축된 .code를 준다
    let w = badge_world(CODE_PACKED);
    let (mut tool, mut plat) = w.tool("s1");
    assert_eq!(enable(&mut tool, &mut plat, "badge").unwrap(), 0);
    assert_eq!(status(&tool, "badge"), Status::On);
    assert_eq!(get(&w.luma(BADGE, "code.bps")), BADGE_BPS);
    assert!(!util::exists(&w.luma(BADGE, "code.ips")));
    assert_eq!(get(&w.luma(BADGE, "romfs/k.bin")), FILE_A);
    assert!(w.manifest(BADGE).contains("\"code.bps\""), "{}", w.manifest(BADGE));
    // 우리 code.bps는 위험 파일로 세지 않는다. 빠른 확인·깊은 확인 모두 켜진 상태
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!((status(&tool, "badge"), tool.state.feats[tool.pkg.find_feature("badge").unwrap()].hazards), (Status::On, 0));
    tool.scan(&mut plat, true, &Quiet).unwrap();
    assert_eq!(status(&tool, "badge"), Status::On);

    // BadgeCade가 code.ips를 통째로 쓰고, 이어 그것을 비켜 두고 잠시 자기 파일을 써도 우리 코드는 그대로다
    let theirs = ips(&[(0x400, 1), (0x401, 2)]);
    put(&w.luma(BADGE, "code.ips"), &theirs);
    let (mut tool, mut plat) = w.tool("s3");
    assert_eq!(status(&tool, "badge"), Status::On);
    util::move_file(&w.luma(BADGE, "code.ips"), &w.luma(BADGE, "code.ips.badgecade-original")).unwrap();
    put(&w.luma(BADGE, "code.ips"), &ips(&[(0x500, 3)]));
    tool.scan(&mut plat, true, &Quiet).unwrap();
    assert_eq!(status(&tool, "badge"), Status::On);
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    assert_eq!(get(&w.luma(BADGE, "code.ips")), ips(&[(0x500, 3)]), "그쪽 파일은 건드리지 않는다");
    assert_eq!(get(&w.luma(BADGE, "code.ips.badgecade-original")), theirs);

    // 끄면 우리 code.bps만 빠지고 그쪽 파일은 바이트 그대로
    let index = tool.pkg.find_feature("badge").unwrap();
    assert_eq!(tool.disable(index, &Quiet).unwrap(), 0);
    assert_eq!(status(&tool, "badge"), Status::Off);
    assert!(!util::exists(&w.luma(BADGE, "code.bps")));
    assert!(!util::exists(&w.luma(BADGE, "romfs/k.bin")));
    assert_eq!(get(&w.luma(BADGE, "code.ips")), ips(&[(0x500, 3)]));
    assert_eq!(get(&w.luma(BADGE, "code.ips.badgecade-original")), theirs);
}

#[test]
fn luma_older_than_10_1_gets_the_ips() {
    // code.bps를 읽지 않는 Luma: 코드가 같아도 code.ips로 넣고, 깊은 점검이 옮기라고 하지 않는다
    let w = badge_world(CODE_PACKED);
    let mut plat = FakePlat::new(&w.console);
    home::settle(&w.sd, &crate::host::home_tag(&w.console)).unwrap();
    let mut env = Env::new(&w.sd, "s");
    env.bps_ok = false;
    let mut tool = Tool::new(env, Package::load(&w.pkg).unwrap(), true, true);
    tool.scan(&mut plat, false, &Quiet).unwrap();
    let logs = Logs::default();
    let index = tool.pkg.find_feature("badge").unwrap();
    assert_eq!(tool.enable(index, &mut plat, &logs).unwrap(), 0);
    assert!(!util::exists(&w.luma(BADGE, "code.bps")));
    assert_eq!(get(&w.luma(BADGE, "code.ips")), ips(FRAG_BADGE));
    assert!(logs.0.borrow().iter().any(|l| l.contains("v10.1~v13.5")), "{:?}", logs.0.borrow());
    tool.scan(&mut plat, true, &Quiet).unwrap();
    assert_eq!(status(&tool, "badge"), Status::On);
}

#[test]
fn bps_is_used_only_on_luma_releases_whose_loader_was_checked() {
    use crate::core::luma_bps_ok;
    assert!(!luma_bps_ok(Some((10, 0))));
    assert!(luma_bps_ok(Some((10, 1))) && luma_bps_ok(Some((13, 0))) && luma_bps_ok(Some((13, 5))));
    assert!(!luma_bps_ok(Some((13, 6))) && !luma_bps_ok(Some((14, 0))));
    assert!(!luma_bps_ok(None), "Luma를 알아보지 못하면(에뮬레이터: SD에서 code.ips만 읽는다) 쓰지 않는다");

    // code.bps를 넣은 뒤 Luma를 확인하지 않은 새 판으로 올렸다: 손볼 곳으로 알리고, 손보기가 code.ips로 옮긴다
    let w = badge_world(CODE_PACKED);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "badge").unwrap();
    assert_eq!(get(&w.luma(BADGE, "code.bps")), BADGE_BPS);
    let mut env = Env::new(&w.sd, "s2");
    env.bps_ok = false;
    let mut tool = Tool::new(env, Package::load(&w.pkg).unwrap(), true, true);
    tool.scan(&mut plat, false, &Quiet).unwrap();
    assert_eq!(status(&tool, "badge"), Status::Partial);
    assert_eq!(reason(&tool, "badge"), crate::core::feature::LUMA_BPS_TEXT);
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    assert!(!util::exists(&w.luma(BADGE, "code.bps")));
    assert_eq!(get(&w.luma(BADGE, "code.ips")), ips(FRAG_BADGE));
    assert_eq!(get(&w.luma(BADGE, "romfs/k.bin")), FILE_A);
    tool.scan(&mut plat, true, &Quiet).unwrap();
    assert_eq!(status(&tool, "badge"), Status::On);
}

#[test]
fn uncompressed_code_from_the_emulator_is_accepted() {
    let w = badge_world(CODE_PLAIN);
    let (mut tool, mut plat) = w.tool("s");
    enable(&mut tool, &mut plat, "badge").unwrap();
    assert_eq!(get(&w.luma(BADGE, "code.bps")), BADGE_BPS);
}

#[test]
fn unreadable_installed_code_gets_the_ips_and_never_the_bps() {
    // 읽지 못함(본체 FS가 거절) 또는 순정 크기도 아니고 풀리지도 않음: 판단할 수 없으니 예전처럼 code.ips로 넣는다
    for broken in ["no-exefs", "garbage"] {
        let w = badge_world(if broken == "garbage" { b"not a code section" } else { CODE_PACKED });
        if broken == "no-exefs" {
            put(&join(&w.console, "no-exefs"), b"1");
        }
        let (mut tool, mut plat) = w.tool("s");
        let logs = Logs::default();
        let index = tool.pkg.find_feature("badge").unwrap();
        assert_eq!(tool.enable(index, &mut plat, &logs).unwrap(), 0);
        assert_eq!(status(&tool, "badge"), Status::On, "{broken}");
        assert!(!util::exists(&w.luma(BADGE, "code.bps")), "{broken}");
        assert_eq!(get(&w.luma(BADGE, "code.ips")), ips(FRAG_BADGE));
        assert!(logs.0.borrow().iter().any(|l| l.contains("읽지 못해(확인하지 못함) code.ips로 넣습니다")), "{:?}", logs.0.borrow());
        // 깊은 점검: code.ips 꼴이 맞는 꼴이다(옮기라고 하지 않는다)
        tool.scan(&mut plat, true, &Quiet).unwrap();
        assert_eq!(status(&tool, "badge"), Status::On, "{broken}");
    }
}

#[test]
fn installed_code_that_differs_from_stock_blocks_the_code_patch() {
    // 같은 버전 번호의 고친 앱(예: 예전에 직접 만든 업데이트 CIA): 읽고 풀었는데 순정과 다르다. 아무것도 넣지 않는다(T66 5번 → T68)
    let w = badge_world(&other_code());
    let (mut tool, mut plat) = w.tool("s");
    let index = tool.pkg.find_feature("badge").unwrap();
    let error = tool.enable(index, &mut plat, &Quiet).unwrap_err();
    assert!(error.text().contains(crate::core::feature::FOREIGN_CODE_TEXT), "{}", error.text());
    assert!(!util::exists(&w.luma(BADGE, "code.bps")));
    assert!(!util::exists(&w.luma(BADGE, "code.ips")));
    assert!(!util::exists(&w.luma(BADGE, "romfs/k.bin")), "파일도 올리지 않는다");
    assert_eq!(status(&tool, "badge"), Status::Blocked);
    assert_eq!(reason(&tool, "badge"), crate::core::feature::FOREIGN_CODE_TEXT);
    assert!(!tool.state.feats[index].prepare);
    // 한꺼번에 켜기·손보기도 건너뛴다
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    assert!(!util::exists(&w.luma(BADGE, "code.ips")));
    // 순정판을 다시 설치하면 켜진다
    w.installed_code(CODE_PACKED);
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(enable(&mut tool, &mut plat, "badge").unwrap(), 0);
    assert_eq!(get(&w.luma(BADGE, "code.bps")), BADGE_BPS);
}

#[test]
fn bps_over_code_that_changed_later_is_found_and_must_be_turned_off() {
    let w = badge_world(CODE_PACKED);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "badge").unwrap();
    // 같은 번호의 다른 업데이트(예: 다시 만든 CIA)로 바뀌었다: 빠른 확인으로는 모르고, 깊은 점검이 찾는다.
    // 고친 판 위의 코드 패치는 어느 꼴이든 맞지 않으므로 ｢못 씀(꺼야 함)｣으로 알리고 손보기는 건드리지 않는다
    w.installed_code(&other_code());
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(status(&tool, "badge"), Status::On);
    tool.scan(&mut plat, true, &Quiet).unwrap();
    let index = tool.pkg.find_feature("badge").unwrap();
    assert_eq!((status(&tool, "badge"), tool.state.feats[index].enabled), (Status::Blocked, true));
    assert_eq!(reason(&tool, "badge"), crate::core::feature::FOREIGN_CODE_TEXT);
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    assert_eq!(get(&w.luma(BADGE, "code.bps")), BADGE_BPS, "손보기는 고친 판 위에서 꼴을 바꾸지 않는다");
    tool.disable(index, &Quiet).unwrap();
    assert!(!util::exists(&w.luma(BADGE, "code.bps")));
    assert!(!util::exists(&w.luma(BADGE, "code.ips")));

    // code.bps가 든 뒤 코드를 읽지 못하게 됐다: 예전처럼 손볼 곳으로 알리고 손보기가 code.ips로 옮긴다
    let w = badge_world(CODE_PACKED);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "badge").unwrap();
    put(&join(&w.console, "no-exefs"), b"1");
    let (mut tool, mut plat) = w.tool("s2");
    tool.scan(&mut plat, true, &Quiet).unwrap();
    assert_eq!(status(&tool, "badge"), Status::Partial);
    assert_eq!(reason(&tool, "badge"), crate::core::feature::BPS_MISMATCH_TEXT);
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    assert!(!util::exists(&w.luma(BADGE, "code.bps")));
    assert_eq!(get(&w.luma(BADGE, "code.ips")), ips(FRAG_BADGE));
    assert_eq!(status(&tool, "badge"), Status::On);
    assert!(!w.manifest(BADGE).contains("\"code.bps\""));
}

#[test]
fn code_put_in_code_ips_earlier_is_moved_to_the_bps_by_repair() {
    // 예전 도구(또는 코드를 확인하지 못한 때)가 다른 프로젝트의 code.ips와 병합해 둔 상태
    let w = badge_world(CODE_PACKED);
    let no_exefs = join(&w.console, "no-exefs");
    put(&no_exefs, b"1");
    let theirs = b"PATCH\x00\x04\x00\x00\x00\x00\x02\x77EOF".to_vec();
    put(&w.luma(BADGE, "code.ips"), &theirs);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "badge").unwrap();
    assert_eq!(get(&w.luma(BADGE, "code.ips.before-k3ee")), theirs);
    // 코드를 확인할 수 있게 됐다: 깊은 점검이 옮길 수 있다고 알리고 손보기가 옮긴다
    util::remove_file(&no_exefs).unwrap();
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(status(&tool, "badge"), Status::On);
    let logs = Logs::default();
    assert_eq!(tool.repair(&mut plat, &logs).unwrap(), 0);
    assert_eq!(status(&tool, "badge"), Status::On);
    assert_eq!(get(&w.luma(BADGE, "code.bps")), BADGE_BPS);
    assert_eq!(get(&w.luma(BADGE, "code.ips")), theirs, "그쪽 파일을 바이트 그대로 되돌린다");
    assert!(!util::exists(&w.luma(BADGE, "code.ips.before-k3ee")));
    // 손보기 전 깊은 점검의 안내
    put(&no_exefs, b"1");
    let (mut tool, mut plat) = w.tool("s3");
    tool.disable(tool.pkg.find_feature("badge").unwrap(), &Quiet).unwrap();
    enable(&mut tool, &mut plat, "badge").unwrap();
    util::remove_file(&no_exefs).unwrap();
    tool.scan(&mut plat, true, &Quiet).unwrap();
    assert_eq!((status(&tool, "badge"), reason(&tool, "badge")), (Status::Partial, crate::core::feature::BPS_MOVE_TEXT.to_string()));
}

#[test]
fn a_foreign_patch_on_our_bytes_or_a_foreign_bps_keeps_our_bps_out() {
    // 그쪽 code.ips가 우리 조각과 같은 자리를 다르게 고친다: code.bps를 넣으면 Luma가 그 뒤에 그쪽 IPS를 걸어 섞인다
    let w = badge_world(CODE_PACKED);
    let theirs = ips(&[(0x31, 0xEE)]);
    put(&w.luma(BADGE, "code.ips"), &theirs);
    let (mut tool, mut plat) = w.tool("s1");
    assert_eq!(enable(&mut tool, &mut plat, "badge").unwrap(), 1);
    assert!(!util::exists(&w.luma(BADGE, "code.bps")));
    assert_eq!(get(&w.luma(BADGE, "code.ips")), theirs);
    assert_ne!(status(&tool, "badge"), Status::On);

    // 다른 프로젝트의 code.bps는 위험 파일이다(Luma는 하나만 읽는다): 치운 뒤에 우리 것을 넣는다
    let w = badge_world(CODE_PACKED);
    put(&w.luma(BADGE, "code.bps"), b"BPS1 someone else");
    let (mut tool, mut plat) = w.tool("20260103-000000");
    assert!(enable(&mut tool, &mut plat, "badge").is_err());
    let index = tool.pkg.find_feature("badge").unwrap();
    tool.clear_hazards(index, &Quiet).unwrap();
    assert_eq!(get(&format!("{}/k3ee/backup/20260103-000000/luma/titles/{BADGE:016X}/code.bps", w.sd)), b"BPS1 someone else");
    enable(&mut tool, &mut plat, "badge").unwrap();
    assert_eq!(get(&w.luma(BADGE, "code.bps")), BADGE_BPS);
    // 위험 파일 치우기는 우리 code.bps를 옮기지 않는다
    let module = tool.pkg.find_module("badge").unwrap();
    crate::core::luma::clear_hazards(&tool.env, &tool.pkg.modules[module], &Quiet).unwrap();
    assert_eq!(get(&w.luma(BADGE, "code.bps")), BADGE_BPS);
}

#[test]
fn a_bps_left_over_another_version_is_reported_and_removed_by_disabling() {
    let w = badge_world(CODE_PACKED);
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "badge").unwrap();
    w.title(Media::Sd, BADGE_UPDATE, 5120);
    let (mut tool, _plat) = w.tool("s2");
    assert_eq!(status(&tool, "badge"), Status::Blocked);
    assert!(reason(&tool, "badge").ends_with(crate::core::feature::BPS_STRANDED_TEXT), "{}", reason(&tool, "badge"));
    tool.disable(tool.pkg.find_feature("badge").unwrap(), &Quiet).unwrap();
    assert!(!util::exists(&w.luma(BADGE, "code.bps")));
}

#[test]
fn plugins_on_patched_apps_are_found_by_the_quick_scan() {
    let w = World::new();
    let (tool, _) = w.tool("s1");
    assert!(tool.state.plugins.iter().all(Option::is_none));
    // 모든 앱 대상의 default.3gx: 시스템 앱(본체 설정·NNID 설정)에는 걸리고 시스템 모듈(act)에는 걸리지 않는다
    let mut head = vec![0u8; 0x9C];
    head[..8].copy_from_slice(b"3GX$0003");
    put(&format!("{}/luma/plugins/default.3gx", w.sd), &head);
    let (tool, _) = w.tool("s2");
    let at = |name: &str| tool.state.plugins[tool.pkg.find_module(name).unwrap()].clone();
    assert_eq!(at("mset").as_deref(), Some("luma/plugins/default.3gx"));
    assert_eq!(at("nnid-settings").as_deref(), Some("luma/plugins/default.3gx"));
    assert_eq!(at("act"), None);
}

#[test]
fn bps_lines_are_only_for_app_updates() {
    let base = "k3ee-pkg 1\nbuild t\n! 1 1 1 1\n";
    let pin = format!("b 4 {} 16 {}\n", "0".repeat(64), "1".repeat(64));
    let ok = format!("{base}M a 0004000000153500 0004000E00153500 1 S A\nG all 1 {}\n{pin}", "2".repeat(64));
    assert!(Package::parse("/x", &ok).unwrap().modules[0].bps.is_some());
    for bad in [
        format!("{base}M a 0004001000027000 0004001000027000 1 N A\nG all 1 {}\n{pin}", "2".repeat(64)), // 시스템 앱
        format!("{base}M a 0004000000153500 0004000000153500 1 S A\nG all 1 {}\n{pin}", "2".repeat(64)), // 본편이 대상
        format!("{base}M a 0004000000153500 0004000E00153500 1 S A\n{pin}"),                             // 조각 없음
        format!("{base}M a 0004000000153500 0004000E00153500 1 S A\nG all 1 {}\nr all\n{pin}", "2".repeat(64)), // romfs 조각
    ] {
        assert!(Package::parse("/x", &bad).is_err(), "{bad}");
    }
}

// ── 순정 코드 값(`d` 줄)과 실기 점검 보고서(docs/TESTING.md T68) ──────────────────────────────

/// code.bps 없이 code.ips만 쓰는 SD 앱(예: 설치한 해외판 앱)에 순정 코드 값만 있는 패키지
fn pinned_app_world(installed_code: &[u8]) -> World {
    let w = World::new();
    let frag = ips(FRAG_BADGE);
    put(&format!("{}/frags/app/all.ips", w.pkg), &frag);
    put(&format!("{}/files/app/romfs/k.bin", w.pkg), FILE_A);
    let mut index = String::from_utf8(get(&join(&w.pkg, "index.txt"))).unwrap();
    index += &format!("M app {BADGE:016X} {BADGE_UPDATE:016X} 5136 S 앱\nv 5120\n");
    index += &format!("d 5136 {} {}\n", CODE_PLAIN.len(), hex(&sha256(CODE_PLAIN)));
    index += &format!("F {} {} romfs/k.bin\n", FILE_A.len(), hex(&sha256(FILE_A)));
    index += &format!("G all {} {}\n", frag.len(), hex(&sha256(&frag)));
    index += "E app - 앱\nP app *\n";
    put(&join(&w.pkg, "index.txt"), index.as_bytes());
    w.title(Media::Sd, BADGE_UPDATE, 5136);
    w.installed_code(installed_code);
    w
}

#[test]
fn stock_code_pins_guard_code_ips_apps_too() {
    // 순정이면 code.ips로 켠다(code.bps를 낼 수 없는 모듈)
    let w = pinned_app_world(CODE_PACKED);
    let (mut tool, mut plat) = w.tool("s1");
    assert_eq!(enable(&mut tool, &mut plat, "app").unwrap(), 0);
    assert_eq!(get(&w.luma(BADGE, "code.ips")), ips(FRAG_BADGE));
    tool.scan(&mut plat, true, &Quiet).unwrap();
    assert_eq!(status(&tool, "app"), Status::On, "깊은 점검: code.bps가 없는 모듈은 옮기라고 하지 않는다");
    // 고친 판이면 막는다
    let w = pinned_app_world(&other_code());
    let (mut tool, mut plat) = w.tool("s1");
    assert!(enable(&mut tool, &mut plat, "app").is_err());
    assert!(!util::exists(&w.luma(BADGE, "code.ips")));
    // 읽지 못하면 예전처럼 켠다
    put(&join(&w.console, "no-exefs"), b"1");
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(enable(&mut tool, &mut plat, "app").unwrap(), 0);
    assert_eq!(status(&tool, "app"), Status::On);
    // 값이 없는 버전(v5120)은 견주지 않는다
    let w = pinned_app_world(&other_code());
    w.title(Media::Sd, BADGE_UPDATE, 5120);
    let (mut tool, mut plat) = w.tool("s1");
    assert_eq!(enable(&mut tool, &mut plat, "app").unwrap(), 0);
}

#[test]
fn stock_code_pin_lines_follow_the_rules() {
    let sha = "2".repeat(64);
    let base = format!("k3ee-pkg 1\nbuild t\n! 1 1 1 1\nM a 0004000000153500 0004000E00153500 1 S A\nv 7\nG all 1 {sha}\n");
    let parse = |body: &str| Package::parse("/x", &format!("{base}{body}"));
    let m = parse(&format!("d 1 16 {sha}\nd 7 32 {}\n", "3".repeat(64))).unwrap().modules[0].clone();
    assert_eq!(m.code_pin(1).map(|p| p.0), Some(16));
    assert_eq!(m.code_pin(7).map(|p| p.0), Some(32));
    assert!(m.code_pin(2).is_none());
    assert!(parse(&format!("d 2 16 {sha}\n")).is_err(), "받아들이지 않는 버전");
    assert!(parse(&format!("d 1 16 {sha}\nd 1 16 {sha}\n")).is_err(), "같은 버전 두 번");
    assert!(parse(&format!("d 1 0 {sha}\n")).is_err(), "크기 0");
    assert!(parse(&format!("d 1 16 {sha}\n")).is_ok());
    // code.bps의 원본은 대상 버전의 값과 같아야 한다
    let bps = |code: &str| format!("b 4 {} 16 {code}\n", "0".repeat(64));
    assert!(parse(&format!("d 1 16 {sha}\n{}", bps(&sha))).is_ok());
    assert!(parse(&format!("d 1 16 {sha}\n{}", bps(&"4".repeat(64)))).is_err());
    // `d` 줄 없이 code.bps만 있으면 그 원본이 대상 버전의 값이다
    let m = parse(&bps(&sha)).unwrap().modules[0].clone();
    assert_eq!(m.code_pin(1).map(|p| p.0), Some(16));
    assert!(m.code_pin(7).is_none());
    // 본체 저장 메모리의 시스템 타이틀은 켤 때 코드를 읽지 않는다(바뀌지 않는다. 보고서만 읽는다)
    let nand = format!("k3ee-pkg 1\nbuild t\n! 1 1 1 1\nM s 0004001000027000 0004001000027000 1 N S\nd 1 16 {sha}\nG all 1 {sha}\n");
    let m = Package::parse("/x", &nand).unwrap().modules[0].clone();
    assert!(!crate::core::feature::checks_code(&m));
    assert!(crate::core::feature::checks_code(&parse(&format!("d 1 16 {sha}\n")).unwrap().modules[0]));
}

#[test]
fn selftest_report_reads_only_and_says_what_it_saw() {
    let report_of = |w: &World| -> (String, crate::core::selftest::Summary) {
        let (tool, mut plat) = w.tool("s");
        let (path, sum) = crate::core::selftest::run(&w.sd, &tool.pkg, &mut plat, &["기종: 시험".to_string()], "20260102-030405", false, &Quiet).unwrap();
        assert!(path.ends_with("k3ee/selftest-20260102-030405.txt"), "{path}");
        assert!(!util::is_dir(&format!("{}/luma/titles/{BADGE:016X}", w.sd)), "luma 폴더를 건드리지 않는다");
        (String::from_utf8(get(&path)).unwrap(), sum)
    };
    // 본체처럼 압축된 코드: 풀어서 순정과 같다
    let w = badge_world(CODE_PACKED);
    put(&format!("{}/titles/S/{BADGE_UPDATE:016X}/romfs/0.bin", w.console), &[0x28, 0, 0, 0, 0, 0, 0, 0]);
    let (text, sum) = report_of(&w);
    assert!(text.contains("act IPS 없음 / 원본 보관 없음 / lang 미확인"), "{text}");
    put(&act_path(&w), &ips(NIMBUS_ACT));
    badgecade_on(&w);
    let (swapped, _) = report_of(&w);
    assert!(swapped.contains("act IPS 있음 / 원본 보관 임시 교체 중 / lang 미확인"), "{swapped}");
    assert_eq!(get(&act_path(&w)), ips(BC_RECORDS));
    assert_eq!(get(&format!("{}.badgecade-original", act_path(&w))), ips(NIMBUS_ACT));
    assert!(text.contains(&format!("badge {BADGE_UPDATE:016X}(SD) v5136 순정과 같음 읽음 {} 압축 예 푼 크기 {}", CODE_PACKED.len(), CODE_PLAIN.len())), "{text}");
    assert!(text.contains(&format!("{BADGE_UPDATE:016X}(SD) 열림(레벨 3 머리 맞음)")), "{text}");
    assert!(text.contains("[티켓]") && text.contains("[SD 읽기]") && text.contains("기종: 시험"), "{text}");
    assert_eq!((sum.codes_same, sum.codes_differ, sum.codes_unreadable, sum.romfs_ok), (1, 0, 0, 1));
    // 고친 판, 읽지 못함
    let w = badge_world(&other_code());
    let (text, sum) = report_of(&w);
    assert!(text.contains("순정과 다름(고친 판) 읽음") && text.contains("압축 아니오"), "{text}");
    assert_eq!(sum.codes_differ, 1);
    put(&join(&w.console, "no-exefs"), b"1");
    let (text, sum) = report_of(&w);
    assert!(text.contains("읽지 못함 읽음 0") && text.contains("오류: 설치된 타이틀"), "{text}");
    assert!(text.contains(&format!("{BADGE_UPDATE:016X}(SD) 열지 못함")), "{text}");
    // 시험 세계의 다른 설치 타이틀도 RomFS가 없어 실패로 센다
    assert!(sum.codes_unreadable == 1 && sum.romfs_failed >= 1, "{sum:?}");
    // 본체 저장 메모리의 시스템 앱은 실기 FS가 RomFS를 내주지 않는다(D9004676, T68 실기 보고서): 실패로 세지 않고 예상된 것이라 적는다
    w.title(Media::Nand, MSET, 7168);
    let (text, sum) = report_of(&w);
    assert!(text.contains(&format!("{MSET:016X}(NAND) 열지 못함(실기에서 예상됨")), "{text}");
    assert!(sum.romfs_refused >= 1 && sum.text().contains("원래 안 열림"), "{sum:?}");
    assert!(!text.contains(&format!("{BADGE_UPDATE:016X}(SD) 열지 못함(실기에서 예상됨")), "SD 타이틀이 안 열리면 실패다");
}

#[test]
fn version_and_model_gates() {
    let w = World::new();
    let (tool, _) = w.tool("s");
    let nnid = &tool.state.feats[0];
    assert_eq!((nnid.status, nnid.prepare), (Status::Blocked, true)); // NNID 설정이 없다: 설치하면 된다
    assert_eq!(tool.missing(&tool.closure(1)).iter().map(|w| w.tid).collect::<Vec<_>>(), vec![NNID]);

    w.title(Media::Nand, MSET, 7000); // 본체 타이틀의 버전이 다르다: 이 도구로는 맞출 수 없다
    let (tool, _) = w.tool("s");
    assert_eq!((tool.state.feats[0].status, tool.state.feats[0].prepare), (Status::Blocked, false));
    assert!(tool.state.feats[0].reason.contains("v7000"), "{}", tool.state.feats[0].reason);

    w.title(Media::Nand, MSET, 7169); // 받아들이는 다른 버전
    w.title(Media::Nand, NNID, 3072);
    let mut plat = FakePlat::new(&w.console);
    let mut tool = Tool::new(Env::new(&w.sd, "s"), Package::load(&w.pkg).unwrap(), true, false);
    tool.scan(&mut plat, false, &Quiet).unwrap();
    assert_eq!(status(&tool, "nnid"), Status::Off);
    assert_eq!(status(&tool, "mcopy"), Status::Blocked); // New 3DS 전용
    assert!(tool.state.feats[1].reason.contains("New 3DS"));
}

fn plain_cia(tid: u64, version: u16, contents: &[(u16, Vec<u8>)]) -> Vec<u8> {
    cia::build_plain(tid, version, contents)
}

#[test]
fn user_cia_is_found_by_content_and_installed() {
    let w = World::new();
    let good = plain_cia(NNID, 3072, &[(0, b"nnid settings app".to_vec())]);
    put(&format!("{}/cias/아무 이름.cia", w.sd), &good);
    put(&format!("{}/cias/old/other.CIA", w.sd), &plain_cia(NNID, 2048, &[(0, b"old".to_vec())]));
    put(&format!("{}/cias/not-a-cia.cia", w.sd), b"hello");
    put(&format!("{}/cias/한글.txt한글", w.sd), b"ignore");
    put(&format!("{}/cias/k3ee-resources/자료.CIA", w.sd), &good);
    let (mut tool, mut plat) = w.tool("s");
    let wants = tool.missing(&tool.closure(0));
    let (found, missing) = tool.plan_titles(&wants, &Quiet);
    assert!(missing.is_empty());
    assert_eq!((found.len(), found[0].1.version), (1, 3072));
    assert_eq!(tool.state.cias.as_ref().unwrap().len(), 2);
    tool.install_titles(&found, &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Nand, NNID), Some(3072));
    assert_eq!(status(&tool, "nnid"), Status::Off);
    enable(&mut tool, &mut plat, "nnid").unwrap();
    assert_eq!(status(&tool, "nnid"), Status::On);
}

#[test]
fn prepared_cia_checks_size_before_install_and_hash_before_finish() {
    for truncate in [true, false] {
        let w = World::new();
        let path = format!("{}/tested.cia", w.sd);
        let mut data = plain_cia(UPDATE, 14464, &[(0, vec![7u8; 5000])]);
        put(&path, &data);
        let info = cia::probe(&path).unwrap();
        let prepared = cia::Prepared::open(info, sha256(&data), &Quiet).unwrap();
        if truncate { data.pop(); } else { *data.last_mut().unwrap() ^= 1; }
        std::fs::write(&path, data).unwrap();
        let mut plat = FakePlat::new(&w.console);
        let target = cia::InstallTarget { media: Media::Sd, previous: None };
        let err = prepared.install(&mut plat, &w.sd, target, &Quiet).unwrap_err();
        assert!(err.text().contains(if truncate { "다시 읽을" } else { "검사 때와" }), "{}", err.text());
        assert_eq!(plat.title_version(Media::Sd, UPDATE), None);
    }
}

#[test]
fn damaged_cia_is_rejected_before_the_installed_title_is_touched() {
    let w = World::new();
    w.title(Media::Sd, UPDATE, 9216);
    let mut data = plain_cia(UPDATE, 14464, &[(0, vec![7u8; 5000]), (3, vec![8u8; 300])]);
    let at = data.len() - 100;
    data[at] ^= 1;
    let path = format!("{}/bad.cia", w.sd);
    put(&path, &data);
    let mut plat = FakePlat::new(&w.console);
    let info = cia::probe(&path).unwrap();
    assert_eq!((info.tid, info.version, info.chunks.len(), info.encrypted), (UPDATE, 14464, 2, false));
    let target = cia::InstallTarget { media: Media::Sd, previous: Some(9216) };
    let failed = cia::install_file(&mut plat, &w.sd, &info, target, None, None, &Quiet).unwrap_err();
    assert!(failed.text().contains("콘텐츠 3"), "{}", failed.text());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    // 잘린 파일은 CIA로 치지 않는다
    put(&path, &data[..data.len() - 1]);
    assert!(cia::probe(&path).is_err());
}

#[test]
fn ordinary_cia_install_preserves_existing_or_unconfirmed_titles() {
    let w = World::new();
    let path = format!("{}/cias/update.cia", w.sd);
    put(&path, &plain_cia(UPDATE, 14464, &[(0, vec![7u8; 5000])]));
    put(&join(&w.console, "http-log.txt"), b"");
    let info = cia::probe(&path).unwrap();
    let mut plat = FakePlat::new(&w.console);
    for media in [Media::Nand, Media::Sd] {
        w.title(media, UPDATE, 9216);
        let target = cia::InstallTarget { media, previous: None };
        let error = cia::install_file(&mut plat, &w.sd, &info, target, None, None, &Quiet).unwrap_err();
        assert!(error.text().contains("기존 타이틀"));
        assert_eq!(plat.title_version(media, UPDATE), Some(9216));
    }
    assert!(plat.install_begin(Media::Nand, UPDATE, Some(9216)).is_err());
    assert!(plat.delete_title(Media::Nand, UPDATE, 9216).is_err());
    assert!(plat.install_begin(Media::Sd, UPDATE, Some(8192)).is_err());
    assert!(plat.delete_title(Media::Sd, UPDATE, 8192).is_err());
    assert_eq!(plat.title_version(Media::Nand, UPDATE), Some(9216));
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));

    let path = format!("{}/titles/S/{UPDATE:016X}/version", w.console);
    put(&path, b"unreadable");
    let target = cia::InstallTarget { media: Media::Sd, previous: None };
    let error = cia::install_file(&mut plat, &w.sd, &info, target, None, None, &Quiet).unwrap_err();
    assert!(error.text().contains("버전을 읽을 수 없습니다"));
    assert_eq!(get(&path), b"unreadable");
    assert!(get(&join(&w.console, "http-log.txt")).is_empty());
    assert!(!cia::interrupted(&w.sd, UPDATE));
    assert!(crate::core::tickets::load(&w.sd, UPDATE).unwrap().is_none());
}

#[test]
fn rollback_leaves_title_and_tickets_untouched_when_am_state_is_unavailable() {
    let (w, _) = owner_world(&[(ID_1, PERSONAL_1)]);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let installed = plat.title_version(Media::Sd, UPDATE);
    let tickets = w.tickets(UPDATE);
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    put(&join(&w.console, "title-query-fails"), b"");
    let err = forge::rollback(&mut tool, 0, &back, None, "u", &mut plat, &Quiet).unwrap_err();
    assert!(err.text().contains("타이틀 목록을 읽을 수 없습니다"));
    assert_eq!(plat.title_version(Media::Sd, UPDATE), installed);
    assert_eq!(w.tickets(UPDATE), tickets);
    assert!(!cia::interrupted(&w.sd, UPDATE));
}

/// 원본 하나(업데이트 정발판의 콘텐츠 0)에서 목표 CIA를 만드는 팩.
fn make_pack(w: &World, source_rom: &[u8], target: &[u8]) -> String {
    // 목표 CIA 안에서 원본과 같은 구간을 하나 찾아 복사로, 나머지는 새 데이터로 적는다
    let copy_len = 3000usize;
    let at = target.windows(copy_len).position(|win| win == &source_rom[1000..1000 + copy_len]).expect("목표에 원본 구간이 있어야 한다");
    let head = &target[..at];
    let tail = &target[at + copy_len..];
    let packed = miniz_oxide::deflate::compress_to_vec_zlib(head, 6);
    let mut literals = packed.clone();
    literals.extend_from_slice(tail);
    let ops = [
        Op { kind: pack::OP_DEFLATE, source: 0, length: head.len() as u32, arg: packed.len() as u64 },
        Op { kind: pack::OP_COPY, source: 0, length: copy_len as u32, arg: 1000 },
        Op { kind: pack::OP_STORED, source: 0, length: tail.len() as u32, arg: 0 },
    ];
    let sources = [Source { tid: UPDATE, version: 9216, index: 0, media: Media::Sd, need: 4000 }];
    let probes = [Probe { source: 0, index: 0, length: 64, offset: 16, sha: sha256(&source_rom[16..80]) }];
    let data = pack::encode(UPDATE, 14464, Media::Sd, Some(9216), false, target, &sources, &probes, &ops, &literals);
    let path = format!("{}/k3ee/packs/plaza-update.k3k", w.sd);
    put(&path, &data);
    path
}

fn source_cia(tid: u64, version: u16, rom: &[u8]) -> Vec<u8> {
    let mut b = vec![0; 0x1200 + rom.len().next_multiple_of(512)];
    b[0x100..0x104].copy_from_slice(b"NCCH");
    b[0x1b0..0x1b4].copy_from_slice(&1u32.to_le_bytes());
    let units = (b.len() / 512 - 1) as u32;
    b[0x1b4..0x1b8].copy_from_slice(&units.to_le_bytes());
    b[0x200..0x204].copy_from_slice(b"IVFC");
    b[0x244..0x24c].copy_from_slice(&(rom.len() as u64).to_le_bytes());
    b[0x24c..0x250].copy_from_slice(&12u32.to_le_bytes());
    b[0x1200..0x1200+rom.len()].copy_from_slice(rom);
    plain_cia(tid, version, &[(0, b)])
}

fn plaza_world() -> (World, Vec<u8>, Vec<u8>) {
    let w = World::new();
    let source_rom: Vec<u8> = (0..6000u32).map(|i| (i * 7 + i / 13) as u8).collect();
    let mut new_rom = b"new data ".repeat(40);
    new_rom.extend_from_slice(&source_rom[1000..4000]);
    new_rom.extend_from_slice(&[0u8; 500]);
    let target = plain_cia(UPDATE, 14464, &[(0, new_rom)]);
    make_pack(&w, &source_rom, &target);
    put(&format!("{}/cias/update-official.cia", w.sd), &source_cia(UPDATE, 9216, &source_rom));
    put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"plaza system save");
    put(&format!("{}/saves/extdata/00000278/user/a b.bin", w.console), &[5u8; 3000]);
    (w, source_rom, target)
}

#[test]
fn pack_roundtrip_and_tamper_detection() {
    let (w, source_rom, target) = plaza_world();
    let path = format!("{}/k3ee/packs/plaza-update.k3k", w.sd);
    let opened = pack::Pack::open(&path).unwrap();
    assert_eq!((opened.tid, opened.version, opened.official, opened.output_size), (UPDATE, 14464, Some(9216), target.len() as u64));
    let mut plat = FakePlat::new(&w.console);
    assert!(!opened.source_ready(&mut plat, 0));
    w.title(Media::Sd, UPDATE, 9216);
    put(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console), &source_rom);
    assert!(opened.source_ready(&mut plat, 0));
    let out = format!("{}/k3ee/work/out.cia", w.sd);
    opened.build(&mut plat, &out, &Quiet).unwrap();
    assert_eq!(get(&out), target);

    // 원본이 다르면(표본 밖 한 바이트) 만든 파일의 해시가 달라 남기지 않는다
    let mut other = source_rom.clone();
    other[2000] ^= 0x55;
    put(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console), &other);
    std::fs::remove_file(&out).unwrap();
    assert!(opened.source_ready(&mut plat, 0));
    assert!(opened.build(&mut plat, &out, &Quiet).is_err());
    assert!(!util::exists(&out) && !util::exists(&format!("{out}.part")));
    other[20] ^= 1; // 표본 안
    put(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console), &other);
    assert!(!opened.source_ready(&mut plat, 0));

    // 팩 파일이 한 비트라도 바뀌면 읽지 않는다(표) 또는 만들다 멈춘다(새 데이터)
    let good = get(&path);
    let mut bad = good.clone();
    bad[pack::HEAD + 9] ^= 1;
    put(&path, &bad);
    assert!(pack::Pack::open(&path).is_err());
    let mut bad = good.clone();
    let last = bad.len() - 3;
    bad[last] ^= 1;
    put(&path, &bad);
    put(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console), &source_rom);
    assert!(pack::Pack::open(&path).unwrap().build(&mut plat, &out, &Quiet).is_err());
    assert!(pack::list(&w.sd).len() == 1);
}

#[test]
fn forge_installs_from_any_matching_cia_and_rolls_back() {
    let (w, _source_rom, target) = plaza_world();
    put(&format!("{}/luma/titles/{UPDATE:016X}/romfs/old.bin", w.sd), b"stale layeredfs");
    let (mut tool, mut plat) = w.tool("20260103-000000");
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Ready);
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty(), "{:?}", plan.problems);
    assert_eq!(plan.sources.len(), 1);
    assert!(plan.lines[0].contains("세이브"), "{:?}", plan.lines);
    let logs = Logs::default();
    forge::install(&mut tool, 0, &plan, "20260103-000000", &mut plat, &logs).unwrap();
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Done, "{:?}", logs.0.borrow());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
    // 설치된 내용은 목표 CIA의 콘텐츠다
    put(&format!("{}/target.cia", w.root), &target);
    let content = cia::probe(&format!("{}/target.cia", w.root)).unwrap().layout.content_off as usize;
    assert_eq!(get(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console)), &target[content..]);
    assert!(!util::exists(&format!("{}/k3ee/work", w.sd)), "임시 파일을 지운다");
    assert!(!util::exists(&format!("{}/luma/titles/{UPDATE:016X}", w.sd)), "겹치는 옛 폴더를 옮긴다");
    assert_eq!(get(&format!("{}/k3ee/backup/20260103-000000/luma/titles/{UPDATE:016X}/romfs/old.bin", w.sd)), b"stale layeredfs");
    // 세이브 백업이 생겼다
    let saved = format!("{}/k3ee/save-backup/plaza/20260103-000000", w.sd);
    assert_eq!(get(&format!("{saved}/system/meet.dat")), b"plaza system save");
    assert_eq!(get(&format!("{saved}/extdata/user/a b.bin")), vec![5u8; 3000]);

    // 치운 옛 패치 폴더는 새 버전이 설치돼 있는 동안 패치 백업에서 되돌리지 않는다
    let item = backups::Backup { set: String::new(), name: "20260103-000000".into(), deleting: false };
    let restored = backups::restore_patch(&tool, &item, &Quiet).unwrap();
    assert_eq!((restored.copied, restored.kept), (0, 1));
    assert!(!util::exists(&format!("{}/luma/titles/{UPDATE:016X}", w.sd)));

    // 다시 계획하면 할 일이 없다
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.sources.is_empty() && plan.lines.iter().all(|l| l.contains("이미 설치됨")), "{:?}", plan.lines);

    // 되돌리기: 설치 전에는 업데이트가 없었다
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(matches!(back.steps[0].1, forge::Revert::Remove | forge::Revert::Install(..)));
    forge::rollback(&mut tool, 0, &back, None, "undo", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), None);
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Ready);

    // 원본 파일도 제거하면 다시 설치할 수 없다.
    std::fs::remove_file(format!("{}/cias/update-official.cia", w.sd)).unwrap();
    tool.state.cias = None;
    assert!(!forge::has_changes(&tool, 0));
    assert!(forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap().is_empty());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), None);

    let blocked = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(blocked.problems.iter().any(|p| p.contains("CIA")));
    assert_eq!(plat.title_version(Media::Sd, UPDATE), None);

    // 실제로 정발판이 설치되지 않은 경우에만, 정발 CIA가 없으면 설치 전의 부재 상태로 돌아간다
    let (w, _, _) = plaza_world();
    let (mut tool, mut plat) = w.tool("20260103-000001");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    assert!(forge::has_changes(&tool, 0));
    std::fs::remove_file(format!("{}/cias/update-official.cia", w.sd)).unwrap();
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(matches!(back.steps[0].1, forge::Revert::Remove));
    forge::rollback(&mut tool, 0, &back, None, "undo", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), None);
    // 원본도 CIA도 없으면 계획에서 알려 준다
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.iter().any(|p| p.contains("cias 폴더")), "{:?}", plan.problems);
}

#[test]
fn damaged_cached_plaza_cia_of_the_right_size_is_rebuilt_from_the_sd() {
    let (w, _, mut target) = plaza_world();
    let last = target.len() - 1;
    target[last] ^= 1;
    put(&format!("{}/k3ee/work/{UPDATE:016X}-v14464.cia", w.sd), &target);
    let (mut tool, mut plat) = w.tool("resume");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty() && plan.sources.is_empty());
    let logs = Logs::default();
    forge::install(&mut tool, 0, &plan, "resume", &mut plat, &logs).unwrap();
    assert!(logs.0.borrow().iter().any(|line| line.contains("만듦: 업데이트 v14464")));
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
}

#[test]
fn forge_resumes_from_a_finished_build_and_reports_missing_pack() {
    let (w, source_rom, target) = plaza_world();
    w.title(Media::Sd, UPDATE, 9216);
    put(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console), &source_rom);
    // 만든 뒤 설치하기 전에 멈춘 상태: 원본 타이틀이 없어져도 이어서 설치한다
    put(&format!("{}/k3ee/work/{UPDATE:016X}-v14464.cia", w.sd), &target);
    std::fs::remove_file(format!("{}/cias/update-official.cia", w.sd)).unwrap();
    util::remove_tree(&format!("{}/titles/S/{UPDATE:016X}", w.console)).unwrap();
    let (mut tool, mut plat) = w.tool("s");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty(), "{:?}", plan.problems);
    forge::install(&mut tool, 0, &plan, "s", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));

    util::remove_tree(&format!("{}/k3ee/packs", w.sd)).unwrap();
    util::remove_tree(&format!("{}/titles/S/{UPDATE:016X}", w.console)).unwrap();
    let (tool, _) = w.tool("s");
    assert_eq!(tool.state.forges[0].status, ForgeStatus::NoPack);
}

#[test]
fn save_backup_restore_and_duplicate_review() {
    let (w, _, _) = plaza_world();
    let (tool, mut plat) = w.tool("s");
    let set = tool.pkg.find_save("plaza").unwrap().clone();
    let first = savebak::backup(&w.sd, &set, "20260104-010101", &mut plat, &Quiet).unwrap().unwrap();
    assert_eq!((first.files.len(), first.bytes), (2, 3017));
    let manifest = String::from_utf8(get(&join(&first.folder, "manifest.txt"))).unwrap();
    assert!(manifest.starts_with("# k3ee 세이브 백업"));
    assert!(manifest.contains(&format!("set plaza\ntitle {PLAZA:016X}\nsystem_save 00020278\nextdata 00000278\nstamp 20260104-010101\nfiles 2\nbytes 3017\n")), "{manifest}");
    assert!(manifest.contains(&format!("file extdata/user/a b.bin 3000 {}\n", hex(&sha256(&[5u8; 3000])))));
    // 같은 내용의 백업을 두 번 더(같은 때 이름이면 -2)
    let second = savebak::backup(&w.sd, &set, "20260104-010101", &mut plat, &Quiet).unwrap().unwrap();
    assert!(second.folder.ends_with("20260104-010101-2"));
    // 세이브가 바뀐 뒤의 백업
    put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"changed");
    put(&format!("{}/saves/system/00020278/extra.dat", w.console), b"new file");
    savebak::backup(&w.sd, &set, "20260105-000000", &mut plat, &Quiet).unwrap().unwrap();

    let items = backups::list(&w.sd, &tool.pkg).unwrap();
    assert_eq!(items.iter().map(|i| i.name.as_str()).collect::<Vec<_>>(), vec!["20260105-000000", "20260104-010101-2", "20260104-010101"]);
    let (groups, wasted) = backups::duplicates(&w.sd, &tool.pkg, &items, &Quiet).unwrap();
    assert_eq!((groups.clone(), wasted), (vec![vec![1, 2]], 3017));
    assert_eq!(backups::prune(&w.sd, &tool.pkg, &items, &groups, &Quiet).unwrap(), 1);
    let items = backups::list(&w.sd, &tool.pkg).unwrap();
    assert_eq!(items.iter().map(|i| i.name.as_str()).collect::<Vec<_>>(), vec!["20260105-000000", "20260104-010101-2"]);

    // 옛 백업으로 복원: 지금 세이브를 먼저 떠 두고, 백업에 없던 파일은 지운다
    let folder = items[1].path(&w.sd);
    let kept = savebak::restore(&w.sd, &set, &folder, "20260106-000000", true, &mut plat, &Quiet).unwrap().unwrap();
    assert_eq!(get(&format!("{}/saves/system/00020278/meet.dat", w.console)), b"plaza system save");
    assert!(!util::exists(&format!("{}/saves/system/00020278/extra.dat", w.console)));
    assert_eq!(get(&format!("{kept}/system/extra.dat")), b"new file");
    assert!(util::exists(&format!("{}/saves/system/00020278.committed", w.console)));

    // 손상된 백업은 본체를 건드리기 전에 걸러진다
    put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"current");
    put(&format!("{folder}/system/meet.dat"), b"plaza system sav3");
    assert!(savebak::restore(&w.sd, &set, &folder, "20260107-000000", true, &mut plat, &Quiet).is_err());
    assert_eq!(get(&format!("{}/saves/system/00020278/meet.dat", w.console)), b"current");
    assert!(!util::exists(&format!("{}/k3ee/save-backup/plaza/20260107-000000", w.sd)));
    // 실행 중이면 하지 않는다
    put(&format!("{}/running/{PLAZA:016X}", w.console), b"1");
    assert!(savebak::check(true, &set, &mut plat).is_err());

    // 지우기: 이 도구의 표식이 없는 폴더는 건드리지 않는다
    let alien = format!("{}/k3ee/save-backup/plaza/20200101-000000", w.sd);
    put(&format!("{alien}/manifest.txt"), b"something else\n");
    assert!(backups::delete(&w.sd, &tool.pkg, &Backup { set: "plaza".into(), name: "20200101-000000".into(), deleting: false }).is_err());
    assert!(util::exists(&alien));
    backups::delete(&w.sd, &tool.pkg, &items[0]).unwrap();
    assert!(!util::exists(&items[0].path(&w.sd)));
}

// ── 티켓 보존 ───────────────────────────────────────────────────────────
#[test]
fn broken_save_inventory_never_reaches_restore() {
    let (w, _, _) = plaza_world();
    let (tool, mut plat) = w.tool("s");
    let set = tool.pkg.find_save("plaza").unwrap();
    let saved = savebak::backup(&w.sd, set, "backup", &mut plat, &Quiet).unwrap().unwrap();
    let path = join(&saved.folder, "manifest.txt");
    let text = String::from_utf8(get(&path)).unwrap();
    let last = text.lines().last().unwrap();
    let current = format!("{}/saves/system/00020278/meet.dat", w.console);
    put(&current, b"current progress");
    for broken in [text.replace(last, "").trim_end().to_string(), text.replace("bytes 3017", "bytes 17"),
                   text.replace("files 2", "files 3"), text.replace("file system/meet.dat", "file extdata/user/a b.bin")] {
        put(&path, broken.as_bytes());
        assert!(savebak::restore(&w.sd, set, &saved.folder, "restore", true, &mut plat, &Quiet).is_err());
        assert_eq!(get(&current), b"current progress");
        assert!(!util::exists(&format!("{}/k3ee/save-backup/plaza/restore", w.sd)));
    }
}

#[test]
fn duplicate_cleanup_keeps_a_good_copy_and_the_preinstall_snapshot() {
    let (w, _) = owner_world(&[]);
    let (mut tool, mut plat) = w.tool("s");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let set = tool.pkg.find_save("plaza").unwrap();
    for stamp in ["20260104-000000", "20260105-000000"] {
        savebak::backup(&w.sd, set, stamp, &mut plat, &Quiet).unwrap();
    }
    let items = backups::list(&w.sd, &tool.pkg).unwrap();
    let (groups, _) = backups::duplicates(&w.sd, &tool.pkg, &items, &Quiet).unwrap();
    assert_eq!(groups, vec![vec![0, 1]]);
    assert!(backups::delete(&w.sd, &tool.pkg, &items[2]).is_err());
    put(&join(&items[0].path(&w.sd), "system/meet.dat"), b"corrupt");
    assert!(backups::prune(&w.sd, &tool.pkg, &items, &groups, &Quiet).is_err());
    for item in &items[1..] {
        savebak::verify_for(set, &item.path(&w.sd), &Quiet).unwrap();
    }
}

#[test]
fn plaza_restore_refuses_a_single_archive_before_changing_the_update() {
    let (w, _) = owner_world(&[]);
    let (mut tool, mut plat) = w.tool("s");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let set = tool.pkg.find_save("plaza").unwrap().clone();
    let ext = format!("{}/saves/extdata/00000278", w.console);
    std::fs::rename(&ext, format!("{ext}.kept")).unwrap();
    let partial = savebak::backup(&w.sd, &set, "backup", &mut plat, &Quiet).unwrap().unwrap();
    std::fs::rename(format!("{ext}.kept"), &ext).unwrap();
    let plan = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(forge::rollback(&mut tool, 0, &plan, Some(&partial.folder), "undo", &mut plat, &Quiet).is_err());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
    assert!(savebak::restore(&w.sd, &set, &partial.folder, "manual", true, &mut plat, &Quiet).is_err());
    assert!(!util::exists(&format!("{}/k3ee/save-backup/plaza/manual", w.sd)));
}

#[test]
fn plaza_returns_to_the_pinned_file_set_even_when_extdata_was_absent() {
    for empty in [false, true] {
        let (w, _, _) = plaza_world();
        let ext = format!("{}/saves/extdata/00000278", w.console);
        let system = format!("{}/saves/system/00020278", w.console);
        std::fs::rename(&ext, format!("{ext}.old")).unwrap();
        if empty { std::fs::rename(&system, format!("{system}.old")).unwrap(); }
        let (mut tool, mut plat) = w.tool("start");
        forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
        let saved = forge::saved_before(&w.sd, &tool.pkg.forges[0]).unwrap();
        let manifest = format!("{saved}/manifest.txt");
        let original = get(&manifest);
        assert_eq!(savebak::read_manifest(&saved).unwrap().baseline, Some((!empty, false)));
        put(&format!("{ext}/meet_u001.dat"), b"new progress");
        put(&format!("{system}/meet.dat"), b"new system");
        let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
        put(&manifest, &[original.as_slice(), b"\n"].concat());
        assert!(forge::rollback(&mut tool, 0, &back, None, "undo", &mut plat, &Quiet).is_err());
        assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
        put(&manifest, &original);
        forge::rollback(&mut tool, 0, &back, None, "undo", &mut plat, &Quiet).unwrap();
        assert_eq!(get(&format!("{}/k3ee/save-backup/plaza/undo/extdata/meet_u001.dat", w.sd)), b"new progress");
        assert!(!util::exists(&format!("{ext}/meet_u001.dat")));
        assert_eq!(util::exists(&format!("{system}/meet.dat")), !empty);
        if !empty { assert_eq!(get(&format!("{system}/meet.dat")), b"plaza system save"); }
    }
}

#[test]
fn migrated_plaza_save_is_kept_without_becoming_the_stock_restore_point() {
    for system_only in [false, true] {
        let (w, _) = owner_world(&[]);
        if system_only {
            let mut data = vec![0; 393216];
            data[..4].copy_from_slice(&0x51u32.to_le_bytes());
            put(&format!("{}/saves/system/00020278/meet.dat", w.console), &data);
        } else {
            put(&format!("{}/saves/extdata/00000278/meet_u001.dat", w.console), b"late save");
        }
        let (mut tool, mut plat) = w.tool("s");
        assert!(forge_install(&w, &mut tool, &mut plat, &Quiet).is_err());
        assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
        assert!(forge::saved_before(&w.sd, &tool.pkg.forges[0]).is_none());
        assert_eq!(backups::list(&w.sd, &tool.pkg).unwrap().len(), 1);
    }
}

#[test]
fn stock_update_save_requires_an_update_but_base_game_save_does_not() {
    for header in [0x1eu32, 0x3b] {
        let (w, _, _) = plaza_world();
        let path = format!("{}/saves/system/00020278/meet.dat", w.console);
        let mut meet = vec![0; 393216];
        meet[..4].copy_from_slice(&header.to_le_bytes());
        put(&path, &meet);
        let (mut tool, mut plat) = w.tool("install");
        let result = forge_install(&w, &mut tool, &mut plat, &Quiet);
        let before = forge::saved_before(&w.sd, &tool.pkg.forges[0]);
        if header == 0x3b {
            assert!(result.unwrap_err().text().contains("정발 업데이트"));
            assert!(before.is_none());
            assert_eq!(plat.title_version(Media::Sd, UPDATE), None);
            assert!(forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap().is_empty());
            assert_eq!(backups::list(&w.sd, &tool.pkg).unwrap().len(), 1);
        } else {
            result.unwrap();
            assert!(before.is_some());
            let plan = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
            assert!(plan.stock_warning.is_none());
            forge::rollback(&mut tool, 0, &plan, None, "undo", &mut plat, &Quiet).unwrap();
            assert_eq!(plat.title_version(Media::Sd, UPDATE), None);
        }
        assert_eq!(get(&path), meet);
    }
}

#[test]
fn manual_stock_update_restore_rechecks_live_ticket_and_update() {
    let (w, _) = owner_world(&[]);
    let (mut tool, mut plat) = w.tool("install");
    let set = tool.pkg.find_save("plaza").unwrap().clone();
    let path = format!("{}/saves/system/00020278/meet.dat", w.console);
    let mut meet = vec![0; 393216];
    meet[..4].copy_from_slice(&0x3bu32.to_le_bytes());
    put(&path, &meet);
    let backup = savebak::backup(&w.sd, &set, "official", &mut plat, &Quiet).unwrap().unwrap().folder;
    put(&path, b"unchanged");
    assert_eq!(forge::manual_restore_problem(&tool, "plaza", &backup).unwrap(), None);
    let missing = format!("{}/no-ticket/{UPDATE:016X}", w.console);
    put(&missing, b"1");
    assert!(forge::restore_save(&tool, &set, &backup, "reject", &mut plat, &Quiet).is_err());
    util::remove_file(&missing).unwrap();
    util::remove_file(&format!("{}/titles/S/{UPDATE:016X}/version", w.console)).unwrap();
    assert!(forge::restore_save(&tool, &set, &backup, "reject", &mut plat, &Quiet).is_err());
    assert_eq!(get(&path), b"unchanged");
    let (empty, _) = w.tool("empty");
    assert!(forge::manual_restore_problem(&empty, "plaza", &backup).unwrap().unwrap().contains("정발 업데이트"));
    w.title(Media::Sd, UPDATE, 9216);
    forge::restore_save(&tool, &set, &backup, "restore", &mut plat, &Quiet).unwrap();
    assert_eq!(get(&path), meet);
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let plan = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(plan.stock_warning.is_none());
    // 이전 버전에서 등록된, 정발 업데이트 없이 0x3b를 복원하는 조합은 취소할 수 있도록 경고한다.
    put(&format!("{}/k3ee/forge/plaza/{UPDATE:016X}.before", w.sd), b"absent\n");
    let legacy = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(legacy.stock_warning.unwrap().contains("광장을 열 수 없습니다"));
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
}

#[test]
fn plaza_manual_restore_rechecks_the_live_update_and_the_pending_rollback() {
    let (w, _) = owner_world(&[]);
    let (mut tool, mut plat) = w.tool("install");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let set = tool.pkg.find_save("plaza").unwrap().clone();
    let mut meet = vec![0; 393216];
    meet[..4].copy_from_slice(&0x51u32.to_le_bytes());
    let path = format!("{}/saves/system/00020278/meet.dat", w.console);
    put(&path, &meet);
    let late = savebak::backup(&w.sd, &set, "played", &mut plat, &Quiet).unwrap().unwrap().folder;
    put(&path, b"current");
    assert_eq!(forge::manual_restore_problem(&tool, "plaza", &late).unwrap(), None);
    w.title(Media::Sd, UPDATE, 9216);
    let why = forge::restore_save(&tool, &set, &late, "restore", &mut plat, &Quiet).unwrap_err();
    assert!(why.text().contains("업데이트 데이터가 필요합니다"));
    w.title(Media::Sd, UPDATE, 14464);
    w.flag("title-query-fails");
    assert!(forge::restore_save(&tool, &set, &late, "restore", &mut plat, &Quiet).is_err());
    util::remove_file(&join(&w.console, "title-query-fails")).unwrap();
    put(&format!("{}/k3ee/forge/plaza/rollback.txt", w.sd), b"-\n");
    assert!(forge::restore_save(&tool, &set, &late, "restore", &mut plat, &Quiet).is_err());
    let plan = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(forge::rollback(&mut tool, 0, &plan, None, "restore", &mut plat, &Quiet).is_err());
    assert_eq!(get(&path), b"current");
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
    assert!(!util::exists(&format!("{}/k3ee/save-backup/plaza/restore", w.sd)));
}

#[test]
fn late_save_is_not_restored_by_hand_onto_the_stock_version() {
    // 2026-12 실기: 정발판(v9216) 광장에 후기판 세이브가 있으면 광장이 ｢최신 업데이트 데이터가 필요합니다｣만 되풀이한다.
    // ｢백업 관리 → 세이브 되돌리기｣로 그 조합을 다시 만들지 못하게 한다. 후기판이 설치된 본체에서는 되돌릴 수 있다
    let (w, _) = owner_world(&[]);
    let stock = get(&format!("{}/saves/system/00020278/meet.dat", w.console));
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    // 후기판으로 논 뒤의 세이브를 백업해 둔다
    put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"late progress");
    put(&format!("{}/saves/extdata/00000278/meet_u000.dat", w.console), &[7u8; 900]);
    let set = tool.pkg.find_save("plaza").unwrap().clone();
    let late = savebak::backup(&w.sd, &set, "20260104-000000", &mut plat, &Quiet).unwrap().unwrap().folder;
    let before = forge::saved_before(&w.sd, &tool.pkg.forges[0]).expect("설치 전 세이브");

    // 후기판이 설치돼 있는 동안: 둘 다 되돌릴 수 있다(후기판은 정발 세이브를 읽는다)
    assert_eq!(forge::manual_restore_problem(&tool, "plaza", &late).unwrap(), None);
    assert_eq!(forge::manual_restore_problem(&tool, "plaza", &before).unwrap(), None);
    forge::restore_save(&tool, &set, &late, "20260105-000000", &mut plat, &Quiet).unwrap();

    // 정발판으로 되돌린 뒤(세이브도 설치 전으로): 후기판 세이브는 거절하고, 본체의 자동 지정다
    let plan = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    forge::rollback(&mut tool, 0, &plan, Some(&before), "20260106-000000", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    let (tool, mut plat) = w.tool("20260107-000000");
    let why = forge::manual_restore_problem(&tool, "plaza", &late).unwrap().expect("거절해야 한다");
    assert!(why.contains("업데이트 데이터가 필요합니다") && why.contains("광장 후기 콘텐츠"), "{why}");
    let error = forge::restore_save(&tool, &set, &late, "20260108-000000", &mut plat, &Quiet).unwrap_err();
    assert_eq!(error.text(), why);
    assert_eq!(get(&format!("{}/saves/system/00020278/meet.dat", w.console)), stock);
    assert!(!util::exists(&format!("{}/saves/extdata/00000278/meet_u000.dat", w.console)));
    // 정발 세이브 백업은 정발판에서도 되돌릴 수 있다
    assert_eq!(forge::manual_restore_problem(&tool, "plaza", &before).unwrap(), None);
    forge::restore_save(&tool, &set, &before, "20260109-000000", &mut plat, &Quiet).unwrap();
    // 광장과 상관없는 세이브 묶음은 묻지 않는다
    assert_eq!(forge::manual_restore_problem(&tool, "other", &late).unwrap(), None);
}

/// 시험용 키로 서명한 "본체 귀속 티켓"(testdata/make.py). 타이틀은 UPDATE다.
const PERSONAL_1: &[u8] = include_bytes!("../testdata/personal-1.tik");
const PERSONAL_2: &[u8] = include_bytes!("../testdata/personal-2.tik");
const ID_1: u64 = 0x0004_AAAA_0000_0001;
const ID_2: u64 = 0x0004_AAAA_0000_0002;

/// 서명 없는 공용 티켓(번호 0): 직접 만든 CIA로 설치한 본체에 들어 있는 모양.
fn loose_ticket(tid: u64, fill: u8) -> Vec<u8> {
    let mut data = vec![fill; 0x350];
    data[..4].copy_from_slice(&[0, 1, 0, 4]);
    data[0x1D0..0x1DC].fill(0);
    data[0x1DC..0x1E4].copy_from_slice(&tid.to_be_bytes());
    data
}

impl World {
    fn ticket(&self, tid: u64, id: u64, data: &[u8]) {
        put(&format!("{}/tickets/{tid:016X}/{id:016X}.tik", self.console), data);
    }

    fn flag(&self, name: &str) {
        put(&format!("{}/{name}", self.console), b"1");
    }

    /// 본체에 든 그 타이틀의 티켓: (번호, 바이트), 번호 순
    fn tickets(&self, tid: u64) -> Vec<(u64, Vec<u8>)> {
        let dir = format!("{}/tickets/{tid:016X}", self.console);
        let mut out: Vec<(u64, Vec<u8>)> = util::list_dir(&dir)
            .unwrap_or_default()
            .iter()
            .map(|f| (u64::from_str_radix(f.name.trim_end_matches(".tik"), 16).unwrap(), get(&join(&dir, &f.name))))
            .collect();
        out.sort();
        out
    }

    fn ids(&self, tid: u64) -> Vec<u64> {
        self.tickets(tid).into_iter().map(|(id, _)| id).collect()
    }
}

/// 정발 업데이트가 설치돼 있고(되돌리기용 CIA도 SD에 있다) 그 티켓이 주어진 대로인 본체.
fn owner_world(tickets: &[(u64, &[u8])]) -> (World, Vec<u8>) {
    let (w, source_rom, _) = plaza_world();
    w.title(Media::Sd, UPDATE, 9216);
    put(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console), &source_rom);
    for (id, data) in tickets {
        w.ticket(UPDATE, *id, data);
    }
    (w, source_rom)
}

fn forge_install(w: &World, tool: &mut Tool, plat: &mut FakePlat, logs: &dyn Report) -> Result<(), Fail> {
    let plan = forge::plan(tool, 0, plat, &Quiet);
    assert!(plan.problems.is_empty(), "{:?}", plan.problems);
    let _ = w;
    forge::install(tool, 0, &plan, "20260103-000000", plat, logs)
}

#[test]
fn rsa_signature_check_accepts_only_untouched_tickets() {
    use crate::core::ticket;
    let head = ticket::parse(PERSONAL_1).unwrap();
    assert_eq!((head.tid, head.id, head.console, head.signed), (UPDATE, ID_1, 0x1234_5678, true));
    assert!(ticket::parse(PERSONAL_2).unwrap().signed);
    // 본문·서명 어디든 한 비트가 바뀌면 서명이 맞지 않는다
    for at in [0x10usize, 0x103, 0x140, 0x1D3, 0x1DF, 0x2A4, 0x34F] {
        let mut bad = PERSONAL_1.to_vec();
        bad[at] ^= 1;
        assert!(!ticket::parse(&bad).is_some_and(|h| h.signed), "{at:#x}");
    }
    // 다른 티켓의 서명을 붙여도 안 된다
    let mut mixed = PERSONAL_1.to_vec();
    mixed[4..0x104].copy_from_slice(&PERSONAL_2[4..0x104]);
    assert!(!ticket::parse(&mixed).unwrap().signed);
    assert!(!ticket::parse(&loose_ticket(UPDATE, 0x33)).unwrap().signed);
    // 잘린 티켓: 서명이 맞지 않고, 본문이 다 없으면 티켓으로 치지 않는다
    assert!(!ticket::parse(&PERSONAL_1[..0x34F]).unwrap().signed);
    assert!(ticket::parse(&PERSONAL_1[..0x2A0]).is_none());
}

#[test]
fn ticket_database_roundtrip() {
    use crate::core::ticket;
    let w = World::new();
    // 타이틀 여럿, 한 타이틀에 티켓 여러 장(큰 것 포함: 블록 여러 개에 걸친다)
    let mut big = PERSONAL_2.to_vec();
    big.extend_from_slice(&[0xAB; 0x900]);
    let mut titles: Vec<(u64, Vec<Vec<u8>>)> = (0..40u64).map(|i| (0x0004_0000_0010_0000 + i * 0x100, vec![loose_ticket(0x0004_0000_0010_0000 + i * 0x100, i as u8)])).collect();
    titles.push((UPDATE, vec![PERSONAL_1.to_vec(), big.clone(), loose_ticket(UPDATE, 0x44)]));
    let image = format!("{}/ticket.db", w.root);
    put(&image, &ticket::build_db(&titles));
    let mut file = crate::host::open_reader(&image).unwrap();
    let mut db = ticket::Db::open(file.as_mut()).unwrap();
    let mut listed = db.titles();
    listed.sort_unstable();
    let mut want: Vec<u64> = titles.iter().map(|(tid, _)| *tid).collect();
    want.sort_unstable();
    assert_eq!(listed, want);
    for (tid, tickets) in &titles {
        assert_eq!(&db.tickets(*tid).unwrap(), tickets, "{tid:016X}");
    }
    assert!(db.tickets(0x0004_0000_0FFF_FF00).unwrap().is_empty());
    // 머리가 깨진 파일은 열지 않는다
    let mut bad = get(&image);
    bad[0x100] ^= 0xFF;
    put(&image, &bad);
    let mut file = crate::host::open_reader(&image).unwrap();
    assert!(ticket::Db::open(file.as_mut()).is_err());
}

#[test]
fn purchased_tickets_survive_install_and_rollback() {
    let (w, _) = owner_world(&[(ID_1, PERSONAL_1), (ID_2, PERSONAL_2)]);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    let logs = Logs::default();
    forge_install(&w, &mut tool, &mut plat, &logs).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
    // 구입한 티켓 두 장은 그대로이고, CIA의 티켓(번호 0)이 더해졌다
    let now = w.tickets(UPDATE);
    assert_eq!(now.iter().map(|(id, _)| *id).collect::<Vec<_>>(), vec![0, ID_1, ID_2]);
    assert_eq!((now[1].1.as_slice(), now[2].1.as_slice()), (PERSONAL_1, PERSONAL_2));
    // SD에 사본과 기록이 있다
    let dir = format!("{}/k3ee/tickets/{UPDATE:016X}", w.sd);
    let copy = |id: u64, data: &[u8]| get(&format!("{dir}/{id:016X}-{}.tik", &hex(&sha256(data))[..8]));
    assert_eq!((copy(ID_1, PERSONAL_1).as_slice(), copy(ID_2, PERSONAL_2).as_slice()), (PERSONAL_1, PERSONAL_2));
    let journal = String::from_utf8(get(&format!("{dir}/journal.txt"))).unwrap();
    assert!(journal.contains(&format!("before {ID_1:016X} {} signed personal\n", hex(&sha256(PERSONAL_1)))), "{journal}");
    assert!(journal.contains("complete\n") && journal.contains("added 0000000000000000\n"), "{journal}");
    assert!(logs.0.borrow().iter().any(|l| l.contains("티켓 사본 2장")), "{:?}", logs.0.borrow());

    // 되돌리면 티켓 구성이 설치 전과 바이트까지 같다
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    forge::rollback(&mut tool, 0, &back, None, "20260104-000000", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(w.tickets(UPDATE), vec![(ID_1, PERSONAL_1.to_vec()), (ID_2, PERSONAL_2.to_vec())]);
    assert!(!util::exists(&format!("{dir}/journal.txt")) && util::exists(&format!("{dir}/journal-20260104-000000.txt")));
    // 다시 설치해도 같다(기록을 새로 쓴다)
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    assert_eq!(w.ids(UPDATE), vec![0, ID_1, ID_2]);
}

#[test]
fn same_numbered_ticket_is_replaced_and_restored_byte_for_byte() {
    let old = loose_ticket(UPDATE, 0x5A);
    let (w, _) = owner_world(&[(0, &old), (ID_1, PERSONAL_1)]);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let now = w.tickets(UPDATE);
    assert_eq!(now.iter().map(|(id, _)| *id).collect::<Vec<_>>(), vec![0, ID_1]);
    assert_ne!(now[0].1, old, "번호가 같은 티켓은 CIA의 것으로 바뀐다");
    assert_eq!(now[1].1, PERSONAL_1);
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    forge::rollback(&mut tool, 0, &back, None, "u", &mut plat, &Quiet).unwrap();
    assert_eq!(w.tickets(UPDATE), vec![(0, old), (ID_1, PERSONAL_1.to_vec())]);
}

#[test]
fn same_numbered_purchased_ticket_stops_the_install_before_am() {
    let (w, source) = owner_world(&[(ID_1, PERSONAL_1)]);
    let path = format!("{}/cias/same-ticket.cia", w.sd);
    let mut data = plain_cia(UPDATE, 14464, &[(0, source)]);
    put(&path, &data);
    let info = cia::probe(&path).unwrap();
    let at = info.layout.tik_off as usize;
    data[at..at + PERSONAL_1.len()].copy_from_slice(PERSONAL_1);
    put(&path, &data);
    let info = cia::probe(&path).unwrap();
    let mut plat = FakePlat::new(&w.console);
    let target = cia::InstallTarget { media: Media::Sd, previous: Some(9216) };
    let error = cia::install_file(&mut plat, &w.sd, &info, target, None, None, &Quiet).unwrap_err();
    assert!(error.text().contains("이미 있는 구입 티켓"));
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(w.tickets(UPDATE), vec![(ID_1, PERSONAL_1.to_vec())]);
}

#[test]
fn title_without_tickets_keeps_only_what_it_needs() {
    // 업데이트가 없던 본체: 설치하면 CIA의 티켓 하나, 되돌리면 타이틀과 티켓 모두 없음
    let (w, _, _) = plaza_world();
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    assert_eq!(w.ids(UPDATE), vec![0]);
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    forge::rollback(&mut tool, 0, &back, None, "u1", &mut plat, &Quiet).unwrap();
    assert_eq!((plat.title_version(Media::Sd, UPDATE), w.ids(UPDATE)), (None, vec![]));
}

#[test]
fn console_that_takes_no_ticket_beside_purchased_ones_is_left_untouched() {
    // 구입 티켓 옆에 티켓을 더 받지 않는 본체: 구입 티켓을 지워야만 설치할 수 있으므로, 타이틀을 지우기 전에 알아채고 멈춘다
    let (w, source_rom) = owner_world(&[(ID_1, PERSONAL_1), (ID_2, PERSONAL_2)]);
    w.flag("am-rejects-other-tickets");
    let (mut tool, mut plat) = w.tool("20260103-000000");
    let error = forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap_err();
    assert!(error.text().contains("티켓을 더 받지 않습니다") && error.text().contains("그대로"), "{}", error.text());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(get(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console)), source_rom);
    assert_eq!(w.tickets(UPDATE), vec![(ID_1, PERSONAL_1.to_vec()), (ID_2, PERSONAL_2.to_vec())]);
    assert!(!cia::interrupted(&w.sd, UPDATE));
}

#[test]
fn install_stops_before_touching_anything_when_a_purchased_ticket_cannot_be_kept() {
    let refused = |prepare: &dyn Fn(&World), tickets: &[(u64, &[u8])], word: &str| {
        let (w, source_rom) = owner_world(tickets);
        prepare(&w);
        let (mut tool, mut plat) = w.tool("20260103-000000");
        let before = w.tickets(UPDATE);
        let error = forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap_err();
        assert!(error.text().contains(word), "{}", error.text());
        // 타이틀도 티켓도 그대로다
        assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
        assert_eq!(get(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console)), source_rom);
        assert_eq!(w.tickets(UPDATE), before);
    };
    // 티켓 데이터베이스를 열 수 없는 본체
    refused(&|w| w.flag("no-ticket-db"), &[(ID_1, PERSONAL_1)], "티켓 사본을 뜨지 못했습니다");
    // 티켓을 한 장씩 다룰 수 없는 본체
    refused(&|w| w.flag("no-am-net"), &[(ID_1, PERSONAL_1)], "한 장씩 다룰 수 없습니다");
    // 읽은 사본의 서명이 맞지 않는다(읽기가 틀렸거나 손상된 티켓)
    let mut torn = PERSONAL_1.to_vec();
    torn[0x2A4] ^= 0x10;
    refused(&|_| {}, &[(ID_1, &torn)], "서명이 확인되지 않습니다");
    // SD에 쓸 수 없다(사본 자리에 폴더가 막고 있다)
    let blocked = format!("k3ee/tickets/{UPDATE:016X}/{ID_1:016X}-{}.tik/x", &hex(&sha256(PERSONAL_1))[..8]);
    refused(&|w| put(&format!("{}/{blocked}", w.sd), b"1"), &[(ID_1, PERSONAL_1)], "티켓 사본을 SD 카드에 쓰지 못했습니다");
}

#[test]
fn consoles_without_purchased_tickets_install_even_when_copies_cannot_be_made() {
    // 본체 귀속 티켓이 없으면 데이터베이스를 못 읽어도, 한 장씩 못 다뤄도 설치한다
    for flag in ["no-ticket-db", "no-am-net"] {
        let old = loose_ticket(UPDATE, 0x5A);
        let (w, _) = owner_world(&[(0, &old)]);
        w.flag(flag);
        let (mut tool, mut plat) = w.tool("20260103-000000");
        forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
        assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464), "{flag}");
        assert_eq!(w.ids(UPDATE), vec![0], "{flag}");
        let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
        forge::rollback(&mut tool, 0, &back, None, "u", &mut plat, &Quiet).unwrap();
        assert_eq!((plat.title_version(Media::Sd, UPDATE), w.ids(UPDATE)), (Some(9216), vec![0]), "{flag}");
    }
}

#[test]
fn incomplete_rollback_media_protects_an_existing_title_and_its_purchased_ticket() {
    let (w, _) = owner_world(&[(ID_1, PERSONAL_1)]);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    // 원래 설치된 업데이트는 정발 CIA 사본이 없으면 지우지 않는다
    std::fs::remove_file(format!("{}/cias/update-official.cia", w.sd)).unwrap();
    let error = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap_err();
    assert!(error.text().contains("되돌리기 파일"));
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
    assert_eq!(w.tickets(UPDATE)[1], (ID_1, PERSONAL_1.to_vec()));
}

#[test]
fn unrelated_version_is_neither_overwritten_nor_removed() {
    let (w, _, _) = plaza_world();
    w.title(Media::Sd, UPDATE, 8192);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    assert!(!forge::has_changes(&tool, 0));
    assert!(forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap().is_empty());
    assert!(!forge::plan(&mut tool, 0, &mut plat, &Quiet).problems.is_empty());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(8192));
}

#[test]
fn rollback_resumes_ticket_cleanup_with_the_stock_title_already_installed() {
    let (w, source) = owner_world(&[(ID_1, PERSONAL_1)]);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    w.title(Media::Sd, UPDATE, 9216);
    put(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console), &source);
    w.flag("ticket-delete-fails");
    let (mut tool, mut plat) = w.tool("20260103-000001");
    assert!(forge::has_changes(&tool, 0));
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(matches!(back.steps[0].1, forge::Revert::Tickets(_)));
    assert!(forge::rollback(&mut tool, 0, &back, None, "20260103-000001", &mut plat, &Quiet).is_err());
    std::fs::remove_file(format!("{}/ticket-delete-fails", w.console)).unwrap();
    let (mut tool, mut plat) = w.tool("20260103-000002");
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(matches!(back.resume, Some(Some(_))));
    assert!(matches!(back.steps[0].1, forge::Revert::Tickets(_)));
    forge::rollback(&mut tool, 0, &back, None, "20260103-000002", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(w.tickets(UPDATE), vec![(ID_1, PERSONAL_1.to_vec())]);
}

#[test]
fn rollback_can_also_bring_back_the_save_from_before_the_install() {
    let (w, _) = owner_world(&[]);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let saved = forge::saved_before(&w.sd, &tool.pkg.forges[0]).unwrap();
    assert!(saved.ends_with("k3ee/save-backup/plaza/20260103-000000"), "{saved}");
    // 새 버전이 세이브를 바꿨다
    put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"changed by the new version");
    put(&format!("{}/saves/system/00020278/new.dat", w.console), b"only the new version writes this");
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    forge::rollback(&mut tool, 0, &back, Some(&saved), "20260105-000000", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(get(&format!("{}/saves/system/00020278/meet.dat", w.console)), b"plaza system save");
    assert!(!util::exists(&format!("{}/saves/system/00020278/new.dat", w.console)));
    // 되돌리기 직전의 세이브도 백업으로 남는다
    assert_eq!(get(&format!("{}/k3ee/save-backup/plaza/20260105-000000/system/new.dat", w.sd)), b"only the new version writes this");
    assert!(forge::saved_before(&w.sd, &tool.pkg.forges[0]).is_none(), "한 번 쓴 표시는 지운다");

    // 손상된 백업이면 타이틀을 건드리기 전에 멈춘다
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let saved = forge::saved_before(&w.sd, &tool.pkg.forges[0]).unwrap();
    put(&format!("{saved}/system/meet.dat"), b"plaza system sav3");
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(forge::rollback(&mut tool, 0, &back, Some(&saved), "20260106-000000", &mut plat, &Quiet).is_err());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
}

#[test]
fn failed_system_save_write_recovers_both_archives_and_can_be_retried() {
    let (w, _) = owner_world(&[]);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let saved = forge::saved_before(&w.sd, &tool.pkg.forges[0]).unwrap();
    let system = format!("{}/saves/system/00020278/meet.dat", w.console);
    let extdata = format!("{}/saves/extdata/00000278/user/a b.bin", w.console);
    put(&system, b"new system save");
    put(&extdata, b"new extdata");
    put(&format!("{}/save-write-fails-system", w.console), b"/meet.dat");
    let first = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(forge::rollback(&mut tool, 0, &first, Some(&saved), "20260105-000000", &mut plat, &Quiet).is_err());
    assert_eq!(get(&system), b"new system save");
    assert_eq!(get(&extdata), b"new extdata");
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));

    let (mut tool, mut plat) = w.tool("20260105-000002");
    assert!(forge::has_changes(&tool, 0));
    let again = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(again.steps.is_empty());
    assert_eq!(again.resume, Some(Some(saved)));
    forge::rollback(&mut tool, 0, &again, None, "20260105-000002", &mut plat, &Quiet).unwrap();
    assert_eq!(get(&system), b"plaza system save");
    assert_eq!(get(&extdata), vec![5; 3000]);
    assert!(!forge::has_changes(&tool, 0));
}

fn undo_world() -> (World, Vec<u8>, Vec<u8>) {
    let (w, source_rom) = owner_world(&[(ID_1, PERSONAL_1)]);
    let official = get(&format!("{}/cias/update-official.cia", w.sd));
    std::fs::remove_file(format!("{}/cias/update-official.cia", w.sd)).unwrap();
    put(&format!("{}/k3ee/packs/plaza-update-undo.k3k", w.sd), &old_undo_pack(&official, &source_rom));
    (w, source_rom, official)
}

/// RC6까지의 되돌리기 팩: 설치된 정발판(콘텐츠 0)에서 정발 CIA 그 자체를 만든다
fn old_undo_pack(official: &[u8], source_rom: &[u8]) -> Vec<u8> {
    let at = official.windows(3000).position(|win| win == &source_rom[1000..4000]).unwrap();
    let (head, tail) = (&official[..at], &official[at + 3000..]);
    let mut literals = head.to_vec();
    literals.extend_from_slice(tail);
    let ops = [
        Op { kind: pack::OP_STORED, source: 0, length: head.len() as u32, arg: 0 },
        Op { kind: pack::OP_COPY, source: 0, length: 3000, arg: 1000 },
        Op { kind: pack::OP_STORED, source: 0, length: tail.len() as u32, arg: 0 },
    ];
    let sources = [Source { tid: UPDATE, version: 9216, index: 0, media: Media::Sd, need: 4000 }];
    let probes = [Probe { source: 0, index: 0, length: 64, offset: 16, sha: sha256(&source_rom[16..80]) }];
    pack::encode(UPDATE, 9216, Media::Sd, None, true, official, &sources, &probes, &ops, &literals)
}

#[test]
fn unreadable_stock_requires_the_exact_verified_undo_cia() {
    let (w, _, official) = undo_world();
    let kept = forge::undo_path(&w.sd, UPDATE, 9216);
    put(&format!("{}/deny-content/{UPDATE:016X}", w.console), b"");
    let (mut tool, mut plat) = w.tool("start");
    let refused = forge::plan(&mut tool, 0, &mut plat, &Quiet).problems;
    assert!(refused.iter().any(|p| p.contains("｢광장 복원 팩｣ ZIP")), "{refused:?}");
    let mut damaged = official.clone();
    *damaged.last_mut().unwrap() ^= 1;
    put(&kept, &damaged);
    assert!(forge_install(&w, &mut tool, &mut plat, &Quiet).is_err());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    put(&kept, &official);
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    forge::rollback(&mut tool, 0, &back, None, "undo", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(w.tickets(UPDATE), vec![(ID_1, PERSONAL_1.to_vec())]);
}

#[test]
fn official_version_is_kept_on_sd_for_rollback_when_no_cia_is_there() {
    let (w, source_rom, official) = undo_world();
    let (mut tool, mut plat) = w.tool("20260103-000000");
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Ready, "되돌리기 팩은 설치 팩으로 치지 않는다");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty() && plan.undo.len() == 1, "{:?}", plan.lines);
    assert!(plan.lines.iter().any(|l| l.contains("되돌리기용")), "{:?}", plan.lines);
    forge::install(&mut tool, 0, &plan, "20260103-000000", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
    let kept = forge::undo_path(&w.sd, UPDATE, 9216);
    assert_eq!(get(&kept), official);
    // 되돌리기는 그 파일을 찾아 쓴다
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(matches!(&back.steps[0].1, forge::Revert::Install(info, _) if info.path == kept));
    forge::rollback(&mut tool, 0, &back, None, "u", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(get(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console)), source_rom);
    assert_eq!(w.tickets(UPDATE), vec![(ID_1, PERSONAL_1.to_vec())]);
}

/// RC7의 팩: 설치 팩도 복원 팩도 설치된 정발판을 읽지 않는다(복원 팩은 정발 CIA 전체를 새 데이터로 싣는다).
/// 정발 업데이트가 설치돼 있고 SD에 정발 CIA는 없다.
fn sealed_world() -> (World, Vec<u8>, Vec<u8>) {
    let (w, source_rom) = owner_world(&[(ID_1, PERSONAL_1)]);
    let official = get(&format!("{}/cias/update-official.cia", w.sd));
    std::fs::remove_file(format!("{}/cias/update-official.cia", w.sd)).unwrap();
    let target = plain_cia(UPDATE, 14464, &[(0, b"all new data ".repeat(300))]);
    let whole = |data: &[u8]| [Op { kind: pack::OP_STORED, source: 0, length: data.len() as u32, arg: 0 }];
    put(&format!("{}/k3ee/packs/plaza-update.k3k", w.sd),
        &pack::encode(UPDATE, 14464, Media::Sd, Some(9216), false, &target, &[], &[], &whole(&target), &target));
    let probes = [Probe { source: pack::TARGET, index: 0, length: 64, offset: 16, sha: sha256(&source_rom[16..80]) }];
    put(&format!("{}/k3ee/packs/plaza-update-undo.k3k", w.sd),
        &pack::encode(UPDATE, 9216, Media::Sd, None, true, &official, &[], &probes, &whole(&official), &official));
    (w, source_rom, official)
}

#[test]
fn sealed_undo_pack_needs_neither_a_readable_stock_title_nor_a_cia() {
    // 2026-12-18 제보(T107 ②): 실기 FS는 설치된 정발 업데이트의 RomFS를 열어 주지 않는다(D9004676).
    let (w, source_rom, official) = sealed_world();
    put(&format!("{}/deny-content/{UPDATE:016X}", w.console), b"");
    let (mut tool, mut plat) = w.tool("20260103-000000");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty() && plan.undo.len() == 1 && plan.sources.is_empty(), "{:?} {:?}", plan.problems, plan.lines);
    let logs = Logs::default();
    forge::install(&mut tool, 0, &plan, "20260103-000000", &mut plat, &logs).unwrap();
    assert!(logs.0.borrow().iter().any(|l| l.contains("팩에서 만들어")), "{:?}", logs.0.borrow());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
    let kept = forge::undo_path(&w.sd, UPDATE, 9216);
    assert_eq!(get(&kept), official);

    // 만들어 둔 파일이 없어졌거나 손상됐어도 팩에서 다시 만들어 되돌린다
    std::fs::remove_file(&kept).unwrap();
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert!(matches!(&back.steps[0].1, forge::Revert::Install(info, _) if info.path == kept));
    assert_eq!(get(&kept), official);
    let mut damaged = official.clone();
    *damaged.last_mut().unwrap() ^= 1;
    put(&kept, &damaged);
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    assert_eq!(get(&kept), official);
    forge::rollback(&mut tool, 0, &back, None, "undo", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    std::fs::remove_file(format!("{}/deny-content/{UPDATE:016X}", w.console)).unwrap();
    assert_eq!(get(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console)), source_rom);
    assert_eq!(w.tickets(UPDATE), vec![(ID_1, PERSONAL_1.to_vec())]);
}

#[test]
fn a_leftover_old_undo_pack_does_not_shadow_the_sealed_one() {
    // 이전 묶음의 복원 팩이 다른 이름으로 SD에 남아 있어도(폴더에서 먼저 읽히는 이름) 설치된 정발판을 읽지 않는 팩을 쓴다.
    let (w, source_rom, official) = sealed_world();
    for name in ["0-old-undo", "zz-old-undo"] {
        put(&format!("{}/k3ee/packs/{name}.k3k", w.sd), &old_undo_pack(&official, &source_rom));
    }
    put(&format!("{}/deny-content/{UPDATE:016X}", w.console), b"");
    let (mut tool, mut plat) = w.tool("start");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty() && plan.undo.len() == 1, "{:?}", plan.problems);
    assert!(tool.state.packs[plan.undo[0].1].self_contained());
    forge::install(&mut tool, 0, &plan, "start", &mut plat, &Quiet).unwrap();
    assert_eq!(get(&forge::undo_path(&w.sd, UPDATE, 9216)), official);
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    forge::rollback(&mut tool, 0, &back, None, "undo", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
}

#[test]
fn sealed_undo_pack_still_refuses_a_readable_title_that_is_not_the_stock_one() {
    let (w, source_rom, official) = sealed_world();
    let rom = format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console);
    let mut other = source_rom.clone();
    other[20] ^= 1;
    put(&rom, &other);
    let (mut tool, mut plat) = w.tool("start");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.iter().any(|p| p.contains("정발판과 다릅니다")), "{:?}", plan.problems);
    assert!(forge::install(&mut tool, 0, &plan, "start", &mut plat, &Quiet).is_err());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(get(&rom), other);
    assert!(!util::exists(&forge::undo_path(&w.sd, UPDATE, 9216)));

    // 계획을 세운 뒤에 바뀌어도 타이틀을 건드리기 전에 멈춘다
    put(&rom, &source_rom);
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty(), "{:?}", plan.problems);
    put(&rom, &other);
    let error = forge::install(&mut tool, 0, &plan, "start", &mut plat, &Quiet).unwrap_err();
    assert!(error.text().contains("정발판과 다릅니다"), "{}", error.text());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));

    // 읽을 수 있고 표본이 같으면 그대로 진행하고, 이미 있는 온전한 복원 사본은 다시 만들지 않는다
    put(&rom, &source_rom);
    let kept = forge::undo_path(&w.sd, UPDATE, 9216);
    put(&kept, &official);
    let before = std::fs::metadata(&kept).unwrap().modified().unwrap();
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
    assert_eq!(std::fs::metadata(&kept).unwrap().modified().unwrap(), before);
}

#[test]
fn tickets_lost_in_an_interrupted_install_come_back_on_the_next_one() {
    let (w, _) = owner_world(&[(ID_1, PERSONAL_1), (ID_2, PERSONAL_2)]);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    // 설치 도중에 본체의 티켓이 사라진 것처럼(실기 AM이 어떻게 할지 모르는 경우의 대비): 전원이 꺼진 것처럼: 본체에는 없고 SD의 사본과 기록만 남았다
    util::remove_tree(&format!("{}/tickets/{UPDATE:016X}", w.console)).unwrap();
    util::remove_tree(&format!("{}/titles/S/{UPDATE:016X}", w.console)).unwrap();
    let official = cia::probe(&format!("{}/cias/update-official.cia", w.sd)).unwrap();
    let logs = Logs::default();
    let target = cia::InstallTarget { media: Media::Sd, previous: None };
    cia::install_file(&mut plat, &w.sd, &official, target, None, None, &logs).unwrap();
    assert!(logs.0.borrow().iter().any(|l| l.contains("다시 넣습니다")), "{:?}", logs.0.borrow());
    assert_eq!(w.ids(UPDATE), vec![0, ID_1, ID_2]);
    assert_eq!(w.tickets(UPDATE)[1].1, PERSONAL_1);
    // 사본이 손상돼 있으면 넣지 않고 알린다
    util::remove_tree(&format!("{}/tickets/{UPDATE:016X}", w.console)).unwrap();
    let copy = format!("{}/k3ee/tickets/{UPDATE:016X}/{ID_1:016X}-{}.tik", w.sd, &hex(&sha256(PERSONAL_1))[..8]);
    let mut torn = PERSONAL_1.to_vec();
    torn[0x200] ^= 1;
    put(&copy, &torn);
    let target = cia::InstallTarget { media: Media::Sd, previous: Some(9216) };
    let error = cia::install_file(&mut plat, &w.sd, &official, target, None, None, &Quiet).unwrap_err();
    assert!(error.text().contains("손상"), "{}", error.text());
    assert_eq!(w.ids(UPDATE), vec![0, ID_2]);
}

// ── 다른 지역판을 재료로 쓰는 팩 ──────────────────────────────────────────
/// 목표 = 새 데이터 + 일본판 구간 + 정발 구간. 원본은 일본판 업데이트(다른 타이틀)와 정발 업데이트.
fn borrowed_world() -> (World, Vec<u8>, Vec<u8>, Vec<u8>) {
    let w = World::new();
    let kor_rom: Vec<u8> = (0..6000u32).map(|i| (i * 7 + i / 13) as u8).collect();
    let jpn_rom: Vec<u8> = (0..9000u32).map(|i| (i * 11 + i / 5) as u8).collect();
    let head = b"korean text ".repeat(30);
    let mut rom = head.clone();
    rom.extend_from_slice(&jpn_rom[2000..7000]);
    rom.extend_from_slice(&kor_rom[1000..4000]);
    let target = plain_cia(UPDATE, 14464, &[(0, rom.clone())]);
    let at = target.windows(5000).position(|win| win == &jpn_rom[2000..7000]).unwrap();
    let (before, after) = (&target[..at], &target[at + 8000..]);
    let mut literals = before.to_vec();
    literals.extend_from_slice(after);
    let ops = [
        Op { kind: pack::OP_STORED, source: 0, length: before.len() as u32, arg: 0 },
        Op { kind: pack::OP_COPY, source: 0, length: 5000, arg: 2000 },
        Op { kind: pack::OP_COPY, source: 1, length: 3000, arg: 1000 },
        Op { kind: pack::OP_STORED, source: 0, length: after.len() as u32, arg: 0 },
    ];
    let sources = [
        Source { tid: JPN_UPDATE, version: 14464, index: 0, media: Media::Sd, need: 7000 },
        Source { tid: UPDATE, version: 9216, index: 0, media: Media::Sd, need: 4000 },
    ];
    let probes = [
        Probe { source: 0, index: 0, length: 64, offset: 6000, sha: sha256(&jpn_rom[6000..6064]) },
        Probe { source: 1, index: 0, length: 64, offset: 16, sha: sha256(&kor_rom[16..80]) },
    ];
    let data = pack::encode(UPDATE, 14464, Media::Sd, Some(9216), false, &target, &sources, &probes, &ops, &literals);
    put(&format!("{}/k3ee/packs/plaza-update.k3k", w.sd), &data);
    put(&format!("{}/cias/official.cia", w.sd), &plain_cia(UPDATE, 9216, &[(0, kor_rom.clone())]));
    w.title(Media::Sd, UPDATE, 9216);
    put(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console), &kor_rom);
    put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"plaza system save");
    (w, jpn_rom, kor_rom, rom)
}

#[test]
fn material_from_another_region_is_named_and_used_whether_installed_or_given_as_a_file() {
    // 1. 없다: 무엇이 필요한지 지역·종류·버전으로 알린다
    let (w, jpn_rom, _, target) = borrowed_world();
    let (mut tool, mut plat) = w.tool("20260103-000000");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.len() == 1 && plan.problems[0].contains("일본판 광장 업데이트 v14464") && plan.problems[0].contains("설치돼 있지 않고"), "{:?}", plan.problems);
    // 2. 다른 버전이 설치돼 있다
    w.title(Media::Sd, JPN_UPDATE, 14432);
    put(&format!("{}/titles/S/{JPN_UPDATE:016X}/romfs/0.bin", w.console), &jpn_rom);
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems[0].contains("다른 버전(v14432)"), "{:?}", plan.problems);
    // 3. 버전은 맞지만 내용이 다르다(일부만 설치됐거나 다른 것)
    w.title(Media::Sd, JPN_UPDATE, 14464);
    put(&format!("{}/titles/S/{JPN_UPDATE:016X}/romfs/0.bin", w.console), &jpn_rom[..6010]);
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems[0].contains("일부만 설치됐거나"), "{:?}", plan.problems);
    // 4. 본체에 설치돼 있다(파일 없이 바로 설치한 경우): 그대로 읽어 만든다. 재료는 건드리지 않는다
    put(&format!("{}/titles/S/{JPN_UPDATE:016X}/romfs/0.bin", w.console), &jpn_rom);
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty() && plan.sources.is_empty(), "{:?}", plan.problems);
    assert!(plan.lines.iter().any(|l| l.contains("일본판 광장 업데이트 v14464") && l.contains("만드는 데만")), "{:?}", plan.lines);
    forge::install(&mut tool, 0, &plan, "20260103-000000", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
    assert_eq!(get(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console)), target);
    assert_eq!(plat.title_version(Media::Sd, JPN_UPDATE), Some(14464));

    // 5. 설치돼 있지 않고 CIA 파일로 있다: 설치 없이 직접 읽는다
    let (w, jpn_rom, kor_rom, target) = borrowed_world();
    put(&format!("{}/cias/any name.cia", w.sd), &source_cia(JPN_UPDATE, 14464, &jpn_rom));
    put(&format!("{}/cias/official.cia", w.sd), &plain_cia(UPDATE, 9216, &[(0, kor_rom)]));
    let (mut tool, mut plat) = w.tool("20260103-000000");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty() && plan.sources.len() == 1, "{:?}", plan.problems);
    assert!(plan.lines.iter().any(|l| l.contains("일본판 광장 업데이트 v14464: SD의 CIA에서 직접 읽기")), "{:?}", plan.lines);
    let logs = Logs::default();
    forge::install(&mut tool, 0, &plan, "20260103-000000", &mut plat, &logs).unwrap();
    assert_eq!(get(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console)), target);
    assert_eq!(plat.title_version(Media::Sd, JPN_UPDATE), None);
    // 되돌리기는 정발판으로(재료와 무관)
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    forge::rollback(&mut tool, 0, &back, None, "u", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
}

#[test]
fn plaza_uses_matching_material_even_if_an_incomplete_or_wrong_duplicate_comes_first() {
    let (w, jpn_rom, _, target) = borrowed_world();
    let first = format!("{}/cias/k3ee-resources", w.sd);
    let mut wrong = jpn_rom.clone();
    wrong[6001] ^= 1;
    put(&format!("{first}/wrong.cia"), &source_cia(JPN_UPDATE, 14464, &wrong));
    put(&format!("{first}/partial.cia"), &source_cia(JPN_UPDATE, 14464, &jpn_rom[..6000]));
    let (mut tool, mut plat) = w.tool("check");
    let bad = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(bad.problems.iter().any(|s| s.contains("일부만 담겼거나")));
    let good = format!("{}/cia/정상 원본.CIA", w.sd);
    put(&good, &source_cia(JPN_UPDATE, 14464, &jpn_rom));
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty(), "{:?}", plan.problems);
    assert_eq!(plan.sources[0].1.path, good);
    forge::install(&mut tool, 0, &plan, "good", &mut plat, &Quiet).unwrap();
    assert_eq!(get(&format!("{}/titles/S/{UPDATE:016X}/romfs/0.bin", w.console)), target);
    assert_eq!(plat.title_version(Media::Sd, JPN_UPDATE), None);
}

#[test]
fn imported_material_keeps_the_existing_foreign_title_even_with_an_install_file() {
    let (w, jpn_rom, _, _) = borrowed_world();
    put(&format!("{}/cias/jpn.cia", w.sd), &source_cia(JPN_UPDATE, 14464, &jpn_rom));
    let (mut tool, mut plat) = w.tool("20260103-000000");
    let old_plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(old_plan.problems.is_empty() && old_plan.sources.len() == 1);
    w.title(Media::Sd, JPN_UPDATE, 14432);
    let path = format!("{}/titles/S/{JPN_UPDATE:016X}/romfs/0.bin", w.console);
    put(&path, &jpn_rom);
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty() && plan.sources.len() == 1);
    forge::install(&mut tool, 0, &old_plan, "20260103-000001", &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Sd, JPN_UPDATE), Some(14432));
    assert_eq!(get(&path), jpn_rom);
}

// ── SD의 기록과 본체 ──────────────────────────────────────────────────────
#[test]
fn records_made_on_one_console_are_set_aside_on_another_and_come_back() {
    let (w, _) = owner_world(&[(ID_1, PERSONAL_1)]);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let k = format!("{}/k3ee", w.sd);
    let copies = format!("{k}/tickets/{UPDATE:016X}/journal.txt");
    let journal = get(&copies);
    assert_eq!(get(&format!("{k}/home.txt")), b"host-s\n");
    // 같은 SD를 다른 본체(또는 같은 본체의 EmuNAND)에서 켠다: 기록이 보이지 않아야 한다
    assert_eq!(home::settle(&w.sd, "abcd1234-e0").unwrap().as_deref(), Some("host-s"));
    for name in home::KEPT {
        assert!(!util::exists(&format!("{k}/{name}")), "{name}");
    }
    assert_eq!(get(&format!("{k}/homes/host-s/tickets/{UPDATE:016X}/journal.txt")), journal);
    assert_eq!(home::settle(&w.sd, "abcd1234-e0").unwrap(), None);
    // 그 본체가 자기 기록을 만든다
    put(&format!("{k}/save-backup/plaza/20260110-000000/manifest.txt"), b"other console");
    // 원래 본체로 돌아오면 제 기록이 돌아오고 남의 것은 치워진다
    assert_eq!(home::settle(&w.sd, "host-s").unwrap().as_deref(), Some("abcd1234-e0"));
    assert_eq!(get(&copies), journal);
    assert!(!util::exists(&format!("{k}/save-backup/plaza/20260110-000000")));
    assert_eq!(get(&format!("{k}/homes/abcd1234-e0/save-backup/plaza/20260110-000000/manifest.txt")), b"other console");
    assert!(!util::exists(&format!("{k}/homes/host-s")));
    // 되돌리기는 제 기록으로 그대로 된다
    let (mut tool, mut plat) = w.tool("20260104-000000");
    let back = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    forge::rollback(&mut tool, 0, &back, None, "u", &mut plat, &Quiet).unwrap();
    assert_eq!(w.tickets(UPDATE), vec![(ID_1, PERSONAL_1.to_vec())]);
}

#[test]
fn a_cut_off_move_of_records_is_finished_on_the_next_start_and_never_mixes() {
    let w = World::new();
    let k = format!("{}/k3ee", w.sd);
    // 치우기는 끝났고(주인 없음) 들여오기가 하나만 된 채 끊긴 상태
    put(&format!("{k}/home.txt"), b"-\n");
    put(&format!("{k}/tickets/a.txt"), b"mine, already moved in");
    put(&format!("{k}/homes/me-s/forge/plaza.txt"), b"mine, not yet");
    put(&format!("{k}/homes/other-s/tickets/b.txt"), b"theirs");
    assert_eq!(home::settle(&w.sd, "me-s").unwrap(), None);
    assert_eq!(get(&format!("{k}/tickets/a.txt")), b"mine, already moved in");
    assert_eq!(get(&format!("{k}/forge/plaza.txt")), b"mine, not yet");
    assert_eq!(get(&format!("{k}/homes/other-s/tickets/b.txt")), b"theirs");
    assert_eq!(get(&format!("{k}/home.txt")), b"me-s\n");
    // 옮길 자리가 이미 차 있으면 덮어쓰지 않고 멈춘다
    put(&format!("{k}/homes/third-s/tickets/c.txt"), b"older stash");
    put(&format!("{k}/home.txt"), b"third-s\n");
    assert!(home::settle(&w.sd, "me-s").is_err());
    assert_eq!(get(&format!("{k}/tickets/a.txt")), b"mine, already moved in");
    assert_eq!(get(&format!("{k}/homes/third-s/tickets/c.txt")), b"older stash");
    // 표식 파일이 망가져 있어도 멈춘다
    put(&format!("{k}/home.txt"), b"../x\n");
    assert!(home::settle(&w.sd, "me-s").is_err());
}

// ── 목록에 보일 줄 ──────────────────────────────────────────────────────
#[test]
fn only_installed_regional_variants_are_listed() {
    use crate::core::feature::Shown;
    const APP_USA: u64 = 0x0004_0000_0016_6C00;
    const APP_JPN: u64 = 0x0004_0000_0016_6B00;
    const EXTRA_BASE: u64 = 0x0004_0000_001A_2C00;
    let w = World::new();
    // 같은 앱의 미국판·일본판 패치(묶음 demo)와, 대상 소프트가 있어야 보이는 ｢만들어 설치｣ 항목을 색인에 더한다
    let index = String::from_utf8(get(&join(&w.pkg, "index.txt"))).unwrap();
    let mut modules = String::new();
    for (name, tid) in [("app-usa", APP_USA), ("app-jpn", APP_JPN)] {
        let data = format!("{name} file");
        put(&format!("{}/files/{name}/romfs/x.bin", w.pkg), data.as_bytes());
        modules += &format!("M {name} {tid:016X} {tid:016X} 1024 S {name}\nF {} {} romfs/x.bin\n", data.len(), hex(&sha256(data.as_bytes())));
    }
    // 두 지역판은 색인에서 서로 떨어져 있다(실제 색인도 그렇다: 일본판 플립노트 패치는 뒤쪽 release.features에 있다)
    let usa = "E app-usa-patch - 시험 앱 (미국판)\ns 요약\nk demo 시험 앱\nP app-usa -\n";
    let jpn = "E app-jpn-patch - 시험 앱 (일본판)\ns 요약\nk demo 시험 앱\nP app-jpn -\n";
    let forge = format!("C - extra 추가 자료\ns 설명\nB {EXTRA_BASE:016X} S\nw 0004008C001A2C00 S 48 0 추가 콘텐츠\nu 48\n");
    let at_feature = index.find("E nnid ").unwrap();
    let at_end = index.find("! 14").unwrap();
    let at_other = index.find("O luma/").unwrap();
    let text = format!(
        "{}{modules}{usa}{}{jpn}{}{forge}{}",
        &index[..at_feature],
        &index[at_feature..at_end],
        &index[at_end..at_other],
        &index[at_other..]
    );
    put(&join(&w.pkg, "index.txt"), text.as_bytes());

    let rows = |w: &World| -> Vec<String> {
        let (tool, _) = w.tool("s");
        tool.shown()
            .into_iter()
            .map(|row| match row {
                Shown::Feature(i) => tool.pkg.features[i].id.clone(),
                Shown::Family(f) => format!("family:{}", tool.pkg.families[f].1),
                Shown::Forge(i) => format!("forge:{}", tool.pkg.forges[i].id),
            })
            .collect()
    };
    // 어느 지역판도 없다: 묶음 이름으로 한 줄. 대상 소프트가 없는 ｢만들어 설치｣는 보이지 않는다(꼭 필요한 항목은 보인다)
    assert_eq!(rows(&w), ["family:시험 앱", "nnid", "mcopy", "act-language", "forge:plaza"]);
    // 일본판만 설치돼 있다: 지역판 줄이 묶음 줄 자리에 온다(설치 뒤 칸이 뒤로 옮겨 가지 않는다)
    w.title(Media::Sd, APP_JPN, 1024);
    assert_eq!(rows(&w), ["app-jpn-patch", "nnid", "mcopy", "act-language", "forge:plaza"]);
    // 둘 다
    w.title(Media::Sd, APP_USA, 2048);
    w.title(Media::Sd, EXTRA_BASE, 0);
    assert_eq!(rows(&w), ["app-usa-patch", "app-jpn-patch", "nnid", "mcopy", "act-language", "forge:plaza", "forge:extra"]);
    // 패치를 켜 둔 채 앱을 지웠다: 끌 수 있게 그 줄은 남는다
    let (mut tool, mut plat) = w.tool("s");
    enable(&mut tool, &mut plat, "app-jpn-patch").unwrap();
    util::remove_tree(&format!("{}/titles/S/{APP_JPN:016X}", w.console)).unwrap();
    util::remove_tree(&format!("{}/titles/S/{APP_USA:016X}", w.console)).unwrap();
    assert_eq!(rows(&w), ["app-jpn-patch", "nnid", "mcopy", "act-language", "forge:plaza", "forge:extra"]);
}

// ── 시드 암호화 앱 ──────────────────────────────────────────────────────
#[test]
fn seed_is_in_place_before_a_seed_encrypted_app_is_installed() {
    use crate::core::seed;
    const APP: u64 = 0x0004_0000_001A_2C00;
    const SEED: [u8; 16] = *b"0123456789abcdef";
    let w = World::new();
    // 시드 암호화 앱을 고치는 모듈(e 줄 = 시드 확인값)과 그 기능
    let index = String::from_utf8(get(&join(&w.pkg, "index.txt"))).unwrap();
    let data = b"seed app file";
    put(&format!("{}/files/seedy/romfs/x.bin", w.pkg), data);
    let module = format!(
        "M seedy {APP:016X} {APP:016X} 4176 S 시드 앱\ne {}\nF {} {} romfs/x.bin\n",
        hex(&seed::check_value(&SEED, APP)),
        data.len(),
        hex(&sha256(data))
    );
    let at_feature = index.find("E nnid ").unwrap();
    let at_end = index.find("! 14").unwrap();
    let text = format!("{}{module}{}E seedy-patch - 시드 앱\ns 요약\nP seedy -\nU {APP:016X} S 4176\n{}",&index[..at_feature], &index[at_feature..at_end], &index[at_end..]);
    put(&join(&w.pkg, "index.txt"), text.as_bytes());
    put(&format!("{}/cias/seedy.cia", w.sd), &plain_cia(APP, 4176, &[(0, b"seed app".to_vec())]));
    put(&join(&w.console, "http-log.txt"), b"");
    let served = format!("{}/http/kagiya-ctr.cdn.nintendo.net/title/0x{APP:016X}/ext_key?country=KR", w.console);
    let seed_file = format!("{}/seeds/{APP:016X}.bin", w.console);
    let attempt = |w: &World| -> (Result<(), Fail>, String) {
        let (mut tool, mut plat) = w.tool("s");
        let feature = tool.pkg.find_feature("seedy-patch").unwrap();
        let wants = tool.missing(&tool.closure(feature));
        let (found, missing) = tool.plan_titles(&wants, &Quiet);
        assert!(missing.is_empty() && found.len() == 1, "{:?}", tool.state.feats[feature].wants.iter().map(|w| (w.tid, w.have)).collect::<Vec<_>>());
        let result = tool.install_titles(&found, &mut plat, &Quiet);
        let log = String::from_utf8(get(&join(&w.console, "http-log.txt"))).unwrap();
        put(&join(&w.console, "http-log.txt"), b"");
        (result, log)
    };
    let installed = |w: &World| FakePlat::new(&w.console).title_version(Media::Sd, APP);
    let text_of = |r: Result<(), Fail>| match r {
        Err(Fail::Msg(m)) => m,
        other => panic!("{other:?}"),
    };
    assert_eq!(seed::url(APP), format!("https://kagiya-ctr.cdn.nintendo.net/title/0x{APP:016X}/ext_key?country=KR"));

    // 무선이 꺼져 있다: 앱을 건드리지 않고 멈춘다
    put(&join(&w.console, "offline"), b"");
    let (result, log) = attempt(&w);
    assert!(text_of(result).contains("무선 통신을 켜고"));
    assert!(!log.contains("INSTALL") && installed(&w).is_none());
    util::remove_file(&join(&w.console, "offline")).unwrap();

    // 서버가 다른 시드를 준다: 등록하지 않고 설치도 하지 않는다
    put(&served, b"fedcba9876543210");
    let (result, log) = attempt(&w);
    assert!(text_of(result).contains("맞지 않습니다"));
    assert!(log.contains("GET https://kagiya-ctr") && !log.contains("ADDSEED") && !log.contains("INSTALL"));
    assert!(!util::exists(&seed_file) && installed(&w).is_none());

    // 서버에 없는 앱(404): 설치하지 않는다
    util::remove_file(&served).unwrap();
    let (result, log) = attempt(&w);
    assert!(text_of(result).contains("시드를 받지 못했습니다"));
    assert!(!log.contains("INSTALL") && installed(&w).is_none());

    // 본체가 시드 등록을 거부한다: 설치하지 않는다
    put(&served, &SEED);
    put(&join(&w.console, "seed-add-fails"), b"");
    let (result, log) = attempt(&w);
    assert!(text_of(result).contains("등록하지 못했습니다"));
    assert!(log.contains("ADDSEED") && !log.contains("INSTALL") && installed(&w).is_none());
    util::remove_file(&join(&w.console, "seed-add-fails")).unwrap();

    // 맞는 시드: 받은 뒤 통신을 닫고, 등록한 다음 설치한다
    let (result, log) = attempt(&w);
    result.unwrap();
    assert_eq!(get(&seed_file), SEED);
    let order: Vec<&str> = log.lines().map(|l| l.split(' ').next().unwrap()).collect();
    assert_eq!(order, ["GET", "CLOSE", "ADDSEED", "INSTALL"], "{log}");
    assert_eq!(installed(&w), Some(4176));

    // 본체에 이미 맞는 시드가 있다(앱을 지우고 다시 설치): 서버에 묻지 않는다
    FakePlat::new(&w.console).delete_title(Media::Sd, APP, 4176).unwrap();
    let (result, log) = attempt(&w);
    result.unwrap();
    assert!(!log.contains("GET") && !log.contains("ADDSEED") && log.contains("INSTALL"), "{log}");
}

#[test]
fn seed_check_line_is_read_only_in_its_form() {
    let w = World::new();
    let index = String::from_utf8(get(&join(&w.pkg, "index.txt"))).unwrap();
    for (line, ok) in [("e 71a7d23c", true), ("e 71A7D23C", true), ("e 71a7d23", false), ("e 71a7d23cz", false), ("e 71a7d23c\ne 71a7d23c", false)] {
        let text = index.replacen("M nnid-settings", &format!("{line}\nM nnid-settings"), 1);
        put(&join(&w.pkg, "index.txt"), text.as_bytes());
        let loaded = Package::load(&w.pkg);
        assert_eq!(loaded.is_ok(), ok, "{line}");
        if ok {
            assert_eq!(loaded.unwrap().seed_check(MSET), Some([0x71, 0xA7, 0xD2, 0x3C]));
        }
    }
}

#[test]
fn title_left_by_a_cut_off_install_is_not_counted_as_installed() {
    let (w, _source_rom, _target) = plaza_world();
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Done);
    // 끝을 본 설치는 표식을 남기지 않는다
    let mark = format!("{}/k3ee/installing/{UPDATE:016X}.txt", w.sd);
    assert!(!util::exists(&mark) && !util::exists(&format!("{}/k3ee/installing", w.sd)));
    // 설치 중에 전원이 꺼진 본체: 타이틀은 번호까지 보이지만 표식이 남아 있다
    put(&mark, b"v14464 20260103-000001\n");
    assert!(cia::interrupted(&w.sd, UPDATE));
    let (mut tool, mut plat) = w.tool("20260103-000002");
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Ready, "{}", tool.state.forges[0].reason);   // 설치됨이 아니다
    assert!(forge::has_changes(&tool, 0), "끊긴 설치는 되돌릴 수 있다");
    assert_eq!(cia::settled_version(&mut plat, &w.sd, Media::Sd, UPDATE), None);
    // 다시 하면 정발판부터 다시 설치해 끝내고 표식을 지운다
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty() && !plan.lines.iter().any(|l| l.contains("이미 설치됨")), "{:?} {:?}", plan.problems, plan.lines);
    forge::install(&mut tool, 0, &plan, "20260103-000002", &mut plat, &Quiet).unwrap();
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Done);
    assert!(!cia::interrupted(&w.sd, UPDATE));
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
}

#[test]
fn rollback_goes_on_with_the_verified_copies_when_the_database_lags_or_cannot_be_read() {
    // 설치 뒤에 데이터베이스 파일이 옛 내용 그대로이거나(본체가 아직 적지 않음) 아예 열리지 않아도,
    // 구입 티켓의 서명 확인된 사본이 SD에 있으므로 되돌릴 수 있고 티켓 구성은 설치 전과 같아진다
    for flag in ["stale-ticket-db", "no-ticket-db"] {
        let (w, _) = owner_world(&[(ID_1, PERSONAL_1)]);
        let (mut tool, mut plat) = w.tool("20260103-000000");
        forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
        assert_eq!(w.tickets(UPDATE).iter().map(|(id, _)| *id).collect::<Vec<_>>(), vec![0, ID_1]);
        w.flag(flag);
        let (mut tool, mut plat) = w.tool("20260103-000001");
        let plan = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
        forge::rollback(&mut tool, 0, &plan, None, "20260103-000001", &mut plat, &Quiet).unwrap_or_else(|e| panic!("{flag}: {}", e.text()));
        assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216), "{flag}");
        let now = w.tickets(UPDATE);
        assert_eq!(now.len(), 1, "{flag}");
        assert_eq!((now[0].0, now[0].1.as_slice()), (ID_1, PERSONAL_1), "{flag}");
    }
    // 사본이 없는 구입 티켓이 새로 생겼다면(도구가 모르는 티켓) 여전히 멈춘다
    let (w, _) = owner_world(&[(ID_1, PERSONAL_1)]);
    let (mut tool, mut plat) = w.tool("20260103-000000");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    w.ticket(UPDATE, ID_2, PERSONAL_2);
    w.flag("no-ticket-db");
    let (mut tool, mut plat) = w.tool("20260103-000001");
    let plan = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    let error = forge::rollback(&mut tool, 0, &plan, None, "20260103-000001", &mut plat, &Quiet).unwrap_err();
    assert!(error.text().contains("티켓 사본을 뜨지 못했습니다"), "{}", error.text());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(14464));
    assert_eq!(w.tickets(UPDATE).len(), 3);
}

// ── 닌텐도 서버에서 받기(FakePlat의 http/ 폴더가 서버 노릇을 한다) ─────────
const NUS_CONTENT_ID: u32 = 9;

/// NNID 설정(v3072)의 서버 파일(TMD·티켓·콘텐츠)을 만들어 흉내 서버에 두고, 패치 묶음에 그 해시를 적은 본체.
fn nus_world() -> (World, Vec<u8>) {
    let w = World::new();
    let content: Vec<u8> = (0..4000u32).map(|i| (i * 7) as u8).collect();
    let mut tmd = vec![0u8; 0xB04 + 0x30];
    tmd[..4].copy_from_slice(&[0, 1, 0, 4]);
    tmd[0x18C..0x194].copy_from_slice(&NNID.to_be_bytes());
    tmd[0x1DC..0x1DE].copy_from_slice(&3072u16.to_be_bytes());
    tmd[0x1DE..0x1E0].copy_from_slice(&1u16.to_be_bytes());
    tmd[0xB04..0xB08].copy_from_slice(&NUS_CONTENT_ID.to_be_bytes());
    tmd[0xB0A..0xB0C].copy_from_slice(&1u16.to_be_bytes()); // 암호화된 콘텐츠(서버 원본처럼)
    tmd[0xB0C..0xB14].copy_from_slice(&(content.len() as u64).to_be_bytes());
    tmd[0xB14..0xB34].copy_from_slice(&sha256(&content));
    let ca = vec![0xCA; 0x400];
    tmd.extend_from_slice(&[0xC9; 0x300]);
    tmd.extend_from_slice(&ca);
    let mut cetk = loose_ticket(NNID, 0x33);
    cetk.extend_from_slice(&[0x55; 0x300]);
    cetk.extend_from_slice(&ca);
    let index = String::from_utf8(get(&join(&w.pkg, "index.txt"))).unwrap();
    let pins = format!(
        "T {NNID:016X} 3072 N {} NNID Settings\nt {} {} {} {}\nc {NUS_CONTENT_ID:08x} 0 {} {}\n",
        content.len(),
        tmd.len(),
        hex(&sha256(&tmd)),
        cetk.len(),
        hex(&sha256(&cetk)),
        content.len(),
        hex(&sha256(&content))
    );
    put(&join(&w.pkg, "index.txt"), index.replace(&format!("T {NNID:016X} 3072 N 1000 NNID Settings\n"), &pins).as_bytes());
    for (name, data) in [("tmd.3072".to_string(), &tmd), ("cetk".to_string(), &cetk), (format!("{NUS_CONTENT_ID:08x}"), &content)] {
        put(&w.server_file(&name), data);
    }
    put(&join(&w.console, "http-log.txt"), b"");
    (w, content)
}

#[test]
fn selftest_asks_the_servers_only_when_chosen_and_only_once() {
    let (w, _) = nus_world();
    let run = |w: &World, network: bool| -> String {
        let (tool, mut plat) = w.tool("s");
        let (path, _) = crate::core::selftest::run(&w.sd, &tool.pkg, &mut plat, &[], "20260102-030405", network, &Quiet).unwrap();
        String::from_utf8(get(&path)).unwrap()
    };
    let gets = |log: &[String]| log.iter().filter(|l| l.starts_with("GET")).count();
    // 고르지 않으면 붙지 않는다
    let text = run(&w, false);
    assert!(!text.contains("[서버 연결]"), "{text}");
    assert_eq!(gets(&w.net_log()), 0);
    // 고르면 TMD 하나를 받아 닌텐도 원본 해시와 견주고 통신을 닫는다(받은 것은 SD에 두지 않는다)
    let text = run(&w, true);
    assert!(text.contains(&format!("NUS {NNID:016X} tmd.3072 받음")) && text.contains("닌텐도 원본 해시와 같음"), "{text}");
    assert!(text.contains("시드 서버: 시드 암호화 앱이 패키지에 없음"), "{text}");
    let log = w.net_log();
    assert!(gets(&log) == 1 && log.iter().any(|l| l.starts_with("CLOSE")), "{log:?}");
    assert!(w.downloads().is_empty());
    // 다른 것을 받으면(Nimbus 등이 다른 서버로 보냄) 다르다고 적는다
    put(&w.server_file("tmd.3072"), b"not the tmd");
    let text = run(&w, true);
    assert!(text.contains("다름(다른 서버로 갔을 수 있음)"), "{text}");
    w.net_log();
    // 연결 없음: 실패를 적고 다시 시도하지 않는다
    put(&join(&w.console, "offline"), b"");
    let text = run(&w, true);
    assert!(text.contains("받지 못함"), "{text}");
    assert_eq!(gets(&w.net_log()), 1);
}

/// 온라인 접속 진단(docs/SHOP.md T83): 읽기만 하고, 게임 서버 인증은 고른 때만 한 번 묻는다. 계정 ID·토큰은 적지 않는다.
#[test]
fn netdiag_reads_only_and_asks_the_game_server_once_when_chosen() {
    let (w, _) = nus_world();
    let run = |w: &World, server: bool| -> (String, String) {
        let mut plat = FakePlat::new(&w.console);
        let (path, verdict) = crate::core::netdiag::run(&w.sd, &mut plat, &["기종: 시험".to_string()], "20260102-030405", server, &Quiet).unwrap();
        assert!(path.ends_with("k3ee/netdiag-20260102-030405.txt"), "{path}");
        let text = String::from_utf8(get(&path)).unwrap();
        assert!(text.contains("[읽기]\r\n") && text.contains(&verdict) && text.contains("기종: 시험"), "{text}");
        (text, verdict)
    };
    let asked = |log: &[String]| log.iter().filter(|l| l.starts_with("GAMEAUTH")).collect::<Vec<_>>().len();
    let settings = |w: &World, lines: &str| put(&join(&w.console, "netdiag.txt"), lines.as_bytes());
    // 읽을 것이 없는 본체: 읽지 못한 것은 그렇게 적고, 고르지 않으면 서버에 묻지 않는다
    let (text, verdict) = run(&w, false);
    assert!(text.contains("프록시: 안 씀") && text.contains("친구 서버 접속: 읽지 못함") && text.contains("서버: 읽지 못함"), "{text}");
    assert!(text.contains("서버 계정(NNID·PNID) 연결: 읽지 못함") && !text.contains("[게임 서버 인증]"), "{text}");
    assert!(verdict.contains("시험하지 않았습니다"), "{verdict}");
    assert_eq!(asked(&w.net_log()), 0);
    // 프록시를 거치는 Pretendo 계정: 읽은 값을 적고, 고르면 배지 뽑기 센터 서버 번호로 한 번만 묻는다
    let state = "proxy.host=proxy.example\nproxy.port=8080\nproxy.auth=1\nfrd.online=1\nfrd.account=2\nfrd.server=1,0,1\n\
                 act.count=2\nact.slot=2\nact.linked=1\nact.country=US\nact.timezone=America/New_York\nact.server=0,0,1\n\
                 act.friends_account=2\nact.committed=1\nact.last_auth=0\n";
    settings(&w, &format!("{state}auth.request=0\nauth.http=200\nauth.nasc=1\nauth.address=192.0.2.7\nauth.port=60000\nauth.token_len=172\n"));
    let (text, verdict) = run(&w, true);
    assert!(text.contains("프록시: 씀 proxy.example:8080 (사용자 인증 있음)"), "{text}");
    assert!(text.contains("친구 서버 접속: 됨   친구 계정: 2 (Nimbus가 만든 Pretendo용)"), "{text}");
    assert!(text.contains("서버: NASC 환경 1(시험용: Nimbus가 Pretendo로 돌리는 주소), 친구 서버 종류 0·번호 1"), "{text}");
    assert!(text.contains("계정 수 2   지금 계정 칸 2   서버 계정(NNID·PNID) 연결: 됨"), "{text}");
    assert!(text.contains("국가: US   시간대: America/New_York") && text.contains("마지막 인증 결과: 00000000"), "{text}");
    assert!(text.contains("서버 번호 00134600") && text.contains("바로 돌아온 결과: 00000000 (받아들여짐)"), "{text}");
    assert!(text.contains("HTTP 200, NASC 결과 1, 주소 192.0.2.7:60000, 토큰 있음(172자)"), "{text}");
    assert!(verdict.contains("주소와 토큰을 받았습니다") && !verdict.starts_with("실패"), "{verdict}");
    // 게임처럼 앱 SDK 버전을 먼저 알린다: 알리지 않으면 friends 모듈이 옛 앱으로 보고 D8A0C402로 바로 거절한다(2026-12-14 실기)
    assert_eq!(w.net_log(), vec!["GAMEAUTH 00134600 sdk 0B0002C8".to_string()]);
    assert!(text.contains("앱 SDK 버전 0B0002C8을 먼저 알림"), "{text}");
    // 서버가 주소 없는 답을 줌
    settings(&w, &format!("{state}auth.request=0\nauth.http=200\nauth.nasc=109\n"));
    let (text, verdict) = run(&w, true);
    assert!(text.contains("HTTP 200, NASC 결과 109, 주소 없음, 토큰 없음"), "{text}");
    assert!(verdict.starts_with("실패: 서버가 게임 서버 주소를 주지 않았습니다"), "{verdict}");
    // friends 모듈이 바로 거절(오류 번호가 있으면 화면에 나오는 꼴로 적는다), 다른 요청 처리 중, 답이 오지 않음, 답을 읽지 못함
    settings(&w, &format!("{state}auth.request=C8A0C7EA\nauth.error_code=20123\n"));
    let (text, verdict) = run(&w, true);
    assert!(text.contains("바로 돌아온 결과: C8A0C7EA (거절, 오류 번호 002-0123)") && !text.contains("답(") && !text.contains("답:"), "{text}");
    assert!(verdict.starts_with("실패: friends 모듈이 요청을 바로 거절했습니다"), "{verdict}");
    settings(&w, &format!("{state}auth.request=C8A0C7F0\n"));
    assert!(run(&w, true).1.contains("다른 요청을 처리 중"));
    // SDK 버전을 알리지 않은 앱에만 나오는 거절은 게임의 실패로 읽지 않는다
    settings(&w, &format!("{state}auth.request=D8A0C402\n"));
    let verdict = run(&w, true).1;
    assert!(verdict.contains("옛 SDK 앱") && !verdict.starts_with("실패"), "{verdict}");
    settings(&w, &format!("{state}auth.request=0\nauth.timeout=1\n"));
    let (text, verdict) = run(&w, true);
    assert!(text.contains("기다렸으나 오지 않음") && verdict.starts_with("실패: friends 모듈의 답이 오지 않았습니다"), "{text}");
    settings(&w, &format!("{state}auth.request=0\nauth.data_error=D8A0C7F8\n"));
    let (text, verdict) = run(&w, true);
    assert!(text.contains("읽지 못함(결과 D8A0C7F8)") && verdict.starts_with("실패: friends 모듈이 받아 둔 답을 읽지 못했습니다"), "{text}");
    // 한 번 실행에 한 번씩만 물었다(다시 시도하지 않는다)
    assert_eq!(asked(&w.net_log()), 6);
    // 읽지 못한 무리가 있으면 첫 결과 코드를 적는다
    settings(&w, "proxy.error=D8E06406\nfrd.error=D8A0C7F8\nact.error=C8A0CFEF\nact.linked=0\n");
    let (text, _) = run(&w, false);
    assert!(text.contains("프록시: 읽지 못함(결과 D8E06406)") && text.contains("friends 모듈에서 읽지 못한 것이 있음(첫 결과 D8A0C7F8)"), "{text}");
    assert!(text.contains("연결: 안 됨") && text.contains("계정 모듈에서 읽지 못한 것이 있음(첫 결과 C8A0CFEF)"), "{text}");
    // 멈춤: 서버에 묻기 전에 멈추면 묻지 않는다
    struct Stopped;
    impl Report for Stopped {
        fn log(&self, _: &str) {}
        fn step(&self, _: &str) {}
        fn progress(&self, _: u64, _: u64) {}
        fn cancelled(&self) -> bool {
            true
        }
    }
    let mut plat = FakePlat::new(&w.console);
    assert_eq!(crate::core::netdiag::run(&w.sd, &mut plat, &[], "20260102-030406", true, &Stopped).unwrap_err(), Fail::Cancelled);
    assert_eq!(asked(&w.net_log()), 0);
    assert!(!util::exists(&format!("{}/k3ee/netdiag-20260102-030406.txt", w.sd)));
}

impl World {
    fn server_file(&self, name: &str) -> String {
        let host_path = crate::core::cdn::base().strip_prefix("http://").unwrap();
        format!("{}/http/{host_path}/{NNID:016X}/{name}", self.console)
    }

    /// 흉내 서버의 기록을 읽고 비운다.
    fn net_log(&self) -> Vec<String> {
        let path = join(&self.console, "http-log.txt");
        let text = String::from_utf8(get(&path)).unwrap();
        put(&path, b"");
        text.lines().map(str::to_string).collect()
    }

    fn downloads(&self) -> Vec<String> {
        util::list_dir(&format!("{}/k3ee/downloads", self.sd)).unwrap_or_default().into_iter().map(|e| e.name).collect()
    }
}

fn obtain_nnid(tool: &mut Tool, plat: &mut FakePlat, report: &dyn Report) -> Result<(), Fail> {
    let wants = tool.missing(&tool.closure(tool.pkg.find_feature("nnid").unwrap()));
    assert_eq!(wants.iter().map(|w| w.tid).collect::<Vec<_>>(), vec![NNID]);
    tool.obtain_titles(&wants, plat, report)
}

#[test]
fn downloads_all_before_installing_and_removes_the_download_afterwards() {
    let (w, _) = nus_world();
    let (mut tool, mut plat) = w.tool("s");
    let want = tool.missing(&tool.closure(0)).remove(0);
    assert!(tool.fetchable(&want).is_some());
    let logs = Logs::default();
    obtain_nnid(&mut tool, &mut plat, &logs).unwrap();
    assert_eq!(plat.title_version(Media::Nand, NNID), Some(3072));
    let lines = logs.0.borrow().clone();
    assert!(lines.iter().any(|l| l.starts_with("받음: NNID Settings v3072")), "{lines:?}");
    assert!(lines.iter().any(|l| l.contains("설치: ") && l.contains("닌텐도 원본과 같음")), "{lines:?}");
    // 받기 셋 → 통신 닫기 → 설치. 다시 묻지 않는다
    let log = w.net_log();
    assert_eq!(log.len(), 5, "{log:?}");
    assert!(log[0].ends_with("/tmd.3072") && log[1].ends_with("/cetk") && log[2].ends_with("/00000009"), "{log:?}");
    assert_eq!((log[3].as_str(), log[4].as_str()), ("CLOSE", "INSTALL 000400100002C000"));
    assert!(w.downloads().is_empty() && !util::exists(&format!("{}/k3ee/downloads", w.sd))); // 설치한 뒤 지웠다
    assert_eq!(status(&tool, "nnid"), Status::Off);
    enable(&mut tool, &mut plat, "nnid").unwrap();
    assert_eq!(status(&tool, "nnid"), Status::On);
}

#[test]
fn a_failed_download_leaves_the_console_as_it_was() {
    let (w, content) = nus_world();
    let refused = |what: &str| -> (String, Vec<String>) {
        let (mut tool, mut plat) = w.tool("s");
        let error = obtain_nnid(&mut tool, &mut plat, &Quiet).unwrap_err().text().to_string();
        assert_eq!(plat.title_version(Media::Nand, NNID), None, "{what}");
        assert!(!util::exists(&format!("{}/k3ee/downloads", w.sd)), "{what}: {:?}", w.downloads()); // 쓰던 파일(.part)도, 빈 폴더도 남지 않는다
        let log = w.net_log();
        assert!(!log.iter().any(|l| l.starts_with("INSTALL")), "{what}: {log:?}");
        assert_eq!(log.last().map(String::as_str), Some("CLOSE"), "{what}: {log:?}"); // 실패해도 통신을 닫는다
        (error, log)
    };
    // 콘텐츠가 원본과 한 바이트 다르다
    let mut bad = content.clone();
    bad[1234] ^= 1;
    put(&w.server_file("00000009"), &bad);
    let (error, log) = refused("damaged");
    assert!(error.contains("닌텐도 원본과 다릅니다") && error.contains("NNID Settings"), "{error}");
    assert_eq!(log.len(), 4);
    // 서버가 더 긴 것을 준다
    let mut long = content.clone();
    long.push(0);
    put(&w.server_file("00000009"), &long);
    assert!(refused("long").0.contains("원본보다 큽니다"));
    put(&w.server_file("00000009"), &content);
    // 서버 오류: 한 번만 묻고 멈춘다(다시 시도하지 않는다)
    w.flag("http-status");
    put(&join(&w.console, "http-status"), b"503");
    let (error, log) = refused("503");
    assert!(error.contains("HTTP 503"), "{error}");
    assert_eq!(log.iter().filter(|l| l.starts_with("GET")).count(), 1, "{log:?}");
    put(&join(&w.console, "http-status"), b"404");
    assert!(refused("404").0.contains("cias 폴더"));
    util::remove_file(&join(&w.console, "http-status")).unwrap();
    // 형식이 틀린 응답(조각 전송), 아무것도 오지 않음(20초): 한 번 묻고 멈춘다
    put(&join(&w.console, "http-raw"), b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n");
    let (error, log) = refused("chunked");
    assert!(error.contains("transfer-encoding"), "{error}");
    assert_eq!(log.iter().filter(|l| l.starts_with("GET")).count(), 1, "{log:?}");
    util::remove_file(&join(&w.console, "http-raw")).unwrap();
    w.flag("http-stall");
    assert!(refused("stall").0.contains("응답이 끊겼습니다"));
    util::remove_file(&join(&w.console, "http-stall")).unwrap();
    // 무선은 붙어 있다는데 서버에 닿지 않는다(이름을 찾지 못함): 한 번 묻고 멈춘다
    w.flag("no-route");
    let (error, log) = refused("no route");
    assert!(error.contains("연결하지 못했습니다(이름을 찾지 못함"), "{error}");
    assert_eq!(log.iter().filter(|l| l.starts_with("GET")).count(), 1, "{log:?}");
    util::remove_file(&join(&w.console, "no-route")).unwrap();
    // 붙기 전에 막는 것: 서버에 묻지도 않는다
    for (flag, word) in [("offline", "인터넷에 연결돼 있지 않습니다"), ("battery-low", "배터리"), ("free", "빈 공간")] {
        if flag == "free" {
            put(&join(&w.console, "free"), b"1000000");
        } else {
            w.flag(flag);
        }
        let (error, log) = refused(flag);
        assert!(error.contains(word), "{flag}: {error}");
        assert_eq!(log, vec!["CLOSE".to_string()], "{flag}");
        util::remove_file(&join(&w.console, flag)).unwrap();
    }
    // 고친 뒤에는 된다
    let (mut tool, mut plat) = w.tool("s");
    obtain_nnid(&mut tool, &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Nand, NNID), Some(3072));
}

#[test]
fn a_cia_on_the_sd_card_is_used_without_going_online() {
    let (w, _) = nus_world();
    put(&format!("{}/cias/nnid.cia", w.sd), &plain_cia(NNID, 3072, &[(0, b"nnid settings app".to_vec())]));
    let (mut tool, mut plat) = w.tool("s");
    obtain_nnid(&mut tool, &mut plat, &Quiet).unwrap();
    assert_eq!(plat.title_version(Media::Nand, NNID), Some(3072));
    assert_eq!(w.net_log(), vec!["INSTALL 000400100002C000".to_string()]);
    assert!(util::exists(&format!("{}/cias/nnid.cia", w.sd))); // 사용자의 파일은 지우지 않는다
}

#[test]
fn a_kept_download_is_checked_again_and_replaced_when_damaged() {
    let (w, _) = nus_world();
    // 받아만 두고(설치 전에 멈춘 것처럼) 다시 고른다: 받지 않고, 처음부터 끝까지 다시 확인한 뒤 설치한다
    let (tool, mut plat) = w.tool("s");
    let title = &tool.pkg.titles[tool.pkg.find_title(NNID).unwrap()];
    let paths = crate::core::cdn::download(&w.sd, &[title], &mut plat, &Quiet).unwrap();
    assert_eq!(w.downloads(), vec!["000400100002C000-v3072.cia".to_string()]);
    let kept = get(&paths[0]);
    w.net_log();
    let (mut tool, mut plat) = w.tool("s");
    obtain_nnid(&mut tool, &mut plat, &Quiet).unwrap();
    assert_eq!(w.net_log(), vec!["INSTALL 000400100002C000".to_string()]);
    assert!(w.downloads().is_empty());

    // 받아 둔 파일이 그사이 손상됐다: 지우고 새로 받는다
    util::remove_tree(&format!("{}/titles/N/{NNID:016X}", w.console)).unwrap();
    let mut broken = kept.clone();
    let at = broken.len() - 10;
    broken[at] ^= 1;
    put(&paths[0], &broken);
    let (mut tool, mut plat) = w.tool("s");
    let logs = Logs::default();
    obtain_nnid(&mut tool, &mut plat, &logs).unwrap();
    assert!(logs.0.borrow().iter().any(|l| l.contains("새로 받습니다")), "{:?}", logs.0.borrow());
    let log = w.net_log();
    assert_eq!(log.iter().filter(|l| l.starts_with("GET")).count(), 3, "{log:?}");
    assert_eq!(log.last().map(String::as_str), Some("INSTALL 000400100002C000"));
    assert_eq!(plat.title_version(Media::Nand, NNID), Some(3072));
}

// ── 한꺼번에 켜기 ───────────────────────────────────────────────────────────────────

fn ids(tool: &Tool, list: &[usize]) -> Vec<String> {
    list.iter().map(|&i| tool.pkg.features[i].id.clone()).collect()
}

fn features(tool: &Tool, list: &[&str]) -> Vec<usize> {
    list.iter().map(|id| tool.pkg.find_feature(id).unwrap()).collect()
}

#[test]
fn batch_downloads_everything_first_then_installs_and_enables_one_at_a_time() {
    let (w, _) = nus_world();
    let (mut tool, mut plat) = w.tool("s");
    // 권장 표시: 권장(r) 가운데 켤 수 있는 것만
    assert_eq!(ids(&tool, &tool.recommended_marks()), vec!["nnid"]);
    let marks = features(&tool, &["mcopy", "act-language"]);
    let logs = Logs::default();
    let batch = tool.plan_batch(&marks, &mut plat, &logs);
    assert_eq!(ids(&tool, &batch.features), vec!["mcopy", "act-language"]);
    assert!(batch.skipped.is_empty() && batch.found.is_empty());
    // mcopy가 기대는 nnid의 소프트까지 계획에 든다(계획은 읽기만 한다)
    assert_eq!(batch.fetch.iter().map(|&t| tool.pkg.titles[t].tid).collect::<Vec<_>>(), vec![NNID]);
    assert!(w.net_log().is_empty());
    assert_eq!(tool.enable_batch(&batch, &mut plat, &logs).unwrap(), 0);
    // 받기 → 통신 닫기 → 설치. 겹쳐 돌리지 않는다
    let log = w.net_log();
    assert_eq!(log.iter().filter(|l| l.starts_with("GET")).count(), 3, "{log:?}");
    assert_eq!(&log[3..], &["CLOSE".to_string(), "INSTALL 000400100002C000".to_string()]);
    for id in ["nnid", "mcopy", "act-language"] {
        assert_eq!(status(&tool, id), Status::On, "{id}");
    }
    assert!(w.downloads().is_empty());
    let lines = logs.0.borrow().clone();
    let at = |prefix: &str| lines.iter().position(|l| l.starts_with(prefix)).unwrap_or_else(|| panic!("{prefix}: {lines:?}"));
    assert!(at("받음: ") < at("(1/2) microSD 관리") && at("(1/2) microSD 관리") < at("설치: ") && at("설치: ") < at("(2/2) 계정 언어"), "{lines:?}");
    assert!(lines.last().unwrap().starts_with("한꺼번에 켜기를 마쳤습니다(2개)"), "{lines:?}");
    // 다 켜졌으니 더 표시할 것이 없다
    assert!(!tool.markable(marks[0]) && tool.recommended_marks().is_empty());
}

#[test]
fn a_download_kept_by_a_stopped_run_is_used_by_the_next_run_without_restarting() {
    let (w, _) = nus_world();
    let (mut tool, mut plat) = w.tool("s");
    let nnid = features(&tool, &["nnid"]);
    let batch = tool.plan_batch(&nnid, &mut plat, &Quiet); // SD의 CIA 목록을 훑어 둔다(비어 있음)
    assert_eq!(tool.state.cias.as_deref().map(<[_]>::len), Some(0));
    w.flag("http-status");
    put(&join(&w.console, "http-status"), b"503");
    assert!(tool.enable_batch(&batch, &mut plat, &Quiet).is_err());
    assert!(tool.state.cias.is_none()); // 받다가 멈추면 훑어 둔 목록을 버린다
    util::remove_file(&join(&w.console, "http-status")).unwrap();
    // 멈추기 전에 끝까지 받아 둔 파일이 있는 것과 같다(다른 도구 인스턴스로 받아 둠)
    let (other, mut other_plat) = w.tool("s");
    let title = &other.pkg.titles[other.pkg.find_title(NNID).unwrap()];
    crate::core::cdn::download(&w.sd, &[title], &mut other_plat, &Quiet).unwrap();
    w.net_log();
    // 같은 도구로 다시 하면: SD를 다시 훑어 남은 파일을 찾고, 서버에 묻지 않고 확인한 뒤 설치한다
    let batch = tool.plan_batch(&nnid, &mut plat, &Quiet);
    assert!(batch.fetch.is_empty() && batch.found.len() == 1, "{batch:?}");
    tool.enable_batch(&batch, &mut plat, &Quiet).unwrap();
    assert_eq!(w.net_log(), vec!["INSTALL 000400100002C000".to_string()]);
    assert_eq!(status(&tool, "nnid"), Status::On);
}

#[test]
fn batch_leaves_out_what_cannot_be_obtained_and_says_why() {
    let w = World::new(); // 서버에서 받을 수 있는 타이틀이 없다(원본 해시 없음)
    let (mut tool, mut plat) = w.tool("s");
    let marks = features(&tool, &["nnid", "act-language"]);
    let batch = tool.plan_batch(&marks, &mut plat, &Quiet);
    assert_eq!(ids(&tool, &batch.features), vec!["act-language"]);
    assert_eq!(batch.skipped.len(), 1);
    assert!(batch.skipped[0].1.contains("CIA 파일이 SD 카드에 없습니다"), "{}", batch.skipped[0].1);
    tool.enable_batch(&batch, &mut plat, &Quiet).unwrap();
    assert_eq!(status(&tool, "act-language"), Status::On);
    assert_eq!(status(&tool, "nnid"), Status::Blocked);
    // 켜진 기능과 이 본체에서 못 쓰는 기능은 다시 계획해도 빠진다
    let again = tool.plan_batch(&marks, &mut plat, &Quiet);
    assert!(again.features.is_empty());
    assert!(again.skipped.iter().any(|(i, why)| tool.pkg.features[*i].id == "act-language" && why.contains("이미 켜져")));
    // 구형 본체: New 3DS 전용은 표시할 수 없고 권장 표시에도 들지 않는다
    let mut old = Tool::new(Env::new(&w.sd, "s"), Package::load(&w.pkg).unwrap(), true, false);
    old.scan(&mut plat, false, &Quiet).unwrap();
    assert!(!old.markable(old.pkg.find_feature("mcopy").unwrap()));
}

#[test]
fn batch_stops_at_a_failure_and_keeps_what_was_already_done() {
    // 받기에서 실패: 본체도 패치도 그대로다(먼저 켤 차례였던 기능도 켜지 않는다)
    let (w, _) = nus_world();
    w.flag("http-status");
    put(&join(&w.console, "http-status"), b"503");
    let (mut tool, mut plat) = w.tool("s");
    let marks = features(&tool, &["act-language", "mcopy"]);
    let batch = tool.plan_batch(&marks, &mut plat, &Quiet);
    let error = tool.enable_batch(&batch, &mut plat, &Quiet).unwrap_err();
    assert!(error.text().contains("HTTP 503"), "{}", error.text());
    assert_eq!(status(&tool, "act-language"), Status::Off);
    assert_eq!(plat.title_version(Media::Nand, NNID), None);
    let log = w.net_log();
    assert_eq!(log.iter().filter(|l| l.starts_with("GET")).count(), 1, "{log:?}"); // 한 번 묻고 멈춘다
    assert!(!log.iter().any(|l| l.starts_with("INSTALL")), "{log:?}");

    // 둘째 기능의 설치에서 실패(SD의 CIA가 손상됨): 첫째 기능은 켜진 채 남고, 어느 기능에서 멈췄는지 알린다
    let w = World::new();
    let mut data = plain_cia(NNID, 3072, &[(0, vec![5u8; 3000])]);
    let at = data.len() - 100;
    data[at] ^= 1;
    put(&format!("{}/cias/nnid.cia", w.sd), &data);
    let (mut tool, mut plat) = w.tool("s");
    let marks = features(&tool, &["act-language", "nnid"]);
    let batch = tool.plan_batch(&marks, &mut plat, &Quiet);
    assert_eq!(ids(&tool, &batch.features), vec!["act-language", "nnid"]);
    let error = tool.enable_batch(&batch, &mut plat, &Quiet).unwrap_err();
    assert!(error.text().starts_with("닌텐도 네트워크 ID 설정: "), "{}", error.text());
    assert_eq!(status(&tool, "act-language"), Status::On);
    assert_eq!(plat.title_version(Media::Nand, NNID), None);
    assert!(tool.markable(marks[1])); // 고친 뒤 다시 할 수 있게 표시할 수 있는 채로 남는다

    // 멈춤(B): 다음 기능으로 넘어가지 않는다
    struct Stop;
    impl Report for Stop {
        fn log(&self, _: &str) {}
        fn step(&self, _: &str) {}
        fn progress(&self, _: u64, _: u64) {}
        fn cancelled(&self) -> bool {
            true
        }
    }
    let w = World::new();
    let (mut tool, mut plat) = w.tool("s");
    let batch = tool.plan_batch(&features(&tool, &["act-language"]), &mut plat, &Quiet);
    assert!(matches!(tool.enable_batch(&batch, &mut plat, &Stop), Err(Fail::Cancelled)));
    assert_eq!(status(&tool, "act-language"), Status::Off);
}

// ── 공존 대상(사용자가 따로 설치한 다른 프로젝트: 닌텐도 존의 SatellaZone) ─────────────────────────

const ZONE: u64 = 0x0004001000020B00;
const ZONE_MSG: &str = "romfs/messages/US_English/mars.msbt";
const ZONE_PAGE: &str = "romfs/www/ko/offline.html";
const ZONE_DETECT: &str = "romfs/www/SatellaZone/index.html";
const KO_MSG: &[u8] = b"korean messages";
const KO_PAGE: &[u8] = b"korean offline page";
const SZ_PAGE: &[u8] = b"korean offline page with an entrance to the pack";
const THEIRS_LITE: &[u8] = b"their messages (lite)";
const MERGED_LITE: &[u8] = b"korean messages fitted to lite";
const THEIRS_HQ: &[u8] = b"their messages (hq)";
const MERGED_HQ: &[u8] = b"korean messages fitted to hq, longer";

impl World {
    /// 닌텐도 존 모듈(문구·페이지 파일)과 공존 대상, 그 기능을 패키지에 더한다.
    fn add_zone(&self) {
        let index_path = join(&self.pkg, "index.txt");
        let mut index = String::from_utf8(get(&index_path)).unwrap();
        let file = |path: &str, data: &[u8]| {
            put(&format!("{}/files/nintendo-zone/{path}", self.pkg), data);
            format!("F {} {} {path}\n", data.len(), hex(&sha256(data)))
        };
        let alt = |theirs: Option<&[u8]>, data: &[u8], path: &str| {
            put(&format!("{}/alt/nintendo-zone/{}", self.pkg, hex(&sha256(data))), data);
            let theirs = theirs.map_or("-".to_string(), |t| hex(&sha256(t)));
            format!("a {theirs} {} {} {path}\n", data.len(), hex(&sha256(data)))
        };
        index += &format!("M nintendo-zone {ZONE:016X} {ZONE:016X} 1034 N 닌텐도 존\n");
        index += &file(ZONE_MSG, KO_MSG);
        index += &file(ZONE_PAGE, KO_PAGE);
        index += &format!("x {ZONE_DETECT} SatellaZone\n");
        index += &alt(None, SZ_PAGE, ZONE_PAGE);
        index += &alt(Some(THEIRS_LITE), MERGED_LITE, ZONE_MSG);
        index += &alt(Some(THEIRS_HQ), MERGED_HQ, ZONE_MSG);
        index += "E zone-patch - 닌텐도 존 뷰어\nP nintendo-zone -\n";
        put(&index_path, index.as_bytes());
        self.title(Media::Nand, ZONE, 1034);
    }

    /// 사용자가 SatellaZone을 설치한다(그쪽 페이지와, 우리와 겹치는 문구 파일).
    fn install_satellazone(&self, messages: &[u8]) {
        put(&self.luma(ZONE, ZONE_DETECT), b"<html>their start page</html>");
        put(&self.luma(ZONE, "romfs/www/SatellaZone/media/a.moflex"), b"their video");
        put(&self.luma(ZONE, ZONE_MSG), messages);
    }

    fn zone_sidecar(&self) -> String {
        self.luma(ZONE, &format!("{ZONE_MSG}.before-k3ee"))
    }
}

fn zone_status(w: &World, stamp: &str, deep: bool) -> Status {
    let (mut tool, mut plat) = w.tool(stamp);
    if deep {
        tool.scan(&mut plat, true, &Quiet).unwrap();
    }
    status(&tool, "zone-patch")
}

#[test]
fn companion_installed_first_is_kept_aside_and_restored_byte_for_byte() {
    let w = World::new();
    w.add_zone();
    w.install_satellazone(THEIRS_LITE);
    let (mut tool, mut plat) = w.tool("s1");
    // 그쪽 파일만 있는 자리는 켠 것으로 세지 않는다
    assert_eq!(status(&tool, "zone-patch"), Status::Off);
    let zone = tool.pkg.find_module("nintendo-zone").unwrap();
    assert!(tool.state.mods[zone].companion);
    assert_eq!(enable(&mut tool, &mut plat, "zone-patch").unwrap(), 0);
    assert_eq!(status(&tool, "zone-patch"), Status::On);
    assert_eq!(get(&w.luma(ZONE, ZONE_MSG)), MERGED_LITE);
    assert_eq!(get(&w.zone_sidecar()), THEIRS_LITE);
    assert_eq!(get(&w.luma(ZONE, ZONE_PAGE)), SZ_PAGE);
    assert_eq!(zone_status(&w, "s2", false), Status::On);
    assert_eq!(zone_status(&w, "s3", true), Status::On);

    // 끄면 그쪽 파일이 바이트 그대로 제자리에 돌아오고, 그쪽의 다른 파일은 건드리지 않는다
    let (mut tool, _plat) = w.tool("s4");
    tool.remove_all(&Quiet).unwrap();
    assert_eq!(status(&tool, "zone-patch"), Status::Off);
    assert_eq!(get(&w.luma(ZONE, ZONE_MSG)), THEIRS_LITE);
    assert!(!util::exists(&w.zone_sidecar()));
    assert!(!util::exists(&w.luma(ZONE, ZONE_PAGE)));
    assert!(!util::exists(&w.luma(ZONE, ".k3ee-manifest.json")));
    assert!(util::exists(&w.luma(ZONE, ZONE_DETECT)) && util::exists(&w.luma(ZONE, "romfs/www/SatellaZone/media/a.moflex")));
}

#[test]
fn companion_installed_updated_and_removed_after_enable_is_followed_by_repair() {
    let w = World::new();
    w.add_zone();
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "zone-patch").unwrap();
    assert_eq!((get(&w.luma(ZONE, ZONE_MSG)), get(&w.luma(ZONE, ZONE_PAGE))), (KO_MSG.to_vec(), KO_PAGE.to_vec()));

    // 켠 뒤에 SatellaZone을 설치했다(우리 문구 파일을 덮어씀): 손볼 곳으로 보이고, 점검하면 그쪽 파일을 보관하고 맞춘다
    w.install_satellazone(THEIRS_HQ);
    let (mut tool, mut plat) = w.tool("s2");
    assert_eq!(status(&tool, "zone-patch"), Status::Partial);
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    assert_eq!(status(&tool, "zone-patch"), Status::On);
    assert_eq!(get(&w.luma(ZONE, ZONE_MSG)), MERGED_HQ);
    assert_eq!(get(&w.zone_sidecar()), THEIRS_HQ);
    assert_eq!(get(&w.luma(ZONE, ZONE_PAGE)), SZ_PAGE);

    // 그쪽을 다른 판으로 다시 설치했다: 새 파일을 보관본으로 삼는다(옛 보관본은 이번 실행의 백업 폴더로)
    put(&w.luma(ZONE, ZONE_MSG), THEIRS_LITE);
    let (mut tool, mut plat) = w.tool("s3");
    assert_eq!(status(&tool, "zone-patch"), Status::Partial);
    tool.repair(&mut plat, &Quiet).unwrap();
    assert_eq!(get(&w.luma(ZONE, ZONE_MSG)), MERGED_LITE);
    assert_eq!(get(&w.zone_sidecar()), THEIRS_LITE);
    assert_eq!(get(&format!("{}/k3ee/backup/s3/luma/titles/{ZONE:016X}/{ZONE_MSG}.before-k3ee", w.sd)), THEIRS_HQ);

    // 그쪽을 지웠다(시작 페이지 폴더를 지움): 점검하면 표준 한국어 파일로 돌아가고 낡은 보관본을 치운다
    util::remove_tree(&w.luma(ZONE, "romfs/www/SatellaZone")).unwrap();
    let (mut tool, mut plat) = w.tool("s4");
    assert_eq!(status(&tool, "zone-patch"), Status::Partial);
    tool.repair(&mut plat, &Quiet).unwrap();
    assert_eq!(status(&tool, "zone-patch"), Status::On);
    assert_eq!((get(&w.luma(ZONE, ZONE_MSG)), get(&w.luma(ZONE, ZONE_PAGE))), (KO_MSG.to_vec(), KO_PAGE.to_vec()));
    assert!(!util::exists(&w.zone_sidecar()));
}

#[test]
fn unknown_companion_release_keeps_its_own_file() {
    let w = World::new();
    w.add_zone();
    let theirs: &[u8] = b"their messages from a release this package does not know";
    w.install_satellazone(theirs);
    let (mut tool, mut plat) = w.tool("s1");
    let logs = Logs::default();
    let index = tool.pkg.find_feature("zone-patch").unwrap();
    assert_eq!(tool.enable(index, &mut plat, &logs).unwrap(), 0);
    assert!(logs.0.borrow().iter().any(|l| l.contains("그쪽 파일을 그대로")), "{:?}", logs.0.borrow());
    assert_eq!(status(&tool, "zone-patch"), Status::On);
    assert_eq!(get(&w.luma(ZONE, ZONE_MSG)), theirs);
    assert!(!util::exists(&w.zone_sidecar()));
    assert_eq!(get(&w.luma(ZONE, ZONE_PAGE)), SZ_PAGE);
    assert_eq!(zone_status(&w, "s2", true), Status::On);
    let (mut tool, _plat) = w.tool("s3");
    tool.disable(index, &Quiet).unwrap();
    assert_eq!(status(&tool, "zone-patch"), Status::Off);
    assert_eq!(get(&w.luma(ZONE, ZONE_MSG)), theirs);
    assert!(!util::exists(&w.luma(ZONE, ZONE_PAGE)));
}

// ── 다른 프로젝트에 양보하는 경로(BadgeCade의 studio-stamp가 받는 배지 뽑기 센터 모델, docs/TESTING.md T63 7번) ──────

const BADGE: u64 = 0x0004000000153500;
const SEAL: &str = "romfs/region_USA/model/CrObSealNew.bch.szs";
const SEAL_DETECT: &str = "romfs/region_common/model/CrObSealNew.bch.szs";
const KO_SEAL: &[u8] = b"korean seal model";
const KO_TALK: &[u8] = b"korean talk picture";
const BC_SEAL: &[u8] = b"their studio stamp seal model";

impl World {
    fn add_badge(&self) {
        let index_path = join(&self.pkg, "index.txt");
        let mut index = String::from_utf8(get(&index_path)).unwrap();
        let file = |path: &str, data: &[u8]| {
            put(&format!("{}/files/badge/{path}", self.pkg), data);
            format!("F {} {} {path}\n", data.len(), hex(&sha256(data)))
        };
        index += &format!("M badge {BADGE:016X} {BADGE:016X} 5136 S 배지 뽑기 센터\n");
        index += &file(SEAL, KO_SEAL);
        index += &file("romfs/region_USA/talkpic/desk.sarc.szs", KO_TALK);
        index += &format!("x {SEAL_DETECT} BadgeCade studio-stamp\nh {SEAL}\n");
        index += "E badge - 배지 뽑기 센터\nP badge -\n";
        put(&index_path, index.as_bytes());
        self.title(Media::Sd, BADGE, 5136);
    }

    /// BadgeCade의 studio-stamp 켜기·끄기(그쪽 동작: 두 모델 파일을 받아 덮어쓰고, 끌 때 지운다)
    fn studio_stamp(&self, on: bool) {
        for path in [SEAL, SEAL_DETECT] {
            if on {
                put(&self.luma(BADGE, path), BC_SEAL);
            } else {
                std::fs::remove_file(self.luma(BADGE, path)).unwrap();
            }
        }
    }
}

#[test]
fn a_yielded_path_uses_their_file_whichever_comes_first() {
    // 그쪽이 먼저: 그쪽 모델을 그대로 두고 나머지만 올린다
    let w = World::new();
    w.add_badge();
    w.studio_stamp(true);
    let (mut tool, mut plat) = w.tool("s1");
    assert_eq!(enable(&mut tool, &mut plat, "badge").unwrap(), 0);
    assert_eq!(status(&tool, "badge"), Status::On);
    assert_eq!(get(&w.luma(BADGE, SEAL)), BC_SEAL);
    assert_eq!(get(&w.luma(BADGE, "romfs/region_USA/talkpic/desk.sarc.szs")), KO_TALK);
    assert_eq!(zone_like_status(&w, "s2", true), Status::On);
    // 그쪽을 끄면(그쪽 파일을 지움) 우리 모델이 빠진 것으로 보이고, 손보면 우리 것을 둔다
    w.studio_stamp(false);
    let (mut tool, mut plat) = w.tool("s3");
    assert_eq!(status(&tool, "badge"), Status::Partial);
    assert_eq!(tool.repair(&mut plat, &Quiet).unwrap(), 0);
    assert_eq!(get(&w.luma(BADGE, SEAL)), KO_SEAL);

    // 우리가 먼저: 그쪽이 덮어써도 손볼 곳이 아니고, 손보거나 꺼도 그쪽 파일을 바꾸거나 지우지 않는다(충돌도 아니다)
    w.studio_stamp(true);
    let (mut tool, mut plat) = w.tool("s4");
    assert_eq!(status(&tool, "badge"), Status::On);
    let logs = Logs::default();
    assert_eq!(tool.repair(&mut plat, &logs).unwrap(), 0);
    assert_eq!(get(&w.luma(BADGE, SEAL)), BC_SEAL);
    let (mut tool, _plat) = w.tool("s5");
    let index = tool.pkg.find_feature("badge").unwrap();
    assert_eq!(tool.disable(index, &Quiet).unwrap(), 0);
    assert_eq!(status(&tool, "badge"), Status::Off);
    assert_eq!((get(&w.luma(BADGE, SEAL)), get(&w.luma(BADGE, SEAL_DETECT))), (BC_SEAL.to_vec(), BC_SEAL.to_vec()));
    assert!(!util::exists(&w.luma(BADGE, "romfs/region_USA/talkpic/desk.sarc.szs")));

    // 손보기 없이 바로 꺼도(매니페스트에 우리 모델이 적힌 채) 그쪽 파일은 남기고 충돌로 세지 않는다
    let w = World::new();
    w.add_badge();
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "badge").unwrap();
    w.studio_stamp(true);
    let (mut tool, _plat) = w.tool("s2");
    let index = tool.pkg.find_feature("badge").unwrap();
    let logs = Logs::default();
    assert_eq!(tool.disable(index, &logs).unwrap(), 0, "{:?}", logs.0.borrow());
    assert_eq!(get(&w.luma(BADGE, SEAL)), BC_SEAL);
    assert!(logs.0.borrow().iter().any(|l| l.contains("BadgeCade studio-stamp의 파일")), "{:?}", logs.0.borrow());
}

fn zone_like_status(w: &World, stamp: &str, deep: bool) -> Status {
    let (mut tool, mut plat) = w.tool(stamp);
    if deep {
        tool.scan(&mut plat, true, &Quiet).unwrap();
    }
    status(&tool, "badge")
}

#[test]
fn companion_lines_are_checked() {
    let base = "k3ee-pkg 1\nbuild x\n! 1 1 1 1\nM z 0004001000020B00 0004001000020B00 1034 N 존\n\
F 3 1111111111111111111111111111111111111111111111111111111111111111 romfs/a.bin\nx romfs/www/S/index.html SatellaZone\n";
    let sha = "2222222222222222222222222222222222222222222222222222222222222222";
    let ok = format!("{base}a - 4 {sha} romfs/a.bin\n");
    let pkg = Package::parse("pkg", &ok).unwrap();
    let c = pkg.modules[0].companion.as_ref().unwrap();
    assert_eq!((c.name.as_str(), c.detect.as_str(), c.alts.len()), ("SatellaZone", "romfs/www/S/index.html", 1));
    assert!(!c.adopts("romfs/a.bin"));
    assert_eq!(pkg.alt_path(&pkg.modules[0], &c.alts[0]), format!("pkg/alt/z/{sha}"));
    assert!(Package::parse("pkg", &format!("{base}a - 4 {sha} romfs/b.bin\n")).is_err()); // 모듈에 없는 파일
    assert!(Package::parse("pkg", &format!("{ok}a - 4 {sha} romfs/a.bin\n")).is_err()); // 같은 조건 두 번
    assert!(Package::parse("pkg", &format!("{ok}a {sha} 4 {sha} romfs/a.bin\n")).is_err()); // 언제나와 조건부를 섞음
    assert!(Package::parse("pkg", &format!("{base}x romfs/other.html Other\n")).is_err()); // 공존 대상은 모듈마다 하나
    assert!(Package::parse("pkg", &base.replace("x romfs/www", "x ../www")).is_err());
    // 양보하는 경로: 모듈 파일이어야 하고, 두 번 적거나 바꿔 쓸 파일(a 줄)과 겹치면 안 된다
    let yielded = Package::parse("pkg", &format!("{base}h romfs/a.bin\n")).unwrap();
    assert!(yielded.modules[0].companion.as_ref().unwrap().yields("romfs/a.bin"));
    assert!(Package::parse("pkg", &format!("{base}h romfs/b.bin\n")).is_err());
    assert!(Package::parse("pkg", &format!("{base}h romfs/a.bin\nh romfs/a.bin\n")).is_err());
    assert!(Package::parse("pkg", &format!("{ok}h romfs/a.bin\n")).is_err());
    assert!(Package::parse("pkg", &format!("{base}h romfs/a.bin\na - 4 {sha} romfs/a.bin\n")).is_err());
}

// ── 우리 코드 패치가 있어야 Luma가 romfs를 쓰는 타이틀(전자 설명서 뷰어, docs/TESTING.md T64) ──────

const MANUAL: u64 = 0x000400300000AC02;
const MANUAL_FILE: &str = "romfs/k3/00027000";
const KO_MANUAL: &[u8] = b"korean manual pages";
const FRAG_HOOK: &[(u32, u8)] = &[(0x2F7D0, 0xE9), (0x2F7D1, 0x2D)];

impl World {
    fn add_manual(&self) {
        let index_path = join(&self.pkg, "index.txt");
        let mut index = String::from_utf8(get(&index_path)).unwrap();
        let data = ips(FRAG_HOOK);
        put(&format!("{}/frags/manual/all.ips", self.pkg), &data);
        put(&format!("{}/files/manual/{MANUAL_FILE}", self.pkg), KO_MANUAL);
        index += &format!("M manual {MANUAL:016X} {MANUAL:016X} 6144 N 전자 설명서 뷰어\n");
        index += &format!("F {} {} {MANUAL_FILE}\n", KO_MANUAL.len(), hex(&sha256(KO_MANUAL)));
        index += &format!("G all {} {}\nr all\n", data.len(), hex(&sha256(&data)));
        index += "E manual - 전자 설명서 한글화\nP manual *\n";
        put(&index_path, index.as_bytes());
        self.title(Media::Nand, MANUAL, 6144);
    }
}

#[test]
fn romfs_that_needs_our_code_is_never_left_without_it() {
    let w = World::new();
    w.add_manual();
    let (mut tool, mut plat) = w.tool("s1");
    assert_eq!(tool.pkg.modules[tool.pkg.find_module("manual").unwrap()].romfs_hook, 1);
    enable(&mut tool, &mut plat, "manual").unwrap();
    assert_eq!(status(&tool, "manual"), Status::On);
    assert_eq!(get(&w.luma(MANUAL, "code.ips")), ips(FRAG_HOOK));

    // 끌 때 치우지 못하는 파일(다른 프로젝트의 것)이 romfs에 남으면 코드 패치는 남긴다
    put(&w.luma(MANUAL, "romfs/k3/theirs.bin"), b"another project");
    let index = tool.pkg.find_feature("manual").unwrap();
    let logs = Logs::default();
    assert_eq!(tool.disable(index, &logs).unwrap(), 1);
    assert!(!util::exists(&w.luma(MANUAL, MANUAL_FILE)));
    assert_eq!(get(&w.luma(MANUAL, "code.ips")), ips(FRAG_HOOK));
    assert!(logs.0.borrow().iter().any(|l| l.starts_with("남김") && l.contains("code.ips")), "{:?}", logs.0.borrow());
    let st = &tool.state.feats[index];
    assert_eq!((st.status, st.held, st.reason.as_str()), (Status::Partial, true, crate::core::feature::HELD_TEXT));
    // 점검·손보기는 사용자가 끈 기능을 다시 켜지 않는다
    tool.repair(&mut plat, &Quiet).unwrap();
    assert!(!util::exists(&w.luma(MANUAL, MANUAL_FILE)));

    // 그 파일이 없어지면 그때 뺀다
    std::fs::remove_file(w.luma(MANUAL, "romfs/k3/theirs.bin")).unwrap();
    let (mut tool, _plat) = w.tool("s2");
    let index = tool.pkg.find_feature("manual").unwrap();
    assert_eq!(tool.disable(index, &Quiet).unwrap(), 0);
    assert!(!util::exists(&format!("{}/luma/titles/{MANUAL:016X}", w.sd)));
}

#[test]
fn romfs_is_not_written_when_the_hook_fragment_cannot_go_in() {
    let w = World::new();
    w.add_manual();
    put(&w.luma(MANUAL, "code.ips"), &ips(&[(0x2F7D0, 0x11)])); // 다른 프로젝트가 같은 자리를 다르게 고친다
    let (mut tool, mut plat) = w.tool("s");
    let index = tool.pkg.find_feature("manual").unwrap();
    let logs = Logs::default();
    assert_eq!(tool.enable(index, &mut plat, &logs).unwrap(), 1);
    assert!(!util::exists(&w.luma(MANUAL, MANUAL_FILE)), "코드 패치 없이 romfs만 올리면 설명서를 열 때 Luma가 멈춘다");
    assert_eq!(get(&w.luma(MANUAL, "code.ips")), ips(&[(0x2F7D0, 0x11)]));
    assert!(logs.0.borrow().iter().any(|l| l.starts_with("보류") && l.contains("교체 파일")), "{:?}", logs.0.borrow());
}

#[test]
fn romfs_left_without_its_code_is_shown_and_repaired() {
    let w = World::new();
    w.add_manual();
    let (mut tool, mut plat) = w.tool("s1");
    enable(&mut tool, &mut plat, "manual").unwrap();
    // 누가 code.ips만 지웠다(다른 앱, 손으로)
    std::fs::remove_file(w.luma(MANUAL, "code.ips")).unwrap();
    let (mut tool, mut plat) = w.tool("s2");
    let st = &tool.state.feats[tool.pkg.find_feature("manual").unwrap()];
    assert_eq!((st.status, st.unhooked), (Status::Partial, true));
    assert_eq!(st.reason, crate::core::feature::UNHOOKED_TEXT);
    tool.repair(&mut plat, &Quiet).unwrap();
    assert_eq!(status(&tool, "manual"), Status::On);
    assert_eq!(get(&w.luma(MANUAL, "code.ips")), ips(FRAG_HOOK));

    // 기록까지 사라져 켠 적이 없는 것으로 보여도 같다(romfs만 남은 상태는 손볼 것으로 보인다)
    std::fs::remove_file(w.luma(MANUAL, "code.ips")).unwrap();
    std::fs::remove_file(w.luma(MANUAL, ".k3ee-manifest.json")).unwrap();
    let (mut tool, mut plat) = w.tool("s3");
    let st = &tool.state.feats[tool.pkg.find_feature("manual").unwrap()];
    assert_eq!((st.status, st.enabled, st.unhooked), (Status::Partial, false, true));
    tool.repair(&mut plat, &Quiet).unwrap();
    assert_eq!(status(&tool, "manual"), Status::On);
    assert_eq!(get(&w.luma(MANUAL, MANUAL_FILE)), KO_MANUAL);
}

#[test]
fn romfs_hook_lines_are_checked() {
    let base = "k3ee-pkg 1\nbuild x\n! 1 1 1 1\nM v 000400300000AC02 000400300000AC02 6144 N 뷰어\n\
G all 9 1111111111111111111111111111111111111111111111111111111111111111\n";
    assert_eq!(Package::parse("pkg", &format!("{base}r all\n")).unwrap().modules[0].romfs_hook, 1);
    assert!(Package::parse("pkg", &format!("{base}r none\n")).is_err()); // 없는 조각
    assert!(Package::parse("pkg", &format!("{base}r all\nr all\n")).is_err()); // 두 번
    assert!(Package::parse("pkg", &format!("{}r all\n", base.replace("N 뷰어\n", "N 뷰어\nS -\n"))).is_err()); // 시스템 모듈
}

// ── 전원 차단 전수 시험 ─────────────────────────────────────────────────
// 설치와 되돌리기를 SD 쓰기·본체 명령 하나하나의 앞에서 끊어 본다(`util::cut_point`, 뒷정리 코드는 돌지 않는다).
// 끊긴 그 순간에 잃은 것이 없는지 보고, 다시 켠 도구로 화면과 같은 차례(계획 → 실행)를 끝까지 했을 때 본체가
// 끊기지 않은 경우(또는 설치 전)와 같은 상태가 되는지 본다. 흉내 본체의 명령 하나는 통째로 되거나 안 된 것으로 친다.

const DLC: u64 = 0x0004008C00027800;

#[derive(Clone, Debug, PartialEq, Eq)]
struct TitleState {
    tid: u64,
    version: Option<u16>,
    rom: Option<Vec<u8>>,
    tickets: Vec<(u64, Vec<u8>)>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Console {
    titles: Vec<TitleState>,
    saves: Vec<(String, Vec<u8>)>,
}

fn console(w: &World, tids: &[u64]) -> Console {
    let mut saves = Vec::new();
    for kind in ["system/00020278", "extdata/00000278"] {
        let dir = format!("{}/saves/{kind}", w.console);
        for (rel, _) in util::walk_files(&dir).unwrap_or_default() {
            saves.push((format!("{kind}/{rel}"), get(&join(&dir, &rel))));
        }
    }
    let titles = tids
        .iter()
        .map(|&tid| {
            let rom = format!("{}/titles/S/{tid:016X}/romfs/0.bin", w.console);
            TitleState { tid, version: FakePlat::new(&w.console).title_version(Media::Sd, tid), rom: util::exists(&rom).then(|| get(&rom)), tickets: w.tickets(tid) }
        })
        .collect();
    Console { titles, saves }
}

/// `run`을 돌리다 `after`번째 지점에서 끊는다. 끊겼으면 None.
fn cut_power<T>(after: u32, run: impl FnOnce() -> T) -> Option<T> {
    util::CUT_AFTER.with(|left| left.set(Some(after)));
    let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(run));
    util::CUT_AFTER.with(|left| left.set(None));
    match result {
        Ok(value) => Some(value),
        Err(why) if why.is::<util::PowerCut>() => None,
        Err(why) => std::panic::resume_unwind(why),
    }
}

/// 구입 티켓(본체 귀속)은 어느 순간에도 본체에 있거나, 바이트가 같은 사본이 SD에 있어야 한다.
fn purchased_tickets_kept(w: &World, start: &Console) -> Result<(), String> {
    for title in &start.titles {
        let now = w.tickets(title.tid);
        for (id, data) in title.tickets.iter().filter(|(_, d)| crate::core::ticket::parse(d).is_some_and(|h| h.console != 0)) {
            let copy = format!("{}/k3ee/tickets/{:016X}/{id:016X}-{}.tik", w.sd, title.tid, &hex(&sha256(data))[..8]);
            if !now.iter().any(|(i, d)| i == id && d == data) && !(util::exists(&copy) && get(&copy) == *data) {
                return Err(format!("구입 티켓 {id:016X}가 본체에도 SD에도 없다"));
            }
        }
    }
    Ok(())
}

/// 그 세이브 내용 그대로의(목록·해시가 맞는) 백업이 SD에 있다.
fn save_backed_up(w: &World, saves: &[(String, Vec<u8>)]) -> bool {
    let base = format!("{}/k3ee/save-backup/plaza", w.sd);
    util::list_dir(&base).unwrap_or_default().iter().filter(|e| e.is_dir && !e.name.contains('.')).any(|e| {
        let folder = join(&base, &e.name);
        savebak::verify(&folder, &Quiet).is_ok_and(|manifest| {
            manifest.files.len() == saves.len()
                && saves.iter().all(|(path, data)| {
                    let (kind, rest) = path.split_once('/').unwrap();
                    let inner = rest.split_once('/').unwrap().1; // "00020278/meet.dat" → "meet.dat"
                    util::read_file(&format!("{folder}/{kind}/{inner}"), 1 << 20).is_ok_and(|kept| kept == *data)
                })
        })
    })
}

fn finish_install(w: &World, stamp: &str) -> Result<(), String> {
    let (mut tool, mut plat) = w.tool(stamp);
    install_with(&mut tool, &mut plat, stamp)
}

/// 화면과 같은 차례(계획 → 설치)를 주어진 도구로 한다.
fn install_with(tool: &mut Tool, plat: &mut FakePlat, stamp: &str) -> Result<(), String> {
    let plan = forge::plan(tool, 0, plat, &Quiet);
    if !plan.problems.is_empty() {
        return Err(format!("설치 계획: {:?}", plan.problems));
    }
    forge::install(tool, 0, &plan, stamp, plat, &Quiet).map_err(|e| format!("설치: {}", e.text()))
}

/// 화면(ui.rs `forge_rollback`)과 같은 차례. `with_save`면 설치 전 세이브가 있을 때 ｢세이브도 설치 전으로｣를 고른다.
fn finish_rollback(w: &World, stamp: &str, with_save: bool) -> Result<(), String> {
    let (mut tool, mut plat) = w.tool(stamp);
    rollback_with(w, &mut tool, &mut plat, stamp, with_save)
}

fn rollback_with(w: &World, tool: &mut Tool, plat: &mut FakePlat, stamp: &str, with_save: bool) -> Result<(), String> {
    let plan = forge::rollback_plan(tool, 0, plat, &Quiet).map_err(|e| format!("되돌리기 계획: {}", e.text()))?;
    if plan.is_empty() {
        return Ok(());
    }
    let saved = forge::saved_before(&w.sd, &tool.pkg.forges[0]).filter(|_| with_save);
    forge::rollback(tool, 0, &plan, saved.as_deref(), stamp, plat, &Quiet).map_err(|e| format!("되돌리기: {}", e.text()))?;
    if forge::has_changes(tool, 0) {
        return Err("되돌린 뒤에도 되돌릴 것이 남았다".into());
    }
    Ok(())
}

/// 되돌린 뒤의 타이틀·티켓은 끊기지 않은 되돌리기의 결과(`baseline`)이거나 설치 전(`start`) 그대로여야 하고, 세이브는 `saves`여야 한다.
fn settled(now: &Console, baseline: &Console, start: &Console, saves: &[(String, Vec<u8>)]) -> Result<(), String> {
    let mut out = Vec::new();
    for ((title, base), first) in now.titles.iter().zip(&baseline.titles).zip(&start.titles) {
        if title != base && title != first {
            let ids = |t: &TitleState| t.tickets.iter().map(|(id, _)| format!("{id:X}")).collect::<Vec<_>>().join(",");
            out.push(format!(
                "{:016X}: 버전 {:?}·티켓 [{}](기대 {:?}·[{}] 또는 설치 전 {:?}·[{}], 내용·바이트까지)",
                title.tid, title.version, ids(title), base.version, ids(base), first.version, ids(first)
            ));
        }
    }
    if now.saves != saves {
        let names = |list: &[(String, Vec<u8>)]| list.iter().map(|(p, d)| format!("{p}:{}", d.len())).collect::<Vec<_>>().join(",");
        out.push(format!("세이브 [{}](기대 [{}], 바이트까지)", names(&now.saves), names(saves)));
    }
    if out.is_empty() { Ok(()) } else { Err(out.join(" / ")) }
}

fn make_pack_for(w: &World, tid: u64, official: u16, version: u16, name: &str, source_rom: &[u8], target: &[u8]) {
    let copy_len = 3000usize;
    let at = target.windows(copy_len).position(|win| win == &source_rom[1000..1000 + copy_len]).expect("목표에 원본 구간이 있어야 한다");
    let (head, tail) = (&target[..at], &target[at + copy_len..]);
    let packed = miniz_oxide::deflate::compress_to_vec_zlib(head, 6);
    let mut literals = packed.clone();
    literals.extend_from_slice(tail);
    let ops = [
        Op { kind: pack::OP_DEFLATE, source: 0, length: head.len() as u32, arg: packed.len() as u64 },
        Op { kind: pack::OP_COPY, source: 0, length: copy_len as u32, arg: 1000 },
        Op { kind: pack::OP_STORED, source: 0, length: tail.len() as u32, arg: 0 },
    ];
    let sources = [Source { tid, version: official, index: 0, media: Media::Sd, need: 4000 }];
    let probes = [Probe { source: 0, index: 0, length: 64, offset: 16, sha: sha256(&source_rom[16..80]) }];
    put(&format!("{}/k3ee/packs/{name}.k3k", w.sd), &pack::encode(tid, version, Media::Sd, Some(official), false, target, &sources, &probes, &ops, &literals));
}

/// 번호가 `id`인 서명 없는 공용 티켓.
fn numbered_ticket(tid: u64, id: u8, fill: u8) -> Vec<u8> {
    let mut data = loose_ticket(tid, fill);
    data[0x1D7] = id;
    data
}

/// 실제 구성과 같은 두 항목(업데이트 + 추가 콘텐츠). 업데이트에는 구입 티켓, 추가 콘텐츠에는 공용 티켓(번호 5)이 있다.
fn two_item_world() -> World {
    let (w, _) = owner_world(&[(ID_1, PERSONAL_1)]);
    let index = join(&w.pkg, "index.txt");
    let text = String::from_utf8(get(&index)).unwrap();
    let with_dlc = text.replace("업데이트\nu 9216\n", &format!("업데이트\nu 9216\nw {DLC:016X} S 32 0 추가 콘텐츠\nu 0\n"));
    assert_ne!(text, with_dlc);
    put(&index, with_dlc.as_bytes());
    let source_rom: Vec<u8> = (0..6000u32).map(|i| (i * 11 + i / 7) as u8).collect();
    let mut new_rom = b"dlc data ".repeat(40);
    new_rom.extend_from_slice(&source_rom[1000..4000]);
    new_rom.extend_from_slice(&[1u8; 300]);
    let mut dlc = vec![(0, new_rom)];
    dlc.extend((1..=12).map(|i| (i, vec![i as u8; 32])));
    make_pack_for(&w, DLC, 0, 32, "plaza-dlc", &source_rom, &plain_cia(DLC, 32, &dlc));
    put(&format!("{}/cias/dlc-official.cia", w.sd), &source_cia(DLC, 0, &source_rom));
    w.title(Media::Sd, DLC, 0);
    put(&format!("{}/titles/S/{DLC:016X}/romfs/0.bin", w.console), &source_rom);
    w.ticket(DLC, 5, &numbered_ticket(DLC, 5, 0x44));
    w
}

#[test]
fn plaza_preflights_both_ticket_sets_before_writing_the_first_title() {
    for rollback in [false, true] {
        let w = two_item_world();
        let (mut tool, mut plat) = w.tool("first");
        if rollback {
            forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
        }
        // 업데이트의 구입 티켓은 읽을 수 있으나, 뒤 항목에서 본체 귀속 사본을 검증할 수 없다.
        let mut bad = numbered_ticket(DLC, 6, 0x33);
        bad[0x1DB] = 1;
        w.ticket(DLC, 6, &bad);
        let before = console(&w, &[UPDATE, DLC]);
        let err = if rollback {
            let plan = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
            forge::rollback(&mut tool, 0, &plan, None, "undo", &mut plat, &Quiet).unwrap_err()
        } else {
            forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap_err()
        };
        assert!(err.text().contains("티켓") && err.text().contains(&format!("{DLC:016X}")), "{}", err.text());
        assert_eq!(console(&w, &[UPDATE, DLC]), before);
        assert!(!util::exists(&format!("{}/k3ee/forge/plaza/rollback.txt", w.sd)));
        if !rollback {
            assert!(!util::exists(&format!("{}/k3ee/forge/plaza/{UPDATE:016X}.before", w.sd)));
            assert!(!util::exists(&format!("{}/k3ee/forge/plaza.txt", w.sd)));
            assert!(crate::core::tickets::load(&w.sd, UPDATE).unwrap().is_none());
        }
    }
}

#[test]
fn plaza_reports_each_missing_game_and_requires_all_optional_rights() {
    use forge::{PlazaContents, PLAZA_SAMPLES};
    let all = (1u16 << PLAZA_SAMPLES.len()) - 1;
    for mask in (0..=all).step_by(2) {
        let files = mask | 1; // 공통 자료는 필수. 권한 목록에는 없어도 된다.
        let ready = PlazaContents { files, rights: all - 1, direct: false };
        let msg = ready.problem();
        if files == all {
            assert!(msg.is_none());
        } else {
            let index = (all & !files).trailing_zeros() as usize;
            assert!(msg.unwrap().contains(PLAZA_SAMPLES[index].0));
            for rights in [mask, mask | 1] {
                for existing in [files, all] {
                    let p = PlazaContents { files: existing, rights, direct: false };
                    assert!(!p.rights_confirmed() && !p.entitled() && !p.behind());
                    let why = p.problem().unwrap();
                    assert!(why.contains("이용 권한") && why.contains("열지 마세요"));
                    // 본체가 권한을 하나씩 모두 확인해 줬다면 권한 문제가 아니다(자료가 빠졌으면 그것만 알린다)
                    let direct = PlazaContents { direct: true, ..p };
                    assert!(direct.entitled() && direct.behind() && direct.rights_count() == 12);
                    assert_eq!(direct.problem().is_none(), existing == all);
                    assert!(direct.problem().is_none_or(|why| !why.contains("이용 권한")));
                }
            }
        }
    }
}

#[test]
fn plaza_repair_only_rebuilds_missing_dlc_and_keeps_the_original_save() {
    let w = two_item_world();
    let (mut tool, mut plat) = w.tool("first");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    forge::install(&mut tool, 0, &plan, "first", &mut plat, &Quiet).unwrap();
    let save = format!("{}/saves/system/00020278/meet.dat", w.console);
    put(&save, b"after slot car");
    let before = console(&w, &[UPDATE, DLC]);
    let masks = format!("{}/titles/S/{DLC:016X}/plaza-masks", w.console);
    put(&masks, &[0xff, 0x0f, 0xff, 0x1f]);
    let notice = Logs::default();
    tool.repair(&mut plat, &notice).unwrap();
    assert!(notice.0.borrow().iter().any(|s| s.contains("12개 설치")));
    let screen = Logs::default();
    let (path, _) = crate::core::selftest::run(&w.sd, &tool.pkg, &mut plat, &[], "check", false, &screen).unwrap();
    assert!(screen.0.borrow().iter().any(|s| s.contains("광장 (점검 필요)  자료 12/13 · 권한 12/12 · 표본 0/13")));
    let text = String::from_utf8(get(&path)).unwrap();
    assert!(text.contains("광장 설치 12/13 (0FFF) / 선택 자료 권한 12/12"));
    assert!(text.contains("12 후딱! 탐험대 / 누락 / 권한 확인"));
    assert!(text.contains("08 후딱! 슬롯카 / 설치됨 / 권한 확인"));
    assert!(text.contains("광장 RomFS 표본 읽기 0/13")); // 모의 파일에는 실제 게임 자료가 없다.
    assert_eq!(get(&masks), [0xff, 0x0f, 0xff, 0x1f]);
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
    let repair = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Partial);
    assert!(tool.state.forges[0].reason.contains("12개 설치"));
    assert!(!tool.state.forges[0].needs_report);
    assert!(repair.problems.is_empty(), "{:?}", repair.problems);
    assert!(repair.sources.iter().all(|(k, _)| *k == 1));
    let logs = Logs::default();
    forge::install(&mut tool, 0, &repair, "repair", &mut plat, &logs).unwrap();
    assert!(logs.0.borrow().iter().any(|s| s.contains("설치: 추가 콘텐츠 v32")));
    assert!(!logs.0.borrow().iter().any(|s| s.contains("설치: 업데이트")));
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
    assert_eq!(get(&format!("{}/k3ee/save-backup/plaza/first/system/meet.dat", w.sd)), b"plaza system save");
    assert!(!util::exists(&format!("{}/k3ee/save-backup/plaza/repair", w.sd)));
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Done);
}

#[test]
fn plaza_change_of_receipts_between_confirmation_and_work_protects_both_titles() {
    let w = two_item_world();
    let (mut tool, mut plat) = w.tool("check");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"after playing");
    put(&format!("{}/titles/S/{DLC:016X}/plaza-masks", w.console), &[0xff, 0x1e, 0xff, 0x1f]);
    let before = console(&w, &[UPDATE, DLC]);
    let repair = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(repair.problems.is_empty());
    assert!(tool.state.forges[0].reason.contains("후딱! 슬롯카"));
    let revert = forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).unwrap();
    let record = format!("{}/k3ee/forge/plaza/{DLC:016X}.before", w.sd);
    let actual = get(&record);
    put(&record, b"absent\n");
    assert!(forge::install(&mut tool, 0, &repair, "repair", &mut plat, &Quiet).is_err());
    assert!(forge::rollback(&mut tool, 0, &revert, None, "undo", &mut plat, &Quiet).is_err());
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
    put(&record, &actual);
    put(&format!("{}/k3ee/forge/plaza.txt", w.sd), b"save unrelated\n");
    assert!(forge::rollback(&mut tool, 0, &revert, None, "undo", &mut plat, &Quiet).is_err());
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
}

#[test]
fn plaza_rollback_wont_restore_only_one_of_two_titles_after_losing_a_record() {
    let w = two_item_world();
    let (mut tool, mut plat) = w.tool("check");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    // 끊긴 티켓 정리 기록 하나만 남았는데 실제로는 아직 후기판이다.
    put(&format!("{}/k3ee/forge/plaza/{DLC:016X}.tickets", w.sd), b"-\n");
    let before = console(&w, &[UPDATE, DLC]);
    assert!(forge::rollback_plan(&mut tool, 0, &mut plat, &Quiet).is_err());
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
    assert!(!util::exists(&format!("{}/k3ee/forge/plaza/rollback.txt", w.sd)));
}

#[test]
fn plaza_missing_dlc_without_original_record_is_left_alone() {
    let w = two_item_world();
    w.title(Media::Sd, UPDATE, 14464);
    w.title(Media::Sd, DLC, 32);
    put(&format!("{}/titles/S/{DLC:016X}/plaza-masks", w.console), &[1, 0, 0xff, 0x1f]);
    let before = console(&w, &[UPDATE, DLC]);
    let (mut tool, mut plat) = w.tool("manual");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(tool.state.forges[0].reason.contains("설치 전 기록"));
    assert!(tool.state.forges[0].needs_report);
    assert!(!plan.problems.is_empty());
    assert!(forge::install(&mut tool, 0, &plan, "repair", &mut plat, &Quiet).is_err());
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
}

#[test]
fn plaza_rechecks_incomplete_listing_without_mutating_titles_or_combining_partial_rights() {
    let w = two_item_world();
    let (mut tool, mut plat) = w.tool("first");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let dir = format!("{}/titles/S/{DLC:016X}", w.console);
    let list = join(&dir, "plaza-masks");
    let find = join(&dir, "plaza-find");
    let direct = join(&dir, "plaza-rights");
    let before = console(&w, &[UPDATE, DLC]);
    // 목록에 슬롯카 권한이 빠졌다. 두 경로가 각각 전부 확인할 때만 정상으로 돌린다.
    put(&list, &[0xff, 0x1f, 0xff, 0x1e]);
    put(&find, &[0xff, 0x1f, 0xff, 0x1f]);
    for raw in [&[][..], &[0xfe], &[0xfe, 0x1e], &[0xff, 0xff]] {
        put(&direct, raw);
        let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
        assert!(plan.problems[0].contains("슬롯카"));
        assert_eq!(plan.space, 0);
    }
    put(&direct, &[0xfe, 0x1f]);
    for raw in [&[0xff, 0x1f, 0xff, 0x1e][..], &[]] {
        put(&list, raw);
        let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
        assert_eq!(tool.state.forges[0].status, ForgeStatus::Done);
        assert_eq!(plan.space, 0);
    }
    let (path, _) = crate::core::selftest::run(&w.sd, &tool.pkg, &mut plat, &[], "am", false, &Quiet).unwrap();
    let text = String::from_utf8(get(&path)).unwrap();
    assert!(text.contains("AM 목록: 미확인"));
    assert!(text.contains("AM 인덱스 지정: 자료 1FFF / 권한 1FFF"));
    assert!(text.contains("AM 개별 권한: 1FFE"));
    put(&list, &[0xff, 0x1f, 0xff, 0x1e]);
    put(&find, &[0xff, 0x1f, 0xff, 0x0f]);
    assert!(!forge::plan(&mut tool, 0, &mut plat, &Quiet).problems.is_empty());
    // 설치 목록이 충돌할 때는 복구 설치도 차단한다.
    put(&list, &[0xff, 0x1e, 0xff, 0x1f]);
    put(&find, &[0xff, 0x1f, 0xff, 0x1f]);
    assert!(!forge::plan(&mut tool, 0, &mut plat, &Quiet).problems.is_empty());
    put(&list, &[0xff, 0x1f, 0xff, 0x1f]);
    put(&direct, &[0xfe, 0x1e]);
    assert!(!forge::plan(&mut tool, 0, &mut plat, &Quiet).problems.is_empty());
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
}

#[test]
fn plaza_rights_only_or_changed_query_never_triggers_reinstall() {
    let w = two_item_world();
    let (mut tool, mut plat) = w.tool("first");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    forge::install(&mut tool, 0, &plan, "first", &mut plat, &Quiet).unwrap();
    let before = console(&w, &[UPDATE, DLC]);
    let masks = format!("{}/titles/S/{DLC:016X}/plaza-masks", w.console);
    for bytes in [vec![], vec![0xff, 0x1f], vec![0xfe, 0x1f, 0xff, 0x1f], vec![0xff; 4], vec![0xff, 0x0f, 3, 0]] {
        put(&masks, &bytes);
        let blocked = forge::plan(&mut tool, 0, &mut plat, &Quiet);
        assert_eq!(tool.state.forges[0].status, ForgeStatus::Partial);
        assert!(!tool.state.forges[0].items[1].done);
        assert!(tool.state.forges[0].needs_report);
        assert_eq!(blocked.space, 0);
        assert!(!blocked.problems.is_empty());
        assert!(forge::install(&mut tool, 0, &blocked, "repair", &mut plat, &Quiet).is_err());
        assert_eq!(console(&w, &[UPDATE, DLC]), before);
    }
    put(&masks, &[0xff, 0x1f, 0xfe, 0x1f]); // 0은 권한이 필요 없는 공통 자료
    let ok = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Done);
    assert_eq!(ok.space, 0);
    put(&masks, &[1, 0, 0xff, 0x1f]);
    let pending = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    put(&masks, &[0xff, 0x1f, 3, 0]);
    assert!(forge::install(&mut tool, 0, &pending, "repair", &mut plat, &Quiet).is_err());
    let blocked = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(blocked.problems.iter().any(|s| s.contains("이용 권한")));
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Partial);
    assert!(forge::install(&mut tool, 0, &blocked, "repair", &mut plat, &Quiet).is_err());
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
    finish_rollback(&w, "undo", true).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(plat.title_version(Media::Sd, DLC), Some(0));
}

/// 이전 판 도구(목표 v14464)로 광장을 설치한 본체의 SD에 새 도구의 색인(목표 v14466, 이전 판 14464·14465)을 놓는다.
fn plaza_installed_by_the_previous_tool() -> World {
    let w = two_item_world();
    let (mut tool, mut plat) = w.tool("first");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"after playing");
    let index = join(&w.pkg, "index.txt");
    let text = String::from_utf8(get(&index)).unwrap();
    let newer = text.replace("S 14464 14465 업데이트\n", "S 14466 0 업데이트\np 14464 14465\n");
    assert_ne!(text, newer);
    put(&index, newer.as_bytes());
    w
}

/// 추가 콘텐츠에 다른 티켓이 먼저 있던 본체(T112): 두 목록은 첫 티켓의 표시만 내고, 권한은 하나씩 물으면 다 있다.
fn hide_rights_behind_the_first_ticket(w: &World, direct: u16) {
    let dir = format!("{}/titles/S/{DLC:016X}", w.console);
    put(&join(&dir, "plaza-masks"), &[0xff, 0x1f, 1, 0]);
    put(&join(&dir, "plaza-find"), &[0xff, 0x1f, 1, 0]);
    put(&join(&dir, "plaza-rights"), &direct.to_le_bytes());
}

fn new_update_pack(w: &World) {
    let source_rom: Vec<u8> = (0..6000u32).map(|i| (i * 7 + i / 13) as u8).collect();
    let mut new_rom = b"rights fix ".repeat(40);
    new_rom.extend_from_slice(&source_rom[1000..4000]);
    new_rom.extend_from_slice(&[2u8; 400]);
    make_pack_for(w, UPDATE, 9216, 14466, "plaza-update-v14466", &source_rom, &plain_cia(UPDATE, 14466, &[(0, new_rom)]));
}

#[test]
fn plaza_rights_hidden_behind_an_earlier_ticket_rebuild_only_the_update() {
    let w = plaza_installed_by_the_previous_tool();
    hide_rights_behind_the_first_ticket(&w, 0x1ffe);
    let before = console(&w, &[UPDATE, DLC]);

    // 새 팩이 아직 SD에 없다: 광장을 열지 말라고 알리고 아무것도 바꾸지 않는다
    let (mut tool, mut plat) = w.tool("second");
    let st = tool.state.forges[0].clone();
    assert_eq!(st.status, ForgeStatus::Partial);
    assert!(!st.needs_report && st.items[0].outdated && !st.items[0].done && st.items[1].done, "{st:?}");
    assert!(st.reason.contains("v14464") && st.reason.contains("열지 말고") && st.reason.contains("k3ee/packs") && st.reason.contains("v14466"), "{}", st.reason);
    assert_eq!(st.items[1].plaza.map(|p| (p.rights_count(), p.behind())), Some((12, true)));
    let blocked = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(blocked.problems.iter().any(|s| s.contains("팩 파일") && s.contains("v14466")), "{:?}", blocked.problems);
    assert!(forge::install(&mut tool, 0, &blocked, "second", &mut plat, &Quiet).is_err());
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
    let (path, _) = crate::core::selftest::run(&w.sd, &tool.pkg, &mut plat, &[], "old", false, &Quiet).unwrap();
    let text = String::from_utf8(get(&path)).unwrap();
    assert!(text.contains("AM 목록: 자료 1FFF / 권한 0001") && text.contains("AM 개별 권한: 1FFE"));
    assert!(text.contains("목록의 권한 표시가 모자람") && text.contains("업데이트 v14466 필요"), "{text}");

    // 새 팩을 넣으면 업데이트만 다시 만든다. 추가 콘텐츠·티켓·세이브·설치 전 백업은 그대로다
    new_update_pack(&w);
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty(), "{:?}", plan.problems);
    let reason = tool.state.forges[0].reason.clone();
    assert!(reason.contains("손보기") && !reason.contains("k3ee/packs"), "{reason}");
    assert!(plan.lines.iter().any(|s| s.contains("업데이트 v14464 → v14466")), "{:?}", plan.lines);
    assert!(plan.lines.iter().any(|s| s.contains("추가 콘텐츠: 이미 설치됨")), "{:?}", plan.lines);
    assert!(plan.sources.iter().all(|(k, _)| *k == 0));
    let logs = Logs::default();
    forge::install(&mut tool, 0, &plan, "second", &mut plat, &logs).unwrap();
    assert!(logs.0.borrow().iter().any(|s| s.contains("설치: 업데이트 v14466")));
    assert!(!logs.0.borrow().iter().any(|s| s.contains("설치: 추가 콘텐츠")));
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Done);
    let after = console(&w, &[UPDATE, DLC]);
    assert_eq!(after.titles[0].version, Some(14466));
    assert_eq!(after.titles[1], before.titles[1]);
    assert_eq!(after.saves, before.saves);
    assert_eq!(w.ids(UPDATE), before.titles[0].tickets.iter().map(|(id, _)| *id).collect::<Vec<_>>());
    assert!(w.tickets(UPDATE).iter().any(|(id, data)| *id == ID_1 && data == PERSONAL_1));
    assert_eq!(get(&format!("{}/k3ee/save-backup/plaza/20260103-000000/system/meet.dat", w.sd)), b"plaza system save");
    assert!(!util::exists(&format!("{}/k3ee/save-backup/plaza/second", w.sd)));
    let screen = Logs::default();
    let (path, _) = crate::core::selftest::run(&w.sd, &tool.pkg, &mut plat, &[], "new", false, &screen).unwrap();
    let text = String::from_utf8(get(&path)).unwrap();
    assert!(text.contains("설치된 업데이트가 목록 표시를 보정함") && text.contains("선택 자료 권한 12/12 (0001)"), "{text}");
    assert!(text.contains("08 후딱! 슬롯카 / 설치됨 / 권한 확인"));
    assert!(screen.0.borrow().iter().any(|s| s.contains("자료 13/13 · 권한 12/12")));

    // 다시 켠 도구에서도 설치됨이고, 되돌리면 정발판으로 돌아간다
    let (again, _) = w.tool("third");
    assert_eq!(again.state.forges[0].status, ForgeStatus::Done);
    finish_rollback(&w, "undo", true).unwrap();
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(plat.title_version(Media::Sd, DLC), Some(0));
    assert_eq!(get(&format!("{}/saves/system/00020278/meet.dat", w.console)), b"plaza system save");
}

#[test]
fn plaza_previous_update_is_kept_unless_this_console_needs_the_new_one() {
    // 목록이 권한을 다 보여 주는 본체: 이전 판 업데이트 그대로 설치됨이고, 새 팩이 없어도 아무것도 요구하지 않는다
    let w = plaza_installed_by_the_previous_tool();
    let before = console(&w, &[UPDATE, DLC]);
    let (mut tool, mut plat) = w.tool("second");
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Done);
    assert!(tool.state.forges[0].items[0].done && !tool.state.forges[0].items[0].outdated);
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty() && plan.space == 0, "{:?}", plan.problems);
    new_update_pack(&w);
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty() && plan.space == 0 && tool.state.forges[0].status == ForgeStatus::Done);
    assert_eq!(console(&w, &[UPDATE, DLC]), before);

    // 권한을 하나씩 물어도 다 확인되지 않으면 예전처럼 막는다(업데이트를 바꾸지 않는다)
    for direct in [0x1efe, 0x0000] {
        hide_rights_behind_the_first_ticket(&w, direct);
        let blocked = forge::plan(&mut tool, 0, &mut plat, &Quiet);
        let st = &tool.state.forges[0];
        assert!(st.needs_report && st.reason.contains("이용 권한") && !st.items[0].outdated && st.items[0].done, "{st:?}");
        assert!(!blocked.problems.is_empty() && blocked.space == 0);
        assert!(forge::install(&mut tool, 0, &blocked, "repair", &mut plat, &Quiet).is_err());
    }
    // 두 목록의 표시가 서로 다르면 권한이 다 확인돼도 이 경우로 보지 않는다
    hide_rights_behind_the_first_ticket(&w, 0x1ffe);
    put(&format!("{}/titles/S/{DLC:016X}/plaza-find", w.console), &[0xff, 0x1f, 0x0f, 0]);
    forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(tool.state.forges[0].needs_report && !tool.state.forges[0].items[0].outdated);
    assert_eq!(console(&w, &[UPDATE, DLC]), before);

    // 목표판이 이미 설치돼 있으면 표시가 모자라도 설치됨이다
    hide_rights_behind_the_first_ticket(&w, 0x1ffe);
    w.title(Media::Sd, UPDATE, 14466);
    forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Done);
}

#[test]
fn plaza_query_failed_after_install_is_not_success_and_does_not_force_another_install() {
    let w = two_item_world();
    w.flag("plaza-query-fails");
    let (mut tool, mut plat) = w.tool("first");
    let err = forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap_err();
    assert!(err.text().contains("목록 미확인"), "{}", err.text());
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Partial);
    let before = console(&w, &[UPDATE, DLC]);
    assert!(forge::plan(&mut tool, 0, &mut plat, &Quiet).problems[0].contains("목록 미확인"));
    util::remove_file(&join(&w.console, "plaza-query-fails")).unwrap();
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert_eq!(tool.state.forges[0].status, ForgeStatus::Done);
    assert_eq!(plan.space, 0);
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
    finish_rollback(&w, "rollback", true).unwrap();
}

#[test]
fn plaza_will_not_reinstall_if_the_ticket_is_missing_or_another_title_has_changed() {
    let w = two_item_world();
    let (mut tool, mut plat) = w.tool("first");
    forge_install(&w, &mut tool, &mut plat, &Quiet).unwrap();
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    let missing = format!("{}/no-ticket/{DLC:016X}", w.console);
    put(&missing, b"");
    assert!(forge::plan(&mut tool, 0, &mut plat, &Quiet).problems[0].contains("티켓"));
    util::remove_file(&missing).unwrap();
    w.title(Media::Sd, UPDATE, 9216);
    let before = console(&w, &[UPDATE, DLC]);
    assert!(forge::install(&mut tool, 0, &plan, "retry", &mut plat, &Quiet).is_err());
    assert_eq!(console(&w, &[UPDATE, DLC]), before);
}

#[test]
fn pack_scan_ignores_non_ascii_names_and_bad_lengths_without_panicking() {
    let (w, _, _) = plaza_world();
    let path = format!("{}/k3ee/packs", w.sd);
    put(&format!("{path}/광장백업"), b"skip");
    let mut bytes = get(&format!("{path}/plaza-update.k3k"));
    bytes[0x28..0x30].copy_from_slice(&u64::MAX.to_le_bytes());
    put(&format!("{path}/손상.K3K"), &bytes);
    assert_eq!(pack::list(&w.sd).len(), 1);
}

#[test]
fn badge_error_summary_never_copies_host_or_invalid_data() {
    use crate::core::netdiag::badge_snapshot;
    let w = World::new();
    let path = format!("{}/k3ee/t85.bin", w.sd);
    let mut bytes = vec![0u8; 0x680];
    put(&path, &bytes);
    assert_eq!(badge_snapshot(&w.sd), None);
    for (off, n) in [(0, 0x34b270u32), (8, 123), (16, 123), (24, 0x8001000b), (0x2a4, 34), (0x2ac, 503)] {
        bytes[off..off+4].copy_from_slice(&n.to_le_bytes());
    }
    bytes[0x2cc..0x2d2].copy_from_slice(b"secret");
    put(&path, &bytes);
    let text = badge_snapshot(&w.sd).unwrap();
    assert!(text.contains("저장 갱신") && text.contains("연장 적용") && text.contains("HTTP(34) 503"));
    assert!(text.contains("이전 시험판") && text.contains("현재 결과와 별개"));
    assert!(!text.contains("secret"));
    let latest = format!("{}/k3ee/t88.bin", w.sd);
    put(&latest, &[0; 0x680]);
    assert_eq!(badge_snapshot(&w.sd), None); // 예전 시험판 오류를 새 기록으로 오인하지 않는다.
    bytes[0x34] = 1;
    bytes[0x40] = 34;
    put(&latest, &bytes);
    let text = badge_snapshot(&w.sd).unwrap();
    assert!(text.contains("T88") && text.contains("뒤늦게") && text.contains("복귀 미기록"));
    assert!(!text.contains("secret"));
    put(&latest, &bytes[..100]);
    put(&path, &bytes[..100]);
    assert_eq!(badge_snapshot(&w.sd), None);
}

#[test]
fn damaged_second_target_stops_before_the_first_install() {
    let w = two_item_world();
    let (mut tool, mut plat) = w.tool("start");
    let plan = forge::plan(&mut tool, 0, &mut plat, &Quiet);
    assert!(plan.problems.is_empty());
    let path = format!("{}/k3ee/packs/plaza-dlc.k3k", w.sd);
    let mut file = get(&path);
    *file.last_mut().unwrap() ^= 1;
    put(&path, &file);
    assert!(forge::install(&mut tool, 0, &plan, "start", &mut plat, &Quiet).is_err());
    assert_eq!(plat.title_version(Media::Sd, UPDATE), Some(9216));
    assert_eq!(plat.title_version(Media::Sd, DLC), Some(0));
    assert_eq!(w.tickets(UPDATE), vec![(ID_1, PERSONAL_1.to_vec())]);
}


struct CutWorld {
    name: &'static str,
    make: fn() -> World,
    tids: &'static [u64],
    /// 끊기지 않은 설치·되돌리기가 처음 상태로 바이트까지 돌아온다
    exact: bool,
}

fn cut_worlds() -> Vec<CutWorld> {
    vec![
        CutWorld { name: "구입 티켓 두 장", make: || owner_world(&[(ID_1, PERSONAL_1), (ID_2, PERSONAL_2)]).0, tids: &[UPDATE], exact: true },
        CutWorld {
            name: "번호가 같은 공용 티켓과 구입 티켓",
            make: || {
                let loose = loose_ticket(UPDATE, 0x33);
                owner_world(&[(0, &loose), (ID_1, PERSONAL_1)]).0
            },
            tids: &[UPDATE],
            exact: true,
        },
        CutWorld { name: "업데이트가 없던 본체", make: || plaza_world().0, tids: &[UPDATE], exact: false },
        CutWorld {
            name: "티켓을 한 장씩 다룰 수 없는 본체",
            make: || {
                let loose = numbered_ticket(UPDATE, 5, 0x33);
                let (w, _) = owner_world(&[(5, &loose)]);
                w.flag("no-am-net");
                w
            },
            tids: &[UPDATE],
            exact: false,
        },
        CutWorld { name: "업데이트와 추가 콘텐츠", make: two_item_world, tids: &[UPDATE, DLC], exact: true },
    ]
}

fn target_version(tid: u64) -> u16 {
    if tid == DLC { 32 } else { 14464 }
}

/// 끊기지 않은 설치 → 되돌리기: (처음, 되돌린 뒤).
fn uncut_roundtrip(world: &CutWorld) -> (Console, Console) {
    let w = (world.make)();
    let start = console(&w, world.tids);
    finish_install(&w, "20260103-000000").unwrap();
    assert!(console(&w, world.tids).titles.iter().all(|t| t.version == Some(target_version(t.tid))), "{}", world.name);
    finish_rollback(&w, "20260104-000000", true).unwrap();
    let end = console(&w, world.tids);
    if world.exact {
        assert_eq!(end, start, "{}: 끊기지 않은 설치·되돌리기는 처음 상태로 돌아온다", world.name);
    }
    (start, end)
}

#[test]
fn power_cut_anywhere_in_the_install_loses_nothing_and_can_be_undone() {
    let mut bad: Vec<String> = Vec::new();
    let mut points = 0;
    for world in cut_worlds() {
        let (start, baseline) = uncut_roundtrip(&world);
        for install_again in [false, true] {
            for n in 0.. {
                assert!(n < 5000, "끊는 지점이 끝나지 않는다");
                let w = (world.make)();
                let (mut tool, mut plat) = w.tool("20260103-000000");
                let done = cut_power(n, || forge_install(&w, &mut tool, &mut plat, &Quiet));
                drop((tool, plat));
                if let Some(result) = done {
                    result.unwrap();
                    break;
                }
                points += 1;
                let at = format!("{}, 설치 {n}번째 지점에서 끊김{}", world.name, if install_again { " → 설치를 마저 함" } else { "" });
                if let Err(e) = purchased_tickets_kept(&w, &start) {
                    bad.push(format!("{at}: {e}"));
                }
                if console(&w, world.tids).saves != start.saves {
                    bad.push(format!("{at}: 설치가 세이브를 바꿨다"));
                }
                if install_again {
                    match finish_install(&w, "20260105-000000") {
                        Ok(()) => {
                            let now = console(&w, world.tids);
                            if now.titles.iter().any(|t| t.version != Some(target_version(t.tid))) || purchased_tickets_kept(&w, &start).is_err() || now.saves != start.saves {
                                bad.push(format!("{at}: 설치를 마친 상태가 이상하다"));
                            }
                        }
                        Err(e) => {
                            bad.push(format!("{at}: {e}"));
                            continue;
                        }
                    }
                }
                if let Err(e) = finish_rollback(&w, "20260106-000000", true) {
                    bad.push(format!("{at}: {e}"));
                    continue;
                }
                if let Err(e) = settled(&console(&w, world.tids), &baseline, &start, &start.saves) {
                    bad.push(format!("{at}: 되돌린 뒤 {e}"));
                }
            }
        }
    }
    println!("설치를 끊은 지점 {points}곳");
    assert!(points > 200, "끊는 지점이 너무 적다({points})");
    assert!(bad.is_empty(), "{}개:\n{}", bad.len(), bad.join("\n"));
}

#[test]
fn power_cut_anywhere_in_the_rollback_can_be_finished_without_losing_progress() {
    let mut bad: Vec<String> = Vec::new();
    let mut points = 0;
    for world in cut_worlds() {
        let (start, baseline) = uncut_roundtrip(&world);
        for with_save in [true, false] {
            for n in 0.. {
                assert!(n < 5000, "끊는 지점이 끝나지 않는다");
                let w = (world.make)();
                finish_install(&w, "20260103-000000").unwrap();
                // 후기판으로 논 뒤: 세이브가 바뀌고 확장 데이터에 파일이 늘었다
                put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"late progress");
                put(&format!("{}/saves/extdata/00000278/meet_u000.dat", w.console), &[7u8; 900]);
                let late = console(&w, world.tids).saves;
                let want = &start.saves;
                let saved = forge::saved_before(&w.sd, &Package::load(&w.pkg).unwrap().forges[0]).expect("설치 전 세이브가 지정돼 있어야 한다");
                let done = cut_power(n, || finish_rollback(&w, "20260106-000000", with_save));
                if let Some(result) = done {
                    result.unwrap();
                    settled(&console(&w, world.tids), &baseline, &start, want).unwrap();
                    break;
                }
                points += 1;
                let at = format!("{}, 되돌리기({}) {n}번째 지점에서 끊김", world.name, if with_save { "세이브도" } else { "자동 지정" });
                if let Err(e) = purchased_tickets_kept(&w, &start) {
                    bad.push(format!("{at}: {e}"));
                }
                if savebak::verify(&saved, &Quiet).is_err() {
                    bad.push(format!("{at}: 설치 전 세이브 백업이 상했다"));
                }
                if console(&w, world.tids).saves != late && !save_backed_up(&w, &late) {
                    bad.push(format!("{at}: 후기판 진행이 본체에서 바뀌었는데 온전한 백업이 없다"));
                }
                if let Err(e) = finish_rollback(&w, "20260107-000000", with_save) {
                    bad.push(format!("{at}: 다시 하기 실패 - {e}"));
                    continue;
                }
                if let Err(e) = settled(&console(&w, world.tids), &baseline, &start, want) {
                    bad.push(format!("{at}: 다시 한 뒤 {e}"));
                }
                if !save_backed_up(&w, &late) {
                    bad.push(format!("{at}: 후기판 진행의 백업이 남지 않았다"));
                }
            }
        }
    }
    println!("되돌리기를 끊은 지점 {points}곳");
    assert!(points > 200, "끊는 지점이 너무 적다({points})");
    assert!(bad.is_empty(), "{}개:\n{}", bad.len(), bad.join("\n"));
}

// ── 전원 차단: Luma 패치 켜기·끄기 ───────────────────────────────────────
// 다른 프로젝트의 것(본체 설정의 code.ips, Nimbus의 act 패치, SatellaZone의 문구 파일)이 있는 SD에서 켜기·끄기를 지점마다 끊는다.
// 끊긴 순간에도 그것은 SD의 luma 폴더 어딘가에 바이트 그대로 있어야 하고, 다시 켠 도구로 손보기·켜기·끄기 가운데 무엇을 하든
// 제자리에서 쓰이며, 끝까지 끄면 luma 폴더가 처음과 바이트까지 같아야 한다(남는 파일도, 빠진 파일도 없다).

const FOREIGN_MSET: &[u8] = b"PATCH\x00\x03\x00\x00\x00\x00\x02\x77EOF\x00\x00\x00";

struct LumaCase {
    name: &'static str,
    make: fn() -> World,
    on: &'static [&'static str],
    off: &'static [&'static str],
    /// 남의 것이 제자리에서 쓰이는가
    in_effect: fn(&World) -> Result<(), String>,
    /// 남의 것이 luma 폴더 어딘가에 원래 바이트 그대로 있거나 제자리에서 쓰이는가
    not_lost: fn(&World) -> Result<(), String>,
}

fn luma_tree(w: &World) -> Vec<(String, Vec<u8>)> {
    let dir = format!("{}/luma", w.sd);
    util::walk_files(&dir).unwrap_or_default().into_iter().map(|(rel, _)| (rel.clone(), get(&join(&dir, &rel)))).collect()
}

fn ips_has(path: &str, want: &[(u32, u8)]) -> bool {
    util::read_file(path, 1 << 20).ok().and_then(|data| Ips::parse(&data).ok()).is_some_and(|ips| want.iter().all(|pair| ips.bytes.contains(pair)))
}

fn patches_in_effect(w: &World) -> Result<(), String> {
    if !ips_has(&w.luma(MSET, "code.ips"), &[(0x300, 0x77), (0x301, 0x77)]) {
        return Err("본체 설정의 남의 code.ips가 제자리에 없다".into());
    }
    if !ips_has(&act_path(w), NIMBUS_ACT) {
        return Err("Nimbus의 act 패치가 제자리에 없다".into());
    }
    Ok(())
}

fn patches_not_lost(w: &World) -> Result<(), String> {
    let tree = luma_tree(w);
    if !tree.iter().any(|(_, data)| data == FOREIGN_MSET) && !ips_has(&w.luma(MSET, "code.ips"), &[(0x300, 0x77), (0x301, 0x77)]) {
        return Err("본체 설정의 남의 code.ips가 SD 어디에도 없다".into());
    }
    if !tree.iter().any(|(_, data)| *data == ips(NIMBUS_ACT)) && !ips_has(&act_path(w), NIMBUS_ACT) {
        return Err("Nimbus의 act 패치가 SD 어디에도 없다".into());
    }
    Ok(())
}

fn zone_in_effect(w: &World) -> Result<(), String> {
    let live = util::read_file(&w.luma(ZONE, ZONE_MSG), 1 << 20).unwrap_or_default();
    // 그쪽 파일 그대로이거나, 그쪽 판에 맞춘 우리 파일(이때 그쪽 파일은 보관본에 있어야 한다)
    let fitted = live == MERGED_LITE && util::read_file(&w.zone_sidecar(), 1 << 20).is_ok_and(|kept| kept == THEIRS_LITE);
    if live != THEIRS_LITE && !fitted {
        return Err("SatellaZone의 문구 파일이 제자리에 없다".into());
    }
    if !util::exists(&w.luma(ZONE, ZONE_DETECT)) {
        return Err("SatellaZone의 시작 페이지가 없다".into());
    }
    Ok(())
}

fn zone_not_lost(w: &World) -> Result<(), String> {
    if !luma_tree(w).iter().any(|(_, data)| data == THEIRS_LITE) {
        return Err("SatellaZone의 문구 파일이 SD 어디에도 없다".into());
    }
    Ok(())
}

const MANUAL_THEIRS: &[(u32, u8)] = &[(0x100, 5)];
const BADGE_THEIRS: &[(u32, u8)] = &[(0x400, 1), (0x401, 2)];

fn manual_in_effect(w: &World) -> Result<(), String> {
    let code = w.luma(MANUAL, "code.ips");
    if !ips_has(&code, MANUAL_THEIRS) {
        return Err("전자 설명서의 남의 code.ips가 제자리에 없다".into());
    }
    // Luma는 romfs 폴더가 있으면(비어 있어도) LayeredFS를 건다: 진입 조각 없이 열면 로더가 멈춘다(T64)
    if util::is_dir(&w.luma(MANUAL, "romfs")) && !ips_has(&code, FRAG_HOOK) {
        return Err("전자 설명서에 romfs 폴더가 있는데 진입 조각이 없다".into());
    }
    Ok(())
}

fn manual_not_lost(w: &World) -> Result<(), String> {
    if !luma_tree(w).iter().any(|(_, data)| *data == ips(MANUAL_THEIRS)) && !ips_has(&w.luma(MANUAL, "code.ips"), MANUAL_THEIRS) {
        return Err("전자 설명서의 남의 code.ips가 SD 어디에도 없다".into());
    }
    Ok(())
}

/// 코드를 code.bps로 넣는 앱: 남의 code.ips는 한 바이트도 건드리지 않는다.
fn badge_untouched(w: &World) -> Result<(), String> {
    if util::read_file(&w.luma(BADGE, "code.ips"), 1 << 20).ok() != Some(ips(BADGE_THEIRS)) {
        return Err("배지 뽑기 센터의 남의 code.ips가 바뀌었다".into());
    }
    Ok(())
}

fn luma_cases() -> Vec<LumaCase> {
    vec![
        LumaCase {
            name: "romfs 진입 조각이 있는 전자 설명서와 남의 code.ips",
            make: || {
                let w = World::new();
                w.add_manual();
                put(&w.luma(MANUAL, "code.ips"), &ips(MANUAL_THEIRS));
                w
            },
            on: &["manual"],
            off: &["manual"],
            in_effect: manual_in_effect,
            not_lost: manual_not_lost,
        },
        LumaCase {
            name: "code.bps로 넣는 배지 뽑기 센터와 남의 code.ips",
            make: || {
                let w = badge_world(CODE_PACKED);
                put(&w.luma(BADGE, "code.ips"), &ips(BADGE_THEIRS));
                w
            },
            on: &["badge"],
            off: &["badge"],
            in_effect: badge_untouched,
            not_lost: badge_untouched,
        },
        LumaCase {
            name: "남의 code.ips와 Nimbus의 act 패치",
            make: || {
                let w = World::new();
                w.title(Media::Nand, NNID, 3072);
                put(&w.luma(MSET, "code.ips"), FOREIGN_MSET);
                put(&act_path(&w), &ips(NIMBUS_ACT));
                w
            },
            on: &["mcopy", "act-language"],
            off: &["nnid", "act-language"],
            in_effect: patches_in_effect,
            not_lost: patches_not_lost,
        },
        LumaCase {
            name: "SatellaZone이 먼저 깔린 닌텐도 존",
            make: || {
                let w = World::new();
                w.add_zone();
                w.install_satellazone(THEIRS_LITE);
                w
            },
            on: &["zone-patch"],
            off: &["zone-patch"],
            in_effect: zone_in_effect,
            not_lost: zone_not_lost,
        },
    ]
}

fn luma_enable(w: &World, case: &LumaCase, stamp: &str) -> Result<(), String> {
    let (mut tool, mut plat) = w.tool(stamp);
    enable_with(&mut tool, &mut plat, case)
}

fn enable_with(tool: &mut Tool, plat: &mut FakePlat, case: &LumaCase) -> Result<(), String> {
    for id in case.on {
        enable(tool, plat, id).map_err(|e| format!("켜기({id}): {}", e.text()))?;
    }
    Ok(())
}

fn luma_disable(w: &World, case: &LumaCase, stamp: &str) -> Result<(), String> {
    let (mut tool, _plat) = w.tool(stamp);
    disable_with(&mut tool, case)
}

fn disable_with(tool: &mut Tool, case: &LumaCase) -> Result<(), String> {
    for id in case.off {
        let index = tool.pkg.find_feature(id).unwrap();
        tool.disable(index, &Quiet).map_err(|e| format!("끄기({id}): {}", e.text()))?;
    }
    Ok(())
}

fn luma_repair(w: &World, stamp: &str) -> Result<(), String> {
    let (mut tool, mut plat) = w.tool(stamp);
    tool.repair(&mut plat, &Quiet).map(|_| ()).map_err(|e| format!("손보기: {}", e.text()))
}

fn tree_difference(now: &[(String, Vec<u8>)], first: &[(String, Vec<u8>)]) -> Option<String> {
    if now == first {
        return None;
    }
    let names = |tree: &[(String, Vec<u8>)]| tree.iter().map(|(path, data)| format!("{path}:{}", data.len())).collect::<Vec<_>>().join(", ");
    Some(format!("luma 폴더가 처음과 다르다 — 지금 [{}] / 처음 [{}]", names(now), names(first)))
}

#[test]
fn power_cut_anywhere_while_patching_luma_keeps_other_projects_files() {
    let mut bad: Vec<String> = Vec::new();
    let mut gaps: Vec<String> = Vec::new();
    let mut points = 0;
    for case in luma_cases() {
        let first = luma_tree(&(case.make)());
        // 끊기지 않은 켜기 → 끄기는 처음으로 돌아온다
        {
            let w = (case.make)();
            (case.in_effect)(&w).unwrap();
            luma_enable(&w, &case, "s1").unwrap();
            (case.in_effect)(&w).unwrap();
            assert_ne!(luma_tree(&w), first, "{}: 켜면 무언가 달라져야 한다", case.name);
            luma_disable(&w, &case, "s2").unwrap();
            assert_eq!(tree_difference(&luma_tree(&w), &first), None, "{}", case.name);
        }
        for cut_disable in [false, true] {
            for next in ["그대로 둠", "손보기", "다시 켜기", "끄기"] {
                for n in 0.. {
                    assert!(n < 5000, "끊는 지점이 끝나지 않는다");
                    let w = (case.make)();
                    if cut_disable {
                        luma_enable(&w, &case, "s1").unwrap();
                    }
                    let done = cut_power(n, || if cut_disable { luma_disable(&w, &case, "s2") } else { luma_enable(&w, &case, "s2") });
                    if let Some(result) = done {
                        result.unwrap();
                        break;
                    }
                    points += 1;
                    let at = format!("{}, {} {n}번째 지점에서 끊김 → {next}", case.name, if cut_disable { "끄기" } else { "켜기" });
                    if let Err(e) = (case.not_lost)(&w) {
                        bad.push(format!("{at}: {e}"));
                    }
                    if next == "그대로 둠" {
                        // 사용자가 도구를 다시 열지 않고 쓰는 동안
                        if let Err(e) = (case.in_effect)(&w) {
                            gaps.push(format!("{at}: {e}"));
                        }
                        // 도구를 다시 열기만 해도(아무것도 고르지 않아도) 제자리에서 쓰인다
                        drop(w.tool("s3"));
                        if let Err(e) = (case.in_effect)(&w) {
                            bad.push(format!("{at}: 도구를 다시 연 뒤에도 {e}"));
                        }
                        continue;
                    }
                    let step = match next {
                        "손보기" => luma_repair(&w, "s3"),
                        "다시 켜기" => luma_enable(&w, &case, "s3"),
                        _ => Ok(()),
                    };
                    if let Err(e) = step {
                        bad.push(format!("{at}: {e}"));
                        continue;
                    }
                    if next != "끄기" {
                        if let Err(e) = (case.in_effect)(&w) {
                            bad.push(format!("{at}: 한 뒤에도 {e}"));
                        }
                    }
                    if let Err(e) = luma_disable(&w, &case, "s4") {
                        bad.push(format!("{at}: {e}"));
                        continue;
                    }
                    if let Some(e) = tree_difference(&luma_tree(&w), &first) {
                        bad.push(format!("{at}: 끝까지 끈 뒤 {e}"));
                    }
                }
            }
        }
    }
    println!("Luma 패치 켜기·끄기를 끊은 지점 {points}곳, 도구를 다시 열기 전까지 남의 것이 제자리에 없는 지점 {}곳", gaps.len());
    for gap in &gaps {
        println!("  {gap}");
    }
    assert!(points > 200, "끊는 지점이 너무 적다({points})");
    assert!(bad.is_empty(), "{}개:\n{}", bad.len(), bad.join("\n"));
}

#[test]
fn power_cut_while_disabling_under_a_swapped_file_keeps_the_original_patch() {
    // BadgeCade가 act 패치를 비켜 두고 자기 파일을 쓰는 동안 끈다(T63 5번): 비켜 둔 원래 파일에서 우리 조각만 뺀다.
    // 어느 지점에서 끊겨도 Nimbus의 레코드는 비켜 둔 파일에 있어야 하고, 다시 끄면 끊기지 않은 끄기와 같은 폴더가 된다
    let make = || {
        let w = World::new();
        put(&act_path(&w), &ips(NIMBUS_ACT));
        let (mut tool, mut plat) = w.tool("s1");
        enable(&mut tool, &mut plat, "act-language").unwrap();
        drop((tool, plat));
        badgecade_on(&w);
        w
    };
    let disable = |w: &World, stamp: &str| -> Result<(), String> {
        let (mut tool, _plat) = w.tool(stamp);
        let index = tool.pkg.find_feature("act-language").unwrap();
        tool.disable(index, &Quiet).map(|_| ()).map_err(|e| e.text().to_string())
    };
    let parked = |w: &World| format!("{}.badgecade-original", act_path(w));
    let want = {
        let w = make();
        disable(&w, "s2").unwrap();
        assert_eq!(get(&act_path(&w)), ips(BC_RECORDS));
        assert_eq!(get(&parked(&w)), ips(NIMBUS_ACT));
        luma_tree(&w)
    };
    let mut bad: Vec<String> = Vec::new();
    let mut points = 0;
    for n in 0.. {
        assert!(n < 5000, "끊는 지점이 끝나지 않는다");
        let w = make();
        if let Some(result) = cut_power(n, || disable(&w, "s2")) {
            result.unwrap();
            break;
        }
        points += 1;
        if get(&act_path(&w)) != ips(BC_RECORDS) {
            bad.push(format!("{n}번째 지점: 그쪽이 잠시 쓰는 파일이 바뀌었다"));
        }
        drop(w.tool("s3")); // 도구를 다시 열기만 한다
        if !ips_has(&parked(&w), NIMBUS_ACT) {
            bad.push(format!("{n}번째 지점: 도구를 다시 연 뒤 비켜 둔 파일에 Nimbus의 레코드가 없다"));
        }
        match disable(&w, "s4") {
            Ok(()) => {
                if let Some(e) = tree_difference(&luma_tree(&w), &want) {
                    bad.push(format!("{n}번째 지점: 다시 끈 뒤 {e}"));
                }
            }
            Err(e) => bad.push(format!("{n}번째 지점: 다시 끄기 실패 - {e}")),
        }
    }
    println!("비켜 둔 파일이 있는 끄기를 끊은 지점 {points}곳");
    assert!(points > 5, "끊는 지점이 너무 적다({points})");
    assert!(bad.is_empty(), "{}개:\n{}", bad.len(), bad.join("\n"));
}

// ── 쓰기 실패 전수 시험 ─────────────────────────────────────────────────
// 전원 차단 시험과 같은 지점에서, 이번에는 그 쓰기·본체 명령 하나만 실패시킨다(`util::fault`: SD가 꽉 참, AM의 거절).
// 도구는 꺼지지 않고 실패를 알린 뒤 계속 돈다: 뒷정리 코드가 돌고, 사용자는 같은 화면에서 바로 다시 하거나(같은 도구),
// 나갔다 들어와서(도구를 다시 엶) 한다. 어느 쪽이든 잃는 것이 없고, 끝까지 하면 실패가 없던 경우와 같아야 한다.

/// `run`을 돌리며 `after`번째 쓰기를 한 번 실패시킨다. (결과, 그 지점에 닿았는가)
fn fail_write<T>(after: u32, run: impl FnOnce() -> T) -> (T, bool) {
    fail_from(after, false, run)
}

/// `sd_gone`이면 그 지점부터 SD에 쓰는 일이 모두 실패한다(SD 카드가 빠짐). `run`이 끝나면 SD는 다시 꽂힌 것으로 친다.
fn fail_from<T>(after: u32, sd_gone: bool, run: impl FnOnce() -> T) -> (T, bool) {
    util::FAULT_AFTER.with(|left| left.set(Some(after)));
    util::FAULT_STICKS.with(|on| on.set(sd_gone));
    let result = run();
    let hit = util::FAULT_AFTER.with(|left| left.replace(None)).is_none();
    util::FAULT_STICKS.with(|on| on.set(false));
    util::SD_GONE.with(|gone| gone.set(false));
    (result, hit)
}

#[test]
fn a_failed_write_anywhere_in_the_install_loses_nothing_and_can_be_retried_or_undone() {
    let mut bad: Vec<String> = Vec::new();
    let (mut points, mut tolerated) = (0, 0);
    for world in cut_worlds() {
        let (start, baseline) = uncut_roundtrip(&world);
        for (install_again, reopen) in [(true, false), (true, true), (false, false), (false, true)] {
            for n in 0.. {
                assert!(n < 5000, "실패 지점이 끝나지 않는다");
                let w = (world.make)();
                let (mut tool, mut plat) = w.tool("20260103-000000");
                let (result, hit) = fail_write(n, || forge_install(&w, &mut tool, &mut plat, &Quiet));
                if !hit {
                    result.unwrap();
                    break;
                }
                points += 1;
                let at = format!(
                    "{}, 설치 {n}번째 쓰기 실패 → {}{}",
                    world.name,
                    if reopen { "도구를 다시 열어 " } else { "같은 도구로 " },
                    if install_again { "설치를 마저 하고 되돌림" } else { "되돌림" }
                );
                if let Err(e) = purchased_tickets_kept(&w, &start) {
                    bad.push(format!("{at}: {e}"));
                }
                if console(&w, world.tids).saves != start.saves {
                    bad.push(format!("{at}: 설치가 세이브를 바꿨다"));
                }
                if result.is_ok() {
                    // 실패를 넘긴 경우(지우지 못한 임시 파일 등): 설치는 온전히 끝나 있어야 한다
                    tolerated += 1;
                    if console(&w, world.tids).titles.iter().any(|t| t.version != Some(target_version(t.tid))) {
                        bad.push(format!("{at}: 성공이라고 했는데 목표판이 설치돼 있지 않다"));
                    }
                }
                if reopen {
                    drop((tool, plat));
                    (tool, plat) = w.tool("20260105-000000");
                }
                if install_again {
                    match install_with(&mut tool, &mut plat, "20260105-000000") {
                        Ok(()) => {
                            let now = console(&w, world.tids);
                            if now.titles.iter().any(|t| t.version != Some(target_version(t.tid))) || purchased_tickets_kept(&w, &start).is_err() || now.saves != start.saves {
                                bad.push(format!("{at}: 설치를 마친 상태가 이상하다"));
                            }
                        }
                        Err(e) => {
                            bad.push(format!("{at}: {e}"));
                            continue;
                        }
                    }
                }
                if let Err(e) = rollback_with(&w, &mut tool, &mut plat, "20260106-000000", true) {
                    bad.push(format!("{at}: {e}"));
                    continue;
                }
                if let Err(e) = settled(&console(&w, world.tids), &baseline, &start, &start.saves) {
                    bad.push(format!("{at}: 되돌린 뒤 {e}"));
                }
            }
        }
    }
    println!("설치 중 쓰기를 실패시킨 지점 {points}곳(실패를 넘기고 끝난 경우 {tolerated}곳)");
    assert!(points > 200, "실패 지점이 너무 적다({points})");
    assert!(bad.is_empty(), "{}개:\n{}", bad.len(), bad.join("\n"));
}

#[test]
fn a_failed_write_anywhere_in_the_rollback_can_be_retried_without_losing_progress() {
    let mut bad: Vec<String> = Vec::new();
    let (mut points, mut tolerated) = (0, 0);
    for world in cut_worlds() {
        let (start, baseline) = uncut_roundtrip(&world);
        for (with_save, reopen) in [(true, false), (true, true), (false, false), (false, true)] {
            for n in 0.. {
                assert!(n < 5000, "실패 지점이 끝나지 않는다");
                let w = (world.make)();
                finish_install(&w, "20260103-000000").unwrap();
                put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"late progress");
                put(&format!("{}/saves/extdata/00000278/meet_u000.dat", w.console), &[7u8; 900]);
                let late = console(&w, world.tids).saves;
                let want = &start.saves;
                let saved = forge::saved_before(&w.sd, &Package::load(&w.pkg).unwrap().forges[0]).expect("설치 전 세이브가 지정돼 있어야 한다");
                let (mut tool, mut plat) = w.tool("20260106-000000");
                let (result, hit) = fail_write(n, || rollback_with(&w, &mut tool, &mut plat, "20260106-000000", with_save));
                if !hit {
                    result.unwrap();
                    break;
                }
                points += 1;
                let at = format!(
                    "{}, 되돌리기({}) {n}번째 쓰기 실패 → {}",
                    world.name,
                    if with_save { "세이브도" } else { "자동 지정" },
                    if reopen { "도구를 다시 열어 다시 함" } else { "같은 도구로 다시 함" }
                );
                if let Err(e) = purchased_tickets_kept(&w, &start) {
                    bad.push(format!("{at}: {e}"));
                }
                if savebak::verify(&saved, &Quiet).is_err() {
                    bad.push(format!("{at}: 설치 전 세이브 백업이 상했다"));
                }
                let now = console(&w, world.tids).saves;
                if now != late && !save_backed_up(&w, &late) {
                    bad.push(format!("{at}: 후기판 진행이 본체에서 바뀌었는데 온전한 백업이 없다"));
                }
                // 꺼지지 않았다: 세이브는 반쯤 쓴 채로 남지 않고 후기판 진행 그대로이거나 설치 전 것이어야 한다
                if now != late && now != start.saves {
                    bad.push(format!("{at}: 실패한 뒤 세이브가 어느 쪽도 아니다(반쯤 쓰임)"));
                }
                if result.is_ok() {
                    tolerated += 1;
                    if let Err(e) = settled(&console(&w, world.tids), &baseline, &start, want) {
                        bad.push(format!("{at}: 성공이라고 했는데 {e}"));
                    }
                }
                if reopen {
                    drop((tool, plat));
                    (tool, plat) = w.tool("20260107-000000");
                }
                if let Err(e) = rollback_with(&w, &mut tool, &mut plat, "20260107-000000", with_save) {
                    bad.push(format!("{at}: 다시 하기 실패 - {e}"));
                    continue;
                }
                if let Err(e) = settled(&console(&w, world.tids), &baseline, &start, want) {
                    bad.push(format!("{at}: 다시 한 뒤 {e}"));
                }
                if !save_backed_up(&w, &late) {
                    bad.push(format!("{at}: 후기판 진행의 백업이 남지 않았다"));
                }
            }
        }
    }
    println!("되돌리기 중 쓰기를 실패시킨 지점 {points}곳(실패를 넘기고 끝난 경우 {tolerated}곳)");
    assert!(points > 200, "실패 지점이 너무 적다({points})");
    assert!(bad.is_empty(), "{}개:\n{}", bad.len(), bad.join("\n"));
}

#[test]
fn a_failed_write_anywhere_while_patching_luma_keeps_other_projects_files_in_place() {
    let mut bad: Vec<String> = Vec::new();
    let (mut points, mut tolerated) = (0, 0);
    for case in luma_cases() {
        let first = luma_tree(&(case.make)());
        for fail_disable in [false, true] {
            for next in ["그대로 둠", "손보기", "다시 켜기", "끄기"] {
                for reopen in [false, true] {
                    for n in 0.. {
                        assert!(n < 5000, "실패 지점이 끝나지 않는다");
                        let w = (case.make)();
                        if fail_disable {
                            luma_enable(&w, &case, "s1").unwrap();
                        }
                        let (mut tool, mut plat) = w.tool("s2");
                        let (result, hit) = fail_write(n, || if fail_disable { disable_with(&mut tool, &case) } else { enable_with(&mut tool, &mut plat, &case) });
                        if !hit {
                            result.unwrap();
                            break;
                        }
                        points += 1;
                        tolerated += result.is_ok() as u32;
                        let at = format!(
                            "{}, {} {n}번째 쓰기 실패 → {}{next}",
                            case.name,
                            if fail_disable { "끄기" } else { "켜기" },
                            if reopen { "도구를 다시 열어 " } else { "같은 도구로 " }
                        );
                        // 꺼지지 않았다: 실패를 알린 그 순간에도 남의 것은 제자리에서 쓰여야 한다(도구를 다시 열지 않고 나갈 수 있다)
                        if let Err(e) = (case.in_effect)(&w) {
                            bad.push(format!("{at}: 실패 직후 {e}"));
                        }
                        if reopen {
                            drop((tool, plat));
                            (tool, plat) = w.tool("s3");
                        }
                        let step = match next {
                            "손보기" => tool.repair(&mut plat, &Quiet).map(|_| ()).map_err(|e| format!("손보기: {}", e.text())),
                            "다시 켜기" => enable_with(&mut tool, &mut plat, &case),
                            _ => Ok(()),
                        };
                        if let Err(e) = step {
                            bad.push(format!("{at}: {e}"));
                            continue;
                        }
                        if let Err(e) = (case.in_effect)(&w) {
                            bad.push(format!("{at}: 한 뒤에도 {e}"));
                        }
                        if next == "그대로 둠" {
                            continue;
                        }
                        if let Err(e) = disable_with(&mut tool, &case) {
                            bad.push(format!("{at}: {e}"));
                            continue;
                        }
                        if let Some(e) = tree_difference(&luma_tree(&w), &first) {
                            bad.push(format!("{at}: 끝까지 끈 뒤 {e}"));
                        }
                    }
                }
            }
        }
    }
    println!("Luma 패치 켜기·끄기 중 쓰기를 실패시킨 지점 {points}곳(실패를 넘기고 끝난 경우 {tolerated}곳)");
    assert!(points > 200, "실패 지점이 너무 적다({points})");
    assert!(bad.is_empty(), "{}개:\n{}", bad.len(), bad.join("\n"));
}

// ── SD 카드가 빠진 경우 ──────────────────────────────────────────────────
// 어느 지점부터 SD에 쓰는 일이 모두 실패한다(뒷정리도 실패한다). 본체 저장소의 명령(티켓, 시스템 세이브)은 계속 된다.
// SD를 다시 꽂고 도구를 다시 열면 전원이 끊겼을 때와 같은 약속이 지켜져야 한다.

#[test]
fn sd_card_pulled_anywhere_in_the_install_or_rollback_loses_nothing() {
    let mut bad: Vec<String> = Vec::new();
    let mut points = 0;
    for world in cut_worlds() {
        let (start, baseline) = uncut_roundtrip(&world);
        // 설치하다 빠짐 → 다시 꽂고 설치를 마저 한 뒤 되돌림 / 바로 되돌림
        for install_again in [true, false] {
            for n in 0.. {
                assert!(n < 5000, "실패 지점이 끝나지 않는다");
                let w = (world.make)();
                let (mut tool, mut plat) = w.tool("20260103-000000");
                let (result, hit) = fail_from(n, true, || forge_install(&w, &mut tool, &mut plat, &Quiet));
                drop((tool, plat));
                if !hit {
                    result.unwrap();
                    break;
                }
                points += 1;
                let at = format!("{}, 설치 {n}번째 지점에서 SD가 빠짐 → {}", world.name, if install_again { "설치를 마저 하고 되돌림" } else { "되돌림" });
                if let Err(e) = purchased_tickets_kept(&w, &start) {
                    bad.push(format!("{at}: {e}"));
                }
                if console(&w, world.tids).saves != start.saves {
                    bad.push(format!("{at}: 설치가 세이브를 바꿨다"));
                }
                if install_again {
                    if let Err(e) = finish_install(&w, "20260105-000000") {
                        bad.push(format!("{at}: {e}"));
                        continue;
                    }
                    let now = console(&w, world.tids);
                    if now.titles.iter().any(|t| t.version != Some(target_version(t.tid))) || purchased_tickets_kept(&w, &start).is_err() || now.saves != start.saves {
                        bad.push(format!("{at}: 설치를 마친 상태가 이상하다"));
                    }
                }
                if let Err(e) = finish_rollback(&w, "20260106-000000", true) {
                    bad.push(format!("{at}: {e}"));
                    continue;
                }
                if let Err(e) = settled(&console(&w, world.tids), &baseline, &start, &start.saves) {
                    bad.push(format!("{at}: 되돌린 뒤 {e}"));
                }
            }
        }
        // 되돌리다 빠짐 → 다시 꽂고 다시 함
        for with_save in [true, false] {
            for n in 0.. {
                assert!(n < 5000, "실패 지점이 끝나지 않는다");
                let w = (world.make)();
                finish_install(&w, "20260103-000000").unwrap();
                put(&format!("{}/saves/system/00020278/meet.dat", w.console), b"late progress");
                put(&format!("{}/saves/extdata/00000278/meet_u000.dat", w.console), &[7u8; 900]);
                let late = console(&w, world.tids).saves;
                let want = &start.saves;
                let saved = forge::saved_before(&w.sd, &Package::load(&w.pkg).unwrap().forges[0]).expect("설치 전 세이브가 지정돼 있어야 한다");
                let (mut tool, mut plat) = w.tool("20260106-000000");
                let (result, hit) = fail_from(n, true, || rollback_with(&w, &mut tool, &mut plat, "20260106-000000", with_save));
                drop((tool, plat));
                if !hit {
                    result.unwrap();
                    break;
                }
                points += 1;
                let at = format!("{}, 되돌리기({}) {n}번째 지점에서 SD가 빠짐", world.name, if with_save { "세이브도" } else { "자동 지정" });
                if let Err(e) = purchased_tickets_kept(&w, &start) {
                    bad.push(format!("{at}: {e}"));
                }
                if savebak::verify(&saved, &Quiet).is_err() {
                    bad.push(format!("{at}: 설치 전 세이브 백업이 상했다"));
                }
                if console(&w, world.tids).saves != late && !save_backed_up(&w, &late) {
                    bad.push(format!("{at}: 후기판 진행이 본체에서 바뀌었는데 온전한 백업이 없다"));
                }
                if let Err(e) = finish_rollback(&w, "20260107-000000", with_save) {
                    bad.push(format!("{at}: 다시 하기 실패 - {e}"));
                    continue;
                }
                if let Err(e) = settled(&console(&w, world.tids), &baseline, &start, want) {
                    bad.push(format!("{at}: 다시 한 뒤 {e}"));
                }
                if !save_backed_up(&w, &late) {
                    bad.push(format!("{at}: 후기판 진행의 백업이 남지 않았다"));
                }
            }
        }
    }
    println!("설치·되돌리기 중 SD를 뺀 지점 {points}곳");
    assert!(points > 400, "실패 지점이 너무 적다({points})");
    assert!(bad.is_empty(), "{}개:\n{}", bad.len(), bad.join("\n"));
}

#[test]
fn sd_card_pulled_anywhere_while_patching_luma_keeps_other_projects_files() {
    let mut bad: Vec<String> = Vec::new();
    let mut points = 0;
    for case in luma_cases() {
        let first = luma_tree(&(case.make)());
        for fail_disable in [false, true] {
            for next in ["그대로 둠", "손보기", "다시 켜기", "끄기"] {
                for n in 0.. {
                    assert!(n < 5000, "실패 지점이 끝나지 않는다");
                    let w = (case.make)();
                    if fail_disable {
                        luma_enable(&w, &case, "s1").unwrap();
                    }
                    let (mut tool, mut plat) = w.tool("s2");
                    let (result, hit) = fail_from(n, true, || if fail_disable { disable_with(&mut tool, &case) } else { enable_with(&mut tool, &mut plat, &case) });
                    drop((tool, plat));
                    if !hit {
                        result.unwrap();
                        break;
                    }
                    points += 1;
                    let at = format!("{}, {} {n}번째 지점에서 SD가 빠짐 → {next}", case.name, if fail_disable { "끄기" } else { "켜기" });
                    if let Err(e) = (case.not_lost)(&w) {
                        bad.push(format!("{at}: {e}"));
                    }
                    if next == "그대로 둠" {
                        drop(w.tool("s3")); // SD를 다시 꽂고 도구를 열기만 한다
                        if let Err(e) = (case.in_effect)(&w) {
                            bad.push(format!("{at}: 도구를 다시 연 뒤에도 {e}"));
                        }
                        continue;
                    }
                    let step = match next {
                        "손보기" => luma_repair(&w, "s3"),
                        "다시 켜기" => luma_enable(&w, &case, "s3"),
                        _ => Ok(()),
                    };
                    if let Err(e) = step {
                        bad.push(format!("{at}: {e}"));
                        continue;
                    }
                    if next != "끄기" {
                        if let Err(e) = (case.in_effect)(&w) {
                            bad.push(format!("{at}: 한 뒤에도 {e}"));
                        }
                    }
                    if let Err(e) = luma_disable(&w, &case, "s4") {
                        bad.push(format!("{at}: {e}"));
                        continue;
                    }
                    if let Some(e) = tree_difference(&luma_tree(&w), &first) {
                        bad.push(format!("{at}: 끝까지 끈 뒤 {e}"));
                    }
                }
            }
        }
    }
    println!("Luma 패치 켜기·끄기 중 SD를 뺀 지점 {points}곳");
    assert!(points > 200, "실패 지점이 너무 적다({points})");
    assert!(bad.is_empty(), "{}개:\n{}", bad.len(), bad.join("\n"));
}
