# Admin Cases Workspace Spec

## Document Status

This document is retained for admin `Cases` workspace product context and historical rollout
notes. It is no longer the source of truth for Anes-B/C/D lifecycle behavior.

Current sources of truth:

| Area | Current source |
| --- | --- |
| Anes-B/C/D lifecycle, assignment concern ownership, protocol deviations, release actions | [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md) |
| Ownership ledger, per-rater artifacts, task restrictions | [Task Ownership, Work Artifact, and Restriction Spec](TASK_OWNERSHIP_AND_RESTRICTION_SPEC.md) |
| Overall study app architecture | [Study App v1 Architecture Spec](SPEC.md) |

Sections below may contain older implementation-plan language. Where they conflict with the
current sources above, the current sources win. In particular, do not use the historical
release-model sections below to reintroduce `release_eligibility`, top-level task-card
`release_action`, old planner exclusion semantics, endpoint aliases, compatibility shims, or
frontend-owned release/restriction composition on lifecycle-backed surfaces.

Task-detail lifecycle authority follows [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md):
live task detail uses `lifecycle`, while planner preview detail uses `live_lifecycle` for
current live release authority displayed beside planned state.

Task-restriction mutation authority follows
[Task Ownership, Work Artifact, and Restriction Spec](TASK_OWNERSHIP_AND_RESTRICTION_SPEC.md):
the shipped B/C/D task-restriction mutation scope is create + resolve under the
current actionable Planner Studio preview. Browse may render task-restriction context and
history read-only, but it must not expose B/C/D task-restriction mutation controls.

Reviewer exposure override authority also follows the task ownership spec. The shipped
controls live in Planner Studio Assignment Eligibility as `Exposure Blocks`; they are
planner-owned mutations that either allow a fresh blank reassignment while preserving prior
work, or reinstate preserved prior work through an append-only assignment segment. Completed,
submitted, or locked prior reviewer work is read-only exposure evidence; only started incomplete
preserved work may expose these override controls.

## Purpose

This document preserves the admin `Cases` product model, canonical action/state matrix,
backend/frontend contract history, and historical phased implementation plan for the admin
`Cases` destination.

For the newer canonical Anes-B/C/D lifecycle model, including assignment concern ownership,
protocol-deviation semantics, total `release_action`, and `release_eligibility` removal, see
[Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md). That spec supersedes older
release/concern/protocol lifecycle language in this document where they conflict.

The goals are:

- split `Cases` into two explicit workspaces without adding a new top-level admin tab
- make `Browse` the inspection/browsing surface and `Planner Studio` the assignment-plan surface
- replace the old split-brain planner exclusion model with one canonical task-restriction model
- separate live operational actions from planner draft actions
- define a locked action/state matrix before implementation so UI copy, frontend wiring, backend services, and tests all align

## Glossary

- `assignment concern`: admin-facing vocabulary for an active assignment issue that may require keeping, releasing, blocking, or correcting the current live assignment.
- `reviewer freshness/exposure`: underlying eligibility causes that can produce an assignment concern. Use this wording when describing persisted eligibility logic, reviewer attestation, exposure checks, or internal source/enum values.
- `protocol deviation`: a protocol issue that may accompany or independently trigger an assignment concern; it is distinct from reviewer freshness/exposure but can share the same resolution surface.
- `release_action`: backend-projected live-task release affordance. For lifecycle-backed
  live surfaces, use the `lifecycle.release_action` contract defined in
  [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md). For planner preview detail,
  live release authority comes from `live_lifecycle.release_action`; planner overlay state
  is not release authority.
- `release_eligibility`: legacy compatibility mirror for unmigrated row/card surfaces only.
  It must not be added back to migrated task detail schemas or used as the source of truth
  for new UI.

Non-goals for the first implementation program:

- rewriting the entire admin navigation model
- changing the underlying block/lifecycle model
- replacing accepted assignment-plan versions with a completely new planning system
- solving unrelated admin dashboard issues

## Current Problem Summary

The current `Cases` experience mixes three different domains:

- `Browse / inspection`
- `Planner draft management`
- `Live operations`

That causes real correctness and usability problems:

- the upper-right `Planner View / Live View` toggle changes data mode but not enough of the page shell, so it often looks broken
- planner exclusions were split across local preview UI state and planner workspace state, so recompute/save/apply could ignore edits made in the old constraints modal
- live assignment concern actions and planner actions coexist in the same workspace even though they change different domain objects
- publish/apply uses one overloaded preview model where hard blockers, confirmable warnings, and queued rows are not cleanly separated

## Locked Product Decisions

These decisions are considered locked unless a later spec explicitly supersedes them.

### Top-level information architecture

- `Cases` remains the top-level admin destination.
- `Cases` contains two explicit workspaces:
  - `Browse`
  - `Planner Studio`
- Do not add a new top-level admin nav tab in the first implementation.

### Workspace semantics

- `Browse` is the explorer/inspection workspace.
- `Planner Studio` is the assignment-plan working-draft/accepted-version/publish workspace.
- `Browse` supports `By Case`, `By Task`, `By Rater`, and `Matrix`.
- `Planner Studio` defaults to `By Task` and may later support `By Rater` and `Matrix`.
- `Planner Studio` does not need a first-class `By Case` shell in the first version.

### Restriction model

- The canonical concept is `Task Restriction`, not ad hoc exclusion JSON and not free-form UI “blacklist” state.
- UI copy may use `Blocked for this task`, but the backend/frontend model should use `restriction`.
- Restrictions are scoped to `case + B/C/D task/role + rater`.
- Shipped mutation controls are limited to creating active B/C/D task restrictions and
  resolving active B/C/D task restrictions. Reason metadata is captured at create/resolve
  time; there is no shipped edit-in-place mutation.
- Recompute must respect all active restrictions.
- Restrictions affect future planning/recompute. They do not retroactively invalidate already-completed work.

### Assignment concerns and live operations

- `Keep assignment and correct case staffing` is only an assignment concern resolution action, not a generic live-task action.
- Submitted/locked work defaults to `Keep assignment`.
- Started/in-progress work also defaults to `Keep assignment`; forced reassignment is rare and explicit.
- `Release task and block rater for this task` means:
  - run the server-owned `release_and_block` conflict-resolution command
  - release live work after lifecycle release authority is still valid at execution time,
    unless the backend command implementation explicitly documents a different atomic
    authority model
  - ensure an active restriction so recompute avoids the same rater for that case/task
  - fail closed rather than letting the frontend compose separate release and restriction
    mutations from stale row/card state

### Release action read model

This section is historical rollout context for unmigrated row/card surfaces. The newer target
contract is defined in [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md), which makes
`lifecycle.release_action` the authoritative detail contract and plans removal of
`release_eligibility`. Do not use this section as implementation authority for migrated
task-workspace details, live rows, release dialogs, bulk release, planner detail release
controls, or `release_and_block`.

- For any remaining unmigrated row/card surfaces, the backend owns release affordance
  projection through the legacy `release_action` shape.
- For migrated live task details, do not use top-level `release_action` or
  `release_eligibility`; use `lifecycle.release_action`.
