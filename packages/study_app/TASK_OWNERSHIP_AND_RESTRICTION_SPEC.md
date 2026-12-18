# Task Ownership, Work Artifact, and Restriction Spec

## Document Status

This is the current source of truth for ownership ledger, per-rater work artifact, and task
restriction architecture.

For Anes-B/C/D lifecycle state, assignment concern ownership, protocol-deviation semantics,
release-action projection, and release/restriction command semantics, use
[Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md). Where that lifecycle spec
conflicts with older live-release or admin-workspace text here, the lifecycle spec wins.

## Purpose

This document defines the target architecture and rollout plan for:

- per-rater work artifacts linked to a canonical task
- ownership ledger semantics for live assignment history and timing
- task restriction create/resolve behavior and conflict handling in the admin `Cases`
  experience
- Browse vs Planner Studio ownership boundaries for mutable actions

This spec is intended to be implementation-ready for a new engineering team that has not
worked in this codebase before.

It extends and complements:

- [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md)
- [Admin Cases Workspace Spec](ADMIN_CASES_WORKSPACE_SPEC.md)

## Why This Spec Exists

The system uses one canonical `Task` row per `case_id + role`. Earlier releases also
stored reviewer-owned workflow state, timer state, and draft/final artifacts directly on
that canonical row:

- canonical task identity
- reviewer-owned workflow state, timer state, and draft/final artifacts

That historical coupling caused two important problems this spec was written to solve:

1. Releasing or reassigning a task used to be destructive
   - admin release and planner reassignment reused the same `Task` row
   - the retired release/reset path cleared draft state, timing fields, and workflow progress
   - if the same rater later regained ownership, their prior work was lost

2. The admin task restriction UX must stay centered on the active restriction ledger and
   explicit add-control flow
   - candidate checkbox walls do not scale to 25-30 raters and must not be restored
   - restrictions must remain auditable task-scoped ledger entries
   - shipped create/resolve controls must be gated by the current Planner Studio
     working-draft context, not by raw `mode=live|preview`

## Current Behavior Summary

These are current facts, not desired behavior.

### Release / reassignment

- Admin release and planner publish reassignment use artifact-preserving ownership
  transitions.
- Release closes the active ownership segment, persists timer/progress state onto the
  current `TaskWorkArtifact`, marks that artifact released, clears the canonical task's
  live assignee, and does not delete drafts/finals or erase artifact timing state.
- Reassignment to a different rater creates a fresh work artifact for that rater and does
  not expose the prior rater's draft/final/work-in-progress content.
- Reassignment back to the same rater may reconnect that rater to the most recent
  resumable unfinished artifact for the canonical task.
- The destructive reset behavior is historical/retired. References to
  `reset_secondary_task_for_reassignment()` describe the old implementation path and must
  not be treated as current release/reassignment behavior.

### Current canonical persistence

- `Task` remains the canonical `case_id + role` task slot and points at the current work
  artifact when one is attached.
- `TaskWorkArtifact` stores reviewer-owned draft/timer/progress state for a canonical task.
- `TaskDraft` and `TaskFinal` are artifact-aware through `task_work_artifact_id`.
- `AssignmentDecision` records ownership history, including:
  - `assigned_user_id`
  - `decided_at`
  - `released_at`
  - `replaces_assignment_id`
  - `task_work_artifact_id`

### Current admin restriction UX

- `TaskRestrictionsSection` is the active restriction ledger plus explicit add-control
  surface in [TaskRestrictionsSection.tsx](frontend/src/pages/admin/task-workspace/TaskRestrictionsSection.tsx).
- The shipped backend restriction API supports:
  - `GET /api/admin/task-workspace/restrictions`
  - `POST /api/admin/task-workspace/live/tasks/{task_id}/restrictions`
  - `POST /api/admin/task-workspace/live/tasks/{task_id}/restrictions/{restriction_id}/resolve`
- The `live/tasks` route naming identifies the task being restricted; it is not UI ownership
  authority for Browse mutation controls.
