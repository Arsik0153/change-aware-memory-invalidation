# Two structural sketches

## A. Native message projection (recommended)

Public interface, pseudocode; all bodies are intentionally unimplemented:

```text
createContextProjector(privateProfiles: ProfileSource) -> async project(rawEvent) -> Projection

Projection = PassThrough(reason, audit)
           | Replace(messages, audit)
```

The boundary accepts the native event only inside the adapter. It returns the original message objects on every conservative fallback. No export offers callers a separate select/ack/refresh/dedup sequence.

Private domain types and signatures:

```text
ActivationIdentity = (sessionId, taskEpoch, canonicalWorkspace, stateRoot, modelIdentity)
Mode = Plain | SelectiveInitial | SelectiveWorkingSet
Profile = (ActivationIdentity, mode, incrementalParse, pinnedSelector, budget)

SourceLine = (oneBasedNumber, exactUtf8Bytes)
SourceSpan = (workspaceRelativePath, firstLine, nonempty SourceLine[])
Selection = (captureIdentity, fullBlocks: TrustedSourceBlock[], diagnostics)
TrustedSourceBlock = (exactRenderedText, sourceSpans)
FullOrigin = (messageSlot, contentSlot, sourceSpan, exactTextSlices)
RetainedOrigin = FullOrigin chosen to remain whole in the final output
Coverage = Map<(path, lineNumber), List<(exactBytes, RetainedOrigin)>>
Removal = (candidateTextSlice, nonempty RetainedOriginSlices)
ProjectionPlan = (retainedOrigins, replacements, untouchedMessageSlots)
Audit = (activation, input/outputHashes, selection/captureHashes,
         originsAndRemovalIntervals, failures, sizes, timings)

// Source contracts are private; unknown formats never produce a FullOrigin.
decodeKnownRead(toolResult, knownNativeReadIdentity) -> FullOrigin[] | Unknown
recognizeTrustedBlock(text, sourceOnlyCache) -> FullOrigin[] | Unknown
planProjection(assembledMessages, trustedBlocks) -> ProjectionPlan
materialize(assembledMessages, checkedPlan) -> messages

// Python owns graph/source invariants; stdin/stdout use a bounded versioned JSON schema.
select_source(workspace, task, cache_dir, budget, incremental) -> Selection
```

Module map:

```text
integrations/opencode/context_plugin.js
  Owns native SDK hook, profile validation, exact native Read adapter,
  safe selector subprocess call, source-only packet cache, audit sink.
  Invokes the one pure projector; owns no provider HTTP knowledge.

integrations/opencode/context_projection.js
  Owns interval coverage, anchor selection, compact reference rendering,
  cost rule, final-plan validation. No I/O or long-lived state.

integrations/opencode/selective_context.py
  Adds select_source over extracted existing ranking/rendering logic.
  Owns snapshot capture, selection, graph and incremental parse cache.
  Existing retrieve/acknowledge retain legacy behavior for legacy callers.
```

The selector remains one authority for source bytes and graph selection; extracting its full-selection calculation avoids duplicating ranking in JavaScript. The plugin invokes `python -I` against a pinned installed entry point with JSON on stdin using an argv array and an explicit environment. No shell string or imported workspace Python code. Do not claim the current task-text CLI already has this JSON interface: it is new adapter work.

Request algorithm, pseudocode:

