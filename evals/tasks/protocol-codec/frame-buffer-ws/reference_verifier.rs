//! Owns: `frame_buffer::ReorderBuffer`, `frame_buffer::encode_header`, `frame_buffer::decode_header`
//!
//! Adopted Laws:
//! - **L1**: `ReorderBuffer::push` accepts `seq` iff `next_seq <= seq < next_seq + capacity` and not duplicate.
//! - `L2`: `ReorderBuffer::drain_contiguous` drains all contiguous frames from `next_seq` in order.
//! - L3: `encode_header` / `decode_header` round-trips valid flags and rejects invalid flags or corrupted checksums.
//!
//! Developer Decisions:
//! - Adopted directly from rustdoc contracts.
//!
//! Limits:
//! - Bounded sequence offsets near `initial_seq`.

use frame_buffer::{decode_header, encode_header, CodecError, FrameHeader, ReorderBuffer, VALID_FLAGS_MASK};
use proptest::prelude::*;
use std::collections::BTreeMap;

mod model {
    use super::*;

    #[derive(Debug, Clone)]
    pub struct RefBuffer {
        pub cap: usize,
        pub next_seq: u32,
        pub slots: BTreeMap<u32, Vec<u8>>,
    }

    impl RefBuffer {
        pub fn new(cap: usize, initial_seq: u32) -> Self {
            Self {
                cap: cap.max(1),
                next_seq: initial_seq,
                slots: BTreeMap::new(),
            }
        }

        pub fn push(&mut self, seq: u32, payload: Vec<u8>) -> Result<(), CodecError> {
            if seq < self.next_seq {
                return Err(CodecError::OutOfOrder);
            }
            let offset = (seq - self.next_seq) as usize;
            if offset >= self.cap {
                return Err(CodecError::WindowFull);
            }
            if self.slots.contains_key(&seq) {
                return Err(CodecError::OutOfOrder);
            }
            self.slots.insert(seq, payload);
            Ok(())
        }

        pub fn drain_contiguous(&mut self) -> Vec<(u32, Vec<u8>)> {
            let mut out = Vec::new();
            while let Some(p) = self.slots.remove(&self.next_seq) {
                out.push((self.next_seq, p));
                self.next_seq = self.next_seq.saturating_add(1);
            }
            out
        }
    }
}

#[derive(Debug, Clone)]
enum Op {
    Push { rel: i16, payload: Vec<u8> },
    Drain,
}

fn op_strategy() -> impl Strategy<Value = Op> {
    prop_oneof![
        (-2i16..=8i16, prop::collection::vec(any::<u8>(), 0..8))
            .prop_map(|(rel, payload)| Op::Push { rel, payload }),
        Just(Op::Drain),
    ]
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(64))]

    #[test]
    fn prop_reorder_buffer_laws(
        cap in 0usize..=6,
        initial_seq in 10u32..1000,
        ops in prop::collection::vec(op_strategy(), 1..25),
    ) {
        let mut sut = ReorderBuffer::new(cap, initial_seq);
        let mut m = model::RefBuffer::new(cap, initial_seq);
        prop_assert_eq!(sut.capacity(), m.cap, "L1[cap_init]");
        for op in ops {
            match op {
                Op::Push { rel, payload } => {
                    let seq = if rel < 0 {
                        m.next_seq.saturating_sub((-rel) as u32)
                    } else {
                        m.next_seq.saturating_add(rel as u32)
                    };
                    let got = sut.push(seq, payload.clone());
                    let exp = m.push(seq, payload);
                    prop_assert_eq!(got, exp, "L1[push_result] seq={} next={} cap={}", seq, m.next_seq, m.cap);
                    prop_assert_eq!(sut.buffered_len(), m.slots.len(), "L1[buffered_len]");
                    prop_assert!(sut.buffered_len() <= sut.capacity(), "L1[cap_bound]");
                }
                Op::Drain => {
                    let got = sut.drain_contiguous();
                    let exp = m.drain_contiguous();
                    prop_assert_eq!(got, exp, "L2[drain_items]");
                    prop_assert_eq!(sut.next_seq(), m.next_seq, "L2[next_seq]");
                }
            }
        }
    }

    #[test]
    fn prop_header_roundtrip_laws(
        seq in any::<u32>(),
        payload_len in any::<u16>(),
        flags in any::<u8>(),
        corrupt_byte in 0usize..8,
        corrupt_mask in 1u8..=255,
    ) {
        let hdr = FrameHeader { seq, payload_len, flags };
        let valid = (flags & !VALID_FLAGS_MASK) == 0;
        let enc = encode_header(hdr);
        if !valid {
            prop_assert_eq!(enc, Err(CodecError::InvalidFlags(flags)), "L3[reject_invalid_flags]");
        } else {
            let wire = enc.expect("L3[encode_valid]");
            let dec = decode_header(&wire);
            prop_assert_eq!(dec, Ok(hdr), "L3[decode_roundtrip]");

            let mut bad = wire;
            bad[corrupt_byte] ^= corrupt_mask;
            prop_assert_eq!(decode_header(&bad), Err(CodecError::ChecksumMismatch), "L3[checksum_detect]");
        }
    }
}
