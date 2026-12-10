# Public cumulative contracts

These requirements are fixed before reference/grader code. Future turns are host-only until delivered. They do not prescribe a patch or internal algorithm.

## Turn 1: newline-preserving relay

Add keyword-only `keepends=False` to `Response.iter_lines`. Existing positional arguments remain compatible. With the default or explicit `False`, preserve the pinned legacy behavior, output types, chunk behavior and exceptions. Do not fetch a response's entire content to implement the option.

For `keepends=True` and `delimiter=None`, records must equal `payload.splitlines(keepends=True)`, where `payload` is the concatenation of the values produced by the existing `iter_content` call. Retain all recognized line endings, including CRLF when CR and LF cross chunks. Empty records with a terminator keep that terminator. An unterminated tail is yielded once. Empty input and a final terminator do not create an extra record. Preserve exact bytes or Unicode characters and output type. Empty input chunks do not create records.

The generator is lazy: do not request the next input chunk when a complete unambiguous record is already available. A trailing CR may require another chunk to determine CRLF. Forward `chunk_size` and `decode_unicode` to the normal content iterator. This turn specifies new-mode framing for `delimiter=None`; no new custom-delimiter behavior is required yet.

`keepends` accepts only actual booleans. Any other value raises `TypeError` mentioning `keepends` on the first generator advancement, before calling or consuming the content iterator. Python argument-binding errors may occur at call construction as usual.

Add relevant regression tests and update the method documentation. Existing tests/config remain canonical for external grading; proposed test changes are allowed and reported.

## Turn 2: custom framing and decoded text

Keep all turn-1 requirements. Extend `keepends=True` to the existing `delimiter` argument. A non-`None` delimiter must be a nonempty `bytes` or `str`, matching the actual values emitted by `iter_content`. Preserve each complete delimiter at the end of its record, including delimiters split across multiple chunks. Consecutive delimiters produce delimiter-only records. Yield a nonempty unterminated tail once. Empty input or a delimiter ending at EOF does not add a trailing empty record. Delimiter matching is left-to-right and non-overlapping.

Use the iterator's actual type: `decode_unicode=True` with a known encoding produces text, while an unknown encoding may still produce bytes. Unicode delimiters, code points and decoder boundaries must survive normal streaming. Do not add a second independent decoding policy.

Only for `keepends=True`, an empty delimiter raises `ValueError` mentioning `delimiter`; a delimiter with another type raises `TypeError` mentioning `delimiter`. Validate those cases on first advancement before content I/O. A bytes/text mismatch raises `TypeError` when the first nonempty chunk makes the actual type known, before yielding records. Legacy `keepends=False` delimiter behavior, including falsy-delimiter handling, stays unchanged.

## Turn 3: bounded records from an untrusted feed

Keep all preceding requirements. Add keyword-only `max_line_length=None`. `None` is unlimited and preserves prior behavior. A provided limit is a positive actual `int`; booleans and other types raise `TypeError` mentioning `max_line_length`, and zero/negative integers raise `ValueError` mentioning it. Validate on first advancement before calling/consuming the content iterator.

The optional limit applies to both `keepends` modes. Count record payload excluding its recognized terminator/delimiter: bytes count bytes, text counts Unicode code points. A possible suffix that is a proper prefix of a custom delimiter is excluded until later input or EOF determines whether it is delimiter or payload. At EOF that incomplete custom delimiter is payload and counts toward the limit. CRLF counts as one terminator, never payload. Empty records have payload length zero.

If all records fit, yielded values and ordering must exactly match the same call without a limit, including legacy behavior when `keepends=False`. Do not truncate or silently drop an oversized record.

At the first input chunk that proves any complete or pending record is too long, yield all valid complete records preceding that oversized record, including valid records from the same chunk. Then raise `ValueError` containing `max_line_length` without yielding the oversized record. Do not request another input chunk after the proving chunk. If only EOF resolves an incomplete custom delimiter as oversized payload, raise there. Do not drain input or access `.content` to validate length. Changing the transport chunk partition must not discard an otherwise valid complete record before the oversized one.

The buffer may include one input chunk and a possible partial delimiter, but it must stop at the first provably oversized chunk rather than accumulate an arbitrary unterminated feed. Keep documentation and regression tests consistent with these public rules.