```text
1. Match activation against session, workspace, task epoch, and model identity.
   Plain or absent/mismatched activation -> return original messages.
2. Obtain immutable initial Selection once per activation, from full-source selection.
   Read callback's original messages afresh. Recognize cached selector blocks only
   by exact complete rendered-byte equality plus their trusted cached span records.
   Insert baseline if its complete block is absent. No prior-send bit is consulted.
3. In working-set mode select against the current workspace snapshot. Append missing
   current selected ranges after history as explicitly fresh full source blocks.
   Their exact bytes are now in the message array. Retained historical baseline
   text stays labelled with its own capture identity, never relabelled current.
4. Discover native Read origins only in known native Read text tool results with
   pinned complete grammar. Ignore error/nontext/unknown/truncated results.
   Discover full trusted selector origins by exact match, not marker alone.
5. Scan candidate native Read spans in stable request order. Keep one full anchor
   for each (path, line, bytes) needed by a proposed removal; initial/fresh trusted
   spans are preferred anchors. Compute overlap line by line, coalesce only adjacent
   verified covered lines, and retain uncovered lines verbatim.
6. Keep native tool-result objects, IDs, toolName, order, and all unknown fields.
   Replace only exact covered source text slices within known text result values;
   preserve native header, line labels on uncovered lines, and all unrelated bytes.
   Reference e.g. '[Repeated src/a.py:2-5; complete source retained above]'.
   Emit refs only when the fully rendered replacement is strictly smaller in
   UTF-8 bytes AND in the profile's pinned tokenizer count, including reference
   overhead; otherwise retain the original complete result. Batch proposed
   text pairs through the installed Python helper's tokenizer, which already
   owns token budgeting. Unknown model tokenizer -> keep full source.
7. Rebuild coverage from the planned FINAL full origins, then verify every removed
   line has same path, number, and exact bytes in that final request. If any fails,
   reject the entire projection. Generated refs are never parsed as source.
8. Commit messages only after complete selection/projection validation. Persist full
   audit outside context; record errors/timeouts and return original messages on
   operational failures. The default is pass-through throughout.
```

Compact references may omit hashes because path/range and retained content are already in the same request. If two retained historical versions could make a reference ambiguous, keep the candidate source full in milestone one. Full audit includes content hashes and exact origin/result slots outside context. This avoids adding labels and hash receipts to every origin merely to compress tiny reads.

Repeated callbacks are idempotent with respect to source authority: a generated reference carries no coverage; any full anchor removed by compaction is reinserted from a full trusted selection or its native Read is transmitted again. Concurrent requests share only immutable source cache entries; request-local coverage cannot leak between them. Source caches contain only selected/returned source, never answers, reasoning, or patches. Cache publication uses unique temporary files and atomic replace per immutable content key; same bytes may be published twice harmlessly.

## B. Provider-specific serialized body rewrite

Caller usage:

```text
plugin.setup:
  activate private profile
  register model.request/http.request handler for pinned OpenResponses transport
  intercept serialized request before network transmission
  return rewriteResponsesRequest(body, activation)

rewriteResponsesRequest(serializedJson, activation) -> Original | RewrittenJson
```

Private types and boundaries:

```text
ResponsesEnvelope = (instructions, input, tools, model, providerOptions, unknownFields)
WireToolResult = (call_id, outputText, providerKind, exactJsonLocation)
WireSourceSpan = (WireToolResult, decoded path/lines/bytes)
WireProjection = (jsonReplacements, originalEnvelopeInvariants, audit)

decodeResponsesEnvelope(bytes) -> ResponsesEnvelope | Unsupported
recoverNativeReadIdentity(input, toolCatalog) -> recognized WireToolResult[]
rewriteResponsesRequest(bytes, activation) -> bytes
```

Module map: one transport interception adapter, one Responses codec/provenance recovery module, the shared projection algorithm, and Python selector. The codec owns instructions/input/tool conversion and must preserve unknown JSON fields and tool correlation. Initial source is inserted as provider-specific input content at this boundary. Coverage is still request-local and no ACK ledger is allowed.

B is viable only for pinned recorder transport and a fixed provider. It has one conceptual benefit: the planner sees the final serialized input that will cross the network. Its cost is owning the complete provider representation and recovering information that A already has. Additional provider routes require additional codecs and matching provenance tests. It is therefore rejected for the product, while the free wire recorder remains useful as an evidence instrument for A.

## Red-flag screen

A exposes one operation, confines native SDK representations to one adapter, and makes the pure planner own coverage and reference policy. It has no pass-through wrapper modules, synchronized source/graph definitions, persistent seen table, or caller-managed temporal protocol. The Python selection extraction is reused by both legacy and new callers; the legacy ACK path remains isolated because maintaining legacy/v2 defaults is an explicit requirement, not a second API for the new integration.

B fails the information-leakage screen unless provider codecs are private and pinning is explicit. Even with that repair it adds another representation and provenance boundary. Both candidates must fail open for source optimization and fail visibly for measurement accounting.
