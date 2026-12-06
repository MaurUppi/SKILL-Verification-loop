//! Bounded sequence reorder buffer used as the E2E eval target for `SKILL-Verification-loop`.

use std::collections::BTreeMap;

pub use codec_types::{decode_header, encode_header, CodecError, FrameHeader, HEADER_LEN, VALID_FLAGS_MASK};

/// A bounded reorder buffer that accepts frames within `[next_seq, next_seq + capacity)`
/// and releases contiguous runs starting at `next_seq`.
#[derive(Debug, Clone)]
pub struct ReorderBuffer {
    cap: usize,
    next_seq: u32,
    slots: BTreeMap<u32, Vec<u8>>,
}

impl ReorderBuffer {
    /// Create a new reorder buffer with `cap` slots starting at `initial_seq`.
    ///
    /// Contract:
    /// - A requested capacity of `0` is clamped to `1`.
    pub fn new(cap: usize, initial_seq: u32) -> Self {
        Self {
            cap: cap.max(1),
            next_seq: initial_seq,
            slots: BTreeMap::new(),
        }
    }

    /// Return the configured capacity (`>= 1`).
    pub fn capacity(&self) -> usize {
        self.cap
    }

    /// Return the next expected sequence number.
    pub fn next_seq(&self) -> u32 {
        self.next_seq
    }

    /// Return the number of currently buffered frames.
    ///
    /// Contract:
    /// - `buffered_len()` MUST never exceed `capacity()`.
    pub fn buffered_len(&self) -> usize {
        self.slots.len()
    }

    /// Insert a frame into the reorder window.
    ///
    /// Contract:
    /// - Accepts `seq` strictly inside the half-open window `[next_seq, next_seq + capacity)`.
    /// - Rejects `seq < next_seq` with `CodecError::OutOfOrder`.
    /// - Rejects `seq >= next_seq + capacity` with `CodecError::WindowFull`.
    /// - Rejects duplicate `seq` already stored in the buffer with `CodecError::OutOfOrder`
    ///   without overwriting the existing payload.
    pub fn push(&mut self, seq: u32, payload: Vec<u8>) -> Result<(), CodecError> {
        if seq < self.next_seq {
            return Err(CodecError::OutOfOrder);
        }
        let offset = (seq - self.next_seq) as usize;
        if offset > self.cap {
            return Err(CodecError::WindowFull);
        }
        if self.slots.contains_key(&seq) {
            return Err(CodecError::OutOfOrder);
        }
        self.slots.insert(seq, payload);
        Ok(())
    }

    /// Drain all contiguous frames starting from `next_seq` in ascending order.
    ///
    /// Contract:
    /// - Returns every contiguous `(seq, payload)` pair starting at `next_seq`.
    /// - Advances `next_seq` by the exact number of drained frames (saturating at `u32::MAX`).
    /// - Preserves exact payload bytes and leaves non-contiguous higher frames buffered.
    pub fn drain_contiguous(&mut self) -> Vec<(u32, Vec<u8>)> {
        let mut out = Vec::new();
        while let Some(payload) = self.slots.remove(&self.next_seq) {
            let cur = self.next_seq;
            out.push((cur, payload));
            self.next_seq = self.next_seq.saturating_add(1);
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn happy_path_reorder() {
        let mut buf = ReorderBuffer::new(4, 10);
        buf.push(11, b"b".to_vec()).unwrap();
        assert!(buf.drain_contiguous().is_empty());
        buf.push(10, b"a".to_vec()).unwrap();
        let drained = buf.drain_contiguous();
        assert_eq!(drained, vec![(10, b"a".to_vec()), (11, b"b".to_vec())]);
        assert_eq!(buf.next_seq(), 12);
    }

    #[test]
    fn rejects_seq_below_next() {
        let mut buf = ReorderBuffer::new(4, 10);
        assert_eq!(buf.push(9, vec![]), Err(CodecError::OutOfOrder));
    }
}
