# Authored Requests streaming episode

Status: contract fixed before grader/reference authoring; no paid-model authorization.

This is one disclosed authored development episode, not a natural user log or heldout evaluation. Selection uses API clarity and deterministic offline observables, without estimated token savings. Requests 2.32.3 is pinned at `0e322af87745eff34caffe4df68456ebc20d9068`, tree `9474485f84c7244930abc1b8023f847486572091`. The baseline `Response.iter_lines` has neither `keepends` nor `max_line_length`.

The three ordinary turns extend one streaming relay API: preserve line endings, support the relay's custom framing, then bound untrusted record length. One workspace/session carries all changes. There are no resets or instructions to reread. If archive/recovery is not naturally used, report that observation without adding padding or reread requests.

`PUBLIC_CONTRACT.md` defines every oracle requirement. Each delivered task includes its current contract; later prompts remain host-only until their turn. Private graders test cumulative public requirements. Reference patches are admission artifacts only and must never enter a model mount or product-engineer instructions.

Focused admission will check baseline → G1 failure, reference1 → G1 pass and G2 failure, reference2 → G2 pass and G3 failure, reference3 → G3 pass. Protected upstream checks are `tests/test_requests.py::TestRequests::test_response_is_iterable` and `tests/test_requests.py::TestRequests::test_response_decode_unicode`. They use in-memory streams and no HTTP fixture. These selected checks are not a full Requests regression certificate.

Evaluation uses canonical base/tests/config plus the complete candidate production package. Candidate regression-test changes are allowed and reported; they do not replace the oracle. Changes outside the production package/tests are reported and are unsupported unless explicitly admitted. All snapshots and checks remain external to the live model workspace.

The existing Requests image is `sha256:e84fabb04fc671ebc051ba72b18d67635e099482534390c64f11b1e6873af41d`. No new image or Rust build is needed. Runtime, budget, retention treatment and paid execution require separate protocol authorization.
