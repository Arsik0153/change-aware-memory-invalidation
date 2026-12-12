//! Bounded lexical events in emission order. Scratch space is
//! reused across words and spans, and never holds a source reference.
use super::MAX_WORD;

#[derive(Default)]
pub(super) struct Scanner {
    lower: String,
    breaks: Vec<usize>,
}

fn ascii_variants(word: &str, emit: &mut impl FnMut(&str, u8)) {
    let n = word.len();
    if n < 5 {
        return;
    }
    // Preserve the minimum three-byte stem and both events for an -es ending.
    match word.as_bytes()[n - 1] {
        b'g' if n >= 6 && word.ends_with("ing") => emit(&word[..n - 3], 2),
        b'd' if word.ends_with("ed") => emit(&word[..n - 2], 2),
        b's' => {
            if word.ends_with("es") {
                emit(&word[..n - 2], 2);
            }
            emit(&word[..n - 1], 2);
        }
        b'e' => emit(&word[..n - 1], 2),
        _ => {}
    }
}

impl Scanner {
    pub(super) fn features(&mut self, text: &str, mut emit: impl FnMut(&str, u8)) -> usize {
        #[cfg(test)]
        if super::oracle::REFERENCE.with(|flag| flag.get()) {
            return super::oracle::features(text, emit);
        }

        let mut omitted = 0;
        let mut start = 0;
        let mut plain = true;
        let mut ascii = true;
        // Classify while finding boundaries. An ASCII run touching a Unicode
        // continuation is part of the same word, even across case changes.
        for (i, c) in text.char_indices().chain([(text.len(), '\0')]) {
            if c.is_ascii() {
                if c.is_ascii_alphanumeric() {
                    plain &= c.is_ascii_lowercase();
                    continue;
                }
            } else if c.is_alphanumeric() || unicode_ident::is_xid_continue(c) {
                ascii = false;
                continue;
            }
            if start < i {
                let word = &text[start..i];
                if ascii && word.len() > MAX_WORD {
                    omitted += 1;
                } else if ascii && plain {
                    emit(word, 0);
                    ascii_variants(word, &mut emit);
                } else if ascii {
                    self.ascii_word(word, &mut emit);
                } else if !self.unicode_word(word, &mut emit) {
                    omitted += 1;
                }
                ascii = true;
                plain = true;
            }
            start = i + c.len_utf8();
        }
        omitted
    }

    fn ascii_word(&mut self, word: &str, emit: &mut impl FnMut(&str, u8)) {
        let bytes = word.as_bytes();
        self.lower.clear();
        self.lower.push_str(word);
        self.lower.make_ascii_lowercase();
        let full = self.lower.as_str();
        emit(full, 0);
        let mut first = 0;
        for i in 1..bytes.len() {
            let a = bytes[i - 1];
            let b = bytes[i];
            if a.is_ascii_digit() != b.is_ascii_digit()
                || (b.is_ascii_uppercase()
                    && (a.is_ascii_lowercase()
                        || bytes.get(i + 1).is_some_and(u8::is_ascii_lowercase)))
            {
                let piece = &full[first..i];
                ascii_variants(piece, emit);
                emit(piece, 1);
                first = i;
            }
        }
        if first > 0 {
            ascii_variants(&full[first..], emit);
            emit(&full[first..], 1);
        }
        ascii_variants(full, emit);
    }

    fn unicode_word(&mut self, word: &str, emit: &mut impl FnMut(&str, u8)) -> bool {
        self.lower.clear();
        self.breaks.clear();
        let mut chars = word.chars().peekable();
        let mut previous: Option<char> = None;
        let mut count = 0;
        while let Some(c) = chars.next() {
            if count == MAX_WORD {
                return false;
            }
            if let Some(a) = previous {
                if (a.is_lowercase() && c.is_uppercase())
                    || (a.is_uppercase()
                        && c.is_uppercase()
                        && chars.peek().is_some_and(|next| next.is_lowercase()))
                    || a.is_ascii_digit() != c.is_ascii_digit()
                {
                    // Lowercasing can expand a scalar. Split on the original
                    // characters, but slice at offsets in the normalized word.
                    self.breaks.push(self.lower.len());
                }
            }
            self.lower.extend(c.to_lowercase());
            previous = Some(c);
            count += 1;
        }
        let full = self.lower.as_str();
        emit(full, 0);
        if !self.breaks.is_empty() {
            let mut first = 0;
            for end in self.breaks.iter().copied().chain([full.len()]) {
                let piece = &full[first..end];
                if piece.is_ascii() {
                    ascii_variants(piece, emit);
                }
                emit(piece, 1);
                first = end;
            }
        }
        if full.is_ascii() {
            ascii_variants(full, emit);
        } else if count >= 4 {
            let mut start = 0;
            for (i, c) in full.char_indices().skip(1) {
                emit(&full[start..i + c.len_utf8()], 3);
                start = i;
            }
        }
        true
    }
}
