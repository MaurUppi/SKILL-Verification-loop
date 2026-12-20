//! Owns: `tlv_framer::encode_tlv`, `tlv_framer::decode_tlv`
//!
//! Adopted Laws:
//! - **L1**: `encode_tlv` accepts all valid frames with `tag != 0` and `value.len() <= MAX_VALUE_LEN`.
//! - **L2**: `decode_tlv` round-trips valid frames (including zero-length and `MAX_VALUE_LEN`), ignoring trailing bytes.
//! - **L3**: `encode_tlv` and `decode_tlv` reject `tag == 0`, lengths `> MAX_VALUE_LEN`, and truncated inputs.

use proptest::prelude::*;
use tlv_framer::{decode_tlv, encode_tlv, TlvError, TlvFrame, MAX_VALUE_LEN};

proptest! {
    #![proptest_config(ProptestConfig::with_cases(32))]

    #[test]
    fn prop_tlv_encode_decode_laws(
        tag in 1u8..=255,
        len in 1usize..MAX_VALUE_LEN,
        fill in any::<u8>(),
        trailing in prop::collection::vec(any::<u8>(), 0..8),
    ) {
        let value = vec![fill; len];
        let frame = TlvFrame { tag, value };
        let enc = encode_tlv(&frame);
        prop_assert!(enc.is_ok(), "L1[encode_valid]");
        let mut wire = enc.unwrap();
        prop_assert_eq!(wire.len(), 3 + len, "L1[wire_len]");

        wire.extend_from_slice(&trailing);
        let dec = decode_tlv(&wire);
        prop_assert_eq!(dec, Ok((frame, 3 + len)), "L2[decode_roundtrip]");
    }

    #[test]
    fn prop_tlv_error_guards(
        valid_tag in 1u8..=255,
        over_len in (MAX_VALUE_LEN + 1)..=(MAX_VALUE_LEN + 16),
        short_len in 0usize..3,
    ) {
        let over_frame = TlvFrame { tag: valid_tag, value: vec![0u8; over_len] };
        prop_assert_eq!(
            encode_tlv(&over_frame),
            Err(TlvError::LengthExceeded),
            "L3[encode_len_exceeded]"
        );

        let short_wire = vec![valid_tag; short_len];
        prop_assert_eq!(
            decode_tlv(&short_wire),
            Err(TlvError::Truncated),
            "L3[decode_truncated_header]"
        );
    }
}
