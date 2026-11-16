# Request-local source projection

## Problem

CAMI already selects useful functions, dependency windows, tests, and config through a persistent incremental Python index. Its existing `retrieve` interface also owns an epoch-level `seen`/pending/ACK protocol. That protocol cannot establish what remains after OpenCode compaction. The new native context hook provides the actual provider-neutral messages immediately before request construction, so this opt-in integration should derive source retention from that request. Native tool catalogs and tool identity must survive untouched.

## Usage (caller's view)

Ordinary shared service installation registers one default-pass-through plugin. A private activation record authorizes one session and binds its workspace, task epoch, selector installation, cache directory, model, and mode. Starting a new task creates a new activation identity. Benchmark installations may supply a fixed private profile without modifying the global service.

```javascript
export default {
  id: 'cami.context',
  async setup(api) {
    const project = createContextProjector(readPrivateProfiles());
    await api.session.hook('context', async event => {
      // Model/session validation, child process execution, and audit live here.
      const result = await project(event);
      if (result.kind === 'replace') event.messages = result.messages;
    });
  },
};
```

```javascript
// Private benchmark: same native tools, provider, model, and settings in every arm.
const project = createContextProjector(fixedProfile({
  identity: privateRunIdentity,
  mode: 'selective-working-set',
  incrementalParse: true,
}));
const result = await project(capturedNativeEvent);
// Record result.audit outside model context; consume only result.messages on wire.
```

```python
# New selector entry point: no delivery bits, pending packets, or ACK mutation.
selection = select_source(workspace, task, cache_dir, budget=1800,
                          incremental=True)
# Includes exact source spans plus rendered full text and snapshot identity.
# Existing legacy retrieve/acknowledge callers remain unchanged.
```

## Shape

Choose sketch A in `shape.md`: one provider-neutral projector with a thin native adapter, one pure request-local projection algorithm, and a stateless selection entry point over the existing Python ranking/index core. Its public surface is one factory and one awaited operation. It hides activation validation, trusted source decoding, subprocess lifetime, projection, and audit; callers never coordinate a source receipt protocol. Native and provider wire types stay private to the adapter, per boundary-discipline.

Coverage is a local map keyed by exact normalized workspace-relative path and one-based line number, then exact source bytes. It is rebuilt from retained complete source spans in the assembled request. An origin is either an exact recognized native Read result or a complete trusted selector block. Generated references, source-like user prose, shell output, and unrecognized formats cannot become origins. Each omission points to an origin interval that remains complete in the final output, per single-source-of-truth and model-the-domain. The planner decides which origins to keep before materializing replacements, so it never depends on a copy it subsequently removes.

The immutable initial selection is source-only cached data, not proof of delivery. Each callback verifies or inserts its complete representation into the current message array before computing native-read coverage. Its capture identity explicitly denotes historical baseline source. The selector then inspects the current workspace, and fresh selected text is appended after history when the current request lacks those exact spans. Freshness is never attached retroactively to baseline text. Cache/state isolation is by activation, workspace, session, and task epoch; each callback has its own coverage map, per separate-before-serializing-shared-state.

## Synthesis decision

This runner selects A. B is a genuine boundary alternative, not an extension to ship beside A. It can reproduce the same evidence rule at one provider endpoint, but must reconstruct tool/source identity after provider conversion and own encodings, instructions, and provider-specific request fields. A has more capability behind a smaller interface because OpenCode already supplies the neutral structure and awaits the hook. Final cross-runner synthesis belongs to the orchestrator.

## Tradeoffs accepted

- We accept retaining duplicates whenever provenance or formatting is uncertain in exchange for preserving task text and unfamiliar tools.
- We accept repeating the cached baseline after compaction in exchange for a stable initial source prefix and an actual in-request anchor.
- We accept per-request workspace selection and local scanning in exchange for correctness without persistent delivery state; incremental module parsing remains an independent ablation.
- We accept not optimizing tiny or highly fragmented repetitions in exchange for positive savings after reference overhead.
- We accept an initially pinned native Read grammar and a source-only recognition cache in exchange for a small auditable parser. Cache misses lose optimization, never source text.

## Alternatives considered

Sketch B rewrites serialized provider JSON in `model.request`/`http.request`. Its adapter hides transport details only for a pinned provider and exposes a provider matrix and serialization policy to installation and tests; it loses to the native hook's smaller installation surface. An ACK ledger is also rejected: it exposes lifecycle coordination yet cannot prove retained context after compaction. A new source-query MCP tool is rejected because it changes the native tool catalog and requires model-directed routing.

## Open questions and risks

- Does the free native recorder prove every supported text span survives the final serializer without truncation, including `options.truncation='disabled'`, before enabling actual omissions?
- Does the isolated real endpoint accept that truncation option while retaining tool catalogs and request instructions exactly?
- What bounded selector latency and byte limit fit the existing session budget, and do error/timeout counts remain visible separately from successful CAMI retrievals?

These are implementation evidence gates with conservative pass-through fallbacks; no user decision is required to draft or test the opt-in implementation.

## Next implementation step

Build the free native hook-to-recorder control with an inserted full selector block and one pinned native Read result, then prove source, instructions, call IDs, tool catalog, and truncation behavior before implementing omissions.
