//! RSA-2048 PKCS#1 v1.5(SHA-256) 서명 확인. 티켓이 닌텐도가 서명한 원본 그대로인지 가리는 데만 쓴다.
//! 몽고메리 곱셈(32비트 자리 64개). 공개 지수는 작은 수(65537)만 받는다.

const LIMBS: usize = 64;
type Num = [u32; LIMBS];

/// SHA-256의 DigestInfo 머리(DER).
const DIGEST_INFO: [u8; 19] = [0x30, 0x31, 0x30, 0x0D, 0x06, 0x09, 0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02, 0x01, 0x05, 0x00, 0x04, 0x20];

fn from_be(bytes: &[u8; 256]) -> Num {
    let mut out = [0u32; LIMBS];
    for (i, limb) in out.iter_mut().enumerate() {
        let at = 256 - 4 * (i + 1);
        *limb = u32::from_be_bytes([bytes[at], bytes[at + 1], bytes[at + 2], bytes[at + 3]]);
    }
    out
}

fn to_be(n: &Num) -> [u8; 256] {
    let mut out = [0u8; 256];
    for (i, limb) in n.iter().enumerate() {
        out[256 - 4 * (i + 1)..256 - 4 * i].copy_from_slice(&limb.to_be_bytes());
    }
    out
}

fn geq(a: &Num, b: &Num) -> bool {
    for i in (0..LIMBS).rev() {
        if a[i] != b[i] {
            return a[i] > b[i];
        }
    }
    true
}

fn sub(a: &mut Num, b: &Num) {
    let mut borrow = 0u64;
    for i in 0..LIMBS {
        let v = u64::from(a[i]).wrapping_sub(u64::from(b[i])).wrapping_sub(borrow);
        a[i] = v as u32;
        borrow = (v >> 63) & 1;
    }
}

/// x ← 2x mod n (x < n).
fn double_mod(x: &mut Num, n: &Num) {
    let mut carry = 0u32;
    for limb in x.iter_mut() {
        let next = *limb >> 31;
        *limb = (*limb << 1) | carry;
        carry = next;
    }
    if carry != 0 || geq(x, n) {
        sub(x, n);
    }
}

/// a·b·R⁻¹ mod n (R = 2^2048). `n0`는 −n⁻¹ mod 2^32.
fn mont_mul(a: &Num, b: &Num, n: &Num, n0: u32) -> Num {
    let mut t = [0u32; LIMBS + 2];
    for &bi in b.iter() {
        let mut carry = 0u64;
        for j in 0..LIMBS {
            let v = u64::from(t[j]) + u64::from(a[j]) * u64::from(bi) + carry;
            t[j] = v as u32;
            carry = v >> 32;
        }
        let v = u64::from(t[LIMBS]) + carry;
        t[LIMBS] = v as u32;
        t[LIMBS + 1] = (v >> 32) as u32;
        let m = t[0].wrapping_mul(n0);
        let mut carry = (u64::from(t[0]) + u64::from(m) * u64::from(n[0])) >> 32;
        for j in 1..LIMBS {
            let v = u64::from(t[j]) + u64::from(m) * u64::from(n[j]) + carry;
            t[j - 1] = v as u32;
            carry = v >> 32;
        }
        let v = u64::from(t[LIMBS]) + carry;
        t[LIMBS - 1] = v as u32;
        t[LIMBS] = t[LIMBS + 1].wrapping_add((v >> 32) as u32);
    }
    let mut out = [0u32; LIMBS];
    out.copy_from_slice(&t[..LIMBS]);
    if t[LIMBS] != 0 || geq(&out, n) {
        sub(&mut out, n);
    }
    out
}

/// 서명^지수 mod 법. 법이 짝수이거나 서명이 법보다 크면 None.
fn public_op(modulus: &[u8; 256], exponent: u32, signature: &[u8; 256]) -> Option<[u8; 256]> {
    let n = from_be(modulus);
    let s = from_be(signature);
    if n[0] & 1 == 0 || exponent < 2 || geq(&s, &n) {
        return None;
    }
    // −n⁻¹ mod 2^32 (뉴턴 반복: 한 번에 맞는 비트가 두 배씩 는다)
    let mut inverse = n[0];
    for _ in 0..5 {
        inverse = inverse.wrapping_mul(2u32.wrapping_sub(n[0].wrapping_mul(inverse)));
    }
    let n0 = inverse.wrapping_neg();
    // R² mod n: 1을 4096번 두 배 한다
    let mut r2 = [0u32; LIMBS];
    r2[0] = 1;
    for _ in 0..2 * 32 * LIMBS {
        double_mod(&mut r2, &n);
    }
    let base = mont_mul(&s, &r2, &n, n0);
    let mut acc = base;
    let top = 31 - exponent.leading_zeros();
    for bit in (0..top).rev() {
        acc = mont_mul(&acc, &acc, &n, n0);
        if exponent >> bit & 1 != 0 {
            acc = mont_mul(&acc, &base, &n, n0);
        }
    }
    let mut one = [0u32; LIMBS];
    one[0] = 1;
    Some(to_be(&mont_mul(&acc, &one, &n, n0)))
}

/// `digest`(SHA-256)에 대한 RSA-2048 PKCS#1 v1.5 서명이 맞는가.
pub fn verify_sha256(modulus: &[u8; 256], exponent: u32, signature: &[u8; 256], digest: &[u8; 32]) -> bool {
    let Some(message) = public_op(modulus, exponent, signature) else {
        return false;
    };
    let pad_end = 256 - 1 - DIGEST_INFO.len() - 32;
    message[0] == 0
        && message[1] == 1
        && message[2..pad_end].iter().all(|&b| b == 0xFF)
        && message[pad_end] == 0
        && message[pad_end + 1..pad_end + 1 + DIGEST_INFO.len()] == DIGEST_INFO
        && message[256 - 32..] == *digest
}
