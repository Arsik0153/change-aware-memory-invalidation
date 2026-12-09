# Independent v0.4.0 readiness review

No practical blocker remained in the compact-receipt and listing changes.
The reviewer inspected source and used direct stdio MCP probes. The reviewer
started no build or model request. This is a correctness review, not a token
or workflow speed measurement.

Final release SHA-256:
`8841d43361a6ee4638992e4c554f0cd3c228f38450afc0100b801b2d99e5833f`.
Initialization reported version `0.4.0`.

## Source checks

Default apply receipts retain status, fresh full-file hashes, final byte ranges,
and requested/changed counts without echoing supplied source. The complete
formatted receipt is limited to 64 KiB before staging or publication. Optional
preview has one shared budget, merges adjacent windows per file, and reports
omitted display windows explicitly. Omitted preview never means omitted edits.
All-file preconditions and per-file publication/failure limits remain intact.

Current ranges use final UTF-8 byte positions after all replacements. Deletions
produce empty anchor ranges. Unchanged final files are not staged. Filename
listing omits visible full hashes but retains internal hashing and stale-cursor
checks. No source or work is omitted merely because a previous call succeeded.

## Direct probes and their scope

The broader direct probe used intermediate binary
`ba16d6dd8edd9fe8b26c1665bf5fddf0c3b7adcc7f497ea81c087d4526269009`.
It verified:

- Unicode/newline insertion and deletion produced exact final ranges
  `[0,5]`, `[6,10]`, and `[11,11]` in the resulting bytes.
- Four requested replacements contained three changes, eight removed bytes,
  and nine inserted bytes. Default response did not echo source.
- A literal no-op retained inode and content.
- A one-byte preview budget omitted a display window while applying the edit.
- An invalid preview budget rejected the call before changing source.
- Deleting all source returned the empty-file anchor `[0,0]`.
- Hash-free listing still rejected a cursor after another file's same-size edit.
- The process exited cleanly and left no temporary files.

Before final publication, the engineer corrected an additional net-noop count
case. The reviewer inspected that branch and checked it on the final binary:
source `ab`, with `a` replaced by empty text and `b` replaced by `ab`, remained
unchanged. The final receipt retained two requested replacements but reported
zero changed replacements, zero removed/inserted bytes, and no changed ranges.
Content, hash, and inode remained unchanged. The final process exited cleanly.

The reviewer did not repeat the engineer's 23 focused checks or the broader
intermediate probe on the final binary. The 64 KiB prepublication branch was
inspected, not independently forced through a large receipt.

Future replacement-profile freezes need inventory evidence bound to this binary
and schema. The [v3 model matrix](audit-v3.md) measures an older implementation.
Its performance numbers cannot be assigned to this release.
