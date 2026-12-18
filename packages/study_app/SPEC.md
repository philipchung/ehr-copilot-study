# Study App v1 Architecture Spec

## Document Status

This is the broad architecture source of truth for `study_app`.

More specific specs supersede this document in their domains:

- [Secondary Workflow Spec](SECONDARY_WORKFLOW_SPEC.md) for Anes-B/C/D lifecycle, assignment concerns, protocol deviations, and release actions.
- [Task Ownership, Work Artifact, and Restriction Spec](TASK_OWNERSHIP_AND_RESTRICTION_SPEC.md) for ownership ledger, per-rater artifacts, and task restrictions.
- [Admin Cases Workspace Spec](ADMIN_CASES_WORKSPACE_SPEC.md) for admin workspace product context and historical rollout notes.

## Scope
`study_app` is the server-backed application for both rater and admin workflows. It replaces the local file-coordination model for live study operations with a transactional web app while preserving exportability for archival, analysis, and backup.

This package covers:
- merged rater + admin application
- server-backed workflow state
- role-based access control
- strict stepwise task progression
- synchronous subset selection at `Complete ChatEHR Chart Review`
- configurable block progression with automatic Phase 2 handoff and admin recovery controls
- immutable final submissions with revision-based corrections
- nightly archival and analysis exports

## Technology Stack
- Backend: FastAPI + SQLModel + Pydantic
- Database: Postgres
- Worker: simple Postgres-backed job queue / polling worker
- Frontend: React + TypeScript SPA
- Local resilience: browser IndexedDB draft cache + sync queue
- Hosting:
  - local developer machine during development/testing
  - PHI-secure production VM / container host
- Backups/exports:
  - nightly `pg_dump`
  - nightly JSON/JSONL archival export
  - nightly CSV/Parquet analysis export
  - host-side predeploy `pg_dump` backups before migrations or destructive volume rebuilds
  - optional secondary host mirror for backup/export artifacts
  - target-aware export run records for primary and mirror persistence outcomes

## Roles and Permissions
- `rater`
  - can access only their own assigned tasks and their own drafts/finals
  - can create `Anes-A` cases
  - can be assigned `Anes-B`, `Anes-C`, or `Anes-D` when included in the active secondary-review pool
  - cannot publish assignments, override subset decisions, or edit other users' submissions
- `admin`
  - can view all cases, tasks, exports, and dashboards
  - can review/recompute queued or active assignment plans, publish recovery assignments, override subset decisions, release/reassign tasks, reopen via correction flow, manage Anes-A intake, and manage users
- `dual_role`
  - one account with both capabilities
  - UI must expose an explicit mode switch between rater and admin contexts

## Authentication and Sessions
- app-managed accounts
- stable admin-defined username + display name
- email is required for account recovery and password reset delivery
- cookie-based authenticated sessions
- self-service password reset via a single-use emailed reset link
- admins may either send a single-use reset link or set a temporary password directly
- SMTP-backed reset-link delivery is required in production

## Study-Level Invariants
- all timestamps are stored in UTC and rendered in local time
- `procedure_date` is a date-only civil value (`YYYY-MM-DD`), not an instant; clients must not parse it as UTC midnight or apply timezone conversion
- each case has:
  - immutable internal database primary key `id` (UUID)
  - canonical duplicate-detection key `case_identity_key`
  - persisted numeric `public_id_root`
  - derived public `case_id`
  - presentation-only `case_display_name`
- `block_id` is stored separately and can change if a case rolls to the next block before lock
- prompt text is invariant for the study and is stored once as a study-level artifact for display/copying in the `Anes-A` workflow
- no per-case prompt provenance is required

## Case Identifier Schema
- internal `id`: UUID primary key, never used as the public route identifier
- `case_identity_key`: canonical duplicate-detection key derived from normalized case metadata
- `public_id_root`: PostgreSQL-sequence-backed integer allocated at case creation
- public `case_id`: uppercase 8-hex identifier derived from `public_id_root` with suffix `00`
- public `task_id`: uppercase 8-hex identifier derived from `public_id_root` plus stable task suffix
- public `workstream_id`: uppercase 8-hex identifier derived from `public_id_root` plus stable workstream suffix
- public `workflow_step_id`: uppercase 8-hex identifier derived from `public_id_root` plus stable workflow-step suffix
- `case_display_name`: human-readable label `<FirstInitial><LastInitial> · <YYYY-MM-DD> · <surgical specialty>`

