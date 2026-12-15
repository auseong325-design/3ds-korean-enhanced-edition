//! HOME의 미버스와 BadgeCade가 공유하는 OLV. 손보기에서만, SD에 남은 사용자의
//! 철회 레코드를 검증해 병합한다. 서버 전환·계정·무선 설정은 건드리지 않는다.
use super::*;
use crate::core::ips::Record;
use serde_json::Value;

// 일본판 순정 OLV v4096 .code에서 STOCK 문자열이 한 번 나오는 위치(0 기준).
// SD 설정이 이 범위 밖의 코드를 쓰게 할 수 없다.
const START: u32 = 0x5748c;
const STOCK: &[u8] = b"https://discovery.olv.nintendo.net/v1/endpoint\0";
const PRETENDO: &[u8] = b"https://discovery.olv.pretendo.cc/v1/endpoint\0";
const GALLERY: &[u8] = b"https://olv.badgecade.com/v1/endpoint\0";
const END: u32 = START + STOCK.len() as u32;

fn overlaps(r: &Record) -> bool {
    r.offset < END && r.offset + r.data.len() as u32 > START
}

fn address(records: &Records) -> Vec<u8> {
    let mut url = STOCK.to_vec();
    for r in records.list.iter().filter(|r| overlaps(r)) {
        let lo = START.max(r.offset);
        let hi = END.min(r.offset + r.data.len() as u32);
        url[(lo - START) as usize..(hi - START) as usize].copy_from_slice(&r.data[(lo - r.offset) as usize..(hi - r.offset) as usize]);
    }
    url
}

pub(super) fn opposite_routes(current: &Records, base: &Records) -> bool {
    let (a, b) = (address(current), address(base));
    (a.starts_with(PRETENDO) && b.starts_with(GALLERY)) || (a.starts_with(GALLERY) && b.starts_with(PRETENDO))
}

fn off(folder: &str) -> bool {
    // 꺼짐 표식만 남은 중간 상태, 읽기 실패, 예전 버전에는 손대지 않는다.
    let Ok(entries) = util::list_dir(folder) else { return false };
    if entries.iter().any(|e| e.name.eq_ignore_ascii_case("proxyless")) || !entries.iter().any(|e| !e.is_dir && e.name.eq_ignore_ascii_case("proxyless-off")) {
        return false;
    }
    let Ok(data) = util::read_file(&join(folder, "state.json"), 64 * 1024) else {
        return false;
    };
    let Ok(state) = serde_json::from_slice::<Value>(&data) else { return false };
    state["proxyless_optin"] == false
        && state["setup_done"] == true
        && state["fixes"]
            .as_object()
            .is_some_and(|fixes| !fixes.keys().any(|k| k.starts_with("proxyless-")))
}

fn record(v: &Value) -> Option<Record> {
    let offset = u32::try_from(v.get("addr")?.as_u64()?).ok()?;
    let hex = v.get("data")?.as_str()?;
    if !(START..END).contains(&offset)
        || hex.is_empty()
        || hex.len() % 2 != 0
        || hex.len() > (END - offset) as usize * 2
        || !hex.bytes().all(|b| b.is_ascii_hexdigit())
    {
        return None;
    }
    let data = (0..hex.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&hex[i..i + 2], 16).ok())
        .collect::<Option<_>>()?;
    Some(Record { offset, data, rle: false })
}

// 오직 해당 타이틀의 철회용 한 쌍만 읽는다. 지시문 실행이나 내려받기는 하지 않는다.
fn restore(current: &Records, setup: &Value, tid: u64) -> Option<Records> {
    let mut fixes = setup["fixes"].as_array()?.iter().filter(|f| f["id"] == "proxyless-miiverse");
    let fix = fixes.next()?;
    if fixes.next().is_some() {
        return None;
    }
    let path = format!("/luma/titles/{tid:016X}/code.ips");
    let mut ops = fix["remove"].as_array()?.iter().filter(|op| op["path"] == path);
    let (remove, add) = (ops.next()?, ops.next()?);
    if ops.next().is_some() || remove["type"] != "ips_remove" || add["type"] != "ips_add" {
        return None;
    }
    let [old] = remove["records"].as_array()?.as_slice() else { return None };
    let old = record(old)?;
    if old.offset != START || old.data.len() != STOCK.len() || !old.data.starts_with(GALLERY) || old.data[GALLERY.len()..].iter().any(|&b| b != 0) {
        return None;
    }
    let rows = add["records"].as_array()?;
    if !(1..=STOCK.len()).contains(&rows.len()) {
        return None;
    }
    let mut result = current.clone();
    // 원래의 부분 레코드가 남은 경우 중복해서 붙이지 않는다. 다른 종류의 겹침은 보류한다.
    let replacement = rows.iter().map(record).collect::<Option<Vec<_>>>()?;
    if !result.list.contains(&old) || result.list.iter().any(|r| overlaps(r) && *r != old && !replacement.contains(r)) {
        return None;
    }
    result.list.retain(|r| *r != old);
    for r in replacement {
        if !result.list.contains(&r) {
            result.list.push(r);
        }
    }
    let url = address(&result);
    (url.starts_with(PRETENDO) && url[PRETENDO.len()..].iter().all(|&b| b == 0)).then_some(result)
}