- Restriction summaries already contain:
  - `source`
  - `reason_code`
  - `reason_note`
  - `created_by`
  - `resolved_by`
  - timestamps
- Shipped B/C/D task restriction mutation scope is create + resolve under the current
  Planner Studio working-draft context. Raw `mode=live|preview` is not a mutation
  boundary.
- Restriction metadata edit/PATCH is deferred design work, not active required work for
  Phase 7 closeout.
- Historical non-authoritative note, do not restore: earlier implementations described a
  candidate checkbox list and mode-gated mutation authority. The current UX contract is the
  ledger plus add-control flow with current Planner Studio working-draft gating.

### Current reviewer exposure override UX

Reviewer exposure from preserved prior B/C/D work is not a task restriction. It is a hard
planner exclusion unless an admin creates an audited exposure override from the current
actionable Planner Studio working draft.

- `task_assignment_exposure_overrides` records the override ledger. Rows are scoped to
  `case + B/C/D task/role + evaluator + exposure_source`; the shipped source is
  `prior_review_work`.
- Active overrides reduce only the prior-review-work exclusion for the exact
  case/task/evaluator. They must not bypass Anes-A exposure, active case participant exposure,
  patient-care exposure, ineligible role membership, or active task restrictions.
- The Assignment Eligibility modal renders an `Exposure Blocks` section between case-level
  blocked evaluators and B/C/D task restrictions.
- `Fresh Assignment` allows the planner to consider the reviewer again while preserving prior
  work for audit. If published, the reviewer starts with a new blank `TaskWorkArtifact`; prior
  released work is not resumed.
- `Reinstate Prior Work` allows the planner to reconnect the reviewer to preserved prior work
  for the same case/task role. If published, the ownership ledger remains append-only: a new
  active `AssignmentDecision` is created and the released artifact is resumed.
- Exposure override controls are lifecycle-aware. Completed, submitted, or locked prior reviewer
  work is read-only exposure evidence and must not offer `Fresh Assignment` or
  `Reinstate Prior Work`. Started incomplete preserved work may offer either action when the
  current Planner Studio working draft is actionable; the backend enforces the same lifecycle
  distinction.
- Applying an override during publish marks that override `applied`, so it no longer acts as an
  open-ended future bypass. A later reassignment needs a new explicit admin decision.
- Creating an override invalidates planner freshness and refreshes the working draft, just like
  other planner-owned input mutations.

## Locked Decisions

These decisions are considered locked unless superseded by a later spec.

### Canonical task model

- `Task` remains the canonical task identity for `case + role`.
- Do not create a new `Task` row each time ownership changes.
- Do not continue using `Task` itself as the owner of reviewer-specific work state.

### Ownership ledger

- Ownership history is a first-class concept.
- The canonical ownership ledger is based on `AssignmentDecision`, extended as needed.
- The system must preserve the history of when a reviewer owned and did not own a task.
- UI `Total time` must mean `ownership time`, not raw wall-clock elapsed time since task creation.

### Work artifact model

- Reviewer work must be stored in a per-rater work artifact linked to the canonical `Task`.
- Different raters must never share the same work artifact.
- If the same rater regains ownership of the same task later, the system may reconnect them to their prior unfinished artifact.
- Releasing a task must end ownership without destroying prior work.

### Restriction model

- `Task Restriction` is planner-owned.
- Shipped restriction mutation is create + resolve in `Planner Studio` when the current
  actionable working draft permits it.
- Restriction metadata edit/PATCH and hard removal semantics are deferred unless a later
  spec explicitly promotes them back into active scope.
- `Browse` may show restriction ledger/history read-only.
- `Browse` may mutate live Anes-A staffing through the Anes-A anesthetists controls when the
  live case/detail context authorizes that staffing change.
- This spec does not define live release authority. `Release task`, `release_and_block`,
  and planner-preview live release affordances are governed by
  [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md): live detail uses
  `lifecycle.release_action`, and planner preview uses `live_lifecycle.release_action`
  for current live release authority.
