//! `.k3ee-manifest.json` — 이 프로젝트가 올린 파일(경로 → SHA-256)과 켜 둔 코드 조각의 기록.
//! 형식과 줄 모양은 C 관리 앱·PC 도구(k3ee/deploy.py)가 쓰는 것과 같다.

use std::collections::BTreeMap;

use super::util;
use super::{Fail, Res};

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Manifest {
    /// 상대 경로 → SHA-256(소문자 16진 64자)
    pub files: BTreeMap<String, String>,
    pub fragments: Vec<String>,
    /// 파일에 "fragments" 칸이 있었다(없는 예전 기록과 가른다)
    pub has_fragments: bool,
}

/// 이 파일에 필요한 만큼만 읽는 JSON 읽개(객체·배열·문자열, 나머지 값은 건너뛴다).
struct Json<'a> {
    data: &'a [u8],
    pos: usize,
}

impl Json<'_> {
    fn skip_space(&mut self) {
        while self.pos < self.data.len() && matches!(self.data[self.pos], b' ' | b'\t' | b'\r' | b'\n') {
            self.pos += 1;
        }
    }

    fn take(&mut self, c: u8) -> bool {
        self.skip_space();
        if self.pos < self.data.len() && self.data[self.pos] == c {
            self.pos += 1;
            true
        } else {
            false
        }
    }

    fn string(&mut self) -> Option<String> {
        self.skip_space();
        if self.pos >= self.data.len() || self.data[self.pos] != b'"' {
            return None;
        }
        self.pos += 1;
        let mut out = Vec::new();
        while self.pos < self.data.len() && self.data[self.pos] != b'"' {
            let mut c = self.data[self.pos];
            self.pos += 1;
            if c == b'\\' {
                c = *self.data.get(self.pos)?;
                self.pos += 1;
                c = match c {
                    b'n' => b'\n',
                    b't' => b'\t',
                    b'r' => b'\r',
                    b'b' => 8,
                    b'f' => 12,
                    b'u' => {
                        // 경로·해시에는 나오지 않는다. 자리만 맞춘다
                        if self.data.len() - self.pos < 4 {
                            return None;
                        }
                        self.pos += 4;
                        b'?'
                    }
                    other => other,
                };
            }
            out.push(c);
        }
        if self.pos >= self.data.len() {
            return None;
        }
        self.pos += 1;
        Some(String::from_utf8_lossy(&out).into_owned())
    }

    fn skip_value(&mut self, depth: u32) -> bool {
        self.skip_space();
        if self.pos >= self.data.len() || depth > 16 {
            return false;
        }
        let c = self.data[self.pos];
        if c == b'"' {
            return self.string().is_some();
        }
        if c == b'{' || c == b'[' {
            let close = if c == b'{' { b'}' } else { b']' };
            self.pos += 1;
            if self.take(close) {
                return true;
            }
            loop {
                if c == b'{' && (self.string().is_none() || !self.take(b':')) {
                    return false;
                }
                if !self.skip_value(depth + 1) {
                    return false;
                }
                if !self.take(b',') {
                    break;
                }
            }
            return self.take(close);
        }
        let start = self.pos;
        while self.pos < self.data.len() && !b",}] \t\r\n".contains(&self.data[self.pos]) {
            self.pos += 1;
        }
        self.pos > start
    }

    fn manifest(&mut self) -> Option<Manifest> {
        let mut m = Manifest::default();
        if !self.take(b'{') {
            return None;
        }
        if self.take(b'}') {
            return Some(m);
        }
        loop {
            let key = self.string()?;
            if !self.take(b':') {
                return None;
            }
            if key == "files" {
                if !self.take(b'{') {
                    return None;
                }
                if !self.take(b'}') {
                    loop {
                        let path = self.string()?;
                        if !self.take(b':') {
                            return None;
                        }
                        let sha = self.string()?;
                        if sha.len() != 64 {
                            return None;
                        }
                        m.files.insert(path, sha);
                        if !self.take(b',') {
                            break;
                        }
                    }
                    if !self.take(b'}') {
                        return None;
                    }
                }
            } else if key == "fragments" {
                if !self.take(b'[') {
                    return None;
                }
                m.has_fragments = true;
                if !self.take(b']') {
                    loop {
                        let name = self.string()?;
                        if m.fragments.len() < 64 {
                            m.fragments.push(name);
                        }
                        if !self.take(b',') {
                            break;
                        }
                    }
                    if !self.take(b']') {
                        return None;
                    }
                }
            } else if !self.skip_value(0) {
                return None;
            }
            if !self.take(b',') {
                break;
            }
        }
        self.take(b'}').then_some(m)
    }
}

