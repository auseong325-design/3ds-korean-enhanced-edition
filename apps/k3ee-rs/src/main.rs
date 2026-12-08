//! 3DS 한국판 패치 도구. 본체(3dsx)에서는 화면이 뜨고, PC에서는 코어를 시험하는 명령줄이 된다.

mod core;
mod plat;

#[cfg(not(target_os = "horizon"))]
mod host;
#[cfg(target_os = "horizon")]
mod n3ds;

#[cfg(test)]
mod tests;

fn main() {
    #[cfg(target_os = "horizon")]
    n3ds::run();
    #[cfg(not(target_os = "horizon"))]
    host::run();
}
