//! IPS를 "고치는 바이트의 집합"으로 다룬다: 조각을 합치고, 남의 패치와 병합하고, 우리 조각만 빼낸다.
//! 직렬화 결과는 C 관리 앱·PC 도구(k3ee/ips.py)와 바이트까지 같다.

use super::sha256::Sha256;
use super::Res;
use crate::fail;

const EOF_OFFSET: u32 = 0x454F46; // "EOF"로 읽히는 오프셋. 이 자리에서 시작하는 레코드는 쓸 수 없다
const MAX_OFFSET: u32 = 0xFF_FFFF;
const MAX_RECORD: usize = 0xFFFF;
pub const MAX_BYTES: usize = 256 * 1024;
pub const MAX_FILE: u64 = 4 * 1024 * 1024;

/// 오프셋순으로 정렬된 (오프셋, 값). 같은 오프셋은 하나뿐이다.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Ips {
    pub bytes: Vec<(u32, u8)>,
}

impl Ips {
    pub fn len(&self) -> usize {
        self.bytes.len()
    }

    pub fn is_empty(&self) -> bool {
        self.bytes.is_empty()
    }

    pub fn parse(data: &[u8]) -> Res<Ips> {
        Ok(Records::parse(data)?.effective())
    }

    /// 이 자리의 값
    pub fn get(&self, offset: u32) -> Option<u8> {
        self.bytes.binary_search_by_key(&offset, |&(o, _)| o).ok().map(|i| self.bytes[i].1)
    }

    /// `add`를 합친다. 같은 자리를 다르게 고치면 그 오프셋을 Err로 돌려주고 아무것도 바꾸지 않는다.
    pub fn merge(&mut self, add: &Ips) -> Result<(), u32> {
        let mut out = Vec::with_capacity(self.bytes.len() + add.bytes.len());
        let (mut i, mut j) = (0, 0);
        while i < self.bytes.len() || j < add.bytes.len() {
            if j >= add.bytes.len() || (i < self.bytes.len() && self.bytes[i].0 < add.bytes[j].0) {
                out.push(self.bytes[i]);
                i += 1;
            } else if i >= self.bytes.len() || add.bytes[j].0 < self.bytes[i].0 {
                out.push(add.bytes[j]);
                j += 1;
            } else {
                if self.bytes[i].1 != add.bytes[j].1 {
                    return Err(self.bytes[i].0);
                }
                out.push(self.bytes[i]);
                i += 1;
                j += 1;
            }
        }
        self.bytes = out;
        Ok(())
    }

    /// `part`의 모든 바이트가 같은 값으로 들어 있는가.
    pub fn contains(&self, part: &Ips) -> bool {
        let mut i = 0;
        for &(offset, value) in &part.bytes {
            while i < self.bytes.len() && self.bytes[i].0 < offset {
                i += 1;
            }
            if i >= self.bytes.len() || self.bytes[i] != (offset, value) {
                return false;
            }
        }
        true
    }

    /// `known`과 같은 자리·같은 값인 바이트를 뺀다(시험에서 다른 프로젝트의 동작을 흉내 낼 때 쓴다).
    #[cfg(test)]
    pub fn subtract(&mut self, known: &Ips) {
        let mut j = 0;
        self.bytes.retain(|&(offset, value)| {
            while j < known.bytes.len() && known.bytes[j].0 < offset {
                j += 1;
            }
            !(j < known.bytes.len() && known.bytes[j] == (offset, value))
        });
    }

    /// 이어지는 바이트를 한 레코드로 묶어 쓴 IPS(우리 조각의 꼴, 시험용). 남의 레코드가 섞인 파일은 `Records`로 쓴다
    #[cfg(test)]
    pub fn serialize(&self) -> Res<Vec<u8>> {
        let mut out = Vec::with_capacity(8 + self.bytes.len() * 2);
        out.extend_from_slice(b"PATCH");
        self.write_records(&mut out)?;
        out.extend_from_slice(b"EOF");
        Ok(out)
    }