- `Browse` does not own mutation authority for:
  - `Anes-B/C/D Task Restrictions`

### Conflict handling

- If an admin tries to restrict the currently assigned live evaluator, the system must show a conflict modal.
- The modal must offer explicit choices:
  - `Block for future recompute only`
  - `Release live task and block`
  - `Cancel`
- Do not auto-release as a side effect of adding a restriction.

### Time semantics

- `Active time`
  - cumulative active/running timer time for one work artifact
- `Ownership time`
  - cumulative time intervals during which a given reviewer owned the task assignment
- `Wall-clock elapsed`
  - derivable separately
  - not the primary UI time metric

## Canonical Domain Model

### 1. `Task`

Purpose:

- canonical task slot for one `case + role`
- stable identity used by routes, admin tables, workflow entry, and integrations

Responsibilities:

- case/role identity
- current assignee summary
- current task status summary
- current due date
- pointer to the current work artifact
- pointer to the current ownership segment if needed

`Task` must no longer be the durable owner of reviewer-specific draft/timer/progress data.

### 2. `AssignmentDecision` as ownership ledger

Purpose:

- record every ownership segment for a canonical task
- support audit history
- support ownership-time calculation

Required responsibilities:

- record who owned the task
- when ownership began
- when ownership ended
- why ownership ended
- which work artifact was used during that ownership segment
- chain previous ownership through `replaces_assignment_id`

### 3. `TaskWorkArtifact`

Purpose:

- store one reviewer’s work state for one canonical task
- isolate reviewer-owned drafts/timers/progress from other reviewers

One reviewer can have at most one active/resumable unfinished artifact per canonical task.

When a different reviewer gets the task:

- they must receive a new work artifact
- they must not see or inherit the prior reviewer’s draft data

When the same reviewer regains the task:

- the system may resume the reviewer’s prior unfinished artifact

## Required New / Changed Objects

### `TaskWorkArtifact` (new table)

Recommended fields:

- `id: UUID`
- `task_id: UUID`
- `case_id: UUID`
- `role: StudyRole`
- `owner_user_id: UUID`
- `status: TaskWorkArtifactStatus`
- `current_assignment_id: UUID | None`
- `created_by_assignment_id: UUID | None`
- `resumed_from_artifact_id: UUID | None`
- `task_step: TaskStep`
- `opened_at: datetime | None`
- `started_at: datetime | None`
- `plan_completed_at: datetime | None`
- `manual_chart_review_completed_at: datetime | None`
- `initial_plan_completed_at: datetime | None`
- `chat_ehr_chart_review_completed_at: datetime | None`
- `updated_plan_completed_at: datetime | None`
- `questionnaire_started_at: datetime | None`
- `submitted_at: datetime | None`
- `locked_at: datetime | None`
- `draft_version: int`
- `final_version: int`
- `raw_elapsed_seconds: int`
- `system_active_seconds: int`
- `self_reported_inactive_seconds: int`
- `adjusted_active_seconds: int`
- `milestone_timings_json: dict`
- `initial_plan_raw_elapsed_seconds: int`
- `initial_plan_active_seconds: int`
- `plan_completion_raw_elapsed_seconds: int`
- `plan_completion_active_seconds: int`
- `last_resumed_at: datetime | None`
- `last_released_at: datetime | None`
- `created_at`
- `updated_at`

Recommended enum:

- `TaskWorkArtifactStatus`
  - `active`
  - `released`
  - `submitted`
  - `locked`
  - `abandoned`
  - `superseded`

### `AssignmentDecision` (extend existing table)

Keep existing fields and add:

- `task_id: UUID | None`
- `task_work_artifact_id: UUID | None`
- `ownership_ended_at: datetime | None`
- `ownership_end_reason: AssignmentOwnershipEndReason | None`

Recommended enum:

