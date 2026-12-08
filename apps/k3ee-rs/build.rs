// 3DS용으로 빌드할 때만: shim/shim.c(헤더의 인라인 함수·구조체를 쓰는 libctru·citro2d 호출을 감싼 얇은 C 접착 코드)를
// devkitARM으로 컴파일해 정적 라이브러리로 묶고, citro2d·citro3d·libctru와 함께 링크한다.
use std::env;
use std::path::PathBuf;
use std::process::Command;

fn run(command: &mut Command) {
    let status = command.status().unwrap_or_else(|e| panic!("{command:?}: {e}"));
    assert!(status.success(), "{command:?} 실패");
}

fn main() {
    println!("cargo:rerun-if-changed=shim/shim.c");
    println!("cargo:rerun-if-changed=shim/shim.h");
    println!("cargo:rerun-if-env-changed=K3EE_BUILD");
    println!("cargo:rerun-if-env-changed=K3EE_TEST_PANIC");
    println!("cargo:rerun-if-env-changed=K3EE_TEST_TICKETDB");
    println!("cargo:rerun-if-env-changed=K3EE_TEST_NUS");
    println!("cargo:rerun-if-env-changed=K3EE_TEST_SEED");
    println!("cargo:rustc-env=K3EE_BUILD={}", env::var("K3EE_BUILD").unwrap_or_else(|_| "dev".into()));
    if env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("horizon") {
        return;
    }
    let devkitpro = env::var("DEVKITPRO").unwrap_or_else(|_| "/opt/devkitpro".into());
    let out = PathBuf::from(env::var("OUT_DIR").unwrap());
    let object = out.join("shim.o");
    let library = out.join("libk3shim.a");
    run(Command::new(format!("{devkitpro}/devkitARM/bin/arm-none-eabi-gcc"))
        .args(["-c", "-O2", "-g0", "-Wall", "-Wextra", "-Werror", "-std=gnu11"])
        .args(["-march=armv6k", "-mtune=mpcore", "-mfloat-abi=hard", "-mtp=soft", "-mword-relocations", "-ffunction-sections"])
        .args(["-D__3DS__", &format!("-I{devkitpro}/libctru/include")])
        .arg("shim/shim.c")
        .arg("-o")
        .arg(&object));
    let _ = std::fs::remove_file(&library);
    run(Command::new(format!("{devkitpro}/devkitARM/bin/arm-none-eabi-ar")).arg("rcs").arg(&library).arg(&object));
    println!("cargo:rustc-link-search=native={}", out.display());
    println!("cargo:rustc-link-search=native={devkitpro}/libctru/lib");
    // 정적 라이브러리는 쓰는 쪽이 앞에 와야 한다: shim → citro2d → citro3d → ctru → m
    for name in ["k3shim", "citro2d", "citro3d", "ctru", "m"] {
        println!("cargo:rustc-link-lib=static={name}");
    }
}
