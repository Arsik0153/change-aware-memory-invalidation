# Intermediate report: Change-aware co-evolution of repository memory for LLM coding agents

**Course:** Research for the Master's Degree\
**Researcher:** Sairanbekov Zhanarys\
**Date:** 27 October 2026\
**Original proposal:** Change-Aware Memory Invalidation for LLM Coding Agents in Evolving Software Repositories\
**Updated working title:** Change-Aware Co-Evolution of Repository Memory for LLM Coding Agents

## Abstract

This project investigates how persistent knowledge used by coding agents can stay consistent with an evolving software repository. Following the advisor's feedback, the research objective has expanded from selective invalidation to memory co-evolution. The intended system should preserve supported knowledge, identify contradictions, replace obsolete descriptions with verified successors, and retain an auditable history.

Progress includes a review of related approaches, an executable prototype named CAMI, a real-repository operational pilot, controlled synthetic experiments, and preparation of a larger evaluation dataset. The pilot exposed a limitation of conservative dependency analysis: unresolved dependencies caused every claim to be selected for revalidation. A development extension reduced unnecessary selection for narrowly defined structural claims. However, fewer validations did not establish an end-to-end speed advantage. Independent labels for the main real-repository evaluation remain pending.

The next stage will implement and evaluate verified replacement of descriptive structural memories. The central hypothesis is that claim-specific evidence and incremental updates can preserve useful current knowledge at lower total maintenance cost than rebuilding the same memory population, without increasing stale or incorrect information supplied to an agent.

## 1. Research direction and concrete problem

### 1.1. Revision of the original proposal

The original proposal focused on detecting memory affected by repository changes and withholding unsafe claims before an agent uses them. The advisor identified a broader objective: memory should co-evolve with the repository. An obsolete statement often needs a current replacement, so invalidation is one step in a longer maintenance process.

For this project, co-evolution means maintaining the relationship between repository versions, stored claims, their evidence, and their verified replacements. The repository is the changing source of evidence. The memory system updates its knowledge in response. The proposed method does not autonomously modify application code to make an old memory true.

Consider a stored description:

> `create_user` in `src/api.py` has the signature `create_user(name)`.

After the repository changes to `create_user(name, *, role="user")`, hiding the old description prevents its reuse. Co-evolution also requires producing the current description, verifying it against the new source, and linking the two versions. A body-only edit may leave this syntactic claim valid. A parse failure or ambiguous definition provides insufficient evidence and should not be treated as confirmed deletion.

The distinction between descriptive knowledge and requirements is essential. A memory describing the current signature may be updated to a verified new signature. A test expressing required behavior must not be rewritten merely because the implementation now violates it. The first implementation of automatic correction will therefore target descriptive structural memories with explicit scope.

### 1.2. Problem statement

Given a repository snapshot `R_t`, a memory collection `M_t` supported by that snapshot, and an update to `R_(t+1)`, determine which memory items can be preserved, which require revalidation, and which need a verified replacement or retirement. Produce an updated collection `M_(t+1)` with traceable evidence while avoiding unnecessary reconstruction of unaffected knowledge.

The inputs are repository changes, structured claims, and the evidence supporting each claim. The outputs are memory decisions, current supported content, and a history that explains each change. The main competing objectives are:

- Prevent retrieval of contradicted or unsupported repository knowledge.
- Preserve supported knowledge and recover useful replacements after changes.
- Reduce total maintenance work, including indexing, evidence preparation, verification, and correction.
- Distinguish confirmed contradiction from uncertainty caused by incomplete analysis.

A complete knowledge-base rebuild is a natural comparison because it produces fresh content without selective maintenance. Its cost must be measured rather than assumed to be excessive. For small memories with inexpensive checks, exhaustive revalidation may remain the better option.

### 1.3. Updated research questions

| Question | Evaluation target |
| --- | --- |
| RQ1. How accurately can repository changes be mapped to memory that needs revalidation or correction? | Selection recall, unnecessary selection, and errors under incomplete provenance. |
| RQ2. Can selective co-evolution restore correct current knowledge more effectively than invalidation alone? | Verified replacement precision, replacement coverage, and time to restore availability. |
| RQ3. When does incremental maintenance reduce total cost relative to exhaustive checking and full reconstruction? | End-to-end time, indexing and validation work, generation tokens, and preparation cost. |
| RQ4. Does maintained memory help a coding agent locate relevant code after repository changes? | Localization accuracy and exploration cost under fixed agent settings. |

RQ1 to RQ3 form the core thesis. RQ4 is a secondary experiment if time and resources permit.

## 2. Literature review and research gap

### 2.1. Basic approaches to repository context

The recommended studies identify several useful approaches to collecting repository information. Similarity retrieval selects relevant examples. Static analysis extracts structural relationships. Agent navigation gathers context through repeated exploration. Memory systems preserve experience across tasks. These approaches offer components for this project, but their respective maintenance objectives must be distinguished.