- `AssignmentOwnershipEndReason`
  - `released`
  - `submitted`
  - `locked`
  - `superseded`
  - `voided`
  - `admin_correction`

Notes:

- `decided_at` remains the ownership start time.
- `released_at` remains for backward compatibility and release-specific analytics.
- New code should write `ownership_ended_at` for all ownership-ending transitions, not only release.

### `Task` (extend existing table)

Keep existing identity shape and add:

- `current_work_artifact_id: UUID | None`
- `current_assignment_decision_id: UUID | None`

Transition note:

- existing timing/progress fields may remain on `Task` during migration as mirrored/derived compatibility fields
- long-term source of truth should be the active work artifact

### `TaskDraft` / `TaskFinal` (extend existing tables)

Add:

- `task_work_artifact_id: UUID`

Keep `task_id` during migration for compatibility and export stability.

Rule:

- drafts and finals belong to a specific work artifact, not just a canonical task

## Behavioral Requirements

### Release behavior

When a live task is released:

1. close the current ownership segment
2. persist the final timer snapshot onto the current work artifact
3. mark the work artifact `released`
4. do not delete drafts or finals for that artifact
5. clear the canonical `Task` assignee and move it to `task_needs_reassignment`
6. clear `Task.current_work_artifact_id`
7. create queue state as needed

### Reassignment to a different reviewer

When a different reviewer is assigned:

1. create a new ownership segment
2. create a new work artifact
3. attach the canonical `Task` to the new artifact
4. initialize the new artifact to a clean workflow state
5. do not expose any prior reviewer draft/final/work-in-progress content

### Reassignment back to the same reviewer

When the same reviewer regains ownership later:

1. create a new ownership segment
2. reuse the reviewer’s most recent resumable unfinished artifact for that canonical task
3. reconnect the canonical `Task` to that artifact
4. continue active time from the stored artifact counters
5. ownership time excludes the gap where the reviewer did not own the task

### Submission / lock

When a reviewer completes the task:

1. persist final state onto the current work artifact
2. mark work artifact `submitted` / `locked`
3. close the ownership segment with `ownership_ended_at`
4. record end reason `submitted` or `locked`

### Restriction conflict behavior

If an admin restricts the currently assigned live evaluator:

- show conflict modal
- explain:
  - the rater currently owns the live task
  - restrictions affect future matching/recompute
  - releasing the task is a separate operational action
- choices:
  - `Block for future recompute only`
    - create restriction
    - keep live ownership intact
  - `Release live task and block`
    - run the server-owned `release_and_block` command
    - recompute current lifecycle release authority at execution time
    - ensure the task restriction as part of the same command
    - recommend `Recompute assignments`
  - `Cancel`

## UI Requirements

### Cases workspaces

#### Browse inspector

Allowed actions:

- `History`
- live `Anes-A Anesthetists` staffing edits when authorized by the current live case/detail
  context
- live release actions only when authorized by
  [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md) lifecycle authority

Restriction mutation controls are read-only here for Anes-B/C/D task restrictions.

Do not show:

- `Anes-B/C/D Task Restrictions` create/resolve controls

#### Planner Studio inspector

Owns:

- `Anes-A Anesthetists`
- `Anes-B/C/D Task Restrictions` create/resolve controls when the current actionable
  working draft permits mutation

May display live release affordances beside preview state only from
`live_lifecycle.release_action`; release authority remains owned by
[Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md).

Rename:

- `Anesthetists` -> `Anes-A Anesthetists`
- `Task restrictions` -> `Anes-B/C/D Task Restrictions`

### Restriction editor UI

Use an active restriction ledger plus explicit add-control flow. Do not restore the
historical candidate checkbox wall.

#### Add restriction controls

- searchable combobox: `Add restricted rater`
- `Reason` select
- optional `Reason note`
- `Add restriction` button

#### Active restriction ledger

Each active row shows:

- rater name
- username
- reason code
- reason note
- source
- created by
- created at
- actions:
  - `Resolve`, when permitted

#### Mutation behavior

