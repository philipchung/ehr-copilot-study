# Secondary Workflow Spec

## Purpose

This document defines the canonical lifecycle model for secondary reviewer role slots:
Anes-B, Anes-C, and Anes-D.

The lifecycle subject is a role slot, not a task row. A case always has conceptual B/C/D
slots, even when a task row is missing, unassigned, assigned, terminal, or internally
inconsistent. The core question is:

```text
What is true for Case X's Anes-B/C/D slot, and what should admin/reviewer surfaces do with
that truth?
```

This document replaces fragmented UI/read-model inference with backend-owned slot facts,
release policy, command checks, and lifecycle findings.

This spec complements:

- [Admin Cases Workspace Spec](ADMIN_CASES_WORKSPACE_SPEC.md)
- [Task Ownership, Work Artifact, and Restriction Spec](TASK_OWNERSHIP_AND_RESTRICTION_SPEC.md)

When this document conflicts with older `release_action`, `release_eligibility`,
assignment concern, protocol-deviation, or B/C/D ownership language in the admin workspace
spec, this document is the newer source of truth.

## Scope

In scope for the core MVP:

- Anes-B/C/D role slots only.
- Scalar slot facts for current live ownership, work state, concern state, and lifecycle
  findings.
- Release affordance projection through a dedicated release policy.
- Admin-facing lifecycle findings for task detail, case cards, live rows, and release/bulk
  release surfaces.
- Blocking integrity finding detection for ownership/artifact/assignment drift.
- Explicit command-check helpers for detail/modal mutation surfaces.

Out of scope for the core MVP:

- Anes-A lifecycle modeling.
- A new event-sourced persistence model.
- Core planner overlay modeling.
- Core dashboard/focus count migration.
- Core case explorer filter migration.
- Broad lifecycle restriction state.
- Full command-enumeration projection for list rows.
- Full operator-confirmable integrity repair UI/API.
- Admin closure/resolution of protocol deviations.

Deferred adapters may add protocol deviation projection, planner preview overlays, case
explorer filters, dashboard/focus counts, and richer repair/operator workflows after the
core slot facts and policies are stable.

### Deferred Lifecycle Query Projection

Stage 2 keeps exact list/detail behavior by resolving lifecycle payloads for bounded key sets
and by sharing the existing case-action SQL predicates for backend-owned case filters and
dashboard buckets. This is not the final Stage 3 query model.

Stage 3 is split into two explicit steps:

- **Stage 3a: contract/provider.** Define the lifecycle query projection row contract, derive
  it from canonical slot facts plus adapter findings, and use it where bounded in-memory
  lifecycle filtering is already accepted. This step is complete when production bounded
  filters use query projection membership semantics instead of primary-code summaries.
- **Stage 3b: query-surface migration.** Add a SQL-queryable or materialized lifecycle summary
  so broad case explorer, dashboard/focus, and block summary surfaces can filter, count, sort,
  and paginate from the same lifecycle semantics without Python full-result scans.

Stage 3a defines a lifecycle-backed query projection for secondary role slots. Stage 3b should
make this contract queryable with indexed or materialized columns for:

- `case_id`
- `role`
- `task_uuid`
- `visible_finding_status`: `none`, `action_required`, or `blocked`
- `visible_primary_finding_code`
- `visible_finding_categories` from the admin-visible finding summary
- `public_admin_action_status`: `none`, `needs_reassignment`,
  `assignment_concern_escalated`, or `protocol_deviation`
- `public_lifecycle_issue_status`: `none` or `visible`
- `has_visible_lifecycle_finding`
- `has_visible_lifecycle_action`
- visible boolean filter flags needed by public admin buckets:
  needs reassignment, escalated assignment concern, protocol deviation, blocking
  integrity, and generic lifecycle issue
- `internal_finding_status`: `none`, `action_required`, or `blocked`
- `internal_primary_finding_code`
- `internal_finding_categories` from all canonical facts and query-adapter findings
- `internal_admin_action_status`: `none`, `needs_reassignment`,
  `assignment_concern_escalated`, `protocol_deviation`, or `lifecycle_issue`
- `internal_lifecycle_issue_status`: diagnostic issue state such as `hidden` when an
  internal finding exists but is not public-admin actionable
- `has_internal_lifecycle_finding`
- `has_internal_lifecycle_action`
- internal boolean diagnostic flags for needs reassignment, escalated concern, protocol
  deviation, blocking integrity, pending reviewer concern, and generic lifecycle issue
- `visible_admin_action_sort_priority` for public action-first result ordering

Use explicit visible/public and internal names. Do not add generic aliases such as
`finding_status`, `primary_finding_code`, `admin_action_status`,
`has_any_lifecycle_finding`, `all_categories`, or unqualified `has_reassignment` flags to
the materialized query projection contract.

The query projection must be parity-tested against `secondary_lifecycle_payloads_for_keys` for
reassignment, escalated concern, pending reviewer concern, protocol deviation, ownership drift,
artifact drift, duplicate active assignments, and missing current pointers. Once available,
case explorer filters, live task workspace `admin_action` filters, dashboard/focus buckets, and
block summary counts should join or aggregate through this projection instead of reimplementing
lifecycle predicates or scanning all candidate rows in Python.

Stage 3b provides this surface through persisted `SecondaryWorkflowQuerySummary` rows. Broad
admin reads must repair missing or stale candidate summaries before applying lifecycle-backed
admin-action filters, counts, pagination, or summaries. Read repair is part of the backend
contract, not a best-effort cache: the first filtered read after a migration, mutation, or summary
schema version change must return exact results and durably persist the repaired summaries in the
route transaction. Case explorer, dashboard/focus buckets, block summary counts, and live task
workspace filters must not fall back to frontend filtering, page-local summaries, or bounded
candidate scans for correctness.

The first implementation step defines this row contract in
`services/secondary_workflow_lifecycle/query_projection.py` and derives it from canonical
`SecondaryRoleSlotFacts` plus explicit query-adapter findings. `SecondaryRoleSlotProjection`
may be used only as a parity-test input; query projection construction must recompute
visibility from facts using the admin public-bucket context so reviewer-facing or diagnostic
projections cannot change public filter semantics.

The second implementation step adds a resolver-backed provider in
`services/secondary_workflow_lifecycle/query_provider.py`. It builds query projections directly
from canonical slot facts and task-level protocol adapter findings without invoking release
policy. Case-level protocol deviations are returned separately and must not be forced into slot
projection rows.

Task-level protocol findings are created only by
`services/secondary_workflow_lifecycle/protocol_deviation_adapter.py`. The adapter accepts
already-resolved `SecondaryRoleSlotFacts`, queries canonical protocol events once for the batch,
and returns a deliberately split result:

- `findings_by_key`: task/slot adapter findings keyed by `SecondaryRoleSlotKey`
- `case_level_protocol_case_ids`: case-level protocol signals that must stay outside slot
  lifecycle projection

Both lifecycle payload construction and query projection construction should consume this
adapter rather than synthesizing protocol findings independently. Payload construction must append
adapter findings as canonical lifecycle findings and run the canonical `summarize_findings`
priority table before converting to API schema objects.

Query projection public summary fields are admin-visible fields. Internal fields and
diagnostic booleans are all-finding fields so non-admin findings, such as pending reviewer
concerns, can still be counted or filtered without becoming admin-visible actions. Callers
must not treat `has_visible_lifecycle_finding = false` as proof that the slot has no
lifecycle findings; use `has_internal_lifecycle_finding` or the specific internal boolean
flags for that.

Adapter findings, including protocol deviation findings, must pass through the same
admin visibility filter as canonical facts findings before they affect visible/public
summary fields or `public_admin_action_status`. Their specific internal boolean flags may
still be all-finding diagnostics.

`query_projection_matches_slot_admin_action` must match only public admin buckets. Hidden
internal findings must not match `action_required`, `lifecycle_issue`, or any specific
public bucket. `query_case_matches_admin_action` must apply the same public-bucket semantics
across the case's secondary slot projections: `action_required` matches any public slot
action, `no_action` matches only when no slot has a public action, and `multiple` matches
only when a case has more than one distinct public action status. Hidden pending reviewer
concerns therefore match `no_action` for admin case filters while still setting internal
pending-reviewer and lifecycle-issue diagnostics.

`lifecycle_issue` is not part of the legacy `AdminTaskActionStatus` or
`AdminCaseActionStatus` enums. It is a query-projection diagnostic/future filter bucket until
an API surface explicitly exposes it. Route schemas must not accept it for case explorer before
Stage 3b. If live task workspace exposes it before Stage 3b, it must do so as a task-workspace
specific literal and must not reintroduce legacy case-row `admin_action_status` projection.

Query projection construction accepts only the admin public-bucket context
(`actor_role = admin`, no actor user, no diagnostic visibility). Diagnostic projections may
still be passed to `query_projection_from_slot_projection` as parity inputs, but the query
projection must recompute visibility from facts using the admin public-bucket context rather
than inheriting the projection's diagnostic visibility.

#### Stage 3b Implementation Plan

Stage 3b closes the broad-query gap left by Stage 3a. Stage 3a made lifecycle query projection
the canonical in-process filter contract for bounded surfaces. Stage 3b must make the same
contract cheaply queryable for broad admin surfaces that need exact counts, pagination, sorting,
and summaries without resolving every candidate case or slot in Python.

Current closure status:

**Complete for Stage 3**

- The persisted `SecondaryWorkflowQuerySummary` row contract exists and maps the
  `SecondaryRoleSlotQueryProjection` materialized fields in one place.
- Resolver-backed refresh/rebuild helpers derive summary rows from canonical slot facts plus
  shared protocol adapter findings; case-level protocol deviations remain a separate rollup
  source instead of being forced into slot rows.
- Summary query helpers own case/task admin-action subqueries and case rollups for broad readers;
  rollups use public/visible action semantics, and internal diagnostic fields do not leak into
  public `admin_action` filters.
- Missing/stale query summaries are repaired before migrated broad readers apply
  lifecycle-backed filters/counts; current case explorer, dashboard/focus/block action summaries,
  block/planner live admin counts, and live task workspace action filters use the repair/query
  summary path.
- Protocol event scope backfill has a migration path; canonical task-level events carry both
  `task_id` and `case_id`, and case-level events carry `case_id` with no `task_id`.
- Parity and refresh tests cover the materialized field contract, clean/no-target cases,
  reassignment, concerns, protocol, ownership/artifact/status drift, duplicate active assignment,
  stale/missing summaries, source invalidation, read repair, and rollup query shape. Duplicate
  active concern is documented rather than built as a normal persisted fixture because the current
  database constraint prevents two open concerns for the same artifact.
- Live task workspace public action filters use the repair/query-summary path and no longer need
  unbounded Python lifecycle scans.

**Stage 4 / Backlog Hardening**

- Add route-level query-shape expansion when broad readers or route composition change.
- Protocol compatibility reader isolation has been retired after backfill confidence; canonical
  task+case events are the normal task-level protocol read path.
- Preview-only filter cleanup is complete: planner preview filters advertise only states the
  selected preview context can produce.
