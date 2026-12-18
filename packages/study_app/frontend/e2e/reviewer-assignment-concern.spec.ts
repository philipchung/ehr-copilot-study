import { expect, test, type Page } from "./fixtures";

import {
  type DashboardTaskRef,
  attestEligibilityReview,
  ensureDashboard,
  ensurePlanDrawerExpanded,
  findDashboardTask,
  listDashboardTasks,
  login,
  openDashboardTask,
  resetE2EDatabase,
} from "./testUtils";
import { expectFocusReturnsTo, expectFocusWithin } from "./helpers/focus";

test.describe.configure({ mode: "serial" });

function durationToSeconds(value: string) {
  const hours = Number(value.match(/(\d+)h/)?.[1] ?? 0);
  const minutes = Number(value.match(/(\d+)m/)?.[1] ?? 0);
  const seconds = Number(value.match(/(\d+)s/)?.[1] ?? 0);
  return hours * 3600 + minutes * 60 + seconds;
}

test.beforeEach(() => {
  resetE2EDatabase();
});

async function fetchTaskContextStatus(page: Page, taskId: string) {
  return page.evaluate(async (currentTaskId) => {
    const response = await fetch(`/api/tasks/${currentTaskId}/context`, {
      credentials: "include",
    });
    return response.status;
  }, taskId);
}

async function declineReviewerEligibilityViaApi(page: Page, taskId: string) {
  return page.evaluate(async (currentTaskId) => {
    const contextResponse = await fetch(`/api/tasks/${currentTaskId}/context`, {
      credentials: "include",
    });
    if (!contextResponse.ok) {
      throw new Error(await contextResponse.text());
    }
    const context = (await contextResponse.json()) as {
      current_work_artifact: { final_version: number; id: string } | null;
      task: { role: string };
    };
    if (!context.current_work_artifact) {
      throw new Error(`Task ${currentTaskId} has no active work artifact.`);
    }
    const suffix =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const leaseIdentityRequest = {
      client_device_id: `device-e2e-${suffix}`,
      client_session_id: `session-e2e-${suffix}`,
      tab_instance_id: `tab-e2e-${suffix}`,
      task_work_artifact_id: context.current_work_artifact.id,
    };
    const leaseIdentityFromResponse = async (
      response: Response,
      action: "acquire" | "takeover",
    ) => {
      const body = (await response.json()) as {
        lease?: { lease_generation?: unknown } | null;
      };
      const leaseGeneration = body.lease?.lease_generation;
      if (typeof leaseGeneration !== "number" || !Number.isFinite(leaseGeneration)) {
        throw new Error(
          `Reviewer eligibility ${action} did not return lease.lease_generation.`,
        );
      }
      return {
        ...leaseIdentityRequest,
        lease_generation: leaseGeneration,
      };
    };
    const acquireResponse = await fetch(`/api/tasks/${currentTaskId}/edit-lease/acquire`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-Study-App-CSRF": "1",
      },
      body: JSON.stringify(leaseIdentityRequest),
    });
    let leaseIdentity:
      | (typeof leaseIdentityRequest & { lease_generation: number })
      | null = null;
    if (acquireResponse.ok) {
      leaseIdentity = await leaseIdentityFromResponse(acquireResponse, "acquire");
    }
    if (!acquireResponse.ok) {
      const takeoverResponse = await fetch(`/api/tasks/${currentTaskId}/edit-lease/takeover`, {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-Study-App-CSRF": "1",
        },
        body: JSON.stringify({
          ...leaseIdentityRequest,
          takeover_reason: "E2E terminal workflow helper",
        }),
      });
      if (!takeoverResponse.ok) {
        throw new Error(await takeoverResponse.text());
      }
      leaseIdentity = await leaseIdentityFromResponse(takeoverResponse, "takeover");
    }
    if (!leaseIdentity) {
      throw new Error("Reviewer eligibility helper could not establish an edit lease.");
    }
    const response = await fetch(`/api/tasks/${currentTaskId}/workflow-command`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        "X-Study-App-CSRF": "1",
      },
      body: JSON.stringify({
        command_id: `workflow-command-${suffix}`,
        command_type: `ANES_${context.task.role}_REVIEWER_ELIGIBILITY_DECISION`,
        decision: "declined_prior_care",
        expected_final_version: context.current_work_artifact.final_version,
        expected_task_work_artifact_id: context.current_work_artifact.id,
        lease_identity: leaseIdentity,
        reason: "I previously cared for this patient.",
        self_reported_inactive_seconds: 0,
        timer_events: [],
        timer_snapshot: {
          raw_elapsed_seconds: 0,
          system_active_seconds: 0,
        },
      }),
    });
    if (!response.ok) {
      throw new Error(await response.text());
    }
    const body = (await response.json()) as {
      result_json?: { task_released?: boolean };
      task_released?: boolean;
    };
    return body.result_json ?? body;
  }, taskId);
}