pub(in crate::core) fn repair(env: &Env, pkg: &Package, module: usize, report: &dyn Report) -> Res<bool> {
    let m = &pkg.modules[module];
    let folder = join(&env.sd, "3ds/BadgeCade");
    let dir = module_dir(env, m);
    let path = join(&dir, "code.ips");
    let base_name = format!("code.ips{BASE_SUFFIX}");
    let base_path = join(&dir, &base_name);
    let manifest_path = join(&dir, MANIFEST_NAME);
    let data = util::read_file(&path, ips::MAX_FILE)?;
    let current = Records::parse(&data)?;
    let url = address(&current);
    let gallery = url.starts_with(GALLERY);
    if !gallery && !util::is_dir(&folder) {
        return Ok(false);
    }
    if !gallery && !url.starts_with(PRETENDO) {
        report.log("미버스 접속 주소 미확인. Nimbus의 Pretendo 설정을 확인하세요.");
        return Ok(false);
    }
    if !gallery {
        report.log("미버스 패치는 Pretendo용입니다. 갤러리가 뜨면 사용 중인 Wi-Fi의 프록시를 확인하세요.");
    }
    if !off(&folder) {
        if gallery {
            report.log("미버스는 배지 갤러리로 연결됩니다. BadgeCade에서 Pretendo와 BadgeCade Off를 선택하고 재시작하세요.");
        }
        return Ok(false);
    }
    let base = if util::exists(&base_path) {
        let Ok(saved) = util::read_file(&base_path, ips::MAX_FILE).and_then(|d| Records::parse(&d)) else {
            report.log("미버스 보관본을 읽을 수 없어 접속 주소를 그대로 둡니다.");
            return Ok(false);
        };
        Some(saved)
    } else {
        None
    };
    if !gallery && !base.as_ref().is_some_and(|b| address(b).starts_with(GALLERY)) {
        return Ok(false);
    }
    let setup = util::read_file(&join(&folder, "setup-saved.json"), 512 * 1024)
        .ok()
        .and_then(|d| serde_json::from_slice::<Value>(&d).ok());
    let ours = union_frags(&load_frags(pkg, m)?, m.all_frags())?;
    let mut man = Manifest::load(&manifest_path)?;
    let foreign = foreign_part(&current, man.get("code.ips"), &ours, &base_path);
    // 같은 판으로 병합한 형태에서만 주소를 교체한다. 우리 것과 타 프로젝트의
    // 범위가 불명확하거나, 사본만 낡았는데 다른 레코드까지 바뀐 경우는 건너뛴다.
    let candidate = if gallery { Some(&foreign) } else { base.as_ref() };
    let fixed = candidate.and_then(|c| restore(c, setup.as_ref()?, m.luma_tid));
    let Some(fixed) = fixed
        .filter(|r| gallery || *r == foreign)
        .filter(|_| foreign.serialize_after(&ours).ok().as_ref() == Some(&data))
    else {
        report.log("미버스 주소 복원 자료가 일치하지 않아 그대로 둡니다. BadgeCade를 켰다가 끄고 각각 재시작하세요.");
        return Ok(false);
    };
    let output = fixed.serialize_after(&ours)?;
    with_busy(env, pkg, module, report, || {
        for name in ["code.ips", &base_name, MANIFEST_NAME] {
            backup_file(env, m, &dir, name, report)?;
        }
        if output != data {
            util::write_file(&path, &output)?;
        }
        util::write_file(&base_path, &fixed.serialize()?)?;
        man.set("code.ips", &sha256(&output));
        man.save(&manifest_path)?;
        report.log(if gallery {
            "미버스에 남은 배지 갤러리 주소를 Pretendo로 복원했습니다."
        } else {
            "미버스 보관본을 현재 Pretendo 설정과 맞췄습니다."
        });
        Ok(true)
    })
}
