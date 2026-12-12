# Rust code tools for OpenCode

This opt-in v0.8.0 path provides a long-lived Rust stdio MCP server. The named
Python context profile builds bounded source/test evidence and exposes `code_context`, `code_read`, and `code_apply`.
The compatibility profile exposes `code_find`, `code_read`, and `code_apply`.
It reads the live worktree, including uncommitted and untracked files. It does not
inject source into every model request, store solutions, require a persistent
index, or launch a model itself.
No speed or token reduction is established by implementation tests.

## Build and connect

Linux and Rust/Cargo 1.75 or later are required. The committed lockfile pins the
compatible dependency set. Run one build job on small hosts:

```sh
CARGO_BUILD_JOBS=1 cargo build --release --locked --manifest-path rust/code-tools/Cargo.toml
CARGO_BUILD_JOBS=1 cargo test --locked --manifest-path rust/code-tools/Cargo.toml
```

On the existing VPS, the extracted compiler/Cargo can be used without installing
system packages:

```sh
export PATH=/tmp/cami-rust-tools/usr/bin:$PATH
export LD_LIBRARY_PATH=/tmp/cami-rust-tools/usr/lib/x86_64-linux-gnu
```

For named Python development, copy
[rust-tools.context.config.template.json](rust-tools.context.config.template.json)
to a local configuration outside the target repository. This template selects
`--profile context` and removes duplicate native read/grep/glob schemas while
retaining shell/patch/edit fallback. For the existing grouped lexical search API,
use [rust-tools.config.template.json](rust-tools.config.template.json) instead.
Replace both `/ABS/TARGET_REPO` occurrences and the absolute binary path. Start a private OpenCode instance so a
shared background service does not retain an earlier configuration:

```sh
cd /absolute/target/repository
OPENCODE_CONFIG=/absolute/private/rust-tools.json opencode run --standalone --agent rust_tools 'Your coding task'
```

The templates add MCP server `cami_code`. OpenCode prefixes its tool names with
`cami_code_`, for example `cami_code_code_context`. Native shell and edit remain
available for unsupported operations. This is a custom MCP tool set inside
OpenCode; it does not replace native tool code.
Use an isolated workspace with no grader, answers, sibling attempts, or unrelated
credentials available when measuring model performance. Workspace confinement of
this server does not confine OpenCode's other tools.

The original template is the **add-on** profile: native read/grep/glob remain
available alongside Rust tools. For an opt-in **code replacement** profile, use
[rust-tools.replacement.config.template.json](rust-tools.replacement.config.template.json)
instead. It removes the native `opencode.tool.read`, `opencode.tool.grep`, and
`opencode.tool.glob` plugins from the tool inventory, retaining native shell,
patch, edit, and other existing tools. These two older templates select the
compatibility API. The new context template selects a different Rust API; it
leaves literal usage search to shell and retains ordinary line/raw `code_read`.
These profiles target UTF-8 code, not native read's image/PDF/binary capabilities;
unsupported operations remain explicit errors and require an appropriate
fallback. Plugin exclusion must be checked against the installed OpenCode tool
registry before measuring this profile. Merely denying permissions would retain
the unused schemas in model requests.

The process entry point is:

```sh
/absolute/cami-code-tools --root /absolute/workspace --profile context
```

Omitting `--profile` selects `compatibility`; `--profile compatibility` is also
accepted. Compatibility and context list their three tools; working-set adds
`code_history`, and the opt-in fast profile lists only `code_get`. Unlisted tools
are also rejected when called directly.
The context profile does not expose a `view` selector: `code_read` preserves known
file ranges, and `code_context` retrieves named definitions. The compatibility
profile retains all existing explicit `view: "lines"` semantics unchanged.

Stdout is newline-delimited MCP JSON-RPC only. MCP initialization accepts
2024-11-05, 2025-03-26, and 2025-06-18; a newer requested version negotiates
2025-06-18. Oversized frames are rejected and drained before the next request.
Fatal tool errors return `isError: true`, never a successful empty search.

## Operations

Tool arguments below are the `arguments` object of an MCP `tools/call` request.
The tool result's text contains literal source windows followed by one metadata
footer, formatted as `[cami {...}]`. Source is not nested inside a JSON-escaped `text` string.
The footer retains counts, continuation, skipped-file diagnostics, or changed-file
names and publication limits. In the context profile, full file SHA-256 values
appear once per observed file in a page-local file table. Compatibility source
headers and successful edit receipts retain full hashes. Filename-only listings
omit them.
All schemas, wrappers, metadata, and continuation calls are model-visible and must
be charged in measurements.

### Fast acquisition profile

The opt-in [fast template](rust-tools.fast.config.template.json) selects
`--profile fast`. It exposes one MCP tool, `code_get`, and keeps native
shell/patch/edit for mutations, tests, advanced searches and unsupported work.
No `code_apply`, `code_history`, `code_context`, `code_find` or `code_read` tool is
listed or callable in this profile. A history archive is not required. With the
template's server name the tool appears as `cami_code_code_get` in OpenCode.

Start with a description of behavior. The model can choose concise concepts in
the repository's language even when the user speaks another language.

```json
{"intent":"how are blank rows folded and tested"}
```