async function expectReleasedTaskOwnership(page: Page, task: DashboardTaskRef) {
  await expect
    .poll(async () => fetchTaskContextStatus(page, task.taskId), { timeout: 10_000 })
    .toBe(404);

  const visibleTasks = await listDashboardTasks(page);
  expect(visibleTasks.find((candidate) => candidate.taskId === task.taskId)).toBeUndefined();

  await page.goto(`/tasks/${task.taskId}`);
  await page.waitForURL((url) => url.pathname === "/");
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible();
  await expect(page.locator(".workflow-inline-notice")).toContainText(
    "This case is no longer assigned to you.",
  );
}

test("Anes-B reviewers must attest an eligibility review before editing and recover the plan at tablet width", async ({
  page,
}) => {
  await page.setViewportSize({ width: 820, height: 1180 });
  await login(page, "rater-b", "rater-b-pass");
  await openDashboardTask(page, await findDashboardTask(page, { completed: false, role: "B" }));
  const eligibilityDialog = page.getByRole("dialog", { name: "Eligibility Review Required" });
  await expect(eligibilityDialog).toBeVisible();
  await expect(page.getByText(/never taken care of this patient before/i)).toBeVisible();
  await expectFocusWithin(eligibilityDialog);
  await attestEligibilityReview(page);
  await ensurePlanDrawerExpanded(page);
  const planText = "Tablet eligibility recovery plan remains editable.";
  const planTextarea = page.getByTestId("task-plan-textarea");
  await planTextarea.fill(planText);
  await expect(planTextarea).toHaveValue(planText);
});