- For migrated planner preview details, do not use top-level `release_action` or
  `release_eligibility`; use `live_lifecycle.release_action` for the current live
  release authority shown beside preview/planned state.
- On unmigrated row/card surfaces, `release_action = null` means the represented item has
  no release affordance.
- A non-null row/card `release_action` always targets the current live task, even when
  rendered beside planner-preview task cards.
- Frontend code should not infer release availability from task status.
- `release_eligibility` is a legacy compatibility mirror of row/card `release_action` and
  should not drive new UI or appear on migrated detail payloads.
- `supports_create_restriction` is legacy row/card release metadata. Lifecycle-backed
  release and `release_and_block` behavior is defined by
  [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md).
- Single and bulk release endpoints must validate the submitted `release_action.task_id` values after public-ID resolution; duplicate public IDs that resolve to the same task are invalid even when the raw strings differ by case.
- Disabled row/card `release_action.disabled_reason_code` values are stable business
  codes, not HTTP/domain exception classes. `TaskReleaseEligibilityReasonCode`
  is historical/unmigrated row-card terminology only. Migrated lifecycle release
  APIs use `SecondaryWorkflowReleaseReasonCode` from
  [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md). Historical row/card
  values include:
  - `bad_request`
  - `conflict`
  - `invariant`
  - `permission_denied`
  - `task_terminal`
  - `task_not_assigned`
  - `unsupported_role`
  - `assignment_concern_missing`
  - `assignment_concern_mismatch`
  - `assignment_concern_resolved`
  - `assignment_concern_inactive`
  - `assignment_concern_required`
  - `assignment_concern_active`
  - `assignment_concern_not_escalated`
  - `actor_required`
  - `case_missing`
  - `task_missing`
  - `assignment_missing`
  - `assignee_missing`
  - `ownership_inconsistent`
  - `reason_required`
  - `unsupported_reason`
  - `restriction_plan_incomplete`
  - `duplicate_task`

### Accepted-version rules

- An accepted assignment-plan version may include assigned tasks and unassigned tasks.
- An accepted assignment-plan version may be saved even if some tasks are unassigned.
- Every unassigned task in planner state must carry an explicit reason.
- Recompute determines planned assignment state before saving an accepted version.
- Apply review must clearly show which rows will go live and which rows will remain queued.

## Canonical Concepts

### Browse workspace

Purpose:

- search, filter, inspect, and navigate cases/tasks
- open workflows
- perform light live operations

Shape:

- table/explorer oriented
- right-side case/task detail panel
- does not expose recompute/save/apply as primary actions

### Planner Studio workspace

Purpose:

- review the current block planning draft
- inspect per-task candidates and restrictions
- recompute the draft
- save accepted assignment-plan versions
- compare the selected accepted version against live assignments
- publish a saved accepted version

Shape:

- task-first planner surface
- planner action bar
- planner detail panel for selected row/task
- persistent review rail or review section, not modal hopping

### Live Operations

Purpose:

- manage live assignments and assignment concern escalations
- release live work
- resolve assignment concerns
- maintain case staffing when the concern is caused by participant roster issues

Shape:

- available from `Browse`, not from `Planner Studio`
- actions state clearly whether they affect:
  - live state
  - future planner/recompute behavior
  - both

### Task Restriction

Canonical definition:

- a task-scoped restriction that blocks a specific rater from assignment on a specific case/task

Canonical fields:

- `id`
- `case_id`
- `case_uuid`
- `task_key`
- `role`
- `rater_user_id`
- `rater_display_name`
- `status`
- `reason_code`
- `reason_note`
- `source`
- `created_by_user_id`
- `created_by_display_name`
- `created_at`
- `resolved_by_user_id`
- `resolved_at`
- `resolution_note`

Recommended enums:

- `status`
  - `active`
  - `resolved`
  - `expired`
- `source` internal values
  - `manual_admin`
  - `freshness_resolution` (historical/internal source value for assignment concern resolutions caused by reviewer freshness/exposure)
  - `system_derived`
- `reason_code` internal values
  - `freshness_conflict` (historical/internal reason value for reviewer freshness/exposure-derived assignment concerns)
  - `prior_care_relationship`
  - `admin_override`
  - `coverage_decision`
  - `other`

### Planner row outcome

Each planner row represents the proposed state for one case/task in the working draft or selected accepted version.

Canonical planner row outcomes:

- `assigned`
- `unassigned_no_candidate`
- `unassigned_blocked_by_restriction`
- `unassigned_blocked_by_freshness` (internal planner outcome name for reviewer freshness/exposure-derived blockers)
- `unassigned_manual_hold`
- `unchanged_from_live`

These are planner outcomes, not live task states.

## Locked Action Matrix

### Live task actions

| Action | Availability | Allowed live states | Live side effects | Planner/recompute side effects | Confirmation |
| --- | --- | --- | --- | --- | --- |
| `Release task` | `Browse` task detail, assignment concern resolution | `task_assigned`, `task_in_progress`, `task_overdue_warning`, `task_overdue_escalated`, `task_needs_reassignment` | Removes current live assignment and returns task to admin queue | None by default | Required for started/in-progress work |
| `Release task and block rater for this task` | `Browse` task detail, assignment concern resolution | Same as `Release task` | Server-owned `release_and_block` revalidates lifecycle release authority at execution time and releases the live task | Ensures active task restriction for current rater as part of the same command | Required |
| `Keep assignment` | `Browse` task detail, assignment concern resolution | `task_assigned`, `task_in_progress`, `task_locked`, submitted/locked terminal views | No live reassignment | None | No |
| `Force reassign started task` | `Browse` task detail only | `task_in_progress` | Releases started work despite progress | Optional follow-up restriction only if admin selects it | Strong confirmation |
| `Open task` | `Browse` and `Planner Studio` | any | Opens workflow/task route | None | No |
| `Open case` | `Browse` and `Planner Studio` | any | Opens case route/detail | None | No |
| `Open assignment history` | `Browse` and `Planner Studio` | any | Opens case/task assignment history | None | No |
| `View task restrictions` | `Browse` and `Planner Studio` | any | Opens restriction section/panel | None | No |

### Assignment concern resolution actions

| Action | Availability | Allowed concern states | Live side effects | Planner/recompute side effects | Confirmation |
| --- | --- | --- | --- | --- | --- |
| `Release task` | Assignment concern resolution only | `pending_reviewer_response`, `escalated_to_admin` | Releases live task | None | Required |
| `Release task and block rater for this task` | Assignment concern resolution only | Same as above | Server-owned `release_and_block` revalidates lifecycle release authority at execution time and releases the live task | Ensures active task restriction as part of the same command | Required |
| `Keep assignment` | Assignment concern resolution only | Same as above | Keeps current assignment intact | None | No |
| `Keep assignment and correct case staffing` | Assignment concern resolution only | Same as above | Keeps assignment and updates case participant roster if needed | None | Required because it is case-level data correction |

### Case staffing actions

