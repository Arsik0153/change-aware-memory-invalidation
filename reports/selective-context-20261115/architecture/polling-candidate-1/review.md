# Design screen

- Shallow module: two operational capabilities (admit prompt, answer source), plus worker-only compaction/close; caller never coordinates ack/reconcile/lease stages.
- Information leakage: local HTTP/context JSON and storage representation remain inside source_session.py. Model sees source text and opaque marker only.
- Temporal decomposition/pass-through: reconciliation, admission, receipts and CLI transport live together because they protect session delivery. No separate fetch/validate/promote managers.
- Split ownership: resident controller is the only continuous receipt writer; CLI is a query client. Legacy receipt state remains separate. Existing version-keyed parser caching is not delivery state.
- Two ways: choose native Shell as the only new path; do not ship both CLI and MCP. Existing legacy/v2 are explicitly outside this opt-in contract.
- Importable internals: sketch uses Python private names and exports only SourceSession/SourceRequest/SourceReply/CLI entry point. Python cannot enforce hard module privacy; code review should keep evidence constructors internal, and runtime validation is mandatory.
- Hand-synced lists: coverage derives from surviving context witnesses; no historical seen set synchronized beside it.
- Minimal chain: private worker → one integration module → current source helper. Existing monitor stays diagnostic, never a parallel receipt authority.

The composition experiment must establish a bounded supported contract, ideally by inspecting the pinned runtime composition implementation and checking its boundary with a local provider recorder. A few successful payload examples do not prove unbounded exact retention. If no supported envelope can be established, native observation and parser reuse remain useful, but cross-step omission stays disabled.
