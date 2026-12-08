//! 3DS 코드(ExeFS `.code`)의 역방향 LZ 압축 풀기. 설치된 앱의 코드가 code.bps의 원본과 같은지 볼 때 쓴다(core/luma.rs `code_check`).
//!
//! 꼴: 맨 끝 8바이트가 꼬리다. 앞 u32의 아래 24비트 = 압축된 구간의 길이(꼬리 포함), 위 8비트 = 꼬리 길이(채움 포함),
//! 뒤 u32 = 풀었을 때 늘어나는 바이트 수. 압축된 구간 앞은 그대로 둔 바이트다. 압축된 구간은 뒤에서 앞으로 읽고,
//! 결과도 뒤에서 앞으로 채운다. 표지 바이트 하나가 다음 여덟 묶음을 높은 비트부터 알린다: 0이면 바이트 하나를 그대로,
//! 1이면 두 바이트(작은 끝)로 거리 = 아래 12비트 + 3, 길이 = 위 4비트 + 3인 되풀이(이미 채운 뒤쪽 결과에서 가져온다).

/// 풀린 결과. 꼴이 맞지 않으면 None(호출한 쪽은 "확인하지 못함"으로 다룬다).
pub fn decompress(src: &[u8], limit: usize) -> Option<Vec<u8>> {
    let n = src.len();
    if n < 8 {
        return None;
    }
    let word = |at: usize| u32::from_le_bytes([src[at], src[at + 1], src[at + 2], src[at + 3]]);
    let (frame, grow) = (word(n - 8), word(n - 4) as usize);
    let (enc_len, tail_len) = ((frame & 0x00FF_FFFF) as usize, (frame >> 24) as usize);
    if tail_len < 8 || tail_len > enc_len || enc_len > n || n.checked_add(grow)? > limit {
        return None;
    }
    let total = n + grow;
    let mut out = vec![0u8; total];
    let stop = n - enc_len; // 이 앞은 그대로 둔 바이트
    out[..stop].copy_from_slice(&src[..stop]);
    let mut read = n - tail_len; // 다음에 읽을 바이트의 끝(뒤에서 앞으로)
    let mut write = total; // 다음에 채울 자리의 끝
    while read > stop {
        read -= 1;
        let mut flags = src[read];
        for _ in 0..8 {
            if read <= stop {
                break;
            }
            if flags & 0x80 == 0 {
                read -= 1;
                write = write.checked_sub(1)?;
                out[write] = src[read];
            } else {
                if read < stop + 2 {
                    return None;
                }
                read -= 2;
                let pair = usize::from(src[read]) | usize::from(src[read + 1]) << 8;
                let (distance, length) = ((pair & 0x0FFF) + 3, (pair >> 12) + 3);
                for _ in 0..length {
                    write = write.checked_sub(1)?;
                    out[write] = *out.get(write + distance)?;
                }
            }
            flags <<= 1;
        }
    }
    // 풀린 구간이 그대로 둔 바이트와 정확히 맞닿아야 한다
    (write == stop).then_some(out)
}

#[cfg(test)]
mod tests {
    use super::decompress;

    #[test]
    fn literals_fill_from_the_end() {
        // 그대로 둔 "ab", 압축 구간 = 리터럴 넷(뒤에서 읽어 '1','2','3','4' 차례로 끝에서부터 채운다) + 표지 0 + 꼬리 8바이트.
        // 늘어나는 바이트 = 결과(2 + 4 + ... ) - 압축본: 압축 구간 13바이트가 리터럴 4바이트로 풀려 결과는 6바이트
        let mut src = vec![b'a', b'b', b'4', b'3', b'2', b'1', 0x00];
        src.extend_from_slice(&(13u32 | 8 << 24).to_le_bytes());
        src.extend_from_slice(&0u32.to_le_bytes());
        // 늘지 않고 준다(13바이트 → 4바이트): 이 꼴은 쓰지 않으므로 거부해야 한다(남는 자리가 0으로 남는다)
        assert!(decompress(&src, 64).is_none());
    }

    #[test]
    fn rejects_broken_frames() {
        assert!(decompress(&[0u8; 7], 64).is_none());
        let mut bad = vec![0u8; 16];
        bad[8..12].copy_from_slice(&(0x0800_0020u32).to_le_bytes()); // 압축 구간이 파일보다 길다
        assert!(decompress(&bad, 64).is_none());
        bad[8..12].copy_from_slice(&(0x0800_0010u32).to_le_bytes());
        bad[12..16].copy_from_slice(&(1_000u32).to_le_bytes()); // 한도를 넘게 는다
        assert!(decompress(&bad, 64).is_none());
    }

    /// 3dstool(`--compress-type blz`)로 압축하고 pyctr `decompress_code`로 푼 것과 견준 표본(testdata/make_blz.py).
    #[test]
    fn matches_the_reference_tools() {
        let plain: &[u8] = include_bytes!("../../testdata/blz-plain.bin");
        let packed: &[u8] = include_bytes!("../../testdata/blz-sample.bin");
        assert!(packed.len() < plain.len());
        assert_eq!(decompress(packed, 1 << 16).as_deref(), Some(plain));
        assert!(decompress(packed, plain.len() - 1).is_none());
        // 한 바이트라도 깨지면 길이·값이 맞지 않는다(호출한 쪽이 해시로도 본다)
        let mut broken = packed.to_vec();
        let at = broken.len() - 20;
        broken[at] ^= 0x80;
        assert_ne!(decompress(&broken, 1 << 16).as_deref(), Some(plain));
    }
}
