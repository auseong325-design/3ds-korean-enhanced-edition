//! Luma3DS 3GX 플러그인 로더가 우리가 패치하는 앱에 플러그인을 거는지 본다(docs/TESTING.md T65).
//!
//! 플러그인은 앱이 뜬 뒤 그 코드를 메모리에서 고친다. 우리 패치와 같은 곳을 고치거나 메모리를 함께 쓰면 멈출 수 있는데,
//! 남의 플러그인이 무엇을 고치는지는 알 수 없으므로 거는지 여부만 알리고(막지 않는다) 문제가 생기면 끄고 확인하게 한다.
//! 규칙은 Luma3DS의 로더를 그대로 따른다(Luma3DS loader.c·rosalina plugin/file_loader.c·3gx.c·plgloader.c):
//!
//! - 플러그인을 거는 것은 앱·체험판·시스템 앱뿐이다: `(ID 상위 & 0xFFFFFFED) == 0x00040000`. HOME 메뉴(애플릿)·시스템 모듈은 아니다.
//! - `luma/plugins/user_param.bin`(앞 4바이트 "PERS")에 사용자 지정 경로가 있고 그 하위 ID가 0(모두)이거나 이 앱이면 그 파일만 쓴다.
//! - 아니면 `luma/plugins/<ID 16자리>/`에서 이름 끝이 `3gx`인 첫 파일, 없으면 `luma/plugins/default.3gx`.
//! - 머리의 마법값은 `3GX$0002`·`3GX$0003`. 호환 비트(0x30의 4~5비트)가 1이면 에뮬레이터 전용이라 본체에서 걸지 않는다.
//!   대상 목록(0x80: 개수, 0x84: 위치)이 비면 모든 앱, 아니면 ID 하위 32비트가 목록에 있을 때만 건다.
//!
//! 플러그인 로더가 켜져 있는지(`luma/config.ini`의 `plugin_loader_enabled`)는 화면 쪽이 함께 본다.

use std::io::{Seek, SeekFrom};

use super::util;

const USER_PARAM: &str = "luma/plugins/user_param.bin";
const USER_MAGIC: &[u8; 4] = b"PERS";
const USER_PARAM_SIZE: usize = 4 + 4 + 4 + 256 + 128;
const HEADER: usize = 0x88;
/// 대상 목록을 읽는 한도(이보다 길면 읽은 데까지만 본다)
const MAX_TARGETS: u32 = 4096;

/// Luma가 이 ID의 앱에 플러그인을 찾아 보는가.
pub fn loader_looks_at(tid: u64) -> bool {
    ((tid >> 32) as u32 & 0xFFFF_FFED) == 0x0004_0000
}

fn read_at(path: &str, offset: u64, len: usize) -> Option<Vec<u8>> {
    let mut file = std::fs::File::open(path).ok()?;
    file.seek(SeekFrom::Start(offset)).ok()?;
    let mut data = vec![0; len];
    let got = util::read_full(&mut file, &mut data).ok()?;
    data.truncate(got);
    Some(data)
}

fn u32_at(data: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(data[at..at + 4].try_into().unwrap())
}

/// 이 플러그인 파일을 Luma가 본체에서 이 앱에 거는가. 머리를 읽지 못하거나 3GX가 아니면 Luma가 오류만 띄우고 걸지 않는다.
/// 모르는 판(3GX$0004 등)은 앞으로의 Luma가 걸 수도 있어 건다고 본다.
pub fn targets(path: &str, tid: u64) -> bool {
    let Some(head) = read_at(path, 0, HEADER) else {
        return false;
    };
    if head.len() < 8 || &head[..4] != b"3GX$" {
        return false;
    }
    if !matches!(&head[4..8], b"0002" | b"0003") {
        return true;
    }
    if head.len() < HEADER {
        return false;
    }
    if (u32_at(&head, 0x30) >> 4) & 3 == 1 {
        return false; // 에뮬레이터 전용
    }
    let (count, at) = (u32_at(&head, 0x80), u32_at(&head, 0x84));
    if count == 0 {
        return true;
    }
    let count = count.min(MAX_TARGETS) as usize;
    let Some(list) = read_at(path, u64::from(at), count * 4) else {
        return false;
    };
    list.chunks_exact(4).any(|t| u32::from_le_bytes(t.try_into().unwrap()) == tid as u32)
}