- SQL-backed draft sort ranks mean database ordering and pagination over a queryable rank
  relation. The current `UNION ALL` rank subquery satisfies Phase 6 correctness; persisted or
  materialized rank storage is future performance work only if preview scale requires it.
- Continue matrix, rater summary, and task summary hardening to prove filtered-set exactness as
  those surfaces expand or change.

Keep the implementation organized in these passes when extending or auditing Stage 3b.

**Pass 1: SQL/materialized lifecycle summary contract**

Create a SQL-queryable lifecycle summary with the same public/internal field names as
`SecondaryRoleSlotQueryProjection`. The preferred implementation is a materialized table or
indexed persisted summary maintained by lifecycle mutations, assignment concern mutations,
protocol-deviation writes, and repair/backfill jobs. A pure SQL selectable/view is acceptable
only if it can express the required facts without reintroducing scattered duplicate lifecycle
logic or unacceptable query plans.

The summary must contain one row per secondary role slot that has a B/C/D task row. Case-only
protocol deviations remain a separate case-level action source and must not be forced into a slot
row.

The first implementation should expose an internal query API, not a public API shape:

```python
select_secondary_workflow_query_summary(...)
roll_up_secondary_workflow_case_actions(...)
roll_up_secondary_workflow_task_actions(...)
```

These helpers own filter/count/sort semantics for broad surfaces. Callers should not read raw
summary columns and compose their own lifecycle predicate logic.

Acceptance:

- The summary column names match `QUERY_PROJECTION_MATERIALIZED_FIELDS` or are explicitly
  mapped from those names in one place.
- Public buckets use visible/admin semantics only.
- Missing or stale summaries are repaired for the complete candidate set needed by a broad query
  before summary predicates decide inclusion or exclusion.
- GET routes that perform read repair commit the route transaction so repaired summaries are
  durable for subsequent broad reads.
- Internal/diagnostic flags are available for tests and future operational tooling but do not
  leak into public `admin_action` filters.
- Case-only protocol deviations are represented by a case-level action query source.

**Pass 2: parity and refresh tests**

Add parity tests between the SQL/materialized summary and the resolver-backed provider:

- clean assigned slot
- no task/no target
- `TASK_NEEDS_REASSIGNMENT`
- escalated concern
- pending reviewer concern hidden from admin action filters
- task-level protocol deviation
- case-level protocol deviation
- duplicate active concern
- stale concern ownership
- missing assignment pointer
- artifact mismatch
- invalid task status
- duplicate active assignment
- multiple simultaneous public categories on one slot
- multiple public categories across slots in one case

The tests should assert filter-relevant meaning, not full payload equality:

- visible status: `none`, `action_required`, `blocked`
- public action bucket membership
- hidden/internal lifecycle issue flags
- case-level protocol inclusion/exclusion
- `multiple`, `action_required`, and `no_action` rollups
- deterministic sort priority

Add refresh/invalidation tests for every mutation path that can change the summary:

- task release/reassignment
- assignment concern submit, reviewer response, escalation, and admin resolution
- protocol-deviation event creation
- task ownership repair/backfill
- restriction side effects only if they ever affect visible lifecycle findings

Acceptance:

- CI fails if SQL/materialized query semantics drift from resolver semantics.
- Query-shape tests prove broad filters do not resolve lifecycle payloads per case/slot.
- Refresh tests prove stale summary rows fail in tests before they can reach admin filters.

**Pass 3: migrate broad case-level surfaces**

Migrate broad case-level readers in this order:

1. Case explorer rows and `admin_action` filters.
2. Dashboard/focus counts.
3. Block/planner live admin counts.

All three must use the same case rollup helper. The rollup helper must preserve current public
filter semantics:

- `no_action`: no public slot action and no case-level protocol action
- `action_required`: at least one public slot action or case-level protocol action
- `needs_reassignment`: at least one visible reassignment slot finding
- `assignment_concern_escalated`: at least one visible escalated concern slot finding
- `protocol_deviation`: at least one visible task-level protocol finding or case-level protocol
  action
- `multiple`: more than one distinct public action category across slot and case-level sources

Do not expose `lifecycle_issue` on case explorer until product/API semantics are explicitly
accepted. If it is exposed later, it must be added as a public route/schema enum value with
tests showing which hidden/internal findings do and do not match it.

Acceptance:

- Explorer totals are exact before pagination.
- Dashboard/focus counts match explorer filters for the same fixture dataset.
- Block/planner counts use the same rollup semantics and do not hydrate every matching task.
- Case-only protocol deviations appear in protocol/action-required filters and are excluded
  from no-action results.

**Pass 4: migrate or retire bounded live-task scanning**

After the broad summary exists, live task workspace filtering must use backend-owned query
summary authority for public action filters. Stage 3 is complete when the live task workspace no
longer depends on unbounded Python lifecycle scans for public action filters. Further
matrix/rater/task summary proofing is Stage 4/backlog hardening unless a later route change
alters the filtered-set authority.

Acceptance:

- Live workspace exact totals and pagination remain backend-owned.
- Current matrix/rater/task summaries remain derived from the backend filtered set; expanding
  route-level proofing for those summaries is Stage 4/backlog hardening.
- No frontend filtering authority is introduced.

**Pass 5: protocol persistence cleanup**

Backfill legacy task-level protocol events to the canonical persistence shape:

- task-level protocol event: `SystemEvent.task_id != null` and `SystemEvent.case_id != null`
- case-level protocol event: `SystemEvent.case_id != null` and `SystemEvent.task_id = null`

This is an explicit one-time exception to the general append-only event-table rule. The
exception is intentionally narrow: it repairs event scope columns needed for canonical
case/task attribution and does not change the event type, actor, occurrence time, payload, or
semantic meaning. The alternative would require carrying legacy task-only read compatibility
forever, which would keep protocol authority split across incompatible event shapes.

After backfill confidence, the normal read path no longer carries compatibility readers for
task-level events with `task_id != null` and `case_id = null`. The long-term reader rule is:

- slot lifecycle adapters read task-level protocol events through the canonical task+case shape
- case action rollups read case-level protocol events through the case-only shape
- no reader treats nullable `case_id` task events as a normal ongoing case

Acceptance:

- A migration/backfill test covers legacy task-only events.
- The protocol-scope migration backfills legacy task-only events with canonical `case_id`
  and `block_id` attribution. The query-summary migration creates summary schema only and
  does not seed approximate lifecycle rows; provider/read-repair remains the query-summary
  row authority.
- Protocol adapter tests cover canonical task-level and case-level events separately.
- No duplicated protocol finding synthesis exists outside the shared adapter/rollup helpers.

**Pass 6: preview/planner query cleanup**

Finish remaining planner/query work that is adjacent to lifecycle filtering but not part of the
core slot lifecycle resolver. This pass is Phase 6 close-out or later backlog hardening, not a
Stage 3 blocker:

- include only preview filter options, including A `not_applicable`, that the selected preview
  context can actually produce; Phase 6 completes this for planner preview case-list responses
- replace Python full-result preview B/C/D evaluator sorting with SQL-backed draft sort ranks.
  SQL-backed ranks mean database ordering and pagination over a queryable rank relation; the
  current `UNION ALL` rank subquery is sufficient for Phase 6 correctness, while persisted or
  materialized ranks remain future performance work only if needed.
- extend planner preview live-lifecycle adapters only where list/card surfaces need lifecycle
  findings or release affordances outside selected detail context

Acceptance:

- Preview filters advertise only states that can actually match.
- Preview role sorts paginate from SQL/queryable ranks, not full-result Python sorting.
- Stale preview blocks planner mutations while current live lifecycle release actions remain
  available from `live_lifecycle` authority.

Do not use Stage 3b to rewrite the resolver, add protocol close/resolve commands, move
filtering authority into the frontend, or serialize full lifecycle payloads from the SQL summary.

## Core Concepts

### Slot, Not Task

Use slot-oriented naming:

```python
SecondaryRoleSlotFacts
SecondaryRoleSlotProjection
SecondaryRoleSlotFinding
```

A task is a persisted row. A slot is the expected reviewer role position for a case. The
slot model makes these states natural:

- the slot has no task row
- the slot has an unassigned task
- the slot has an assigned task
- the slot's ownership ledger has integrity findings
- the slot's task is terminal

Avoid names such as `SecondaryTaskLifecycleFacts` for the core model. They make absent-task
and no-target states feel exceptional even though they are normal slot states.

### Facts

Facts are actor-independent scalar state loaded from persisted data. They answer "what is
true?"

Facts must not contain:

- ORM objects
- UI copy
- permissions
- release decisions
- restriction preview effects
- planner overlay data
- repair actions

### Projection Context

Projection context controls general read interpretation:

```python
LifecycleSurface = Literal[
    "detail",
    "card",
    "live_row",
    "release_dialog",
    "bulk_preview",
    "release_and_block_conflict_preview",
]

@dataclass(frozen=True)
class ProjectionContext:
    actor_user_id: UUID | None
    actor_role: Literal["admin", "reviewer", "system"]
    surface: LifecycleSurface
    include_diagnostics: bool = False
```

Use it with:

```python
project_slot(facts, context)
```

It answers: "How should this slot be interpreted for this caller/surface?"

It controls:

- which findings are relevant for display
- whether admin/system diagnostics are included
- how caller-specific status is derived
- whether adapter findings are attached later

### Projection

Projection is a surface/actor interpretation of facts. It may include release affordances
and findings prepared for a surface, but it must not recompute persisted state.

Projection answers "what should this caller show or allow based on the facts?"

Finding boundary:

- `facts.findings` is the complete actor-independent finding set from the core slot
  resolver.
- `projection.findings` is the surface/actor view of those findings plus any requested
  adapter findings.
- Projection may filter non-relevant display findings by audience/surface, but it must not
  hide system/blocking findings from backend policy checks.
- Release policy must use facts and policy preloads, not a filtered display finding list.
- If a projection supplies an explicit `ReleasePolicyContext`, its actor id, actor role,
  and surface must match `ProjectionContext`; otherwise release must fail closed.
- If a projection supplies both `release_context` and `release_policy`, the policy names
  must agree; otherwise release must fail closed.
- `include_diagnostics=True` is honored only for admin/system projections. Reviewer
  projections remain scoped to reviewer-owned findings plus system/blocking findings.

Migrated surfaces should consume findings and finding summaries directly. Do not add
compatibility fields to `SecondaryRoleSlotProjection` for old UI contracts such as
`release_eligibility`, `supports_create_restriction`, or `admin_action_status`.

### Release Policy

Release action is not a fact. It is a policy result computed from slot facts plus release
policy context.

Release policy is the only place that decides:

- enabled vs disabled vs no target vs not applicable
- release reason code
- whether blocking findings disable release
- whether terminal work disables release
- whether actor permissions matter
- whether restriction effects are included

`release_and_block` conflict preview is a lifecycle-authorized release surface when it
returns a release target. It must use the admin lifecycle release policy with command-preview
restriction effects, not low-level command-authority helpers, to decide whether release is
available and to construct the executable command target. The same preview may still offer a
block-only option when restriction creation is valid but lifecycle release authority is absent;
in that case the response must omit the release target and must not imply release authority.