Example:
- internal `id = 0195c5d1-8f1c-7b2a-a91f-3e2d7b9e6f41`
- `case_identity_key = mrn123456|General Surgery|2026-03-14`
- `public_id_root = 0x00001A`
- `case_id = 00001A00`
- `task_id (Anes-B) = 00001A02`
- `workstream_id (Anes-A Workflow) = 00001A10`
- `workflow_step_id (Anes-A Initial Plan) = 00001A31`
- `case_display_name = JS · 2026-03-14 · General Surgery`

## Minimum Case Metadata
Required at case creation/start:
- internal `id` (server-generated)
- `case_identity_key` (server-generated)
- `public_id_root` (server-generated)
- `case_id` (derived server-side)
- `anes_a_user_id`
- `rater_service` (`OR` or `inpatient_preop_service`)
- `patient_mrn`
- `procedure_date`
- `case_classification` (`outpatient_elective` or `inpatient_urgent`; final analysis/export stratification only)
- `surgical_specialty`
- `procedure_name`

## Required Field Model
Every required text field follows this validation shape:
- `value: string`
- `explicit_blank: bool`

Field is valid if either:
- `value.strip()` is non-empty, or
- `explicit_blank` is `true`

This applies to:
- required case metadata fields where blank is allowed
- all 15 Manual Chart Review section fields
- all 15 ChatEHR structured section fields
- conditional rationale fields in questionnaires

## Manual Chart Review and ChatEHR Structure
Manual Chart Review:
- 15 structured section fields
- every section labeled explicitly with the expected section name
- all 15 sections must be completed or explicitly blanked before `Complete Manual Chart Review`

ChatEHR Chart Review:
- one raw pasted artifact field containing the full ChatEHR markdown/text block
- 15 structured section fields mirroring the Manual Chart Review section structure
- all 15 sections must be completed or explicitly blanked before `Complete ChatEHR Chart Review`

### ChatEHR Parsing
Primary path:
- user pastes full raw ChatEHR output
- parser uses exact locked markdown headers from the study prompt as section boundaries
- successfully parsed content is inserted into the 15 structured ChatEHR fields

Fallback path:
- if parsing is partial or ambiguous, user manually corrects only unresolved sections

Completion rule:
- `Complete ChatEHR Chart Review` is blocked until raw text exists and all 15 structured fields are resolved

## Written Anesthetic Plans
- required for all roles (`Anes-A`, `Anes-B`, `Anes-C`, `Anes-D`)
- no minimum length requirement
- plan completion is captured by a required milestone button
- plans are stored as plain text

## Timing Model
Three timing measures are stored:
- `raw_elapsed_seconds`
- `system_active_seconds`
- `self_reported_inactive_seconds`

Derived:
- `adjusted_active_seconds = max(raw/system-derived logic adjusted by inactive time, per role-specific computation)`

### Active Time Estimation Rules
- a newly opened editable `Anes-A` workflow starts the active timer immediately
- auto-pause when:
  - route changes or the task view unmounts
  - browser/tab loses focus and no interaction returns within 30 seconds
  - app is backgrounded or the document becomes hidden and no interaction returns within 30 seconds
  - no keyboard/mouse/scroll/form interaction for 30 seconds
- auto-resume on the next interaction after an auto-pause
- user can manually pause/resume
- manual pause does not auto-resume on focus; the user must explicitly resume
- user can enter self-reported inactive time for task segments

## Event Model
Two persistence layers are maintained together in the same Postgres transaction:
- current-state tables for fast reads
- append-only event tables for audit/history

Current-state tables answer questions like:
- what is this case’s current status?
- what tasks are assigned right now?
- what is the latest final version?
- which tasks are overdue?

Event tables answer questions like:
- when was `Complete ChatEHR Chart Review` clicked?
- who overrode a subset decision?
- when was a task released and reassigned?
- how did the task progress over time?