    /// 이 바이트들을 이어지는 것끼리 묶은 레코드로 `out` 뒤에 붙인다(머리·EOF 없이).
    fn write_records(&self, out: &mut Vec<u8>) -> Res<()> {
        let b = &self.bytes;
        let mut i = 0;
        while i < b.len() {
            let mut end = i + 1;
            while end < b.len() && b[end].0 == b[end - 1].0 + 1 && end - i < MAX_RECORD {
                end += 1;
            }
            // 이어지는 줄을 자를 때 다음 레코드가 "EOF" 오프셋에서 시작하지 않게 한 바이트 덜 담는다
            if end < b.len() && b[end].0 == EOF_OFFSET && b[end - 1].0 + 1 == EOF_OFFSET && end - i > 1 {
                end -= 1;
            }
            let offset = b[i].0;
            if offset == EOF_OFFSET || b[end - 1].0 > MAX_OFFSET {
                fail!("IPS로 쓸 수 없는 오프셋입니다(0x{offset:X})");
            }
            let length = end - i;
            out.extend_from_slice(&[(offset >> 16) as u8, (offset >> 8) as u8, offset as u8, (length >> 8) as u8, length as u8]);
            out.extend(b[i..end].iter().map(|&(_, value)| value));
            i = end;
        }
        Ok(())
    }
}

/// IPS 레코드 하나(파일에 적힌 그대로).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Record {
    pub offset: u32,
    pub data: Vec<u8>,
    /// RLE 레코드였다(다시 쓸 때도 RLE로 쓴다)
    pub rle: bool,
}

/// 파일에 적힌 차례 그대로의 레코드들. 다른 프로젝트의 패치를 다시 쓸 때 레코드 경계와 차례를 바꾸지 않으려고 쓴다.
/// BadgeCade는 자기 고침을 레코드 단위로 붙이고 떼므로, 남의 레코드를 다른 바이트와 이어 붙이면 그쪽이 자기 것을 찾지 못한다
/// (docs/TESTING.md T63 3번).
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Records {
    pub list: Vec<Record>,
}

impl Records {
    pub fn parse(data: &[u8]) -> Res<Records> {
        if data.len() < 8 || &data[..5] != b"PATCH" {
            fail!("IPS 파일이 아닙니다");
        }
        let mut list = Vec::new();
        let mut total = 0usize;
        let mut pos = 5;
        loop {
            if pos + 3 > data.len() {
                fail!("IPS 파일이 잘렸거나 형식이 다릅니다");
            }
            if &data[pos..pos + 3] == b"EOF" {
                break;
            }
            if pos + 5 > data.len() {
                fail!("IPS 파일이 잘렸거나 형식이 다릅니다");
            }
            let offset = u32::from(data[pos]) << 16 | u32::from(data[pos + 1]) << 8 | u32::from(data[pos + 2]);
            let length = usize::from(data[pos + 3]) << 8 | usize::from(data[pos + 4]);
            pos += 5;
            let record = if length > 0 {
                if pos + length > data.len() {
                    fail!("IPS 파일이 잘렸거나 형식이 다릅니다");
                }
                pos += length;
                Record { offset, data: data[pos - length..pos].to_vec(), rle: false }
            } else {
                // RLE: 길이 2바이트 + 값 1바이트
                if pos + 3 > data.len() {
                    fail!("IPS 파일이 잘렸거나 형식이 다릅니다");
                }
                let length = usize::from(data[pos]) << 8 | usize::from(data[pos + 1]);
                pos += 3;
                Record { offset, data: vec![data[pos - 1]; length], rle: true }
            };
            total += record.data.len();
            if total > MAX_BYTES {
                fail!("IPS가 너무 큽니다(고치는 바이트가 {MAX_BYTES}를 넘음)");
            }
            if !record.data.is_empty() {
                list.push(record); // 길이 0인 RLE는 아무것도 바꾸지 않는다
            }
        }
        Ok(Records { list })
    }

    pub fn is_empty(&self) -> bool {
        self.list.is_empty()
    }

    /// 적용한 결과로 바뀌는 바이트. 같은 자리를 여러 번 쓰면 뒤 레코드가 이긴다(Luma의 적용 순서와 같다).
    pub fn effective(&self) -> Ips {
        let mut items: Vec<(u32, u32, u8)> = Vec::new();
        for record in &self.list {
            for (i, &value) in record.data.iter().enumerate() {
                items.push((record.offset + i as u32, items.len() as u32, value));
            }
        }
        items.sort_unstable();
        let mut bytes: Vec<(u32, u8)> = Vec::with_capacity(items.len());
        for (offset, _, value) in items {
            match bytes.last_mut() {
                Some(last) if last.0 == offset => last.1 = value, // 순번이 큰 것이 뒤에 온다
                _ => bytes.push((offset, value)),
            }
        }
        Ips { bytes }
    }

