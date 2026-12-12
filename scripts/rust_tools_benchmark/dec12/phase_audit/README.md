# Offline V8B grader ownership

Run from the canonical checkout with Python 3.12 on Linux. Use an immutable,
quiescent phase tree or an exact read-only copy. The root must be absolute
and link-free. There is no locking or protection against concurrent writers.
Obtain lowercase SHA-256 values independently at sealing and retain them
outside the study. Never populate these variables from the tree under audit.
The controller pin in the utility is fixed to
`9dd788cc0ad192dd48cb08b072b6cb6ce2c9b08c8d0a6ce26d8a72524279d719`.

```bash
A=scripts/rust_tools_benchmark/dec12/phase_audit
D="$PWD/runs/dec12-behavior-v8b-runner"
PY=(python3 -I -S -B -X pycache_prefix=/dev/null)
"${PY[@]}" "$A/ownership.py" freeze --root "$D" \
  --phase-sha256 "$FREEZE_SHA256" --protocol-sha256 "$PROTOCOL_SHA256"
```

Only after a separately authorized launch, with the same variables, use

```bash
"${PY[@]}" "$A/ownership.py" launch --root "$D" \
  --phase-sha256 "$LAUNCH_SHA256" --protocol-sha256 "$PROTOCOL_SHA256" \
  --freeze-sha256 "$FREEZE_SHA256" --preflight-sha256 "$PREFLIGHT_SHA256"
```

The phase pin authenticates the exact bytes of `phase.json`, including all
expected evidence hashes. The tool rehashes the complete phase inventory,
excluding the phase receipt itself and launch attempt workspaces, and rejects
remaining private state, links, nonregular files, duplicate receipt keys and
drift. It parses only phase, cleanup, process and staging receipts. It reads
neither earlier phases nor untrusted paths from JSON. Launch compares prior
pins with the recorded chain. Earlier gates must have passed independently.

The check covers six freeze controls or four serial launch attempts. Each
process must match its staging digest, task and slot, and use the exact
registered grader name and nonce. The registry must account for every grader,
with unique names, nonces and any observed IDs. Automatic absence must follow
grade order, with a second absence in reverse cleanup order. A successful
auto-removed grader may have no observed Docker ID. Freeze allows either
task order, always base, reference, wrong. Launch expects four workers, proxy
and network resources. Exit 1 from a completed grader can be a valid outcome.

Only exit 0 with `ownership_verified=true` passes this check. On any error
stop progression. Keep the partial JSON private. Every slot remains present.
`matched` describes local identity only, `failed` means invalid or incomplete
grader evidence for a started slot, `unrun` means no slot evidence in the
authenticated inventory and `unknown` means verification was unavailable.
A global failure overrides all matches. No output, a nonzero exit or a
stopped phase cannot authorize further work.

Receipts cannot prove actual Docker state, absence outside the observation
window, or honesty before sealing. This utility grants no authorization and
does not replace controller replay, full command, task, cost, parity or quality
review. It prints only diagnostics to stdout and writes no study files.

Run the invented in-memory examples independently with

```bash
python3 -I -S -B -X pycache_prefix=/dev/null scripts/rust_tools_benchmark/dec12/phase_audit/test_ownership.py -v
```