| Action | Availability | Preconditions | Side effects | Confirmation |
| --- | --- | --- | --- | --- |
| `Add anesthetist to case` | `Browse` case detail | Valid active rater and case | Adds participant to case roster | No |
| `Remove anesthetist from case` | `Browse` case detail | Participant present on case | Removes participant from case roster | Required |
| `View active assignment concerns` | `Browse` case detail | none | Opens filtered concern list | No |
| `View impacted tasks` | `Browse` case detail | none | Opens affected tasks list | No |

### Restriction actions

| Action | Availability | Preconditions | Side effects | Confirmation |
| --- | --- | --- | --- | --- |
| `Create B/C/D task restriction` | `Planner Studio` preview/detail when planner-preview capability permits editing | selected B/C/D task and rater | Creates active restriction | Required |
| `Resolve B/C/D task restriction` | Same as above | active restriction exists | Resolves active restriction | Required |
| `View restriction history` | `Browse` and `Planner Studio` | any restriction history exists | Opens history/audit view | No |

### Exposure override actions

| Action | Availability | Preconditions | Side effects | Confirmation |
| --- | --- | --- | --- | --- |
| `Fresh Assignment` | `Planner Studio` Assignment Eligibility when planner-preview capability permits editing | prior reviewer work is started incomplete preserved work | Creates audited exposure override allowing a new blank reassignment while preserving prior work for audit | Required |
| `Reinstate Prior Work` | Same as above | prior reviewer work is started incomplete preserved work | Creates audited exposure override allowing publish to reconnect the reviewer to preserved prior work through a new assignment segment | Required |
| Read-only exposure evidence | `Browse` and `Planner Studio` | prior reviewer work is completed, submitted, or locked | Shows exposure evidence only; backend rejects override mutation for this evidence | No |

### Planner actions

| Action | Availability | Preconditions | Side effects | Confirmation |
| --- | --- | --- | --- | --- |
| `Recompute plan` | `Planner Studio` | block selected, draft available | Regenerates working draft using active restrictions and current planner inputs | No |
| `Reset current plan` | `Planner Studio` | block selected | Restores working draft from selected accepted version or live base | Required |
| `Save accepted version` | `Planner Studio` | working draft exists | Saves selected working draft as accepted version | No |
| `Restore accepted version` | `Planner Studio` | accepted version selected | Replaces working draft with selected accepted version | Required |
| `Review publish impact` | `Planner Studio` | accepted version selected | Opens persistent impact view for selected accepted version | No |
| `Publish selected version` | `Planner Studio` | accepted version selected and no hard blockers | Publishes selected accepted version live where allowed | Required |
| `Publish selected version with started-work overrides for selected rows` | `Planner Studio` | accepted version selected and selected rows require override | Publishes selected rows despite started-work conflict | Required with row-specific confirmation |

## Locked State Matrix

### Live task states

These are the canonical live task states already used by the application and should remain the primary live-state vocabulary.

| State | Meaning |
| --- | --- |
| `task_assigned` | Live, assigned, not meaningfully started |
| `task_in_progress` | Reviewer has started the task |
| `task_overdue_warning` | Live and overdue past warning threshold |
| `task_overdue_escalated` | Live and overdue past escalation threshold |
| `task_needs_reassignment` | Live assignment was pulled back and needs admin action |
| `task_locked` | Final submission is locked |
| `task_superseded` | Historical compatibility state, not normal active live state |

## Historical Implementation Addendum (2026-04-18)

Historical admin-workspace rollout note: this addendum records the planned frontend migration
seam from April 2026. It is not current implementation authority and must not be used to add
legacy planner-name aliases, endpoint aliases, or compatibility shims.

This addendum defines the concrete migration program for the remaining admin workspace gaps:

- shared task-detail contract for `Browse` and `Planner Studio`
- explicit publish/apply row policy in backend contracts
- staged migration away from `exclusions_json`-driven frontend semantics
- proper inspector error/retry behavior instead of generic fallback copy

The goal is to make the new contracts authoritative for UI behavior without forcing a risky
planner persistence flag day.

### New / extended contracts

#### `AdminWorkspaceTaskDetail`

Purpose:

- provide one task-centric detail payload that both `Browse` and `Planner Studio` can use
- support restriction ledger/history viewing from both workspaces
- support restriction create/resolve controls only from planner preview when capability permits
- support a real task-detail error/retry state in the inspector

Proposed shape:

- `context: AdminWorkspaceContextMetadata`
- `case: AdminWorkspaceCaseListItem`
- `task_key: str`
- `label: str`
- `role: StudyRole`
- `current: AdminWorkspaceTaskState | None`
- `planned: AdminWorkspaceTaskState | None`
- `candidate_users: list[AssignmentPreviewCandidateUser]`
- `active_restrictions: list[AdminTaskRestrictionSummary]`
- `active_restriction_count: int`
- `restriction_blocked_user_ids: list[UUID]` (restriction-derived display/planning helper, not a standalone per-case/case-role exclusion contract)
- `freshness_state: str` (internal/historical field name for assignment concern state caused by reviewer freshness/exposure)
- `active_challenge_status: FreshnessChallengeStatus | None` (internal reviewer attestation/challenge status)
- `has_protocol_deviation: bool`
- `in_admin_queue: bool`
- `queue_reason: AssignmentQueueReason | None`
- `queue_entered_at: datetime | None`
- `immutable: bool`
- `informational_only: bool`
- `lifecycle: SecondaryWorkflowLifecyclePayload | None`
- `live_lifecycle: SecondaryWorkflowLifecyclePayload | None`

Historical removed field note: the original addendum named this helper
`excluded_user_ids`. Current API contracts use `restriction_blocked_user_ids`
for restriction-derived planning/display helpers. The retired name is not a
current contract authority and must not be read as permission to introduce or
depend on ad hoc per-case/case-role exclusion payloads. Current blocking
semantics are derived from active task restrictions, reviewer exposure/freshness
eligibility, and candidate-user policy descriptors.

Current detail payloads do not expose top-level `release_action` or `release_eligibility`.
Live task detail uses `lifecycle.release_action` for focused live release authority.
Planner preview detail uses `live_lifecycle.release_action` for current live release
authority shown beside planned state; planner preview/overlay state does not own release
authority.

Route shape:

- live detail
  - `GET /api/admin/task-workspace/live/tasks/{task_id}/detail`
- preview detail
  - `GET /api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}/tasks/{task_key}`

Notes:

- The live route remains task-id based because `Browse` selects real live tasks.
- The preview route remains case/task-key based because preview rows can represent queued or
  unassigned rows that do not always have a live `task_id`.
- Both routes return the same response schema.

#### `TaskWorkspacePublishImpactRow`

Add explicit execution-policy fields:

- `apply_policy`
  - `publish`
  - `publish_with_confirmation`
  - `queue`
  - `blocked`
  - `unchanged`
- `policy_reason_code`
  - `no_change`
  - `planned_assignment`
  - `planned_release`
  - `started_work_confirmation_required`
  - `blocked_by_restriction`
  - `blocked_by_freshness` (internal policy reason for reviewer freshness/exposure-derived blockers)
  - `no_planned_assignee`
  - `accepted_version_stale`
