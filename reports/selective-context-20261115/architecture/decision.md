# Native request-local projection

Use the awaited provider-neutral OpenCode context hook. Each request derives source
coverage from full code actually retained in that request. Insert trusted source
before using it as a witness. Preserve one complete copy; generated references
never become origins. Compaction removes absent evidence naturally. Keep all
native tools, call/result identities and unfamiliar formats unchanged.

The base is hook candidate 2's typed final-origin plan and stateless Python source
selection boundary. Graft candidate 1's immutable initial-selection promise for a
stable prefix, per-activation isolation and explicit operational-failure accounting.
Both candidates independently recommend the same boundary. Provider-specific JSON
rewriting remains a diagnostic recorder only.

The earlier polling/controller designs are preserved. They required a retention
lease and composition proof; the discovered native SDK hook provides a smaller,
actual request-construction boundary. They are not shipped as a parallel path.

Rubric: same-request full-witness correctness; interface depth/single owner;
native catalog and call-ID preservation; reuse of source/index invariants and
bounded context; concrete free wire-boundary verification. Both hook candidates
pass the shape review, conditional on the recorded boundary gates. Candidate 2's
explicit final-plan verification is preferred. No design receives credit for
hypothetical speed gains.

The configured cross-judge pool contains only Codex/OpenAI, the parent's provider.
Arena therefore skips cross-provider judging, as its dispatch rule requires.
Two independent same-model design passes are not model diversity.

First gates: pinned native hook-to-wire control; strict native Read grammar;
exact overlap/changed/unknown/compaction cases; source inclusion and call IDs;
serialized disabled truncation and separate real endpoint acceptance; source-only
isolated model admission; then development ablation and new heldout study.

Primary compatibility facts: installed OpenCode binary has SHA256
`8d060e1d2fbb9bb44cf09ae6ed1f3f6a7cff070b5227e2f90970132b23a92050`.
Its supported default-export JS plugin registers an awaited `context` callback.
Actual free native capture uses tool parts `{type,id,name,input/result}`;
`toolCallId`/`toolName` were schematic design labels and are not the captured ABI.
The native read text is carried into the next actual Responses input, with the
same call ID. `options.truncation=disabled` serialization was also observed.

The [official Responses reference](https://developers.openai.com/api/reference/python/resources/responses/methods/create)
states that disabled truncation errors on excessive input rather than dropping
conversation items. The native Codex-auth endpoint is admitted separately; public
API documentation alone is not its acceptance proof. No model migration is made:
the requested model remains gpt-6.1-sol at high effort.

## Real endpoint admission

The initial explicit-truncation control failed with `Unsupported parameter: truncation`; its attempt is retained. The selected integration omits that unsupported parameter for the pinned Codex serving surface and rejects explicit automatic truncation. A real small source-edit task passed; a separate 1,200,000-token proxy filler control returned provider `context_length_exceeded` rather than a successful clipped request. The latter has unknown total usage: normalized zero fields are not a billing certificate. See isolated native admission receipts under `runs/selective-isolated/native-admission/{smoke,smoke-v2,capacity-v1}`. Public API documentation alone was insufficient; endpoint behavior is admitted separately. The native implementation remains experimental outside this serving surface.

The single-message capacity rejection was strengthened with twelve authored historical turns (100,000 proxy tokens per assistant item) followed by a short current task. The actual request hook recorded 1,200,000 filler tokens, no truncation field, and the original task preserved at the end. The endpoint returned provider `context_length_exceeded`. This tests potential removal of old history items, rather than merely rejection of one indivisibly oversized current message. The source/projection candidate uses the provider default; explicit automatic truncation remains ineligible.

Review found path/range-only references ambiguous when multiple full versions existed. Both native-read suppression and current-source receipts now retain ambiguous coordinates in full; recognized CRLF/CR code contributes conflicts but cannot authorize omissions. Context is anchored to the active task, and a missing task after compaction causes reinsertion after retained history. Audit sequences and observed assistant counts must agree. The interrupted development run and all its costs are preserved separately.