`intent` accepts 1–4096 Unicode characters. It can take `paths`, `max_bytes` and
`cursor` but excludes nonempty `names` and `files`. The ranker uses lexical overlap
with current files, identifier pieces, modest inflection variants, Unicode
character pairs and term frequencies in scope. It suppresses common features.
It has no translator, synonym dictionary, external model or semantic index.
Paths in prose have no access authority. A missing match or a single candidate
cannot establish that a behavior has no other implementation.

The ranker considers up to eight files, 8192 Python definitions across them
and 8192 matching lines per file. It retains up to three contenders per file
and four primary results overall. It favors different files before additional
hits in the same file and gives a modest preference to implementation over
similarly ranked Python test names. Near ties, overlapping spans and the cutoff
of one third of the best raw score are evaluated on the original bounded pool.
A shortlisted record whose metadata cannot fit even alone increments
`fallbacks.metadata_budget` without using one of the four output slots.
The vocabulary holds at most 128 features. Input words longer than 128
characters and excess features contribute to the omission count.

Only if every shortlisted record lacks a renderable form can the tool retry
with renderable contenders previously excluded by score or overlap in that
same pool. It preserves the original `ambiguous` flag and exclusion reasons.
`get.intent.rescue` gives the reason, retry ambiguity, emitted count
(`candidates`), count left out of the retry (`filtered_candidates`) and retry
ranking exclusions (`fallbacks`). The top-level `filtered_candidates` counts
all scored candidates still excluded after the retry. These counts overlap.
Rescued results can have supporting references. Selection stays incomplete
and the retry cannot promote a pair or a navigation page.

Supported Python definitions share up to `min(10240, 2 * max_bytes / 3)` source
bytes. A definition that cannot fit has a marked window with its full line
span when available. Other languages and parse failures get exact physical
windows ranked by nearby terms. Starting with two lines on either side, the
window may grow by up to 18 lines each way toward blank-line boundaries
within a 2048-byte expansion limit. A window conveys no syntax guarantee.
An unrenderable line has an explicit omission marker.

After primary selection the tool can follow static Python references from
observed definitions. It uses path, hash, qualified name and physical span.
When implementation seeds are available, tests are sought as callers so that
their import and call-site evidence can accompany a test already selected.
Otherwise tests can seed the search. Supporting evidence follows the first
two primary units. It gets up to `min(4096, max_bytes / 3)` standalone bytes,
reserving half for reverse discovery. Allowances under 512 bytes skip this
step. The tool reports clipped or deferred support and unresolved bindings.
Test conventions and dynamic receiver candidates do not prove execution,
runtime bindings or exhaustive caller coverage.

A clear implementation and a complete directly linked test take priority
on the first page. When no such test is found, the tool can show the full
leading definition and up to three `deferred` pointers in primary order.
Each gives a role, JSON-quoted workspace-relative path and inclusive physical
lines. `test_hypothesis` reflects the name alone.

Pointers require a completed source scan, candidate traversal and reference
scan. Score, overlap, per-file and four-result limits may still exclude
known candidates. In that case `selection_complete` stays false. Ambiguity,
a weighted runner-up at or above 95% of the leader, a test blocked by page
or support budget, or clipped reference blocks keep ordinary pagination.
The weighted check considers even contenders discarded by the per-file cap.
It affects only navigation.

Pointers must strictly reduce displayed first-page bytes including the
footer and cursor. The tool keeps ordinary pagination for retained callers,
import bindings, links between primary candidates, or a candidate window
overlapping the leader. It checks the collected blocks before rendering.
Text inside a source body cannot identify a link.

Only one kind of retained support can accompany a pointer plan. The leader
may call a single helper in the same file, outside all primary spans, with
no binding blocks. The call site must start after the first line and lie
inside the leader. Its source can repeat on the next page. The first
alternative must contain more source bytes than this repeat and all
pointers combined. Multiple links or an unrecognized layout keep ordinary
pagination. There is no guarantee of savings across a whole session.

Follow the cursor for the remaining bodies, hashes and support in the usual
order. Only `deferred_results` counts collected units still available.
`filtered_candidates` counts excluded primary candidates. `references.omitted`
(also called `references.deferred`) counts excluded links. `references.clipped`
counts source blocks withheld by the support budget in retained links.
The cursor cannot expand these limits.

`get.intent` reports lexical ambiguity, scan and selection completeness,
candidate count, exclusions and bounded reference coverage. A common-only
description can be ambiguous. A completed eligible scan with no shared terms
returns `no_match`. Empty features and incomplete scans without usable results
return `unresolved`. Skipped binary, invalid UTF-8 and oversized files make
coverage incomplete and have bounded diagnostics. Narrow the scope or use
native shell when more coverage is needed.

For known files, request one or more exact reads. The range is inclusive
and one-based. A whole-file raw read pages on UTF-8 boundaries. An optional
`expected_sha256` guards against intervening edits.

```json
{"files":[{"path":"src/main.py","start_line":4,"end_line":12},{"path":"notes.txt","raw":true}]}
```

Known Python exports can also be requested through `names`, alone or with
`files`. The first chunk of each targeted range and resolved names are scheduled
by size before notices, optional named support and remaining reads. Named
support has a standalone limit of `min(2048, max_bytes / 6)`. Missing items
and deferred file indexes remain visible. Invalid ranges, path violations,
stale expectations and excessive rendering fail the request. The experimental
literal selector has been removed. The compatibility catalog is unchanged.

