from __future__ import annotations

from collections import Counter

from study_app.models import BlockStatus, CaseStatus, StudyRole

from .study_sim_helpers import (
    COHORT_BLOCK_CASE_PLANS,
    COHORT_REVIEWER_USERNAMES,
    SimCase,
    active_phase_1_block,
    advance_study_clock_as_admin,
    advance_to_block_close,
    anchor_clock_within_block,
    assert_case_has_no_open_assignment_concerns,
    assert_no_remaining_admin_action_tasks,
    assigned_secondary_reviewers_for_case,
    complete_secondary_task,
    completed_case_statuses,
    completed_task_counts_by_username,
    configure_preview_assignments_for_cases,
    create_and_complete_anes_a_case,
    get_task_workspace_preview,
    login_study_sim_user,
    publish_task_workspace_preview,
    select_balanced_cohort_assignments,
    study_blocks_by_label,
)

SECONDARY_ROLES = (StudyRole.B, StudyRole.C, StudyRole.D)


def _preview_candidate_usernames_by_case_role(
    preview_payload: dict[str, object],
    *,
    case_ids: list[str],
) -> dict[str, dict[StudyRole, set[str]]]:
    candidates_by_case_role: dict[str, dict[StudyRole, set[str]]] = {}
    for row in preview_payload["task_rows"]:
        if row["case_id"] not in case_ids or row.get("role") not in {"B", "C", "D"}:
            continue
        candidates_by_case_role.setdefault(row["case_id"], {})[StudyRole(row["role"])] = {
            candidate["username"]
            for candidate in row.get("candidate_users", [])
            if candidate.get("username") and not candidate.get("excluded")
        }
    return candidates_by_case_role


def _assert_assignments_were_preview_candidates(
    selected_assignments: dict[str, dict[StudyRole, str]],
    candidate_usernames_by_case_role: dict[str, dict[StudyRole, set[str]]],
) -> None:
    for case_id, reviewers_by_role in selected_assignments.items():
        assert set(reviewers_by_role) == set(SECONDARY_ROLES)
        assert len(set(reviewers_by_role.values())) == len(SECONDARY_ROLES)
        for role, username in reviewers_by_role.items():
            assert username in candidate_usernames_by_case_role[case_id][role]


def _assert_preview_plans_selected_assignments(
    preview_payload: dict[str, object],
    selected_assignments: dict[str, dict[StudyRole, str]],
) -> None:
    planned_roles_by_case: dict[str, set[StudyRole]] = {}
    for row in preview_payload["task_rows"]:
        if row["case_id"] not in selected_assignments or row.get("role") not in {"B", "C", "D"}:
            continue
        role = StudyRole(row["role"])
        selected_username = selected_assignments[row["case_id"]][role]
        candidate_by_username = {
            candidate["username"]: candidate
            for candidate in row.get("candidate_users", [])
            if candidate.get("username")
        }
        assert (
            row["planned_assignee_user_id"] == candidate_by_username[selected_username]["user_id"]
        )
        planned_roles_by_case.setdefault(row["case_id"], set()).add(role)

    for case_id in selected_assignments:
        assert planned_roles_by_case.get(case_id) == set(SECONDARY_ROLES)


def _assert_admin_case_artifacts(client, *, case_ids: list[str]) -> None:
    login_study_sim_user(client, "admin")
    for case_id in case_ids:
        detail_response = client.get(f"/api/admin/cases/{case_id}?mode=live")
        assert detail_response.status_code == 200, detail_response.text
        task_details = {
            StudyRole(detail["role"]): detail for detail in detail_response.json()["task_details"]
        }
        assert {StudyRole.A, *SECONDARY_ROLES} <= set(task_details)
        for role in (StudyRole.A, *SECONDARY_ROLES):
            current = task_details[role]["current"]
            artifact = task_details[role]["current_work_artifact"]
            assert current["status"] == "locked"
            assert current["current_work_artifact_id"]
            assert artifact["id"] == current["current_work_artifact_id"]
            assert artifact["status"] == "submitted"
            assert artifact["locked_at"]


