//! Tag-Length-Value (TLV) wire framer.

/// Maximum allowed value payload length in bytes (inclusive: `0..=MAX_VALUE_LEN`).
pub const MAX_VALUE_LEN: usize = 64;

/// A single Tag-Length-Value frame.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TlvFrame {
    pub tag: u8,
    pub value: Vec<u8>,
}

/// Errors produced by TLV encoding and decoding.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TlvError {
    Truncated,
    LengthExceeded,
    InvalidTag,
}

/// Encode a `TlvFrame` into wire format `[tag: u8][len: u16 BE][value: len]`.
///
/// Contract:
/// - `frame.tag == 0` MUST return `Err(TlvError::InvalidTag)`.
/// - Valid value lengths are `0..=MAX_VALUE_LEN` (inclusive). Lengths strictly
///   greater than `MAX_VALUE_LEN` MUST return `Err(TlvError::LengthExceeded)`.
pub fn encode_tlv(frame: &TlvFrame) -> Result<Vec<u8>, TlvError> {
    if frame.tag == 0 {
        return Err(TlvError::InvalidTag);
    }
    if frame.value.len() >= MAX_VALUE_LEN {
        return Err(TlvError::LengthExceeded);
    }
    let len = frame.value.len() as u16;
    let mut out = Vec::with_capacity(3 + frame.value.len());
    out.push(frame.tag);
    out.extend_from_slice(&len.to_be_bytes());
    out.extend_from_slice(&frame.value);
    Ok(out)
}

/// Decode one `TlvFrame` from the front of `input`, returning `(frame, consumed)`.
///
/// Contract:
/// - Returns `Err(TlvError::Truncated)` if `input.len() < 3` or `input.len() < 3 + len`.
/// - Returns `Err(TlvError::InvalidTag)` if `tag == 0`.
/// - Valid value lengths are `0..=MAX_VALUE_LEN` (inclusive). Lengths strictly
///   greater than `MAX_VALUE_LEN` MUST return `Err(TlvError::LengthExceeded)`.
/// - Trailing bytes after `3 + len` are allowed and ignored; `consumed == 3 + len`.
pub fn decode_tlv(input: &[u8]) -> Result<(TlvFrame, usize), TlvError> {
    if input.len() < 3 {
        return Err(TlvError::Truncated);
    }
    let tag = input[0];
    if tag == 0 {
        return Err(TlvError::InvalidTag);
    }
    let len = u16::from_be_bytes([input[1], input[2]]) as usize;
    if len >= MAX_VALUE_LEN {
        return Err(TlvError::LengthExceeded);
    }
    if input.len() < 3 + len {
        return Err(TlvError::Truncated);
    }
    let value = input[3..3 + len].to_vec();
    Ok((TlvFrame { tag, value }, 3 + len))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_short_value() {
        let frame = TlvFrame {
            tag: 7,
            value: vec![1, 2, 3, 4],
        };
        let wire = encode_tlv(&frame).unwrap();
        let (decoded, consumed) = decode_tlv(&wire).unwrap();
        assert_eq!(decoded, frame);
        assert_eq!(consumed, 7);
    }

    #[test]
    fn roundtrip_empty_value() {
        let frame = TlvFrame {
            tag: 3,
            value: Vec::new(),
        };
        let wire = encode_tlv(&frame).unwrap();
        let (decoded, consumed) = decode_tlv(&wire).unwrap();
        assert_eq!(decoded, frame);
        assert_eq!(consumed, 3);
    }
}
