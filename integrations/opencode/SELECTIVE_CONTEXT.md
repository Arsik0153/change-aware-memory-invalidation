# Run with source-only selective context

Install this branch and select the opt-in mode:

```sh
cami task --mode selective --workspace /path/project \
  --memory-root /path/private-memory --task-file /path/task.txt \
  --context-file /path/context.json --grade-json '["python", "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"]'
```

`legacy` remains the default; `v2` remains available. Selective mode uses a separate
`task-selective/SHA256(resolved-workspace-path)` directory. It never looks up,
receives hints from, or trains solution memory, including when a controlled caller
supplies complete usage. Source snapshots, actual task prompts, results and usage
use the existing durable task journal and fixed grading contract.

The initial source packet has a maximum of 1800 `o200k_base` tokens, including its
header. This is a pinned proxy tokenizer, not a claim that the provider uses the
same tokenizer. Paths and exact symbol mentions receive higher scores. A strong
single candidate or explicit path returns source; a small candidate set returns a
local packet; an ambiguous query returns a short map; a weak query returns a miss.
Quoted identifiers receive priority over incidental prose. Test definitions enter
primary ranking when their path is explicitly requested; otherwise they use the
test reserve. Short names require explicit symbol syntax for an exact-name bonus.
An explicitly requested file is included in full when it fits the source budget, including imports, constants and decorators. Native tools can read any omitted source. Search candidates currently use the
Python index; explicit captured paths can return other text files. Natural-language
retrieval across TypeScript symbols is not implemented.

Source intervals do not overlap within a packet. Source receives at most 70% of
the budget, relevant tests/configuration can use at most 20%, and source neighbors
can use the remainder. Static neighbors include resolved callers and callees.
Where dynamic calls cannot be resolved, one sibling within 20 physical lines can
provide positional context, explicitly labeled `adjacent source`. This is a
location heuristic rather than a dependency claim. An oversized definition becomes a query-centered partial
window. A map is a discovery aid; it does not include candidate implementations.
The `.audit.json` sidecar stores the full snapshot identity, ranking, file/fragment
hashes, emitted intervals, session epoch and token count. These details do not
inflate the model's initial packet.

The existing verified generation store handles capture, worktree identity,
publication and exact-snapshot reuse. On a new snapshot, selective mode reuses
serialized unchanged Python modules, reparses changed modules, and recomputes the
whole static graph so that cross-file imports cannot keep stale edges. Cache keys
include blob identity, path, module name, interpreter, index version and analyzer
fingerprint. Invalid cached modules are reparsed. This does not incrementally
analyze TypeScript or eliminate repository capture and global graph construction.

## Native request composition

The `native` mode registers source context for one OpenCode session. Install this
wheel into the interpreter used by the plugin and add the absolute installed
`cami/opencode/context_plugin` directory to the OpenCode `plugins` array. Start
that server with `CAMI_CONTEXT_PROFILES=/path/private-profiles` and
`CAMI_CONTEXT_PYTHON=/absolute/path/to/installed/python`. This branch does not
change the running user's global server configuration.

```sh
cami task --mode native --native-profiles /path/private-profiles \
  --workspace /path/project --memory-root /path/private-memory \
  --task-file /path/task.txt --context-file /path/context.json \
  --grade-json '["python", "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"]'
```

The supported native ABI is pinned OpenCode 2.2.5, binary SHA256
`8d060e1d2fbb9bb44cf09ae6ed1f3f6a7cff070b5227e2f90970132b23a92050`,
with `openai/gpt-6.1-sol#high`. Unregistered sessions pass through unchanged.
Native state uses a separate `task-native` namespace. The runner verifies the
active plugin and session binding before publishing a private per-session
activation, then admits the original task without a second source-packet path.
It requires complete, contiguous hook audits for every observed assistant request
before reporting execution success. The CLI registers the combined `incremental`
profile. Direct native integrations can set the registration's `mode` to `plain`,
`initial`, `working-set` or `incremental`; the isolated ablation uses these same
four profiles.