test("Anes-B reviewers can skip directly from the eligibility review modal and lose task ownership", async ({
  page,
}) => {
  await login(page, "rater-b", "rater-b-pass");
  const task = await findDashboardTask(page, { completed: false, role: "B" });
  await openDashboardTask(page, task);

  await expect(page.getByRole("dialog", { name: "Eligibility Review Required" })).toBeVisible();
  const skipButton = page.getByTestId("review-attestation-skip");
  await skipButton.click();
  await expect(page.getByRole("dialog", { name: "Skip Case" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Skip Case" })).toHaveCount(0);
  const eligibilityDialog = page.getByRole("dialog", { name: "Eligibility Review Required" });
  await expect(eligibilityDialog).toBeVisible();
  await expectFocusWithin(eligibilityDialog);

  await skipButton.click();
  const skipDialog = page.getByRole("dialog", { name: "Skip Case" });
  await expect(skipDialog).toBeVisible();
  await expectFocusWithin(skipDialog);
  await expect(skipDialog.getByText("Procedure date")).toBeVisible();
  await page.getByTestId("skip-case-reason").fill("I previously cared for this patient.");
  await page.getByTestId("confirm-skip-case").click();
  await page.waitForURL((url) => url.pathname === "/");
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible();
  await expect(page.locator(".app-toast").first()).toContainText(
    "Case skipped and sent for reassignment.",
  );
  await expect(
    page.locator(".task-dashboard-page > .workflow-inline-notice"),
  ).toHaveCount(0);

  await expectReleasedTaskOwnership(page, task);
});

test("completed reviewer tasks stay read-only without a eligibility review attestation modal", async ({
  page,
}) => {
  await login(page, "rater-b", "rater-b-pass");
  await ensureDashboard(page);
  await openDashboardTask(page, await findDashboardTask(page, { completed: true, role: "B" }));

  await expect(page.getByText("Completed", { exact: true })).toBeVisible();
  await expect(page.getByText("Read-only", { exact: true })).toBeVisible();
  await expect(page.getByRole("dialog", { name: "Eligibility Review Required" })).toHaveCount(0);
  await expect(page.getByTestId("workflow-skip-case-button")).toHaveCount(0);
});

test("Anes-B reviewers can continue, then later decline and lose task ownership", async ({ page }) => {
  await login(page, "rater-b", "rater-b-pass");
  const task = await findDashboardTask(page, { completed: false, role: "B" });
  await openDashboardTask(page, task);
  await expect(page.getByRole("dialog", { name: "Eligibility Review Required" })).toBeVisible();
  await attestEligibilityReview(page);
  await expect(page.locator(".app-toast").first()).toContainText(
    "Eligibility confirmed. You can continue this task.",
  );
  await page.reload();
  await ensurePlanDrawerExpanded(page);

  const workflowSkipButton = page.getByTestId("workflow-skip-case-button");
  await expectFocusReturnsTo(page, workflowSkipButton, async () => {
    await workflowSkipButton.click();
    const skipDialog = page.getByRole("dialog", { name: "Skip Case" });
    await expect(skipDialog).toBeVisible();
    await expectFocusWithin(skipDialog);
    await page.keyboard.press("Escape");
    await expect(skipDialog).toHaveCount(0);
  });

  await expect(declineReviewerEligibilityViaApi(page, task.taskId)).resolves.toMatchObject({
    task_released: true,
  });
  await expectReleasedTaskOwnership(page, task);
});

test("Total Time stays frozen while reviewer decision modals block task interaction", async ({ page }) => {
  await login(page, "rater-b", "rater-b-pass");
  await openDashboardTask(page, await findDashboardTask(page, { completed: false, role: "B" }));
  await expect(page.getByRole("dialog", { name: "Eligibility Review Required" })).toBeVisible();

  const totalTime = page.locator(".compact-metric").filter({ hasText: "Total Time" }).locator("strong");
  const initialEligibilityReviewSeconds = durationToSeconds((await totalTime.textContent()) ?? "0s");
  await expect
    .poll(async () => durationToSeconds((await totalTime.textContent()) ?? "0s"), { timeout: 4500 })
    .toBe(initialEligibilityReviewSeconds);

  await page.getByTestId("review-attestation-skip").click();
  await expect(page.getByRole("dialog", { name: "Skip Case" })).toBeVisible();
  const initialSkipDialogSeconds = durationToSeconds((await totalTime.textContent()) ?? "0s");
  await expect
    .poll(async () => durationToSeconds((await totalTime.textContent()) ?? "0s"), { timeout: 4500 })
    .toBe(initialSkipDialogSeconds);
});

test("reviewers can resolve a pending prior-care assignment concern and continue the task", async ({ page }) => {
  await login(page, "rater-c", "rater-c-pass");
  await ensureDashboard(page);

  await openDashboardTask(page, await findDashboardTask(page, { completed: false, role: "C" }));

  const concernDialog = page.getByRole("dialog", { name: "Assignment Concern Review" });
  await expect(concernDialog).toBeVisible();
  await expect(page.getByText("Double check if you have participated in this patient's care.")).toBeVisible();
  await expectFocusWithin(concernDialog);
  await page.getByRole("button", { name: "I Did Not Participate" }).click();

  await expect(page.getByRole("dialog", { name: "Assignment Concern Review" })).toHaveCount(0);
  await expect(page.locator(".app-toast").first()).toContainText(
    "Prior-care concern cleared. You can continue this assignment.",
  );
  await expect(page.getByRole("heading", { name: "Manual Chart Review vs ChatEHR Chart Review" })).toBeVisible();
  await expect(page.getByTestId("workflow-skip-case-button")).toBeVisible();
});
