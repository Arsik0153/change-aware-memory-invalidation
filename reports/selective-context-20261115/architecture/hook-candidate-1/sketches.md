# Caller usage first

The ordinary service installs one absolute-path JavaScript SDK plugin with default pass-through behavior. The private opt-in registry is an integration asset, not a model tool. Installation does not change native tools.

```js
// Existing OpenCode plugin loader configuration, private test profile only.
plugins: ['/opt/cami/opencode/context-plugin.mjs']

// Supported SDK boundary; the adapter owns all external-object interpretation.
export default {
  id: 'cami.context',
  async setup(api) {
    const project = createContextProjector(loadPrivateProfiles());
    await api.session.hook('context', event => project.apply(event));
  }
};
```

Three operational call sites, represented as private profile records:

```text
ordinary shared service:
  no matching sessionID -> untouched event

opted-in session:
  sessionID -> {activationID, workspace, taskText, taskID, modelIdentity,
                stateDirectory, mode: working-set}

private benchmark service:
  private fixed profile -> mode plain | initial | working-set | incremental
  every arm uses exactly the same native tools, model, settings, and task
```

An opt-in must have a task identity established by the harness/user activation boundary, not guessed from arbitrary user messages. A new task replaces the activation identity even in the same native session. Workspace and model mismatch means counted refusal plus pass-through.

# Sketch A: provider-neutral request projection (recommended)

## Public surface and ownership

The only executable public surface is the native plugin default export. `createContextProjector` is private to its directory. `apply` hides profile resolution, the Python subprocess boundary, initial source caching, source-format parsing, request-local coverage, and audit. External SDK objects and provider wire objects do not become public domain types.

```text
native adapter, private interface:
  createContextProjector(profiles: PrivateProfileResolver) -> ContextProjector
  ContextProjector.apply(event: unknown) -> Promise<void>

immutable domain values, constructed only by parsers:
  Activation = sessionID + activationID + taskID + canonicalWorkspace
               + modelIdentity + mode + privateStateDirectory
  SourceLine = {workspaceRelativePath, oneBasedLine, exactText}
  FullSource = {origin: FullOrigin, lines: nonempty contiguous SourceLine[]}
  FullOrigin = NativeReadLocation(messageIndex, contentIndex, toolCallID)
             | InsertedInitial(packetIdentity)
             | InsertedRefresh(snapshotIdentity, packetIdentity)
  Reference = {target: FullOrigin, firstLine, lastLine}  // never a FullOrigin
  CoverageKey = workspaceRelativePath + oneBasedLine + exactText
  Coverage = request-owned Map<CoverageKey, FullOrigin>
  Selection = {snapshotIdentity, packetText, fullSources, audit}
  Projection = {messages, omittedIntervalsWithFullWitnesses, audit}

private operations:
  decodeContext(event: unknown, activation: Activation) -> NativeContext | Refusal
  invokeSelector(activation, phase: initial | refresh) -> Promise<Selection | Failure>
  project(context, activation, initial: Selection, refresh?: Selection) -> Projection
  decodePinnedRead(toolResult: unknown) -> FullSource | Opaque
  coverAndRewrite(messagesWithInsertedSource) -> Projection
```

`exactText` is the displayed source-line content without the numbered-read wrapper; preserve spaces, tabs, Unicode code points, and carriage returns. Do not normalize Unicode or trim source text. Define the exact line-ending grammar against actual native output before enabling the parser. Raw text remains available for lossless unchanged output. Unknown or ambiguous grammar returns Opaque.

## Three modules and one boundary

```text
integrations/opencode/context-plugin.mjs
  SDK adapter, profile validation, request-local cloned-message mutation,
  Python process invocation, per-activation immutable initial cache, audit sink

integrations/opencode/context-projection.mjs
  exact pinned-native-Read parser, trusted inserted-packet adapter,
  coverage calculation, profitability check, pure projection

integrations/opencode/selective_context.py + existing CAMI package
  task relevance, whole functions/windows/tests/config, graph/index invariants,
  snapshot validation, optional incremental parse cache, structured full-source output
```

The proposed Python operation is a JSON-over-stdin module entry point in a pinned installed wheel, called with an argument array using `python -I -m ...`. It reuses the existing selector internals but always returns full source with structured line coordinates. It bypasses `seen`, `pending`, `acknowledge`, and retained-epoch shortening. Leave the existing v2 CLI behavior intact. JSON stdout is bounded and schema checked; stderr is bounded and counted. No shell interpolation, model-generated argv, daemon, new MCP source tool, or second source graph implementation.

## Data flow and coverage rule