/// 이 앱에 걸릴 수 있는 플러그인 파일의 SD 경로(`luma/plugins/…` 꼴). 없으면 None.
/// 폴더에 3gx가 여럿이면 Luma는 폴더를 읽은 순서의 첫 것을 쓰는데 그 순서는 알 수 없어, 하나라도 걸리면 알린다.
pub fn plugin_for(sd: &str, tid: u64) -> Option<String> {
    if !loader_looks_at(tid) {
        return None;
    }
    if let Some(user) = read_at(&util::join(sd, USER_PARAM), 0, USER_PARAM_SIZE) {
        // 마법값 4 + PluginLoadParameters(noFlash·전략·유지 각 1바이트, 채움 1, 하위 ID 4, 경로 256, 설정 128). 덜 있으면 Luma도 쓰지 않는다
        if user.len() == USER_PARAM_SIZE && &user[..4] == USER_MAGIC {
            let low = u32_at(&user, 8);
            if low == 0 || low == tid as u32 {
                let raw = &user[12..];
                let path = String::from_utf8_lossy(&raw[..raw.iter().position(|&b| b == 0).unwrap_or(raw.len())]).into_owned();
                let rel = path.trim_start_matches('/').to_string();
                // Luma는 이 파일을 열지 못하면 다른 플러그인으로 넘어가지 않는다
                return (!rel.is_empty() && targets(&util::join(sd, &rel), tid)).then_some(rel);
            }
        }
    }
    let folder = format!("luma/plugins/{tid:016X}");
    let mut candidates: Vec<String> = util::list_dir(&util::join(sd, &folder))
        .map(|entries| {
            entries
                .into_iter()
                .filter(|e| !e.is_dir && e.name.encode_utf16().count() > 5 && e.name.ends_with("3gx"))
                .map(|e| format!("{folder}/{}", e.name))
                .collect()
        })
        .unwrap_or_default();
    if candidates.is_empty() {
        candidates.push("luma/plugins/default.3gx".into());
    }
    candidates.into_iter().find(|rel| targets(&util::join(sd, rel), tid))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn plugin(version: &[u8; 4], flags: u32, titles: &[u32]) -> Vec<u8> {
        let mut data = vec![0u8; 0x9C];
        data[..4].copy_from_slice(b"3GX$");
        data[4..8].copy_from_slice(version);
        data[0x30..0x34].copy_from_slice(&flags.to_le_bytes());
        data[0x80..0x84].copy_from_slice(&(titles.len() as u32).to_le_bytes());
        let list_at = data.len() as u32;
        data[0x84..0x88].copy_from_slice(&list_at.to_le_bytes());
        for t in titles {
            data.extend_from_slice(&t.to_le_bytes());
        }
        data
    }

    fn sd() -> String {
        static SERIAL: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let n = SERIAL.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        let root = format!("{}/k3ee-plugins-{}-{n}", std::env::temp_dir().to_string_lossy().replace('\\', "/"), std::process::id());
        let _ = util::remove_tree(&root);
        util::mkdirs(&root).unwrap();
        root
    }

    const BADGE: u64 = 0x0004000000153500;
    const MSET: u64 = 0x0004001000027000;
    const HOME: u64 = 0x0004003000008F02;

    #[test]
    fn which_titles_luma_looks_at() {
        assert!(loader_looks_at(BADGE) && loader_looks_at(MSET) && loader_looks_at(0x0004000200153500) && loader_looks_at(0x0004001200027000));
        assert!(!loader_looks_at(HOME) && !loader_looks_at(0x0004013000003802) && !loader_looks_at(0x0004000E00153500));
    }

    #[test]
    fn title_folder_then_default_with_targets() {
        let sd = sd();
        assert_eq!(plugin_for(&sd, BADGE), None);
        // default.3gx: 대상 목록이 비면 모든 앱(HOME 메뉴는 Luma가 보지 않는다)
        util::write_file(&util::join(&sd, "luma/plugins/default.3gx"), &plugin(b"0003", 0, &[])).unwrap();
        assert_eq!(plugin_for(&sd, BADGE).as_deref(), Some("luma/plugins/default.3gx"));
        assert_eq!(plugin_for(&sd, HOME), None);
        // 대상 목록은 ID 하위 32비트로 견준다
        util::write_file(&util::join(&sd, "luma/plugins/default.3gx"), &plugin(b"0003", 0, &[0x00027000])).unwrap();
        assert_eq!(plugin_for(&sd, BADGE), None);
        assert!(plugin_for(&sd, MSET).is_some());
        // 앱 폴더의 3gx가 있으면 그것(이름 끝 3gx, 다섯 글자 넘게; 폴더는 아니다)
        let folder = format!("luma/plugins/{BADGE:016X}");
        util::mkdirs(&util::join(&sd, &format!("{folder}/sub.3gx"))).unwrap();
        util::write_file(&util::join(&sd, &format!("{folder}/a.3gx")), &plugin(b"0003", 0, &[])).unwrap(); // 다섯 글자: 건너뛴다
        util::write_file(&util::join(&sd, &format!("{folder}/readme.txt")), b"x").unwrap();
        assert_eq!(plugin_for(&sd, BADGE), None);
        util::write_file(&util::join(&sd, &format!("{folder}/cheats.3gx")), &plugin(b"0002", 0, &[0x00153500])).unwrap();
        assert_eq!(plugin_for(&sd, BADGE), Some(format!("{folder}/cheats.3gx")));
        // 앱 폴더의 것이 이 앱을 대상으로 하지 않으면 Luma는 default로 넘어가지 않는다(오류만 띄운다)
        util::write_file(&util::join(&sd, &format!("{folder}/cheats.3gx")), &plugin(b"0003", 0, &[1])).unwrap();
        util::write_file(&util::join(&sd, "luma/plugins/default.3gx"), &plugin(b"0003", 0, &[])).unwrap();
        assert_eq!(plugin_for(&sd, BADGE), None);
        util::remove_tree(&sd).unwrap();
    }

    #[test]
    fn emulator_only_broken_and_future_files() {
        let sd = sd();
        let path = util::join(&sd, "luma/plugins/default.3gx");
        util::write_file(&path, &plugin(b"0003", 1 << 4, &[])).unwrap();
        assert!(!targets(&path, BADGE), "에뮬레이터 전용");
        util::write_file(&path, &plugin(b"0003", 2 << 4, &[])).unwrap();
        assert!(targets(&path, BADGE), "본체·에뮬레이터 모두");
        util::write_file(&path, b"not a plugin").unwrap();
        assert!(!targets(&path, BADGE));
        util::write_file(&path, &plugin(b"0003", 0, &[])[..0x40]).unwrap();
        assert!(!targets(&path, BADGE), "머리가 잘렸다: Luma가 오류만 띄운다");
        util::write_file(&path, b"3GX$0004").unwrap();
        assert!(targets(&path, BADGE), "모르는 판은 건다고 본다");
        let mut short_list = plugin(b"0003", 0, &[0x00153500]);
        short_list.truncate(0x9E);
        util::write_file(&path, &short_list).unwrap();
        assert!(!targets(&path, BADGE));
        util::remove_tree(&sd).unwrap();
    }

    #[test]
    fn user_parameters_override_the_search() {
        let sd = sd();
        let mut user = USER_MAGIC.to_vec();
        user.extend_from_slice(&[0, 0, 1, 0]);
        user.extend_from_slice(&0x00153500u32.to_le_bytes());
        let mut path = b"/3ds/picked.3gx".to_vec();
        path.resize(256, 0);
        user.extend_from_slice(&path);
        user.extend_from_slice(&[0; 128]);
        assert_eq!(user.len(), USER_PARAM_SIZE);
        util::write_file(&util::join(&sd, USER_PARAM), &user[..USER_PARAM_SIZE - 1]).unwrap();
        util::write_file(&util::join(&sd, "luma/plugins/default.3gx"), &plugin(b"0003", 0, &[])).unwrap();
        assert!(plugin_for(&sd, BADGE).is_some(), "덜 적힌 파일은 Luma도 쓰지 않는다");
        util::write_file(&util::join(&sd, USER_PARAM), &user).unwrap();
        // 지정한 파일이 없다: 그 앱에는 아무 플러그인도 걸리지 않는다. 다른 앱은 보통 규칙
        assert_eq!(plugin_for(&sd, BADGE), None);
        assert_eq!(plugin_for(&sd, MSET).as_deref(), Some("luma/plugins/default.3gx"));
        util::write_file(&util::join(&sd, "3ds/picked.3gx"), &plugin(b"0003", 0, &[])).unwrap();
        assert_eq!(plugin_for(&sd, BADGE).as_deref(), Some("3ds/picked.3gx"));
        // 하위 ID 0은 모든 앱
        user[8..12].copy_from_slice(&0u32.to_le_bytes());
        util::write_file(&util::join(&sd, USER_PARAM), &user).unwrap();
        assert_eq!(plugin_for(&sd, MSET).as_deref(), Some("3ds/picked.3gx"));
        util::remove_tree(&sd).unwrap();
    }
}
