//! 평문 HTTP/1.1 GET 하나: 닌텐도 업데이트 서버(NUS)에서 시스템 타이틀을 받을 때 쓴다(`cdn.rs`).
//!
//! 본체의 통신 서비스(http:C)를 쓰지 않고 소켓 위에서 직접 주고받는다. Nimbus의 http 모듈 패치는 Pretendo 계정일 때
//! 주소 안의 `nintendowifi.net`을 `pretendo.cc`로 바꾸므로, http:C로 받으면 PNID 상태에서 요청이 Pretendo로 간다
//! (사설 서버에 예고 없이 부담을 준다, AGENTS 2절). Nimbus의 socket 패치는 NAT 검사 주소 두 개만 바꾸므로 소켓으로 받으면 그대로다.
//!
//! 여기에는 소켓 위의 주고받기(요청 쓰기, 응답 머리 읽기, 몸 길이 맞추기, 기다림·멈춤·시간 초과)만 있다.
//! 이름 풀기·연결은 본체 쪽(`n3ds/plat.rs`)이 하고, PC 시험은 흉내 소켓(`host.rs`)으로 같은 코드를 돈다.
//!
//! 받아들이는 응답은 좁게 잡는다(닌텐도 서버의 실제 응답: `HTTP/1.1 200 OK`, `Content-Length`, `Connection: close`, 2026-12-06 PC에서 확인).
//! 몸을 압축하거나 조각으로 나눠 보내는 응답, 머리가 16 KiB를 넘는 응답, 알린 길이와 받은 길이가 다른 응답은 실패로 본다.
//! 다시 시도하지 않는다: 다시 할지는 사용자가 정한다.

use super::{cdn, Fail, Res};
use crate::fail;

pub const AGENT: &str = "k3ee/1 (Nintendo 3DS)";
/// 기다림 한 토막(밀리초). 토막마다 `sink(&[])`를 불러 사용자가 멈췄는지 본다.
pub const SLICE_MS: u32 = 250;
/// 아무것도 오가지 않고 이만큼(20초) 지나면 끊긴 것으로 본다.
pub const WAIT_SLICES: u32 = 20_000 / SLICE_MS;
const HEAD_MAX: usize = 16 * 1024;
const CHUNK: usize = 64 * 1024;

/// `http://호스트[:포트]/경로` 또는 `https://…`(닌텐도 시드 서버, `seed.rs`. 본체는 ssl:C를 소켓 위에 얹는다).
#[derive(Debug, PartialEq, Eq)]
pub struct Url<'a> {
    pub host: &'a str,
    pub port: u16,
    pub path: &'a str,
    pub tls: bool,
}

pub fn parse_url(url: &str) -> Res<Url<'_>> {
    let bad = || Fail::Msg(format!("받을 수 없는 주소입니다: {url}"));
    let (rest, tls) = match url.strip_prefix("https://") {
        Some(rest) => (rest, true),
        None => (url.strip_prefix("http://").ok_or_else(bad)?, false),
    };
    let (authority, path) = match rest.find('/') {
        Some(i) => (&rest[..i], &rest[i..]),
        None => (rest, "/"),
    };
    let (host, port) = match authority.rsplit_once(':') {
        Some((host, port)) if !port.is_empty() && port.bytes().all(|b| b.is_ascii_digit()) => (host, port.parse::<u16>().map_err(|_| bad())?),
        Some(_) => return Err(bad()),
        None => (authority, if tls { 443 } else { 80 }),
    };
    let host_ok = !host.is_empty() && host.len() <= 253 && host.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-');
    let path_ok = path.bytes().all(|b| b > b' ' && b < 0x7F);
    if !host_ok || !path_ok || port == 0 {
        return Err(bad());
    }
    Ok(Url { host, port, path, tls })
}

/// 본체 인터넷 설정의 프록시.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Proxy {
    pub host: String,
    pub port: u16,
    /// `사용자:암호`(설정돼 있을 때만)
    pub auth: Option<String>,
}

