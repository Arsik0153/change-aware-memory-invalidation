# V6 real development diagnostic: stopped at 8/16

All eight real workflows pass the fixed canonical quality, source policy and
complete observed usage. The twofold goal is not met. These disclosed development
cases run once per arm, not heldout or independent acceptance. Eight original
tiny controls remain **unrun**. Both immutable execution segments are STOPPED.

| Case | Native / Rust full seconds | Native / Rust observed tokens | Native / Rust requests | Rust/native time / tokens |
| --- | ---: | ---: | ---: | ---: |
| Click navigation | 28.888 / 31.998 | 25,911 / 27,177 | 5 / 5 | 1.108 / 1.049 |
| Click context cleanup | 54.522 / 55.188 | 58,601 / 70,603 | 7 / 8 | 1.012 / 1.205 |
| Requests proxy isolation | 95.148 / 104.302 | 101,593 / 91,045 | 9 / 9 | 1.096 / 0.896 |
| Requests redirect navigation | 32.973 / 29.066 | 28,486 / 20,071 | 5 / 4 | 0.882 / 0.705 |

Agent interval (native / Rust seconds): Click navigation 24.084 / 25.065; Click context cleanup 48.987 / 50.159; Requests proxy isolation 88.434 / 98.458; Requests redirect navigation 27.271 / 22.534.

Full time and nested agent intervals stay separate in the JSON; no auth/startup,
red-test, cleanup or grading costs are subtracted. Observed totals include cache
read. Hidden provider retries/billing and exact tool token attribution are unknown.
Shared study setup and zero-model validation costs are recorded separately.

Retrieval saves source volume but usually not model turns. Click navigation uses
two context calls for disjoint groups of 4 and 6 definitions yet both arms need 5 requests. Click
edit still needs discovery, six core methods and tests/config reads; no repeated
full core window, but Rust chooses tests-only patch→red→source fix→green. Native
patches source+tests together. Requests proxy uses ordinary read, not context,
and additional shell/test discovery; both need 9 requests. Native chooses its own
valid red check there. Requests navigation uses one context call for 3 definitions
and cuts 5 to 4 requests; both metrics improve locally but remain above 0.5. Both edit
cases use native patch; code_apply is unused. Three top-level shell failures plus
an embedded missing-file rg error remain charged and described in the receipt.

The immutable supplemental Requests segment preserves all four Click outcome
hashes/costs and the original 16-attempt plan. Nothing was rerun or selected by outcome.
See [receipt and per-request trace](diagnostic-real-v6.json),
[raw hash manifest](diagnostic-real-v6-hashes.json),
[parent protocol](protocol-real-v6-click.json),
[Requests supplemental protocol](protocol-real-v6-requests.json) and
[local chart](diagnostic-real-v6.html). The receipt embeds both exact seals and
STOPPED records. Product 9b28db9 / harness e300b8a, context profile, final binary b595…dea6
is retained under parent protocol/runtime/cami-code-tools-v6. Independent read-only
audits found no discrepancies. The protocol is not completed 16-attempt matrix or a successful
acceptance gate; goal remains active and v7 work is separate.