Keep projection context and release policy context separate. Projection is about read
interpretation; release policy is about one specific affordance. Provide helper constructors
to reduce caller boilerplate when a surface needs both.

### Lifecycle Finding

Use one diagnostic language for admin reasons and integrity findings:

```python
SecondaryRoleSlotFinding
```

Findings include integrity, concern, reassignment, protocol-adapter, and future diagnostic
signals. Admin action status is derived from finding severity instead of being a separate
source of truth.

Findings also carry an owner/audience. A pending reviewer concern is action-required for the
reviewer, but not a normal admin action item until it is escalated or explicitly overridden.

## Locked Decisions

### Module Naming

The first implementation should live under:

```text
services/secondary_workflow_lifecycle/
```

Use concise module naming and precise public type naming:

- module/package: `secondary_workflow_lifecycle`
- public concepts: `SecondaryRoleSlotFacts`, `SecondaryRoleSlotProjection`,
  `SecondaryRoleSlotFinding`

This avoids the verbosity of `secondary_role_slot_lifecycle` while keeping the slot concept
explicit in the domain types. If Anes-A is later modeled separately, reserve
`primary_workflow_lifecycle` for that work rather than forcing Anes-A into the B/C/D slot
abstraction.

Do not create a broad `services/task_lifecycle/` module until Anes-A is intentionally
brought into the lifecycle model.

Do not create a separate `services/admin_lifecycle/` domain module. Admin state is a
projection/reduction of B/C/D slot findings, not a separate source of truth.

### Lifecycle Shape

Do not model lifecycle as one large enum.

Core slot facts have orthogonal dimensions:

- ownership state
- work state
- concern state
- findings

Projection adds policy outputs:

- release action
- projection-level findings

Protocol deviation, restriction effects, command checks, planner overlay data, and case
summaries are adapters or policies around the core facts.

### Ownership State

`OwnershipState` should describe the best live slot shape:

```text
no_task
unassigned
assigned
```

Do not include `inconsistent` in `OwnershipState`. Corrupt or contradictory ownership data
is represented as blocking findings.

For secondary slots, effective ownership is resolved from the current task pointer or the
active assignment row keyed by `task_id`. If the raw `Task.assignee_user_id` is stale or
missing but a single active assignment by `task_id` exists, facts should expose that active
assignment's reviewer as `assignee_user_id` and report `ownership_state=assigned`, while
also emitting the appropriate blocking integrity finding. This keeps facts useful as the
best live slot shape without hiding persisted drift from repair paths.

### Work State

Keep MVP work state deliberately coarse:

```text
not_started
active
terminal
unknown
```

Detailed display fields such as opened, started, step, submitted, locked, and timestamps
should remain on existing task/artifact schemas. The lifecycle engine should encode only
the work state needed for release/admin decisions.

Work-state mapping must wrap existing task/artifact helpers first. Do not introduce a second
independent task-state interpretation unless the existing helpers cannot answer the lifecycle
question.

Recommended initial mapping:

- `terminal`: task or current artifact is submitted/locked/completed.
- `active`: task is assigned and current artifact shows opened/started/in-progress work.
- `not_started`: task is assigned or unassigned and no started work is present.
- `unknown`: required task/artifact state is missing or contradictory enough that work
  state cannot be trusted.

Blocking integrity findings take precedence over normal release/command decisions even when
the best-effort work state is known.

### Concern State Ownership

Assignment concern ownership is status-specific:

| Concern state | Normal owner of next action | Allowed normal path |
| --- | --- | --- |
| `none` | none | no concern mutation |
| `pending_reviewer_response` | assigned reviewer | reviewer responds |
| `escalated_to_admin` | admin | admin resolves escalated concern |
| terminal/resolved/superseded | none | no active concern mutation |

Admins may act on a pending concern only through an explicit override command. The normal
admin resolve path handles only `escalated_to_admin`.

After a concern escalates to admin, reviewer responses are blocked. Admin owns the next
action.

The first implementation supports pending admin override as a take-over/escalation command
only:

```text
pending_reviewer_response -> ADMIN_OVERRIDE_PENDING_CONCERN -> escalated_to_admin
```

After take-over, admin uses normal escalated concern commands to keep assignment, release
task, or release task and ensure restriction. Do not duplicate every admin resolution command
for both pending and escalated concern states in phase one.

### Active Concern Definition

`active_concern` remains a broad read/blocking concept:

```text
active_concern = pending_reviewer_response OR escalated_to_admin
```

Mutation checks must use narrower helpers:

- `current_reviewer_pending_concern_for_slot`
- `current_admin_escalated_concern_for_slot`
- `current_active_concern_for_slot`
- batched latest-current-concern lookup for projection surfaces

Duplicate current active concerns are integrity corruption, not a normal user conflict.
Read projections must choose one deterministically for display and emit a blocking finding.
Mutation commands must fail when more than one current active concern exists for the same
current ownership.

### Findings

Findings are the single diagnostic model for:

- integrity errors
- active concern action signals
- reassignment needs
- protocol deviation adapter signals
- future non-blocking warnings

Shape:

```python
@dataclass(frozen=True)
class SecondaryRoleSlotFinding:
    code: SecondaryRoleSlotFindingCode
    category: Literal["integrity", "concern", "reassignment", "protocol"]
    severity: Literal["info", "action_required", "blocked"]
    owner: Literal["reviewer", "admin", "system", "none"]
    repairability: Literal[
        "not_repairable",
        "auto_repairable",
        "operator_confirmable",
        "manual_only",
    ] = "not_repairable"
    entity_ids: Mapping[str, UUID]
    context: Mapping[str, str | int | UUID | None]
```

Findings should carry stable codes and structured context, not user-facing copy. Surface
schema builders own copy and localization-friendly display text.

Finding categories are explicit to support grouping, filtering, analytics, and repair
planning without making every consumer maintain code lists. Category/code mappings must be
defined centrally so they cannot drift. If a future diagnostic does not fit the initial
categories, add a new category centrally instead of overloading an unrelated one.

Admin and reviewer action statuses are derived from findings and must not be independently
stored or populated by lifecycle services:

```text
admin status:
  blocked if any finding.owner in {admin, system} and severity == blocked
  action_required if any finding.owner in {admin, system} and severity == action_required
  none otherwise

reviewer status:
  blocked if any finding.owner in {reviewer, system} and severity == blocked
  action_required if any finding.owner in {reviewer, system} and severity == action_required
  none otherwise
```

Default ownership:

```text
pending concern: severity=action_required, owner=reviewer
escalated concern: severity=action_required, owner=admin
integrity finding: severity=blocked, owner=system
reassignment finding: severity=action_required, owner=admin
protocol finding: severity=info or action_required, owner=admin
```

Generic status derivation:

```text
blocked if any included finding.severity == blocked
action_required if any included finding.severity == action_required
none otherwise
```

Expose derived finding summaries instead of `AdminActionStatus` on migrated surfaces:

```python
@dataclass(frozen=True)
class SecondaryRoleSlotFindingSummary:
    status: Literal["none", "action_required", "blocked"]
    primary_code: SecondaryRoleSlotFindingCode | None
    categories: tuple[Literal["integrity", "concern", "reassignment", "protocol"], ...]
```

`status` is a display/filter summary over included findings, not a lifecycle state enum.
`primary_code` is selected by central priority order, not by each surface. `categories`
supports filters without making clients maintain finding-code lists.

Primary finding code priority:

```text
blocked integrity
blocked concern
blocked reassignment
action_required concern
action_required reassignment
action_required protocol
info protocol
other info
```

Within the same priority bucket, preserve resolver order. This keeps chips, filters, and
summary badges deterministic across surfaces.

Do not define `AdminActionStatus` as a lifecycle-domain enum. Existing API schemas may keep
legacy `admin_action_status` fields only on surfaces that have not migrated. Migrated
surfaces must replace it with finding-derived data in the same vertical cutover. Do not
store it on facts or populate it separately in projection builders.

Phase-one integrity findings should be blocking.

### Initial Enum Values

Initial values should stay small and map directly to existing persisted facts.

```text
OwnershipState:
  no_task
  unassigned
  assigned

WorkState:
  not_started
  active
  terminal
  unknown

ConcernState:
  none
  pending_reviewer_response
  escalated_to_admin

SecondaryRoleSlotFindingCode:
  needs_reassignment
  assignment_concern_pending
  assignment_concern_escalated
  protocol_deviation_recorded
  ownership_pointer_mismatch
  assignment_missing
  artifact_missing
  artifact_assignment_mismatch
  artifact_status_mismatch
  stale_concern_ownership
  duplicate_active_concern
  duplicate_active_assignment
  active_assignment_not_current
  active_assignment_assignee_mismatch
  current_artifact_owner_mismatch
  task_status_invalid
```

Add new finding codes only when they represent a distinct business or integrity condition.

### Resolver Shape

Phase 1 must implement a batch-first resolver:

```python
resolve_slots(keys: Iterable[SecondaryRoleSlotKey]) -> dict[SecondaryRoleSlotKey, SecondaryRoleSlotFacts]
```

The single-slot API should be a wrapper:

```python
def resolve_slot(key: SecondaryRoleSlotKey) -> SecondaryRoleSlotFacts:
    return resolve_slots([key])[key]
```

Batching is required because first consumers include cards and live rows. A single-slot-only
implementation would invite N+1 query behavior for task, assignment, artifact, concern, and
release inputs. The batch resolver should load grouped data once and compute facts in
memory.

Expected Phase 1 batch loads:

- tasks for requested case/role slot keys
- current assignments for task ids
- current artifacts for task ids
- active assignments by task id for duplicate detection
- latest current active concerns for task/current ownership

Release policy may add separate batched preload contexts for restriction effects only on
surfaces that request those effects.

## Release Action Policy

`release_action` is a total backend-owned contract for migrated lifecycle-backed surfaces.
New lifecycle surfaces should not use `release_action: null`.

Every migrated release-authoritative lifecycle payload should receive a `release_action`
object for the represented role and surface. The object explains whether release is enabled,
disabled, not applicable, or missing a target. Case-list task cards are display-only for
release targets after Phase 5 and must not expose a top-level `release_action`.

Recommended enum:

```python
class ReleaseActionKind(StrEnum):
    ENABLED = "enabled"
    DISABLED = "disabled"
    NO_TARGET = "no_target"
    NOT_APPLICABLE = "not_applicable"
```

Release policy context:

```python
@dataclass(frozen=True)
class ReleasePolicyContext:
    actor_user_id: UUID | None
    actor_role: Literal["admin", "reviewer", "system"]
    policy: Literal["admin_generic_release", "reviewer_initiated_release"]
    surface: LifecycleSurface
    include_restriction_effects: bool = False
    restriction_effects: SecondaryWorkflowRestrictionEffects | None = None
```

Small helper constructors should convert common projection contexts into release contexts,
for example:

```python
release_context_for_admin_surface(
    projection_context,
    *,
    include_restriction_effects=False,
    restriction_effects=None,
)
release_context_for_reviewer_release(projection_context)
```

Policy boundary:

```text
facts builder: persisted scalar truth only
release policy: release affordance, reason codes, permissions, restriction effects
schema builder: serialization only
```

Recommended policy order:

```text
if role unsupported:
  not_applicable / unsupported_role
elif ownership_state == no_task:
  no_target / task_missing
elif any finding.severity == blocked:
  disabled / ownership_inconsistent or mapped finding reason
elif work_state == terminal:
  disabled / task_terminal
elif policy/actor disallows release:
  disabled / permission_denied or policy-specific reason
else:
  enabled
```

Frontend code must render release controls only from `release_action`. It must not infer
release availability from task status, current task ids, active concerns, or removed
eligibility mirrors.

Use existing release reason codes unless a distinct business reason is missing:

- unsupported role: `kind = not_applicable`, `reason_code = unsupported_role`
- missing task target: `kind = no_target`, `reason_code = task_missing`
- unassigned task target: `kind = disabled`, `reason_code = task_not_assigned`
- terminal task: `kind = disabled`, `reason_code = task_terminal`
- blocking integrity finding: `kind = disabled`, `reason_code = ownership_inconsistent`

Do not add reason codes that only restate `kind`.

### Release Action Wire Shape

Migrated surfaces should expose this release-action shape:

```typescript
type SecondaryWorkflowReleaseAction = {
  kind: "enabled" | "disabled" | "no_target" | "not_applicable";
  task_id: string | null;
  task_uuid: string | null;
  role: "A" | "B" | "C" | "D";
  reason_code: SecondaryWorkflowReleaseReasonCode | null;
  reason: string | null;
  restriction_effects?: SecondaryWorkflowRestrictionEffects;
};

type SecondaryWorkflowReleaseReasonCode =
  | "unsupported_role"
  | "task_missing"
  | "task_terminal"
  | "task_not_assigned"
  | "ownership_inconsistent"
  | "permission_denied"
  | "assignment_concern_active"
  | "assignment_concern_required"
  | "bad_request"
  | "conflict";

type SecondaryWorkflowRestrictionEffects = {
  will_ensure_restrictions: boolean;
  ensure_count: number;
  create_new_count: number;
  reuse_existing_count: number;
  restricted_user_ids: string[];
};
```

Do not include the old `enabled` boolean. `kind` is the authoritative state. Migrated
API/frontend surfaces must not serialize or consume `supports_create_restriction`;
restriction behavior is represented through `restriction_effects.will_ensure_restrictions`
on surfaces that request restriction effects.

Wire rules:

- Lifecycle payload objects, release actions, finding objects, finding summaries, and
  restriction-effect objects are closed wire contracts. They must reject unknown top-level
  properties and publish `additionalProperties: false` in OpenAPI. Structured extension data
  belongs inside finding `context`, not as ad hoc sibling fields on lifecycle objects.
- Use existing `StudyRole` values for `role`. Supported secondary lifecycle slots are
  `"B"`, `"C"`, and `"D"`. `not_applicable / unsupported_role` actions may carry another
  existing role value, such as `"A"`, when policy is invoked for an unsupported role.
  Do not introduce parallel role encodings such as `"anes_b"`.
- `release_action` is always present on migrated surfaces.
- `task_id` and `task_uuid` must be exposed as a complete pair or both must be `null`.
  `no_target` and `not_applicable` actions always carry `null` targets. Disabled actions
  may carry a complete target for display/retry context, but must carry both target ids as
  `null` when either identifier is unavailable.
- `enabled` actions must have both `task_id` and `task_uuid`; if either target identifier
  is unavailable, release must fail closed.
- `reason_code` is required for every non-`enabled` action.
- `reason` is optional display copy populated by schema/frontend display helpers. Core
  lifecycle policy must key behavior off `kind` and `reason_code` and should not own
  user-facing copy.
- `restriction_effects` is omitted unless the surface is a command preview: single release
  dialogs, bulk release previews, or release-and-block conflict previews when constructing a
  lifecycle/admin-authorized release target.
- Release policy attaches precomputed `restriction_effects` only for `release_dialog`,
  `bulk_preview`, and `release_and_block_conflict_preview` surfaces. Detail, card, planner,
  and live-row surfaces omit them even if a caller accidentally supplies precomputed effects.
- `release_action.restriction_effects` is command authority for release side effects. Any
  top-level preview `restriction_effects` field is aggregate/display metadata for the preview
  result and must not be used to construct, repair, or submit release command targets.
- The new release-action API should expose `SecondaryWorkflowReleaseReasonCode`, not
  `TaskReleaseEligibilityReasonCode`. Reuse existing reason-code string values where they
  still match the business condition.

### Release Eligibility Cutover

`release_eligibility` is a legacy field and should be removed from each migrated surface
during that surface's vertical cutover.

Migration target:

- backend schemas remove `release_eligibility`
- generated OpenAPI/frontend types remove `release_eligibility`
- frontend fixtures/tests remove fallback behavior
- API tests assert `release_action` is present and authoritative

The lifecycle refactor is not complete until `release_eligibility` is removed from migrated
schemas, generated frontend types, fixtures, and fallback tests. Do not add a lifecycle
compatibility shim for it.

### Restrictions: Create vs Ensure

Release-and-block semantics are atomic and idempotent.

The domain command should mean:

```text
release task and ensure an active task restriction exists
```

The command must not commit the release if restriction ensure fails. This avoids modeling
"released but restriction missing" as a lifecycle finding. Legacy audit may still report
historical missing restrictions, but core slot lifecycle does not carry that scenario forward
as first-class state.

Do not model broad restriction state in slot facts. Restriction information belongs in
release-action restriction effects and planner/candidate services.

Do not carry `supports_create_restriction` into the new lifecycle release-action contract.
That field preserves old "create restriction" wording and must be removed from migrated
release dialogs, bulk previews, generated types, fixtures, and frontend consumers when they
cut over to `restriction_effects.will_ensure_restrictions`. Private transition-policy
internals may retain implementation-oriented names such as `supports_create_restriction`
while they remain backend-only policy details and are not serialized into migrated payloads
or consumed by frontend code. Do not add a lifecycle compatibility bridge for it.

Preferred release preview shape:

```json
{
  "restriction_effects": {
    "will_ensure_restrictions": true,
    "ensure_count": 1,
    "create_new_count": 0,
    "reuse_existing_count": 1,
    "restricted_user_ids": ["..."]
  }
}
```

Only compute restriction effects for command-preview surfaces: release dialogs, bulk previews,
and release-and-block conflict previews when constructing a lifecycle/admin-authorized release
target. Detail, planner, card, and list-row payloads must not compute or serialize restriction
effects.

## Surface Boundary and Stage 2 Closure Contract

Stage 2 is complete only when every migrated surface has an explicit lifecycle boundary and
there is no mixed authority between lifecycle payloads and legacy release/admin fields.

The boundary has three layers:

1. Facts are backend-only persisted scalar truth for a B/C/D role slot.
2. Projection is the actor/surface interpretation of those facts.
3. Command authority is the backend-owned `release_action` result for a specific surface.

Surfaces must not reuse another surface's projection just because the payload is similar.
For example, a live row must not use `bulk_preview` semantics to obtain restriction effects,
and a release dialog must not infer releaseability from a row-level visual payload.

### Migrated Surface Matrix

| Surface | Purpose | Lifecycle payload | Release authority | Restriction effects | Legacy fields | Stale/error behavior |
| --- | --- | --- | --- | --- | --- | --- |
| Live task detail | Authoritative focused task/slot read model | `lifecycle` detail projection | `lifecycle.release_action` | Forbidden | Forbidden | release and assignment controls fail closed until detail reload succeeds |
| Live task row | Dense browse row state and bulk selection source | `lifecycle` live-row projection | `lifecycle.release_action` for row-safe release target only | Forbidden | Forbidden | stale row/page state disables row-derived single and bulk release |
| Live case/detail card | Visual context for selected case/task detail | `lifecycle` detail/card projection only after its vertical cutover | `lifecycle.release_action` only when that card is declared authoritative for the focused surface; case-list task cards are display-only for release targets and carry no top-level `release_action` after Phase 5 | Forbidden | Forbidden | card data is non-authoritative when focused detail is stale or errored |
| Single release dialog | Confirm one release command | release-dialog projection refreshed for the dialog | executable `release_action` required | Required | Forbidden | dialog invalidates and fails closed when authority changes |
| Bulk release preview | Validate visible selected release targets | bulk-preview projection for selected visible row targets only | executable `release_action` required for every submitted target | Required | Forbidden | stale, hidden, malformed, duplicated, or disabled targets are rejected |
| Planner preview detail | Show planned state beside current live release authority | `live_lifecycle` adapter plus planner overlay | `live_lifecycle.release_action` only; planner overlay is not release authority | Forbidden unless a later release-dialog path explicitly requests effects | Forbidden | stale preview blocks planner mutations; live release fails closed when live authority is stale |
| Future repair/diagnostics | Explain and repair lifecycle corruption | findings/repair projection | usually disabled until an explicit repair command is selected | Not part of core lifecycle | Forbidden | read projection never mutates data |

`Legacy fields` includes `release_eligibility`, legacy top-level `release_action` mirrors,
`supports_create_restriction`, and independently populated `admin_action_status` once a
surface has migrated to finding-derived summaries.

Phase 5 release-boundary decision: the case-list task-card top-level `release_action` launch hint
is retired. Case-list task cards are display-only for release targets and must not seed executable
release commands. Migrated task workspace/detail/dialog surfaces use `lifecycle.release_action`
(or `live_lifecycle.release_action` for planner live authority). Actual single/bulk submit
authority comes from the refreshed release-dialog or bulk-preview response, and submit must extract
the target tuple from that refreshed preview action rather than from row, card, or task-context
fallbacks.

Non-task-workspace workflow admin-review drawers are not Stage 2 migrated release-authority
surfaces. They must not authorize Anes-A release through the secondary release API, and their
remaining B/C/D release behavior is covered by backend command-target validation until a later
vertical cutover adds lifecycle authority to `TaskContextResponse`.

### Command Authority Rules

Release command authority is executable only when all of these are true:

- `release_action.kind == "enabled"`
- `release_action.task_id` and `release_action.task_uuid` are both present
- `release_action.role` is one of the supported secondary roles for the command
- the surface is current enough to trust the action
- the caller is using the surface-specific release helper for that surface

If any required target field is missing, the action is not enabled. The backend should
project a disabled action with `reason_code = "ownership_inconsistent"` or
`reason_code = "bad_request"` as appropriate. Frontend helpers must also fail closed when
they receive a malformed enabled action.

Single-task preview, single-task submit, bulk preview, and bulk submit must use the same
command-target interpretation:

```text
enabled release_action + complete target ids + trusted surface state -> submit target
anything else -> disabled/rejected
```

Frontend code must not derive command targets from selected row ids, focused task ids,
task status, assignment state, concern state, or legacy eligibility fields.
After preview succeeds, confirm must submit the command target tuple extracted from the
preview `release_action` or `release_actions`, not a separately stored row/detail target
snapshot. Stored launch targets are allowed only as stale-preview guards.

