import { expect, test } from "./fixtures";

import { ensureDashboard, findDashboardTask } from "./helpers/dashboard";
import {
  completeSecondaryReviewerTaskViaApi,
  closeStudyActors,
  createAndCompleteAnesACase,
  createAndDispatchAnesACase,
  createStudyActor,
  getActivePhase1Block,
  getCaseSummary,
  getTaskContext,
  postWorkflowCommandViaApi,
  resetStudySimDatabase,
} from "./studySimUtils";

test.describe.configure({ mode: "serial" });
test.setTimeout(300_000);

test.beforeEach(() => {
  resetStudySimDatabase();
});

test("admin-authorized Anes-A rater correction is visible to the original rater and submits through the browser workflow", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACase(raterA.page, {
      block,
      mrn: "RC-E2E-001",
      procedureName: "Rater correction browser coverage",
    });
    const caseSummary = await getCaseSummary(admin.page, caseId);
    const taskId = caseSummary.anes_a_workflow_task_id;
    if (!taskId) {
      throw new Error(`Case ${caseId} did not expose an Anes-A workflow task id.`);
    }

    const originalContext = await getTaskContext(admin.page, taskId);
    expect(originalContext.task.status).toBe("task_locked");
    expect(originalContext.task.current_work_kind).toBe("standard");
    expect(originalContext.latest_final?.final_version).toBe(1);

    const caseViewParams = new URLSearchParams({
      block_id: block.id,
      block_scope: "block",
      focus_case_id: caseId,
      mode: "live",
      view: "cases",
      workspace: "browse",
    });
    await admin.page.goto(`/admin/cases?${caseViewParams.toString()}`);
    await expect(admin.page).toHaveURL((url) => {
      return (
        url.pathname === "/admin/cases" &&
        url.searchParams.get("view") === "cases" &&
        url.searchParams.get("focus_case_id") === caseId
      );
    });
    const inspector = admin.page.locator(".admin-case-inspector-panel");
    await expect(inspector).toContainText(caseId, { timeout: 20_000 });
    const chartReviewCard = inspector
      .locator(".admin-case-inspector-task-card")
      .filter({ hasText: "Chart Review & Plan Creation" })
      .first();
    const requestButton = chartReviewCard.getByRole("button", {
      name: "Request rater correction for Anes-A task",
    });
    await expect(requestButton).toBeEnabled();
    await requestButton.click();

    const dialog = admin.page.getByRole("dialog", { name: "Request Rater Correction" });
    await expect(dialog).toBeVisible();
    await dialog.locator("textarea").fill("Playwright rater correction readiness check.");
    const requestResponse = admin.page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response.url().includes(`/api/admin/task-workspace/live/tasks/${taskId}/rater-correction`) &&
        response.status() === 200,
    );
    await dialog.getByRole("button", { name: "Request Correction" }).click();
    await requestResponse;

    const openCorrectionContext = await getTaskContext(admin.page, taskId);
    expect(openCorrectionContext.task.status).toBe("task_assigned");
    expect(openCorrectionContext.task.current_work_kind).toBe("rater_correction");
    expect(openCorrectionContext.task.current_correction_request_id).toBeTruthy();
    expect(openCorrectionContext.current_work_artifact?.work_kind).toBe("rater_correction");
    expect(openCorrectionContext.current_work_artifact?.correction_request_id).toBe(
      openCorrectionContext.task.current_correction_request_id,
    );

    await raterA.page.goto("/");
    await ensureDashboard(raterA.page);
    await expect(raterA.page.getByTestId(`assigned-task-A-${taskId}`)).toHaveAccessibleName(/Correction/);
    const correctionTask = await findDashboardTask(raterA.page, {
      caseId,
      completed: false,
      role: "A",
      status: "task_assigned",
    });
    expect(correctionTask.taskId).toBe(taskId);

    await Promise.all([
      raterA.page.waitForURL((url) => url.pathname === `/cases/${caseId}`),
      raterA.page.getByTestId(`assigned-task-A-${taskId}`).click(),
    ]);
    await expect(raterA.page.getByTestId("submit-anes-a-questionnaire")).toBeVisible();
    await postWorkflowCommandViaApi(raterA.page, {
      commandType: "TASK_SUBMIT",
      formJson: originalContext.latest_final?.form_json ?? {},
      planText: "Corrected Anes-A plan submitted from browser correction command.",
      questionnaireJson: originalContext.latest_final?.questionnaire_json ?? {},
      taskId,
    });

    const submittedContext = await getTaskContext(admin.page, taskId);
    expect(submittedContext.task.status).toBe("task_locked");
    expect(submittedContext.task.current_work_kind).toBe("rater_correction");
    expect(submittedContext.task.current_correction_request_id).toBeTruthy();
    expect(submittedContext.current_work_artifact?.work_kind).toBe("rater_correction");
    expect(submittedContext.latest_final?.task_work_artifact_id).toBe(
      submittedContext.current_work_artifact?.id,
    );
    expect(submittedContext.latest_final?.final_version).toBe(2);
    expect(submittedContext.final_history).toHaveLength(2);

    await raterA.page.goto("/");
    await ensureDashboard(raterA.page);
    await findDashboardTask(raterA.page, {
      caseId,
      completed: true,
      role: "A",
      status: "task_locked",
    });
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("Case View supports secondary correction request and cancel cleanup", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");
  const raterB = await createStudyActor(browser, "rater-b");

  try {
    const block = await getActivePhase1Block(admin.page);
    const { caseId, liveTasks } = await createAndDispatchAnesACase(
      admin.page,
      raterA.page,
      {
        assignments: {
          B: "rater-b",
          C: "rater-c",
          D: "rater-d",
        },
        block,
        mrn: "RC-E2E-002",
        procedureName: "Rater correction secondary coverage",
      },
    );
    const bTask = liveTasks.find((task) => task.role === "B");
    if (!bTask) {
      throw new Error(`Case ${caseId} did not expose an Anes-B live task.`);
    }
    await completeSecondaryReviewerTaskViaApi(raterB.page, {
      adminPage: admin.page,
      blockId: block.id,
      caseId,
      planText: "Completed Anes-B plan before correction request.",
      role: "B",
      taskId: bTask.taskId,
    });

    const lockedContext = await getTaskContext(admin.page, bTask.taskId);
    expect(lockedContext.task.status).toBe("task_locked");
    expect(lockedContext.task.current_work_kind).toBe("standard");

    const caseViewParams = new URLSearchParams({
      block_id: block.id,
      block_scope: "block",
      focus_case_id: caseId,
      mode: "live",
      view: "cases",
      workspace: "browse",
    });
    await admin.page.goto(`/admin/cases?${caseViewParams.toString()}`);
    const inspector = admin.page.locator(".admin-case-inspector-panel");
    await expect(inspector).toContainText(caseId, { timeout: 20_000 });
    const anesBCard = inspector
      .locator(".admin-case-inspector-task-card")
      .filter({ hasText: "Anes-B Evaluation" })
      .first();
    const requestButton = anesBCard.getByRole("button", {
      name: "Request rater correction for Anes-B task",
    });
    await expect(requestButton).toBeEnabled();
    await requestButton.click();

    const requestDialog = admin.page.getByRole("dialog", {
      name: "Request Rater Correction",
    });
    await expect(requestDialog).toBeVisible();
    await requestDialog
      .locator("textarea")
      .fill("Playwright secondary correction request.");
    const requestResponse = admin.page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response
          .url()
          .includes(`/api/admin/task-workspace/live/tasks/${bTask.taskId}/rater-correction`) &&
        response.status() === 200,
    );
    await requestDialog.getByRole("button", { name: "Request Correction" }).click();
    await requestResponse;

    const openCorrectionContext = await getTaskContext(admin.page, bTask.taskId);
    expect(openCorrectionContext.task.status).toBe("task_assigned");
    expect(openCorrectionContext.task.current_work_kind).toBe("rater_correction");
    expect(openCorrectionContext.task.current_correction_request_id).toBeTruthy();

    const cancelButton = anesBCard.getByRole("button", {
      name: "Cancel rater correction for Anes-B task",
    });
    await expect(cancelButton).toBeEnabled();
    await cancelButton.click();

    const cancelDialog = admin.page.getByRole("dialog", {
      name: "Cancel Rater Correction",
    });
    await expect(cancelDialog).toBeVisible();
    await cancelDialog
      .locator("textarea")
      .fill("Playwright secondary correction cleanup.");
    const cancelResponse = admin.page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response
          .url()
          .includes(
            `/api/admin/task-workspace/live/tasks/${bTask.taskId}/rater-correction/cancel`,
          ) &&
        response.status() === 200,
    );
    await cancelDialog.getByRole("button", { name: "Cancel Correction" }).click();
    await cancelResponse;

    const canceledContext = await getTaskContext(admin.page, bTask.taskId);
    expect(canceledContext.task.status).toBe("task_locked");
    expect(canceledContext.task.current_work_kind).toBe("standard");
    expect(canceledContext.task.current_correction_request_id).toBeNull();
    expect(canceledContext.latest_final?.final_version).toBe(1);
  } finally {
    await closeStudyActors(admin, raterA, raterB);
  }
});