| Approach | Representative work | Relevance to memory maintenance |
| --- | --- | --- |
| Similarity retrieval | RepoCoder | Finds useful examples, but retrieval relevance does not establish current validity. |
| Graph-based retrieval | GraphCoder | Supplies structural context that could support claim evidence. |
| Incremental analysis and planning | CodePlan | Provides a direct precedent for updating dependencies after edits. |
| Call-chain context construction | RepoScope | Motivates relationship-aware evidence for repository knowledge. |
| Comparison of context strategies | One Size Does Not Fit All | Motivates separate measurements of context quality and cost. |
| Experience-based memory | ExpeRepair | Reuses repair experience and applies ADD, EDIT, and REMOVE to semantic insights. |
| Evolving agent memory | A-MEM | Establishes that updating existing memories is already a research direction. |
| Claim-relative invalidation | Anand | Directly addresses whether a specific stored claim remains true. |

The limitations below concern the requirements of this project. They are an interpretation of the reviewed scope, rather than evidence that the approaches cannot be extended.

### 2.2. Findings from the recommended studies

GraphCoder constructs statement-level Code Context Graphs using control flow, control dependence, and data dependence. It uses coarse-to-fine retrieval to find code context for completion. This supports using structure rather than text similarity alone. The maintenance problem here is different: a graph or retrieved snippet does not itself identify which previously stored description must be replaced after a revision. GraphCoder's completion-oriented evaluation does not establish the correctness or cost of that replacement lifecycle. [GraphCoder paper](https://arxiv.org/html/2406.07003v2)