Single release preview request bodies submit an identity-only `ReleasePreviewTarget`
from the launching surface. The path task id remains a routing guard and must match the
body target:

```json
{
  "target": {
    "task_id": "TASK-...",
    "task_uuid": "...",
    "role": "B",
    "assignment_decision_id": "...",
    "task_work_artifact_id": "...",
    "assignee_user_id": "..."
  }
}
```

Single release submit uses an executable `ReleaseCommandTarget` extracted from the
release-dialog preview response, plus the required reason. It must include the backend
`authority_key` returned by that preview:

```json
{
  "target": {
    "task_id": "TASK-...",
    "task_uuid": "...",
    "role": "B",
    "assignment_decision_id": "...",
    "task_work_artifact_id": "...",
    "assignee_user_id": "...",
    "authority_key": "secondary-release:v1:..."
  },
  "reason": "..."
}
```

Bulk release preview request bodies submit explicit `ReleasePreviewTarget` items derived
from visible selected row lifecycle authority:

```json
{
  "targets": [
    {
      "task_id": "TASK-...",
      "task_uuid": "...",
      "role": "B",
      "assignment_decision_id": "...",
      "task_work_artifact_id": "...",
      "assignee_user_id": "..."
    }
  ]
}
```

Bulk release submit uses executable `ReleaseCommandTarget` items extracted from the
bulk-preview response, including `authority_key`. Single and bulk preview share the
same `ReleasePreviewTarget` item schema; single and bulk submit share the same
`ReleaseCommandTarget` item schema. The preview identity schema and command schema are
intentionally different so submit cannot proceed without backend-refreshed command
authority.

The backend must reject duplicate, missing, stale, or mismatched target tuples before preview
or mutation. It must not accept legacy `task_ids` arrays for migrated bulk release.
Release dialogs do not expose an optional restriction toggle. Restriction creation is an
ensure-side effect described by preview `restriction_effects`; it is not user-selectable in
the migrated release command contract.

### Release-And-Block Execution Authority

`release_and_block` is a server-owned conflict-resolution flow, not a frontend-composed
sequence of "release task" followed by "create restriction". The chosen authority model is
server recomputation: the submitted command target identifies the live lifecycle authority the
admin saw, and execution reloads current slot facts and revalidates release authority before
mutating live ownership or ensuring the restriction. The frontend conflict preview is launch
context only; it is not executable release authority.

The conflict preview is a lifecycle-authorized release surface only for the release target it
returns. It may present block-only conflict resolution without release authority, but a
release-and-block target must come from lifecycle/admin release policy command authority
(`admin_generic_release` with command-preview restriction effects). Preview and execution code
must not call private low-level command-authority helpers such as
`_release_command_authority_for_facts` directly to mint release-and-block targets, because those
helpers only shape authority keys and do not apply release policy, actor/surface checks, or
release-disable reasons.

Authority keys are valid only when emitted by lifecycle release policy for the current actor,
policy, surface, slot facts, and preview restriction effects. A locally recomputed key, even one
with the same digest shape, is not executable authority and must be rejected unless it matches a
fresh lifecycle release-policy action.

Execution must reject stale, mismatched, disabled, hidden, or no-target lifecycle authority.
The restriction side effect may run only after the release side of the command is still valid
for the same case, task, role, and current assignee/reviewer. The command must acquire the
same release/ownership locks required by the release mutation plus any lock needed to ensure
the task restriction, so concurrent reassignment, concern resolution, or restriction edits
cannot split the live release from the block decision.

### Surface Staleness Rules

Stale or errored authority fails closed for all mutation controls.

Minimum stale/error cases:

- focused detail query failed or is loading after a target change
- selected case detail query failed or no longer matches the focused target
- live row data is from a stale page/filter context
- bulk selected rows are hidden, no longer visible, duplicated, or missing executable
  lifecycle release targets
- an open release dialog's authority changes by target id, release kind, reason code, or
  restriction-effect shape

Cached data may be displayed as visual context, but it must not authorize release,
assignment concern resolution, or ownership mutation while the authoritative surface is
stale or errored.

### Restriction-Effects Boundary

Restriction effects are command-preview data, not list-row state.

Allowed surfaces:

- single release dialog
- bulk release preview
- release-and-block conflict preview, only when constructing a lifecycle/admin-authorized
  release target

Forbidden surfaces:

- live task rows
- live task detail
- planner preview cards/details unless they explicitly open a release dialog path
- visual-only case/task cards
- dashboard/focus summaries

If a caller accidentally requests or supplies restriction effects for a forbidden surface,
release policy must omit them.

### Stage 2 Closure Checklist

Before moving to Stage 3:

- every Phase 2 migrated surface appears in the migrated surface matrix
- every migrated surface has exactly one authoritative lifecycle payload path
- enabled release actions always include complete command targets
- single and bulk release use the same executable-target helper
- single preview and submit require an explicit command target body that matches the
  route task id
- stale/error detail, row, and dialog states fail closed
- migrated schemas do not expose `release_eligibility`
- migrated schemas do not expose top-level legacy release mirrors, including case-list task-card
  `release_action`
- migrated schemas do not expose `supports_create_restriction`
- migrated schemas do not independently populate `admin_action_status`
- live rows do not compute or serialize restriction effects
- planner preview release controls use `live_lifecycle.release_action` only
- generated OpenAPI/frontend types match the migrated surface contracts
- adapter tests cover the migrated surface boundary, not only core resolver behavior
- query-shape tests cover list/row adapters that call the lifecycle resolver

## Migrated Surface API Shape

Define the common lifecycle payload for migrated surfaces, then embed it in the surface's
existing row/card/detail schema.

```typescript
type SecondaryWorkflowFindingCategory =
  | "integrity"
  | "concern"
  | "reassignment"
  | "protocol";

type SecondaryWorkflowFindingSeverity = "info" | "action_required" | "blocked";

type SecondaryWorkflowFindingOwner = "reviewer" | "admin" | "system" | "none";

type SecondaryWorkflowFindingRepairability =
  | "not_repairable"
  | "auto_repairable"
  | "operator_confirmable"
  | "manual_only";

type SecondaryWorkflowFindingCode =
  | "needs_reassignment"
  | "assignment_concern_pending"
  | "assignment_concern_escalated"
  | "protocol_deviation_recorded"
  | "ownership_pointer_mismatch"
  | "assignment_missing"
  | "artifact_missing"
  | "artifact_assignment_mismatch"
  | "artifact_status_mismatch"
  | "stale_concern_ownership"
  | "duplicate_active_concern"
  | "duplicate_active_assignment"
  | "active_assignment_not_current"
  | "active_assignment_assignee_mismatch"
  | "current_artifact_owner_mismatch"
  | "task_status_invalid";

type SecondaryWorkflowFinding = {
  code: SecondaryWorkflowFindingCode;
  category: SecondaryWorkflowFindingCategory;
  severity: SecondaryWorkflowFindingSeverity;
  owner: SecondaryWorkflowFindingOwner;
  repairability: SecondaryWorkflowFindingRepairability;
  entity_ids: Record<string, string>;
  context: Record<string, string | number | null>;
};

type SecondaryWorkflowFindingSummary = {
  status: "none" | "action_required" | "blocked";
  primary_code: SecondaryWorkflowFindingCode | null;
  categories: SecondaryWorkflowFindingCategory[];
};

type SecondaryWorkflowLifecyclePayload = {
  release_action: SecondaryWorkflowReleaseAction;
  findings: SecondaryWorkflowFinding[];
  finding_summary: SecondaryWorkflowFindingSummary;
};
```

Backend schema names for the common payload should be:

- `SecondaryWorkflowReleaseAction`
- `SecondaryWorkflowRestrictionEffects`
- `SecondaryWorkflowReleaseReasonCode`
- `SecondaryWorkflowFindingCode`
- `SecondaryWorkflowFinding`
- `SecondaryWorkflowFindingSummary`
- `SecondaryWorkflowLifecyclePayload`

Surface schemas should include `SecondaryWorkflowLifecyclePayload` directly, not translate it
into legacy `release_eligibility`, `supports_create_restriction`, `admin_action_status`,
`needs_admin_action`, or `admin_action_reasons` fields.

Define only the common lifecycle payload before coding. Do not predefine planner overlay,
case explorer aggregate, dashboard count, or repair-operator API schemas until those
adapters are migrated. Those surfaces should use this common payload when they cut over, but
their adapter-specific fields should be designed at that time.

## Protocol Deviation Adapter

Protocol deviation is an FYI and auditability signal that the normal assignment/review
protocol was violated.

Protocol deviations are distinct from assignment concerns:

- assignment concern: active decision needed; someone owns the next action
- protocol deviation: audit/admin signal; no close/resolve command in phase one

Concrete examples:

- A reviewer completes or locks Anes-B, and later that reviewer is added as an anesthetist
  or case participant. The task is terminal, so clean reassignment is no longer valid;
  record a protocol deviation.
- A staffing/protocol inconsistency is discovered at case level and is not attributable to
  one current B/C/D task. Record a case-level protocol deviation.
- A conflict that would normally create a release/assignment concern is discovered after
  work is terminal. Preserve it as a protocol deviation rather than mutating terminal work.

The adapter should model protocol deviation as:

```text
none | present
```

Admins are not expected to close or resolve deviations in phase one.

Canonical persistence rules for new writes:

- task-level protocol deviation: write both `SystemEvent.case_id` and `SystemEvent.task_id`
- case-level protocol deviation: write `SystemEvent.case_id` and leave `SystemEvent.task_id = null`

Legacy task-only protocol events with `case_id = null` should be backfilled during the
protocol adapter migration. This is a one-time event-scope repair exception to the general
append-only audit table rule: it may populate missing `case_id`/`block_id` attribution from
the referenced task/case, but it must not alter event identity, actor, time, payload, or
meaning. After backfill, readers should rely on canonical persistence rules rather than
preserving legacy task-only compatibility indefinitely.

## Planner Overlay Adapter

Planner preview surfaces eventually should expose three explicit layers:

- `live_lifecycle`: current live secondary slot projection and live release actions
- `planned_overlay`: working-draft or accepted-version assignment plan state
- `publish_impact`: what publish/apply would change

Release actions always target live task state, even when rendered beside planner preview
cards. Planner restriction edits and candidate changes target the draft/planned overlay.
Planner exposure override controls are also draft/planned-overlay mutations: completed,
submitted, or locked prior reviewer work is read-only exposure evidence, while started incomplete
preserved work may be handled through `Fresh Assignment` or `Reinstate Prior Work` only when the
current Planner Studio working draft is actionable.

Core lifecycle code builds live slot facts and live slot projections. Planner services
attach `planned_overlay` and `publish_impact` through a later adapter. Core fact loading
must not depend on planner row/version schemas.

Stale planner preview should block planner draft mutations but may still show live release
actions if they are clearly projected from current live slot facts.

## Bulk Release Selection Identity

Bulk UI selection identity, preview target, and release command target are different concepts:

- row selection identity: stable task UUID or stable row key
- preview target: identity-only `ReleasePreviewTarget` derived from visible row lifecycle authority
- release command target: executable `ReleaseCommandTarget` returned by preview with `authority_key`