With only `paths`, the tool lists ignore-aware workspace-relative filenames
without opening file bodies. Use `{"paths":["."]}` for the workspace. Empty
scopes have an explicit empty record. Bare `{}` is invalid. File or directory
scopes apply to discovery and references. Hidden and ignored files are
excluded from discovery but can be read explicitly. Symlinks are excluded.
When the full listing fits one page and grouping saves at least a quarter
of its text bytes, runs of siblings can appear as JSON objects alongside
ordinary `path="…"` records. For example, `{"prefix":"lib/","names":["a","b"]}`
represents `lib/a` and `lib/b`. Concatenate the decoded strings verbatim.
Counts refer to files. Paginated listings always use full paths.
The limits are 32 normalized scope inputs, 32 file requests, eight names
and 20,000 discovered files. Existing parser, module and reference guards apply.

The default evidence text budget is 16,000 bytes, configurable from 512 to
131,072. The metadata footer and cursor are additional.
Each source page identifies files by full path and SHA-256. Body headers specify
half-open byte offsets, inclusive physical lines (zero for raw), file line
count, EOF and exact `body_bytes`. Display separators are outside the body.
`complete=file|definition|range|false` means a whole file, a supported syntax
definition, the stated span or explicitly withheld source. Overlapping ranges
from the same snapshot share one body on that page. A `source_in=B…` record
gives the original range and refers to a covering body, possibly later on
that page. A `union` body joins intersecting spans without adding gap bytes.
Every explicit request keeps its index. A self-contained page never relies
on previously returned source. A single-page footer omits redundant page
counts and keeps the null continuation.

Continue by repeating unchanged arguments with `cursor` set to the returned
continuation. The cursor binds position, arguments, rules, observation set,
ordering and exact collected evidence. Intent includes negative matches,
discovered paths and fingerprints of skipped files, using descriptor metadata
for oversized files. Listing binds filenames only. A stale cursor requires a
restart. A conflicting source observation fails acquisition. Pagination covers
only collected evidence. Unscanned files and filtered candidates require a
new request.

The 64 MiB scan allowance includes skipped binary and invalid UTF-8 bodies.
Reference discovery uses the remainder. Candidate rereads and reference
modules share 16 MiB. Explicit reads and loaded named modules also share
16 MiB per call. Revalidation rereads observed sources, so these allowances
do not bound total physical I/O. Direct rendering is charged incrementally
and capped at 32 MiB. The combined retained source plan is capped at 32 MiB.

This is an opt-in MCP acquisition permission, **not native Read permission or
instruction-loading equivalence**. OpenCode authorizes the namespaced MCP action
with resource `"*"`; the Rust tool then enforces its workspace/path/content
boundary. It does not evaluate native per-file `read` rules or automatically load
nested `AGENTS.md` instructions as the native Read implementation does. Do not
assume a native file deny/ask rule restricts an independently allowed MCP action.
The template's native shell/edit/patch permission flow remains unchanged. Follow
applicable repository instructions through the ordinary workflow; this tool does
not promise they have all been loaded. It injects no prompt context, promotes no
source into system instructions, and does not rewrite native history or cache.

Behavior and schema-size tests do not establish OpenCode speed, token savings or
matched repair quality. Charge schema, outputs, model requests, native mutation
and validation, and all continuation/fallback calls in paired measurements.

### Named Python context profile

Request source names without knowing the implementation file:

```json
{"names":["package.public_name","Client.send","parse_config"],"max_bytes":16000}
```

`code_context` takes 1–8 names, optional discovery `paths`, `max_bytes`, and
`cursor`. There is no view/regex/context selector. It returns exact complete Python seed definitions, including decorators and
async/method bodies, when they fit, followed by bounded supporting evidence.
Each target has its lexical qualname, physical byte/line span and
`definition_complete` marker. Its file ID resolves to a path and current full-file
SHA-256 in the same response. Known file/range reads use
`code_read`; literal usage search, file listing, other languages, and unsupported
bindings use native shell or the compatibility profile.

Bare names and `Class.method` search source declarations; they do not guess an
arbitrary package prefix or globally discover assignment aliases. Package-qualified
names follow ordered static local source bindings. Supported links are ordinary
module imports and unconditional `from ... import ... [as ...]` re-exports,
including relative imports. The response includes the exact binding statements
and each statement file's current hash. It never imports or executes target code.
`resolved_static` means a source route was found, **not** that runtime imports,
decorators, monkey patches, or arbitrary call side effects were verified.

Source roots are inferred only from the workspace root and an existing `src`
directory. File/package conflicts or multiple matching roots are reported as
`ambiguous`, without inventing `sys.path` order. Namespace directories can provide
local module paths. `paths` narrows discovery; imports outside that scope remain
unresolved. Custom build-system roots and installed/external packages are not
inferred. A dotted name beginning with a discovered module uses that exact module
route; otherwise only an exact lexical class/member name is considered. Suffix
matching never establishes a package binding.

Name-local rebinding is processed in source order. A later unconditional definition
or import supersedes an earlier uncertain binding. Unrelated conditional names or
module `__getattr__` do not invalidate an explicit export. Conditional writes,
star imports after a binding, and recognized namespace mutations are marked
ambiguous. Assignments, deletion, object attribute mutation, inherited methods,
cycles, parse errors and unsupported constructs remain explicitly unresolved;
this is a bounded source mapper rather than a Python interpreter or alias analysis.
A package getter alone cannot manufacture a missing static definition.

