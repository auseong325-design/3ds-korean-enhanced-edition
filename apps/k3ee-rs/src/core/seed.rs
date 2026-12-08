//! 시드 암호화 앱(일러스트 교환 일기 등): 본체의 시드 DB에 그 앱의 시드가 있어야 실행된다.
//!
//! e숍에서 산 본체는 받을 때 시드를 함께 받아 두지만, 한국 본체에는 해외 e숍 앱의 시드가 없다
//! (2026-12-06 소유자 sysNAND의 시드 DB로 확인: 일러스트 교환 일기 일본판·미국판 모두 없음).
//! 시드 없이 CIA만 설치하면 설치는 되지만 앱이 켜지지 않는다. 그래서 설치 전에 시드를 갖춘다(TESTING T60).
//!
//! 1. 본체의 시드 DB에 맞는 시드가 있으면 그대로 쓴다(FS:GetSeed).
//! 2. 없으면 닌텐도의 시드 서버(본체가 e숍 앱의 시드를 받는 곳)에서 받는다. https라 본체의 ssl:C를 이 도구의 소켓 위에 얹는다
//!    (http:C를 쓰지 않는 까닭은 `http.rs` 머리: Nimbus가 PNID 상태에서 주소를 바꾼다).
//! 3. 받은 시드가 앱의 NCCH 머리에 적힌 확인값과 맞을 때만 본체에 등록한다(FS:AddSeed). 맞지 않으면 설치를 시작하지 않는다.
//!
//! 다시 시도하지 않는다(AGENTS 2절). 시드 DB는 FS의 명령으로만 넣고, 파일을 직접 고치지 않는다.

use super::sha256::sha256;
use super::{check_cancel, Report, Res};
use crate::fail;
use crate::plat::Plat;

/// 닌텐도의 시드 서버. 나라 코드는 이 도구가 다루는 한국 본체의 것(일본판 앱의 시드도 KR로 받아짐, 2026-12-06 PC에서 확인).
pub const SERVER: &str = "https://kagiya-ctr.cdn.nintendo.net";
const COUNTRY: &str = "KR";

/// 받는 곳. 에뮬레이터 촬영·시험용 빌드(`K3EE_TEST_SEED`를 주고 빌드)만 이 PC의 중계(`workspace/build/film/seed_relay.py`,
/// 평문 http로 받아 닌텐도 시드 서버에 https로 물어 그대로 돌려준다)로 바꾼다: Azahar의 ssl:C는 명령만 받고 아무 일도 하지 않는다
/// (2026-12-06 확인, TESTING T60). `scripts/build_tool.py`는 이 변수를 주지 않는다.
pub fn base() -> &'static str {
    option_env!("K3EE_TEST_SEED").unwrap_or(SERVER)
}

pub fn url(tid: u64) -> String {
    format!("{}/title/0x{tid:016X}/ext_key?country={COUNTRY}", base())
}

/// NCCH 머리(0x114)의 시드 확인값: SHA-256(시드 ‖ 타이틀 ID 리틀 엔디언)의 앞 4바이트.
pub fn check_value(seed: &[u8; 16], tid: u64) -> [u8; 4] {
    let mut data = seed.to_vec();
    data.extend_from_slice(&tid.to_le_bytes());
    sha256(&data)[..4].try_into().unwrap()
}

/// 시드를 갖춘다. 본체에 맞는 시드가 있으면 아무것도 하지 않는다.
pub fn ensure(plat: &mut dyn Plat, tid: u64, check: [u8; 4], name: &str, report: &dyn Report) -> Res<()> {
    if plat.seed_get(tid).is_some_and(|seed| check_value(&seed, tid) == check) {
        report.log(&format!("시드: {name}의 시드가 본체에 있음"));
        return Ok(());
    }
    if plat.online() == Some(false) {
        fail!("{name}은(는) 실행에 필요한 시드를 닌텐도 서버에서 받아 본체에 등록해야 합니다. 무선 통신을 켜고 인터넷에 연결한 뒤 다시 하십시오(설치는 시작하지 않았습니다)");
    }
    report.step(&format!("시드 받는 중: {name}"));
    let mut body = Vec::with_capacity(16);
    let got = plat.http_get(&url(tid), 16, &mut |piece| {
        check_cancel(report)?;
        body.extend_from_slice(piece);
        Ok(())
    });
    plat.http_close();
    got.map_err(|e| match e {
        super::Fail::Msg(text) => super::Fail::Msg(format!("{name}의 시드를 받지 못했습니다: {text} (설치는 시작하지 않았습니다)")),
        other => other,
    })?;
    let Ok(seed) = <[u8; 16]>::try_from(body.as_slice()) else {
        fail!("닌텐도 시드 서버의 응답이 예상과 다릅니다({}바이트). 설치는 시작하지 않았습니다", body.len());
    };
    if check_value(&seed, tid) != check {
        fail!("받은 시드가 {name}의 것과 맞지 않습니다. 설치는 시작하지 않았습니다");
    }
    if let Err(e) = plat.seed_add(tid, &seed) {
        fail!("{name}의 시드를 본체에 등록하지 못했습니다({}). 설치는 시작하지 않았습니다", e.text());
    }
    // 다시 읽을 수 있는 본체라면 들어갔는지 본다(읽지 못하는 본체는 등록 결과만 믿는다)
    if plat.seed_get(tid).is_some_and(|after| after != seed) {
        fail!("{name}의 시드를 등록했지만 본체에서 다른 값이 읽힙니다. 설치는 시작하지 않았습니다");
    }
    report.log(&format!("시드: {name}의 시드를 닌텐도 서버에서 받아 본체에 등록함"));
    Ok(())
}
