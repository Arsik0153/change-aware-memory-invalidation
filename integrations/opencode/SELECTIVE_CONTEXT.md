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
Native tools can read any omitted source. Search candidates currently use the
Python index; explicit captured paths can return other text files. Natural-language
retrieval across TypeScript symbols is not implemented.

Source intervals do not overlap within a packet. Source receives at most 70% of
the budget, relevant tests/configuration can use the next 20%, and static neighbors
can use the remainder. An oversized definition becomes a query-centered partial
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

## Retain acknowledged context within a conversation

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
adapter must not acknowledge a receipt until it has delivered the text. The
ordinary OpenCode adapter does not expose a proven compaction callback, so automatic
suppression across its native tool reads is deliberately not enabled.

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