All names share call limits: 16 loaded modules, 16 unique binding links, 4 route
hops, 16 MiB of retained source and 64 MiB scanned for bare declarations. Discovery
is capped at 20,000 files. One parser is reused, each tree released after analysis,
and the module cache exists only during this call. The same Python parser limits
listed below apply. No whole-repository AST refresh or persistent graph is built.
Limits produce `deferred` or `candidate` outcomes, not a falsely unique answer.
`unresolved` and `ambiguous` include explicit reasons. Context is Python only.

All requested seeds are resolved before related discovery consumes any resources.
Seed records precede related records, including across continuation pages. Related
source never displaces a seed. Supporting evidence can contain:

- `local_call` and `header_call`: a simple call whose local source binding resolves;
  header calls use the enclosing declaration scope, not the new function's locals.
- `local_caller` and `test_reference`: found static source references to selected
  definitions. Test status follows the `test...` naming convention; collection by
  any particular test runner is not asserted.
- `shared_binding`: definitions reference the same unshadowed module data name
  through attribute expressions. This is only `source_name_only`, not proof of
  shared runtime state, mutation, object identity, or a dependency.
- `test_candidate`: a matching member spelling on a dynamic/local receiver. It is
  explicitly unresolved and must not be interpreted as a verified binding.

Every included relation has exact physical source anchors. Function parameters,
whole-function locals (including assignments after a use), enclosing closures,
class header shadowing, and typed variadics prevent false module-name links.
Header bindings that change later in the module, and nested runtime header scopes,
remain conservatively unresolved.
A class namespace affects method defaults/decorators, but is not a method closure.
`self` receivers are not unified across instances. Explicit global/nonlocal and
unsupported expression scopes remain unresolved. Type annotations and import
statements do not become shared-data hubs; data names with more than eight peer
owners are clipped. Found related units never promise complete semantic closure.

One call shares the existing module/import/scan limits plus 8192 reference visits,
256 found-candidate and 32 rendered-relation caps. Forward-call and shared-binding
discovery follows at most two hops from seeds. Reverse discovery then scans callers
and tests of selected targets and can add one further edge, forming a three-edge
path from a seed. All shared budgets still apply; this is not exhaustive closure.
Related evidence receives a global conservative allowance of
`min(4096, max_bytes / 3)` bytes across all pages. The charge includes standalone
file tables, metadata and source, plus an ID-size reserve; it can exceed the actual
combined page bytes after deduplication. Large secondary bodies are omitted before
small proof anchors. Clipping is explicit. Call and shared-name discovery precede
reverse/test discovery; a small budget can therefore leave test evidence deferred.
Reverse scanning parses only lexical candidate files on demand. It is not a global
alias graph: even `candidate_scan_complete=true` does **not** mean all callers or
tests exist in the response. `reverse_exhaustive` and `semantic_closure` are false.
The footer reports found/deferred/clipped counts and bounded reason categories.

A result unit is a seed record or an included relation record; `total`/`returned`
count those units. `context.requested_names` and `context.statuses` count every
requested seed, including unresolved ones. Continuation contains remaining units
in the fixed plan. Budget-deferred or unscanned potential relations are explicitly
reported separately, and are not an invented ordinary continuation. Narrow scope,
request another known name, or use ordinary source tools when more evidence is
needed. Null continuation never establishes a complete semantic graph.

Context-profile `code_context` and `code_read` share a compact renderer. File rows
such as `F0 path="src/module.py" sha256=...` occur once per file on each page.
`B0` source blocks carry half-open UTF-8 byte ranges, inclusive physical line
ranges, `body_bytes`, and completeness markers. Exactly `body_bytes` literal bytes
follow a block header; a display newline after a missing final newline is not
source. `source_in=B0` points to a full containing source block earlier in the
**same response**. IDs have no meaning in another page or request. Alias requests
and their provenance remain present while duplicate source bytes appear once.
Use the full path/hash from the table for ordinary read/edit arguments.

Oversized definition source is marked `definition_complete=false`,
`source_omitted=true`, and `reason=context_budget` or `related_budget`. This is a
display limit, not a partial edit. Expand with `code_read` and the reported
path/span/hash; no incompatible read cursor is invented. If even metadata exceeds
the budget, the call errors. Context-profile literal reads never omit source:
long lines require raw chunks or a larger budget. They cache observations only
within the call, revalidate before returning, and limit unique read input to
16 MiB per call; split larger batches. Compatibility reads retain their previous
format and limits.

Compact `code_read` (context and working-set profiles) treats a missing file or
missing parent directory as an item result: `read request=2 path="..."
status=not_found`. Other requested source remains usable. Request indexes are
zero-based positions in the original `files` array and identify every multi-file
source chunk, including later continuation pages. Single successful reads keep
their existing source format. An all-missing or single-missing request also
returns explicit item results; absence never implies an empty file or complete
source. Path traversal, outside-root paths, symlinks, invalid arguments/ranges,
non-regular/oversized/non-UTF-8 files, binary content, changed reads and stale
`expected_sha256` still fail the complete call with `isError: true`. An expected
hash for a missing file is stale. Compatibility reads retain fatal missing-file
behavior.

Missing-item records precede source, then explicit line targets precede unbounded
whole-file/raw requests; order is stable within each group. A line target has a
non-default `start_line` or finite `end_line`. In mixed batches, later chunks can
use the residual source-page budget after targets, so a large first whole file
does not crowd out later precise ranges. Literal source is never clipped or
discarded to achieve this order. A target larger than the page can still need
continuation; pagination does not promise every target fits together.