Do not use public display task ids as selection state. Do not submit selected row ids or raw
`release_action.task_id` values. Preview selected visible rows as `ReleasePreviewTarget` items,
then submit only backend-refreshed `ReleaseCommandTarget` items returned by preview.

## Locks and Races

Lifecycle command checks and repair commands must declare required locks.

Initial migration may keep local lock acquisition, but command specs must state required
locks so they can be centralized later.

Expected lock classes:

- case/role release lock for release and reassignment
- concern row lock for concern resolution
- task ownership lock for ownership-changing commands and integrity repair

## Canonical Integrity Repair Planner

The repair planner is outside the read resolver. It consumes facts/findings and produces a
repair plan. Read-model projection must not mutate data.

Repair flow:

```text
load slot facts
-> produce findings
-> build repair plan
-> apply safe automatic repairs in explicit command/job paths
-> surface operator-confirmable/manual-only plans as diagnostics
```

Repair plan shape:

```python
@dataclass(frozen=True)
class SlotRepairPlan:
    findings: tuple[SecondaryRoleSlotFinding, ...]
    actions: tuple[SlotRepairAction, ...]
    safe_to_apply_automatically: bool
    requires_confirmation: bool
```

Auto-repair only when there is exactly one coherent target and the repair does not discard
started, submitted, or locked work.

Auto-repairable examples:

- duplicate active assignments where `Task.current_assignment_decision_id` identifies the
  assignment to keep; supersede the others
- assigned task missing `current_assignment_decision_id`, with exactly one active assignment
  for the same task/case/role/user; restore the task pointer
- assigned task missing `current_work_artifact_id`, where the current assignment points to
  a matching active artifact; restore the task pointer
- artifact missing `current_assignment_id`, while task and assignment both point to that
  artifact; restore the artifact pointer

Operator-confirmable examples:

- duplicate active assignments and the task pointer is missing
- task assignee differs from active assignment user, but exactly one side has started work
- task points to one artifact while the assignment points to another matching artifact
- status/artifact mismatch involving started but not terminal work

Manual-only examples:

- missing assignment row
- missing artifact row where started, submitted, or locked work is expected
- multiple plausible active artifacts
- cross-case or cross-role pointer mismatch
- submitted/final artifact ambiguity

Repair safety rules:

- Repair commands must be explicit and audited.
- Auto-repair may run only in controlled command/job paths, not inside normal list/detail
  resolution.
- Repair actions must acquire task ownership locks.
- Repair actions must preserve terminal artifacts and assignment history.
- Normal lifecycle commands remain blocked until blocking findings are cleared.

## Implementation Direction

### Public Contracts

Core MVP contracts:

```python
@dataclass(frozen=True)
class SecondaryRoleSlotFacts:
    case_id: UUID
    role: StudyRole  # B/C/D
    task_uuid: UUID | None
    public_task_id: str | None
    assignee_user_id: UUID | None
    current_assignment_id: UUID | None
    current_artifact_id: UUID | None
    ownership_state: OwnershipState
    work_state: WorkState
    concern_state: ConcernState
    findings: tuple[SecondaryRoleSlotFinding, ...]


@dataclass(frozen=True)
class SecondaryRoleSlotProjection:
    facts: SecondaryRoleSlotFacts
    release_action: ReleaseAction
    findings: tuple[SecondaryRoleSlotFinding, ...]
    finding_summary: SecondaryRoleSlotFindingSummary
```

Facts are scalar and actor-independent. Projection may vary by surface/actor through policy
context, but it must not recompute facts.

Case-level summaries are reducers over B/C/D slot projections, not public MVP contracts.

Example:

```python
b = project_slot(case_id, StudyRole.B, context)
c = project_slot(case_id, StudyRole.C, context)
d = project_slot(case_id, StudyRole.D, context)

case_admin_status = reduce_admin_status([b, c, d])
case_admin_findings = flatten_findings([b, c, d])
```

Extract a named `SecondaryCaseLifecycleSummary` later only if multiple surfaces need the
same aggregate reducer.

### Module Boundaries

Recommended package shape:

```text
services/secondary_workflow_lifecycle/
  keys.py
  facts.py
  findings.py
  projection.py
  release_policy.py
  command_checks.py
  concern_queries.py
  repair_planner.py
  adapters/
    protocol.py
    planner_overlay.py
```

### First Implementation Strategy

Use the existing ownership resolver as the first implementation substrate:

- build batch-first slot resolution and wrap/reuse
  `assignment_resolution.inspect_current_task_ownership_for_audit()` for per-task ownership
  drift semantics
- map existing issue strings into `SecondaryRoleSlotFinding` values
- keep strict mutation paths using existing invariant checks
- clean up/rewrite lower-level ownership resolution only after slot facts/projections are
  adopted by the first consumers

This avoids a risky ownership resolver rewrite while still creating the canonical slot API.
For list/card/live-row paths, reuse the resolver's semantics without running one database
walk per slot. If the existing resolver cannot be called efficiently in batch, extract its
pure issue-classification rules behind the new batch preload instead of accepting N+1 query
behavior.

#### Ownership Issue Mapping

The first implementation should normalize existing resolver/audit issue strings through one
mapping function:

```python
map_ownership_issue_to_finding(
    source_issue: str,
    *,
    context: SlotResolverContext,
) -> SecondaryRoleSlotFinding
```

Each finding should preserve the original source issue in structured context:

```python
context={"source_issue": source_issue, ...}
```

The public finding code may be coarser than the source issue, but repair/debugging should
not lose the original signal.

Initial mapping:

| Existing issue string(s) | Finding code | Severity | Default repairability |
| --- | --- | --- | --- |
| `assigned_task_missing_current_assignment_pointer` | `ownership_pointer_mismatch` | `blocked` | `operator_confirmable`; repair planner may promote only after proving exactly one matching active assignment exists |
| `assigned_task_missing_current_artifact_pointer` | `ownership_pointer_mismatch` | `blocked` | `operator_confirmable`; repair planner may promote only after proving the assignment points to exactly one matching active artifact |
| `unassigned_task_has_current_assignment`, `unassigned_task_has_current_artifact` | `ownership_pointer_mismatch` | `blocked` | `operator_confirmable` |
| `task_current_assignment_missing` | `assignment_missing` | `blocked` | `manual_only` |
| `task_current_assignment_ended`, `active_assignment_ended` | `active_assignment_not_current` | `blocked` | `operator_confirmable`; `manual_only` if no coherent active assignment exists |
| `assigned_task_missing_active_assignment` | `assignment_missing` | `blocked` | `manual_only` |
| `unassigned_task_has_active_assignment`, `active_assignment_on_released_task` | `active_assignment_not_current` | `blocked` | `operator_confirmable` |
| `duplicate_active_assignments_by_task`, `duplicate_active_assignments_by_case_role` | `duplicate_active_assignment` | `blocked` | `operator_confirmable`; repair planner may promote only if task pointer identifies one coherent assignment to keep |
| `current_assignment_mismatch`, `active_assignment_not_current` | `active_assignment_not_current` | `blocked` | `operator_confirmable`; repair planner may promote only if task pointer identifies one coherent active assignment |
| `active_assignment_assignee_mismatch` | `active_assignment_assignee_mismatch` | `blocked` | `operator_confirmable`; `manual_only` if terminal/started ambiguity exists |
| `active_assignment_case_mismatch`, `active_assignment_role_mismatch`, `active_assignment_task_mismatch`, `active_assignment_invalid_role` | `ownership_pointer_mismatch` | `blocked` | `manual_only` |
| `current_artifact_missing` | `artifact_missing` | `blocked` | `manual_only` unless assignment points to exactly one matching artifact |
| `current_artifact_assignment_missing` | `artifact_assignment_mismatch` | `blocked` | `operator_confirmable`; repair planner may promote only if task and assignment both point to the same artifact |
| `current_artifact_assignment_mismatch`, `active_assignment_artifact_mismatch` | `artifact_assignment_mismatch` | `blocked` | `operator_confirmable`; `manual_only` if terminal/final ambiguity exists |
| `current_artifact_owner_mismatch` | `current_artifact_owner_mismatch` | `blocked` | `operator_confirmable`; `manual_only` if started/terminal ambiguity exists |
| `current_artifact_status_mismatch`, `task_terminal_timestamp_status_mismatch` | `artifact_status_mismatch` | `blocked` | `operator_confirmable`; `manual_only` if submitted/final ambiguity exists |
| `current_artifact_case_mismatch`, `current_artifact_role_mismatch`, `current_artifact_task_mismatch`, `current_artifact_invalid_role` | `artifact_assignment_mismatch` | `blocked` | `manual_only` |
| `task_invalid_status` | `task_status_invalid` | `blocked` | `manual_only` |
| `stale_concern_ownership`, `active_concern_reviewer_mismatch`, `active_concern_on_released_task` | `stale_concern_ownership` | `blocked` | `auto_repairable` if concern no longer matches current ownership; otherwise `operator_confirmable` |
| `released_concern_task_still_assigned_to_reviewer` | `stale_concern_ownership` | `blocked` | `operator_confirmable` |
| `released_task_has_assignee` | `ownership_pointer_mismatch` | `blocked` | `operator_confirmable` |

Repairability in this table is the read-resolver classification. It should stay
conservative. The repair planner may refine it after loading the relevant task,
assignment, artifact, and concern rows.

Repairability refinement rule:

- `auto_repairable`: exactly one coherent target exists and the repair does not discard or
  reinterpret started, submitted, or locked work.
- `operator_confirmable`: one likely target exists, but ownership history or active work
  could be affected.
- `manual_only`: required rows are missing, cross-case/cross-role mismatch exists, terminal
  or final artifact ambiguity exists, or multiple plausible targets exist.

Do not map `reviewer_skip_missing_restriction` into slot lifecycle findings. The new
release-and-ensure-restriction command should prevent that state atomically. Historical
missing-restriction audit can remain in legacy audit tooling or a one-off migration/repair
path outside core lifecycle.

### First Consumer Cutover

Cut over consumers in this order:

1. Case/task detail cards.
2. Live task rows.
3. Release dialogs and bulk-release validation.
4. Case explorer rows and filters.
5. Planner preview cards and filters.
6. Dashboard/focus counts and block summaries if still useful after explorer migration.

Start with narrower surfaces, then move to list/filter paths where query shape and
pagination stability are more sensitive.

### Mutation Strategy

Do not build a generic command gateway on day one.

Expose explicit command-check helpers:

```python
can_release_slot(facts, context)
can_reviewer_respond_to_concern(facts, context)
can_admin_override_pending_concern(facts, context)
can_admin_resolve_escalated_concern(facts, context)
```

Existing services may keep orchestration and persistence writes while delegating validity
checks to command-check helpers.

### Complexity Reductions

Keep phase one deliberately small:

- slot facts, not task-row lifecycle
- coarse work state only
- one finding model instead of separate admin reasons and integrity findings
- release action is policy over facts
- no broad restriction state in facts
- no full allowed-command list for rows
- no public case-level lifecycle contract in MVP
- repair planner outside read resolver
- protocol and planner are adapters
- existing ownership resolver is reused first