    /// `ours`(이 프로젝트의 조각)와 바이트가 모두 같은 레코드만 뺀다. 나머지는 레코드째 그대로 둔다.
    /// 남의 레코드 안에 우리 값과 우연히 같은 바이트가 있어도 쪼개지 않는다: 쪼개면 그쪽 코드의 그 바이트가 순정으로 돌아가
    /// 그쪽 패치가 깨지고(우리 조각을 빼고 남의 것만 남길 때), 그쪽이 자기 레코드를 찾지 못한다.
    pub fn without(&self, ours: &Ips) -> Records {
        let list = self
            .list
            .iter()
            .filter(|r| !r.data.iter().enumerate().all(|(i, &v)| ours.get(r.offset + i as u32) == Some(v)))
            .cloned()
            .collect();
        Records { list }
    }

    /// `first`의 바이트를 레코드로 먼저 쓰고, 이 레코드들을 적힌 차례·경계 그대로 뒤에 붙인 IPS.
    pub fn serialize_after(&self, first: &Ips) -> Res<Vec<u8>> {
        let mut out = Vec::with_capacity(8 + first.len() * 2 + self.list.iter().map(|r| r.data.len() + 5).sum::<usize>());
        out.extend_from_slice(b"PATCH");
        first.write_records(&mut out)?;
        for r in &self.list {
            push_record(&mut out, r);
        }
        out.extend_from_slice(b"EOF");
        Ok(out)
    }

    /// 앞쪽 k개 레코드만으로 쓴 IPS(`PATCH` + 레코드 + `EOF`)의 SHA-256이 `sha`인 가장 큰 k(1 이상).
    /// 우리가 지난번에 쓴 파일 뒤에 다른 프로젝트가 레코드를 붙였을 때 우리가 쓴 앞부분을 찾는 데 쓴다(luma.rs `foreign_part`).
    pub fn written_prefix(&self, sha: &[u8; 32]) -> Option<usize> {
        let mut hash = Sha256::new();
        hash.update(b"PATCH");
        let mut found = None;
        let mut buf = Vec::new();
        for (k, r) in self.list.iter().enumerate() {
            buf.clear();
            push_record(&mut buf, r);
            hash.update(&buf);
            let mut done = hash.clone();
            done.update(b"EOF");
            if done.finish() == *sha {
                found = Some(k + 1);
            }
        }
        found
    }

    pub fn serialize(&self) -> Res<Vec<u8>> {
        self.serialize_after(&Ips::default())
    }
}

/// 레코드 하나를 파일에 적힌 꼴 그대로 붙인다(RLE는 RLE로).
fn push_record(out: &mut Vec<u8>, r: &Record) {
    let offset = r.offset;
    out.extend_from_slice(&[(offset >> 16) as u8, (offset >> 8) as u8, offset as u8]);
    let n = r.data.len();
    if r.rle {
        out.extend_from_slice(&[0, 0, (n >> 8) as u8, n as u8, r.data[0]]);
    } else {
        out.extend_from_slice(&[(n >> 8) as u8, n as u8]);
        out.extend_from_slice(&r.data);
    }
}