1. Resolve an exact opt-in activation. Decode external objects once. Disabled/refused events return untouched.
2. Obtain the immutable initial full-source selection for this activation. Cache source only; cache presence conveys no delivery. Insert that full packet into this request at a stable position before conversation history. Use the same packet bytes on subsequent requests for provider-prefix stability. Confirm the exact native message envelope and placement in the free recorder before relying on it.
3. In working-set/incremental modes, await the selector over a fresh validated snapshot. Compare selected source to the immutable initial source by path, coordinates, and exact content. Append full newly selected/changed ranges after history. Existing old source stays labelled as an old snapshot; never relabel it current. The refresh is recalculated on every invocation; a prior refresh does not suppress future output. Incremental mode changes parsing reuse only.
4. Build a complete final candidate message list containing both inserted packets before rewriting any native read. Register only those actually inserted full-source ranges plus strictly parsed native Read text tool results. User task prose, shell output, unknown tool results, generated references, and historical text that merely resembles a CAMI envelope are never origins.
5. Visit native Read results in order and keep one full origin for each exact line key. Only the earliest retained full copy, or an inserted packet that is definitely present in the final candidate, can witness an omission. Do not remove or mutate a registered full witness later. A copied line can refer to the inserted refresh after history because that full copy is already fixed in the same candidate request; first milestone can conservatively deduplicate only against earlier origins.
6. Partition a read into alternating exact repeated and novel contiguous runs, retaining original numbered lines for novel runs. The first milestone emits compact references to full origin locations and preserves a pinned read header only where still truthful; mixed/generated output uses a distinct CAMI envelope so it cannot parse as a native Read next time. Never join across a removed gap without marking it.
7. Rewrite only when the entire replacement plus any added anchor costs less than the original under the pinned tokenizer. A native origin can be addressed by its existing tool call ID; do not add root receipts preemptively. Long IDs or tiny lines naturally produce pass-through. Audit stores full origin identities and hashes outside model context; references carry only enough location/version disambiguation to identify a full witness.
8. Validate every omitted interval has exact matching full text in the final candidate. Atomically assign cloned messages to `event.messages`; preserve message order except the two deliberate source insertions, all tool call/result IDs, result names, errors, unknown formats, tool catalog, system text, and options. On boundary, selector, or validation failure preserve the original request and count the failure.

Coverage is line-granular, so a full 1–20 read covers a later 12–30 read without a matching fragment key. A line number shift, changed path, or changed content yields a different key. Multiple historical versions at the same coordinates remain distinct. Hashes accelerate/audit comparisons but exact strings decide equality.

## Persistent and concurrent state

Only immutable initial source and Python parse artifacts persist, scoped under activation identity. No dispatched-packet IDs, delivery bits, ACKs, or seen table exist in this path. Audit writes are independent per request; append/merge occurs outside projection. Concurrent callbacks have separate candidate lists and Coverage maps; an in-process initial-selection promise yields one immutable initial result. Per-activation parse cache writes use existing atomic content-addressed cache behavior; source refresh calculations remain request-owned. Crashes before event assignment leave the original event. Repeating a callback may repeat a full source packet; it must never erase source by trusting prior execution. Detect an exact plugin-created insertion inside the current invocation when testing re-entry; do not authenticate arbitrary history with marker text alone.

# Sketch B: provider JSON rewriting

## Caller usage

```text
private benchmark service profile:
  install provider-request interceptor
  provider = OpenResponses, expected request schema/version pinned
  same session activation records and Python full-source selector
```

```text
ProviderInterceptor.apply(modelRequestEvent) -> Promise<void>
ProviderInterceptor.apply(httpRequestEvent) -> Promise<void>

private domain boundary:
  decodeResponses(body, inputArray, instructions, truncation) -> Conversation
  project(conversation, activation, selections) -> Projection
  encodeResponses(projection, originalOpaqueFields) -> RequestBody
```

This shape works at the serialized `input`/`instructions` boundary, so it can verify wire-level reference witnesses immediately. It must own both standard function_call_output and custom_tool_call_output formats, preserve call_id, tolerate binary/streaming/non-JSON requests, handle body bytes/headers/content length, and connect request IDs to native session profiles. It either exposes provider/schema selection to operators or hides a growing codec registry. It must interlock model.request and http.request to prevent double projection. Any provider migration adds codec and ordering work even though the source-selection mechanism is unchanged.

The pure source coverage engine could remain the same, but source packet insertion must be re-expressed in provider messages, duplicate schema handling must be retested for every provider, and source tool provenance is weaker after native tool names are serialized away. A single supported provider-only private benchmark is its strongest application. The supported neutral context hook now makes that restriction avoidable.

# Selection

Choose A. B hides final wire encoding but pushes provider/schema lifecycle into installation and auditing. A hides more useful policy behind the one already-supported awaited context callback, preserves native tool identity structurally, and keeps selection independent of provider serialization. Keep B solely as a diagnostic recorder/control; do not ship both mutation paths.