The compact footer's `read` object reports `missing_files`,
`deferred_missing_files` and original `deferred_requests` indexes, including
errors whose full metadata is on another page. Counts refer to requested entries,
not distinct paths. `total`/`returned` count source chunks and missing-item records;
`deferred_results` counts remaining records. Follow the ordinary continuation
with unchanged arguments to recover every deferred byte and error record. File
creation/removal, changes to any observed source, request changes and a changed
rendering plan invalidate the cursor. Present and missing paths are revalidated
before each response. This is a bounded observation, not an atomic snapshot.

Source-link hashes, the discovery file set and the exact ordered rendered plan
participate in cursor freshness. A changed binding file, renamed source, changed
parse/fallback plan, changed arguments or server rule invalidates the cursor.
The first hash observed for each file is retained. A conflicting repeated read
fails the call even if the file later returns to its original bytes. Observed
files are revalidated before returning; this remains a bounded observation, not
an atomic filesystem snapshot.

### Compatibility search and syntax views

Search several literal terms and return merged windows:

```json
{"queries":["parse_config","ConfigError"],"paths":["src","tests"],"context":3}
```

`code_find` performs line-based UTF-8 search. Queries are literal by default;
`regex: true` enables Rust regex syntax and `ignore_case: true` ignores case.
Query numbers in window headers refer to the one-based query list. Overlapping
or adjacent context windows in one file are merged. A matching file of at most
2048 UTF-8 bytes expands to its full source when that file plus headers fits
`max_bytes` and the extra source fits a per-call allowance of
`min(4096, max_bytes / 2)` bytes. This allowance covers the entire sorted result
set across continuation pages. Files that do not qualify retain their exact
matching context windows; no additional files are pulled in. This fixed rule is
independent of task names, query meaning, and programming language. Broad queries
retain the same page/result limits. Large merged windows are split at complete
lines for pagination. `paths` contains file/directory prefixes,
not globs. Prefixes and all read/apply paths may be workspace-relative
or absolute inside the pinned canonical workspace. An explicit workspace root,
`.` or an empty search prefix means the whole tree. Returned paths are always
workspace-relative. Parent traversal, outside-root absolute paths, and symlink
components are rejected. Empty or omitted `queries` lists matching files with their
byte lengths, without source or full hashes. Internal source hashing and cursor
freshness are unchanged, including same-size source edits. Read source when a
hash is needed for an edit precondition. The output is lexical evidence, not a
symbol/dependency analysis.

`code_find` defaults to `view: "auto"`. For Python files, matches in declaration
headers or decorators return the complete enclosing function, method, or class
when that exact physical source fits `max_bytes`. This works inside large files:
it is not limited to whole-small-file expansion. A `definition_complete=true`
result already includes the indicated body, decorators, and multiline signature.
Metadata gives its lexical `qualname` (for example `Container.method.inner`),
kind including async methods/functions, physical byte/line span, repository path,
and current full-file SHA-256. These are syntax facts, not runtime behavior or
resolved import/export identities.

Exact declaration-name query tokens rank first, other declaration matches second,
and uses or unsupported-language line matches last. A page stops at a priority
boundary even if byte budget remains, so incidental documentation/example uses
are not mixed into a declaration page. They are **still results**: `total` counts
all rendered results, `matched_lines` counts all physical matching lines, and
`deferred_results` counts results in lower priority groups. A continuation can
also contain more results at the same priority when byte/result limits apply.
Follow it when additional matches are needed. Ranking uses query identifiers and
syntax only; it has no task IDs or repository-specific symbol lists.

Set `view: "lines"` to retain the previous literal-window selection and disable
parsing/ranking. Set `view: "definition"` to expand enclosing Python definitions
for body matches as well. `code_read` defaults to `view: "lines"`; its explicit
`view: "definition"` selects the definition enclosing the requested range. In
this mode an omitted `end_line` selects the `start_line` point, rather than the
rest of the file. Ranges crossing definitions retain their requested literal
source with an explicit fallback reason. Raw reads require `view: "lines"`.

The first syntax adapter is **Python only**, using pinned tree-sitter Python
0.20.4 and runtime 0.20.10. Other languages retain literal source with
`reason=unsupported_language`. Invalid syntax, parse timeout/size/structure limits,
unknown enclosing definitions, and definitions larger than the requested budget
also return explicitly marked line context, without claiming a complete body.
The full definition span remains available when known; use normal line/raw reads
to inspect more source. New Python grammar features unsupported by this pinned
grammar can trigger the same honest parse-error fallback.

Parsing is lazy and only visits matched files or explicit syntax reads. One parser
is reused during the call, each tree is released before the next file, and no
whole-repository AST cache or graph is built. Parsing has a 1 MiB file limit,
250 ms parser timeout, 100,000 visited-node and 4096-definition limits, and bounded
nesting/name lengths. Search retains its 4 MiB raw-file limit and adds explicit
100,000 matching-line-per-file and 64 MiB rendered-plan limits to bound memory.
Continuation identity includes the **actual ordered render plan** (spans,
priorities, fallback status and source text), so a timeout followed by a successful
parse on unchanged bytes rejects an old offset instead of silently skipping
results. Use `view: "lines"` for deterministic fallback pagination on a busy host.
The compatibility search performs no import following. The separate context
profile follows bounded source bindings as described above. Neither profile
injects source automatically or executes target code. Later language adapters can
supply the same span model.