- shipped membership mutation:
  - add restriction
  - resolve restriction
- deferred metadata mutation:
  - update `reason_code`
  - update `reason_note`
  - PATCH/update endpoint support

### Time display

Workflow/task UI must use:

- `Total time` label for ownership time

Tooltip/help text should define it as:

- cumulative time periods where the reviewer owned the task assignment

## API / Schema Requirements

### New schema types

Add new workflow/admin schema types for:

- `TaskWorkArtifactSummary`
- `TaskOwnershipSegmentSummary`
- `TaskRestrictionConflictPreview`

Recommended fields:

#### `TaskWorkArtifactSummary`

- `id`
- `task_id`
- `task_uuid`
- `owner_user_id`
- `owner_display_name`
- `status`
- `task_step`
- `draft_version`
- `final_version`
- `opened_at`
- `started_at`
- `submitted_at`
- `locked_at`
- `raw_elapsed_seconds`
- `system_active_seconds`
- `adjusted_active_seconds`

#### `TaskOwnershipSegmentSummary`

- `assignment_decision_id`
- `task_id`
- `task_uuid`
- `task_work_artifact_id`
- `owner_user_id`
- `owner_display_name`
- `started_at`
- `ended_at`
- `end_reason`
- `released_at`
- `published_at`

### Deferred restriction metadata update endpoint

Potential future addition; not part of the current task-workspace route surface or Phase 7
required work:

- `PATCH /api/admin/task-workspace/restrictions/{restriction_id}`

Payload:

- `reason_code`
- `reason_note`

Response:

- updated restriction summary
- `refresh_hint`

### Restriction create endpoint enhancement

Extend create flow to support conflict preview.

Recommended shape:

- `POST /api/admin/task-workspace/live/tasks/{task_id}/restrictions`
  - accepts `conflict_resolution`:
    - `block_only`
    - `release_and_block`

Alternative acceptable shape:

- separate preview endpoint plus existing create endpoint

Required backend behavior:

- if restricted user is current live assignee and caller did not provide explicit conflict resolution:
  - return conflict preview response, not silent success

### Task detail endpoints

Extend task detail responses to include:

- `current_work_artifact`
- `ownership_segments`
- `ownership_time_seconds`

Use cases:

- admin history/timeline
- future workflow detail UI
- analytics/export support

## File-Level Requirements

### Backend models and migrations

Required files:

- [models.py](src/study_app/models.py)
  - add `TaskWorkArtifact`
  - extend `AssignmentDecision`
  - extend `Task`
  - extend `TaskDraft`
  - extend `TaskFinal`
- new Alembic migration under:
  - `alembic/versions/`

Migration requirements:

1. create `task_work_artifacts`
2. add additive nullable columns to `tasks`, `assignment_decisions`, `task_drafts`, `task_finals`
3. backfill one initial artifact per current `Task`
4. backfill `task_work_artifact_id` for existing drafts/finals
5. backfill `AssignmentDecision.task_id` where possible
6. backfill `AssignmentDecision.task_work_artifact_id` for active assignments where possible

### Backend workflow and reassignment services

Implementation touchpoints:

- [task_reassignment.py](src/study_app/services/task_reassignment.py)
  - artifact release / artifact creation / artifact reuse logic
  - retired destructive reset path must not be restored for release/reassignment
- [admin_release.py](src/study_app/services/transitions/admin_release.py)
  - close ownership segments
  - preserve artifacts
  - support `release_and_block`
- [block_planner_publish.py](src/study_app/services/block_planner_publish.py)
  - assign new artifacts for different raters
  - reconnect old artifacts for same-rater resume
  - preserve artifact isolation during planner publish reassignment
- [task_timer_events.py](src/study_app/services/task_timer_events.py)
  - operate on work artifact state
- [transitions/task_progression.py](src/study_app/services/transitions/task_progression.py)
  - write progress/timers to current work artifact
  - close ownership on submit/lock