### Event Types
`case_events`
- `CASE_CREATED`
- `MANUAL_CHART_REVIEW_COMPLETED`
- `INITIAL_PLAN_COMPLETED`
- `CHAT_EHR_CHART_REVIEW_COMPLETED`
- `SUBSET_DECIDED`
- `CASE_ROLLED_TO_NEXT_BLOCK`
- `CASE_VOIDED`

`task_events`
- `TASK_OPENED`
- `TASK_STARTED`
- `TASK_PAUSED`
- `TASK_RESUMED`
- `PLAN_COMPLETED`
- `QUESTIONNAIRE_STARTED`
- `QUESTIONNAIRE_SUBMITTED`
- `TASK_LOCKED`
- `TASK_RELEASED`
- `TASK_REASSIGNED`
- `TASK_REOPENED`

Timer note:
- `metadata.reason = "view_unmounted"` is a best-effort fallback on `TASK_PAUSED`, not a separate task event.
- Explicit timer finalization suppresses that fallback pause to avoid duplicate closeout records.

`system_events`
- `BLOCK_PREVIEW_GENERATED`
- `BLOCK_CLOSE_APPROVED`
- `ASSIGNMENTS_PUBLISHED`
- `SUBSET_OVERRIDE`
- `TASK_CORRECTION_CREATED`
- `PASSWORD_RESET_ISSUED`

## Core Data Model
The exact SQLModel classes can be refined during implementation, but the v1 entities are:

### users
- `id`
- `username`
- `display_name`
- `password_hash`
- `is_active`
- `force_password_reset`
- `created_at`
- `updated_at`

### user_roles
- `id`
- `user_id`
- `role` (`rater`, `admin`)

### user_role_eligibility
- `id`
- `user_id`
- `active_secondary_review_pool`

### study_blocks
- `id`
- `block_id`
- `display_label`
- `start_at`
- `end_at`
- `close_grace_minutes` (default `60`)
- `phase` (`phase_1_active`, `phase_2_queue`, `phase_2_active`, `complete`)
- `created_at`
- `updated_at`

### cases
- `id` (internal UUID primary key)
- `case_identity_key`
- `public_id_root`
- `block_id`
- `anes_a_user_id`
- `rater_service`
- `patient_mrn`
- `procedure_date`
- `case_classification`
- `surgical_specialty`
- `procedure_name`
- `status`
- `subset_selected` (nullable until locked)
- `subset_locked_at`
- `created_at`
- `updated_at`

### case_artifacts
- `id`
- `case_id`
- `manual_chart_review_json`
- `chat_ehr_chart_review_raw_text`
- `chat_ehr_chart_review_structured_json`
- `study_prompt_text`
- `created_at`
- `updated_at`

### tasks
- `id`
- `case_id`
- public `task_id` is derived from the parent case `public_id_root` plus stable task suffix; it is not a separate persisted database primary key
- `role` (`A`, `B`, `C`, `D`)
- `assignee_user_id`
- `current_work_artifact_id`
- `current_assignment_decision_id`
- `status`
- `due_at`
- `created_at`
- `updated_at`

### task_work_artifacts
Task mutable work state is owned by `task_work_artifacts`. A task can have multiple artifacts across assignment/release/resume/correction flows, while `tasks.current_work_artifact_id` points at the current artifact for ownership and read models.

- `id`
- `task_id`
- `case_id`
- `role` (`A`, `B`, `C`, `D`)
- `owner_user_id`
- `status` (`active`, `released`, `submitted`, `locked`, `abandoned`, `superseded`)
- `current_assignment_id`
- `created_by_assignment_id`
- `resumed_from_artifact_id`
- `task_step`
- `opened_at`
- `started_at`
- `plan_completed_at`
- `manual_chart_review_completed_at` (A only)
- `initial_plan_completed_at`
- `chat_ehr_chart_review_completed_at` (A only)
- `updated_plan_completed_at` (A only)
- `questionnaire_started_at`
- `submitted_at`
- `locked_at`
- `draft_version`
- `final_version`
- `raw_elapsed_seconds`
- `system_active_seconds`
- `self_reported_inactive_seconds`
- `adjusted_active_seconds`
- `milestone_timings_json`
- `initial_plan_raw_elapsed_seconds`
- `initial_plan_active_seconds`
- `plan_completion_raw_elapsed_seconds`
- `plan_completion_active_seconds`
- `last_resumed_at`
- `last_released_at`
- `created_at`
- `updated_at`

