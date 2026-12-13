//! 작업 스레드와 진행 상태. 오래 걸리는 일(SD 읽기·쓰기, 설치)은 작업 스레드가 하고, 주 스레드는 그동안
//! 진행 화면을 계속 그린다. 그래서 본체가 한참 답하지 않는 호출(설치 마무리 등) 중에도 화면이 멈춰 보이지 않는다.

use core::ffi::c_void;
use std::collections::VecDeque;
use std::fs::{File, OpenOptions};
use std::io::Write;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::Mutex;

use super::ffi;
use crate::core::Report;

const LOG_KEEP: usize = 60;
const LOG_FILE: &str = "sdmc:/k3ee/log.txt";
const LOG_OLD: &str = "sdmc:/k3ee/log.old.txt";
const LOG_LIMIT: u64 = 256 * 1024;
const STACK: u32 = 0x40000;

#[derive(Default)]
pub struct Texts {
    pub step: String,
    pub logs: VecDeque<String>,
    file: Option<File>,
}

/// 작업 스레드가 쓰고 주 스레드가 읽는 진행 상태.
#[derive(Default)]
pub struct Progress {
    /// (한 양, 전체 양, 지금 단계가 시작된 때 ms). 이 기종에는 64비트 원자 변수가 없어 잠금으로 지킨다
    numbers: Mutex<(u64, u64, u64)>,
    /// 화면에 그릴 것이 바뀔 때마다 오른다
    pub version: AtomicU32,
    pub cancel: AtomicBool,
    pub finished: AtomicBool,
    pub texts: Mutex<Texts>,
}

fn now() -> u64 {
    // SAFETY: 인자가 없는 시각 조회다
    unsafe { ffi::ks_time_ms() }
}

/// 작업 밖에서 기록 파일에 한 줄 적는다(환경 정보의 점검 결과처럼 화면에 다 못 적는 것).
pub fn note_line(line: &str) {
    if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(LOG_FILE) {
        let _ = writeln!(file, "== {} {line}", crate::core::util::now_stamp());
    }
}

impl Progress {
    /// 새 작업의 진행 상태. 기록 파일(sdmc:/k3ee/log.txt)에 작업 이름을 적는다.
    pub fn start(title: &str) -> Progress {
        let progress = Progress::default();
        if std::fs::metadata(LOG_FILE).map(|m| m.len() > LOG_LIMIT).unwrap_or(false) {
            let _ = std::fs::remove_file(LOG_OLD);
            let _ = std::fs::rename(LOG_FILE, LOG_OLD);
        }
        let mut file = OpenOptions::new().create(true).append(true).open(LOG_FILE).ok();
        if let Some(file) = file.as_mut() {
            let _ = writeln!(file, "== {} {title}", crate::core::util::now_stamp());
        }
        if let Ok(mut texts) = progress.texts.lock() {
            texts.file = file;
        }
        progress.set(|n| n.2 = now());
        progress
    }

    fn set(&self, change: impl FnOnce(&mut (u64, u64, u64))) {
        if let Ok(mut numbers) = self.numbers.lock() {
            change(&mut numbers);
        }
    }

    /// (한 양, 전체 양, 지금 단계가 시작된 때)
    pub fn numbers(&self) -> (u64, u64, u64) {
        self.numbers.lock().map(|n| *n).unwrap_or_default()
    }

    /// 화면용 사본(단계 글, 기록의 마지막 `lines`줄).
    pub fn snapshot(&self, lines: usize) -> (String, Vec<String>) {
        match self.texts.lock() {
            Ok(texts) => (texts.step.clone(), texts.logs.iter().skip(texts.logs.len().saturating_sub(lines)).cloned().collect()),
            Err(_) => (String::new(), Vec::new()),
        }
    }

    /// 기록 파일에만 적는다(화면에는 보이지 않는다).
    pub fn note(&self, line: &str) {
        if let Ok(mut texts) = self.texts.lock() {
            if let Some(file) = texts.file.as_mut() {
                let _ = writeln!(file, "{line}");
            }
        }
    }

    fn touch(&self) {
        self.version.fetch_add(1, Ordering::Relaxed);
    }
}

impl Report for Progress {
    fn log(&self, line: &str) {
        if let Ok(mut texts) = self.texts.lock() {
            if let Some(file) = texts.file.as_mut() {
                let _ = writeln!(file, "{line}");
            }
            if texts.logs.len() >= LOG_KEEP {
                texts.logs.pop_front();
            }
            texts.logs.push_back(line.to_string());
        }
        self.touch();
    }

    fn step(&self, text: &str) {
        if let Ok(mut texts) = self.texts.lock() {
            if texts.step != text {
                let elapsed = now().saturating_sub(self.numbers().2);
                if elapsed >= 1000 && !texts.step.is_empty() {
                    let previous = std::mem::take(&mut texts.step);
                    if let Some(file) = texts.file.as_mut() {
                        let _ = writeln!(file, "단계 {elapsed} ms  {previous}");
                    }
                }
                texts.step.clear();
                texts.step.push_str(text);
                self.set(|n| n.2 = now());
            }
        }
        self.set(|n| (n.0, n.1) = (0, 0));
        self.touch();
    }

    fn progress(&self, done: u64, total: u64) {
        self.set(|n| (n.0, n.1) = (done, total));
    }

    fn cancelled(&self) -> bool {
        self.cancel.load(Ordering::Relaxed)
    }
}

type Job<'a> = Option<Box<dyn FnOnce() + 'a>>;

extern "C" fn entry(arg: *mut c_void) {
    // SAFETY: `run`이 넘긴 `Job`의 주소이고, `run`은 이 스레드가 끝날 때까지 그 값을 살려 둔다
    let job = unsafe { &mut *arg.cast::<Job<'static>>() };
    if let Some(job) = job.take() {
        job();
    }
}

/// `job`을 작업 스레드에서 돌리고, 끝날 때까지 주 스레드에서 `idle`을 되풀이해 부른다(화면 그리기).
pub fn run<R>(progress: &Progress, job: impl FnOnce() -> R, mut idle: impl FnMut()) -> R {
    let mut result: Option<R> = None;
    {
        let slot = &mut result;
        let finished = &progress.finished;
        let mut boxed: Job = Some(Box::new(move || {
            *slot = Some(job());
            progress.step("");
            finished.store(true, Ordering::Release);
        }));
        let arg = (&mut boxed as *mut Job).cast::<c_void>();
        // SAFETY: `boxed`와 그것이 빌린 값들은 아래에서 스레드를 기다릴 때까지 이 자리에 살아 있다
        let thread = unsafe { ffi::ks_thread_start(entry, arg, STACK) };
        if thread.is_null() {
            // 스레드를 만들지 못했다: 화면은 멈추지만 일은 한다
            if let Some(job) = boxed.take() {
                job();
            }
        } else {
            while !progress.finished.load(Ordering::Acquire) {
                idle();
            }
            // SAFETY: 위에서 만든 스레드다
            unsafe { ffi::ks_thread_join(thread) };
        }
    }
    result.expect("작업 결과")
}
