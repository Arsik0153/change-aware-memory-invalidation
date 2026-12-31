from __future__ import annotations

import time
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from cami.artifacts import digest
from cami.index import CodeIndex, Definition
from cami.models import Claim, Equals, Node, Provenance, ValidationResult, Verdict
from cami.repository import Blob, Snapshot

VALIDATOR_VERSION = "5"


@dataclass(frozen=True)
class ValidationBatch:
    """Lazy lookups for one policy at one revision, built inside the first validation."""

    snapshot: Snapshot
    index: CodeIndex

    @cached_property
    def blobs(self) -> dict[str, Blob]:
        return self.snapshot.by_path()

    @cached_property
    def limited_blobs(self) -> tuple[Blob, ...]:
        return tuple(blob for blob in self.snapshot.blobs if blob.limitation)

    @cached_property
    def module_paths(self) -> set[str]:
        return {module.path for module in self.index.modules}

    @cached_property
    def limitations(self) -> dict[str, str]:
        return self.index.limitations()

    @cached_property
    def definitions(self) -> dict[Node, list[Definition]]:
        # CodeIndex.definitions() keeps only the last definition of each node.
        grouped: dict[Node, list[Definition]] = {}
        for module in self.index.modules:
            for definition in module.definitions:
                grouped.setdefault(definition.node, []).append(definition)
        return grouped


@dataclass(frozen=True)
class ValidationContext:
    snapshot: Snapshot
    index: CodeIndex | None
    provenance: Provenance
    base_dir: Path
    output_dir: Path
    batch: ValidationBatch | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.batch is not None and (
            self.batch.snapshot is not self.snapshot or self.batch.index is not self.index
        ):
            raise ValueError("validation batch belongs to another snapshot or index")


def validate_claim(claim: Claim, context: ValidationContext) -> ValidationResult:
    started, cpu = time.perf_counter(), time.process_time()
    verdict: Verdict = "insufficient_evidence"
    reason = "validator_unavailable"
    evidence = (f"{context.snapshot.revision}:{claim.subject.path}:{claim.subject.qualname}",)
    if claim.kind in {"symbol_exists", "signature_equals"}:
        assert context.index is not None
        batch = context.batch or ValidationBatch(context.snapshot, context.index)
        node = Node(path=claim.subject.path, qualname=claim.subject.qualname)
        if context.batch is None:
            # A single call cannot amortize a full definition map. Check the
            # qualified name first, even when all definitions share a file.
            qualname = node.qualname
            definitions = [d for m in context.index.modules for d in m.definitions
                           if d.node.qualname == qualname and d.node == node]
        else:
            definitions = batch.definitions.get(node, [])
        limitation = next((b.limitation for b in batch.limited_blobs
                           if node.path == b.path or node.path.startswith(b.path + "/")), None)
        if limitation:
            reason = limitation
        elif node.path in batch.limitations:
            reason = batch.limitations[node.path]
        elif node.path in batch.blobs and node.path not in batch.module_paths:
            reason = "outside_source_roots"
        elif any(d.ambiguous for d in definitions) or len(definitions) > 1:
            reason = "ambiguous_subject"
        elif not definitions and node in context.index.unresolved:
            reason = "ambiguous_subject"
        elif not definitions or definitions[0].node_kind != claim.subject.node_kind:
            verdict, reason = "contradicted", "subject_absent"
        elif isinstance(claim.predicate, Equals) and definitions[0].signature != claim.predicate.expected_signature:
            verdict, reason = "contradicted", "predicate_mismatch"
        else:
            verdict, reason = "supported", "predicate_matches"
    input_hash = digest({"claim": claim.model_dump(mode="json"), "commit": context.snapshot.revision,
                         "evidence": evidence, "validator_version": VALIDATOR_VERSION,
                         "provenance": context.provenance.model_dump(mode="json", by_alias=True)})
    return ValidationResult(claim_id=claim.claim_id, commit=context.snapshot.revision,
        validator="structural" if claim.kind in {"symbol_exists", "signature_equals"} else claim.kind,
        verdict=verdict, reason=reason, evidence=evidence, input_hash=input_hash,
        duration_seconds=time.perf_counter() - started, cpu_seconds=time.process_time() - cpu)