- [workflow_common.py](src/study_app/services/workflow_common.py)
  - draft/final helpers must become artifact-aware
- [workflow_context.py](src/study_app/services/workflow_context.py)
  - read current artifact and ownership summaries

### Backend admin restriction services

Current required scope:

- [task_workspace.py](src/study_app/routes/admin/task_workspace.py)
  - keep conflict-aware create semantics
  - keep resolve semantics for existing task restrictions
- [task_restrictions.py](src/study_app/services/task_restrictions.py)
  - keep create preview / conflict detection helper behavior
- [schemas_admin_workspace.py](src/study_app/schemas_admin_workspace.py)
  - keep request/response types for restriction create conflict preview
- [schemas_workflow.py](src/study_app/schemas_workflow.py)
  - add work artifact and ownership segment summaries
- [schemas_admin.py](src/study_app/schemas_admin.py)
  - extend task detail/admin detail types

Deferred, not Phase 7 required scope:

- restriction metadata PATCH endpoint
- update-metadata service for `reason_code` / `reason_note`
- request/response types for restriction metadata update

### Frontend admin cases / planner

Current required scope:

- [TaskWorkspaceInspector.tsx](frontend/src/pages/admin/task-workspace/TaskWorkspaceInspector.tsx)
  - Browse inspector keeps restriction mutation read-only and delegates release controls to
    lifecycle authority
  - Planner Studio owns create/resolve controls when the current actionable working draft
    permits mutation
  - rename `Anesthetists` to `Anes-A Anesthetists`
- [TaskRestrictionsSection.tsx](frontend/src/pages/admin/task-workspace/TaskRestrictionsSection.tsx)
  - maintain searchable add flow + active restriction ledger
  - expose resolve action when permitted
  - trigger conflict modal
- [useSelectedAdminTaskDetail.ts](frontend/src/pages/admin/task-workspace/useSelectedAdminTaskDetail.ts)
  - gate mutation authority on the current Planner Studio working draft, not raw `mode` or
    workspace alone
- [selectedTaskDetailModel.ts](frontend/src/pages/admin/task-workspace/selectedTaskDetailModel.ts)
  - normalize new task detail fields:
    - current artifact
    - ownership segments
- [WorkspaceDialogs.tsx](frontend/src/pages/admin/task-workspace/WorkspaceDialogs.tsx)
  - add restriction conflict modal
- [api/admin.ts](frontend/src/api/admin.ts)
  - add conflict-aware create API
  - extend task detail types
- [api/generated/openapi.ts](frontend/src/api/generated/openapi.ts)
  - regenerate after backend schema changes
- [pages.css](frontend/src/styles/pages.css)
  - new restriction ledger UI styles

### Frontend workflow/task detail

Required files:

- [routes/tasks.py](src/study_app/routes/tasks.py)
  - draft/final/task responses must be artifact-aware
- task detail frontend surfaces that render timing
  - update `Total time` semantics to ownership time
- timer hooks/tests
  - ensure ownership gap does not inflate displayed total time

### Analytics / exports / timeline

Required files:

- [admin/timeline.py](src/study_app/services/admin/timeline.py)
  - include ownership ledger and artifact reuse events
- [exports.py](src/study_app/services/exports.py)
  - export artifacts and ownership segments
- dashboard/operations summaries using task timing
  - verify they reference the right source after artifact migration

## Rollout Plan

### Phase 1: Additive data model

Deliverables:

- additive schema changes
- `TaskWorkArtifact` table
- additive ownership ledger columns
- migration and backfill

Exit criteria:

- existing app still functions with compatibility reads
- every existing task has one backfilled artifact

### Phase 2: Dual-write service layer

Deliverables:

- workflow progression writes to task + artifact compatibility fields
- release/reassign writes ownership ledger fields
- drafts/finals write artifact ids

Exit criteria:

- no destructive reset remains on release/reassign
- assignment changes preserve prior artifacts

### Phase 3: Assignment artifact semantics

Deliverables:

- different-rater assignment => new artifact
- same-rater reassignment => resumable artifact reuse
- ownership segment close/open logic implemented

Exit criteria:

- manual release no longer destroys prior work
- same-rater resume works end to end
- different-rater reassignment starts clean

### Phase 4: Admin restriction UX and conflict flow

Deliverables:

- planner-only restriction create/resolve controls
- searchable add flow
- active restriction ledger
- conflict modal with `block_only` vs `release_and_block`

Exit criteria:

- Browse inspector keeps restriction mutation read-only and delegates release authority to
  [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md). Browse may still own live Anes-A
  staffing mutation when the live case/detail context permits it.
- Planner Studio owns create/resolve mutation when the current actionable working draft
  permits it
- conflict flow is explicit and non-destructive by default

### Phase 5: UI time semantics and projections

Deliverables:

- task/workflow UI uses ownership time for `Total time`
- task detail/admin detail expose artifact + ownership summaries
- timeline/export support added

Exit criteria:

- timing labels align with locked semantics
- analytics can compute wall-clock elapsed separately

### Phase 7: Docs and Test Traceability Closeout

Phase 7 is documentation and dead-path cleanup. It does not reopen the completed ownership,
artifact, restriction, or lifecycle contracts unless a regression is found.

Closed contracts that must remain traceable:

- Terminal/submission closeout: submission and lock paths persist final state onto the current
  `TaskWorkArtifact`, close the active `AssignmentDecision` ownership segment, and use terminal
  work-artifact state as the read authority. Coverage is anchored by
  `test_actorless_terminal_closeout_closes_current_artifact_ledger`,
  `test_terminal_closeout_supersedes_active_assignment_concern`, and workflow progression
  submit/lock tests.
- Planner-only restriction mutation authority: B/C/D task restriction create/resolve controls
  are planner-owned and require the current actionable Planner Studio working draft.
  Browse may display live release affordances through lifecycle authority, but it must not own
  B/C/D task restriction mutation. Browse live Anes-A staffing mutation remains allowed when the
  live case/detail context authorizes it.
- Browse read-only ledger: Browse may show the restriction ledger/history and additional
  blocked-evaluator context read-only. It must not render B/C/D task restriction mutation
  controls or derive mutation authority from raw `mode=live|preview`.
- Blocked-evaluator contract: user-facing case-level exclusion copy is renamed to
  `blocked evaluators` when the data represents case-level reviewer-exposure or manual
  blocked-evaluator context. B/C/D per-task records remain `task restrictions`. Backend schema
  and API field names use `additional_restriction_blocked_evaluators`; the old
  `additional_assignment_exclusions` transport name is retired and should not be restored.
- Lifecycle-aware exposure overrides: completed, submitted, or locked prior reviewer work remains
  read-only exposure evidence. `Fresh Assignment` and `Reinstate Prior Work` are only available
  for started incomplete preserved prior work from an actionable Planner Studio working draft,
  with backend validation as the authority.
- `TaskContextResponse` case artifact field: `case_artifact` is the only workflow task-context
  case artifact field. The deprecated `artifact` alias is not a Phase 7 exception and should not
  be restored.
- Phase 7 cutover names: `AdminPlanner*`, `adminPlanner*`, `planner_snapshot`, and
  `snapshot_selection` are not current contracts. Planner publish uses
  `AdminAssignmentPlanPublishRequest`, and migrated
  task-workspace schemas must not expose `release_eligibility` or top-level release-action
  mirrors.

Representative regression coverage:

- [test_service_secondary_task_release.py](tests/test_service_secondary_task_release.py):
  terminal/submission ownership closeout and terminal artifact read invariants.
- [test_api_workflow_progression.py](tests/test_api_workflow_progression.py): workflow
  task-context and submit/lock API behavior, including removal of the `artifact` alias.