Discovery follows repository `.gitignore`, `.git/info/exclude`, and `.ignore`
files with hidden files excluded. It disables parent-directory and global Git
ignore configuration for reproducibility. It never follows symlinks or visits
`.git`. Non-UTF-8/NUL-containing and oversized files are skipped explicitly:
`skipped_count` counts them and `skipped_first_10` contains bounded diagnostics.
Enumeration or file-access failures otherwise fail the call. Limits are 20,000
files, 64 MiB of scanned UTF-8 source, and 20,000 rendered windows per call;
exceeding a limit asks the caller to narrow the search rather than silently
returning a partial success.

Read several inclusive one-based ranges:

```json
{"files":[{"path":"src/config.py","start_line":20,"end_line":80},{"path":"tests/test_config.py"}]}
```

`code_read` defaults to the whole file and can explicitly read ignored/hidden
paths. Every source window has a current full-file SHA-256 and compact
`complete_file`, `eof`, and `file_lines` header fields. `complete_file=true` means
the entire file is present in that window, so rereading it is unnecessary unless
it has changed. `eof=true` means the window reaches the last physical source byte;
a tail window can reach EOF without being a complete file. Empty source has zero
physical lines. Raw chunks use the same markers. Set `expected_sha256` on a
read when expanding a previous observation; stale content produces an error.
For very long lines or exact byte reconstruction, use `raw: true` without line
bounds. Raw chunks have half-open UTF-8 byte offsets and never split a code point.
Source windows preserve physical bytes, CRLF, and indentation. The line window
header gives the source byte count and `final_newline`; a missing final newline
gets a display separator after those source bytes. Raw chunk byte offsets exclude
its header and the footer separator; source bytes themselves are unchanged.
There is no inferred outline or source summary.

Both read and search accept `max_bytes` (512–131072; default 16000). This bounds
the source-window body, including its window headers, before the metadata footer
and MCP transport encoding; it is not a bound on provider tokens, footer size, or
the complete MCP envelope. Search also accepts `max_results` (1–200; default 20). A non-null `continuation` means more
results remain. Repeat the same arguments with `cursor` set to that string;
changing other arguments requires a fresh call. Cursor identity also includes the
server version, context rule version/thresholds, and rendering reservations, so a
cursor cannot silently acquire new completeness semantics after an upgrade.
Continuations re-read inputs and
reject a changed source snapshot instead of skipping or duplicating results.
No prior successful delivery permits source omission. A line larger than the
budget explicitly requests raw mode or a larger budget. Multi-file reads are
bounded observations, not an atomic filesystem snapshot.

Apply exact edits to existing files:

```json
{"files":[{"path":"src/config.py","expected_sha256":"FULL_CURRENT_SHA256","replacements":[{"old":"timeout = 5","new":"timeout = 10"}]}]}
```

Each `old` must be nonempty and occur exactly once in the original file.
Overlapping replacements, duplicate file paths, hard-linked files, stale hashes,
and unsupported/binary files are rejected. All replacements refer to the
original bytes, so their order does not affect interpretation. Use native editing
for new/empty files, deletion, or moves. `code_apply` defaults to a compact receipt: status, per-file fresh SHA-256,
file size, exact final-file half-open byte ranges, and actual replacement/byte
counts. It does not echo the old/new text already supplied in the arguments.
`replacements` counts validated requests; `changed_replacements` excludes no-ops
and files whose replacements cancel into an identical final file. Removed/inserted
byte counts and changed ranges also exclude those unchanged final files. Identical final files are not
republished and report `changed: false`. A wholly unchanged batch returns
`status: "unchanged"`.

Each `current_byte_ranges` pair `[start, end]` refers to UTF-8 bytes in the final
file after **all** replacements. A deletion has an empty range `[anchor, anchor]`;
this is an insertion-point anchor, not a nonexistent source line. Adjacent
deletions can share an anchor. Ranges correspond to changed replacements and do
not claim that bytes from an earlier version still occupy the same position.

Set optional `preview_bytes` (0–16384, default 0) to request surrounding current
source. Overlapping/adjacent preview windows are merged per file, with one shared
byte budget for the batch. `preview.complete: false` and `omitted_windows` mean
that some **display windows** did not fit; all reported edits still succeeded.
No preview continuation is invented: expand with `code_read` and the fresh hash.
All receipt data and optional previews are computed and checked against a 64 KiB
model-visible receipt limit before publication. Exceeding it rejects the batch
before changing targets.

## Filesystem and publication guarantees

This server is Linux-specific. It anchors a descriptor to the canonical workspace
root and opens each path component with `openat` and `O_NOFOLLOW`. Absolute paths outside the pinned root,
parent traversal, symlink components, `.git` paths, nonregular files, and files
larger than 4 MiB are rejected. Path reads check descriptor metadata and reopen
the current path to detect replacement during a read. Replacing the workspace
root requires restarting the server. There is no persistent source cache: edits,
renames, and deletion through native shell/editor tools are observed on the next
call. Read hashes certify the returned bytes, not program behavior.

Editing validates **all** originals and replacements, writes/fsyncs temporary
files in their respective parent directories, revalidates every original, then
publishes each file by atomic rename and fsyncs its directory. Ordinary rwx mode
bits are retained. The replacing inode belongs to the service user; ownership,
ACLs, extended attributes, and special mode bits are not preserved. Hard-linked
files are rejected to avoid silently breaking aliases.

