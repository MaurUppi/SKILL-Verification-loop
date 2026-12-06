//! Wire header types and error definitions for the E2E verification seed workspace.

/// Valid flag bitmask: bit 0 = KEYFRAME, bit 1 = END_OF_STREAM.
pub const VALID_FLAGS_MASK: u8 = 0x03;

/// Fixed wire header size in bytes (4 seq + 2 len + 1 flags + 1 xor checksum).
pub const HEADER_LEN: usize = 8;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CodecError {
    Truncated,
    InvalidFlags(u8),
    ChecksumMismatch,
    WindowFull,
    OutOfOrder,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FrameHeader {
    pub seq: u32,
    pub payload_len: u16,
    pub flags: u8,
}

fn xor_checksum(bytes: &[u8; 7]) -> u8 {
    bytes.iter().fold(0xA5u8, |acc, &b| acc ^ b)
}

/// Encode a `FrameHeader` into 8 wire bytes.
///
/// Contract:
/// - Rejects any `flags` with bits outside `VALID_FLAGS_MASK` (`0x03`) with `CodecError::InvalidFlags`.
/// - Writes big-endian `seq`, big-endian `payload_len`, `flags`, and an XOR checksum over bytes `0..7`.
pub fn encode_header(hdr: FrameHeader) -> Result<[u8; HEADER_LEN], CodecError> {
    if hdr.flags & !VALID_FLAGS_MASK != 0 {
        return Err(CodecError::InvalidFlags(hdr.flags));
    }
    let seq_b = hdr.seq.to_be_bytes();
    let len_b = hdr.payload_len.to_be_bytes();
    let body = [seq_b[0], seq_b[1], seq_b[2], seq_b[3], len_b[0], len_b[1], hdr.flags];
    let csum = xor_checksum(&body);
    Ok([body[0], body[1], body[2], body[3], body[4], body[5], body[6], csum])
}

/// Decode an 8-byte wire slice into a `FrameHeader`.
///
/// Contract:
/// - Returns `CodecError::Truncated` if `raw.len() < HEADER_LEN`.
/// - Returns `CodecError::ChecksumMismatch` if byte 7 does not match the XOR checksum of bytes `0..7`.
/// - Returns `CodecError::InvalidFlags` if `flags & !VALID_FLAGS_MASK != 0`.
pub fn decode_header(raw: &[u8]) -> Result<FrameHeader, CodecError> {
    if raw.len() < HEADER_LEN {
        return Err(CodecError::Truncated);
    }
    let body: [u8; 7] = [raw[0], raw[1], raw[2], raw[3], raw[4], raw[5], raw[6]];
    if raw[7] != xor_checksum(&body) {
        return Err(CodecError::ChecksumMismatch);
    }
    let flags = raw[6];
    if flags & !VALID_FLAGS_MASK != 0 {
        return Err(CodecError::InvalidFlags(flags));
    }
    let seq = u32::from_be_bytes([raw[0], raw[1], raw[2], raw[3]]);
    let payload_len = u16::from_be_bytes([raw[4], raw[5]]);
    Ok(FrameHeader { seq, payload_len, flags })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_basic() {
        let hdr = FrameHeader { seq: 42, payload_len: 128, flags: 0x01 };
        let wire = encode_header(hdr).unwrap();
        assert_eq!(decode_header(&wire).unwrap(), hdr);
    }
}