impl Manifest {
    pub fn parse(data: &[u8]) -> Option<Manifest> {
        let start = if data.starts_with(b"\xEF\xBB\xBF") { 3 } else { 0 };
        Json { data, pos: start }.manifest()
    }

    /// 파일이 없으면 빈 기록이다. 읽을 수 없으면 Err.
    pub fn load(path: &str) -> Res<Manifest> {
        if !util::exists(path) {
            return Ok(Manifest::default());
        }
        let data = util::read_file(path, 1024 * 1024)?;
        Manifest::parse(&data).ok_or_else(|| Fail::Msg(format!("매니페스트를 읽을 수 없습니다: {path}")))
    }

    pub fn get(&self, path: &str) -> Option<&str> {
        self.files.get(path).map(String::as_str)
    }

    pub fn set(&mut self, path: &str, sha: &[u8; 32]) {
        self.files.insert(path.to_string(), util::hex(sha));
    }

    pub fn remove(&mut self, path: &str) {
        self.files.remove(path);
    }

    pub fn to_text(&self) -> String {
        let mut text = String::from("{\n  \"files\": {\n");
        let count = self.files.len();
        for (i, (path, sha)) in self.files.iter().enumerate() {
            text.push_str("    \"");
            for c in path.chars() {
                if c == '"' || c == '\\' {
                    text.push('\\');
                }
                text.push(c);
            }
            text.push_str(&format!("\": \"{sha}\"{}\n", if i + 1 < count { "," } else { "" }));
        }
        text.push_str("  },\n  \"fragments\": [");
        for (i, name) in self.fragments.iter().enumerate() {
            text.push_str(&format!("{}\"{name}\"", if i > 0 { ", " } else { "" }));
        }
        text.push_str("]\n}\n");
        text
    }

    /// 기록이 비었으면 파일을 지운다.
    pub fn save(&self, path: &str) -> Res<()> {
        if self.files.is_empty() {
            return util::remove_file(path);
        }
        util::write_file(path, self.to_text().as_bytes())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_what_it_writes_and_pc_tool_output() {
        let mut m = Manifest::default();
        m.set("romfs/b.bin", &[0xAB; 32]);
        m.set("code.ips", &[0x01; 32]);
        m.fragments = vec!["nnid".into(), "mcopy".into()];
        m.has_fragments = true;
        let text = m.to_text();
        assert_eq!(
            text,
            format!(
                "{{\n  \"files\": {{\n    \"code.ips\": \"{}\",\n    \"romfs/b.bin\": \"{}\"\n  }},\n  \"fragments\": [\"nnid\", \"mcopy\"]\n}}\n",
                "01".repeat(32),
                "ab".repeat(32)
            )
        );
        assert_eq!(Manifest::parse(text.as_bytes()).unwrap(), m);
        // PC 도구가 쓰는 모양(다른 칸, 들여쓰기, BOM)
        let pc = format!("\u{feff}{{\"version\": 2, \"extra\": {{\"a\": [1, 2, {{\"b\": null}}]}}, \"files\": {{\"x\": \"{}\"}}}}", "0f".repeat(32));
        let parsed = Manifest::parse(pc.as_bytes()).unwrap();
        assert_eq!(parsed.get("x"), Some("0f".repeat(32).as_str()));
        assert!(!parsed.has_fragments);
        assert!(Manifest::parse(b"{\"files\": {\"x\": \"short\"}}").is_none());
        assert!(Manifest::parse(b"{\"files\": ").is_none());
    }
}