Use a single writer and quiescent external editors during an edit. Revalidation
is optimistic; there is a race between the last check and rename. This is **not a
multi-file atomic or crash-recoverable transaction**. A publication/fsync failure
returns an error listing previously published files and the current file that
may also have changed. Reread these paths before deciding what to retry. The
server does not roll back over possible external edits. Unpublished temporary
files are removed on normal error/drop; a killed process can leave
`.cami-code-tools-PID-N` files. Inspect them before manual cleanup.

## Opt-in recoverable working set (v0.8)

The `working-set` profile adds read-only `code_history` to the context catalog.
It is an optional **lossy retention policy**, not lossless deduplication: old
successful tool exchanges can leave the outgoing model context, while an exact
archived record and an explicit recovery receipt remain available. No repository
map or model-written summary is injected. Raw OpenCode session history is never
rewritten. No-op callbacks leave the incoming JS array untouched; projections
replace only validated selected groups and preserve all other object references,
including typed attachments. Non-JSON selected groups remain protected.
The supported producer's Effect Schema `LLM.Message` envelope contributes its
own enumerable protocol fields. Known undefined envelope and part optionals
are absent from the serialized record. Custom serializers, hidden own fields,
own accessors, and typed classes inside arguments or results prevent replacement.
This policy has no measured efficacy claim.

Start from `rust-tools.working-set.config.template.json`, replace absolute paths,
and export these variables in the process that launches OpenCode:

```sh
export CAMI_RETENTION_BINARY=/ABS/CAMI/rust/code-tools/target/release/cami-code-tools
export CAMI_RETENTION_ROOT=/ABS/TARGET_REPO
export CAMI_RETENTION_ARCHIVE=/ABS/PRIVATE_CAMI_HISTORY
opencode
```

The model-visible history schema carries a keyed archive namespace fingerprint.
The plugin requires it to match the companion's canonical store/key/workspace
before projecting anything; mismatched stores or missing schema identity abstain.

The archive must be outside the workspace, owned by the service user, with mode
0700 and no symlink path components. The MCP server and plugin must use the same
binary, canonical workspace root and archive directory. `cami_code` is the
configured server name; changing it also requires setting
`CAMI_RETENTION_TOOL_PREFIX` (default `cami_code_`). The supplied profile keeps
native shell/edit/patch fallback. Its explicit history permission is an ordinary
user-configurable permission; the plugin never grants or changes permissions.
Admission requires pinned OpenCode 2.2.5, stock builtin-origin plugins, this exact
local plugin path, and optionally audited local adapters. The supported loader
inventory is checked before any permission probe and again before projection.
Unknown external plugins, package or SDK sources, changed versions, failed
plugins, and a different local source path produce a no-op. Plugin IDs alone do
not establish trust.

To admit a local adapter, set `CAMI_RETENTION_TRUST_MANIFEST` to a canonical
absolute JSON file path. Audit its complete executable code closure first.
The operator must attest that its permission hooks preserve session, agent,
action, resources, and tool source identity. Hooks must propagate the probe's
exception. Adapters without permission hooks satisfy this contract. For a local
directory package, include `package.json` and use a string `exports` entry.
For example:

```json
{
  "version": 1,
  "adapters": [{
    "source": "/ABS/AUDITED_ADAPTER",
    "entry": "/ABS/AUDITED_ADAPTER/index.js",
    "files": [
      {"path": "/ABS/AUDITED_ADAPTER/index.js", "sha256": "<64 lowercase hex characters>"},
      {"path": "/ABS/AUDITED_ADAPTER/package.json", "sha256": "<64 lowercase hex characters>"}
    ],
    "contract": "identity-preserving-permissions/1",
    "closure_complete": true,
    "operator_attestation": "Reviewed complete static code closure and permission contract."
  }]
}
```

Replace the example paths and hashes with audited values. List every executable
dependency. Missing, changed, noncanonical, or symlinked files disable retention.
Inventory additions, removals, and unused manifest entries also disable it.
The manifest permits at most 32 adapters, 128 files, and 8 MiB total content.
This mechanism assumes trusted static code and an honest operator attestation.
It does not sandbox hostile plugins or prove closure completeness. Keep audited
files immutable for the process lifetime. No permission override is installed.

Before each projection the plugin checks the current outgoing history catalog
and observes the effective permission for each exact archived reference through
a temporary, last registered `permission.evaluate` hook. In the admitted
configuration, this observer aborts only its source-nonce-correlated
`permission.assert` request before a prompt can be created; only
an observed `allow` permits projection. Deny, ask, unknown conversion, missing
recovery tool, changed context, disposal failure or archive errors keep the
incoming messages intact. This is a check of the **current** policy, not a promise
that later permission/configuration changes cannot make recall fail. A failed
recall disables projection on the next request, where the original raw context
is still available.

The deterministic budget is 16 KiB of serialized eligible old exchanges plus
replacement receipts. Oldest eligible exchanges are archived first; recent ones
remain while the budget permits. User/synthetic messages, final answers, active
turns, errors, incomplete calls, mixed reasoning/text/tool messages and unknown
provider formats remain verbatim and can exceed this budget. Only whole pure,
completed, successful call/result groups with exact IDs, names, arguments and
text results matching the raw producer conversion are eligible. Native shell
requires recorded exit 0. No result-header parsing, source-code regex, alias
merging, redaction reversal or current-file inference is involved.

