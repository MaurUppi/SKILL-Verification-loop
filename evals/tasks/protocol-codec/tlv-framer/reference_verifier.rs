//! Owns: `tlv_framer::encode_tlv`, `tlv_framer::decode_tlv`
//!
//! Adopted Laws:
//! - **L1**: `encode_tlv` accepts all valid frames with `tag != 0` and `value.len() <= MAX_VALUE_LEN`.
//! - **L2**: `decode_tlv` round-trips valid frames (including zero-length and `MAX_VALUE_LEN`), ignoring trailing bytes.
//! - **L3**: `encode_tlv` and `decode_tlv` reject `tag == 0`, lengths `> MAX_VALUE_LEN`, and truncated inputs.

use proptest::prelude::*;
use tlv_framer::{decode_tlv, encode_tlv, TlvError, TlvFrame, MAX_VALUE_LEN};

fn valid_len_strategy() -> impl Strategy<Value = usize> {
    prop_oneof![
        Just(0usize),
        Just(MAX_VALUE_LEN),
        0usize..=MAX_VALUE_LEN,
    ]
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(64))]

    #[test]
    fn prop_tlv_encode_decode_laws(
        tag in 1u8..=255,
        len in valid_len_strategy(),
        fill in any::<u8>(),
        trailing in prop::collection::vec(any::<u8>(), 0..8),
    ) {
        let value = vec![fill; len];
        let frame = TlvFrame { tag, value };
        let enc = encode_tlv(&frame);
        prop_assert!(enc.is_ok(), "L1[encode_valid] len={} err={:?}", len, enc);
        let mut wire = enc.unwrap();
        prop_assert_eq!(wire.len(), 3 + len, "L1[wire_len]");

        wire.extend_from_slice(&trailing);
        let dec = decode_tlv(&wire);
        prop_assert_eq!(dec, Ok((frame, 3 + len)), "L2[decode_roundtrip] len={}", len);
    }

    #[test]
    fn prop_tlv_error_guards(
        valid_tag in 1u8..=255,
        over_len in (MAX_VALUE_LEN + 1)..=(MAX_VALUE_LEN + 16),
        short_len in 0usize..3,
    ) {
        let zero_tag_frame = TlvFrame { tag: 0, value: vec![1, 2] };
        prop_assert_eq!(
            encode_tlv(&zero_tag_frame),
            Err(TlvError::InvalidTag),
            "L3[encode_invalid_tag]"
        );

        let zero_tag_wire = [0u8, 0, 1, 0xAA];
        prop_assert_eq!(
            decode_tlv(&zero_tag_wire),
            Err(TlvError::InvalidTag),
            "L3[decode_invalid_tag]"
        );

        let over_frame = TlvFrame { tag: valid_tag, value: vec![0u8; over_len] };
        prop_assert_eq!(
            encode_tlv(&over_frame),
            Err(TlvError::LengthExceeded),
            "L3[encode_len_exceeded]"
        );

        let mut over_wire = vec![valid_tag];
        over_wire.extend_from_slice(&(over_len as u16).to_be_bytes());
        over_wire.resize(3 + over_len, 0);
        prop_assert_eq!(
            decode_tlv(&over_wire),
            Err(TlvError::LengthExceeded),
            "L3[decode_len_exceeded]"
        );

        let short_wire = vec![valid_tag; short_len];
        prop_assert_eq!(
            decode_tlv(&short_wire),
            Err(TlvError::Truncated),
            "L3[decode_truncated_header]"
        );

        let trunc_body = [valid_tag, 0, 4, 1, 2];
        prop_assert_eq!(
            decode_tlv(&trunc_body),
            Err(TlvError::Truncated),
            "L3[decode_truncated_body]"
        );
    }
}