- `requires_confirmation: bool`
- `will_queue: bool`
- `will_publish: bool`

Existing aggregate fields:

- keep `change_type` and `force_release_required`
- keep preview-level `issues`, `warnings`, and `blockers`
- UI behavior must transition to the new row-policy fields first; old summary fields remain
  explanatory only

#### `TaskWorkspacePublishPreview`

Add policy summary fields:

- `publishable_count`
- `confirmation_required_count`
- `hard_blocked_count`
- `queued_without_confirmation_count`

These counts are derived from row-level `apply_policy`, not computed independently.

### Historical rollout phases

Historical admin-workspace rollout note: this section records the original Browse/Planner
Studio implementation plan. It is not current implementation authority. Current behavior is
owned by the lifecycle, task ownership, and route contracts linked in [Document Status](#document-status).
Do not use this section to restore legacy planner exclusion payloads, release fields, endpoint
aliases, compatibility shims, or Browse-owned restriction editing.

#### Phase 1: Shared read contracts

Deliverables:

- add `AdminWorkspaceTaskDetail` schema
- add live + preview task-detail endpoints
- update inspector query wiring to fetch task detail, not just case detail
- add explicit inspector error/retry UI state

Why first:

- fixes the remaining right-panel risk cleanly
- gives Planner Studio and Browse the same task-detail vocabulary

Historical non-authoritative note, do not restore: the original rationale included Browse
restriction editing. Current restriction mutation authority belongs to planner-preview
capability gating; Browse may render read-only ledger/history.

#### Phase 2: Explicit apply policy

Deliverables:

- extend publish-preview backend rows with `apply_policy` and reason fields
- derive preview summary counts from row policy
- migrate Planner review modal and status strip to use policy fields

Why second:

- removes execution semantics from `warnings` / `blockers`
- makes partial publish and force-release rows easier to explain and validate

#### Phase 3: Restriction UX consolidation

Deliverables:

- generalize task restriction modal/panel to accept `AdminWorkspaceTaskDetail`
- reuse the same restriction section in `Planner Studio`
- enforce planner-preview capability gating for create/resolve controls

Historical non-authoritative note, do not restore: this phase originally proposed in-place
Browse restriction editing and broader edit controls. That is superseded by planner-owned
create/resolve-only B/C/D task-restriction mutation.

Why third:

- once task detail is shared, restriction UX can be shared too
- avoids building separate Browse and Planner restriction editors

#### Phase 4: `exclusions_json` hard cutover

Phase 7 closeout status: frontend semantic dirty/equality checks use
`planner_inputs_json` plus `planned_assignments_json`. `exclusions_json` may still be exposed by
backend planning summaries as a persisted storage/projection field, but it is not a frontend
behavior contract.

Closed deliverables:

- stop new frontend behavior from depending on `exclusions_json`
- regenerate development data instead of keeping compatibility readers for old planner payloads
- introduce structured planner input comparison helpers for dirty-state

Residual storage work:

- remove `exclusions_json` from backend persistence/API surfaces only after restore/save/publish
  callers no longer require the stored mirror for compatibility with existing planner records

#### Phase 5: Persistence cleanup

Deliverables:

- version planner inputs beyond legacy `exclusions_json`
- remove obsolete read/write storage paths once restore/save/publish callers use only the
  canonical planner input model

Why residual:

- persistence removal has higher migration risk than frontend semantic cutover and should happen
  only after current records can be safely migrated or regenerated

### Historical file-level implementation plan

Historical admin-workspace rollout note: this file map is retained to explain the original
implementation sequence. Some paths and component names below have since been replaced; the
current source tree and the lifecycle/task-restriction specs are authoritative.

#### Backend

Shared task detail:

- `packages/study_app/src/study_app/schemas_admin_workspace.py`
  - add `AdminWorkspaceTaskDetail`
- `packages/study_app/src/study_app/routes/admin/task_workspace.py`
  - add live task-detail route
- `packages/study_app/src/study_app/routes/admin/task_workspace_preview.py`
  - add preview task-detail route
- `packages/study_app/src/study_app/services/admin/task_workspace/live.py`
  - add live task-detail builder or delegate
- `packages/study_app/src/study_app/services/admin/task_workspace/preview.py`
  - add preview task-detail builder or delegate
- `packages/study_app/src/study_app/services/admin_workspace_projections.py`
  - shared projection helpers for task detail
- optional new helper module if the logic becomes too large:
  - `packages/study_app/src/study_app/services/admin/task_workspace/detail.py`

Publish/apply policy:

- `packages/study_app/src/study_app/schemas_admin.py`
  - extend `TaskWorkspacePublishImpactRow`
  - extend `TaskWorkspacePublishPreview`
- `packages/study_app/src/study_app/services/block_planner_publish.py`
  - compute row-level policy
  - derive policy summary counts
  - keep warning/blocker fields as explanatory aggregate fields

Planner persistence bridge:

- `packages/study_app/src/study_app/services/block_planner.py`
- `packages/study_app/src/study_app/services/block_planner_state.py`
- `packages/study_app/src/study_app/services/block_planner_versions.py`
  - later-phase cleanup only; do not force in Phase 1/2

Backend tests:

- `packages/study_app/tests/test_api_admin_read_models.py`
  - shared task-detail routes
  - inspector-related preview/live task detail
- `packages/study_app/tests/test_api_workflow_progression.py`
  - publish-policy fields and publish behavior
- additional focused service tests if needed for row-policy derivation

#### Frontend

Shared task detail:

- `packages/study_app/frontend/src/api/admin.ts`
  - add task-detail fetch functions
- `packages/study_app/frontend/src/api/queryKeys.ts`
  - add task-detail query keys
- `packages/study_app/frontend/src/pages/admin/useAdminCasesWorkspace.ts`
  - fetch selected task detail in live and preview contexts
- `packages/study_app/frontend/src/pages/admin/task-workspace/AdminTaskWorkspaceCoordinator.tsx`
  - pass task-detail query state into inspector / restriction flows
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceInspector.tsx`
  - render explicit loading/error/retry states
  - consume shared task-detail restriction section
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskRestrictionsSection.tsx`
  and `packages/study_app/frontend/src/pages/admin/task-workspace/TaskRestrictionEditModal.tsx`
  - current restriction display/editing components; the removed
    `TaskWorkspaceConstraintsModal.tsx` path was part of the historical rollout plan only

Apply-review policy:

- `packages/study_app/frontend/src/pages/admin/task-workspace/PlannerReviewPanel.tsx`
  and `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceDraftIssuesModal.tsx`
  - current planner review and draft-issue surfaces; the removed
    `TaskWorkspacePublishChecklistModal.tsx` path was part of the historical rollout plan only
- `packages/study_app/frontend/src/pages/admin/components/AdminWorkspaceDraftActionStrip.tsx`
  - status chips and counts derived from explicit policy summary fields

Types:

- regenerate:
  - `packages/study_app/frontend/src/api/generated/openapi.ts`
  - `packages/study_app/frontend/src/api/types.ts`

Frontend tests:

- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceInspector.test.tsx`
- `packages/study_app/frontend/src/pages/admin/task-workspace/PlannerReviewPanel.test.tsx`
  and `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceDraftIssuesModal.test.tsx`
- `packages/study_app/frontend/src/pages/admin/components/AdminWorkspaceDraftActionStrip.test.tsx`
- workspace query/controller tests as needed

### Phase 1/2 acceptance criteria

- selecting a row in `Browse` or `Planner Studio` loads one shared task-detail payload
- inspector shows a retryable error state instead of the generic “temporarily unavailable” copy
- admins can view task restrictions from the Browse side panel without leaving Browse
- apply review UI no longer determines row behavior from only `warnings` / `blockers`
- backend publish preview exposes explicit row policy and summary counts
- no change to existing accepted-version replay/reset/restore semantics in this phase

### Assignment concern states

These states are the admin-facing assignment concern states. Some field and enum names still use `freshness` because the persisted/internal model originated from reviewer freshness/exposure checks.

| State | Meaning |
| --- | --- |
| `clear` | no active assignment concern |
| `pending_reviewer_response` | reviewer freshness/exposure challenge or attestation is pending |
| `escalated_to_admin` | admin action required |
| `protocol_deviation` | protocol issue exists alongside or instead of reviewer freshness/exposure concern |

### Restriction states

| State | Meaning |
| --- | --- |
| `active` | restriction must be enforced by recompute |
| `resolved` | restriction no longer applies but remains in audit history |
| `expired` | automatically no longer applies |

### Planner row states

| State | Meaning | Save accepted version allowed |
| --- | --- | --- |
| `assigned` | planned assignee exists | yes |
| `unassigned_no_candidate` | no eligible candidate exists | yes |
| `unassigned_blocked_by_restriction` | all viable candidates blocked by active restrictions | yes |
| `unassigned_blocked_by_freshness` | blocked by reviewer freshness/exposure-derived eligibility logic; internal outcome name is retained for compatibility | yes |
| `unassigned_manual_hold` | intentionally left queued by admin/planner rules | yes |
| `unchanged_from_live` | selected accepted version matches live for this row | yes |

### Apply review states

| State | Meaning | Apply allowed |
| --- | --- | --- |
| `ready` | no blockers and no confirmations required | yes |
| `warnings_only` | publishable, but some rows will remain queued or warn | yes |
| `requires_confirmations` | publishable if admin confirms selected started-work overrides | yes |
| `hard_blocked` | one or more hard blockers prevent apply | no |
| `partial_publish` | some rows publish, some stay queued | yes |

## Desired UX

### Header switcher

The current upper-right `Planner / Live` toggle should be replaced by a workspace switcher in the same area:

- `Browse | Planner Studio`

Rules:

- switching workspace changes the page shell, not just the data mode
- `Browse` preserves current browsing filters/view where reasonable
- entering `Planner Studio` defaults to `By Task`
- `Planner Studio` should not look like the current explorer with slightly different data

### Browse workspace

Requirements:

- preserve current table-based admin browsing capabilities
- retain case detail/task detail side panel patterns
- show live operational controls only
- allow viewing active restriction ledger/history from task detail
- do not expose restriction create/resolve controls in Browse
- do not expose recompute/save/apply as primary controls

### Planner Studio

Requirements:

- show planner-specific header and action strip
- selected row opens a side detail panel with:
  - current live task state
  - planned state
  - candidate list
  - active restrictions
  - restriction create/resolve controls only when planner-preview capability permits editing
  - assignment history access
- use a persistent apply-review surface instead of modal hopping
- clearly separate:
  - `Hard blockers`
  - `Confirmations required`
  - `Will publish live`
  - `Will remain queued`

### Restriction Mutation

Requirements:

- every task row can show whether restrictions exist
- selected task detail panel includes `Task Restrictions`
- the section renders an active restriction ledger plus explicit add-control flow
- admin can create/resolve restrictions inline without leaving Planner Studio when
  planner-preview capability permits create/resolve mutation
- recompute should either:
  - automatically refresh the working draft after restriction changes, or
  - mark the draft dirty and present `Recompute plan`

Recommended first implementation:

- restriction mutation marks planner draft stale and offers explicit `Recompute plan`

### Assignment concern resolution

Requirements:

- assignment concern actions live in `Browse`
- actions explain whether they affect:
  - the live task now
  - future recompute behavior
  - case staffing
- `Keep assignment and correct case staffing` must be clearly presented as a case-roster correction, not a planner blacklist action

## Architecture

### Frontend target architecture

#### Search state

Current problem:

- `AdminCasesSearch.mode` overloads live/planner concerns
- `view` controls shell selection more strongly than mode

Target:

- add explicit workspace key:
  - `workspace: "browse" | "planner"`
- keep task/list view key separate:
  - `view: "cases" | "task" | "rater" | "matrix"`
- de-emphasize or eventually remove `mode` from user-facing UI semantics

Recommended cutover path:

- PR 1 introduces `workspace`
- `mode` remains only where a route still needs an explicit live/preview data context
- because the app has not shipped, do not add bookmark or old-query compatibility shims

#### Frontend ownership model

Recommended page ownership:

- `CasesPage.tsx`
  - chooses between `Browse` and `Planner Studio`
- `useAdminCasesPageController.tsx`
  - owns shared auth/query wiring
- `useAdminCasesWorkspace.ts`
  - owns shared search/block/workspace context
- `useAdminCasesBrowseWorkspace.ts`
  - new hook for browse-specific state and commands
- `useAdminCasesPlannerStudio.ts`
  - new hook for planner-specific state and commands

The current `useAdminCasesPlannerWorkspace.ts` should evolve into the planner-specific command layer, but only after planner-owned restriction state is made canonical.

### Backend target architecture

#### Domain split

The backend should expose three conceptually separate surfaces:

- `Browse / explorer read APIs`
- `Planner Studio working-draft/accepted-version/publish APIs`
- `Live operations APIs`

That does not require three unrelated route trees immediately, but the contracts must reflect the domain split.

#### Canonical planner inputs

Planner recompute must derive from:

- selected block context
- current live or accepted-version base
- active task restrictions
- existing planner rules and candidate generation inputs

Planner recompute must not derive from ad hoc local frontend-only exclusion state.

#### Publish preview model

Current problem:

- `TaskWorkspacePublishPreview` overloads blockers, warnings, queue outcomes, and confirmation-required rows

Target additions:

- explicit `confirmations_required_count`
- explicit `queued_after_apply_count`
- explicit row-level `apply_policy` or equivalent derived field
  - `publish`
  - `publish_with_confirmation`
  - `queue`
  - `blocked`

This allows the frontend to render a correct review surface without inferring semantics from `blocker_count`.

## Contract Changes

### Frontend contract changes

#### `AdminCasesSearch`

Target shape:

```ts
type AdminCasesWorkspaceKey = "browse" | "planner";

type AdminCasesSearch = {
  workspace?: AdminCasesWorkspaceKey;
  view?: "cases" | "task" | "rater" | "matrix";
  mode?: "live" | "preview"; // data-context mode where still needed
  block_id?: string | null;
  accepted_version_id?: string | null;
  ...
};
```

Rules:

- `workspace="browse"` maps to browse shell
- `workspace="planner"` maps to planner shell
- `view="cases"` is valid only for browse in v1
- when `workspace="planner"` and `view="cases"`, normalize to `view="task"`

#### Task detail payload

The planner detail panel and browse detail panel should receive a normalized task detail payload that can include:

- live state summary
- planned state summary
- `lifecycle` for live task detail release authority
- `live_lifecycle` for planner preview detail live release authority
- candidate users
- active restrictions
- restriction history summary
- assignment concern summary if applicable, backed by reviewer freshness/exposure fields where relevant

### Backend schema changes

Recommended new schemas in `schemas_admin_workspace.py` or a nearby admin schema module:

- `AdminTaskRestrictionSummary`
- `AdminTaskRestrictionHistoryEntry`
- `AdminTaskRestrictionListResponse`
- `AdminTaskRestrictionCreateRequest`
- `AdminTaskRestrictionResolveRequest`

Recommended new planner payload fields:

- on `AssignmentPreviewTaskRow`
  - `planned_outcome`
  - `planned_outcome_reason`
  - `active_restriction_count`
- on `TaskWorkspacePublishImpactRow`
  - `apply_policy`
  - `queue_reason`
- on `TaskWorkspacePublishPreview`
  - `confirmations_required_count`
  - `queued_after_apply_count`
  - `publishable_row_count`
  - `blocked_row_count`

### API changes

Historical endpoint sketch: the standalone `/api/admin/task-restrictions` route family below
was an early design note and should not be restored as an alias. Current task-restriction
ownership is under the task-workspace routes:

- `GET /api/admin/task-workspace/restrictions`
  - filters by `case_uuid`, `task_key`, `role`, `status`
- `POST /api/admin/task-workspace/live/tasks/{task_id}/restrictions`
  - create an active restriction for the selected live task in the current workspace context
- `POST /api/admin/task-workspace/live/tasks/{task_id}/restrictions/{restriction_id}/resolve`
  - resolve an active restriction for the selected live task in the current workspace context

Historical recommended endpoints; do not reintroduce them as compatibility aliases:

- `GET /api/admin/task-restrictions`
  - filters by `case_uuid`, `task_key`, `role`, `status`
- `POST /api/admin/task-restrictions`
  - create active restriction
- `POST /api/admin/task-restrictions/{restriction_id}/resolve`
  - resolve restriction

Recommended integration points:

- assignment-plan endpoints should embed active restriction summaries for visible rows
- live task detail endpoints should embed active restriction summaries for selected task
- assignment concern resolution should use the server-owned `release_and_block`
  path when the admin action must both release live work and block the evaluator
  for the task, rather than overloading case participant removal semantics or
  composing separate frontend release/restriction mutations

## Historical Implementation Plan

Historical admin-workspace rollout note: this section records the original implementation plan.
It is retained for product and migration context only. It should not be used to reopen completed
lifecycle, restriction, planner, or release migrations, and it must not be used to add legacy
compatibility shims.

### Phase 1: Canonical task restriction model

Goal:

- replace planner-only exclusion state with a canonical persisted restriction model

Behavior:

- admins can view task restrictions
- admins can create/resolve restrictions for a B/C/D case/task/rater
- recompute reads active restrictions
- planner constraint editing no longer relies on local-only exclusion state

Backend file changes:

- `packages/study_app/src/study_app/models.py`
  - add task restriction SQLModel/table if not already present elsewhere
- `packages/study_app/src/study_app/schemas_admin_workspace.py`
  - add restriction schemas
- `packages/study_app/src/study_app/routes/admin/task_workspace.py`
  - expose restriction read/mutation endpoints if task workspace remains the temporary route owner
- `packages/study_app/src/study_app/routes/admin/task_workspace_preview.py`
  - include active restrictions in assignment-plan/task row payloads
- `packages/study_app/src/study_app/services/block_planner.py`
  - replace raw exclusion sourcing with active restriction reads
- `packages/study_app/src/study_app/services/block_planner_publish.py`
  - use restriction-aware row interpretation where relevant
- `packages/study_app/src/study_app/services/freshness.py`
  - historical/internal service path for reviewer freshness/exposure eligibility logic; stop conflating task restriction semantics with case participant removal

Frontend file changes:

- `packages/study_app/frontend/src/api/admin.ts`
  - add restriction fetch/create/resolve API helpers
- `packages/study_app/frontend/src/pages/admin/task-workspace/useTaskWorkspaceUiState.ts`
  - remove local preview exclusion state as source of truth
- `packages/study_app/frontend/src/pages/admin/useAdminCasesPlannerWorkspace.ts`
  - stop owning independent `workspacePreviewExclusions` state
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskRestrictionsSection.tsx`
  and `packages/study_app/frontend/src/pages/admin/task-workspace/TaskRestrictionEditModal.tsx`
  - current restriction display/editing components; the removed
    `TaskWorkspaceConstraintsModal.tsx` path was part of the historical rollout plan only
- `packages/study_app/frontend/src/pages/admin/task-workspace/AdminTaskWorkspaceCoordinator.tsx`
  - consume server-backed restriction data

Tests:

- backend service tests for recompute respecting active restrictions
- API tests for create/resolve/list restriction
- frontend tests proving restriction create/resolve mutations survive recompute/save/apply

### Phase 2: Split `Cases` into `Browse` and `Planner Studio`

Goal:

- make workspace semantics explicit without adding a new top-level nav tab

Behavior:

- upper-right header switch becomes `Browse | Planner Studio`
- changing workspace changes the page shell
- `Planner Studio` defaults to `By Task`
- old `Planner View / Live View` semantics are removed from the user-facing UI

Frontend file changes:

- `packages/study_app/frontend/src/pages/admin/CasesPage.tsx`
  - branch by `workspace` instead of the current `view`/`mode` combination
- `packages/study_app/frontend/src/pages/admin/useAdminCasesPageState.ts`
  - add `workspace` to search state and URL normalization
- `packages/study_app/frontend/src/pages/admin/workspace/searchState.ts`
  - add new query param normalization rules
- `packages/study_app/frontend/src/pages/admin/components/AdminWorkspaceHeader.tsx`
  - replace current live/planner switch with workspace switcher
- `packages/study_app/frontend/src/pages/admin/cases/useAdminCasesPageController.tsx`
  - branch controller concerns by workspace
- `packages/study_app/frontend/src/pages/admin/cases/AdminCasesExplorerView.tsx`
  - remain browse-oriented
- `packages/study_app/frontend/src/pages/admin/cases/AdminCasesAssignmentsView.tsx`
  - evolve or split into planner shell

Tests:

- URL/search-state normalization tests
- controller tests for workspace switching
- view tests verifying planner shell is distinct from browse shell

### Phase 3: Planner Studio shell and persistent review surface

Goal:

- remove modal hopping and make apply/review semantics legible

Behavior:

- planner shell includes:
  - block context
  - working-draft and accepted-version controls
  - selected accepted-version summary
  - persistent apply review surface
- apply review separates:
  - `Hard blockers`
  - `Confirmations required`
  - `Will publish`
  - `Will remain queued`

Frontend file changes:

- `packages/study_app/frontend/src/pages/admin/components/AdminWorkspaceDraftActionStrip.tsx`
  - rework into planner-only action bar
- `packages/study_app/frontend/src/pages/admin/task-workspace/PreviewPane.tsx`
  - focus on planner row rendering and planner detail context
- `packages/study_app/frontend/src/pages/admin/task-workspace/PlannerReviewPanel.tsx`
  and `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceDraftIssuesModal.tsx`
  - current in-page review and draft-issue surfaces; do not restore the removed
    `TaskWorkspacePublishChecklistModal.tsx` path as a compatibility wrapper
- `packages/study_app/frontend/src/components/common/Modal.tsx`
  - only minor changes if any; do not rely on one oversized modal as the primary review flow

Backend/schema changes:

- extend `TaskWorkspacePublishPreview` to cleanly expose publish policies and confirmation-required rows

Tests:

- planner review rendering tests
- apply gating tests proving hard blockers vs confirmations are handled correctly

### Phase 4: Move live operations fully into Browse

Goal:

- keep live assignment concern actions in the live operations workspace only

Behavior:

- planner preview/detail does not own live assignment concern mutations
- planner preview/detail may show live release affordances only from
  `live_lifecycle.release_action`; execution authority remains the lifecycle command
  model in [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md)
- browse detail panel exposes:
  - release task
  - release and block
  - keep assignment
  - keep assignment and correct case staffing

Frontend file changes:

- `packages/study_app/frontend/src/pages/admin/task-workspace/LivePane.tsx`
  - becomes browse/live task detail implementation
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceConcernResolutionModal.tsx`
  - handles browse/live assignment concern release and keep/correct confirmations
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceAssignmentControlsModal.tsx`
  - handles browse/case staffing, blocked evaluators/task restrictions, and open concern actions
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceInspector.tsx`
  - remove preview-mode action ambiguity
- `packages/study_app/frontend/src/pages/admin/task-workspace/useAdminTaskWorkspaceMutations.ts`
  - split planner-only and live-only mutations

Backend file changes:

- `packages/study_app/src/study_app/services/transitions/reviewer_assignment_eligibility.py`
  and reviewer assignment concern services
  - current reviewer freshness/exposure-derived eligibility and assignment concern paths; the
    removed `reviewer_freshness.py` path was part of the historical rollout plan only
- `packages/study_app/src/study_app/routes/admin/task_workspace.py`
  - keep live operational routes clearly separated from planner routes

Tests:

- live-task mutation tests
- assignment concern resolution tests
- UI tests ensuring planner mode no longer exposes live mutation controls

### Phase 5: Restriction UX in the Planner Studio detail panel

Historical admin-workspace rollout note: this phase label predates the lifecycle closeout
phases in [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md). It does not reopen or
override the current lifecycle release model, Phase 5 legacy-field removal, or
`release_and_block` execution authority.

Goal:

- make restrictions first-class, creatable, and resolvable inline where planning decisions are made

Behavior:

- selecting a planner row opens detail panel with:
  - current vs planned assignment
  - candidate users
  - active restrictions
  - create/resolve restriction
  - assignment history access

Frontend file changes:

- `packages/study_app/frontend/src/pages/admin/task-workspace/PreviewPane.tsx`
  - detail panel sections for candidates and restrictions
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskRestrictionsSection.tsx`
  and `packages/study_app/frontend/src/pages/admin/task-workspace/TaskRestrictionEditModal.tsx`
  - current inline restriction section/editor; do not restore the removed
    `TaskWorkspaceConstraintsModal.tsx` path as a compatibility wrapper
- `packages/study_app/frontend/src/pages/admin/task-workspace/taskWorkspaceTypes.ts`
  - normalize planner detail panel types

Tests:

- planner detail panel tests
- restriction editor tests

### Phase 6: Label and terminology cleanup

Historical admin-workspace rollout note: this phase label is not the current lifecycle
Phase 6 boundary. Current Phase 6 work is residual adapter/hardening work in
[Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md), and must not restore completed
legacy release fields or frontend-owned release/restriction composition.

Goal:

- align shipped copy with the locked product model

Changes:

- replace `Apply Assignments` with `Publish Selected Version`
- use `Blocked for this task` or `Task restriction` instead of ambiguous `blacklist` in most user-facing copy
- make assignment concern resolution actions explicit about live effect vs future planning effect

Files likely touched:

- `packages/study_app/frontend/src/pageUtils.ts`
- `packages/study_app/frontend/src/pages/admin/...` visible labels and tooltips
- tests that assert old copy

## Detailed Behavior Rules

### Planner recompute

- recompute uses:
  - current block context
  - current planner base
  - active restrictions
  - existing candidate generation logic
- recompute must not rely on unsaved local-only exclusion state

### Accepted-version save

- saving an accepted version persists the current working draft exactly as planned
- unassigned planner rows are allowed
- every unassigned row must expose explicit planner outcome/reason

### Accepted-version publish

- publish acts on the selected accepted version, not the unsaved working draft
- rows may fall into four buckets:
  - publish directly
  - publish with explicit started-work confirmation
  - remain queued
  - blocked
- only true hard blockers disable apply

### Restriction Mutation

- adding or removing a restriction must invalidate the relevant planner/task detail queries
- restriction mutation is exposed through an active restriction ledger plus explicit create/resolve
  controls, not a candidate checkbox wall
- create/resolve mutation is gated by planner-preview capability, not raw `mode=live|preview`
- in `Planner Studio`, restriction mutations should mark the draft stale and prompt recompute
- in `Browse`, restriction ledger/history is read-only; successful planner mutations should
  invalidate Browse detail and planner surfaces for that block

## Migration Notes

### Hard cutover

- preserve `mode=live|preview` only where it is still part of the current workspace contract
- do not keep `planner_snapshot`, `snapshot_selection`, `AdminPlanner*`, `adminPlanner*`, or
  old planner exclusion payload shims
- the publish request schema is `AdminAssignmentPlanPublishRequest`; the old
  `AdminPlannerPublishRequest` name must not be restored
- regenerate development data instead of supporting old planner payload shapes
- migrated workspace surfaces must not reintroduce top-level `release_action` or
  `release_eligibility` mirrors; release authority remains under lifecycle payloads

### Phase 7 closeout

- architecture tests guard the forbidden contract names and migrated release-mirror removal
- route-level tests assert inbound `snapshot_selection`, `planner_snapshot`, and planner alias
  query parameters are rejected instead of ignored or translated
- frontend draft comparison uses `planner_inputs_json` rather than `exclusions_json`
- default Playwright coverage includes B/C/D task restriction create, recompute/save, and publish
- residual expensive/manual browser coverage remains in the study cohort suite

## Test Plan

Current coverage must preserve:

- backend unit/service tests
- backend route/schema tests
- frontend React tests for state transitions
- end-to-end admin workflow coverage for:
  - add restriction -> recompute -> save accepted version -> publish
  - assignment concern escalation -> release and block
  - assignment concern escalation -> keep assignment and correct case staffing
  - started-work apply confirmation
  - queued rows staying queued without blocking the whole publish

## Open Questions

These are implementation questions, not product-model blockers:

- should restriction resolution be soft-delete plus audit row, or explicit status transition only
- should Planner Studio auto-recompute after restriction create/resolve mutations, or remain explicit/manual in v1
- should `Planner Studio` support `By Rater` in the first release, or launch task-first only

Recommended defaults:

- explicit status transition for restriction history
- explicit recompute in v1
- task-first Planner Studio first, add additional planner views later only if needed

## Implementation Addendum

This historical addendum locked the frontend migration seam for the staged rollout so backend
and frontend contract work could land independently.

### Rollout phases

#### Phase A: Frontend contract cutover

Goal:

- prefer shared task-detail and row-level apply-policy contracts as soon as they appear
- use current assignment-plan payloads directly without legacy planner-name aliases

Contracts:

- `AdminTaskWorkspaceTaskDetail`
  - frontend-normalized contract for inspector and restriction surfaces
  - may be sourced from:
    - future `task_detail` objects
    - current preview row fields
    - current live row fields
    - current case-detail `task_cards`
- `AdminTaskWorkspacePublishImpactPolicy`
  - frontend-normalized row policy for apply review
  - uses explicit row fields such as `apply_policy` and `*_reason`
  - does not carry planner-name compatibility aliases

Files:

- `packages/study_app/frontend/src/api/admin.ts`
  - add normalization helpers and policy resolution
- `packages/study_app/frontend/src/pages/admin/useAdminCasesWorkspace.ts`
  - expose selected-case retry/error state for inspector consumers

Exit criteria:

- current API responses still render
- future contract fields can land without rewriting inspector or publish modal logic
- no `AdminPlanner*`, `adminPlanner*`, `planner_snapshot`, or `snapshot_selection` query-key
  aliases remain

#### Phase B: Inspector and restriction migration

Goal:

- move inspector and restriction UI onto the normalized task-detail contract
- surface recoverable loading/error states instead of generic dead-end failures

Contracts consumed:

- `AdminTaskWorkspaceTaskDetail`
- current `AdminWorkspaceCaseDetail` query state with explicit retry

Files:

- `packages/study_app/frontend/src/pages/admin/task-workspace/AdminTaskWorkspaceCoordinator.tsx`
  - wire selected-case retry/error state into the inspector
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceInspector.tsx`
  - read normalized task detail
  - prefer shared restriction/candidate data when available
  - show retry affordance when case detail cannot load
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskRestrictionsSection.tsx`
  and `packages/study_app/frontend/src/pages/admin/task-workspace/TaskRestrictionEditModal.tsx`
  - current restriction display/editing components; the removed
    `TaskWorkspaceConstraintsModal.tsx` path was part of the historical rollout plan only

Exit criteria:

- assignment-plan preview-row payloads continue to work
- future shared task-detail payloads become the preferred source automatically
- case-detail and restriction failures are recoverable in-place

#### Phase C: Apply review and draft status migration

Goal:

- stop inferring publish/apply behavior only from summary warning arrays
- let explicit row-level publish/apply policy drive the apply review and status indicators

Contracts consumed:

- `TaskWorkspacePublishPreview.impact_rows`
- explicit row fields:
  - `apply_policy`
  - `apply_policy_reason`

Policy rules:

- issue arrays still drive issue-detail modals
- only non-confirmable blockers disable apply

Files:

- `packages/study_app/frontend/src/pages/admin/task-workspace/PlannerReviewPanel.tsx`
  and `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceDraftIssuesModal.tsx`
  - current review surfaces for row-level apply state, confirmation-required rows, blocked rows,
    and draft issues; the removed `TaskWorkspacePublishChecklistModal.tsx` path was part of the
    historical rollout plan only
- `packages/study_app/frontend/src/pages/admin/components/AdminWorkspaceDraftActionStrip.tsx`
  - derive draft status chips from normalized publish summary instead of counters alone

Exit criteria:

- warnings-only partial publish remains allowed
- confirmation-required rows remain optional
- row-level blocked states disable apply even if summary arrays lag behind

### Contract notes

#### Shared task-detail contract

Required fields for the frontend normalization target:

- case identity:
  - `case_id`
  - `case_uuid`
  - `case_display_name`
- task identity:
  - `role`
  - `task_key`
  - `task_id`
  - `task_uuid`
  - `label`
- display state:
  - `status`
  - `current_assignee_user_id`
  - `current_assignee_display_name`
  - `planned_assignee_user_id`
  - `planned_assignee_display_name`
- planner detail:
  - `candidate_count`
  - `candidate_users`
  - `active_restriction_count`
  - `active_restrictions`

Preferred backend evolution:

- expose a stable `task_detail` object on both preview and live selected-task surfaces
- keep current row fields during migration
- deprecate direct row reads only after all consumers use the shared contract

#### Row-level apply policy contract

Preferred backend fields:

- `apply_policy`
  - `publish`
  - `queue`
  - `confirm_force_release`
  - `blocked`
  - `unchanged`
- `apply_policy_reason`

Temporary pre-contract mapping:

- `force_release_required=true` -> `confirm_force_release`
- `change_type=unchanged` -> `unchanged`
- missing planned assignee on changed row -> `queue`
- otherwise changed row -> `publish`

### File-level migration map

- `packages/study_app/ADMIN_CASES_WORKSPACE_SPEC.md`
  - add the staged migration addendum and contract expectations
- `packages/study_app/frontend/src/api/admin.ts`
  - host task-detail and row-policy normalizers
- `packages/study_app/frontend/src/pages/admin/useAdminCasesWorkspace.ts`
  - expose retry/error state for focused case detail
- `packages/study_app/frontend/src/pages/admin/task-workspace/AdminTaskWorkspaceCoordinator.tsx`
  - thread retry/error props into inspector
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceInspector.tsx`
  - render normalized detail data and recoverable selected-case failures
- `packages/study_app/frontend/src/pages/admin/task-workspace/TaskRestrictionsSection.tsx`
  and `packages/study_app/frontend/src/pages/admin/task-workspace/TaskRestrictionEditModal.tsx`
  - current restriction display/editing components; do not restore the removed
    `TaskWorkspaceConstraintsModal.tsx` path as a compatibility wrapper
- `packages/study_app/frontend/src/pages/admin/task-workspace/PlannerReviewPanel.tsx`
  and `packages/study_app/frontend/src/pages/admin/task-workspace/TaskWorkspaceDraftIssuesModal.tsx`
  - current planner review and draft-issue surfaces; do not restore the removed
    `TaskWorkspacePublishChecklistModal.tsx` path as a compatibility wrapper
- `packages/study_app/frontend/src/pages/admin/components/AdminWorkspaceDraftActionStrip.tsx`
  - derive status chips from normalized publish summary
