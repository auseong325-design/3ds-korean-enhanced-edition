//! SD 카드의 기록이 어느 본체(와 NAND)의 것인지 가린다.
//!
//! 티켓 사본·설치 표식·되돌리기용 CIA·만들어 설치 메모·세이브 백업은 그것을 만든 본체의 것이다.
//! SD 카드를 다른 본체에 꽂거나 같은 SD를 sysNAND와 EmuNAND가 함께 쓰면, 남의 기록으로 되돌리기(남의 세이브를 덮어씀)를 하게 된다.
//! 그래서 `k3ee/home.txt`에 기록의 주인을 적어 두고, 다른 본체에서 켜면 그 폴더들을 `k3ee/homes/<주인>/`으로 치운다
//! (지우지 않는다. 원래 본체에서 다시 켜면 돌아온다).
//!
//! `home.txt`의 내용: 주인의 표식 한 줄. 옮기는 도중에는 `-`(주인 없음: 치우기는 끝났고 들여오기가 남았다).

use super::util;
use super::{Fail, Res};
use crate::fail;

/// 본체마다 따로 두는 폴더(`k3ee` 아래)
pub const KEPT: [&str; 5] = ["tickets", "installing", "rollback", "forge", "save-backup"];
const MOVING: &str = "-";

/// 본체 표식: 본체 번호의 해시 앞 8자리와 지금 켠 NAND(`s` = sysNAND, `e<번호>` = EmuNAND). 본체 번호 자체는 SD에 적지 않는다.
pub fn tag_of(device_id: u32, emunand: Option<u32>) -> String {
    let mut seed = b"k3ee-home".to_vec();
    seed.extend_from_slice(&device_id.to_le_bytes());
    let hash = super::sha256::sha256(&seed);
    let head: String = hash[..4].iter().map(|b| format!("{b:02x}")).collect();
    match emunand {
        None => format!("{head}-s"),
        Some(index) => format!("{head}-e{index}"),
    }
}

fn valid(tag: &str) -> bool {
    !tag.is_empty() && tag != MOVING && tag.len() <= 32 && tag.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
}

fn move_dir(from: &str, to: &str) -> Res<()> {
    if util::exists(to) {
        fail!("옮길 자리에 이미 폴더가 있습니다: {to}");
    }
    util::mkdirs(util::parent(to))?;
    util::rename(from, to).map_err(|e| Fail::Msg(format!("폴더를 옮기지 못했습니다: {from} ({e})")))
}

/// 기록을 지금 본체(`tag`)의 것으로 맞춘다. 다른 본체의 기록을 치웠으면 그 본체의 표식을 돌려준다.
///
/// 실패하면 기록이 누구 것인지 보장할 수 없다: 부르는 쪽은 도구를 더 진행하지 않는다.
pub fn settle(sd: &str, tag: &str) -> Res<Option<String>> {
    if !valid(tag) {
        fail!("본체 표식이 올바르지 않습니다");
    }
    let root = format!("{sd}/k3ee");
    let file = format!("{root}/home.txt");
    util::mend(&file)?; // 표식을 바꿔 쓰다 꺼졌으면 쓰기 전 것으로 되돌린다(없는 것으로 읽으면 남의 기록을 이 본체의 것으로 본다)
    let owner = match util::read_file(&file, 256) {
        Ok(data) => String::from_utf8_lossy(&data).trim().to_string(),
        Err(_) if !util::exists(&file) => String::new(),
        Err(e) => return Err(e),
    };
    if owner.is_empty() {
        // 주인이 적히지 않은 기록(이 표식을 두기 전의 것)은 지금 본체의 것으로 본다
        util::mkdirs(&root)?;
        util::write_file(&file, format!("{tag}\n").as_bytes())?;
        return Ok(None);
    }
    if owner != MOVING && !valid(&owner) {
        fail!("SD 카드의 k3ee/home.txt를 읽을 수 없습니다(내용이 올바르지 않습니다)");
    }
    let foreign = owner != tag && owner != MOVING;
    if foreign {
        for name in KEPT {
            let here = format!("{root}/{name}");
            if util::exists(&here) {
                move_dir(&here, &format!("{root}/homes/{owner}/{name}"))?;
            }
        }
        util::write_file(&file, format!("{MOVING}\n").as_bytes())?;
    }
    // 이 본체의 기록이 치워져 있으면 들여온다(도중에 끊긴 들여오기도 여기서 마저 한다)
    let stash = format!("{root}/homes/{tag}");
    for name in KEPT {
        let (there, here) = (format!("{stash}/{name}"), format!("{root}/{name}"));
        if util::exists(&there) {
            move_dir(&there, &here)?;
        }
    }
    util::prune_empty(&stash, &root);
    if owner != tag {
        util::write_file(&file, format!("{tag}\n").as_bytes())?;
    }
    Ok(foreign.then_some(owner))
}