### task_drafts
- `id`
- `task_id`
- `task_work_artifact_id`
- `draft_version`
- `base_final_version`
- `plan_text`
- `form_json`
- `questionnaire_json`
- `last_autosaved_at`
- `editor_user_id`

### task_finals
- `id`
- `task_id`
- `task_work_artifact_id`
- `final_version`
- `supersedes_final_id`
- `submitted_by_user_id`
- `plan_text`
- `form_json`
- `questionnaire_json`
- `submitted_at`
- `lock_reason`

### subset_decisions
- `id`
- `case_id`
- `selected`
- `algorithm_snapshot_json`
- `decided_by_user_id` (nullable for system)
- `decided_at`
- `override_reason`

### assignment_decisions
- `id`
- `case_id`
- `role`
- `assigned_user_id`
- `decided_by_user_id` (nullable for system)
- `decided_at`
- `score_json`
- `published_at`
- `released_at`
- `replaces_assignment_id`
- `override_reason`

### case_events
- `id`
- `case_id`
- `event_type`
- `actor_user_id`
- `occurred_at`
- `payload_json`

### task_events
- `id`
- `task_id`
- `event_type`
- `actor_user_id`
- `occurred_at`
- `payload_json`

### system_events
- `id`
- `event_type`
- `actor_user_id`
- `occurred_at`
- `payload_json`

### background_jobs
- `id`
- `job_type`
- `status`
- `payload_json`
- `scheduled_at`
- `started_at`
- `finished_at`
- `error_text`

## Versioning and Concurrency
- drafts are mutable and use optimistic concurrency via `draft_version`
- finals are immutable and use `final_version`
- corrections create a new `final_version` that supersedes the prior final
- locked finals are never edited in place

Conflict rule for offline drafts:
- if local base draft version matches server draft version, sync automatically
- otherwise show a draft conflict UI:
  - keep local draft
  - use server draft
  - review diff

## Block Lifecycle

### Block phases
- `phase_1_active`
  - Anes-A case creation/annotation is open.
  - Starts automatically at the configured block boundary.
  - Ends when the configured block duration elapses.
- `phase_2_queue`
  - Phase 1 has ended.
  - The transition workflow prepares the initial Anes-B/C/D allocation plan.
  - Routine block close auto-publishes the initial plan immediately.
  - A block should remain in this phase only when assignment generation or publish needs admin recovery.
- `phase_2_active`
  - Initial assignments auto-published from the queue, or admin published after recovery/recompute.
  - Anes-B/C/D tasks are live and visible to raters.
  - Multiple blocks may remain in this phase simultaneously.
- `complete`
  - Every retained applicable task in the block is locked.

### Block transition rules
- The study timezone is fixed by `Settings.default_timezone`.
- Block cadence is configured by `STUDY_APP_BLOCK_START_WEEKDAY` and `STUDY_APP_BLOCK_DURATION_DAYS`.
- `STUDY_APP_BLOCK_START_WEEKDAY` is the anchor weekday for the repeating block sequence in the study timezone.
- With `STUDY_APP_BLOCK_DURATION_DAYS=7`, each block starts on that weekday.
- With other durations, block start weekdays rotate from that anchor.
- Subset selection and assignment scoring weights are configurable with
  `STUDY_APP_SUBSET_SELECTION_*_WEIGHT` and `STUDY_APP_ASSIGNMENT_*_WEIGHT`.
- Defaults use the 2026-04 production hyperparameter setting
  `x1--3_y1-0_z0-0_a1--5_b1-6_c1-0_d1-3`: subset
  `X=0.2612038749637415`, `Y=0.7387961250362586`, `Z=0.0`; assignment
  `A=0.014725005751381429`, `B=0.666377690868014`,
  `C=0.08329721135850177`, `D=0.23560009202210283`.
