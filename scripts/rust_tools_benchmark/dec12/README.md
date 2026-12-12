# Small actual-OpenCode development loop

These scripts never infer a live model result from an authored transcript. The
default is credential-free, network-disabled Docker with the installed pinned
OpenCode. No Rust builds or image/dependency downloads are performed here.

1. Freeze the shared aggregate counter once with `runtime.py --out DIR`.
   `prove_counter.py --runtime DIR --out RECEIPT.json` checks source/secret
   nonpublication, fixed imports, duplicate calls and malformed-body handling.
2. Run `controlled.py --rust-binary BINARY --rust-profile fast
   --task-env-plugin DIR --image IMMUTABLE_IMAGE --out NEW_RUN`. Do this against
   each selected actual runtime image. Native independent reads are concurrent.
   The four defaults include repeated reads after a closed user turn, mixed
   missing paths and all-missing. All-missing is failed source retrieval with an
   explicit correct missing diagnosis. Fatal errors and missing items differ.
3. Use a separate `--native-strategy shell` control for strong batched `cat` or
   `rg`. For real search/source, add `--scenarios search-source --real-fixture
   FIXTURE --search-query LITERAL --search-file RELATIVE_FILE --search-scope src`.
   The full real fixture is copied, the query is searched genuinely, and both
   arms must expose the exact independently selected ±2 source lines. The
   acquisition plans are authored, so this is not blinded-model performance.
4. `live.py freeze --task-catalog CATALOG --tasks NAV_ID EDIT_ID --rust-binary
   BINARY --rust-profile fast --capture-adapter DIR --inventory-proof RUN1
   --inventory-proof RUN2 --out NEW_FREEZE` creates a timestamped fixed schedule.
   Only unchanged independently admitted normalized task records are accepted.
   Actual image/config/binary/adapter/schema/capture proofs must match. No
   model is invoked. `live.py preflight --protocol NEW_FREEZE/protocol.json
   --out NEW_PREFLIGHT` checks the same worker/runtime without credentials or
   model prompts. Preflight is never a paid efficacy attempt.
5. After the coordinating parent explicitly starts the selected paid schedule,
   `live.py run --protocol NEW_FREEZE/protocol.json --out NEW_EXECUTION
   --run-model --max-attempts 2` permits at most one pair. A subsequent invocation
   can continue only verified successful terminal attempts. Failures/partial
   attempts are immutable and stop continuation. One session runs at a time.
6. `report.py --runs RUN1 RUN2 --out reports/rust-tools-2x-dec12/controlled/NAME`
   publishes only aggregates/digests and a standalone Russian `comparison.html`.

Both live arms retain native shell/patch/execute and normal batching, with
auto-compaction enabled. Fast adds only the actual `code_get` schema. Context
exposes context/read/apply; neither screening profile loads retention/history.
Candidate alone pays a one-second MCP registration grace. Every real outgoing
request records public tool names and sorted-schema SHA256 and must match its
same-image offline proof before delivery. No body, headers, URL, credentials or
private reasoning is published. The counter uses a persistent private pipe,
`python -I -S`, cwd `/`, and a frozen tokenizer tree; bodies remain in memory.

The primary live anchors are whole-task client interval, exact external grade
and complete normalized session input/output/reasoning/cache totals. Full
workflow includes startup, tool/test/shell fallbacks, failures, retries visible
to OpenCode, cleanup and external grade. Extended timing also includes inventory
verification and first-request-hook through graded result. Invocation timing
includes shared network setup/cleanup and all attempts. Hook pre-record time
excludes log append; both append and helper startup remain charged in full time.

Wire counts precisely describe o200k_base over actual serialized bytes or the
declared canonical JSON representation. Tool fields count schemas/calls/outputs
each time transmitted. First-seen transmitted calls are reported separately;
true generated-call provider-token attribution remains unknown. Category
tokenizations are not additive. This model's tokenizer/billing, real delivery,
SDK/provider-hidden retries and private provider work are not attested. Local
stub digest equality certifies only that control. Strict actual per-tool
provider tokens remain null, so these proxies cannot establish the requested
50% provider-token claim.

Admission requires768MiB available RAM and5GiB disk. A study worker is stopped
below512MiB, below5GiB disk, at2GiB retained trial evidence, or after5 consecutive
one-second intervals above16MiB/s host swap IO. Only the study's own container
is stopped. Coordinate Docker and Rust builds; never overlap them on this host.
Old plumbing iterations stay retained and do not supply a latency comparison
when readiness/runtime differ from the final live profile.