### Implementation Discipline

Keep these boundaries disciplined during implementation:

- Do not let deferred adapter work creep into Phase 1. Protocol, planner, explorer, and
  dashboard work must stay outside the core resolver until the first slot consumers are
  stable.
- Do not let repair planning become a read-path side effect. Reads produce facts and
  findings; only explicit command/job paths may apply repairs.
- Do not create a second task/work-status engine. Work state must wrap existing task and
  artifact helpers first, and new status logic should be added only when those helpers cannot
  answer a lifecycle question.
- Cut over one surface vertically instead of adding compatibility shims. A migrated surface
  updates backend schema/projection, generated frontend types, UI rendering/filtering,
  fixtures, and tests together.
- Keep `release_action` total on migrated surfaces and remove legacy release/admin-action
  mirrors from those surfaces in the same change.
- Preserve the facts/policy split. Facts load persisted scalar truth; release policy decides
  affordances; schema builders serialize the result.
- Keep list/card/live-row paths batch-first. Do not accept per-slot database walks as the
  initial integration strategy.
- Regenerate OpenAPI and frontend generated types in the same change that migrates a public
  surface. Do not add handwritten frontend compatibility types.
- Keep finding and release reason display copy outside facts and policy. Facts, findings,
  and release actions expose stable codes and context; schema/frontend display helpers own
  labels and release-reason copy.

### Phase 1 Acceptance Criteria

Phase 1 is complete only when:

- `resolve_slots(keys)` exists and is batch-first.
- `resolve_slot(key)` is a thin wrapper around `resolve_slots([key])`.
- `SecondaryRoleSlotFacts` contains scalar values only and no ORM objects.
- Findings are deterministic for the same persisted data.
- Finding summary priority is centralized and tested.
- Release policy returns all four `kind` states: `enabled`, `disabled`, `no_target`, and
  `not_applicable`.
- Release policy uses `SecondaryWorkflowReleaseReasonCode`, not
  `TaskReleaseEligibilityReasonCode`, at the new API boundary.
- Focused tests cover no-task, unassigned, assigned clear, pending concern, escalated
  concern, terminal work, duplicate active concern, stale concern, and blocking ownership
  finding.
- Restriction effects are loaded only for command-preview authority: release-dialog,
  bulk-preview, and release-and-block conflict-preview contexts; detail/card/planner/live-row
  surfaces omit them.
- Batch-first coverage is scale-sensitive: resolving more slots on the same page must not
  increase query count linearly with slot count.
- No migrated API/frontend lifecycle test relies on `release_eligibility`,
  `supports_create_restriction`, or `admin_action_status`. Private transition-policy tests may
  still cover backend-only implementation names when those names are not serialized.

### Cutover Guardrails

First vertical cutover target:

```text
case/task detail cards -> live task rows -> release dialogs and bulk release
```

Use case/task detail cards first because they prove the payload shape with lower pagination
and filter risk than list surfaces.

For the first list/card/live-row migration, add a query-shape regression guard. The exact
test can be query-count based or fixture/preload based, but it must fail if the resolver
falls back to one database ownership walk per slot.

## Migration Plan

### Phase 1: Core Slot Facts and Release Policy

- Add `services/secondary_workflow_lifecycle/`.
- Implement batch-first slot facts resolver and a single-slot wrapper.
- Map existing ownership resolver audit issues to slot findings.
- Derive MVP `WorkState` through existing task/artifact status and work-evidence helpers.
- Implement release policy over slot facts.
- Implement projection with release action plus findings.
- Add concern helpers with deterministic latest-current selection.
- Add focused tests for facts, findings, and release policy.
- Do not migrate mutation commands yet.

### Phase 2: Vertical Read-Model Cutover

Cut over these consumers to slot facts/projections without compatibility shims:

- case/task detail cards
- live task rows
- release dialogs and bulk-release validation

Implement Phase 2 as narrow vertical cutovers, not as a partial shared fallback layer. A
surface is either migrated and reads lifecycle payloads as authoritative, or it remains on
the legacy contract until its own cutover.

The first Phase 2 vertical cutover is live admin task detail:

- Live B/C/D `AdminWorkspaceTaskDetail` includes `lifecycle`.
- On migrated task details, top-level legacy `release_action` and `release_eligibility`
  are not part of the schema. Detail release affordance lives only at
  `lifecycle.release_action`.
- The direct task-detail response returns `AdminWorkspaceTaskDetail` directly. It must not
  accept or emit a `{ task_detail: ... }` compatibility envelope.
- Nested `case.task_cards` inside direct task-detail responses are visual context only for
  the migrated detail surface. They must not carry legacy `release_action` or
  `release_eligibility` projections.
- The detail inspector uses `lifecycle.release_action` for the focused live role and does
  not fall back to legacy live-row or card release actions once a focused detail lifecycle
  contract is present.
- Live Browse case-detail cards use the selected case detail's `task_details[].lifecycle`
  payload for release actions. Nested `case.task_cards` remain visual context and must not
  become a release fallback once the selected case detail lifecycle contract is present.
- If focused task detail loading fails, the inspector must show a task-detail-specific
  error with retry and keep release fail-closed. It must not silently fall back to live-row
  or card release actions.
- If selected case or task detail loading fails, cached query data is non-authoritative for
  mutation controls. Release dialogs and assignment controls must fail closed until the
  authoritative detail query succeeds again.
- Open release dialogs must be invalidated when the focused lifecycle authority changes,
  including task-detail errors, target id changes, release-action kind/reason changes, or
  restriction-effect authority changes.
- Detail lifecycle release actions do not carry restriction effects. Single-task release
  dialogs must refresh through the release-dialog preview, which returns executable
  `release_action` plus required `restriction_effects`.
- Live task rows include `lifecycle` and bulk release derives selected release command
  targets from visible rows' `lifecycle.release_action.task_id`, `task_uuid`, and `role`.
  Legacy row `release_action` and `release_eligibility` fields are no longer frontend
  release authority once row lifecycle is present.
- Planner preview task details may include `live_lifecycle` as a narrow adapter for live
  release actions displayed beside preview/planned state. Planner release controls must
  read `live_lifecycle.release_action`, not legacy task-card release fields.
- Case-list cards and release command internals remain on their current contracts until
  their own vertical cutovers.

For each surface, update together:

- backend projection/schema
- generated OpenAPI/frontend types
- frontend rendering/filtering/selection logic
- tests and fixtures
- docs when the public contract changes

Each migrated surface must remove its old lifecycle mirrors:

- `release_eligibility`
- `supports_create_restriction`
- `admin_action_status` when finding-derived summary/filter data replaces it

Add parity tests against current behavior for non-buggy cases, plus regression tests for:

- duplicate current active concerns
- stale ownership concerns
- locked/submitted task release disabled action
- no-target and not-applicable release actions
- blocking findings disabling release

### Phase 3: Mutation Precondition Migration

Move command preconditions onto explicit command-check helpers for:

- reviewer eligibility
- reviewer concern response
- admin pending override
- admin escalated concern resolution
- admin release
- release-and-ensure-restriction

Add tests for actor ownership and status-specific command rejection.

Current closure status:

- Reviewer eligibility, reviewer assignment-concern response, admin pending override,
  admin escalated concern resolution, and admin release now use explicit mutation
  precondition checks.
- Reviewer attestation is rejected while an assignment concern is active.
- Reviewer concern response is rejected for non-owner actors and after concern escalation.
- Normal admin concern resolution still rejects pending reviewer concerns; the explicit
  admin pending override path takes over a pending concern by moving it to admin escalation
  before normal admin resolution.

### Phase 4: Integrity Repair Planner

MVP closure:

- Repair planner is implemented outside the read resolver and read projection path.
- Safe automatic repair actions cover deterministic pointer and duplicate-assignment drift:
  `restore_task_assignment_pointer`, `restore_task_artifact_pointer`,
  `restore_artifact_assignment_pointer`, and `supersede_duplicate_active_assignments`.
- The `repair-secondary-slot` maintenance command provides the controlled dry-run/apply path for
  safe automatic plans. The executor applies only safe automatic plans, acquires the task ownership
  lock, audits `INTEGRITY_REPAIR_APPLIED` task/system events, clears corresponding findings by
  repairing source rows, and refreshes the slot query summary.
- Operator-confirmable/manual-only plans remain diagnostic only; full operator repair UI/API is
  deferred.
- Stale concern ownership repair is deferred beyond the Phase 4 MVP. Stale concern findings remain
  surfaced for operator/manual handling until an explicit concern repair command is specified.

### Phase 5: Remaining Legacy Field Removal

Closure criteria:

- Remove any remaining unmigrated `release_eligibility` fields from response schemas and
  generated frontend types.
- Remove migrated-surface `supports_create_restriction` usage and use
  `release_action.restriction_effects.will_ensure_restrictions`. Private transition-policy
  helpers may retain implementation-oriented naming if they are not serialized.
- Remove migrated-surface `admin_action_status`, `needs_admin_action`, and
  `admin_action_reasons` response fields. Case-list/explorer surfaces expose
  `lifecycle_summary` instead, with public action display data and finding summary data derived
  from lifecycle/query-summary authority.
  The internal case explorer `AdminCaseRow` transport also must not carry or synthesize these
  legacy fields; services consume query-summary rollups directly to project lifecycle summaries.
- Remove case-list task-card top-level `release_action`; release command targets must come from
  task-workspace lifecycle release actions and release preview responses.
- Treat `release_action.restriction_effects` as command authority. Top-level preview
  `restriction_effects` may remain only as aggregate/display metadata and must not construct
  release command targets.
- Source-aware stale preview recovery follows the selected preview source: stale
  `working_draft` previews recompute the working draft in place and keep `working_draft` as the
  preview source; stale `latest_saved` or `accepted_version` previews recompute a working draft
  and switch the returned preview source to `working_draft`. Accepted versions remain immutable
  recovery inputs, and recovery must not mutate accepted rows or auto-save the recovered working
  draft.
- Treat `release_and_block` as a server-owned conflict-resolution command that revalidates
  lifecycle release authority at execution time. This server recomputation model is the chosen
  authority boundary for the shipped command.
- Regenerate OpenAPI and frontend generated types.
- Remove frontend fallback logic and legacy fixtures.
- Update API tests to assert `release_action.kind` and fail-closed release authority.

Phase 5 is closed when these legacy response fields, generated types, frontend fallbacks,
fixtures, and release-command authority paths are removed from the migrated surfaces. Later
adapter or hardening work must not add compatibility mirrors back to close a local gap; it
must either use lifecycle/query-summary authority or explicitly mark the target surface as
unmigrated.

### Phase 6: Stage 3 Adapter Backlog

Phase 6 is residual adapter and hardening work after Phase 5 and the completed Stage 3
query-summary migration. It is not a mandate to reopen completed Phase 5 legacy-field removal,
completed Stage 3 broad-query authority, or completed Stage 2 lifecycle/release authority.
Revisit those closed areas only to fix a regression against the invariants below or when a
later spec deliberately changes the contract.