- Environment variables still override these defaults.
- Phase 1 ends on schedule, even if some Anes-A work is unfinished.
- Unfinished Anes-A cases roll to the next `phase_1_active` block.
- Rolled-forward cases keep their existing case/task history and emit `CASE_ROLLED_TO_NEXT_BLOCK`.
- If a phase-1 block retains no phase-2-eligible cases, it auto-transitions to `complete`.
- `phase_2_active` ends only when all retained applicable tasks are `task_locked`.
- Admin review/recompute remains available for recovery and corrections, but routine phase-1 close is not a separate admin-gated release step.

### Anes-A intake control
- Current-block intake state is persisted on `StudyBlock.intake_enabled`.
- The future auto-created block intake default is persisted in runtime settings.
- The dedicated Anes-A intake admin API is the ownership boundary for changing
  both values together.
- `BlockCreateOrUpdateRequest.intake_enabled` is deprecated. Manual block
  creation treats omitted or `false` as closed and rejects `true`; manual
  updates preserve omitted values, accept a value that matches the current block,
  and reject any attempted change.
- Frontend code reads the current control state through
  `/api/admin/operations/anes-a-intake` and invalidates that query after intake
  mutations.
- The runtime-settings field exists as backing storage for the future default;
  routine admin UI/API flows should not treat it as an independent control.
- Intake mutations must update the dashboard summary and write the relevant
  block/runtime audit events in the same operation.

## Case State Machine
Primary persisted `cases.status` values:
- `case_phase_1_active`
- `case_phase_1_ready`
- `case_phase_2_active`
- `case_complete`
- `case_void`

Derived overlays belong outside the primary case status:
- `subset_selected`
- `case_needs_admin_review`
- `case_freshness_state`
- `case_has_protocol_deviation`
- `protocol_deviation_count`

## Task State Machine
Primary persisted `tasks.status` values:
- `task_assigned`
- `task_in_progress`
- `task_overdue_warning`
- `task_overdue_escalated`
- `task_needs_reassignment`
- `task_locked`
- `task_superseded` (internal/history compatibility only)

Notes:
- `released` and `reassigned` are event/history concepts, not primary live task states.
- submit immediately transitions the task to `task_locked`; `task_step = submitted` remains the terminal step label.

## Workflow: Anes-A
Strict sequential progression; prior steps lock before the next opens.

1. Create case
2. Complete Manual Chart Review (15 sections) within the combined `Manual Chart Review & Plan` workspace
3. Click `Submit Manual Chart Review & Plan`
4. Write initial anesthetic plan
5. Click `Initial Anesthetic Plan Complete`
6. Paste full ChatEHR raw text
7. Auto-parse 15 headers and manually clean up unresolved sections
8. Click `Complete ChatEHR Chart Review`
9. Server transaction:
   - lock ChatEHR artifact
   - compute subset selection
   - lock subset decision
10. If selected:
   - revise plan while viewing Manual + ChatEHR + own plan
   - click `Updated Anesthetic Plan Complete`
   - complete Utility Questionnaire
   - submit
11. If not selected:
   - `Anes-A` workflow ends after subset decision

## Workflow: Anes-B / Anes-C
1. Open assigned task
2. Click `Task Started`
3. Review Manual + ChatEHR side-by-side
4. Write required anesthetic plan
5. Click `Anesthetic Plan Complete`
6. Complete Utility Questionnaire
7. Submit

## Workflow: Anes-D
1. Open assigned task
2. Click `Task Started`
3. Review ChatEHR only
4. Write required anesthetic plan
5. Click `Anesthetic Plan Complete`
6. Complete Efficiency Questionnaire
7. Submit

## Subset Selection
- trigger occurs only when `Anes-A` finalizes and locks the ChatEHR Chart Review
- selection runs synchronously on the server in a transaction
- no admin approval for routine subset determination
- admin may override after lock with mandatory reason and audit event

### Subset Wait UX
After `Complete ChatEHR Chart Review`:
- client shows `Determining subset eligibility...`
- poll up to 30 seconds
- if no response in 30 seconds:
  - show `Still processing. You can safely leave and return later.`
  - case remains in `subset decision pending`