Boundaries come from supported session/context/event APIs, genuine raw user
messages and correlated durable execution-success/idle records. Normal serial
turns are supported. Any observed compaction, interrupted/failed execution,
conflicting notification, missing old fence, bounded event-buffer overflow,
unknown raw shape or ambiguous ordering abstains. Restarting the plugin loses
its event fences and therefore usually abstains for existing sessions. This is
conservative and does not infer a benchmark turn number or a TUI-only signal.

Each receipt identifies the original user turn, assistant/call IDs and argument
hashes. `code_history({"ref":"<opaque reference>"})` returns a canonical JSON
record containing the original raw assistant and normalized outgoing exchange,
including original mutation arguments and results. The historical string values
preserve Unicode, CRLF and partial-source boundaries exactly. It does not execute
an old patch, return fresh source or promote partial ranges to a whole file.
Use optional `max_bytes` (512–131072) and repeat `ref` with the returned `cursor`
until continuation is null. A fresh `code_read` is a separate action. Historical
source can be stale after dirty edits; the archived version remains unchanged.
OpenCode can truncate a large tool response independently of `max_bytes`.
Use the default 16000-byte pages and follow continuation rather than requesting
an oversized single response.

Records are fsynced, published without replacement and read back before a
receipt is exposed. Root/key/record integrity is checked again for projection
and recall. Quotas are 256 MiB, 4096 records and 8 MiB per record; the service
never evicts advertised handles. Quota/corruption failures preserve raw context.
Keep the archive and key together for the session lifetime; cleanup is an
explicit operation after closing sessions. Permission or filesystem changes
between a check and a later recall remain possible; raw history is the fallback.
An archive reference is an unguessable bearer capability bound to the workspace
and stored session ID. MCP does not authenticate a caller session ID: possession
of the reference grants access to that record within this private archive. There
is no model-facing archive listing. Published sanitized exports are not an exact
recovery store and must not replace this private archive.

The plugin appends metadata-only audit records to `archive/audit.jsonl` (override
with `CAMI_RETENTION_AUDIT`). Audit writing must succeed before projection. It
records policy/budget, projected counts and context hashes, not source bodies.
All setup, archive I/O, receipts, extra schema/context tokens, recovery calls,
retries and later re-reads belong in workflow costs. Cold and natural multi-turn
measurements answer different questions; this implementation alone proves no
speedup or quality equivalence.

## Verification and measurement

The focused Rust tests cover live dirty edits and rename, ignore rules, traversal
and symlink replacement, stale all-file validation, exact batched edits,
ambiguous/overlapping old text, complete continuation and stale cursors, Unicode
raw chunks, partial per-file publication and temporary cleanup, MCP lifecycle,
in-root absolute paths, normalized duplicate edit paths, plain source rendering,
complete small-file expansion, the global expansion allowance across pages,
large-file fallback, exact EOF markers, upgrade-invalidated cursors, compact edit
receipts, final-byte ranges after multiline/Unicode/deletion changes, no-op
counts, optional merged/omitted previews, hash-free listing freshness, Python
decorator/async/nested/method spans, large-file definition expansion, ranked
continuation, syntax/size fallbacks, render-plan cursor invalidation, and real
process framing/oversize recovery. Context checks also cover package re-exports,
module aliases, class scopes, ordered uncertainty, root ambiguity, global budgets,
source-link freshness, partial source, replaced-root discovery and the actual
context MCP catalog/read fallback. Bundle checks additionally cover lexical
shadowing/default/class-header scopes, annotated variadics, dynamic test
candidates, source-name peers, seeds-first clipping, grouped hashes and alias
source deduplication, reverse budget missingness, mixed-readset rejection and
compact CRLF/Unicode raw reconstruction. Compact batch checks also cover indexed
missing-item recovery, deferred errors, target/whole-file budget sharing, exact
continuation reconstruction, duplicate requests, missing-state cursor freshness,
fatal security/content/hash failures and process-level footer visibility.
These checks do not establish
performance, model repair quality, or a provider billing result.

The separate paired OpenCode harness measures fresh baseline and Rust sessions,
retains failures, checks the resulting files independently, and charges setup,
model requests, all observed usage components, native fallback, and tool output.
A microbenchmark or a reduction in source bytes alone cannot establish the 2×
workflow target.

The offline retention proof runner is
`scripts/rust_tools_benchmark/prove_retention.py`. It requires the controller's
frozen task-environment adapter and trust manifest under
`runs/rust-tools-retention-episode-20261210-v1/frozen/`. Run it with an unused
output directory:

```sh
python3 scripts/rust_tools_benchmark/prove_retention.py --output /ABS/UNUSED_PROOF_DIRECTORY
```

The saved `runs/rust-tools-retention-product-proof-20261209-v1/attempt-14/result.json`
passes two ordinary turns, actual projection and exact MCP recall after a live
source change, immutable raw history, and the audited common shell adapter.
The receipt binds the Requests image, OpenCode and Rust binaries, plugin code,
and common adapter hashes. It uses four authored provider requests, no real model
calls, no real credentials, and no external network. Earlier failed attempts
remain available. This proof does not exercise compaction or interrupt races,
measure quality, or establish the 2× workflow target.