The awaited `context` hook sees the actual retained outgoing messages after
compaction. It reinserts the initial source packet, selects fresh current source,
and derives coverage from full matching physical lines in that same request.
It emits changed selected lines or falls back to the full current packet. A
strictly parsed native Read can become a reference only when an earlier full
copy survives in that request and both bytes and proxy tokens decrease. Native
call/result identities and unfamiliar formats remain intact. No acknowledgement
or earlier dispatch authorizes omission. Compaction naturally removes missing
witnesses, so source is inserted again. CRLF native reads conservatively pass
through. Source records use physical lines, including Unicode inside literals.

Initial source selection is cached per activation, never model answers, patches
or reasoning. The incremental profile reuses unchanged parsed modules. Each
request still captures current input and rebuilds the static graph when needed.
With an absolute `CAMI_CONTEXT_PYTHON`, the built-in bridge can reuse up to eight
completed token-count batches per plugin instance. Each fresh selection must
identify the same pinned `tiktoken==0.12.0` / `o200k_base` runtime. Entries store
only numeric counts and a digest of the exact ordered JSON request, profile
identity, activation and runtime. Injected bridges and older installations without
runtime metadata count each time. Every projection still verifies witnesses,
coverage, bytes and token savings against the current request.

Selection, tokenization or audit failures preserve the original native messages
and record `failed-open`; they are operational failures in evaluation. Registered
profiles use the admitted Codex endpoint's default context-limit errors. Its OAuth
endpoint rejects the public API's `truncation` parameter; explicit automatic
truncation disables projection. Endpoint admission includes a deliberately
oversized request, separately from ordinary task measurements. This is evidence
for the pinned serving surface, not a guarantee for other or future backends.
Native checks and their outputs remain ordinary
history; the plugin does not treat historical test success as current success.

Remove the session's JSON file from the private profile directory to disable
future injection. Original persisted tool results remain full. To start a new
task in the same session, publish a new activation and task rather than reusing
the initial selection. The task CLI creates a fresh session each time.

## Explicit receipt API for other adapters

The initial task runner always starts a fresh epoch because every ordinary task
creates a new OpenCode session. It never assumes that a previous task's code is
still available to the model. An adapter controlling a continuing conversation can
use the explicit context API:

```python
from cami.opencode.selective_context import prepare, acknowledge

packet = prepare(workspace, task, state, output, epoch="conversation-42-epoch-1")
# Deliver packet, then read output + '.audit.json' to obtain packet_id.
acknowledge(state, workspace, "conversation-42-epoch-1", packet_id)
```

A later retrieval with that epoch emits a short retained marker for an identical
fragment. Changed fragments are sent in full with current physical line numbers.
No acknowledgement means the original fragment is sent again. This handles lost
responses without silently withholding source. Different epochs have independent
receipts; a state directory is bound to one workspace. State updates use an
exclusive lock and durable atomic publication.

Use a new epoch after conversation compaction, history truncation or a model
session change, unless the adapter knows exactly which fragments survived. The
adapter must not acknowledge a receipt until it has delivered the text. In a
runtime with automatic compaction, it must also guarantee retention through the
next provider request; a context snapshot alone is insufficient. Otherwise use a
fresh epoch and retransmit. The
HTTP context snapshots alone do not provide an atomic composition barrier. The
native plugin above uses the awaited request hook instead of this receipt API.

The source API is also available directly:

```sh
printf '%s' 'src/example.py:parse' | python -m cami.opencode.selective_context get \
  --workspace /path/project --state /path/private-context \
  --epoch conversation-42-epoch-1 --output /path/packet.txt
python -m cami.opencode.selective_context ack --workspace /path/project \
  --state /path/private-context --epoch conversation-42-epoch-1 --packet-id SHA256
python -m cami.opencode.selective_context reset --workspace /path/project \
  --state /path/private-context --epoch conversation-42-epoch-2
```

`record_check` accepts a real verification result and its captured versions.
Retrieval exposes it in the audit only when the entire captured input version map
still matches. It does not run checks or turn a caller's assertion into a quality
certificate. Static relations remain incomplete; retaining context is not proof
that a task can be solved from the packet alone.

## Roll back

Choose `--mode legacy` to use the previous launch path, or `--mode v2` for the v2
pipeline. Separate selective state remains available on disk. Restore target
project edits separately after reviewing the journal's before/solution inventories.
