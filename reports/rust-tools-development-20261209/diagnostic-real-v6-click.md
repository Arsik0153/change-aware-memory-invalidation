# V6 Click diagnostic: four terminal attempts

Both pairs pass fixed acceptance/canonical quality, source guard and full usage.
Neither establishes the twofold goal; this is n=1 development evidence.

| Case | Native / Rust seconds | Native / Rust observed tokens | Native / Rust requests | Rust/native time / tokens |
| --- | ---: | ---: | ---: | ---: |
| Click navigation | 28.887676 / 31.998161 | 25,911 / 27,177 | 5 / 5 | 1.107675 / 1.048860 |
| Click context cleanup | 54.521637 / 55.188496 | 58,601 / 70,603 | 7 / 8 | 1.012231 / 1.204809 |

Navigation uses shell discovery, context4, context6, runtime shell: ten complete
static definitions, no continuation and no code_read. The model still needs five
assistant requests, as does native. Edit uses context6 once, one batch read of
tests/globals/config, then native patch. Rust chooses tests-only patch, a valid
red check (one failed/23 deselected), source fix and green143 tests. Native patches
source+tests together and runs green162/one xfail. This is workflow choice, not a
runtime/tool defect. All red-test cost remains. Neither uses code_apply. There is
no repeated full core source read in the Rust edit trace; grep discovery overlaps
later source context. Native reads core/tests/globals once each after discovery.

See [compact receipt](diagnostic-real-v6-click.json) for all phase intervals,
per-assistant usage, tool rounds, actual context names and raw hashes, and the
[local chart](diagnostic-real-v6-click.html). Bytes are not token attribution.
Auth/startup and failed-test costs are retained; nested intervals are not summed
again. Four of sixteen attempts are terminal. V6 is not STOPPED; eight controls
remain unrun and Requests requires its image admission plus a declared continuation.
No complete16 or cross-version causal claim is made.
