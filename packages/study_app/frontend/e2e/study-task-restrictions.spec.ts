import { expect, test, type Request } from "./fixtures";

import type { CohortReviewerUsername } from "./studySimUtils";
import {
  addTaskRestrictionViaSection,
  closeStudyActors,
  createAndCompleteAnesACaseViaApi,
  createPreviewTaskRestriction,
  createStudyActor,
  expectPreviewRowHasActiveTaskRestriction,
  expectTaskRestrictionActive,
  expectTaskRestrictionCandidateAlreadyRestricted,
  expectTaskRestrictionCandidateEligible,
  finalizeAdminDispatch,
  getActivePhase1Block,
  getPreviewPayload,
  getTaskRestrictionCandidateUsernames,
  openAdminPreview,
  openTaskRestrictionsSection,
  recomputeAndSavePreviewDraft,
  resetStudySimDatabase,
  setClockToBlockClose,
} from "./studySimUtils";

test.describe.configure({ mode: "serial" });
test.setTimeout(120_000);

test.beforeEach(() => {
  resetStudySimDatabase();
});

test("study sim task restrictions recompute, save, and publish from the browser", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACaseViaApi(raterA.page, {
      block,
      mrn: "SIM-TASK-RESTRICTIONS-001",
      procedureName: "Study sim task restrictions",
    });

    await setClockToBlockClose(admin.page, block, "playwright_study_task_restrictions_close");
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await finalizeAdminDispatch(admin.page);

    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
      role: "B",
    });
    const initialPreview = await getPreviewPayload(admin.page, block.id);
    const bRow = initialPreview.task_rows.find(
      (row) => row.case_id === caseId && row.role === "B",
    );
    expect(bRow).toBeTruthy();
    expect(bRow!.task_id).toBeTruthy();
    const restrictedCandidate = bRow!.candidate_users.find(
      (candidate) =>
        candidate.username &&
        candidate.user_id !== bRow!.current_assignee_user_id &&
        !candidate.excluded,
    );
    expect(restrictedCandidate).toBeTruthy();
    const restrictedUsername = restrictedCandidate!.username as CohortReviewerUsername;

    let section = await openTaskRestrictionsSection(admin.page, {
      caseId,
      role: "B",
    });
    const sectionCandidateUsernames = await getTaskRestrictionCandidateUsernames(section);
    expect(sectionCandidateUsernames).toContain(restrictedUsername);
    await expectTaskRestrictionCandidateEligible(section, restrictedUsername);
    await addTaskRestrictionViaSection(section, {
      details: "Playwright verifies task-scoped restriction persistence.",
      reasonCode: "other",
      username: restrictedUsername,
    });
    await expectTaskRestrictionActive(section, restrictedUsername);
    await expectTaskRestrictionCandidateAlreadyRestricted(section, restrictedUsername);

    await recomputeAndSavePreviewDraft(admin.page);
    await expectPreviewRowHasActiveTaskRestriction(admin.page, {
      caseId,
      role: "B",
      username: restrictedUsername,
    });
    await finalizeAdminDispatch(admin.page, { recompute: false });

    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
      role: "B",
    });
    const releasePreview = await getPreviewPayload(admin.page, block.id);
    const releaseRow = releasePreview.task_rows.find(
      (row) => row.case_id === caseId && row.role === "B",
    );
    expect(releaseRow).toBeTruthy();
    expect(releaseRow!.task_id).toBeTruthy();
    expect(releaseRow!.task_uuid).toBeTruthy();
    expect(releaseRow!.current_assignee_user_id).toBeTruthy();

    const restrictionRequestBodies: Array<Record<string, unknown>> = [];
    const collectRestrictionRequest = (request: Request) => {
      if (
        request.method() !== "POST" ||
        !request.url().includes(`/api/admin/task-workspace/live/tasks/${releaseRow!.task_id}/restrictions`)
      ) {
        return;
      }
      const postData = request.postData();
      if (!postData) {
        return;
      }
      restrictionRequestBodies.push(JSON.parse(postData) as Record<string, unknown>);
    };
    admin.page.on("request", collectRestrictionRequest);
    try {
      const response = await createPreviewTaskRestriction(admin.page, {
        blockId: block.id,
        conflictResolution: "release_and_block",
        reasonNote: "Playwright verifies release target plumbing.",
        restrictedUserId: releaseRow!.current_assignee_user_id!,
        taskId: releaseRow!.task_id!,
      });
      expect(response.restriction.restricted_user_id).toBe(releaseRow!.current_assignee_user_id);
    } finally {
      admin.page.off("request", collectRestrictionRequest);
    }
    expect(restrictionRequestBodies).toHaveLength(2);
    expect(restrictionRequestBodies[0]).not.toHaveProperty("conflict_resolution");
    expect(restrictionRequestBodies[0]).not.toHaveProperty("release_target");
    const releaseAndBlockBody = restrictionRequestBodies[1];
    for (const lifecycleField of [
      "assignee_user_id",
      "assignment_decision_id",
      "authority_key",
      "role",
      "task_id",
      "task_uuid",
      "task_work_artifact_id",
    ]) {
      expect(releaseAndBlockBody).not.toHaveProperty(lifecycleField);
    }
    expect(releaseAndBlockBody).toMatchObject({
      conflict_resolution: "release_and_block",
      release_target: {
        assignee_user_id: releaseRow!.current_assignee_user_id,
        assignment_decision_id: expect.any(String),
        authority_key: expect.any(String),
        role: "B",
        task_id: releaseRow!.task_id,
        task_uuid: releaseRow!.task_uuid,
        task_work_artifact_id: expect.any(String),
      },
      restricted_user_id: releaseRow!.current_assignee_user_id,
    });
    expect(Object.keys(releaseAndBlockBody.release_target as Record<string, unknown>).sort()).toEqual([
      "assignee_user_id",
      "assignment_decision_id",
      "authority_key",
      "role",
      "task_id",
      "task_uuid",
      "task_work_artifact_id",
    ]);
  } finally {
    await closeStudyActors(admin, raterA);
  }
});