/// 보낼 요청. 프록시를 거치면 요청 줄에 주소 전체를 적는다.
pub fn request(url: &Url, whole: &str, proxy: Option<&Proxy>) -> Vec<u8> {
    let target = if proxy.is_some() { whole } else { url.path };
    let host = if url.port == if url.tls { 443 } else { 80 } { url.host.to_string() } else { format!("{}:{}", url.host, url.port) };
    let mut text =
        format!("GET {target} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: {AGENT}\r\nAccept: */*\r\nAccept-Encoding: identity\r\nConnection: close\r\n");
    if let Some(Proxy { auth: Some(auth), .. }) = proxy {
        text.push_str(&format!("Proxy-Authorization: Basic {}\r\n", base64(auth.as_bytes())));
    }
    text.push_str("\r\n");
    text.into_bytes()
}

fn base64(data: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for group in data.chunks(3) {
        let n = (u32::from(group[0]) << 16) | (u32::from(*group.get(1).unwrap_or(&0)) << 8) | u32::from(*group.get(2).unwrap_or(&0));
        for (i, shift) in [18, 12, 6, 0].into_iter().enumerate() {
            out.push(if i <= group.len() { TABLE[(n >> shift) as usize & 63] as char } else { '=' });
        }
    }
    out
}

/// 소켓 한 번의 주고받기 결과.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Io {
    /// 이만큼 보냈다/받았다(0보다 크다).
    Ready(usize),
    /// 한 토막 기다렸지만 아무 일도 없었다.
    Wait,
    /// 상대가 연결을 닫았다.
    Closed,
}

/// 연결된 소켓. 한 번 부를 때 길어야 한 토막(`SLICE_MS`)만 기다린다.
pub trait Wire {
    fn send(&mut self, data: &[u8]) -> Res<Io>;
    fn recv(&mut self, buf: &mut [u8]) -> Res<Io>;
}

/// 기다림을 센다: 토막마다 `sink(&[])`로 멈춤을 확인하고(멈추면 그 오류가 그대로 나간다),
/// 아무것도 오가지 않고 20초가 지나면 끊긴 것으로 본다.
#[derive(Default)]
pub struct Patience {
    idle: u32,
}