Stage 2 closure items that must remain regression-covered:

- Migrated task-workspace detail, live-row, single-release, bulk-release, and planner-detail
  surfaces use lifecycle release authority and fail closed when that authority is stale,
  missing, malformed, disabled, hidden, or errored.
- Release dialogs and bulk release submit executable command targets derived from
  release-dialog and bulk-preview `release_action`, not from row/card/task context fallbacks.
- Live task-workspace admin-action filtering, paging, and counts are backend-owned and derived
  from lifecycle finding summaries. Frontend code may render filter controls and chips, but it
  must not become the authority for filtered result sets. The Stage 2 implementation may use a
  bounded batch scan to preserve exact semantics; Stage 3 owns any broader SQL/materialized
  lifecycle-summary optimization needed for large result sets.
- Canonical task-level protocol deviations that already write both `SystemEvent.case_id` and
  `SystemEvent.task_id` remain visible in admin read models and excluded from no-action
  filters.

Completed Stage 3 adapter closure items that must remain true:

- `SecondaryWorkflowQuerySummary` is the broad-query lifecycle authority for secondary B/C/D slot
  admin-action filtering, counting, sorting support, and summaries. Broad reads must repair all
  missing or stale candidate summaries before applying summary predicates, and route handlers that
  can repair summaries must commit the read transaction.
- Keep the shared task-level protocol lifecycle adapter as the only place where task protocol
  events are converted into `SecondaryRoleSlotFinding` values. Lifecycle payload builders and
  query providers may append those adapter findings, but must not reimplement protocol finding
  shape or summary priority locally.
- Preserve phase-one protocol semantics: protocol deviations are audit/admin signals and have
  no close/resolve command or lifecycle mutation path.
- Attach protocol findings as adapter findings only where a task/slot-specific lifecycle
  projection can represent them truthfully. Case-only protocol findings remain case-level
  signals until a later case-level lifecycle contract exists.
- Keep Stage 3 migrated filtering and counting backend-owned: exact totals, pagination, explorer
  counts, dashboard/focus buckets, block summaries, and live task public action filters must not
  depend on frontend filtering or page-local approximations. Future matrix, rater summary, and
  task summary proofing remains Stage 4/backlog hardening unless those routes change authority.
- Block and dashboard broad readers batch preview snapshots, accepted versions, source
  freshness, and block summaries instead of re-walking lifecycle state per block.
- Planner preview reads must select their source explicitly with `plan_selection`: working draft,
  latest saved plan, or a specific accepted version. Accepted-version ids are meaningful only with
  the accepted-version source, and frontend cache keys must include the explicit source inputs.
- Migration `20260507_000067` creates the summary schema only. It must not seed approximate
  lifecycle summary rows in SQL because the lifecycle provider is the summary authority.

Stage 3 acceptance criteria that remain regression boundaries:

- Task-level protocol deviations are represented through canonical task summary rows and shared
  protocol adapter findings. Case-only protocol deviations appear in case-level admin action
  summaries and filters as `protocol_deviation`/`action_required`, are excluded from `no_action`,
  and do not create B/C/D task release affordances.
- No API, generated type, or workflow/admin UI exposes a protocol deviation close/resolve
  command unless a later spec explicitly changes phase-one semantics.
- Explorer/dashboard/focus/block admin-action filters and live task workspace public action
  filters produce correct totals across pagination from backend query-summary paths.
- Query-shape coverage prevents per-slot/per-row lifecycle walks on migrated broad readers.
- Protocol compatibility readers have been removed from normal task-level protocol read paths;
  canonical task+case events are the only normal task-level protocol shape.
- Planner adapter additions preserve the Stage 2 rule that stale planner preview blocks
  planner mutations while live release actions remain available only from current
  `live_lifecycle` authority.

Phase 6 close-out and future hardening:

- Expand route-level query-shape coverage when broad readers or route composition change.
- Completed: temporary protocol compatibility readers are removed from the normal read path after
  backfill confidence, so canonical task+case events are the only task-level protocol read shape.
- Completed: block planner and dashboard focus readers reuse batched block/query-summary paths
  instead of issuing per-block preview/version/lifecycle reads.
- Completed: planner preview case-list filters advertise only matchable states in the selected
  preview source.
- Completed for correctness: SQL-backed draft sort ranks use database ordering and pagination
  over a queryable rank relation. The current `UNION ALL` rank subquery satisfies Phase 6
  correctness; persisted or materialized rank storage is future performance work only if preview
  scale requires it.
- Deferred future hardening: continue matrix, rater summary, and task summary proofing only when
  those routes change authority or need additional route-level query-shape coverage.

Phase 6 is closed when the targeted preview/filter regressions pass and this section accurately
distinguishes completed adapter cleanup from non-blocking future performance or route-proofing
work. Remaining matrix/rater/task summary proofing and persisted draft-rank storage are not Phase 6
blockers unless their route authority changes.

### Phase 7: Docs and Dead-Path Cleanup

Phase 7 closes docs/test traceability and removes remaining compatibility dead paths. It is not
a new lifecycle migration phase.

Closed Phase 7 items:

- Admin workspace and task ownership docs reference this lifecycle spec as the release,
  ownership, and restriction authority for Anes-B/C/D slots.
- Obsolete implementation-plan sections are historical only and must not override the closed
  surface-boundary, Stage 3 query-summary, or Phase 6 adapter decisions above.
- Stale modal/file/endpoint references are removed or explicitly marked out of scope.
- Visible UI copy uses `task restrictions` for B/C/D per-task restriction ledger rows and
  `blocked evaluators` for case-level reviewer-exposure/manual blocked-evaluator context.
  Public admin workspace contracts use `additional_restriction_blocked_evaluators`; the
  old `additional_assignment_exclusions` wire name is removed.
- `TaskContextResponse.artifact` is removed. `TaskContextResponse.case_artifact` is the only
  task-context case artifact field; there is no high-risk out-of-scope exception for the alias.
- Phase 7 contract guards reject `AdminPlanner*`, `adminPlanner*`, `planner_snapshot`,
  `snapshot_selection`, and `release_eligibility` in generated OpenAPI/search contracts.
  Migrated workspace task schemas must not regain top-level `release_action` mirrors.
- Planner publish uses `AdminAssignmentPlanPublishRequest`; the retired
  `AdminPlannerPublishRequest` name is not a compatibility alias.

Traceability requirements:

- Terminal/submission ownership closeout remains covered by service/API tests that submit or
  lock work, close the ownership ledger, preserve terminal artifacts, and reject active-current
  terminal drift.
- Planner-only restriction mutation authority remains covered by backend command checks and
  frontend workspace capability tests. Planner mutations require the current actionable Planner
  Studio working draft.
- Browse read-only ledger behavior remains covered by selected-task detail and workspace dialog
  tests. Browse may display live lifecycle release authority and read-only restriction/blocked
  evaluator context, but it must not expose B/C/D task restriction mutation controls.
- Release-and-block ownership closeout remains covered by workflow progression API tests that
  exercise the server-owned conflict command, release the live task, ensure the restriction, and
  assert ownership/artifact closeout behavior from the backend mutation rather than frontend
  sequencing.
- The renamed blocked-evaluator contract remains covered by admin workspace dialog tests that
  assert `B/C/D blocked evaluators` and distinguish that case-level context from B/C/D task
  restrictions.
- The default Playwright suite includes the B/C/D task-restriction cutover path:
  create restriction -> recompute and save the plan -> publish. The broader study cohort browser
  suite remains expensive/manual coverage.

## Test Strategy

Use small focused tests plus one slot facts/projection parity matrix.

Focused tests should cover:

- reviewer cannot respond after concern escalates
- admin normal resolve cannot resolve pending concern
- admin explicit override can handle pending concern
- reviewer attestation is rejected while an active concern exists
- duplicate current active concerns do not duplicate read rows
- mutation commands reject duplicate current active concerns
- blocking findings disable release and normal lifecycle commands
- release policy returns enabled, disabled, no-target, and not-applicable
- existing restriction changes preview from create-new to ensure-existing
- command checks reject disallowed actor/status combinations on detail/modal command surfaces
- repair planner classifies safe automatic, operator-confirmable, and manual-only repairs
- safe repair actions clear their corresponding findings

Slot parity matrix should include at least:

- slot with no task
- unassigned B/C/D task
- assigned clear B/C/D task
- assigned pending concern
- assigned escalated concern
- active work
- terminal work with release disabled
- duplicate active concern for current ownership
- stale concern ownership
- blocking ownership finding
- auto-repairable ownership pointer drift
- manual-only missing artifact or cross-case pointer drift
- existing active restriction for release preview

Stage 2 closure regression tests must stay in CI for:

- stale single release fails closed when focused detail authority is stale or errored
- stale bulk release fails closed when selected rows are hidden, stale, duplicated, or
  missing executable lifecycle targets
- malformed enabled `release_action` without complete target ids cannot submit
- live-row lifecycle payloads omit `restriction_effects`
- migrated surface schemas do not expose legacy release/admin mirrors
- single and bulk release preview share `ReleasePreviewTarget`, single and bulk submit share
  `ReleaseCommandTarget`, and submit targets require backend-refreshed `authority_key`
- generated OpenAPI/frontend types match the closed schema contract
- preview query state cannot inherit live-only filters
- lifecycle adapter query-shape coverage catches per-slot database walks
- stale planner preview blocks planner mutation but permits live release action

Stage 3 closed adapter regressions should continue to cover:

- canonical task-level protocol deviation visibility remains covered in admin read-model
  regressions
- case-only protocol deviation appears in case action summaries, explorer/dashboard/focus
  counts, and case-level admin-action filters
- case-only protocol deviation does not create task-specific release authority
- protocol deviations remain present and expose no close/resolve command
- explorer/dashboard/focus lifecycle admin-action filters stay backend-owned across pagination
  and query-shape tests

Stage 4/backlog adapter hardening and regression coverage should preserve:

- canonical task+case protocol deviation readers remain the normal read path after backfill
  confidence
- legacy task-only protocol compatibility remains retired from normal task-level protocol reads
- preview A not-applicable case context when planner adapter scope expands

Phase 7 docs/dead-path coverage should preserve:

- `TaskContextResponse` OpenAPI/API tests assert `case_artifact` is present and deprecated
  `artifact` is absent.
- Terminal/submission closeout tests assert the active ownership segment is closed and terminal
  work artifacts remain the read authority.
- Workflow progression release-and-block tests assert conflict recomputation, restriction
  creation, and ownership closeout for the server-owned command.
- Task restriction create/resolve request tests reject unknown legacy/dead-path body fields
  rather than silently accepting compatibility shims.
- Workspace capability/dialog tests assert Browse read-only restriction ledger behavior,
  planner-only restriction mutation authority, and the `blocked evaluators` visible-copy
  contract.
- Exposure override tests should assert terminal prior work is read-only evidence and started
  incomplete preserved work is the only lifecycle state eligible for `Fresh Assignment` or
  `Reinstate Prior Work`.
- Default Playwright coverage asserts task-restriction create, recompute/save, and publish; the
  study cohort suite remains manual/expensive residual coverage.