CodePlan combines incremental dependency analysis, change impact analysis, and adaptive planning to coordinate repository-wide edits. It explicitly updates its dependency graph as code changes. Therefore, incremental repository analysis cannot be claimed as a new contribution of this thesis. CodePlan is a useful foundation for change propagation, while this project concerns persistent memory records and their successors. The proposed extension must account for memory-specific evidence, uncertainty, version history, and the correctness of replacement content. [CodePlan paper](https://arxiv.org/html/2309.12499v1)

RepoScope constructs a Repository Structural Semantic Graph and uses call-chain prediction with multiple views of repository context. Its structure-preserving prompt construction aims to retain relationships between retrieved elements. This motivates dependency-aware evidence for memories about interactions among functions. However, selecting context for generation and maintaining an existing statement across revisions have different correctness conditions. The reviewed generation method does not provide the complete preserve, contradict, replace, and verify process required by this project. [RepoScope paper](https://arxiv.org/html/2507.14791v1)

One Size Does Not Fit All compares similarity-based context collection, static analysis, and navigation through an LLM. Its official conference abstract describes trade-offs between context effectiveness and computational cost and introduces Dependency Collection Rate. This supports evaluating intermediate context collection separately from final task success. The implication for CAMI is to measure maintenance decisions and their costs directly, then assess downstream use. This part of the review is based on the official conference abstract, so detailed experimental conclusions beyond that abstract are not assumed. [Official FSE 2026 abstract](https://conf.researchr.org/details/fse-2026/fse-2026-research-papers/65/One-Size-Does-Not-Fit-All-Revisiting-Code-Context-Engineering-for-Repository-Level-C)

ExpeRepair stores repair demonstrations in episodic memory and reflective insights in semantic memory. Its semantic memory already supports ADD, EDIT, and REMOVE, including removal of outdated or contradictory insights. These operations are described in Section 3.3.1 of the cited v1. Therefore, editing or correcting memory is not itself a distinction of CAMI. ExpeRepair updates insights from repair trajectories. CAMI instead proposes to trigger maintenance from repository changes, assess specific claims against checkable source evidence, and preserve an explicit predecessor-to-successor relationship with verification records. This is a proposed difference in update trigger, evidence, and version traceability, not a claim that ExpeRepair lacks memory revision. [ExpeRepair v1, Section 3.3.1](https://arxiv.org/html/2506.10484v1)

### 2.3. Additional closely related work

RepoCoder alternates similarity-based retrieval and generation for repository-level completion. It provides a useful basic retrieval approach. CAMI can complement such a retriever by supplying memory with explicit evidence and maintenance status. The intended contribution concerns the lifecycle of stored knowledge rather than a new similarity retrieval algorithm. [RepoCoder paper](https://aclanthology.org/2023.emnlp-main.151/)

A-MEM creates structured notes, links related memories, and allows new memories to update attributes of existing ones. Consequently, memory evolution itself is not new. The narrower opportunity considered here is to ground updates in identifiable repository changes and checkable source evidence. The proposed evaluation must test whether such grounding improves the reliability and cost of maintaining repository-specific claims. [A-MEM paper](https://arxiv.org/abs/2502.12110)

Anand's recent preprint is the closest work on stale coding-agent memory. It distinguishes change impact from falsification of an individual claim and evaluates claim-relative judgments against executable evidence. This directly limits the novelty of the original invalidation proposal. The intended contribution now concerns verified replacement and longitudinal maintenance, including incomplete provenance and the cost of keeping useful knowledge available. Claim-relative invalidation is treated as prior work. The paper also identifies a dataset risk: current tests on a passing mainline may provide few examples of old assertions becoming false. Historical assertions must remain fixed when testing for such changes. [Anand paper](https://arxiv.org/html/2609.25130v1)

### 2.4. Intended contribution

The resulting research gap is narrower than a general claim that existing tools ignore repository evolution. The project will investigate whether a repository-grounded memory lifecycle can combine selective checking with verified replacement, while preserving history and managing incomplete evidence.

The candidate contribution concerns selection of affected claims under incomplete provenance, safe reuse of prior verification when its evidence remains equivalent, and the total cost of preserving, checking, replacing, and publishing memory. Deterministic extraction of a new signature is an implementation component, not the proposed novelty. The evaluation follows claim versions through repository changes and measures stale exposure, restoration of current knowledge, and full lifecycle cost against simpler maintenance rules. Whether this combination offers an advantage remains an empirical question.

## 3. Work completed

### 3.1. Structured claims and reproducible research execution

An executable prototype named CAMI has been implemented. Its research engine represents memory as structured claims with repository identities, evidence anchors, supporting revisions, dependencies, and validation states. It records selection decisions separately from validation outcomes. Carried claims retain their previous validation revision rather than appearing newly checked.

Seven policies are available: keep all memory, clear all memory, invalidate by file, invalidate by symbol, validate every claim, selectively validate by file, and selectively validate by symbol. Comparing direct invalidation with validation after the same selection helps distinguish the effects of selection precision and truth checking.

The engine writes claims, provenance, selections, validations, state transitions, and cost records as experiment artifacts. Policies do not receive child truth labels. Evaluation is a separate operation. Protocol freezing and annotation tools are implemented, but their existence does not mean that the final scientific dataset has been approved or evaluated.

### 3.2. Repository indexing and change analysis

The research implementation uses Git snapshots and Python AST analysis to compare definitions, syntactic signatures, imports, and supported dependency relations. Cached analysis can reuse unchanged source blobs. Dependency analysis remains partial because dynamic behavior and unresolved bindings cannot generally be captured by the supported static analysis.

A separate product interface supports definition search in Git revisions and live working trees, including Python, JavaScript, JSX, TypeScript, and TSX. It reports ambiguity and partial coverage. Persistent index generations support reuse across processes. This broader interface provides an integration platform, while the research pilot reported below remains a Python experiment. Multi-language support is not evidence that the scientific result generalizes across languages. Working-tree capture reports a verified interval of reads rather than an atomic filesystem snapshot, so changes after that interval remain possible.

### 3.3. Persistent memory and background reconciliation

The product prototype stores immutable record revisions, checks, source evidence, and history in SQLite-backed storage. Its CLI supports context retrieval, registration of a memory, explicit updates, history inspection, and refresh. A background watcher reconciles memory with repository changes.

Two structural predicates are automatically checked: exact symbol existence and equality of a supported syntactic signature. Predicate-specific fingerprints allow a previous result to be carried when the relevant structural inputs remain equivalent. For example, changing a function body can preserve an existence or signature check. The check identity and timestamp remain unchanged, making reuse visible.

Free-text notes remain manual assertions. Source changes make them require explicit review, and returning to old source bytes does not automatically approve the note. Explicit updates create new record revisions, but the current prototype does not automatically generate corrected prose or infer a successor after a move or rename.

### 3.4. Validation and evidence safeguards

Structural validation distinguishes supported, contradicted, and insufficient-evidence outcomes. Confirmed deletion requires evidence of absence in the captured scope. Exclusion, parser failure, and unresolved identity do not establish deletion.

For executable behavioral claims, an isolated probe mechanism has been implemented. The original assertion and environment are recorded. Repeated assertion failures can contradict a claim. Import failures, collection errors, timeouts, and inconsistent outcomes indicate insufficient evidence. This mechanism has been exercised on a finite Click smoke probe, as described in Section 4.4.

Development checks cover state persistence, immutable history, uncertainty before context retrieval, preservation of a signature check after a body edit, and deletion evidence after watcher restart. These are engineering checks, not independent scientific annotation or evidence of automatic correction. No new application test suite or performance benchmark was run to prepare this report.

### 3.5. Completion status relative to co-evolution

| Component | Status at this report |
| --- | --- |
| Structured claims, evidence, and change-aware selection | Implemented. |
| Structural revalidation and withholding | Implemented. |
| Persistent revisions and explicit memory updates | Implemented. |
| Background reconciliation and carried checks | Implemented for supported product predicates. |
| Isolated behavioral probes | Implemented, with limited environment evidence. |
| Automatic successor generation and verification | Proposed next stage. |
| Automatic transfer across moves or renames | Proposed, subject to evidence and ambiguity controls. |
| Independent main-dataset evaluation | Pending. |
| Demonstrated improvement in agent task performance | Pending. |

The research engine currently evaluates fixed claim cohorts. The product interface provides persistent memory operations. These two components are related infrastructure, but they do not yet constitute an evaluated automatic co-evolution method.

## 4. Preliminary results

The results below summarize preserved development experiments; preparing and revising this report did not rerun them. Operational results, synthetic correctness checks, and independently labeled real-repository results have different evidential strength. The last category is not yet available. The populations, measurement procedures, and limitations are described alongside each result. Measurements from different experiments and machines are not pooled.

### 4.1. Real Click pilot exposed excessive fallback

The development pilot uses 12 non-merge first-parent transitions ending at Click 8.1.8. Ten top-level function-existence claims were sampled from each parent with seed 42, giving 120 claim-transition observations. Claim generation used parent source before child inspection. Seven policies produced 84 policy runs.

Under the original conservative protocol, both file-based and symbol-based validation selected all 120 claims, matching exhaustive validation. Unresolved dependencies triggered fallback in all 120 selection decisions even though the claims concerned syntactic existence. Only five decisions also reported changes to the subject file and anchor file. These reasons overlap and do not represent additional claims. The pilot therefore demonstrated no reduction in validation calls under that protocol. Independent child labels were not produced, and the adjacent transitions form one episode cluster. The result cannot establish stale-exposure or retention rates for a wider population.

The main lesson is that evidence requirements should depend on the claim. A function's syntactic existence does not require resolving every call inside its body. Conversely, a behavioral description may depend on those calls and on runtime conditions. A single dependency rule can cause excessive checking for one claim type while remaining necessary for another.

### 4.2. A development extension reduced checking, without establishing a speed advantage

Protocol 1.1 narrows selection for exact structural claims without explicit dependencies. It retains fallback for known incomplete provenance, analysis limitations, and unavailable claims. Behavioral and prose claims retain their conservative rules. This is a separately documented development extension, rather than an unchanged repetition of protocol 1.0.

The operational comparison used three repetitions with a saved randomized schedule and seed 42. The table reports the final uncached series. Times include startup, preflight, indexing, selection, validation, artifact writes, and process termination. They are summed over the 12 transition processes per repetition, followed by the median and observed range across repetitions. Both protocol versions below use the corrected implementation, so their difference concerns the selection rule.

| Protocol | Policy | Selected and validated | Index time, s | Full process time, median [min, max], s |
| --- | --- | ---: | ---: | ---: |
| 1.0, corrected | Exhaustive validation | 120 | 6.020 | 11.213 [11.174, 11.750] |
| 1.0, corrected | File-based validation | 120 | 5.986 | 11.811 [11.732, 12.236] |
| 1.0, corrected | Symbol-based validation | 120 | 7.534 | 13.325 [12.950, 13.567] |
| 1.1 | Exhaustive validation | 120 | 5.997 | 11.289 [10.954, 11.416] |
| 1.1 | File-based validation | 5 | 5.991 | 11.637 [11.510, 11.886] |
| 1.1 | Symbol-based validation | 0 | 7.387 | 12.977 [12.872, 13.371] |

The reduced number of checks did not make the selective policies faster than exhaustive validation in this workload. For corrected protocol 1.0, the 120 structural validator calls under exhaustive validation took approximately 0.0363 seconds. Indexing took approximately 6.020 seconds and preflight took 3.376 seconds. Avoiding these inexpensive checks could not remove the dominant costs.

These historical measurements were recorded on one macOS arm64 machine using Python 3.12.14. Runs were sequential. An uncached run started with an empty application cache; the operating-system file cache and other application load were not controlled. The ranges are descriptive, not confidence intervals. Three repetitions provide descriptive observations, not a strong performance comparison. The zero-check result is not independently established zero stale exposure.

### 4.3. Controlled structural replay demonstrated selective checking and recovery

A separate synthetic experiment uses four fixed claims about two functions and six authored repository transitions. The claims assert existence and signature `(x)` for `f` and the unchanged control `stable`. Expectations were authored before CAMI ran. A tokenizer-based oracle checks actual Git blobs for this restricted fixture without invoking CAMI's production indexer or validator. All 28 observations agree with the authored expectations: four initial parent observations and 24 observations across the six transitions.

The experiment compares exhaustive validation, symbol selection with known incomplete provenance, and symbol selection after a restricted parent-only provenance preparation step. The preparation establishes the required support for the accepted synthetic structural subset and finishes before child commits are created. It does not authorize real or held-out data.

| Repository transition | Exhaustive | Incomplete provenance | Prepared structural provenance | Outcome for claims about `f` |
| --- | ---: | ---: | ---: | --- |
| Unrelated file changes | 4 | 4 | 0 | Previous checks carried. |
| Function body changes | 4 | 4 | 2 | Both claims supported. |
| Signature changes | 4 | 4 | 2 | Existence supported, old signature contradicted. |
| Function is removed | 4 | 4 | 2 | Both claims contradicted. |
| Binding becomes ambiguous | 4 | 4 | 2 | Both have insufficient evidence. |
| Original code returns | 4 | 4 | 2 | Both claims supported and available again. |
| Total | 24 | 24 | 10 | Fourteen validation events avoided. |

Exhaustive validation and incomplete-provenance selection each produced 19 supported, three contradicted, and two insufficient-evidence results across one sequence. The prepared variant produced five supported validation results, the same three contradictions and two insufficient-evidence results, and 14 carried states without new validation events. These are synthetic results with authored expectations, not a population accuracy estimate.

Each variant ran five times in rotating order without a shared verdict cache. All 15 processes exited successfully. This fixture used Python 3.12.3 on a two-CPU Linux environment, separate from the real-pilot timing machine. Full CLI medians were 0.408 seconds for exhaustive validation, 0.401 seconds with incomplete provenance, and 0.356 seconds after preparation. Their respective ranges were [0.351, 0.422], [0.375, 0.446], and [0.340, 0.407] seconds. The ranges overlap. Preparation required approximately 0.294 additional seconds, excluded from the reported runtime of each variant. No speedup is established.

The replay demonstrates contradiction handling, uncertainty handling, and recovery after a revert. It does not demonstrate generation of a replacement signature. Reappearance of a previously supported claim is a different operation from creating a verified successor.

### 4.4. Behavioral environment feasibility

A separate Click environment pilot executed one fixed `CliRunner` echo probe three times on each parent and child of the 12 pairs. All 72 executions completed, producing 24 combined supported outcomes: 12 parent and 12 child results. The recorded container profile used Python 3.12.12, two CPUs, 2,048 MiB memory, a 128-process limit, a 60-second timeout, and read-only source mounts. This demonstrates feasibility for that finite probe. It does not establish compatibility with every historical test suite, the correctness of other behavioral memories, or independent child truth labels.

### 4.5. Main-dataset preparation and provenance audit

A larger candidate dataset has been prepared for Click, Requests, and pytest. The audit covers 600 main candidates and 30 initial claims for three replay sequences.

| Claim type | Main candidates | Initial replay claims |
| --- | ---: | ---: |
| Symbol existence | 240 | 12 |
| Syntactic signature | 240 | 12 |
| Behavioral probe | 60 | 3 |
| Prose description | 60 | 3 |
| Total | 600 | 30 |

The audit verified recorded subjects and anchors for all 630 candidates and the recorded hashes of 63 frozen probes. However, every candidate remained unreviewed and marked with known incomplete provenance. No explicit dependencies had been recorded. Valid anchors establish that evidence exists at the stated location. They do not establish that all necessary support has been captured. Static unresolved references occurred within the recorded support of all 630 candidates and globally in all 63 parent groups. Their presence does not show that every structural predicate depends on them or justify clearing an incomplete-provenance flag.

The 30 replay claims are initial records, not 300 completed child observations. The intended ten-transition replay evaluation remains future work. Prose candidates are outside the current offline evaluated cohort because the optional LLM validator is not implemented. Admission requires a predicate-specific support criterion, resolution of known provenance omissions, independent parent confirmation and provenance review, child assessment, and a final protocol freeze. Behavioral candidates additionally require feasible historical environments. Passing anchor and hash checks alone does not establish main-dataset quality.

### 4.6. What the preliminary results establish

The work establishes an executable maintenance platform and identifies two constraints on the research design. First, conservative uncertainty can eliminate the selectivity of an incremental method. Second, reducing validator calls is insufficient when indexing and evidence preparation dominate total cost.

It does not yet establish reliable automatic correction, lower total cost on representative real workloads, or improved coding-agent performance. The next experiment must test replacement quality and measure all maintenance stages, rather than relying on validation counts alone.

## 5. Proposed co-evolution technique

### 5.1. Claim versions and evidence obligations

The proposed method extends CAMI with claim families. A family represents a stable descriptive question, such as the current syntactic signature of a particular function. Its versions contain answers supported at particular repository snapshots. A successor remains in the same family only when its subject relationship and descriptive scope are justified.

Each version will record its content or predicate, subject identity, supporting snapshot, evidence references, validation result, and predecessor relationship. A record will also identify whether it describes current implementation, expresses a requirement, or preserves historical experience. These roles prevent a correction mechanism from silently weakening a test or rewriting history.

Evidence obligations depend on the predicate. Exact existence requires supported identity and sufficient coverage of the relevant source scope. A syntactic signature requires the complete normalized declaration. A behavioral claim requires executable evidence with a defined environment and scope. A prose responsibility statement may require multiple sources and review. Missing obligations trigger uncertainty or broader verification.

### 5.2. Incremental maintenance procedure

The intended procedure has the following steps:

1. Capture the new repository snapshot and update changed index fragments. Reuse unchanged artifacts where their identities and analyzer versions match.
2. Map changed entities and evidence to affected memory. Include relevant relationships from both old and new repository views so deleted dependencies are not overlooked.
3. Preserve records whose relevant inputs remain equivalent. Record a carry decision without inventing a new verification event.
4. Revalidate affected records and distinguish support, contradiction, and insufficient evidence.
5. For a contradicted descriptive record, construct a successor candidate from current evidence. Extract exact structural values deterministically where possible. Defer unsupported semantic rewrites or ambiguous subject mappings.
6. Verify the candidate against its evidence. Publish it as the current version only after successful verification, and retain the previous version with its contradiction evidence.
7. If no justified replacement is available, withhold the current claim. Confirm retirement only when its scope and the absence of a supported successor justify that decision.

The lifecycle below is the proposed design. Automatic successor construction and publication are not implemented yet.

```mermaid
flowchart TD
    A[Repository update and evidence capture] --> B[Find affected memory]
    B --> C{Relevant evidence equivalent?}
    C -->|Yes| D[Carry previous supported version]
    C -->|No or uncertain| E[Validate existing version]
    E -->|Supported| F[Record current verification]
    E -->|Insufficient evidence| G[Withhold and request more evidence]
    E -->|Contradicted| H[Preserve contradiction and old version]
    H --> I[Construct descriptive successor candidate]
    I --> J{Candidate verified?}
    J -->|Yes| K[Publish successor with evidence and history]
    J -->|No| G
```

### 5.3. Correction from contradiction evidence

For a supported signature predicate, the same observation can expose a contradiction and provide the candidate replacement. If the stored signature is `(name)` and the current parsed signature is `(name, *, role="user")`, the new structural value supplies a precise correction. Verification must still check source identity, coverage, ambiguity, and the current snapshot before publication.

A responsibility claim is harder. Evidence that `UserService.validateUser` disappeared does not establish that `AuthService.validateToken` now performs the same responsibility. Name similarity or code similarity can nominate candidates, but neither proves equivalence of responsibility. Such cases require stronger relationship evidence, a targeted test, or explicit review. The first automatic corrector will therefore support exact structural updates before broader semantic memory.

Requirements and frozen behavioral assertions remain fixed during contradiction detection. A failing test may expose an application regression. Updating the test's expected result would erase the evidence that the method is supposed to measure.

### 5.4. Scope of the next implementation

The first co-evolution increment will add verified successor records for descriptive signatures on unambiguous subjects. It will preserve the original record, store the observed new value, and publish a linked successor through the existing versioned storage. Moves, renames, and semantic summaries will initially produce candidates requiring additional evidence or review.

For these narrow claims, rereading changed function declarations may be sufficient to produce the right new values. The experiment will include that simple alternative explicitly. An updated index answers what the declaration currently contains. The additional research question is which stored claims depend on that evidence, whether incomplete provenance permits safe reuse of an earlier check, and whether selective maintenance reduces the full cost of producing available, verified memory with version history. If rereading changed declarations achieves the same quality and lower cost, the experiment will report that result. Broader claims of benefit will require evidence beyond signature extraction.

This scope makes the contribution testable within the thesis schedule. Automatic prose rewriting and general responsibility transfer remain extensions unless a bounded evaluation becomes feasible. Changes to the evaluation protocol will receive a new version before held-out execution. Earlier fixed-cohort results will remain separate.

## 6. Updated evaluation design

### 6.1. Separate detection from replacement

Two evaluation tracks are needed. The first retains the original fixed claims across revisions and measures selection, contradiction detection, withholding, and recovery. The second follows claim families and assesses whether newly published successors correctly describe the current repository.

This separation prevents a metric error. Replacing a false signature with a new true signature does not make the original statement true. Original-claim accuracy remains measured against the original statement. Current-knowledge availability is measured against independently assessed current answers for the family.

### 6.2. Baselines

The existing seven policies remain useful for the fixed-claim track. The replacement track adds the following comparisons, which are not implemented or evaluated yet:

| Baseline or method | Purpose |
| --- | --- |
| Keep existing memory | Measures accumulated stale information without maintenance. |
| Clear memory, then explore when needed | Measures the cost of abandoning reuse. Fresh exploration is counted. |
| Selective invalidation without replacement | Tests whether correction restores useful knowledge beyond withholding. |
| Exhaustive revalidation without correction | Isolates selection from checking every existing record. |
| Exhaustive revalidation with the same corrector | Isolates selective maintenance from the replacement mechanism. |
| Reread changed declarations | Reparses changed source files, refreshes stored descriptive signatures for their affected declarations, and applies the same successor checks and history rules. It does not use claim-specific dependency selection. |
| Full reconstruction | Recreates the same bounded memory scope from current source and measures its complete cost. |
| Proposed selective co-evolution | Combines selection, verification, and supported replacement. |

Full reconstruction will use the same target questions and output scope as selective co-evolution. If an LLM is used, its model, prompts, and evidence and token budgets will be fixed. Revalidating all existing claims is not equivalent to constructing new content, and clearing memory is not an unmeasured rebuild.

The changed-declaration baseline will receive the same captured snapshots and analyzer, reuse unchanged file artifacts, and compare exact identities and normalized declarations in changed files. It will refresh matching descriptive records when their values change, preserve unchanged values, and withhold ambiguous or unsupported cases. It will use the same absence checks and successor-publication contract as CAMI. Indexing, matching, verification, and publication costs will all be counted. Existing `file_validate` and `symbol_validate` can select and check old claims, but neither generates their new content. They do not already implement this baseline.

The comparison will vary provenance completeness using a declared development-defined procedure. Known omissions will remain visible to policies, while deliberately hidden omissions will be recorded only for evaluation. Ablations will compare claim-specific selection and safe carry rules with the simpler baseline under matched correctness and publication rules. This separates benefits of evidence-sensitive selection from those of merely keeping an index current.

### 6.3. Data collection and independent assessment

Click remains development data. Requests and pytest are planned held-out repositories, subject to historical-environment feasibility. Related transitions and duplicated histories will stay within the same split. Chronological and change-enriched samples will be reported separately because their stale-claim prevalence can differ.

Claims will be confirmed against parent source before child judgments. Annotators will assess original claims and successor candidates using source evidence and reproducible probes, without seeing CAMI's verdicts. At least 20 percent of the labeled sample will receive a second independent assessment before adjudication. Agreement and the amount of uncertain ground truth will be reported. If independent review resources are insufficient, the evaluated scope will be reduced and the limitation disclosed.

The reverse boundary also applies. Held-out child labels and correct successor targets will be inaccessible to rule tuning, prompt design, threshold selection, provenance-closure design, and baseline configuration before the protocol is frozen. These decisions will use development data only. Evaluation answers will be kept in separate artifacts and supplied only to scoring after the frozen configurations produce their outputs. Runtime methods may read the current repository evidence allowed by the protocol, but not its annotated answers. Any methodological change motivated by held-out results will be reported as exploratory and require a new, untouched holdout for confirmatory evaluation.

The existing 600 candidates are a preparation target, not a promise of 600 admitted observations. The offline core contains 480 structural candidates. Up to 60 behavioral candidates may be admitted after environment validation. The 60 prose candidates remain outside automatic offline evaluation unless a separately specified validator and review process are available.

Correction evaluation will add independently checked successor targets for admitted descriptive claims. Cases should include signature changes, body-only controls, deletion, ambiguity, restoration, and supported subject relocation. Historical probes will preserve the old assertion. Scenarios with no valid successor will remain explicit so the corrector is not rewarded for fabricating a replacement.

### 6.4. Measures

For original claims, the unit is a claim at a repository transition in the fixed admitted cohort. Selection recall is the number of independently contradicted claim-transition observations selected for revalidation divided by all independently contradicted claim-transition observations, including contradicted claims the selector misses. It does not use all selected claims as its denominator. Stale exposure is the fraction of ground-truth-contradicted original claims that remain retrievable. Valid retention is the fraction of ground-truth-supported original claims that remain retrievable.

Uncertainty coverage is the fraction of admitted claim-transition observations for which the method explicitly records uncertainty and withholds the claim. Its denominator is the entire fixed admitted cohort, including carried and unselected observations. Method uncertainty includes `insufficient_evidence` and a pending required check. The fraction of independent labels marked uncertain will be reported separately over that same cohort. Uncertain ground truth is excluded from binary truth metrics, but its count remains in the outcome table. Zero denominators are reported as not applicable.

For the replacement track, the proposed primary measures are:

- Replacement precision: independently supported published successors divided by all published successors with assessable ground truth.
- Replacement coverage: contradicted descriptive families receiving a correct successor divided by contradicted families for which independent assessment establishes a valid successor.
- Current-knowledge availability: families with a retrievable supported current answer divided by families for which a current answer is established.
- Unnecessary replacement: supported original descriptions replaced without a content change justified by current evidence.
- Total restoration delay: time and repository transitions from the first repository version where the old claim becomes false to publication of a supported current replacement. Detection delay and correction delay are reported separately below.
- Incorrect retirement: families retired despite an independently supported current answer.

Incorrect or unassessable published content will be reported separately. Cases without an established successor will not be silently excluded from the overall outcome table. This prevents high apparent precision through excessive withholding or narrowing the denominator.

For each staleness episode, independent ground truth identifies `t_false`, the first false repository version after a supported version. `t_detect` is when the method first records the contradiction, and `t_restore` is when a supported successor becomes retrievable. Detection delay is `t_detect - t_false`, correction delay is `t_restore - t_detect`, and total restoration delay is `t_restore - t_false`. Each quantity is reported in replay transitions and, where a controlled update-arrival clock is available, elapsed time. Historical commit timestamps are not treated as measurements of processing latency. If sparse sampling cannot locate the first false version, the onset is interval-censored and is not replaced by the later detection time.

Every eligible staleness episode remains in the results. Undetected episodes are right-censored at the observation horizon for detection and restoration. Detected but uncorrected episodes are right-censored for correction and restoration. The censoring horizon is a lower bound on unresolved delay, not a completed delay. Counts, follow-up duration, and the fraction restored by fixed horizons accompany any completed-case delays. If supporting code returns before correction, the episode closes as revert recovery, with its elapsed duration and detection status retained. Confirmed retirement and cases with no justified successor are separate outcomes. A late detector cannot improve the primary delay merely by shortening its measured correction stage.

Costs will include initial indexing, incremental indexing, evidence preparation, revalidation, successor construction, successor verification, storage work, and agent exploration. Token use and paid cost will apply only to experiments that actually invoke an LLM. One-time preparation costs will be reported separately and included in observed amortized comparisons.

### 6.5. Experiment controls and interpretation

The final protocol will fix cohort admission, provenance rules, correction scope, baselines, analyzer versions, settings, and metrics before held-out runs. Timing comparisons will use at least five interleaved repetitions, distinguish fresh and warm application caches, and verify successful output inside the measured path. End-to-end results will accompany component costs.

Paired uncertainty estimates will use episode clusters rather than treat related claims as independent observations. Repository-specific results will accompany aggregates. The three planned replay sequences remain exploratory and will be shown separately. They do not provide a large independent sample for precise generalization claims.

If the study contains too few genuine contradictions, the report will state that limitation rather than infer reliability from an absence of observed failures. The secondary localization experiment will use fixed tasks, prompts, retrieval budgets, and agent settings. Full issue-resolution performance remains outside the core scope.

## 7. Limitations and research risks

The main unresolved risk is evaluation validity. The larger candidate dataset lacks independent child labels and accepted provenance. Existing operational artifacts must not be presented as final evidence of accuracy. The immediate response is to complete a smaller independently assessed development cohort before expanding the experiment.

Static analysis is incomplete, especially for dynamic bindings and runtime behavior. Predicate-specific evidence obligations can reduce unnecessary fallback, but they must not conceal missing support. Unsupported constructs will produce uncertainty, and provenance omissions will be evaluated explicitly.

Automatic correction can produce a fluent but incorrect replacement. Deterministic structural extraction limits this risk for the first implementation. Broader semantic correction will require a separately justified verifier and independently judged outputs. Current repository behavior alone does not authorize changing a requirement.

The preliminary pilot also shows a cost risk. Cheap structural validators leave little time to save, while index capture and evidence preparation can dominate. The final analysis may find a benefit only for larger memories, repeated updates, or more expensive checks. A result showing no advantage in the tested setting remains a valid outcome.

Finally, Python development data and a small number of repositories constrain generalization. The JavaScript and TypeScript product support demonstrates engineering feasibility, but it is not part of the current scientific evidence. Optional LLM-based prose validation and downstream agent experiments will not displace the core replacement evaluation.

## 8. Updated research plan

The original schedule reserved late October for impact analysis and November for validation and refresh. Much of that infrastructure now exists. The revised plan shifts effort toward explicit correction, independent assessment, and longitudinal evaluation. The dates below are proposed project milestones, not confirmed university deadlines.

| Period in 2026 | Planned work | Deliverable and completion condition |
| --- | --- | --- |
| 28 October to 3 November | Discuss the revised problem and closest prior work with the advisor. Define claim families, descriptive scope, successor acceptance, and the changed-declaration baseline using development data only. | Revised research specification with explicit novelty boundaries, delay definitions, and manually checked development examples. |
| 4 to 16 November | Implement deterministic signature successors, the changed-declaration baseline, verification, immutable history, and publication. Begin independent development annotation and isolate held-out answers from method development. | End-to-end cases with persisted predecessor and successor evidence, comparable baseline behavior, and separate evaluation-answer storage. |
| 17 to 30 November | Complete feasible parent and provenance review, validate historical environments, and have independent annotators prepare held-out child labels and successor targets separately from the method developers. | Final cohort and split, recorded exclusions, and a hashed frozen protocol before developers access held-out answers or scoring. Held-out agreement is reported during evaluation. |
| 1 to 10 December | Run baselines and selective co-evolution on held-out pairs and replay sequences. Record complete maintenance costs. | Paired claim and family results, verified raw artifacts, and repeated end-to-end timing measurements. |
| 11 to 17 December | Analyze errors, provenance completeness, replacement quality, and cost limits. Run localization only if core results are complete. | Results tables, representative failure cases, uncertainty analysis, and a bounded statement of findings. |
| 18 to 31 December | Complete thesis writing, prepare the reproducibility package, and revise after advisor feedback. | Thesis draft, final research artifacts, and documented limitations. |

Literature review and writing will continue throughout these stages. If annotation or historical environments take longer than expected, the priority will be a smaller complete structural co-evolution study. Behavioral expansion and localization will follow only after the core experiment is complete. Automatic prose correction will remain future work if it cannot receive a credible evaluation within the schedule.

The next advisor meeting should resolve the adequacy of descriptive structural correction as the initial thesis scope, the required independent annotation resources, and whether to include the secondary localization experiment.

## References

1. Wei Liu et al. 2024. *GraphCoder: Enhancing Repository-Level Code Completion via Coarse-to-fine Retrieval Based on Code Context Graph.* ASE 2024. The linked preprint uses the title *GraphCoder: Enhancing Repository-Level Code Completion via Code Context Graph-based Retrieval and Language Model.* [Paper](https://arxiv.org/abs/2406.07003)
2. Ramakrishna Bairi et al. 2023. *CodePlan: Repository-level Coding using LLMs and Planning.* arXiv:2309.12499. [Paper](https://arxiv.org/abs/2309.12499)
3. Yang Liu et al. 2025. *RepoScope: Leveraging Call Chain-Aware Multi-View Context for Repository-Level Code Generation.* arXiv:2507.14791. The reviewed HTML version is titled *Enhancing Repository-Level Code Generation with Call Chain-Aware Multi-View Context.* [Paper](https://arxiv.org/abs/2507.14791)
4. Yichen Li et al. 2026. *One Size Does Not Fit All: Revisiting Code Context Engineering for Repository-Level Code Generation.* FSE 2026. [Official abstract](https://conf.researchr.org/details/fse-2026/fse-2026-research-papers/65/One-Size-Does-Not-Fit-All-Revisiting-Code-Context-Engineering-for-Repository-Level-C)
5. Fangwen Mu et al. 2025. *ExpeRepair: Dual-Memory Enhanced LLM-based Repository-Level Program Repair.* arXiv:2506.10484. [Paper](https://arxiv.org/abs/2506.10484)
6. Fengji Zhang et al. 2023. *RepoCoder: Repository-Level Code Completion Through Iterative Retrieval and Generation.* EMNLP 2023, pp. 2471–2484. [Paper](https://aclanthology.org/2023.emnlp-main.151/)
7. Wujiang Xu et al. 2025. *A-MEM: Agentic Memory for LLM Agents.* NeurIPS 2025. arXiv:2502.12110. [Paper](https://arxiv.org/abs/2502.12110)
8. Atul Anand. 2026. *Impact Is Not Invalidation: Ask About the Claim, Not the Diff.* arXiv:2609.25130, preprint. [Paper](https://arxiv.org/abs/2609.25130)