impl Patience {
    pub fn wait(&mut self, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<()> {
        sink(&[])?;
        self.idle += 1;
        if self.idle >= WAIT_SLICES {
            return Err(cdn::timeout_error());
        }
        Ok(())
    }

    pub fn moved(&mut self) {
        self.idle = 0;
    }
}

/// 응답 머리에서 쓰는 것.
#[derive(Debug, PartialEq, Eq)]
pub struct Head {
    pub status: u32,
    pub length: Option<u64>,
}

fn unexpected(what: &str) -> Fail {
    Fail::Msg(format!("닌텐도 서버의 응답이 예상과 다릅니다({what})"))
}

pub fn parse_head(head: &[u8]) -> Res<Head> {
    let text = std::str::from_utf8(head).map_err(|_| unexpected("HTTP 응답이 아님"))?;
    let mut lines = text.split("\r\n");
    let status_line = lines.next().unwrap_or("");
    let mut words = status_line.split(' ');
    let version = words.next().unwrap_or("");
    let code = words.next().unwrap_or("");
    if !(version == "HTTP/1.1" || version == "HTTP/1.0") || code.len() != 3 || !code.bytes().all(|b| b.is_ascii_digit()) {
        return Err(unexpected("HTTP 응답이 아님"));
    }
    let status: u32 = code.parse().map_err(|_| unexpected("HTTP 응답이 아님"))?;
    if !(100..=599).contains(&status) {
        return Err(unexpected(&format!("HTTP {status}")));
    }
    let mut length: Option<u64> = None;
    for line in lines {
        let Some((name, value)) = line.split_once(':') else {
            return Err(unexpected("머리 줄의 형식"));
        };
        let (name, value) = (name.trim().to_ascii_lowercase(), value.trim());
        match name.as_str() {
            "content-length" => {
                if value.is_empty() || value.len() > 15 || !value.bytes().all(|b| b.is_ascii_digit()) {
                    return Err(unexpected("길이 표시"));
                }
                let value: u64 = value.parse().map_err(|_| unexpected("길이 표시"))?;
                if length.is_some_and(|before| before != value) {
                    return Err(unexpected("길이 표시가 둘"));
                }
                length = Some(value);
            }
            "transfer-encoding" | "content-encoding" if !value.eq_ignore_ascii_case("identity") => {
                return Err(unexpected(&format!("{name}: {value}")));
            }
            _ => {}
        }
    }
    Ok(Head { status, length })
}

fn find_end(data: &[u8]) -> Option<usize> {
    data.windows(4).position(|w| w == b"\r\n\r\n")
}

fn dropped() -> Fail {
    Fail::Msg("닌텐도 서버가 응답 없이 연결을 닫았습니다. 연결 상태를 확인하고 잠시 뒤 다시 하십시오".into())
}

/// 요청을 보내고 응답을 받는다. 200일 때만 몸을 조각마다 `sink`에 넘긴다(기다리는 동안에는 빈 조각으로 불러 멈춤을 확인한다).
/// 200이 아니면 몸을 받지 않고 실패한다. 돌려주는 값: 받은 몸의 바이트 수.
pub fn exchange(wire: &mut dyn Wire, request: &[u8], limit: u64, sink: &mut dyn FnMut(&[u8]) -> Res<()>) -> Res<u64> {
    let mut patience = Patience::default();
    let mut sent = 0;
    while sent < request.len() {
        match wire.send(&request[sent..])? {
            Io::Ready(n) => {
                sent += n.min(request.len() - sent);
                patience.moved();
            }
            Io::Wait => patience.wait(sink)?,
            Io::Closed => return Err(dropped()),
        }
    }

    let mut buf = vec![0u8; CHUNK];
    let mut head = Vec::new();
    let end = loop {
        if let Some(end) = find_end(&head) {
            break end;
        }
        if head.len() > HEAD_MAX {
            return Err(unexpected("머리가 너무 깁니다"));
        }
        match wire.recv(&mut buf)? {
            Io::Ready(n) => {
                head.extend_from_slice(&buf[..n.min(buf.len())]);
                patience.moved();
            }
            Io::Wait => patience.wait(sink)?,
            Io::Closed => return Err(dropped()),
        }
    };
    let response = parse_head(&head[..end])?;
    if response.status != 200 {
        return Err(cdn::status_error(response.status));
    }
    if response.length.is_some_and(|length| length > limit) {
        return Err(cdn::too_long());
    }

    let mut total = 0u64;
    let take = |piece: &[u8], total: &mut u64, sink: &mut dyn FnMut(&[u8]) -> Res<()>| -> Res<()> {
        if piece.is_empty() {
            return Ok(());
        }
        let after = *total + piece.len() as u64;
        if response.length.is_some_and(|length| after > length) {
            return Err(unexpected("알린 길이보다 깁니다"));
        }
        if after > limit {
            return Err(cdn::too_long());
        }
        *total = after;
        sink(piece)
    };
    take(&head[end + 4..], &mut total, sink)?;
    drop(head);
    loop {
        if response.length == Some(total) {
            break;
        }
        match wire.recv(&mut buf)? {
            Io::Ready(n) => {
                take(&buf[..n.min(buf.len())], &mut total, sink)?;
                patience.moved();
            }
            Io::Wait => patience.wait(sink)?,
            Io::Closed => match response.length {
                None => break,
                Some(length) => fail!("받는 도중 연결이 끊겼습니다(서버가 알린 {length}바이트 가운데 {total}바이트만 옴). 연결 상태를 확인하고 다시 하십시오"),
            },
        }
    }
    Ok(total)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::VecDeque;

    /// 정해 둔 차례대로 답하는 소켓.
    struct Script {
        steps: VecDeque<Io>,
        data: Vec<u8>,
        at: usize,
        sent: Vec<u8>,
        send_waits: u32,
    }

    impl Script {
        fn new(response: &[u8], chunk: usize, waits_between: bool) -> Script {
            let mut steps = VecDeque::new();
            for piece in response.chunks(chunk) {
                if waits_between {
                    steps.push_back(Io::Wait);
                }
                steps.push_back(Io::Ready(piece.len()));
            }
            steps.push_back(Io::Closed);
            Script { steps, data: response.to_vec(), at: 0, sent: Vec::new(), send_waits: 0 }
        }
    }

    impl Wire for Script {
        fn send(&mut self, data: &[u8]) -> Res<Io> {
            if self.send_waits > 0 {
                self.send_waits -= 1;
                return Ok(Io::Wait);
            }
            let n = data.len().min(7); // 조금씩만 보낸다
            self.sent.extend_from_slice(&data[..n]);
            Ok(Io::Ready(n))
        }
        fn recv(&mut self, buf: &mut [u8]) -> Res<Io> {
            match self.steps.pop_front().unwrap_or(Io::Closed) {
                Io::Ready(n) => {
                    let n = n.min(buf.len());
                    buf[..n].copy_from_slice(&self.data[self.at..self.at + n]);
                    self.at += n;
                    Ok(Io::Ready(n))
                }
                other => Ok(other),
            }
        }
    }

    fn ok(body: &[u8]) -> Vec<u8> {
        let mut r = format!("HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\nX-N: S\r\n\r\n", body.len()).into_bytes();
        r.extend_from_slice(body);
        r
    }

    fn get(wire: &mut Script, limit: u64) -> (Res<u64>, Vec<u8>, u32) {
        let (mut got, mut empties) = (Vec::new(), 0u32);
        let result = exchange(wire, b"GET / HTTP/1.1\r\n\r\n", limit, &mut |p| {
            if p.is_empty() {
                empties += 1;
            }
            got.extend_from_slice(p);
            Ok(())
        });
        (result, got, empties)
    }

    fn text(result: Res<u64>) -> String {
        match result {
            Err(Fail::Msg(m)) => m,
            other => panic!("{other:?}"),
        }
    }

    #[test]
    fn urls_are_read_narrowly() {
        assert_eq!(parse_url("http://nus.cdn.c.shop.nintendowifi.net/ccs/download/000400100002C000/tmd.3072").unwrap(), Url {
            host: "nus.cdn.c.shop.nintendowifi.net",
            port: 80,
            path: "/ccs/download/000400100002C000/tmd.3072",
            tls: false
        });
        assert_eq!(parse_url("http://127.0.0.1:8580/ccs/download").unwrap().port, 8580);
        // 시드 서버(https): 443, 요청의 Host에는 기본 포트를 적지 않는다
        let seed = parse_url("https://kagiya-ctr.cdn.nintendo.net/title/0x00040000001A2C00/ext_key?country=KR").unwrap();
        assert_eq!((seed.port, seed.tls, seed.path), (443, true, "/title/0x00040000001A2C00/ext_key?country=KR"));
        let text = String::from_utf8(request(&seed, "", None)).unwrap();
        assert!(text.starts_with("GET /title/0x00040000001A2C00/ext_key?country=KR HTTP/1.1\r\nHost: kagiya-ctr.cdn.nintendo.net\r\n"), "{text}");
        for bad in ["https://", "https://a:/b", "http://", "http://a b/c", "http://a:/b", "http://a:0/b", "http://a:99999/b", "http://a/b c", "ftp://a/b"] {
            assert!(parse_url(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn the_request_is_what_the_server_was_seen_answering() {
        let url = parse_url("http://nus.cdn.c.shop.nintendowifi.net/ccs/download/x/cetk").unwrap();
        let direct = String::from_utf8(request(&url, "http://nus.cdn.c.shop.nintendowifi.net/ccs/download/x/cetk", None)).unwrap();
        assert_eq!(
            direct,
            "GET /ccs/download/x/cetk HTTP/1.1\r\nHost: nus.cdn.c.shop.nintendowifi.net\r\nUser-Agent: k3ee/1 (Nintendo 3DS)\r\nAccept: */*\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n"
        );
        let proxy = Proxy { host: "proxy".into(), port: 8080, auth: Some("Aladdin:open sesame".into()) };
        let via = String::from_utf8(request(&url, "http://nus.cdn.c.shop.nintendowifi.net/ccs/download/x/cetk", Some(&proxy))).unwrap();
        assert!(via.starts_with("GET http://nus.cdn.c.shop.nintendowifi.net/ccs/download/x/cetk HTTP/1.1\r\n"));
        assert!(via.contains("Proxy-Authorization: Basic QWxhZGRpbjpvcGVuIHNlc2FtZQ==\r\n")); // RFC 7617의 예
        assert_eq!(base64(b"ab"), "YWI=");
        assert_eq!(base64(b"a"), "YQ==");
        assert_eq!(base64(b""), "");
    }

    #[test]
    fn a_body_in_small_pieces_with_waits_arrives_whole() {
        let body: Vec<u8> = (0..200_000u32).map(|i| (i * 7) as u8).collect();
        let mut wire = Script::new(&ok(&body), 1500, true);
        wire.send_waits = 3;
        let (result, got, empties) = get(&mut wire, 1 << 20);
        assert_eq!(result.unwrap(), body.len() as u64);
        assert_eq!(got, body);
        assert!(empties > 3); // 기다리는 동안 멈춤을 확인했다
        assert_eq!(wire.sent, b"GET / HTTP/1.1\r\n\r\n");
    }

    #[test]
    fn the_answer_stops_at_the_announced_length() {
        // 길이만큼 받으면 닫히기를 기다리지 않는다
        let mut wire = Script::new(&ok(b"hello"), 4096, false);
        wire.steps.retain(|s| *s != Io::Closed);
        wire.steps.push_back(Io::Wait);
        let (result, got, _) = get(&mut wire, 100);
        assert_eq!((result.unwrap(), got), (5, b"hello".to_vec()));
    }

    #[test]
    fn failures_are_told_plainly() {
        let cases: &[(&[u8], &str)] = &[
            (b"HTTP/1.1 404 Not Found\r\nContent-Length: 9\r\n\r\nnot found", "cias 폴더"),
            (b"HTTP/1.1 503 Service Unavailable\r\n\r\n", "일시적인 문제"),
            (b"HTTP/1.1 403 Forbidden\r\n\r\n", "HTTP 403"),
            (b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n", "프록시"),
            (b"HTTP/1.1 302 Found\r\nLocation: http://elsewhere/\r\n\r\n", "HTTP 302"),
            (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n", "transfer-encoding"),
            (b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 3\r\n\r\nabc", "content-encoding"),
            (b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nContent-Length: 4\r\n\r\nabcd", "길이 표시가 둘"),
            (b"HTTP/1.1 200 OK\r\nContent-Length: -3\r\n\r\n", "길이 표시"),
            (b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nabc", "10바이트 가운데 3바이트만"),
            (b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nabcdef", "알린 길이보다"),
            (b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n", "원본보다 큽니다"),
            (b"HTTP/1.1 200 OK\r\n\r\n0123456789012345678901234567890123456789", "원본보다 큽니다"),
            (b"SSH-2.0-OpenSSH\r\n\r\n", "HTTP 응답이 아님"),
            (b"HTTP/1.1 999 What\r\n\r\n", "HTTP 999"),
            (b"HTTP/1.1 200 OK\r\nbroken header\r\n\r\n", "머리 줄"),
            (b"", "응답 없이 연결을 닫았습니다"),
            (b"HTTP/1.1 200 OK\r\nContent-Le", "응답 없이 연결을 닫았습니다"),
        ];
        for (response, expect) in cases {
            let mut wire = Script::new(response, 3, false);
            let message = text(get(&mut wire, 20).0);
            assert!(message.contains(expect), "{:?}: {message}", String::from_utf8_lossy(response));
        }
        let mut huge = b"HTTP/1.1 200 OK\r\n".to_vec();
        huge.extend(std::iter::repeat(b'x').take(HEAD_MAX + 10));
        assert!(text(get(&mut Script::new(&huge, 4096, false), 20).0).contains("머리가 너무 깁니다"));
    }

    #[test]
    fn without_a_length_the_body_ends_when_the_server_closes() {
        let mut wire = Script::new(b"HTTP/1.0 200 OK\r\n\r\nabc", 2, true);
        let (result, got, _) = get(&mut wire, 10);
        assert_eq!((result.unwrap(), got), (3, b"abc".to_vec()));
    }

    #[test]
    fn silence_ends_after_twenty_seconds_and_cancel_is_heard_while_waiting() {
        let mut wire = Script::new(b"", 1, false);
        wire.steps = std::iter::repeat(Io::Wait).take(1000).collect();
        let (result, _, empties) = get(&mut wire, 10);
        assert!(text(result).contains("응답이 끊겼습니다"));
        assert_eq!(empties, WAIT_SLICES);

        let mut wire = Script::new(b"", 1, false);
        wire.steps = std::iter::repeat(Io::Wait).take(1000).collect();
        let mut asked = 0;
        let result = exchange(&mut wire, b"x", 10, &mut |_| {
            asked += 1;
            if asked == 3 {
                Err(Fail::Cancelled)
            } else {
                Ok(())
            }
        });
        assert!(matches!(result, Err(Fail::Cancelled)));
    }
}
