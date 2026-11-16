"""DESIGN ONLY. Recommended native-Shell source controller; no implementation.

Call sites are specified in rationale.md. All wire/storage representations are
private. Existing selective_context.retrieve/acknowledge retain their semantics.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class SourceRequest:
    query: str
    budget: int = 1800
    # Optional precise read; mutually exclusive with nonempty query in the CLI.
    span: tuple[str, int, int] | None = None


@dataclass(frozen=True)
class SourceReply:
    text: str
    # Opaque receipt marker also rendered into text, not an acknowledgement API.
    packet_id: str
    disposition: Literal['full', 'mixed', 'retained']
    reason: str  # Small stable code; never raw API content or credentials.


class SourceSession:
    """One worker-owned controller, one serialized writer, one bound session.

    Private construction validates runtime ownership, OpenCode identity, workspace,
    composition proof, and complete retained context. Failure enables full source
    responses, never omission. Does not expose API URL/auth/session-id to models.
    The Shell CLI is a client of this object, not a second state writer.
    """

    @classmethod
    def attach(cls, binding_file: Path, state: Path) -> 'SourceSession':
        raise NotImplementedError

    def prompt(self, task: str, *, source_budget: int = 1800) -> None:
        """Reconcile; prepare an initial packet; durably stage receipt; admit prompt.

        Caller cannot acknowledge delivery. A later retained assistant fence plus
        exact context packet text, valid lease, and composition proof does that.
        Uses the binding's private local API, never provider API credentials.
        """
        raise NotImplementedError

    def serve(self, endpoint: Path) -> None:
        """Run the narrow local source-query endpoint during the session.

        Request handlers serialize through this owner. For each call: validate
        request/workspace limits, reconcile active context, compute coverage from
        live witnesses, plan response, atomically stage receipt, return source.
        Never wait for the calling tool itself to finish: only earlier completed
        witnesses with later retained fences can contribute coverage.
        """
        raise NotImplementedError

    def compact(self) -> None:
        """Only idle worker may invoke. Revoke lease/increment generation first.

        Stop admission and drain source clients, invalidate all delivery receipts,
        compact, verify new context, then re-enable full initial/source replies.
        A crash at any point cannot restore the old generation or its omissions.
        """
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


# Private domain structures; only SourceSession constructs validated evidence.
@dataclass(frozen=True)
class _LineWitness:
    path: str
    file_sha256: str
    first: int
    last: int
    line_sha256: tuple[str, ...]
    message_id: str
    tool_id: str | None
    returned_sha256: str
    fence_id: str


@dataclass(frozen=True)
class _RetentionLease:
    """Not a context GET result and not an unsigned model-controlled marker.

    Runtime instance + service/config/binary identity + session + workspace +
    generation; exclusive transition authority stays held while OpenCode may
    consume any reply that omits source. Unknown owner liveness revokes it.
    """
    runtime_instance: str
    generation: int
    composition_proof: str


@dataclass(frozen=True)
class _RetainedCoverage:
    lease: _RetentionLease
    # Sorted disjoint intervals derived afresh from witnesses still present in
    # complete context, grouped by (path, current file version). No file-wide bit.
    lines: tuple[_LineWitness, ...]


def _reconcile(binding, state, snapshot) -> _RetainedCoverage | None:
    """Boundary parse: active context + compaction timeline, exact identities.

    TODO: Check uninterrupted runtime/generation, context completeness, unchanged
    retained payloads, strict causal later-request fence, validated read renderer,
    and current byte versions. Return None on uncertainty. SSE cannot authorize.
    Keep raw source/tool context transient; persist source metadata and hashes.
    """
    raise NotImplementedError


def _reply(owner: SourceSession, request: SourceRequest) -> SourceReply:
    """TODO: reconcile; subtract coverage per line; token-bound complete blocks;
    stage receipt before return. Never infer acknowledgement on process exit.
    """
    raise NotImplementedError


def source_cli(argv: list[str]) -> int:
    """Shell: cami-source get --query ... | get --path ... --lines A:B.

    Connect to runtime-fixed query-only endpoint; print text with receipt marker.
    No session, epoch, acknowledge, auth, compact, reset or state mutation flags.
    If controller is unavailable, run selective_context with a fresh epoch and
    print a self-contained packet (or report explicit source failure).
    """
    raise NotImplementedError


# Narrow selective_context.py extraction; private representation omitted.
def plan_source(workspace: Path, request: SourceRequest, cache: Path,
                retained: _RetainedCoverage | None = None):
    """Select/render source without mutating delivery memory.

    TODO: Existing direct/local/map/miss and persistent incremental parser remain.
    Existing retrieve wraps this and keeps the original legacy schema/ack rules;
    SourceSession calls this and exclusively writes its separate session schema.
    Renderer splits a desired range at known/unknown boundaries; every omitted
    contiguous range names its current version and surviving witness identity.
    """
    raise NotImplementedError