- [taskWorkspaceCapabilities.test.ts](frontend/src/pages/admin/task-workspace/taskWorkspaceCapabilities.test.ts),
  [useSelectedAdminTaskDetail.test.ts](frontend/src/pages/admin/task-workspace/useSelectedAdminTaskDetail.test.ts),
  and [taskWorkspaceDialogs.test.tsx](frontend/src/pages/admin/task-workspace/taskWorkspaceDialogs.test.tsx):
  planner-only restriction mutation, Browse read-only behavior, and blocked-evaluator copy.
- [study-task-restrictions.spec.ts](frontend/e2e/study-task-restrictions.spec.ts): default
  Playwright coverage for task restriction create -> recompute/save -> publish. The broader study
  cohort browser suite remains expensive/manual residual coverage.

## Test Traceability

Phase 7 keeps test documentation focused on shipped coverage rather than future-roadmap
requirements.

Backend traceability:

- [test_service_secondary_task_release.py](tests/test_service_secondary_task_release.py)
  covers artifact preservation, same-rater artifact reuse, different-rater fresh artifacts,
  ownership ledger closeout, and planner publish artifact isolation.
- [test_api_workflow_progression.py](tests/test_api_workflow_progression.py) covers workflow
  task-context and submit/lock API behavior, including the `case_artifact` contract and
  release-and-block conflict recomputation, restriction creation, and ownership closeout.
- [test_api_admin_read_models.py](tests/test_api_admin_read_models.py) covers admin read models
  for restriction, ownership, and artifact summaries.
- [test_api_assignment_exposure_release.py](tests/test_api_assignment_exposure_release.py) covers
  participant mutation authority, assignment-concern release behavior, and generic admin
  participant-route rejection.
- Exposure override coverage should assert that completed/submitted/locked prior reviewer work is
  read-only exposure evidence, while started incomplete preserved work can be handled through
  audited `Fresh Assignment` or `Reinstate Prior Work` when Planner Studio is actionable.

Frontend traceability:

- [taskWorkspaceCapabilities.test.ts](frontend/src/pages/admin/task-workspace/taskWorkspaceCapabilities.test.ts)
  covers Browse read-only and Planner Studio mutation capabilities.
- [useSelectedAdminTaskDetail.test.ts](frontend/src/pages/admin/task-workspace/useSelectedAdminTaskDetail.test.ts)
  covers selected task detail modeling, including ownership and restriction summaries.
- [taskWorkspaceDialogs.test.tsx](frontend/src/pages/admin/task-workspace/taskWorkspaceDialogs.test.tsx)
  covers task-workspace dialog behavior for release, restriction, and exposure override flows.

## Deferred Design Notes

These questions are deferred design notes. They do not block the shipped ownership,
artifact, restriction, or Phase 7 traceability contracts.

1. Should `TaskFinal` remain artifact-owned only, or also keep denormalized `task_id` permanently for analytics simplicity?
2. Should ownership end on `submitted_at` or `locked_at` if those differ?
3. Do we want a distinct system event for `artifact_reconnected_to_same_owner` to make timeline review easier?

`release_and_block` availability is not an open question in this spec. Surface
availability, release authority, and execution semantics are owned by
[Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md), which defines
`release_and_block` as a server-owned conflict-resolution command. The shipped authority model
recomputes current lifecycle release authority during execution, then releases ownership and
ensures the restriction only if the conflict is still valid.

## Recommendation Summary

The preferred design is:

- keep `Task` as canonical identity
- extend `AssignmentDecision` into the ownership ledger
- add per-rater `TaskWorkArtifact`
- attach `TaskDraft` / `TaskFinal` to artifacts
- preserve artifacts on release
- reuse artifacts only when the same rater regains ownership
- create fresh artifacts for different raters
- keep restriction create/resolve planner-owned and conflict-aware

This is better than:

- snapshot/restore hacks on the current `Task` row
- creating a new canonical `Task` row per reassignment

because it preserves identity stability, isolates reviewer work correctly, supports accurate
ownership timing, and fits the current codebase with less architectural churn than a
task-identity rewrite.