## Block Policy
- blocks aligned to the configured study cadence
- block membership may change before phase 2 if unfinished Anes-A work is rolled forward
- incomplete `Anes-A` at the block cutoff rolls to the next block
- `phase_2_queue` is a transient handoff/recovery phase after phase 1 ends
- the initial assignment plan auto-publishes during routine block close
- admin review/recompute/publish controls are used for recovery or later assignment changes
- a block is `complete` only when every retained applicable task is locked

### Late-Add Policy
- default: carry to next block
- no exceptional include after assignments enter `phase_2_active`
- exceptional include before publish is allowed only by admin with mandatory reason when a block is still queued for recovery

## Assignment Policy
- assignment generation runs during the phase-1 close transition
- subset cases are prioritized
- assignment logic supports:
  - joint triplet assignment
  - joint pair assignment
  - single-role assignment
- four-distinct-rater rule enforced for subset cases
- no planning availability calendar
- secondary-review pool eligibility and active task restrictions are supported;
  blocked evaluators are represented through the task-restriction ledger used by
  planning/recompute

## Overdue Policy
- after the configured overdue-warning threshold from release: passive warning on task/dashboard
- 2 additional days later: escalate to admin review
- admin decides:
  - extend
  - release/reassign
  - mark exception

## Offline Behavior
- users may continue editing drafts while offline
- authoritative actions are blocked while offline:
  - final submit
  - subset lock
  - assignment/reassignment
  - block close approval/publish
- offline banner must be visible when disconnected
- if user clicks an authoritative action while offline:
  - block progression
  - show `Internet connection required to continue`
  - preserve local draft

## Admin Corrections and Reassignment
Admin mutation rules:
- no silent edits to locked finals
- corrections create a superseding immutable final version
- all admin mutations require audit reason:
  - subset override
  - block-close override
  - release/reassign
  - reopen
  - correction
  - deactivate user

Reassignment:
- task-specific release keeps the assignee in the secondary-review pool unless
  a separate user-management action changes pool eligibility
- when an admin must prevent the same evaluator from being matched again for a
  task, the server-owned task-restriction model records the blocked evaluator
- `release_and_block` is a server-owned conflict-resolution command: it
  revalidates lifecycle release authority at execution time, releases the live
  task only when still valid, and ensures the task restriction in the same
  command rather than relying on separate frontend-composed mutations

## Exports and Backups
Nightly jobs:
- Postgres dump
- JSON/JSONL archival export
- CSV/Parquet analysis export

Export artifacts use the background job's scheduled time plus job ID for stable
retry names. The `export_runs` table records `persistence_target` as `primary`
or `mirror`, and uniqueness is scoped by job, export type, and target. Mirror
write failures are recorded as mirror failures and fail the job for visibility
without hiding valid primary artifacts.

Manual/on-demand exports:
- collated dataset export
- completeness dashboard export
- analysis-ready extracts

## Frontend SPA
Recommended frontend stack:
- React + TypeScript
- Vite
- TanStack Router
- TanStack Query
- React Hook Form
- Zod

Key UI areas:
- authentication / password reset
- rater dashboard
- admin dashboard
- case creation
- step-locked Anes-A workflow
- assigned task workflows for B/C/D
- admin block preview / close / publish
- admin assignment recovery / recompute / publish
- assignment monitoring
- overdue review
- correction / reassignment UI
- exports / audit views

## Background Jobs
Worker jobs:
- block preview generation
- assignment generation
- overdue scan
- nightly exports
- nightly backup tasks
- dashboard refresh / materialized summary refresh if needed

Queue model:
- Postgres-backed polling worker
- no Redis / Celery / RQ in v1

## Testing Strategy
Required v1 test layers:
- unit tests for parsing, validators, timing calculations, subset logic, assignment logic
- API tests for auth, locking, versioning, workflow transitions
- frontend tests for step locking and offline draft recovery
- seeded demo/test environment with synthetic users, cases, and assignments

## v1 Non-Goals
- rich-text WYSIWYG editor
- per-case prompt provenance
- email notification system
- Google Drive as live system of record
- direct hospital-system integrations beyond manual copy/paste