/// 지금 Luma의 로더가 이 IPS를 읽을 수 있는가. 못 읽으면 까닭을 돌려준다.
/// Luma 13.5부터 EOF 뒤 꼬리가 0·3바이트가 아니면 로더가 멈춘다.
pub fn luma_check(data: &[u8]) -> Option<&'static str> {
    if data.len() < 5 || &data[..5] != b"PATCH" {
        return Some("PATCH 머리가 없다");
    }
    let mut pos = 5;
    loop {
        if pos + 3 > data.len() {
            return Some("EOF 표시 없이 끝난다");
        }
        if &data[pos..pos + 3] == b"EOF" {
            let tail = data.len() - (pos + 3);
            return (tail != 0 && tail != 3).then_some("EOF 뒤 꼬리가 0·3바이트가 아니다(Luma 13.5부터 로더가 멈춤)");
        }
        if pos + 5 > data.len() {
            return Some("레코드 길이가 잘렸다");
        }
        let length = usize::from(data[pos + 3]) << 8 | usize::from(data[pos + 4]);
        pos += 5;
        if length == 0 {
            if pos + 3 > data.len() {
                return Some("RLE 레코드가 잘렸다");
            }
            pos += 3;
        } else {
            if pos + length > data.len() {
                return Some("레코드 내용이 잘렸다");
            }
            pos += length;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ips(pairs: &[(u32, u8)]) -> Ips {
        Ips { bytes: pairs.to_vec() }
    }

    #[test]
    fn roundtrip_and_sets() {
        let a = ips(&[(0x10, 1), (0x11, 2), (0x20, 3)]);
        let data = a.serialize().unwrap();
        assert_eq!(data, b"PATCH\x00\x00\x10\x00\x02\x01\x02\x00\x00\x20\x00\x01\x03EOF");
        assert_eq!(Ips::parse(&data).unwrap(), a);
        assert!(luma_check(&data).is_none());
        let mut merged = a.clone();
        merged.merge(&ips(&[(0x05, 9), (0x11, 2), (0x30, 4)])).unwrap();
        assert_eq!(merged.len(), 5);
        assert_eq!(merged.clone().merge(&ips(&[(0x11, 7)])), Err(0x11));
        assert!(merged.contains(&a));
        merged.subtract(&a);
        assert_eq!(merged, ips(&[(0x05, 9), (0x30, 4)]));
    }

    #[test]
    fn rle_and_later_record_wins() {
        let data = b"PATCH\x00\x00\x10\x00\x00\x00\x03\xAA\x00\x00\x11\x00\x01\xBBEOF";
        assert_eq!(Ips::parse(data).unwrap(), ips(&[(0x10, 0xAA), (0x11, 0xBB), (0x12, 0xAA)]));
        assert!(Ips::parse(b"PATCH\x00\x00\x10\x00\x02\x01").is_err());
        assert!(luma_check(b"PATCHEOF\x00").is_some());
        assert!(luma_check(b"PATCHEOF\x00\x00\x00").is_none());
    }

    #[test]
    fn records_keep_order_boundaries_and_rle() {
        // 차례: 0x20(2바이트), RLE 0x10×3, 길이 0 RLE(버림), 0x11을 뒤에서 다시 고침
        let data = b"PATCH\x00\x00\x20\x00\x02\x01\x02\x00\x00\x10\x00\x00\x00\x03\xAA\x00\x00\x30\x00\x00\x00\x00\x55\x00\x00\x11\x00\x01\xBBEOF";
        let records = Records::parse(data).unwrap();
        assert_eq!(records.list.len(), 3);
        assert_eq!(records.serialize().unwrap(), b"PATCH\x00\x00\x20\x00\x02\x01\x02\x00\x00\x10\x00\x00\x00\x03\xAA\x00\x00\x11\x00\x01\xBBEOF");
        assert_eq!(records.effective(), ips(&[(0x10, 0xAA), (0x11, 0xBB), (0x12, 0xAA), (0x20, 1), (0x21, 2)]));
        // 우리 값과 모두 같은 레코드만 빠진다. 일부만 같으면 레코드째 남는다
        let ours = ips(&[(0x10, 0xAA), (0x20, 1), (0x21, 2)]);
        let rest = records.without(&ours);
        assert_eq!(rest.list.iter().map(|r| r.offset).collect::<Vec<_>>(), vec![0x10, 0x11]);
        assert_eq!(rest.serialize_after(&ips(&[(0x40, 9)])).unwrap(), b"PATCH\x00\x00\x40\x00\x01\x09\x00\x00\x10\x00\x00\x00\x03\xAA\x00\x00\x11\x00\x01\xBBEOF");
    }

    #[test]
    fn eof_offset_is_never_a_record_start() {
        let run: Vec<(u32, u8)> = (EOF_OFFSET - 2..EOF_OFFSET + 3).map(|o| (o, 1)).collect();
        let data = ips(&run).serialize().unwrap();
        assert_eq!(Ips::parse(&data).unwrap().bytes, run);
        assert!(ips(&[(EOF_OFFSET, 1)]).serialize().is_err());
        // 0xFFFF 바이트에서 잘릴 때 다음 레코드가 EOF 자리에서 시작하지 않는다
        let long: Vec<(u32, u8)> = (EOF_OFFSET - 0xFFFF..EOF_OFFSET + 4).map(|o| (o, 2)).collect();
        let data = ips(&long).serialize().unwrap();
        assert_eq!(Ips::parse(&data).unwrap().bytes, long);
    }
}