def test_study_sim_backend_cohort_oracle(study_sim_app_client) -> None:
    app, client, _settings = study_sim_app_client
    cohort_raters = list(COHORT_REVIEWER_USERNAMES)
    secondary_counts = {username: 0 for username in cohort_raters}
    all_case_ids: list[str] = []
    completed_block_cases: list[tuple[SimCase, dict[StudyRole, str]]] = []
    carry_forward_cases: list[tuple[SimCase, dict[StudyRole, str]]] = []

    initial_block = active_phase_1_block(app)
    anchor_clock_within_block(
        client,
        app,
        block_id=initial_block.id,
        reason="study_sim_cohort_anchor_block_1",
    )

    for block_number in (1, 2, 3):
        current_block = active_phase_1_block(app)
        assert current_block.display_label == f"Block {block_number}"
        anchor_clock_within_block(
            client,
            app,
            block_id=current_block.id,
            reason=f"study_sim_cohort_anchor_block_{block_number}",
        )

        scheduled_cases: list[SimCase] = []
        for case_plan in COHORT_BLOCK_CASE_PLANS[block_number]:
            sim_case = create_and_complete_anes_a_case(
                client,
                app,
                block_id=current_block.id,
                mrn=case_plan.mrn,
                procedure_name=case_plan.procedure_name,
                owner_username=case_plan.creator_username,
            )
            scheduled_cases.append(sim_case)
            all_case_ids.append(sim_case.case_id)

        for prior_case, prior_assignments in carry_forward_cases:
            for role in (StudyRole.C, StudyRole.D):
                complete_secondary_task(
                    client,
                    app,
                    case_id=prior_case.case_id,
                    role=role,
                    reviewer_username=prior_assignments[role],
                )
            assert_case_has_no_open_assignment_concerns(app, case_id=prior_case.case_id)

        advance_to_block_close(
            client,
            app,
            block_id=current_block.id,
            reason=f"study_sim_cohort_close_block_{block_number}",
        )
        preview = get_task_workspace_preview(client, block_id=current_block.id)
        case_ids = [sim_case.case_id for sim_case in scheduled_cases]
        selected_assignments = select_balanced_cohort_assignments(
            preview,
            case_ids=case_ids,
            secondary_counts=secondary_counts,
        )
        _assert_assignments_were_preview_candidates(
            selected_assignments,
            _preview_candidate_usernames_by_case_role(preview, case_ids=case_ids),
        )
        forced_preview = configure_preview_assignments_for_cases(
            client,
            app,
            block_id=current_block.id,
            reviewers_by_case_id=selected_assignments,
        )
        _assert_preview_plans_selected_assignments(forced_preview, selected_assignments)
        publish_response = publish_task_workspace_preview(
            client,
            block_id=current_block.id,
            preview_payload=forced_preview,
        )
        assert publish_response["publish"]["queued_count"] == 0
        assert publish_response["publish"]["accepted_version_id"]
        assert publish_response["publish"]["live_version_id"]

        current_block_pending_cases: list[tuple[SimCase, dict[StudyRole, str]]] = []
        for sim_case in scheduled_cases:
            actual_assignments = assigned_secondary_reviewers_for_case(
                app,
                case_id=sim_case.case_id,
            )
            assert actual_assignments == selected_assignments[sim_case.case_id]
            completed_block_cases.append((sim_case, actual_assignments))
            current_block_pending_cases.append((sim_case, actual_assignments))
            complete_secondary_task(
                client,
                app,
                case_id=sim_case.case_id,
                role=StudyRole.B,
                reviewer_username=actual_assignments[StudyRole.B],
            )

        carry_forward_cases = current_block_pending_cases

    for pending_case, pending_assignments in carry_forward_cases:
        for role in (StudyRole.C, StudyRole.D):
            complete_secondary_task(
                client,
                app,
                case_id=pending_case.case_id,
                role=role,
                reviewer_username=pending_assignments[role],
            )
        assert_case_has_no_open_assignment_concerns(app, case_id=pending_case.case_id)

    advance_study_clock_as_admin(client, minutes=1, reason="study_sim_cohort_finalize")

    blocks = study_blocks_by_label(app)
    assert blocks["Block 1"].phase == BlockStatus.COMPLETE
    assert blocks["Block 2"].phase == BlockStatus.COMPLETE
    assert blocks["Block 3"].phase == BlockStatus.COMPLETE
    assert blocks["Block 4"].phase == BlockStatus.PHASE_1_ACTIVE

    case_statuses = completed_case_statuses(app, case_ids=all_case_ids)
    assert len(case_statuses) == 6
    assert all(status == CaseStatus.CASE_COMPLETE for status in case_statuses.values())

    _assert_admin_case_artifacts(client, case_ids=all_case_ids)

    all_reviewers = [*cohort_raters, "rater-e", "rater-f", "rater-g"]
    completed_counts = completed_task_counts_by_username(app, usernames=all_reviewers)
    for username in cohort_raters:
        assert completed_counts[username]["A"] >= 1
        assert completed_counts[username]["secondary"] >= 1

    assert sum(completed_counts[username]["A"] for username in cohort_raters) == 6
    assert sum(completed_counts[username]["B"] for username in all_reviewers) == 6
    assert sum(completed_counts[username]["C"] for username in all_reviewers) == 6
    assert sum(completed_counts[username]["D"] for username in all_reviewers) == 6

    cohort_secondary_counts = Counter(
        reviewer
        for _sim_case, assignments in completed_block_cases
        for reviewer in assignments.values()
    )
    assert set(cohort_secondary_counts) == set(cohort_raters)
    assert sum(cohort_secondary_counts.values()) == 18
    assert max(cohort_secondary_counts.values()) - min(cohort_secondary_counts.values()) <= 1

    assert_no_remaining_admin_action_tasks(app)

    login_study_sim_user(client, "admin")
    overview_response = client.get("/api/admin/dashboard/progress")
    assert overview_response.status_code == 200, overview_response.text
    overview = overview_response.json()
    component_completed = {
        row["key"]: row["completed_case_count"] for row in overview["study_component_progress"]
    }
    assert overview["anes_a_workflow_progress"]["completed_case_count"] == 6
    assert component_completed["study_component_1"] == 6
    assert component_completed["study_component_2"] == 6
    assert component_completed["study_component_3"] == 6
    assert component_completed["study_component_4"] == 6
