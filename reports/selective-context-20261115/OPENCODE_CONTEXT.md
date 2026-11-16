# Superseded HTTP-only inspection

The observations below describe the earlier polling design. The native SDK investigation subsequently established an awaited context-composition hook; see [the architecture decision](architecture/decision.md). The free actual-wire control proves request-local source retention and call-ID preservation. The first real Codex endpoint control rejected explicit `truncation` with HTTP 400; provider-default capacity admission is tracked separately. No public Responses parameter is assumed to work on the OAuth endpoint merely because it appears in the public API reference.

# Installed OpenCode context boundary

Read-only inspection of installed OpenCode v2.2.5 confirms that context and
compaction APIs exist. It does not establish an atomic guarantee that an
acknowledged source fragment survives the next model step. Fresh epochs in the
frozen candidate remain the conservative behavior.

The primary evidence is [the installed service schema](opencode-api-contract.json),
retrieved through authenticated `GET /openapi.json`. It contains schema definitions
only, without current environment values or authentication data.

| Capability | Verified installed contract |
|---|---|
| Retained context | `GET /api/session/{sessionID}/context` returns `{data: Session.Message.Info[]}` after the last compaction. |
| Native read identity | Assistant message ID, tool ID/name, input, returned content, status and timestamps. |
| Compaction history | Timeline query `type=compaction&order=desc`, with running/completed/failed status and auto/manual reason. |
| Events | Lifecycle events are volatile; disconnected consumers can miss them and slow consumers can overflow. |
| Session environment | Documented PUT only: `{variables: Record<string,string>}` replaces the local shell environment for that session; response 204. No GET/readback contract is documented. |
| Durable instructions | Experimental instruction-entry PUT/DELETE announce at the next step boundary. Exact provider-visible retention across compaction is not proved by the schema. |

A preserved pilot context GET returned nine message IDs matching its timeline,
including two completed native reads. Eight sampled recent sessions contained no
completed compaction, so post-compaction behavior was not runtime-tested. No
session, environment, plugin or prompt was changed for this inspection.

Tool completion proves that returned content exists in history, not that the
model consumed it. One sampled read had `executed:false` despite completed status;
that flag must not be treated as consumption. A later retained assistant request
can provide a conservative consumption fence. Context GET remains a snapshot,
not a lease preventing later removal. Volatile events cannot replace durable
context/timeline reconciliation.

For a continuous-session adapter, record parent message ID, tool ID and the hash
of each verified returned fragment. Reset receipts on compaction, disappearance
or uncertain recovery. Do not infer that a whole file was delivered merely from a
path or arbitrary shell command. Strict omission requires a tested context
composition boundary or controller-owned compaction barrier. Without one,
retransmission remains safe. No documented HTTP before-generation hook or
compaction barrier was found; the registered plugins are built-in server plugins,
and no installed custom SDK established an additional hook contract.

The current adapter polls assistant timeline records and does not reconcile
compaction records or provider context atomically. This explains why the explicit
receipt API must not be represented as automatic native-read suppression.
